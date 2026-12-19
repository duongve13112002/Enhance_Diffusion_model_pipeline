"""The ``merged_vlm`` profile block: committed values, overrides, refusals (R3-MERGED-VLM M1).

Decision 315 / CLAUDE.md section 5: every key is required in every profile that can host the
call, each has a non-default override that changes behaviour or is stored, and a missing or
invalid value is refused.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import (
    ConfigurationError,
    MergedVlmSettings,
    RuntimeSettings,
    load_runtime_settings,
    runtime_settings_profile_payload,
)
from image_correction.merged_vlm_contract import (
    MergedVlmLimits,
    RetrievedConcept,
    build_merged_request,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from tests.support.generation_polarity import with_renderer_reuse_stand_in
from tests.support.r1_gemini_planner import gemini_primary_example
from tests.support.tracked_configs import tracked_configs
from tests.unit.test_auto_reference_config import _references as reference_block
from tests.unit.test_auto_reference_config import _with_references

ROOT = Path(__file__).resolve().parents[2]
# The top-level block's own heading; the M4 role comment inside ``claude:`` starts the same way.
BLOCK_MARKER = "# R3-MERGED-VLM (decisions"
BASE: dict[str, Any] = {
    "mode": "off",
    "local_attempts": 1,
    "local_timeout_seconds": 60.0,
    "escalation_timeout_seconds": 30.0,
    "max_concepts_per_call": 8,
    "description_max_characters": 600,
    "max_reason_characters": 160,
    "reference_leak_min_span_bytes": 24,
    "candidate_check": "structured_only",
    "edit_check_timeout_seconds": 15.0,
    "reply_excerpt_bytes": 512,
}


def _committed_profiles() -> list[str]:
    """Every committed profile that can host the call (full or correction service)."""

    found = []
    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        text = path.read_text(encoding="utf-8")
        if re.search(r"^vlm_diagnostic:", text, re.M) and re.search(
            r"^service_profile: (null|correction)\s*$", text, re.M
        ):
            found.append(path.relative_to(ROOT).as_posix())
    return found


COMMITTED = _committed_profiles()


def _payload(path: str) -> dict[str, Any]:
    return load_runtime_settings(path, ROOT).settings.model_dump(mode="python")


def test_the_discovery_finds_the_committed_profiles() -> None:
    assert len(COMMITTED) >= 24
    assert {"configs/dev.yaml", "configs/linux-h200.yaml"} <= set(COMMITTED)
    assert "configs/services/correction.example.yaml" in COMMITTED


@pytest.mark.parametrize("path", COMMITTED)
def test_every_committed_profile_declares_the_complete_block_with_mode_off(path: str) -> None:
    raw = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))

    block = MergedVlmSettings.model_validate(raw["merged_vlm"])

    assert block.mode == "off"
    assert block.candidate_check == "structured_then_vlm"
    assert set(raw["merged_vlm"]) == set(MergedVlmSettings.model_fields)


@pytest.mark.parametrize("path", ["configs/dev.yaml", "configs/linux-h200.yaml"])
def test_the_loader_reads_the_block_of_a_committed_profile(path: str) -> None:
    settings = load_runtime_settings(path, ROOT).settings
    raw = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))

    declared = raw["merged_vlm"]
    assert "concepts" not in declared
    assert settings.merged_vlm is not None
    assert settings.merged_vlm.model_dump(mode="python") == declared
    assert MergedVlmLimits.from_settings(settings.merged_vlm).max_concepts_per_call == 8
    roundtrip = runtime_settings_profile_payload(settings)
    assert roundtrip["merged_vlm"] == declared


def test_the_loader_refuses_a_profile_that_omits_the_block_and_accepts_null(
    tmp_path: Path,
) -> None:
    text = (ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8")
    head = text[: text.index(BLOCK_MARKER)]
    # The loader only reads project-local ``configs/`` files, so the copy lives in a scratch root.
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "omitted.yaml").write_text(head, encoding="utf-8")
    (tmp_path / "configs" / "null.yaml").write_text(
        head + "merged_vlm: null\nglossary: null\n", encoding="utf-8"
    )

    with pytest.raises(ConfigurationError, match="declare merged_vlm explicitly"):
        load_runtime_settings("configs/omitted.yaml", tmp_path)

    settings = load_runtime_settings("configs/null.yaml", tmp_path).settings
    assert settings.merged_vlm is None
    assert runtime_settings_profile_payload(settings)["merged_vlm"] is None


def test_a_dumped_profile_without_the_block_loads_again(tmp_path: Path) -> None:
    payload = _payload("configs/dev.yaml")
    payload["merged_vlm"] = None
    settings = RuntimeSettings.model_validate(payload)

    dumped = runtime_settings_profile_payload(settings, mode="json")

    assert "merged_vlm" in dumped and dumped["merged_vlm"] is None


def test_a_standalone_service_profile_does_not_host_the_block() -> None:
    payload = _payload("configs/services/dino.example.yaml")
    payload["merged_vlm"] = dict(BASE)

    with pytest.raises(ValueError, match="unrelated sections"):
        RuntimeSettings.model_validate(payload)


OVERRIDES: dict[str, Any] = {
    "local_attempts": 2,
    "local_timeout_seconds": 7.5,
    "escalation_timeout_seconds": 11.25,
    "max_concepts_per_call": 3,
    "description_max_characters": 17,
    "max_reason_characters": 9,
    "reference_leak_min_span_bytes": 7,
    "candidate_check": "structured_then_vlm",
    "edit_check_timeout_seconds": 4.5,
    "reply_excerpt_bytes": 16384,
}


@pytest.mark.parametrize("key", sorted(OVERRIDES))
def test_a_non_default_value_is_stored_and_the_rest_stay(key: str) -> None:
    block = MergedVlmSettings.model_validate({**BASE, key: OVERRIDES[key]})

    assert getattr(block, key) == OVERRIDES[key]
    for other in BASE.keys() - {key}:
        assert getattr(block, other) == BASE[other]


def test_the_three_limits_change_what_the_contract_does() -> None:
    block = MergedVlmSettings.model_validate(
        {**BASE, "max_concepts_per_call": 1, "description_max_characters": 5}
    )
    limits = MergedVlmLimits.from_settings(block)
    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content="a red car",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )

    def build(concepts: tuple[RetrievedConcept, ...]) -> Any:
        return build_merged_request(
            original,
            concepts,
            mode="generate",
            target_family="flux2",
            max_prompt_tokens=512,
            plan_required=False,
            limits=limits,
        )

    one = build((RetrievedConcept("car", "Car", "0123456789"),))
    assert one.concepts[0].description == "01234"
    with pytest.raises(ValueError, match="max_concepts_per_call"):
        build((RetrievedConcept("car", "Car"), RetrievedConcept("tree", "Tree")))
    assert limits.max_reason_characters == 160


@pytest.mark.parametrize("key", sorted(BASE))
def test_a_missing_key_is_refused(key: str) -> None:
    value = {name: item for name, item in BASE.items() if name != key}

    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        MergedVlmSettings.model_validate(value)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("local_attempts", 0),
        # Capability-bound: a ledger records one normal and one re-evaluation attempt.
        ("local_attempts", 3),
        ("local_attempts", True),
        ("local_attempts", 1.5),
        ("local_timeout_seconds", 0.0),
        ("local_timeout_seconds", -1.0),
        ("local_timeout_seconds", float("inf")),
        ("local_timeout_seconds", float("nan")),
        ("local_timeout_seconds", "5"),
        ("escalation_timeout_seconds", 0.0),
        ("escalation_timeout_seconds", "30"),
        ("max_concepts_per_call", 0),
        ("description_max_characters", 0),
        ("max_reason_characters", 0),
        ("reference_leak_min_span_bytes", 0),
        ("reference_leak_min_span_bytes", 24.0),
        ("reference_leak_min_span_bytes", "24"),
        ("candidate_check", "always"),
        ("candidate_check", None),
        ("edit_check_timeout_seconds", 0.0),
        ("edit_check_timeout_seconds", -1.0),
        ("edit_check_timeout_seconds", float("inf")),
        ("edit_check_timeout_seconds", float("nan")),
        ("edit_check_timeout_seconds", "15"),
        ("edit_check_timeout_seconds", None),
        ("edit_check_timeout_seconds", True),
        ("reply_excerpt_bytes", -1),
        ("reply_excerpt_bytes", 512.0),
        ("reply_excerpt_bytes", "512"),
        ("reply_excerpt_bytes", None),
        ("reply_excerpt_bytes", True),
        ("mode", "auto"),
        ("mode", None),
    ],
)
def test_an_invalid_value_is_refused(key: str, value: object) -> None:
    with pytest.raises(ValidationError):
        MergedVlmSettings.model_validate({**BASE, key: value})


def test_an_unknown_key_is_refused() -> None:
    with pytest.raises(ValidationError):
        MergedVlmSettings.model_validate({**BASE, "max_calls": 3})


def test_an_unquoted_off_is_refused_with_the_yaml_hint() -> None:
    parsed = yaml.safe_load("mode: off\n")["mode"]
    assert parsed is False

    with pytest.raises(ValidationError, match="quote off in YAML"):
        MergedVlmSettings.model_validate({**BASE, "mode": parsed})


VLM_JUDGE = {"mode": "vlm", "timeout_seconds": 30}


def _on(payload: dict[str, Any], **updates: Any) -> dict[str, Any]:
    payload["merged_vlm"] = {**BASE, "mode": "on", **updates}
    # Decision 1011: the merged VLM step is a used role, bound to the one local backend.
    payload["vlm_role_backends"]["merged_vlm"] = "local_vlm"
    return payload


def test_the_block_accepts_mode_on_and_derives_the_stage_budget_from_three_keys() -> None:
    block = MergedVlmSettings.model_validate({**BASE, "mode": "on"})

    assert block.mode == "on"
    # Derived, no key of its own: every local attempt, the escalation share, the cleanup reserve.
    assert block.stage_seconds(25.0) == 60.0 + 30.0 + 25.0
    wider = MergedVlmSettings.model_validate(
        {
            **BASE,
            "local_attempts": 2,
            "local_timeout_seconds": 7.5,
            "escalation_timeout_seconds": 1.5,
        }
    )
    assert wider.stage_seconds(0.5) == 2 * 7.5 + 1.5 + 0.5


def test_a_runtime_profile_accepts_mode_on_with_the_ledger_judge() -> None:
    settings = RuntimeSettings.model_validate(_on(_payload("configs/dev.yaml")))

    assert settings.merged_vlm is not None and settings.merged_vlm.mode == "on"


def test_a_runtime_profile_refuses_mode_on_next_to_the_vlm_negation_judge() -> None:
    both = _on(_with_references(reference_block(negation_judgement=VLM_JUDGE)))

    with pytest.raises(ValueError, match="replaces the negation judge"):
        RuntimeSettings.model_validate(both)
    # Either judge alone is a valid profile: the exclusion is the pair, not the judge.
    RuntimeSettings.model_validate(_with_references(reference_block(negation_judgement=VLM_JUDGE)))
    # The ledger judge beside mode on has no admitting edit composition (decision 706, e1), so
    # the pair check is shown through the labelled reuse stand-in (it bypasses C11 for this
    # coverage only); the real composition is refused by name.
    ledger = reference_block(negation_judgement={"mode": "ledger", "timeout_seconds": None})
    real = _on(_with_references(copy.deepcopy(ledger), edit_judge=False))
    with pytest.raises(ValueError, match="can never admit a keyword"):
        RuntimeSettings.model_validate(real)
    RuntimeSettings.model_validate(
        with_renderer_reuse_stand_in(_on(_with_references(ledger, edit_judge=False)))
    )


def test_a_runtime_profile_refuses_mode_on_with_a_cloud_planner_chain() -> None:
    payload = _on(gemini_primary_example(ROOT))

    with pytest.raises(ValueError, match="edit_planner backend must be local"):
        RuntimeSettings.model_validate(payload)


def test_a_runtime_profile_refuses_a_stage_budget_over_the_planning_deadlines() -> None:
    base = _payload("configs/dev.yaml")
    planning = base["generation_pipeline"]["deadlines"]["planning_seconds"]
    cleanup = base["requirement_planner"]["cleanup_timeout_seconds"]
    exact = float(planning) - cleanup - BASE["escalation_timeout_seconds"]

    RuntimeSettings.model_validate(_on(_payload("configs/dev.yaml"), local_timeout_seconds=exact))
    with pytest.raises(ValueError, match=r"generation_pipeline\.deadlines\.planning_seconds"):
        RuntimeSettings.model_validate(
            _on(_payload("configs/dev.yaml"), local_timeout_seconds=exact + 0.5)
        )
    # With the pipeline deadline wide enough the correction planning deadline is the bound.
    wide = _payload("configs/dev.yaml")
    wide["generation_pipeline"]["deadlines"].update(planning_seconds=1_500, job_seconds=14_400)
    ceiling = float(wide["correction"]["service"]["planning_timeout_seconds"])
    with pytest.raises(ValueError, match=r"correction\.service\.planning_timeout_seconds"):
        RuntimeSettings.model_validate(_on(wide, local_timeout_seconds=ceiling))


def test_the_rewrite_check_cap_adds_to_the_edit_stage_only_under_the_vlm_check() -> None:
    only = MergedVlmSettings.model_validate({**BASE, "mode": "on"})
    checked = MergedVlmSettings.model_validate(
        {
            **BASE,
            "mode": "on",
            "candidate_check": "structured_then_vlm",
            "edit_check_timeout_seconds": 4.5,
        }
    )

    assert only.edit_stage_seconds(25.0) == only.stage_seconds(25.0)
    # The cap is a work budget; the check carries its own cleanup reserve like the merged call.
    assert checked.edit_stage_seconds(25.0) == checked.stage_seconds(25.0) + 4.5 + 25.0


def test_a_runtime_profile_bounds_the_rewrite_check_by_the_correction_planning_deadline() -> None:
    base = _payload("configs/dev.yaml")
    cleanup = base["requirement_planner"]["cleanup_timeout_seconds"]
    wide = _payload("configs/dev.yaml")
    wide["generation_pipeline"]["deadlines"].update(planning_seconds=1_500, job_seconds=14_400)
    ceiling = float(wide["correction"]["service"]["planning_timeout_seconds"])
    stage = MergedVlmSettings.model_validate({**BASE, "mode": "on"}).stage_seconds(cleanup)
    exact = ceiling - stage - cleanup

    ok = _on(wide, candidate_check="structured_then_vlm", edit_check_timeout_seconds=exact)
    assert RuntimeSettings.model_validate(ok).merged_vlm is not None
    over = _on(wide, candidate_check="structured_then_vlm", edit_check_timeout_seconds=exact + 0.5)
    with pytest.raises(ValueError, match=r"edit_check_timeout_seconds"):
        RuntimeSettings.model_validate(over)
    # Under structured_only the cap is not read, so the same large value is not a budget error.
    ignored = _on(wide, candidate_check="structured_only", edit_check_timeout_seconds=exact + 0.5)
    assert RuntimeSettings.model_validate(ignored).merged_vlm is not None


@pytest.mark.parametrize(
    "path",
    ["configs/dev.yaml", "configs/linux-h200.yaml", "configs/services/correction.example.yaml"],
)
def test_the_committed_cap_fits_when_the_vlm_check_is_switched_on(path: str) -> None:
    # The committed 15.0 s cap is unmeasured, but it must at least be a usable value: turning the
    # option on in a profile that can host the merged call may not be refused for budget reasons.
    # The local timeout leaves room for the concept retrieval deadline inside the tightest
    # generation planning deadline of the committed profiles (linux-h200: 120 s).
    payload = _on(_payload(path), candidate_check="structured_then_vlm", local_timeout_seconds=30.0)
    payload["merged_vlm"]["edit_check_timeout_seconds"] = 15.0

    assert RuntimeSettings.model_validate(payload).merged_vlm is not None


def test_mode_off_ignores_the_cross_field_rules() -> None:
    both = _with_references(reference_block(negation_judgement=VLM_JUDGE))
    both["merged_vlm"] = dict(BASE)

    assert RuntimeSettings.model_validate(both).merged_vlm is not None


@settings(max_examples=40, deadline=None)
@given(
    attempts=st.integers(min_value=1, max_value=2),
    local_quarters=st.integers(min_value=2, max_value=2_400),
    escalation_quarters=st.integers(min_value=2, max_value=2_400),
)
def test_property_the_stage_budget_is_accepted_exactly_when_it_fits_both_deadlines(
    attempts: int, local_quarters: int, escalation_quarters: int
) -> None:
    # Property 8: the cross-field rule is the arithmetic of the three keys and the planner
    # cleanup reserve against the tighter planning deadline, with no hidden slack either way.
    local, escalation = local_quarters / 4, escalation_quarters / 4
    payload = _payload("configs/dev.yaml")
    cleanup = payload["requirement_planner"]["cleanup_timeout_seconds"]
    ceiling = min(
        payload["generation_pipeline"]["deadlines"]["planning_seconds"],
        payload["correction"]["service"]["planning_timeout_seconds"],
    )
    fits = attempts * local + escalation + cleanup <= ceiling

    candidate = _on(
        payload,
        local_attempts=attempts,
        local_timeout_seconds=local,
        escalation_timeout_seconds=escalation,
    )

    if fits:
        RuntimeSettings.model_validate(candidate)
    else:
        with pytest.raises(ValueError, match="planning"):
            RuntimeSettings.model_validate(candidate)
