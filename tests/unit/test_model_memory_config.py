"""T-E2f: configuration of the model-memory pass (decisions 315, 347, 457, 514).

Fail-closed invariants under test (pre-mortem classes: identity, quantity, configuration): every
field of the block and of each confirmer is required (no source default, no source cap); the
confirmer list must be independent (distinct pairs and model ids after NFKC and case folding, and
distinct providers only when ``require_distinct_providers`` is true, committed false); Gemini never
attests (decision 475); ``min_confirmers`` is the minimum LENGTH of the list (a floor, 2 <= n <=
len), never a quorum; a Claude confirmer needs the cloud policy, the arm window granting its role
and an SDK without retries; the block is required in every full profile (committed `off`) and an
absent block is refused, never read as off. Composition uses labelled doubles; no key is read and
no socket is opened.
"""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.claude_settings import (
    CLAUDE_ARM_ROLES,
    CLAUDE_ESCALATION_CALL_ROLES,
    LEGACY_ARM_GRANTS,
)
from image_correction.config import (
    GenerationModelMemoryPassSettings,
    GenerationPipelineSettings,
    RuntimeSettings,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.support.tracked_configs import tracked_configs
from tests.unit.generation_pipeline_doubles import pipeline_settings
from tests.unit.test_claude_arm_config import ROOT, overlaid

pytestmark = pytest.mark.usefixtures("no_network")

OVERLAY = ROOT / "configs/overlays/model-memory-pass.example.yaml"
ROLE = "model_memory_confirm"


def memory_block(**overrides: Any) -> dict[str, Any]:
    block: dict[str, Any] = copy.deepcopy(
        yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))["generation_pipeline"][
            "model_memory_pass"
        ]
    )
    block.update(overrides)
    return block


def confirmer(provider: str, model: str, stage: str | None, seconds: int = 60) -> dict[str, Any]:
    return {
        "provider_id": provider,
        "model_id": model,
        "vlm_stage": stage,
        "timeout_seconds": seconds,
    }


def parse(**overrides: Any) -> GenerationModelMemoryPassSettings:
    return GenerationModelMemoryPassSettings.model_validate(memory_block(**overrides))


def runtime(**block: Any) -> dict[str, Any]:
    """The dev profile with the Haiku arm (a NEW window granting the role) and the pass on."""

    raw = overlaid("dev")
    arm = raw["claude"]["escalation"]["primary_vlm_arm"]
    arm["authorizing_decision"] = "514"
    arm["granted_roles"] = [
        "merged_vlm_primary",
        "verification_primary",
        "concept_select_primary",
        ROLE,
    ]
    raw["generation_pipeline"]["model_memory_pass"] = memory_block(**block)
    # Decision 537: a confirmation lifts a cap toward a pass, so its provider is a listed attester.
    raw["verification"]["attesting_providers"] = ["local", "claude"]
    # A new (non-legacy) window makes the arm model the placer, and a listed placement verifier
    # must be another model (decision 502, T-VLM-EDIT-NEUTRAL decision 526): the dev stack's
    # Haiku entry would be refused, so this profile lists the local verifier.
    add = raw["correction"]["review"]["automatic_add"]["post_edit_verification"]
    add["verifiers"] = [{"provider_id": "local", "model_id": "qwen35-2b"}]
    return raw


# --- the block: every field is required -------------------------------------------------------


def test_the_example_overlay_is_a_fragment_that_validates() -> None:
    fragment = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))

    # Decision 537: the overlay also lists the cloud confirmer as an attester.
    assert set(fragment) == {"generation_pipeline", "verification", "qualification"}
    assert "fixture_plan" in fragment["qualification"]
    assert fragment["verification"] == {"attesting_providers": ["local", "claude"]}
    assert "schema_version" not in fragment and "profile" not in fragment
    configured = parse()
    assert configured.mode == "on" and configured.require_distinct_providers is False
    assert [item.provider_id for item in configured.confirmers] == ["local", "claude"]
    assert "decision 514" in OVERLAY.read_text(encoding="utf-8")


@pytest.mark.parametrize("key", sorted(memory_block()))
def test_a_missing_block_field_is_refused(key: str) -> None:
    payload = memory_block()
    del payload[key]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        GenerationModelMemoryPassSettings.model_validate(payload)


@pytest.mark.parametrize("key", sorted(memory_block()["confirmers"][0]))
def test_a_missing_confirmer_field_is_refused(key: str) -> None:
    payload = memory_block()
    del payload["confirmers"][0][key]
    with pytest.raises(ValidationError, match="every setting explicitly"):
        GenerationModelMemoryPassSettings.model_validate(payload)


def test_require_distinct_providers_is_a_required_value() -> None:
    payload = memory_block()
    del payload["require_distinct_providers"]
    with pytest.raises(ValidationError):
        GenerationModelMemoryPassSettings.model_validate(payload)
    for value in (None, "false", 0, 1, "yes"):
        with pytest.raises(ValidationError):
            parse(require_distinct_providers=value)


@pytest.mark.parametrize("calls", [1, 8, 9, 1000, None])
def test_the_call_cap_is_a_profile_value_with_no_source_ceiling(calls: int | None) -> None:
    assert parse(max_calls_per_job=calls).max_calls_per_job == calls


@pytest.mark.parametrize("calls", [0, -1, True, 1.5, "8", "unlimited"])
def test_an_invalid_call_cap_is_refused(calls: Any) -> None:
    with pytest.raises(ValidationError):
        parse(max_calls_per_job=calls)


@pytest.mark.parametrize("key", ["stage_seconds", "max_image_pixels", "max_image_bytes"])
def test_the_bounds_override_and_refuse(key: str) -> None:
    assert getattr(parse(**{key: 7}), key) == 7
    assert getattr(parse(**{key: 10**9}), key) == 10**9
    for value in (0, -1, None, True, 1.5, "7"):
        with pytest.raises(ValidationError):
            parse(**{key: value})


def test_the_confirmer_timeout_overrides_and_refuses() -> None:
    first = memory_block()["confirmers"]
    first[0]["timeout_seconds"] = 5
    assert parse(confirmers=first).confirmers[0].timeout_seconds == 5
    for value in (0, -3, None, True, 2.5, "5"):
        first[0]["timeout_seconds"] = value
        with pytest.raises(ValidationError):
            parse(confirmers=first)


@pytest.mark.parametrize("mode", ["", "ON", "true", True, None, "auto"])
def test_the_mode_is_off_or_on_only(mode: Any) -> None:
    with pytest.raises(ValidationError):
        parse(mode=mode)
    assert parse(mode="off").mode == "off"


def test_an_off_block_may_declare_no_confirmers() -> None:
    off = parse(mode="off", confirmers=[], min_confirmers=None)
    assert off.mode == "off" and off.confirmers == ()
    with pytest.raises(ValidationError):
        parse(mode="on", confirmers=[], min_confirmers=None)


# --- quantity: min_confirmers is a floor of the list length ------------------------------------


@pytest.mark.parametrize("floor", [None, 0, 1, 3, -2, True, "2", 2.0])
def test_min_confirmers_outside_two_to_list_length_is_refused(floor: Any) -> None:
    with pytest.raises(ValidationError, match="min_confirmers"):
        parse(min_confirmers=floor)


def test_min_confirmers_up_to_the_list_length_is_accepted() -> None:
    three = [
        confirmer("local", "qwen35-2b", "verification"),
        confirmer("local", "qwen35-9b", "audit"),
        confirmer("claude", "claude-haiku-5-5", None),
    ]
    assert parse(confirmers=three, min_confirmers=2).min_confirmers == 2
    assert parse(confirmers=three, min_confirmers=3).min_confirmers == 3
    with pytest.raises(ValidationError):
        parse(confirmers=three, min_confirmers=4)


def test_a_single_confirmer_never_forms_a_pass() -> None:
    one = [confirmer("local", "qwen35-2b", "verification")]
    for floor in (1, 2):
        with pytest.raises(ValidationError):
            parse(confirmers=one, min_confirmers=floor)


# --- identity: independence, Gemini, unknown providers ----------------------------------------


@pytest.mark.parametrize("distinct", [True, False])
@pytest.mark.parametrize(
    "pair",
    [
        [("local", "m", "verification"), ("local", "m", "audit")],
        [("local", "Qwen", "verification"), ("local", "qwen", "audit")],
        [("local", "m", "verification"), ("claude", "M", None)],
        [("claude", "claude-haiku-5-5", None), ("claude", "CLAUDE-HAIKU-5-5", None)],
    ],
)
def test_a_repeated_pair_or_model_id_is_refused_whatever_the_provider_rule(
    pair: list[tuple[str, str, str | None]], distinct: bool
) -> None:
    confirmers = [confirmer(*row) for row in pair]
    with pytest.raises(ValidationError, match="model_memory_confirmer_duplicate"):
        parse(confirmers=confirmers, require_distinct_providers=distinct)


def test_the_provider_rule_refuses_a_same_provider_pair_only_when_true() -> None:
    same = [
        confirmer("local", "qwen35-2b", "verification"),
        confirmer("local", "qwen35-9b", "audit"),
    ]
    assert parse(confirmers=same, require_distinct_providers=False).confirmers[1].model_id == (
        "qwen35-9b"
    )
    with pytest.raises(ValidationError, match="model_memory_providers_not_distinct"):
        parse(confirmers=same, require_distinct_providers=True)
    mixed = [
        confirmer("local", "qwen35-2b", "verification"),
        confirmer("claude", "claude-haiku-5-5", None),
    ]
    assert parse(confirmers=mixed, require_distinct_providers=True).mode == "on"


def test_a_gemini_confirmer_is_a_provider_choice_the_runtime_profile_gates() -> None:
    # Decision 555 (1B) replaced the block-level refusal: the block takes the spelling, and the
    # profile validator (tests/unit/test_vlm_gaps_1b_config.py) gates window, listing and model.
    pair = [
        confirmer("claude", "claude-haiku-5-5", None),
        confirmer("gemini", "gemini-2.5-flash", None),
    ]
    assert [item.provider_id for item in parse(confirmers=pair).confirmers] == ["claude", "gemini"]


@pytest.mark.parametrize(
    "provider", ["unregistered", "qwen", "claude-api", "LOCAL", "", "local ", "x" * 70]
)
def test_an_unknown_or_legacy_provider_is_refused(provider: str) -> None:
    pair = [
        confirmer(provider, "other-model", None),
        confirmer("local", "qwen35-2b", "verification"),
    ]
    with pytest.raises(ValidationError):
        parse(confirmers=pair)


@pytest.mark.parametrize(
    "model", ["", " m", "m ", "mo del", "\uff4dodel", "мод", "m​", "m\n", "-m", "a" * 129]
)
def test_a_model_id_must_be_exact_ascii(model: str) -> None:
    pair = [
        confirmer("local", model, "verification"),
        confirmer("claude", "claude-haiku-5-5", None),
    ]
    with pytest.raises(ValidationError, match="exact ASCII"):
        parse(confirmers=pair)


def test_the_vlm_stage_belongs_to_local_confirmers_only() -> None:
    for pair in (
        [confirmer("local", "a", None), confirmer("claude", "claude-haiku-5-5", None)],
        [confirmer("local", "a", "verification"), confirmer("claude", "claude-haiku-5-5", "audit")],
        [confirmer("local", "a", "judge"), confirmer("claude", "claude-haiku-5-5", None)],
    ):
        with pytest.raises(ValidationError):
            parse(confirmers=pair)


def test_two_local_confirmers_may_share_a_prompt_stage_when_transports_are_distinct() -> None:
    pair = [confirmer("local", "a", "audit"), confirmer("local", "b", "audit")]
    assert parse(confirmers=pair).mode == "on"
    with pytest.raises(ValidationError, match="model_memory_confirmer_duplicate"):
        parse(confirmers=[pair[0], pair[0]])


# --- the pipeline block: optional, no digest moves ---------------------------------------------


def _dev_pipeline() -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    block: dict[str, Any] = raw["generation_pipeline"]
    block["enabled"] = True
    first = next(iter(block["generators"].values()))
    first["client"]["request"]["mode"] = "qualification"
    return block


def test_an_absent_block_is_refused_never_read_as_off() -> None:
    block = _dev_pipeline()
    del block["model_memory_pass"]

    with pytest.raises(ValidationError, match="declare every section explicitly"):
        GenerationPipelineSettings.model_validate(block)
    raw = overlaid("dev")
    del raw["generation_pipeline"]["model_memory_pass"]
    with pytest.raises(ValidationError, match="declare every section explicitly"):
        RuntimeSettings.model_validate(raw)


def test_a_null_block_is_refused() -> None:
    block = _dev_pipeline()
    block["model_memory_pass"] = None

    with pytest.raises(ValidationError):
        GenerationPipelineSettings.model_validate(block)


def test_the_committed_block_is_declared_off_and_serialized() -> None:
    base = pipeline_settings()

    assert base.model_memory_pass.mode == "off" and base.model_memory_pass.confirmers == ()
    assert base.model_dump(mode="json")["model_memory_pass"]["mode"] == "off"


def test_a_non_default_block_is_serialized_and_changes_the_dump() -> None:
    base = pipeline_settings()
    present = base.model_copy(update={"model_memory_pass": parse()})

    dumped = present.model_dump(mode="json")
    assert dumped["model_memory_pass"]["mode"] == "on"

    def digest(value: dict[str, Any]) -> str:
        return hashlib.sha256(repr(sorted(value.items())).encode()).hexdigest()

    assert digest(dumped) != digest(base.model_dump(mode="json"))


def test_the_block_validates_inside_the_generation_pipeline_profile() -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    block = raw["generation_pipeline"]
    block["enabled"] = True
    first = next(iter(block["generators"].values()))
    first["client"]["request"]["mode"] = "qualification"
    block["model_memory_pass"] = memory_block()

    assert GenerationPipelineSettings.model_validate(block).model_memory_pass is not None
    block["model_memory_pass"] = {**memory_block(), "extra": 1}
    with pytest.raises(ValidationError):
        GenerationPipelineSettings.model_validate(block)


COMMITTED_OFF = {
    "mode": "off",
    "confirmers": [],
    "min_confirmers": None,
    "require_distinct_providers": False,
    "max_calls_per_job": 8,
    "stage_seconds": 180,
    "max_image_pixels": 16777216,
    "max_image_bytes": 16777216,
}


def test_every_committed_full_profile_declares_the_block_off() -> None:
    full, partial = [], []
    for path in tracked_configs(ROOT, "*.yaml"):
        if path == OVERLAY:
            continue
        document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        section = document.get("generation_pipeline")
        if not isinstance(section, dict):
            continue
        name = path.relative_to(ROOT).as_posix()
        if "roster_style" in section:
            assert section["model_memory_pass"] == COMMITTED_OFF, name
            full.append(name)
        else:
            assert "model_memory_pass" not in section, name
            partial.append(name)
    assert full == [
        "configs/dev.yaml",
        "configs/evaluation/r3-gen-8gb-correction.example.yaml",
        "configs/evaluation/r3-gen-8gb.example.yaml",
        "configs/external-sglang-qwen-image-2-1.example.yaml",
        "configs/linux-h200.yaml",
        "configs/qwen-image-2-1.example.yaml",
    ]
    assert partial and all("/overlays/" in name for name in partial)


def test_each_committed_full_profile_validates_with_the_block_required() -> None:
    for name in ("dev", "linux-h200"):
        raw = overlaid(name)
        assert raw["generation_pipeline"]["model_memory_pass"] == COMMITTED_OFF
        settings = RuntimeSettings.model_validate(raw)
        assert settings.generation_pipeline is not None
        assert settings.generation_pipeline.model_memory_pass.mode == "off"


def test_a_pass_beside_count_reseed_is_refused() -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    block = raw["generation_pipeline"]
    block["enabled"] = True
    first = next(iter(block["generators"].values()))
    first["client"]["request"]["mode"] = "qualification"
    block["model_memory_pass"] = memory_block()
    block["count_reseed"] = {**(block.get("count_reseed") or {}), "enabled": True}
    with pytest.raises(ValidationError):
        GenerationPipelineSettings.model_validate(block)


# --- the roles ---------------------------------------------------------------------------------


def test_the_role_is_a_new_arm_role_that_no_legacy_window_grants() -> None:
    assert ROLE in CLAUDE_ARM_ROLES and ROLE in CLAUDE_ESCALATION_CALL_ROLES
    for decision, roles in LEGACY_ARM_GRANTS.items():
        assert ROLE not in roles, decision


# --- the runtime profile: the cloud rules ------------------------------------------------------


def test_a_local_plus_claude_pass_validates_with_a_window_that_grants_the_role() -> None:
    settings = RuntimeSettings.model_validate(runtime())

    assert settings.claude is not None and settings.claude.escalation.allows(ROLE)
    assert settings.generation_pipeline is not None
    assert settings.generation_pipeline.model_memory_pass is not None


def test_a_claude_confirmer_without_the_window_grant_is_refused() -> None:
    raw = runtime()
    raw["claude"]["escalation"]["primary_vlm_arm"]["granted_roles"].remove(ROLE)
    with pytest.raises(ValidationError, match="model_memory_confirm"):
        RuntimeSettings.model_validate(raw)


@pytest.mark.parametrize("decision", sorted(LEGACY_ARM_GRANTS))
def test_a_byte_pinned_legacy_window_never_grants_the_role(decision: str) -> None:
    raw = runtime()
    arm = raw["claude"]["escalation"]["primary_vlm_arm"]
    arm["authorizing_decision"] = decision
    arm["granted_roles"] = [*LEGACY_ARM_GRANTS[decision], ROLE]
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_a_claude_confirmer_needs_the_cloud_policy() -> None:
    raw = runtime()
    raw["policy"]["allow_cloud"] = False
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_a_claude_confirmer_needs_an_sdk_without_retries() -> None:
    raw = runtime()
    raw["claude"]["sdk_max_retries"] = 1
    # A roomy per-job budget, so the budget rule holds one retrying call and only this check fires.
    raw["claude"]["escalation"]["budget"]["max_calls_per_job"] = 20
    with pytest.raises(ValidationError, match=r"model_memory_pass confirmer books calls"):
        RuntimeSettings.model_validate(raw)


def test_a_claude_confirmer_must_name_the_escalation_model() -> None:
    raw = runtime()
    raw["generation_pipeline"]["model_memory_pass"]["confirmers"][1]["model_id"] = (
        "claude-sonnet-5-5"
    )
    with pytest.raises(ValidationError, match=r"escalation\.model_id"):
        RuntimeSettings.model_validate(raw)


def test_an_off_block_needs_no_claude_profile() -> None:
    raw = overlaid("dev")
    raw["generation_pipeline"]["model_memory_pass"] = memory_block(mode="off")
    assert RuntimeSettings.model_validate(raw).generation_pipeline is not None


def test_a_local_only_pass_needs_no_cloud() -> None:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    raw["generation_pipeline"]["model_memory_pass"] = memory_block(
        confirmers=[
            confirmer("local", "qwen35-2b", "verification"),
            confirmer("local", "qwen35-9b", "audit"),
        ]
    )
    settings = RuntimeSettings.model_validate(raw)
    assert settings.claude is None or not settings.claude.enabled
    assert settings.generation_pipeline is not None


def test_the_overlay_path_exists_and_is_documented() -> None:
    assert isinstance(OVERLAY, Path) and OVERLAY.is_file()
    readme = (ROOT / "configs/README.md").read_text(encoding="utf-8")
    assert "model-memory-pass.example.yaml" in readme
