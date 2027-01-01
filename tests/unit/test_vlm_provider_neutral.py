"""R3-VLM-NEUTRAL R1 (decisions 454, 456, 457): provider-neutral ids, registry and profile field.

Fail-closed invariants under test:

* A profile names a provider only by a current id (``local``, ``claude``, ``gemini``). A retired
  spelling (``qwen``, ``vlm-role``, ``claude-api``, ...) in a new profile is refused with
  ``vlm_provider_legacy_id`` and never mapped; only the byte-frozen 412/429/439/451 overlay stacks
  resolve ``claude-api``, and only on the two fields they write.
* A stored record keeps its spelling; the read-side alias table maps it for comparison only.
* ``verification.attesting_providers`` is a required validated profile field; an unknown provider
  never attests, whatever a profile lists.
* The registry composes ``local``, ``claude`` and ``gemini``, refuses a family without a factory by
  name and never falls back from one family to another.

CPU only, labelled doubles, no socket (``no_network``); nothing here is live evidence.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any, cast

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import vlm_providers
from image_correction.config import (
    GenerationConceptSelectionSettings,
    LanguageFieldsSettings,
    RuntimeSettings,
    runtime_settings_identity_payload,
)
from image_correction.model_artifacts import APPROVED_QWEN_MODEL_ID, APPROVED_VLM_GGUF_IDENTITIES
from image_correction.planner_attribution import planner_provider_label
from image_correction.requirement_ledger import LOCAL_PLANNER_PROVIDER_ID, ExtractionMethod
from image_correction.requirement_planner import PlannerProviderKind
from image_correction.vlm_provider_ids import (
    LEGACY_ID_CODE,
    LEGACY_PROVIDER_ALIASES,
    PINNED_LEGACY_WINDOWS,
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_IDS,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
    UNKNOWN_ATTESTER_CODE,
    UNKNOWN_ID_CODE,
    LegacyProviderIdError,
    ProviderIdError,
    attesting_provider_ids,
    is_provider_id,
    may_attest,
    profile_provider_id,
    resolve_pinned_window_ids,
    same_provider,
    same_stored_identity,
    stored_provider_id,
)
from image_correction.vlm_providers import (
    UNAVAILABLE_CODE,
    VLM_PROVIDERS,
    ProviderBuild,
    ProviderEntry,
    ProviderSetupError,
    provider_entry,
    provider_from_registry,
)
from tests.support.audit_a1_history import retired_a1_payload
from tests.support.generation_polarity import with_generation_admission
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.profile_identity_history import (
    pre_672_676_arm_overlay_bytes,
    pre_672_verifier_overlay_bytes,
    pre_1071_caller_limit_overlay_bytes,
    pre_3644d8c7_bundle_bound_overlay_bytes,
    pre_c13le_concept_repair_overlay_bytes,
    pre_coldstart_overlay_bytes,
    pre_poolfix_selection_bytes,
    pre_t22b_store_keys_profile_bytes,
    restore_pre_672_candidate_check,
    restore_pre_676_attesters,
    restore_pre_755,
    restore_pre_760,
    restore_pre_929_930_count_leaves,
    restore_pre_945_second_look,
    restore_pre_1071_caller_limit,
    restore_pre_3644d8c7_bundle_bound,
    restore_pre_b1fix_capture_leaves,
    restore_pre_c13le_concept_repair,
    restore_pre_coldstart_deadlines,
    restore_pre_n7gen1_prompt_contract,
    restore_pre_poolfix_retry_leaves,
)
from tests.support.qualification_migration import (
    without_fixture_plan,
    without_store_transfer_reader,
)
from tests.support.repin_638 import FIXTURE as REPIN_638_FIXTURE
from tests.support.repin_638 import pre_638, repin_row
from tests.support.vl_binding_history import revert_vl_binding_payload
from tests.support.vlm_backend_profiles import (
    bind_used_roles,
    move_reference_check_off_cloud_stage,
    restore_reference_check_stage,
)
from tests.unit.claude_fixtures import ROOT
from tests.unit.test_claude_escalation import merged

pytestmark = pytest.mark.usefixtures("no_network")

RETIRED = sorted(LEGACY_PROVIDER_ALIASES)
EXPECTED_ALIASES = {
    "qwen": "local",
    "vlm-role": "local",
    "qwen-requirement-planner": "local",
    "claude-api": "claude",
    "gemini_flash_lite": "gemini",
}
# Spellings that are neither a current id nor a retired one: case, whitespace, homoglyphs, near
# names, other families, the plan's never-shipped family name.
NEITHER = [
    "",
    "Local",
    "CLAUDE",
    " claude",
    "claude\n",
    "local\x00",
    "l" + chr(0x43E) + "cal",
    "Gemini",
    "claude_api",
    "claude-api2",
    "openai-compatible",
    "vllm",
    "sglang",
    "llama.cpp",
    "codex",
]


def dev_raw() -> dict[str, Any]:
    return cast(
        dict[str, Any], yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    )


def overlay_raw(name: str) -> dict[str, Any]:
    return cast(
        dict[str, Any],
        yaml.safe_load((ROOT / f"configs/overlays/{name}.example.yaml").read_text("utf-8")),
    )


# --- the vocabulary and the one alias table ---------------------------------------------------


def test_provider_vocabulary_and_decision_456_alias_table() -> None:
    assert PROVIDER_IDS == ("local", "claude", "gemini", "openai")
    assert (PROVIDER_LOCAL, PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI) == PROVIDER_IDS
    assert dict(LEGACY_PROVIDER_ALIASES) == EXPECTED_ALIASES
    with pytest.raises(TypeError):
        LEGACY_PROVIDER_ALIASES["x"] = "local"  # type: ignore[index]
    # A retired spelling never doubles as a current id.
    assert not set(LEGACY_PROVIDER_ALIASES) & set(PROVIDER_IDS)


@pytest.mark.parametrize("provider", PROVIDER_IDS)
def test_a_profile_accepts_each_current_id(provider: str) -> None:
    assert profile_provider_id(provider, field="vlm_backends.provider") == provider


@pytest.mark.parametrize("retired", RETIRED)
def test_a_profile_refuses_a_retired_spelling_with_the_legacy_code_and_never_maps_it(
    retired: str,
) -> None:
    with pytest.raises(LegacyProviderIdError) as raised:
        profile_provider_id(retired, field="verification.provider_id")
    assert raised.value.code == LEGACY_ID_CODE == "vlm_provider_legacy_id"
    assert str(raised.value).startswith(f"{LEGACY_ID_CODE}: verification.provider_id")
    assert repr(EXPECTED_ALIASES[retired]) in str(raised.value)


@pytest.mark.parametrize("value", [*NEITHER, None, 1, b"local", ("local",)])
def test_a_profile_refuses_anything_else_with_the_unknown_code(value: object) -> None:
    with pytest.raises(ProviderIdError) as raised:
        profile_provider_id(value, field="f")
    assert not isinstance(raised.value, LegacyProviderIdError)
    assert raised.value.code == UNKNOWN_ID_CODE == "vlm_provider_unknown"


class _EqualStr(str):
    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return other == "local"

    def __hash__(self) -> int:
        return hash("local")


def test_a_str_subclass_is_never_a_provider_id() -> None:
    assert is_provider_id("local") and not is_provider_id(_EqualStr("local"))
    assert stored_provider_id(_EqualStr("local")) is None
    assert not same_provider(_EqualStr("local"), "local")
    with pytest.raises(ProviderIdError):
        profile_provider_id(_EqualStr("local"), field="f")


@pytest.mark.parametrize(("stored", "current"), sorted(EXPECTED_ALIASES.items()))
def test_a_stored_record_keeps_its_spelling_and_resolves_through_the_alias_table(
    stored: str, current: str
) -> None:
    assert stored_provider_id(stored) == current
    assert stored_provider_id(current) == current
    assert same_provider(stored, current) and same_provider(current, stored)
    assert same_stored_identity(stored, current)
    # Resolution is for comparison only: it never changes the stored text.
    assert stored != current


def test_two_providers_of_different_families_are_never_the_same() -> None:
    for left in ("local", "qwen", "vlm-role"):
        for right in ("claude", "claude-api", "gemini", "gemini_flash_lite"):
            assert not same_provider(left, right)
            assert not same_stored_identity(left, right)


@pytest.mark.parametrize("value", [*NEITHER, None, 0])
def test_an_unknown_id_never_equals_anything_as_a_provider_but_equals_itself_as_an_identity(
    value: object,
) -> None:
    assert stored_provider_id(value) is None
    assert not same_provider(value, value)
    assert not same_provider(value, "local")
    assert same_stored_identity(value, value) is (type(value) is str)
    assert not same_stored_identity(value, "local")


SPELLINGS = [*PROVIDER_IDS, *RETIRED]


@given(
    st.one_of(
        st.text(),
        st.sampled_from(SPELLINGS),
        st.sampled_from(SPELLINGS).map(lambda text: text.upper()),
        st.sampled_from(SPELLINGS).map(lambda text: f" {text}"),
        st.sampled_from(SPELLINGS).map(lambda text: f"{text}\x00"),
        st.none(),
        st.integers(),
    )
)
def test_property_only_the_exact_spellings_resolve_and_a_profile_takes_only_current_ones(
    value: object,
) -> None:
    exact = type(value) is str and value in SPELLINGS
    assert (stored_provider_id(value) is not None) == exact
    current = type(value) is str and value in PROVIDER_IDS
    assert is_provider_id(value) is current
    if current:
        assert profile_provider_id(value, field="vlm_backends.provider") == value
    else:
        with pytest.raises(ProviderIdError) as raised:
            profile_provider_id(value, field="f")
        assert isinstance(raised.value, LegacyProviderIdError) == (
            type(value) is str and value in LEGACY_PROVIDER_ALIASES
        )
    # An unlisted or unknown provider never attests; the list holds only what was validated.
    assert may_attest(value, ()) is False
    if not exact:
        assert may_attest(value, PROVIDER_IDS) is False


# --- attesting_providers: the profile list ---------------------------------------------------


@pytest.mark.parametrize("value", [[], ["local"], ["local", "claude"], ("claude",), ["gemini"]])
def test_the_attesting_list_takes_current_ids_once_each(value: Any) -> None:
    assert attesting_provider_ids(value, field="a") == tuple(value)


@pytest.mark.parametrize(
    "value",
    [
        None,
        "local",
        {"local"},
        ["qwen"],
        ["claude-api"],
        ["Local"],
        ["local", "local"],
        ["local", 1],
        [None],
        [["local"]],
        ["local", ""],
    ],
)
def test_the_attesting_list_refuses_anything_else(value: Any) -> None:
    with pytest.raises(ProviderIdError):
        attesting_provider_ids(value, field="a")


def test_a_retired_id_in_the_attesting_list_carries_the_legacy_code() -> None:
    with pytest.raises(LegacyProviderIdError):
        attesting_provider_ids(["qwen"], field="a")


@pytest.mark.parametrize(
    ("provider", "listed", "expected"),
    [
        ("local", ("local",), True),
        ("local", (), False),
        ("claude", ("local",), False),
        ("claude", ("claude",), True),
        ("qwen", ("local",), True),  # a stored spelling resolves
        ("claude-api", ("local",), False),
        ("claude-api", ("claude",), True),
        ("local", None, False),
        ("local", "local", False),  # a bare string is not a list
        ("local", ["local"], True),
        (None, ("local",), False),
        ("unknown", ("unknown",), False),
    ],
)
def test_may_attest_needs_a_known_provider_and_a_listing(
    provider: object, listed: object, expected: bool
) -> None:
    assert may_attest(provider, listed) is expected


# --- the loader: profile fields ----------------------------------------------------------------


def test_the_committed_profiles_name_current_ids_and_list_only_local() -> None:
    for name in ("dev", "linux-h200"):
        settings = RuntimeSettings.model_validate(
            yaml.safe_load((ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8"))
        )
        assert settings.verification.provider_id == "local"
        assert settings.verification.attesting_providers == ("local",)


def with_verification(**updates: Any) -> dict[str, Any]:
    raw = dev_raw()
    raw["verification"].update(updates)
    return raw


def test_attesting_providers_override_to_nobody_and_to_a_wider_list_load() -> None:
    # Decision 1011: the bound edit verifier is local, so a list that omits ``local`` is refused
    # at load (``vlm_backend_attest_unlisted``) instead of loading and never attesting.
    with pytest.raises(ValidationError, match="vlm_backend_attest_unlisted"):
        RuntimeSettings.model_validate(with_verification(attesting_providers=[]))
    # Listing a provider with no verifier adapter in this build is refused (an unknown provider
    # must never look like a configured attester); listing both known ones is fine.
    both = RuntimeSettings.model_validate(
        with_verification(attesting_providers=["local", "claude"])
    )
    assert both.verification.attesting_providers == ("local", "claude")


def test_a_missing_attesting_providers_key_is_refused_and_no_default_hides_it() -> None:
    raw = dev_raw()
    del raw["verification"]["attesting_providers"]
    with pytest.raises(ValidationError, match="attesting_providers"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize(
    "value", [None, "local", ["qwen"], ["claude-api"], ["local", "local"], ["Local"], [1]]
)
def test_an_invalid_attesting_providers_value_is_refused(value: Any) -> None:
    with pytest.raises(ValidationError, match=r"vlm_provider|attesting_providers"):
        RuntimeSettings.model_validate(with_verification(attesting_providers=value))


def test_listing_a_provider_without_a_verifier_adapter_is_refused_with_the_attester_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Decision 526 gave ``gemini`` an adapter, so a listed ``gemini`` loads; the refusal is
    # still the load-time rule for a current id whose adapter row is missing.
    loaded = RuntimeSettings.model_validate(
        with_verification(attesting_providers=["local", "gemini"])
    )
    assert loaded.verification.attesting_providers == ("local", "gemini")
    from image_correction import config as config_module

    real = config_module.verifier_provider_rule  # type: ignore[attr-defined]
    monkeypatch.setattr(
        config_module,
        "verifier_provider_rule",
        lambda provider: None if provider == "gemini" else real(provider),
    )
    with pytest.raises(ValidationError, match=UNKNOWN_ATTESTER_CODE):
        RuntimeSettings.model_validate(with_verification(attesting_providers=["local", "gemini"]))


@pytest.mark.parametrize("retired", ["qwen", "claude-api", "vlm-role", "gemini_flash_lite"])
def test_a_retired_verifier_provider_in_a_new_profile_is_refused_with_the_legacy_code(
    retired: str,
) -> None:
    with pytest.raises(ValidationError, match=LEGACY_ID_CODE):
        RuntimeSettings.model_validate(with_verification(provider_id=retired))


def test_a_verifier_provider_the_build_cannot_run_is_refused_by_name() -> None:
    # ``gemini`` verifies inside its own window: without the cloud policy and the window it
    # is refused at load (the committed profiles keep the window absent).
    with pytest.raises(ValidationError, match=r"verification\.provider_id gemini requires"):
        RuntimeSettings.model_validate(with_verification(provider_id="gemini"))
    with pytest.raises(ValidationError, match=UNKNOWN_ID_CODE):
        RuntimeSettings.model_validate(with_verification(provider_id="Local"))


# --- route A (concept selection) provider ids ---------------------------------------------------


def route_a_block() -> dict[str, Any]:
    block: dict[str, Any] = copy.deepcopy(
        overlay_raw("route-a-generation")["generation_pipeline"]["retrieval"]["concept_selection"]
    )
    block["provider_id"] = "claude"
    return block


def test_the_route_a_block_takes_the_two_current_ids_and_refuses_the_retired_ones() -> None:
    claude = GenerationConceptSelectionSettings.model_validate(route_a_block())
    assert claude.provider_id == "claude"
    for retired in ("claude-api", "vlm-role", "qwen"):
        with pytest.raises(ValidationError, match=LEGACY_ID_CODE):
            GenerationConceptSelectionSettings.model_validate(
                {**route_a_block(), "provider_id": retired}
            )
    # ``gemini`` is a route-A provider since R3-VLMN-R3 A3: the Claude block's label does not fit
    # it, so it is refused for the label (the cross-field rules: test_gemini_route_a_config).
    with pytest.raises(ValidationError, match="label must be experimental_gemini_route_a"):
        GenerationConceptSelectionSettings.model_validate(
            {**route_a_block(), "provider_id": "gemini"}
        )
    with pytest.raises(ValidationError, match="label must be experimental_openai_route_a"):
        GenerationConceptSelectionSettings.model_validate(
            {**route_a_block(), "provider_id": "openai"}
        )


def test_the_local_overlay_selects_the_local_provider() -> None:
    values = overlay_raw("route-a-local-vlm")["generation_pipeline"]["retrieval"][
        "concept_selection"
    ]
    assert values["provider_id"] == "local"


# --- the pinned run overlays ---------------------------------------------------------------------

PINNED_OVERLAYS = (
    "claude-haiku-primary-arm",
    "claude-haiku-primary-verifier",
    "route-a-generation",
    "route-a-generation-context",
    "route-a-measurement",
    "merged-concepts",
)
# Artifact-bound: the byte-frozen overlays of runs 412, 429, 439 and the 451 measurement window
# (decision 456). They are evidence files: an edit means a new overlay, never a rewrite.
PINNED_OVERLAY_SHA256 = {
    # Decision 465 (root 56b41863) added one line to this overlay, the 2026-11 month key equal to
    # 2026-10 (100.0); 621d8b14... is the sha before that line. Merge of 56b41863 into
    # R3-CONFIG-CLEANUP: re-pinned to the bytes with that line, the only difference.
    "claude-haiku-primary-arm": "0bcd0d375798a5130cc4b720d217a653d13fc83aee5536cf52bd0bc617d22bb7",
    "claude-haiku-primary-verifier": (
        "efede90f1040ff0c14d453b2b38bf45406dc2d115253ed764d994bc87a9e3319"
    ),
    "route-a-generation": "7faebaf0e777ba12e7d7e1667248436a04e046fd89b1476bde9d7d4720fa00ae",
    "route-a-generation-context": (
        "b327e7a769e8762652ca03b164b5c12ff663111a034ac1d5678eb626e8591c55"
    ),
    # Decision 453 raised the day caps of this overlay to 40 (route-A tip f0deb25f); the bytes are
    # the route-A line's, unedited by the rename.
    "route-a-measurement": "55469a19cf8107695f111b05ed10cb90d7c9df8b8f0bb9fe563332c92987b432",
    "merged-concepts": "92ad65f512d69f3b7d7e57864558356714cb5614774966ef9df691d4b88d213a",
}


@pytest.mark.parametrize("name", PINNED_OVERLAYS)
def test_a_pinned_overlay_file_is_byte_identical_to_the_one_the_run_used(name: str) -> None:
    data = (ROOT / f"configs/overlays/{name}.example.yaml").read_bytes()
    if name in {"route-a-generation", "route-a-generation-context", "route-a-measurement"}:
        data = pre_t22b_store_keys_profile_bytes(data, batch=True)
    assert b"\r" not in data
    if name == "merged-concepts":
        # Approved retirement of the pre-intent client; the archived run pin stays unchanged.
        # Decision 1011 (T3): the overlay also binds the merged_vlm role to the local backend.
        assert hashlib.sha256(data).hexdigest() == (
            "4e8c68acd449f713b7c5962ee6ab4971f034018bb730a5991108e45e86125066"
        )
        assert yaml.safe_load(data) == {
            "merged_vlm": {"mode": "on"},
            "vlm_role_backends": {"merged_vlm": "local_vlm"},
        }
        assert hashlib.sha256(data).hexdigest() != PINNED_OVERLAY_SHA256[name]
    else:
        if name == "claude-haiku-primary-arm":
            data = pre_672_676_arm_overlay_bytes(data)
        elif name == "claude-haiku-primary-verifier":
            data = pre_672_verifier_overlay_bytes(data)
        elif name == "route-a-generation":
            # 3644d8c7 raised the auto-bundle client bound 1 MiB -> 8 MiB, the one changed line.
            assert hashlib.sha256(data).hexdigest() != PINNED_OVERLAY_SHA256[name]
            # c13le fix 1 (ruling S9) deleted the concept-selection repair pin, two lines.
            # Decision 1071 raised the caller limit 90.0 -> 105.0; poolfix added one line.
            # coldstart (decision 1075) added the catalogue wait and the deadlines that hold it.
            data = pre_3644d8c7_bundle_bound_overlay_bytes(
                pre_c13le_concept_repair_overlay_bytes(
                    pre_1071_caller_limit_overlay_bytes(
                        pre_poolfix_selection_bytes(pre_coldstart_overlay_bytes(data))
                    )
                )
            )
        assert hashlib.sha256(data).hexdigest() == PINNED_OVERLAY_SHA256[name]


def test_the_pinned_overlays_still_spell_claude_api_and_the_loader_resolves_it() -> None:
    verifier = overlay_raw("claude-haiku-primary-verifier")["verification"]
    block = overlay_raw("route-a-generation")["generation_pipeline"]["retrieval"][
        "concept_selection"
    ]
    assert verifier["provider_id"] == block["provider_id"] == "claude-api"

    settings = RuntimeSettings.model_validate(stack_439())
    assert settings.verification.provider_id == "claude"
    assert settings.generation_pipeline is not None
    assert settings.generation_pipeline.retrieval is not None
    selection = settings.generation_pipeline.retrieval.concept_selection
    assert selection is not None and selection.provider_id == "claude"


def _verifier_only_source_counter(raw: dict[str, Any]) -> None:
    """Provider-id fixtures make no SAM source count and authorize no new translator role.

    Historical cloud-verifier compositions chose the unverified relative method (the SAM reader
    was then coupled to the local verifier; decision 659 removed that coupling, and these pinned
    compositions keep their historical shape so their digests stay comparable). The block's own
    local VLM exists only for a SAM or vlm reader, so it goes with the SAM block.
    """

    block = raw.get("count_verification")
    if (
        raw["verification"]["provider_id"] != "local"
        and block is not None
        and block["relative_count"].get("source_counter") == "sam"
    ):
        block["relative_count"] = {"method": "unverified", "source_counter": None}
        block["sam"] = None
        block["local_vlm"] = None


def stack_439(names: tuple[str, ...] | None = None, *, window: str | None = None) -> dict[str, Any]:
    raw = dev_raw()
    for name in names or (
        "merged-concepts",
        "claude-haiku-primary-arm",
        "claude-haiku-primary-verifier",
        "route-a-generation",
    ):
        raw = merged(raw, overlay_raw(name))
    raw["generation_pipeline"]["enabled"] = True
    raw["generation_pipeline"]["generators"]["flux2-klein"]["client"]["request"]["mode"] = (
        "qualification"
    )
    if window is not None:
        raw["claude"]["escalation"]["primary_vlm_arm"]["authorizing_decision"] = window
    _verifier_only_source_counter(raw)
    if raw["generation_pipeline"]["retrieval"]["mode"] == "auto":
        # C11 e1: the byte-frozen route-A overlay selects ``auto`` retrieval and carries no
        # admission settings; labelled test-only stand-in so the stack loads (no digest is read).
        with_generation_admission(raw)
    # Decision 1011: the bindings follow the roles the byte-frozen overlays move to Claude.
    move_reference_check_off_cloud_stage(raw)
    bind_used_roles(raw)
    return raw


def test_the_retired_claude_api_resolves_only_in_a_pinned_window_and_only_on_two_fields() -> None:
    assert {"412", "429", "439", "451"} == PINNED_LEGACY_WINDOWS
    base: dict[str, Any] = {
        "claude": {"escalation": {"primary_vlm_arm": {"authorizing_decision": "439"}}},
        "verification": {"provider_id": "claude-api", "model_id": "m"},
        "generation_pipeline": {"retrieval": {"concept_selection": {"provider_id": "claude-api"}}},
        "other": {"provider_id": "claude-api"},
    }
    resolved = resolve_pinned_window_ids(base)
    assert resolved["verification"]["provider_id"] == "claude"  # type: ignore[index]
    block = resolved["generation_pipeline"]["retrieval"]["concept_selection"]  # type: ignore[index]
    assert block["provider_id"] == "claude"
    assert resolved["other"] == {"provider_id": "claude-api"}  # untouched field
    assert base["verification"]["provider_id"] == "claude-api"  # the input is never edited

    for window in ("440", "", None, 439, "4390", "439 "):
        outside = copy.deepcopy(base)
        arm = outside["claude"]["escalation"]["primary_vlm_arm"]
        arm["authorizing_decision"] = window
        assert resolve_pinned_window_ids(outside) == outside


def test_the_other_retired_spellings_are_never_resolved_even_in_a_pinned_window() -> None:
    for retired in ("qwen", "vlm-role", "gemini_flash_lite"):
        raw = stack_439()
        raw["verification"]["provider_id"] = retired
        with pytest.raises(ValidationError, match=LEGACY_ID_CODE):
            RuntimeSettings.model_validate(raw)
        raw = stack_439()
        raw["generation_pipeline"]["retrieval"]["concept_selection"]["provider_id"] = retired
        with pytest.raises(ValidationError, match=LEGACY_ID_CODE):
            RuntimeSettings.model_validate(raw)


def test_claude_api_outside_a_pinned_window_is_refused_in_a_new_profile() -> None:
    raw = stack_439(window=None)
    raw["claude"]["escalation"]["primary_vlm_arm"]["authorizing_decision"] = "500"
    with pytest.raises(ValidationError, match=LEGACY_ID_CODE):
        RuntimeSettings.model_validate(raw)
    plain = dev_raw()
    plain["verification"]["provider_id"] = "claude-api"
    with pytest.raises(ValidationError, match=LEGACY_ID_CODE):
        RuntimeSettings.model_validate(plain)


# The resolved-settings pin (R0 review P3 #2). The digest of a composition is the SHA-256 of the
# identity payload (``runtime_config_sha256``). R1 necessarily changes it - the verifier and
# route-A ids are renamed and ``attesting_providers`` is new - so two guards stand together:
#
# * ``PRE_R1_DIGESTS``: the digests at the R0 commit (d1de4d9c), captured from a copy of that tree.
#   Mapping the three renamed fields back and dropping the new one must reproduce them exactly,
#   i.e. nothing else about the resolved settings of a pinned composition changed.
# * ``POST_R1_DIGESTS``: the digests today, so a later edit of a profile or an overlay shows up.
BASE_439 = (
    "merged-concepts",
    "claude-haiku-primary-arm",
    "claude-haiku-primary-verifier",
    "route-a-generation",
)
COMPOSITIONS: dict[str, tuple[str, tuple[str, ...]]] = {
    "dev+bare": ("dev", ()),
    "dev+arm412": ("dev", ("merged-concepts", "claude-haiku-primary-arm")),
    "dev+base439": ("dev", BASE_439),
    "dev+pc_r1": ("dev", (*BASE_439, "route-a-measurement")),
    "dev+pc_r2": ("dev", (*BASE_439, "route-a-generation-context", "route-a-measurement")),
    "dev+local": ("dev", ("merged-concepts", "route-a-generation", "route-a-local-vlm")),
    "linux-h200+bare": ("linux-h200", ()),
    "linux-h200+arm412": ("linux-h200", ("merged-concepts", "claude-haiku-primary-arm")),
}
PRE_R1_DIGESTS = {
    "dev+bare": "f56baa2920a2e7ee2be6e23777b9d6a0d8db7967a271c11976124f855ea69159",
    "dev+arm412": "cb35e7dae007b293d135f00fa2b7d07c5c2059ab4837d3779132dafb6b4e7747",
    "dev+base439": "9b251b8a06e65e3c060810dd1c4e7b489fb9845099ad61e06a5517af6d556b97",
    # The two 451 compositions are pinned at the route-A tip f0deb25f (legacy ids), where decision
    # 453 had raised the day caps 30 -> 40; the other six are the R0 digests, equal to that tip.
    "dev+pc_r1": "16e00695904bf1de2b8bdfe24b0e8c7661e16457509917287cfc87dcc8488c5f",
    "dev+pc_r2": "406994d573fa9c97f8cbcd280b346893ea04148ef900ac5042bfbec0747b67a1",
    "dev+local": "73d37ce11e8739e4fda46054aa1de97b78f4dcdac847951dba771525380c0ce7",
    "linux-h200+bare": "f415ddc5f117c8e7ad4cffe2f2635232d35b2be7afbe7cd3048299da13ff2654",
    "linux-h200+arm412": "60f7b828d3b0e1739c73b7c27e85d1fbdc0794d3ee81f1257bb6215f5f614586",
}
POST_R1_DIGESTS = {
    "dev+bare": "0f235e345e92d480c7c7d4733699b0c9d1751c7681469fe3243a9ea463eb9182",
    "dev+arm412": "57a0a96626facec656dbc61dd31a84ac0be23102423f629c1591360c4dc2421a",
    "dev+base439": "badf5e615ad60fac33b9c9fb3fd225f7bf53957afb1ce142f5dbf8a517c20035",
    "dev+pc_r1": "cc6152ddc39b2046fed1dc3b91bda43558742765b6f836ec80a44a9e3da9fe3c",
    "dev+pc_r2": "f889f079ab6b69a2c3fd8782bf834d906ecb5c3b81aa38b9547ea901621efbf0",
    "dev+local": "3a9cd2195209dc9fdedc3d66218f3e0d4e6781a817067536aca4ebf7364d5af0",
    "linux-h200+bare": "fb62b96cfee9bb6d36427467bcceb98c8a858ea27d76f86bb79c994a91baffab",
    "linux-h200+arm412": "25e7bf83aeac9e728f0597b81ad0f4bfe9e76dbb68eaf9960aa5e6950436ae8c",
}
# MERGE-VLMN (R3-CONFIG-CLEANUP A1 on top of R1): the digests of the merged tree. Each equals the
# POST_R1 digest plus the ``claude.escalation.primary_vlm_arm.granted_roles`` leaf and nothing else
# (the test removes that leaf and compares with POST_R1_DIGESTS).
# Merge of root 56b41863 (VLM image transfer, decision 465): the digests below also carry the
# required ``vision.image_transfer`` and ``claude.image_transfer`` blocks and the 2026-11 Claude
# USD month key; the test removes those too before it compares with POST_R1_DIGESTS. The digests
# before the merge were dev+bare 4e22b72d..., linux-h200+bare 9aacd330... (the others moved too).
# Merge of root 84d244db (generation output size, decisions 467, 470): the digests below also carry
# the required ``generation_pipeline.output_size`` block; the test removes it too before it
# compares with POST_R1_DIGESTS (all eight reproduce, so the block is the only other key). The
# digests before the merge were dev+bare 69fbea98..., linux-h200+bare b8cd5776....
# R3-REFVERIFY-B: the digests also carry reference_verification.provider_id and
# max_refills_per_concept (pre-change dev+bare 549d0ec7..., linux-h200+bare 62710127...); the
# test removes both leaves too and all eight reproduce POST_R1_DIGESTS.
# Decision 476 (R3-RESIDUAL-P3 attempt 3): the digests below carry ``execution.max_extra_vlm_calls``
# 3 (it was 1) in both profiles and nothing else; the test sets it back to 1 before it compares
# with POST_R1_DIGESTS (all eight reproduce, so that key is the only cause). The digests before
# the change were dev+bare 52a50006..., linux-h200+bare 7409ad32....
# Decision 476 (PM ruling): the digests below also carry
# ``generation_pipeline.correction.max_extra_vlm_calls`` 3 (it was 1) in all eight
# compositions; the test sets it back to 1 as well, and all eight still reproduce
# POST_R1_DIGESTS. The digests before were dev+bare 284a8a97...,
# linux-h200+bare 5c8baa69....
# Integration merge 2026-10-23 (decision 488): both sets of keys are in the merged tree; the
# digests below are recomputed with this test's own procedure and reproduce POST_R1_DIGESTS
# after the leaves above are removed and the two caps are set back to 1 (a disabled
# correction.object_fit block is omitted from the identity payload, so it is not a cause).
# R3-VLMN-R3 A4 (decision 479): the six dev digests below also carry dev.yaml's diagnostic bound
# 20000000 (was 20971520); the test restores the old value before the POST_R1 comparison. The
# digests before were dev+bare 52a50006..., arm412 cbb1e367..., base439 3ed6a6cb..., pc_r1
# c15e68a6..., pc_r2 455c2d0d..., local 55862eb0....
# R3-VLMN-R3 A4 follow-up (decision 479): all eight below also carry the required
# ``trust_env: false`` of the editor.gemini, requirement_planner.gemini_fallback and
# vlm_diagnostic blocks (the test pops it before the POST_R1 comparison). The digests before were
# dev+bare c60b4041..., arm412
# 3dc654cf..., base439 2b141b29..., pc_r1 228e05c7..., pc_r2 3fed084c..., local bb623b64...,
# linux-h200+bare 7409ad32..., arm412 fc8980db....
# Integration merge 2026-10-23 (decision 488), second round: recomputed with this test's own
# procedure on the merged tree (all vlmn keys above are removed by the test before it compares).
# Integration merge 2026-10-29 (R3-PLACE-502 on top of R3-CONFIG-499): all eight below also carry
# T-CFG's ``knowledge.index.rights_class_uses`` class, ``policy.allow_partial_result`` and
# ``generation_pipeline.correction.permissions.partial_result`` (true) and T-PLACE's required
# ``correction.review.automatic_add.post_edit_verification`` block; the test restores the three
# T-CFG values and deletes the block before the POST_R1 comparison, and all eight still
# reproduce POST_R1_DIGESTS. T-CFG did not re-pin this table. Digests before: dev+bare
# bddd5d73..., arm412 e758c004..., base439 2777a758..., pc_r1 4474877a..., pc_r2 41af1c6a...,
# local 28409984..., linux-h200+bare 0e32c701..., arm412 d12d0d84....
# Integration merge 2026-10-29 (R3-FEATURES-E1 on top of the above): all eight below also carry
# the E1 keys, ``generation_pipeline.reference_send.reference_long_side``, the declared-off
# ``generation_pipeline.request_images``, ``place_identity`` and ``variant_selection`` blocks and,
# in linux-h200, the ``reference_long_side`` of the Images Edit route; the test deletes them
# before the POST_R1 comparison and all eight still reproduce POST_R1_DIGESTS. Digests before:
# dev+bare f5b06d7a..., arm412 e2fdff45..., base439 5d239f93..., pc_r1 eb2ea0d8..., pc_r2
# 8e8f4702..., local 414b63e1..., linux-h200+bare 6c5598ca..., arm412 deebf320....
# Integration merge 2026-10-29 (R3-FEATURES-E3): the eight below (every composition declares the
# generation pipeline) also carry the required ``generation_pipeline.likeness`` block (decision
# 342); the test deletes it before the POST_R1 comparison and all eight still reproduce
# POST_R1_DIGESTS. Digests before this merge: dev+bare 69c84d61..., arm412 e299d348...,
# base439 61d22cea..., pc_r1 a47f5049..., pc_r2 bee41f34..., local ab5a9371...,
# linux-h200+bare 3ebc254f..., arm412 98f800b1....
# Integration merge 2026-10-29 (T-PLACE-NA, decision 502): all eight below also carry the
# required ``post_edit_verification.not_applicable_kinds`` key, which the POST_R1 deletion below
# removes with the block. Digests before this merge: dev+bare 23268879..., arm412 7c5679e1...,
# base439 f4650a9a..., pc_r1 73adb790..., pc_r2 82510b9b..., local 39f9df7c...,
# linux-h200+bare eac80215..., arm412 6f530012...; deleting that one key reproduces each of them.
# T-E2f QA fix (decisions 315, 514): all eight below also carry the required
# ``generation_pipeline.model_memory_pass`` block (mode off); the test deletes it before the
# POST_R1 comparison and all eight still reproduce POST_R1_DIGESTS. Digests before: dev+bare
# 023de00a..., arm412 75d584b8..., base439 93dfc4a1..., pc_r1 7d162e62..., pc_r2 92041b8f...,
# local 7fe376a9..., linux-h200+bare d7b6d994..., arm412 dda29c09....
# T-R259 (R-259, decision 512): all eight below also carry the required
# ``policy.change_kind_ceiling`` and ``generation_pipeline.correction.permissions.
# change_kind_ceiling``; the test deletes both before the POST_R1 comparison and all eight still
# reproduce POST_R1_DIGESTS. Digests before: dev+bare 023de00a..., arm412 75d584b8..., base439
# 93dfc4a1..., pc_r1 7d162e62..., pc_r2 92041b8f..., local 7fe376a9..., linux-h200+bare
# d7b6d994..., arm412 dda29c09....
# R3-AUTO-B1 (R-028, decision 512): all eight below also carry the required
# ``correction.global_structure`` block; the test deletes it before the POST_R1 comparison and all
# eight still reproduce POST_R1_DIGESTS. Digests before: dev+bare d3ba898f..., arm412 cecb97ef...,
# base439 12ce03dd..., pc_r1 7a8365ef..., pc_r2 cf33d240..., local 7470fcbf..., linux-h200+bare
# 702a694f..., arm412 8acdc719....
# T-AUTO-GAPS D1 (R-260): all eight below also carry the required ``correction.clarification``
# block; the test deletes it before the POST_R1 comparison and all eight still reproduce
# POST_R1_DIGESTS. Digests before: dev+bare d3ba898f..., arm412 cecb97ef..., base439 12ce03dd...,
# pc_r1 7a8365ef..., pc_r2 cf33d240..., local 7470fcbf..., linux-h200+bare 702a694f...,
# arm412 8acdc719...; deleting that one block reproduces each of them (checked).
# MERGE-1029d: every merged pin carries both required blocks, ``correction.clarification``
# (D1+D2) and ``correction.global_structure`` (B1). Deleting both reproduces the common-base pin
# (the previous digests named in these comments), deleting only ``global_structure`` the D1+D2
# pin and deleting only ``clarification`` the B1 pin; checked for all 24 pinned keys of this suite,
# test_call_limit_null and test_vlm_provider_neutral
# (tasks/archive/closed-20261231/R3_AUTO_GAPS_TASK.md). MERGE-E1-SYNC: every merged pin also carries
# the E2f ``generation_pipeline.model_memory_pass`` block. Deleting it and all the root blocks
# (change-kind ceilings, ``clarification``, ``global_structure``) reproduces the common-base digests
# above, deleting only the root blocks the E2f digests (dev+bare 7d16c9cc...) and deleting only
# ``model_memory_pass`` the root digests (dev+bare b694449e...); checked for all eight compositions
# (tasks/archive/closed-20261231/R3_FEATURES_E_TASK.md). The test below deletes all of them before
# the POST_R1 comparison. T-RETRIEVAL-UNTRUSTED (decisions 531, 532): every pin below also carries
# the required ``generation_pipeline.retrieval.untrusted_ledger`` block. Digests before: dev+bare
# 10eed5ea..., arm412 e46d2e0a..., base439 43a14ddc..., pc_r1 a1157646..., pc_r2 fb774f73..., local
# 43d43c27..., linux-h200+bare 485334e3..., arm412 6b71e701...; the test deletes the block first and
# every stripped payload still reproduces those digests and then POST_R1_DIGESTS (checked).
# Decision 540 (T-PLANNER-EFFORT): every digest of MERGED_DIGESTS and PRE_UNTRUSTED_DIGESTS below
# moved by the per-role Claude inference table alone; the test reverts it in the payload (see
# ``_revert_decision_540``) right after the untrusted-ledger comparison, and every older pin still
# reproduces. Digests before: MERGED dev+bare 4122aece..., arm412 c46db10a..., base439 5c63f1d7...,
# pc_r1 70588eed..., pc_r2 e589b5e0..., local bb555b95..., linux-h200+bare 58370e75..., arm412
# ae1e5c86...; PRE_UNTRUSTED dev+bare 10eed5ea... (listed with that dict).
# Decision 543 (T-PLANNER-EFFORT-543): the byte-pinned arm overlay now sets ``claude.
# max_output_tokens`` 16384 (was 8192), which moved exactly the five compositions that include it
# (arm412, base439, pc_r1, pc_r2, linux-h200+arm412) in both dicts and nothing else. Digests
# before (decision 540), MERGED: arm412 e209d9e4..., base439 0dbd4c6e..., pc_r1 095303d1...,
# pc_r2 864d38362..., linux-h200+arm412 aca3a958...; PRE_UNTRUSTED: arm412 7a855f0e..., base439
# a5d1ed08..., pc_r1 454a933f..., pc_r2 d9554ec9..., linux-h200+arm412 815474b2.... The test sets
# the cap back to 8192 (``_revert_decision_540``) and every older pin still reproduces (checked).
# T-LMF-QUEUE: fixture-plan-only delta proved by test_qualification_profile_migration.
_PRE_TRANSFER_MERGED_DIGESTS = {
    # Decision 566 (T-VL-EMBED): the dense gate ``knowledge.auto_bundle.min_dense_cosine`` 0.75 ->
    # 0.42 moved all eight alone; the test puts 0.75 back with the binding revert below (digests
    # before: dev+bare 176cfa2b..., arm412 66e55f44..., base439 70c479f5..., pc_r1 24f9feec...,
    # pc_r2 fd625507..., local 48087746..., linux-h200+bare 4141e347..., arm412 4a9f95a9...).
    # Decision 560 (T-VL-EMBED): the committed knowledge embedding binding (Qwen3-VL-Embedding-2B,
    # service port 8099) moved all eight alone; the test reverts it (tests/support/
    # vl_binding_history.py) right after the image-channel key. Digests before: dev+bare
    # 3cc4ec1f..., arm412 394050b9..., base439 0e45cacc..., pc_r1 419358c5..., pc_r2 68156726...,
    # local 8988cfb7..., linux-h200+bare eec2b9c6..., arm412 d8ac816f....
    # T-VL-EMBED (decision 558): the required ``knowledge.image_channel`` key (null, off) moved
    # all eight alone; the test deletes it first, so every older pin still reproduces (the
    # digests before: dev+bare 8e415198..., arm412 d0622eec..., base439 f12462ea..., pc_r1
    # 178eb5b4..., pc_r2 7acd3778..., local f1383856..., linux-h200+bare 8a70712b..., arm412
    # b9a72f8c...).
    # T-AUDIT-NEUTRAL (decision 555): the required ``requirement_planner.audit_provider_id`` (local)
    # and ``audit_failure_capture`` (off, a ``runs/`` directory, a byte cap) leaves moved all eight
    # alone; the test deletes both first, so every older pin still reproduces (the digests before:
    # dev+bare b6109fa4..., arm412 cd99f66e..., base439 6a23e585..., pc_r1 6ca29916..., pc_r2
    # ace66331..., local 9ae723ec..., linux-h200+bare 26361440..., arm412 03dbb0b0...).
    # T-SCHEMA-DIAG (decision 551): the required ``requirement_planner.schema_failure_capture``
    # leaf moved all eight alone; the test deletes it next, so every older pin still reproduces
    # (the digests before: dev+bare 4ba2789f..., arm412 52bc64be..., base439 a74219a5...,
    # pc_r1 44cad68a..., pc_r2 86ecd380..., local c2afb6b6..., linux-h200+bare a472872b...,
    # arm412 227ce459...).
    # T-VLM-GAPS-1A (decision 555 part 1A): the required ``vlm.enhancement.provider_id`` (local)
    # moved all eight alone; the test deletes it first, so every older pin still reproduces (the
    # digests before: dev+bare 8e415198..., arm412 d0622eec..., base439 f12462ea..., pc_r1
    # 178eb5b4..., pc_r2 7acd3778..., local f1383856..., linux-h200+bare 8a70712b..., arm412
    # b9a72f8c...).
    # T-VLM-GAPS-1A fix round 1 (decision 457, review A-F5): the required limit leaves
    # ``vlm.enhancement.gemini_max_calls_per_job`` and ``correction.references.
    # judge_max_calls_per_job`` (both ``null``) moved all eight alone; the test deletes both
    # right after ``provider_id``, so every older pin still reproduces (the digests before:
    # dev+bare 9ce1b288..., arm412 7253b3f1..., base439 343bc25d..., pc_r1 37bc099b..., pc_r2
    # 413b59bd..., local f4459190..., linux-h200+bare 153a7e4e..., arm412 d63d4ee3...).
    # T-VLM-GAPS-1B (decision 555 part 1B): the required ``reference_verification.
    # max_calls_per_job`` (null; generation pipeline only) and the ``sam_concept`` role_inference
    # row moved all eight alone; the test deletes both first, so every older pin still reproduces
    # (the digests before: dev+bare d9cc3eac..., arm412 f1870757..., base439 a5a3cadd..., pc_r1
    # f27a7658..., pc_r2 288a936f..., local 30baa5dc..., linux-h200+bare c691729c..., arm412
    # 92488cb8...).
    # Integration T-MERGE-VL (vl-embed into the 1A/1B batch): all eight pins below are the combined
    # values. Dropping ``image_channel``, the engine binding and the 0.42 gate reproduces the batch
    # pins (dev+bare ea5c6f3e..., linux-h200+bare 977e46d9...); dropping the 1A and 1B leaves
    # reproduces the vl-embed pins (99728286..., 0336460f...); the test below drops both groups.
    # T-FOLD-RISKS (decision 562): the required ``requirement_planner.edit_fold_check`` leaf
    # (``off``, 60 s) moved all eight alone; the test deletes it first (PRE_FOLD_DIGESTS), so every
    # older pin still reproduces. T-INTEG-1106: test-ui (decision 567) and fold-risks each pinned
    # their own tree, so the eight values below are recomputed on the combined tree with this
    # test's own procedure (dev+bare was 0051bbf9... without the fold leaf and f307d16f... on the
    # fold-risks branch without the hold keys; digest table in
    # tasks/archive/closed-20261231/R3_INTEG_1106_TASK.md).
    "dev+bare": "1b4b0dcd490bfaed4e3ad8b39d56f66971de9d60fe44ddaeed42975c1de15173",
    "dev+arm412": "191e70deb2e06138f7446c43602acb48795e88bb79b7bdbffc70e70b23d7efcb",
    "dev+base439": "a8e146258aa6b07e9b5e593a392cb6b1eaf2fd7c815c6a5cb06d5bf524cef0b3",
    "dev+pc_r1": "7145d953305d625d23ebbd9be4620c0e920f6be410cee99f35e579a531ffaf42",
    "dev+pc_r2": "e4ce50fb0806919e903c76e11218ac4267796f254635df7eeda9e51a61b64ed5",
    "dev+local": "e71b6c1484ef0259015bfa63e5bee19cfb9ac8fde1481d1770b82bbb41fb4b9c",
    # R3-VAST-PREP T-F4 integration (decisions 218, 430, 483): the H200 VLM is Qwen3.8-27B with
    # scope trust_all, on top of T-CFG, T-PLACE and E1; the pins before were linux-h200+bare
    # 4ce0fe75... and linux-h200+arm412 f345befb.... The test reverts the 27B selection
    # (_revert_h200_27b_selection) and still reproduces POST_R1_DIGESTS.
    "linux-h200+bare": "8402cee9ce5b22b14b3549fdf887758568bbb19954fa49400c2c9dde79a36326",
    "linux-h200+arm412": "1e96838d76a4ec661353e51c2733592415cae904c53ddce362712efacff6d3de",
}
# T-FOLD-RISKS (decision 562): the MERGED_DIGESTS before the required ``requirement_planner.
# edit_fold_check`` leaf, which moved all eight alone; the test deletes the leaf first and the
# stripped payload reproduces these (the digests of the tree before the fold-risks merge).
PRE_FOLD_DIGESTS = {
    "dev+bare": "d7c47ec2245db5755e513490369ee81d1f4815f87dae482dbeb1107c9a52d39c",
    "dev+arm412": "5e6e8d7dd9a0c58c32f1a37bf44cf47fd0183ae6471648446ff972b63d26cb39",
    "dev+base439": "ed7bf5d5d60ce163f3b3b917713a771e03410cd3e24612735eb143180386808a",
    "dev+pc_r1": "efe637ba585349f29c506f5e6e163c46087909a11bb7b50a6a46e07a3db70905",
    "dev+pc_r2": "c908e0fd88a507c1a78380e1457af9d8f1bb36ac65f1a278bc96c334147801e9",
    "dev+local": "35f8a7c8fc14c67c62319a862c3be2543556d92edc73b6424849cc46cfe22e7e",
    "linux-h200+bare": "5ffa9dc4d7559026da9372e868d6e004948037d87cb40beb396e3e1ac27935f5",
    "linux-h200+arm412": "c86e513101f14759f2a2ff61febed3f69537b8af60a54db2f43cfef8b35e82e0",
}
# Decision 567 (R-267): the MERGED_DIGESTS before the three required
# ``generation_pipeline.admission.prompt_text_hold_*`` keys, which moved all eight alone; the
# test deletes the keys first and the stripped payload reproduces these.
PRE_PROMPT_TEXT_HOLD_DIGESTS = {
    "dev+bare": "48454440424aca85efa4db94542574a673f78ac7f625acdf25a7ddadff195f9c",
    "dev+arm412": "3ba7396ce467976d8ab0b6a573b4cfeab0975d08bca49c2d17c446f807c7f1d8",
    "dev+base439": "9ed00feca700d9049fa59f87aa9d6df6dff6208c69389b19c33447d82bb735ec",
    "dev+pc_r1": "f5b8df82b9a19af2945589907126919d8ab11e18614221937217a28a52bafbd9",
    "dev+pc_r2": "84b82679d1f42d42715f2ea8830a83104aa0b767c584b3a81c41aeba88290c6d",
    "dev+local": "5a6714a94ed81379039afa4ab68e3c29935ea83c792ec8bbd1c4abb7acccca97",
    "linux-h200+bare": "ec3cccc8653ed54a445b2ee2dfefd577504f8b412fec51a47d2e3d822f8fbfd3",
    "linux-h200+arm412": "fd15039edd7a79d8a410a4b394083c6c6db28bf252e9db0da7bf0a77ce7e4316",
}
# The digests before the untrusted-ledger block (T-RETRIEVAL-UNTRUSTED), per composition; since
# decision 540 they still carry the per-role inference table (the test reverts it afterwards).
PRE_UNTRUSTED_DIGESTS = {
    "dev+bare": "ff9df40e549f9999282bf751ac9e80e692485e6b1dbb26ea112cc80c10072e48",
    "dev+arm412": "1b00b411fb3055be362f7fb307536cad7fde7d0a506282fcdc4cc04180a05ef5",
    "dev+base439": "979ad86737d3bbc7d64d8853b6b63d45669f22a5ca1daeeaead50a4d4b94a956",
    "dev+pc_r1": "c6201482f118bd237476ceeced23aa91299da69cccc1096570c4faee308e59cb",
    "dev+pc_r2": "a0bef1509eacd49c19d5d8853a5be47493ab035d7c9ae3f0fe5e0a71576c46c3",
    "dev+local": "3151b20e22359a431ae46f5a905e3425e368e06b053766adf100c9193ee0f52c",
    "linux-h200+bare": "1bab16e0372d0529394859ecff3b05f28a154312fb85eedafb044ea14917114b",
    "linux-h200+arm412": "a34ea20d3f582bd326a189acf56870f17e27c5ade9947d0a40baa9d43aad422c",
}


_HOLD_KEYS = ("prompt_text_hold_entries", "prompt_text_hold_bytes", "prompt_text_hold_seconds")


def _revert_decision_540(payload: dict[str, Any]) -> None:
    """Put the four global Claude thinking/effort keys and the 8192 cap back (decision 540)."""

    claude = payload["claude"]
    assert set(claude.pop("role_inference")) == {
        "planner",
        "audit",
        "verification",
        "prompt_enhancement",
        "count",
        "concept_card",
        "merged_vlm",
        "merged_vlm_primary",
        "verification_primary",
        "concept_select_primary",
        "reference_verify_primary",
        "model_memory_confirm",
    }
    del claude["thinking_evidence"]
    claude.update(
        thinking_mode="adaptive",
        thinking_budget_tokens=None,
        thinking_display="omitted",
        effort=None,
    )
    assert claude["max_output_tokens"] in (8192, 16384)
    claude["max_output_tokens"] = 8192


PIPELINE_OFF = ("dev+bare", "dev+arm412", "linux-h200+bare", "linux-h200+arm412")


_DECLARED_PRE_A1_MERGED_DIGESTS = {
    "dev+bare": "c8f1d4ee810dd5845b283539fd02d9fcf8228d4d2d638abf907ee01888a405ae",
    "dev+arm412": "2611e4ba1b26b8a97433dc797572d77b1686f0872004e3aaf1494ec392ec358e",
    "dev+base439": "d714b37573456d6b05f29849d7ee3c09d44c238fb1ec5b0d80cfe2fe1dee1df5",
    "dev+pc_r1": "c2e9c1374489316ce2c25992168ad7d32ecd533d1d5e0e59b1104d2aa9f344d3",
    "dev+pc_r2": "542d94d24ce60e9e2e1342c2af2764053c229d25aca56e2284f907356f4a7620",
    "dev+local": "43f00e03380d1fdc8b974210e0b8627c42e2b85ca9cd8217813c6cf5578653ac",
    "linux-h200+bare": "53490dc2b3ed079b0ec19afb1da9be465d84325ab1288d4e3ce49aa464820a13",
    "linux-h200+arm412": "07c48e8510dd7f754c9df7459db8b01bca5ccb2646d95857759960130f69be27",
}

_A1_COMPOSITION_IDENTITIES = json.loads(
    (ROOT / "tests/fixtures/audit_a1_profile_identity.json").read_text(encoding="utf-8")
)["compositions"]
MERGED_DIGESTS = {key: row["current"] for key, row in _A1_COMPOSITION_IDENTITIES.items()}


def composition(key: str) -> RuntimeSettings:
    profile, names = COMPOSITIONS[key]
    raw = yaml.safe_load((ROOT / f"configs/{profile}.yaml").read_text(encoding="utf-8"))
    for name in names:
        raw = merged(raw, overlay_raw(name))
    if key not in PIPELINE_OFF:
        raw["generation_pipeline"]["enabled"] = True
        raw["generation_pipeline"]["generators"]["flux2-klein"]["client"]["request"]["mode"] = (
            "qualification"
        )
    _verifier_only_source_counter(raw)
    return _historical_planner_fields(raw)


def _historical_planner_fields(raw: dict[str, Any]) -> RuntimeSettings:
    """Validate ``raw``, then return it with the pinned (pre-C11) ``language_fields``.

    C11 e1 (R-261) refuses ``retrieval.mode auto`` unless ``language_fields`` is ``required`` with
    a listed planner identity and a ``judge`` second reader, and the composed overlays (the
    byte-frozen route-A stacks) carry none. The pinned digests describe the composition without
    those keys, so a labelled test double admits it for validation only and the settings that
    leave this function keep the composition's own ``language_fields`` (``model_copy`` never
    re-validates). A composition with no ``auto`` path is validated unchanged.
    """

    pipeline = raw.get("generation_pipeline") or {}
    references = (raw.get("correction") or {}).get("references") or {}
    reaches_admission = (
        pipeline.get("enabled") and pipeline["retrieval"]["mode"] == "auto"
    ) or references.get("mode") == "auto"
    # Decision 1011: the byte-frozen overlays move roles to Claude and turn references on; the
    # role bindings follow the fields they now read (test-only, no overlay byte changes), and the
    # reference check loads on the audit stage while the frozen stage name is put back after.
    if not reaches_admission:
        frozen_stage = move_reference_check_off_cloud_stage(raw)
        bind_used_roles(raw)
        settings = RuntimeSettings.model_validate(raw)
        return restore_reference_check_stage(settings, frozen_stage)  # type: ignore[no-any-return]
    own = copy.deepcopy(raw["requirement_planner"]["language_fields"])
    with_generation_admission(raw)
    frozen_stage = move_reference_check_off_cloud_stage(raw)
    bind_used_roles(raw)
    settings = RuntimeSettings.model_validate(raw)
    planner = settings.requirement_planner
    assert planner is not None
    return restore_reference_check_stage(  # type: ignore[no-any-return]
        settings.model_copy(
            update={
                "requirement_planner": planner.model_copy(
                    update={"language_fields": LanguageFieldsSettings.model_validate(own)}
                )
            }
        ),
        frozen_stage,
    )


def canonical_sha256(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def historical_composition_payload(key: str, settings: RuntimeSettings) -> dict[str, Any]:
    """Replay the candidate check and the effective changes of the Haiku arm overlay."""
    _, overlays = COMPOSITIONS[key]
    arm = "claude-haiku-primary-arm" in overlays
    payload = restore_pre_755(
        restore_pre_760(
            restore_pre_n7gen1_prompt_contract(runtime_settings_identity_payload(settings))
        )
    )
    generation_override = "route-a-generation" in overlays
    if arm and generation_override:
        # This later overlay already supplied 8 before decisions 672-674.
        assert payload["claude"]["escalation"]["budget"]["max_calls_per_job"] == 8
    restore_pre_672_candidate_check(
        payload, previous_claude_cap=3 if arm and not generation_override else None
    )
    if arm:
        restore_pre_676_attesters(payload)
    if generation_override:
        # 3644d8c7 raised the route-a-generation auto-bundle client bound 1 MiB -> 8 MiB.
        restore_pre_3644d8c7_bundle_bound(payload)
        # Decision 1071 raised the same overlay's caller limit 90.0 -> 105.0.
        restore_pre_1071_caller_limit(payload)
    # coldstart (decision 1075) added the catalogue wait and the deadlines that hold it.
    restore_pre_coldstart_deadlines(payload)
    # poolfix added the caller's retry interval to every route-A block (committed value checked).
    restore_pre_poolfix_retry_leaves(payload)
    # c13le fix 1 (ruling S9) deleted the concept-selection ``repair_attempts`` pin (always 0);
    # a composition without route A has no selection block and is unchanged.
    restore_pre_c13le_concept_repair(payload)
    # Decisions 929, 930 added three required leaves; their values are checked as they go.
    restore_pre_929_930_count_leaves(payload)
    # b1fix added the opt-in verifier capture and prompt text record leaves (both off).
    restore_pre_b1fix_capture_leaves(payload)
    # Decision 945 added the required second-look block (committed off; value checked).
    restore_pre_945_second_look(payload)
    return payload


def restore_historical_h200_concept_retrieval(key: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Recover the H200 overlay value in the pre-transfer and earlier replay stages."""
    restore = REPIN_638_FIXTURE["composition_restore"]
    profile = key.split("+", 1)[0]
    if profile != "linux-h200" or key not in restore["keys"]:
        return payload
    concepts = payload["merged_vlm"]["concepts"]
    archived = concepts.get("retrieval_seconds")
    # This historical snapshot used the generic 8 GB overlay. The older H200 pin used its override.
    if type(archived) is not float or archived != 150.0:
        raise ValueError("historical merged_vlm.concepts.retrieval_seconds must be 150.0")
    concepts["retrieval_seconds"] = restore["witness"][profile]["retrieval_seconds"]
    return payload


@pytest.mark.parametrize("key", ["dev+arm412", "linux-h200+bare"])
def test_historical_h200_concept_retrieval_restore_is_scoped(key: str) -> None:
    payload = {"merged_vlm": {"concepts": {"retrieval_seconds": 150.0}}}
    assert restore_historical_h200_concept_retrieval(key, payload) == {
        "merged_vlm": {"concepts": {"retrieval_seconds": 150.0}}
    }


@pytest.mark.parametrize("archived", [20.0, 150, None])
def test_historical_h200_concept_retrieval_refuses_changed_archive(archived: object) -> None:
    payload = {"merged_vlm": {"concepts": {"retrieval_seconds": archived}}}
    with pytest.raises(ValueError, match=r"retrieval_seconds must be 150\.0"):
        restore_historical_h200_concept_retrieval("linux-h200+arm412", payload)


def _revert_h200_27b_selection(payload: dict[str, Any]) -> None:
    """Put the Qwen3.5-2B selection back into an identity payload of the H200 profile."""

    two_b = APPROVED_VLM_GGUF_IDENTITIES[APPROVED_QWEN_MODEL_ID]
    payload["verification"]["model_id"] = two_b.model_id
    payload["verification"]["independence_scope"] = "trust_all"
    vision = payload["vision"]
    model_dir = f"./models/{two_b.model_id}"
    vision.update(
        model_alias=two_b.model_id,
        artifact_repository=two_b.repository,
        artifact_revision=two_b.revision,
        gguf_filename=two_b.model_filename,
        gguf_sha256=two_b.model_sha256,
        mmproj_filename=two_b.projector_filename,
        mmproj_sha256=two_b.projector_sha256,
        artifact_manifest_path=f"{model_dir}/.artifact-manifest.json",
        gguf_model_path=f"{model_dir}/{two_b.model_filename}",
        mmproj_path=f"{model_dir}/{two_b.projector_filename}",
    )
    vision["resources"]["gpu_vram_budget_bytes"] = {0: 3221225472}
    vision["resources"]["ram_budget_bytes"] = 4294967296
    for provider in payload["vlm"]["providers"].values():
        provider.update(
            family=two_b.family,
            variant=two_b.variant,
            model_id=two_b.model_id,
            artifact_repository=two_b.repository,
            artifact_revision=two_b.revision,
            artifact_hashes={"checkpoint": two_b.model_sha256, "projector": two_b.projector_sha256},
        )


@pytest.mark.parametrize("key", sorted(COMPOSITIONS))
def test_the_resolved_settings_digest_of_each_pinned_composition_is_unchanged_but_for_the_rename(
    key: str,
) -> None:
    settings = composition(key)
    # Decision 638: MERGED_DIGESTS pin the A1 (eba0ce82) tree; the listed moves alone rebuild
    # that tree's payload from the current one, whose identity is the row's ``new``.
    current = historical_composition_payload(key, settings)
    assert canonical_sha256(current) == repin_row("a1", key)["new"]
    branch = pre_638(current, "a1", key)
    assert canonical_sha256(branch) == MERGED_DIGESTS[key]
    restored = retired_a1_payload(branch)
    assert canonical_sha256(restored) == _A1_COMPOSITION_IDENTITIES[key]["baseline_serialization"]
    assert (
        _DECLARED_PRE_A1_MERGED_DIGESTS[key] == (_A1_COMPOSITION_IDENTITIES[key]["declared_pre_a1"])
    )
    prior = restore_historical_h200_concept_retrieval(
        key,
        without_store_transfer_reader(restored),  # type: ignore[no-untyped-call]
    )
    assert canonical_sha256(prior) == _PRE_TRANSFER_MERGED_DIGESTS[key]

    # MERGE-VLMN: the config-cleanup A1 grant leaf is the only key on top of the R1 digests.
    payload = restore_historical_h200_concept_retrieval(
        key,
        without_fixture_plan(retired_a1_payload(branch)),  # type: ignore[no-untyped-call]
    )
    # T-FOLD-RISKS (decision 562): the fold check (off) is the very last leaf; deleting it
    # reproduces the pins of the tree before the fold-risks merge.
    planner = payload.get("requirement_planner")
    if planner is not None:
        assert planner["edit_fold_check"]["mode"] == "off"
        del planner["edit_fold_check"]
    assert canonical_sha256(payload) == PRE_FOLD_DIGESTS[key]
    # Decision 567 (R-267): the three required ``admission.prompt_text_hold_*`` keys (32,
    # 4194304, 3600.0) are the last keys; deleting them reproduces the pins before them.
    admission = payload["generation_pipeline"]["admission"]
    assert [admission[key_] for key_ in _HOLD_KEYS] == [32, 4_194_304, 3_600.0]
    for key_ in _HOLD_KEYS:
        del admission[key_]
    assert canonical_sha256(payload) == PRE_PROMPT_TEXT_HOLD_DIGESTS[key]
    # T-VLM-GAPS-1B (decision 555 part 1B): the required ``reference_verification.
    # max_calls_per_job`` (null) and the ``sam_concept`` row of the Claude inference table are the
    # last keys; deleting both reproduces the pins before them.
    if payload.get("generation_pipeline") is not None:
        verification = payload["generation_pipeline"]["retrieval"]["reference_verification"]
        assert verification["max_calls_per_job"] is None
        del verification["max_calls_per_job"]
    assert "sam_concept" in payload["claude"]["role_inference"]
    del payload["claude"]["role_inference"]["sam_concept"]
    # T-VLM-GAPS-1A (decision 555 part 1A): the enhancement provider (local) is the last key.
    assert payload["vlm"]["enhancement"]["provider_id"] == "local"
    del payload["vlm"]["enhancement"]["provider_id"]
    # T-VLM-GAPS-1A fix round 1 (decision 457): the two required limit leaves (explicit null) are
    # the keys after it; deleting both reproduces the pins before them.
    assert payload["vlm"]["enhancement"]["gemini_max_calls_per_job"] is None
    del payload["vlm"]["enhancement"]["gemini_max_calls_per_job"]
    # An inert (``off``) references block is omitted from the identity payload, so it may be absent.
    references = payload["correction"].get("references")
    if references is not None:
        assert references["judge_max_calls_per_job"] is None
        del references["judge_max_calls_per_job"]

    # T-VL-EMBED (decision 558): the required ``knowledge.image_channel`` key (explicit null) is
    # the last key; deleting it reproduces the pins of every older table below.
    assert payload["knowledge"]["image_channel"] is None
    del payload["knowledge"]["image_channel"]
    # Decision 560: the committed embedding binding (Qwen3-VL-Embedding-2B, port 8099) is put
    # back to the 0.6B one (family, model, backend revision, port) for the same older tables.
    revert_vl_binding_payload(payload)
    # T-SCHEMA-DIAG (decision 551): the required planner capture leaf (off, a ``runs/`` directory)
    # is the last key of every composition that has a planner.
    if planner is not None:
        # T-AUDIT-NEUTRAL (decision 555): the audit provider (local) and the audit capture leaf
        # (off) are the last keys; deleting both reproduces the pins of decision 551.
        assert planner["audit_provider_id"] == "local"
        assert planner["audit_failure_capture"]["enabled"] is False
        del planner["audit_provider_id"], planner["audit_failure_capture"]
        assert planner["schema_failure_capture"]["enabled"] is False
        del planner["schema_failure_capture"]
    # T-RETRIEVAL-UNTRUSTED (decisions 531, 532): the required untrusted-ledger block is the last
    # key; deleting it reproduces the digest the composition had before it.
    del payload["generation_pipeline"]["retrieval"]["untrusted_ledger"]
    # T-V20-ENH (decision 547): the required ledger-recheck switch (false) is deleted here too, so
    # the PRE_UNTRUSTED digests below are the ones before both keys.
    del payload["generation_pipeline"]["enhancement"]["claude_ledger_recheck"]
    assert canonical_sha256(payload) == PRE_UNTRUSTED_DIGESTS[key]
    # Decision 540: the per-role inference table and the 16384 cap are the only other keys.
    _revert_decision_540(payload)
    del payload["claude"]["escalation"]["primary_vlm_arm"]["granted_roles"]
    # Merge of 56b41863: the image-transfer blocks and the 2026-11 month key are the only other
    # keys on top of the R1 digests.
    del payload["vision"]["image_transfer"]
    del payload["claude"]["image_transfer"]
    del payload["claude"]["escalation"]["budget"]["usd"]["monthly_credit_usd"]["2026-11"]
    # Merge of 84d244db: the output-size block is the only other key.
    pipeline = payload.get("generation_pipeline")
    if pipeline is not None:
        del pipeline["output_size"]
        # R3-REFVERIFY-V02: the required template_id is the only other key (decision 315).
        del pipeline["retrieval"]["reference_verification"]["template_id"]
        # R3-REFVERIFY-B (decisions 454, 477): the required provider_id and max_refills_per_concept
        # are the only other keys; dropping both reproduces the pre-change pin exactly.
        del pipeline["retrieval"]["reference_verification"]["provider_id"]
        del pipeline["retrieval"]["reference_verification"]["max_refills_per_concept"]
    # Decision 476: the deployment cap 3 (was 1) is the only other key.
    assert payload["execution"]["max_extra_vlm_calls"] == 3
    payload["execution"]["max_extra_vlm_calls"] = 1
    if pipeline is not None:
        assert pipeline["correction"]["max_extra_vlm_calls"] == 3
        pipeline["correction"]["max_extra_vlm_calls"] = 1
    # R3-VLMN-R3 A4 (decision 479): dev.yaml's diagnostic inline bound moved 20971520 -> 20000000
    # (the API's "20MB" read as decimal); it is the only other key on top of the R1 digests.
    diagnostic = payload.get("vlm_diagnostic")
    if diagnostic is not None:
        assert diagnostic["max_total_image_bytes"] == 20_000_000
        diagnostic["max_total_image_bytes"] = 20_971_520
    # Decision 479 (follow-up): the required ``trust_env`` of the Gemini editor, planner fallback
    # and diagnostic blocks is the other key on top of the R1 digests (value false everywhere).
    for transport_block in (
        (payload.get("editor") or {}).get("gemini"),
        (payload.get("requirement_planner") or {}).get("gemini_fallback"),
        diagnostic,
    ):
        if transport_block is not None:
            assert transport_block.pop("trust_env") is False
    # R3-CONFIG-499: the permissive rights class and the labelled partial result (true, was
    # empty/false) are the other keys on top of the R1 digests.
    assert payload["knowledge"]["index"]["rights_class_uses"]
    payload["knowledge"]["index"]["rights_class_uses"] = {}
    assert payload["policy"]["allow_partial_result"] is True
    payload["policy"]["allow_partial_result"] = False
    if pipeline is not None:
        assert pipeline["correction"]["permissions"]["partial_result"] is True
        pipeline["correction"]["permissions"]["partial_result"] = False
    # R3-PLACE-502 (decision 502): the required post-edit verification block is the last key.
    del payload["correction"]["review"]["automatic_add"]["post_edit_verification"]
    # T-R259 (decision 512): the required change-kind ceilings (deployment policy and, with a
    # generation pipeline, the correction handoff) are the other keys on top of the R1 digests.
    del payload["policy"]["change_kind_ceiling"]
    if pipeline is not None:
        del pipeline["correction"]["permissions"]["change_kind_ceiling"]
    # T-AUTO-GAPS D1 (R-260): the required clarification block is the last correction key.
    del payload["correction"]["clarification"]
    # R3-AUTO-B1 (R-028, decision 512): the required pixel-metric parameters block.
    del payload["correction"]["global_structure"]
    # R3-FEATURES-E1: the reference long sides and the three declared-off request blocks.
    if pipeline is not None:
        del pipeline["reference_send"]["reference_long_side"]
        for name in ("request_images", "place_identity", "variant_selection"):
            del pipeline[name]
        # R3-FEATURES-E3 (decision 342): the required likeness block.
        del pipeline["likeness"]
        # T-E2f QA fix (decisions 315, 514): the required model-memory block (mode off) is the last.
        del pipeline["model_memory_pass"]
    for route in (payload.get("editor") or {}).get("openai_images_routes", {}).values():
        route.pop("reference_long_side", None)
    if key.startswith("linux-h200"):
        _revert_h200_27b_selection(payload)
    assert canonical_sha256(payload) == POST_R1_DIGESTS[key]

    # Reverse the three R1 edits (and only those) and the R0 digest must come back.
    old_verifier = {"local": "qwen", "claude": "claude-api"}
    payload["verification"]["provider_id"] = old_verifier[payload["verification"]["provider_id"]]
    del payload["verification"]["attesting_providers"]
    if pipeline is not None and pipeline["retrieval"].get("concept_selection") is not None:
        block = pipeline["retrieval"]["concept_selection"]
        block["provider_id"] = {"local": "vlm-role", "claude": "claude-api"}[block["provider_id"]]
    assert canonical_sha256(payload) == PRE_R1_DIGESTS[key]


@pytest.mark.parametrize("key", ["dev+base439", "dev+pc_r1", "dev+pc_r2"])
def test_the_439_and_451_stacks_resolve_to_the_primary_claude_arm_and_attest_nothing(
    key: str,
) -> None:
    settings = composition(key)
    arm = settings.claude.escalation.primary_vlm_arm  # type: ignore[union-attr]
    assert arm.authorizing_decision == ("439" if key == "dev+base439" else "451")
    assert arm.arm_id and arm.max_window_calls
    historical = historical_composition_payload(key, settings)
    historical_attesters = tuple(historical["verification"]["attesting_providers"])
    assert (settings.verification.provider_id, settings.verification.attesting_providers) == (
        "claude",
        ("local", "claude"),
    )
    from image_correction.verifier_attestation import verifier_may_attest

    assert verifier_may_attest(
        settings.verification.provider_id, settings.verification.attesting_providers
    )
    assert not verifier_may_attest(settings.verification.provider_id, historical_attesters)


# --- the registry ------------------------------------------------------------------------------


def test_the_registry_has_one_row_per_current_id_and_each_has_a_factory() -> None:
    assert tuple(VLM_PROVIDERS) == PROVIDER_IDS
    assert [row.provider_id for row in VLM_PROVIDERS.values()] == list(PROVIDER_IDS)
    assert VLM_PROVIDERS["local"].cloud is False and VLM_PROVIDERS["local"].metered is False
    assert VLM_PROVIDERS["claude"].cloud is True and VLM_PROVIDERS["claude"].metered is True
    assert VLM_PROVIDERS["local"].factory is not None
    assert VLM_PROVIDERS["claude"].factory is not None
    assert VLM_PROVIDERS["gemini"].factory is not None
    assert VLM_PROVIDERS["openai"].factory is not None
    assert VLM_PROVIDERS["openai"].cloud and VLM_PROVIDERS["openai"].metered
    with pytest.raises(TypeError):
        VLM_PROVIDERS["x"] = VLM_PROVIDERS["local"]  # type: ignore[index]


def test_the_registry_refuses_a_family_without_a_factory_and_never_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = dict(VLM_PROVIDERS)
    rows["gemini"] = ProviderEntry("gemini", cloud=True, metered=True, factory=None)
    monkeypatch.setattr(vlm_providers, "VLM_PROVIDERS", MappingProxyType(rows))
    build = ProviderBuild(model_id="m", call_prefix="p")
    with pytest.raises(ProviderSetupError, match=UNAVAILABLE_CODE):
        provider_from_registry("gemini", SimpleNamespace(), build)


@pytest.mark.parametrize("retired", RETIRED)
def test_the_registry_refuses_a_retired_spelling_and_does_not_map_it(retired: str) -> None:
    with pytest.raises(LegacyProviderIdError, match=LEGACY_ID_CODE):
        provider_entry(retired)
    with pytest.raises(LegacyProviderIdError):
        provider_from_registry(
            retired, SimpleNamespace(), ProviderBuild(model_id="m", call_prefix="p")
        )


@pytest.mark.parametrize("value", [*NEITHER, None, 3])
def test_the_registry_refuses_an_unknown_id(value: object) -> None:
    with pytest.raises(ProviderIdError, match=UNKNOWN_ID_CODE):
        provider_entry(value)


def test_the_claude_family_needs_its_profile_ledger_and_role_and_does_not_become_local() -> None:
    from image_correction.claude_capabilities import ClaudeSetupError

    resolved = SimpleNamespace(settings=SimpleNamespace(claude=None))
    with pytest.raises(ClaudeSetupError):
        provider_from_registry(
            "claude", resolved, ProviderBuild(model_id="m", call_prefix="p", vlm_stage="planner")
        )


def test_the_local_family_needs_its_stage_and_planner_and_does_not_become_claude() -> None:
    resolved = SimpleNamespace(settings=SimpleNamespace(requirement_planner=None))
    with pytest.raises(ProviderSetupError):
        provider_from_registry(
            "local", resolved, ProviderBuild(model_id="m", call_prefix="p", claude_role="planner")
        )


# --- the planner vocabulary (decision 456) --------------------------------------------------------


def test_the_planner_kinds_and_methods_use_the_current_ids() -> None:
    assert LOCAL_PLANNER_PROVIDER_ID == "local"
    assert PlannerProviderKind.LOCAL.value == ExtractionMethod.LOCAL.value == "local"
    assert PlannerProviderKind.GEMINI.value == ExtractionMethod.GEMINI.value == "gemini"
    assert PlannerProviderKind.CLAUDE.value == ExtractionMethod.CLAUDE.value == "claude"
    assert not any(hasattr(PlannerProviderKind, name) for name in ("QWEN", "GEMINI_FLASH_LITE"))
    assert not any(hasattr(ExtractionMethod, name) for name in ("QWEN", "GEMINI_FLASH_LITE"))


@pytest.mark.parametrize("enum", [PlannerProviderKind, ExtractionMethod])
@pytest.mark.parametrize(
    ("stored", "member"),
    [("qwen", "LOCAL"), ("gemini_flash_lite", "GEMINI"), ("claude-api", "CLAUDE")],
)
def test_a_stored_planner_value_reads_through_the_alias_table(
    enum: Any, stored: str, member: str
) -> None:
    assert enum(stored) is enum[member]
    assert enum[member].value == stored_provider_id(stored)


@pytest.mark.parametrize("enum", [PlannerProviderKind, ExtractionMethod])
@pytest.mark.parametrize("value", ["Qwen", "vlm", "gemini ", "", "gemini-flash-lite-planner"])
def test_an_unknown_planner_value_is_refused(enum: Any, value: str) -> None:
    with pytest.raises(ValueError):
        enum(value)


def ledger_with_producers(providers: list[str]) -> Any:
    """A labelled double: only the fields ``planner_provider_label`` reads."""

    return SimpleNamespace(
        requirements=[
            SimpleNamespace(source=SimpleNamespace(provider_id=item)) for item in providers
        ],
        planner_attempts=(),
    )


def test_a_stored_claude_api_ledger_still_counts_as_the_claude_producer() -> None:
    assert planner_provider_label(ledger_with_producers(["claude-api"])) == "claude_haiku"
    assert planner_provider_label(ledger_with_producers(["claude"])) == "claude_haiku"
    assert planner_provider_label(ledger_with_producers(["claude-api", "claude"])) == "claude_haiku"
    assert planner_provider_label(ledger_with_producers(["qwen-requirement-planner"])) == "local"
    assert planner_provider_label(ledger_with_producers(["local", "claude"])) == "mixed"


def test_the_gemini_planner_descriptor_names_the_provider_and_a_configured_model() -> None:
    from image_correction.requirement_runtime import _gemini_descriptor

    descriptor = _gemini_descriptor("gemini-3.1-flash-lite")
    assert descriptor.provider_id == "gemini"
    assert descriptor.provider_kind is PlannerProviderKind.GEMINI
    assert descriptor.model_id == "gemini-3.1-flash-lite"


def _route(provider_id: str) -> dict[str, Any]:
    return {"kind": "claude", "claude": {"provider_id": provider_id, "model_id": "m"}}


@pytest.mark.parametrize("retired", ["qwen", "claude-api"])
def test_a_report_route_naming_a_retired_id_is_refused_with_the_requalification_code(
    retired: str,
) -> None:
    from image_correction.count_qualification import (
        REQUALIFICATION_CODE,
        CountQualificationError,
        refuse_stale_route,
    )

    assert REQUALIFICATION_CODE == "count_route_requalification_required"
    with pytest.raises(CountQualificationError, match=REQUALIFICATION_CODE) as raised:
        refuse_stale_route(_route(retired), what="the bound report")
    assert retired in str(raised.value)
    nested = {"kind": "agreement", "agreement": {"members": {"vlm": _route(retired)}}}
    with pytest.raises(CountQualificationError, match=REQUALIFICATION_CODE):
        refuse_stale_route(nested, what="member report vlm")


@pytest.mark.parametrize("current", ["local", "claude", "gemini", "unknown", ""])
def test_a_report_route_naming_a_current_or_unknown_id_is_not_a_stale_route(current: str) -> None:
    from image_correction.count_qualification import refuse_stale_route

    refuse_stale_route(_route(current), what="the bound report")


def test_a_stored_verification_provenance_keeps_its_spelling_and_unknown_ids_are_refused() -> None:
    from pydantic import TypeAdapter

    from image_correction.visual_verifier import StoredVerifierProviderId

    adapter = TypeAdapter(StoredVerifierProviderId)
    # Decision 526: ``gemini`` is a verifier provider; its retired planner spelling resolves to
    # it on the read side like every other alias.
    for spelling in ("qwen", "claude-api", "local", "claude", "gemini", "gemini_flash_lite"):
        assert adapter.validate_python(spelling) == spelling
    for invalid in ("Gemini", "gemini ", "gemini_vlm", "Claude", "claude ", "", 7, None):
        with pytest.raises(ValidationError):
            adapter.validate_python(invalid)
