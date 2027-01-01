"""R3-VLM-NEUTRAL R0/R1: which verifier provider may attest is a closed table plus a profile list.

Fail-closed invariant under test: a verifier report attests (or is even bound) only when its
provider id is exactly one the table knows AND the profile's ``verification.attesting_providers``
lists it; any other value, spelling, type or ``None`` has no rule, composes no verifier, binds no
report and attests nothing. A COUNT row still attests only through a bound qualification report.
CPU only, labelled doubles, no socket (``no_network``), nothing here is live evidence.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind
from image_correction.claude_settings import CLAUDE_PROVIDER_ID
from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    resolve_runtime_settings,
)
from image_correction.generation_acceptance import (
    GenerationAcceptanceError,
    GenerationCountGate,
    _count_row_attested,
    judge_candidate,
)
from image_correction.generation_pipeline import StageFailureError
from image_correction.generation_pipeline_runtime import (
    build_production_stages,
    generation_count_gate,
)
from image_correction.verifier_attestation import (
    VERIFIER_PROVIDER_RULES,
    UnknownVerifierProviderError,
    VerifierProviderRule,
    require_verifier_provider,
    verifier_may_attest,
    verifier_provider_rule,
)
from image_correction.visual_verifier import VisualVerifier, VisualVerifierError
from image_correction.vlm_backends import bound_backend
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT
from tests.unit.test_count_routes import _generation_route
from tests.unit.test_generation_verifier_select import (  # noqa: F401 (no_merged_step fixture)
    composed,
    load,
    no_merged_step,
    overlay_payload,
    requirement_runtime_of,
    verifier_payload,
)

pytestmark = pytest.mark.usefixtures("no_network")

# Spellings and types that must never reach a rule: case, whitespace, separators, other family
# names, homoglyphs (Cyrillic o, full-width letters), control characters, empty text.
UNNAMED = [
    "",
    "Local",
    "LOCAL",
    " local",
    "local ",
    "local\n",
    "local\x00",
    "l" + chr(0x43E) + "cal",  # Cyrillic small o
    "".join(chr(0xFF00 + ord(letter) - 0x20) for letter in "local"),  # full-width letters
    "Qwen",
    "QWEN",
    " qwen",
    "qwen ",
    "qwen\x00",
    "Claude",
    "claude ",
    "claude\x00",
    "Claude-API",
    "claude_api",
    "claude-api ",
    "claude-api\x00",
    "claude-ap" + chr(0x131),  # dotless i
    "Gemini",
    "GEMINI",
    " gemini",
    "gemini ",
    "gemini\n",
    "gemini\x00",
    "g" + chr(0x435) + "mini",  # Cyrillic small ie
    "gemini_vlm",
    "gemini-api",
    "openai-compatible",
    "vlm-role ",
    "codex",
]
NOT_TEXT: list[Any] = [None, 0, 1.5, True, b"local", ("local",), ["local"], object()]
# The retired spellings a stored record may still carry, and the current id each one means.
STORED = {
    "qwen": "local",
    "vlm-role": "local",
    "claude-api": "claude",
    "gemini_flash_lite": "gemini",
}
LISTED = ("local",)


class _EqualStr(str):
    """A ``str`` subclass that compares and hashes like ``local`` (it must still be refused)."""

    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return other == "local"

    def __hash__(self) -> int:
        return hash("local")


# --- the table ------------------------------------------------------------------------------


def test_the_table_names_the_four_providers_with_a_verifier_and_cannot_be_edited() -> None:
    assert set(VERIFIER_PROVIDER_RULES) == {"local", "claude", "gemini", "openai"}
    assert CLAUDE_PROVIDER_ID == "claude"
    assert VERIFIER_PROVIDER_RULES["local"] == VerifierProviderRule(False, "local_live")
    assert VERIFIER_PROVIDER_RULES["claude"] == VerifierProviderRule(True, "claude_live")
    assert VERIFIER_PROVIDER_RULES["gemini"] == VerifierProviderRule(True, "gemini_live")
    assert VERIFIER_PROVIDER_RULES["openai"] == VerifierProviderRule(True, "openai_live")
    assert isinstance(VERIFIER_PROVIDER_RULES, MappingProxyType)
    with pytest.raises(TypeError):
        rule = VerifierProviderRule(True, "claude_live")
        VERIFIER_PROVIDER_RULES["other"] = rule  # type: ignore[index]
    with pytest.raises(dataclasses.FrozenInstanceError):
        VERIFIER_PROVIDER_RULES["claude"].cloud = False  # type: ignore[misc]


@pytest.mark.parametrize("provider", [*UNNAMED, *NOT_TEXT, _EqualStr("local")])
def test_an_unnamed_provider_has_no_rule_and_never_attests(provider: object) -> None:
    assert verifier_provider_rule(provider) is None
    # Not even a profile that lists the very same spelling lets an unknown provider attest.
    assert verifier_may_attest(provider, (provider,)) is False
    assert verifier_may_attest(provider, LISTED) is False
    with pytest.raises(UnknownVerifierProviderError):
        require_verifier_provider(provider)


def test_the_named_providers_attest_only_when_the_profile_lists_them() -> None:
    assert verifier_may_attest("local", ("local",)) is True
    assert verifier_may_attest("local", ()) is False
    assert verifier_may_attest("local", None) is False
    assert verifier_may_attest("claude", ("local",)) is False
    assert verifier_may_attest("claude", ("local", "claude")) is True
    assert require_verifier_provider("claude").cloud is True
    assert require_verifier_provider("local").cloud is False


def test_gemini_attests_only_when_the_profile_lists_it_and_never_by_another_spelling() -> None:
    # Decision 526: the Gemini edit verifier is a named provider; listing is still required.
    assert verifier_provider_rule("gemini") is VERIFIER_PROVIDER_RULES["gemini"]
    assert verifier_may_attest("gemini", ("local",)) is False
    assert verifier_may_attest("gemini", ()) is False
    assert verifier_may_attest("gemini", ("local", "claude")) is False
    assert verifier_may_attest("gemini", ("local", "claude", "gemini")) is True
    # The route-A planner's window id is not a verifier provider id.
    assert verifier_may_attest("gemini_vlm", ("gemini_vlm", "gemini")) is False
    assert require_verifier_provider("gemini").cloud is True


@pytest.mark.parametrize(("stored", "current"), sorted(STORED.items()))
def test_a_stored_retired_spelling_resolves_to_the_current_rule_on_the_read_side(
    stored: str, current: str
) -> None:
    assert verifier_provider_rule(stored) is VERIFIER_PROVIDER_RULES[current]
    assert verifier_may_attest(stored, (current,)) is True
    assert verifier_may_attest(stored, ()) is False


KNOWN = ["local", "claude", "gemini", "qwen", "claude-api", "vlm-role", "gemini_flash_lite"]


@given(st.one_of(st.text(), st.sampled_from(KNOWN), st.none(), st.integers(), st.binary()))
def test_property_only_the_exact_spellings_have_a_rule_and_only_a_listed_one_attests(
    value: object,
) -> None:
    has_rule = type(value) is str and value in KNOWN
    assert (verifier_provider_rule(value) is not None) == has_rule
    attests = type(value) is str and value in ("local", "qwen", "vlm-role")
    assert verifier_may_attest(value, ("local",)) is attests
    assert verifier_may_attest(value, ()) is False


# --- the production gate: the profile drives it through the table ---------------------------------


def _with_provider(
    resolved: ResolvedRuntimeSettings, provider: str, attesting: tuple[str, ...] = LISTED
) -> ResolvedRuntimeSettings:
    """Drift the actual generation selector and its legacy projection, after validation.

    Updating only the edit-side legacy field would leave the generation backend unchanged in
    a combined profile. Give the drifted role a separate backend so other roles stay intact.
    """

    original = resolved.settings
    backend = bound_backend(original, "generation_verifier")
    assert backend is not None and original.vlm_backends is not None
    assert original.vlm_role_backends is not None
    assert original.named_generation_verification is None
    verification = original.generation_verification.model_copy(
        update={"provider_id": provider, "attesting_providers": attesting}
    )
    settings = original.model_copy(
        update={
            "verification": verification,
            "vlm_backends": original.vlm_backends
            | {"drifted_verifier": backend.model_copy(update={"provider": provider})},
            "vlm_role_backends": original.vlm_role_backends.model_copy(
                update={"generation_verifier": "drifted_verifier"}
            ),
        }
    )
    assert settings.generation_verification.provider_id == provider
    return dataclasses.replace(resolved, settings=settings)


@pytest.mark.parametrize("provider", [*UNNAMED, "claude", "gemini"])
def test_the_production_gate_attests_nothing_for_any_provider_but_a_listed_one(
    provider: str,
) -> None:
    resolved = resolve_runtime_settings(load(verifier_payload()), ROOT)
    gate = generation_count_gate(_with_provider(resolved, provider))
    # ``claude`` is known but unlisted; every other value is unknown: none may attest.
    assert gate.verifier_may_attest is False


def test_the_production_gate_still_attests_for_the_listed_local_provider() -> None:
    raw = overlay_payload(claude_verifier=False)
    raw["verification"]["attesting_providers"] = list(LISTED)
    resolved = resolve_runtime_settings(load(raw), ROOT)
    assert resolved.settings.generation_verification.provider_id == "local"
    gate = generation_count_gate(resolved)
    assert gate.verifier_may_attest is True
    assert gate.primary_claude_arm is False
    assert gate.attesting_providers == LISTED


def test_a_profile_that_lists_claude_lets_the_claude_verifier_attest_under_the_same_rules() -> None:
    raw = verifier_payload()
    raw["verification"]["attesting_providers"] = ["local", "claude"]
    resolved = resolve_runtime_settings(load(raw), ROOT)
    assert resolved.settings.generation_verification.provider_id == "claude"
    gate = generation_count_gate(resolved)
    assert gate.verifier_may_attest is True
    # It is still the profile-selected primary Claude arm: an unescalated report may be bound.
    assert gate.primary_claude_arm is True
    assert gate.enforcement == "qualified_route"


def test_the_historical_primary_claude_arm_stack_is_refused_at_load() -> None:
    # Replay the historical local-only list after decision 676 changed the active example. Since
    # decision 1011 a bound verifier the profile does not list as an attester is refused at load
    # (it used to load and attest nothing).
    raw = verifier_payload()
    raw["verification"]["attesting_providers"] = list(LISTED)
    with pytest.raises(ValueError, match="vlm_backend_attest_unlisted"):
        load(raw)


@pytest.mark.usefixtures("no_merged_step")
@pytest.mark.parametrize(
    "provider", ["Gemini", "gemini_vlm", "Qwen", "qwen", "claude-api", "vlm-role", "Local", ""]
)
def test_an_unnamed_provider_composes_no_verifier_and_never_the_local_one(
    project_tmp: Path, provider: str
) -> None:
    resolved, ledger = composed(project_tmp, overlay_payload(claude_verifier=False))

    with pytest.raises(StageFailureError) as raised:
        build_production_stages(
            _with_provider(resolved, provider), requirement_runtime=requirement_runtime_of(ledger)
        )

    assert raised.value.code == "verifier_provider_unsupported"


@pytest.mark.parametrize("provider", ["gemini", "qwen ", "Local", "qwen", "vlm-role"])
def test_the_load_time_validator_refuses_an_unnamed_or_retired_provider(provider: str) -> None:
    raw = verifier_payload()
    raw["verification"]["provider_id"] = provider
    with pytest.raises(ValueError):
        load(raw)


@pytest.mark.parametrize(
    "provider", ["Gemini", "gemini_vlm", "Qwen", "qwen", "claude-api", "vlm-role", "Local", ""]
)
def test_the_loader_refuses_an_unnamed_generation_backend(provider: str) -> None:
    raw = verifier_payload()
    name = raw["vlm_role_backends"]["generation_verifier"]
    raw["vlm_backends"][name]["provider"] = provider
    with pytest.raises(ValueError, match=r"vlm_backends\.provider"):
        RuntimeSettings.model_validate(raw)


# --- acceptance: a report of an unnamed provider is never bound and never attests ----------------


def _count_case() -> tuple[Any, Any, Any, Any, Any, str]:
    from image_correction.language_fields import CountReading
    from image_correction.observation_verify import GEN_SCOPED_REVISION
    from tests.unit.generation_acceptance_doubles import (
        count_ledger,
        generation_candidate,
        make_report,
    )

    # A generation count row attests only when its reading carries a resolved scope.
    reading = CountReading("total", 2, None, "single", False, "horses", scope="main_subject")
    # Only the two-row shape (one entity, one dependent count) is measured.
    prompt, ledger = count_ledger(
        "Two horses.",
        (("entity", "horses"), ("count", "Two horses")),
        readings={1: reading},
        tags=("en",),
    )
    candidate = generation_candidate()
    report = make_report(
        ledger,
        candidate,
        original_prompt=prompt,
        counts={"r1": {"requested_form": "exactly", "requested_number": 2, "counted": 2}},
    )
    count_ids = [item.id for item in ledger.requirements if item.kind is RequirementKind.COUNT]
    assert count_ids
    row = next(item for item in report.payload.checks if item.requirement_id == count_ids[0])
    # The generation qualification admits only the scoped revision on the measured runtime;
    # every gate of this file is the embedded `vlm` route, whose reports carry no cloud
    # runtime revision. Without these two, every "never attests" case would pass for the
    # wrong reason.
    measured = report.provenance.model_copy(
        update={
            "prompt_revision": GEN_SCOPED_REVISION,
            "verifier_runtime_revision": None,
        }
    )
    report = report.model_copy(update={"provenance": measured})
    return prompt, ledger, candidate, report, row.count, count_ids[0]


def _route_of(report: Any, provider: str) -> Any:

    return _generation_route(report, provider_id=provider)


def _drifted(report: Any, provider: str) -> Any:
    provenance = report.provenance.model_copy(update={"verifier_provider_id": provider})
    return report.model_copy(update={"provenance": provenance})


def test_a_qualified_local_report_attests_the_control_case() -> None:
    _, ledger, _, report, observation, row_id = _count_case()
    gate = GenerationCountGate(
        "qualified_route", "vlm", _route_of(report, "local"), attesting_providers=LISTED
    )

    assert _count_row_attested(gate, ledger, row_id, observation, report.provenance) is True


@pytest.mark.parametrize("provider", ["gemini", "Qwen", "Local", "claude ", "claude", "claude-api"])
def test_a_report_of_a_provider_that_may_not_attest_never_attests_even_under_a_matching_route(
    provider: str,
) -> None:
    _, ledger, _, report, observation, row_id = _count_case()
    # The qualification names this very provider and model, and the gate's own flag says "may
    # attest": only the table and the profile's list (``LISTED`` = local) stand between the
    # report and an attestation. ``claude`` has a verifier rule but is not listed; ``claude-api``
    # is its retired spelling and never lists either.
    gate = GenerationCountGate(
        "qualified_route", "vlm", _route_of(report, provider), attesting_providers=LISTED
    )
    provenance = _drifted(report, provider).provenance

    assert gate.verifier_may_attest is True
    assert _count_row_attested(gate, ledger, row_id, observation, provenance) is False


def test_a_report_of_a_provider_the_profile_does_not_list_never_attests() -> None:
    _, ledger, _, report, observation, row_id = _count_case()
    # A claude report under a route that names claude, but the profile lists only local.
    gate = GenerationCountGate(
        "qualified_route", "vlm", _route_of(report, "claude"), attesting_providers=LISTED
    )
    provenance = _drifted(report, "claude").provenance

    assert gate.verifier_may_attest is True
    assert _count_row_attested(gate, ledger, row_id, observation, provenance) is False
    listed = dataclasses.replace(gate, attesting_providers=("local", "claude"))
    assert _count_row_attested(listed, ledger, row_id, observation, provenance) is True


@pytest.mark.parametrize("attesting", [["local"], "local", (1,), ("local", None)])
def test_a_gate_refuses_a_malformed_attesting_list(attesting: Any) -> None:
    _, _, _, report, _, _ = _count_case()
    with pytest.raises(GenerationAcceptanceError, match="count_gate_invalid"):
        GenerationCountGate(
            "qualified_route",
            "vlm",
            _route_of(report, "local"),
            attesting_providers=attesting,
        )


@pytest.mark.parametrize("provider", ["Gemini", "gemini_vlm", "Qwen", "Claude", ""])
def test_a_report_of_an_unnamed_provider_is_refused_at_the_verdict_binding(provider: str) -> None:
    from tests.unit.generation_acceptance_doubles import JOB_ID

    _, ledger, candidate, report, _, _ = _count_case()
    gate = GenerationCountGate(
        "qualified_route", "vlm", _route_of(report, "local"), attesting_providers=LISTED
    )

    verdict = judge_candidate(
        job_id=JOB_ID, candidate=candidate, ledger=ledger, report=report, count_gate=gate
    )
    with pytest.raises(GenerationAcceptanceError, match="verification_provider_unknown"):
        judge_candidate(
            job_id=JOB_ID,
            candidate=candidate,
            ledger=ledger,
            report=_drifted(report, provider),
            count_gate=gate,
        )
    assert verdict.verification is not None
    drifted = verdict.verification.model_copy(
        update={
            "provenance": verdict.verification.provenance.model_copy(
                update={"verifier_provider_id": provider}
            )
        }
    )
    with pytest.raises(GenerationAcceptanceError, match="verdict_binding_invalid"):
        dataclasses.replace(verdict, verification=drifted)


# --- the verifier itself --------------------------------------------------------------------------


def test_the_verifier_refuses_to_run_for_an_unnamed_provider() -> None:
    settings = SimpleNamespace(verifier_provider_id="Gemini")
    # Labelled double: only the settings the method reads, no prompt files.
    verifier: Any = VisualVerifier.__new__(VisualVerifier)
    verifier._settings = settings

    with pytest.raises(VisualVerifierError) as raised:
        verifier._evidence_source()

    assert raised.value.code == "verification_provider_unsupported"
    settings.verifier_provider_id = "local"
    assert verifier._evidence_source() == "local_live"
    settings.verifier_provider_id = "claude"
    assert verifier._evidence_source() == "claude_live"
    settings.verifier_provider_id = "gemini"
    assert verifier._evidence_source() == "gemini_live"
    # A retired spelling is a stored-record spelling, never a way to run a verifier.
    for retired in ("qwen", "claude-api", "gemini_flash_lite"):
        settings.verifier_provider_id = retired
        with pytest.raises(VisualVerifierError):
            verifier._evidence_source()
