"""GEN-CORRECT configuration: ``generation_pipeline.correction`` (mode, policy, stage bound).

Every value is explicit, validated, in the dev profile and has an override and a refusal test
(CLAUDE.md section 5). ATK-COR-POL-03: an unknown literal fails closed at load, it never
defaults to running or skipping correction.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    GenerationCorrectionSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from tests.config_factories import (
    change_kind_ceiling_payload,
    generation_correction_payload,
    with_permission_flags,
    with_policy_flags,
)

ROOT = Path(__file__).resolve().parents[2]
PROFILES = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/qwen-image-2-1.example.yaml",
    "configs/external-sglang-qwen-image-2-1.example.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
)


def correction(**updates: object) -> GenerationCorrectionSettings:
    return GenerationCorrectionSettings.model_validate(generation_correction_payload(**updates))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("mode", "after_generation"),
        ("correct_when", "always"),
        ("timeout_seconds", 90),
        ("provider_profile_id", "gemini-flash-edit"),
        ("preservation_mode", "pixel_exact"),
        ("max_edit_rounds", 3),
        ("max_reference_images", 0),
        ("max_extra_vlm_calls", 0),
        ("max_extra_vlm_calls", 7),
        ("max_extra_vlm_calls", None),
    ],
)
def test_each_correction_setting_takes_a_non_default_value(field: str, value: object) -> None:
    updates: dict[str, object] = {field: value}
    if field == "mode":
        updates["provider_profile_id"] = "profile-1"
    settings = correction(**updates)
    assert getattr(settings, field) == value
    assert settings != correction()


@pytest.mark.parametrize("field", sorted(generation_correction_payload()))
def test_every_correction_setting_must_be_declared(field: str) -> None:
    payload = generation_correction_payload()
    del payload[field]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        GenerationCorrectionSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"mode": "on_failure"}, "mode"),
        ({"mode": "AFTER_GENERATION"}, "mode"),
        ({"mode": True}, "mode"),
        ({"correct_when": "on_failure"}, "correct_when"),
        ({"correct_when": "auto"}, "correct_when"),
        ({"correct_when": None}, "correct_when"),
        ({"timeout_seconds": 0}, "timeout_seconds"),
        ({"timeout_seconds": -1}, "timeout_seconds"),
        ({"timeout_seconds": True}, "timeout_seconds"),
        ({"timeout_seconds": 1.5}, "timeout_seconds"),
        ({"provider_profile_id": ""}, "provider_profile_id"),
        ({"provider_profile_id": "bad id"}, "provider_profile_id"),
        ({"provider_profile_id": "../x"}, "provider_profile_id"),
        ({"preservation_mode": "loose"}, "preservation_mode"),
        ({"max_edit_rounds": -1}, "max_edit_rounds"),
        ({"max_edit_rounds": None}, "max_edit_rounds"),
        ({"max_reference_images": -1}, "max_reference_images"),
        ({"max_extra_vlm_calls": -1}, "max_extra_vlm_calls"),
        ({"unknown_field": 1}, "unknown_field"),
    ],
)
def test_the_correction_block_refuses_invalid_values(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        correction(**updates)


@pytest.mark.parametrize(
    "updates",
    [
        {"timeout_seconds": 86_401},
        {"max_edit_rounds": 101},
        {"max_reference_images": 65},
        {"max_extra_vlm_calls": 101},
        {"timeout_seconds": 10**9, "max_edit_rounds": 10**6, "max_reference_images": 10**6},
    ],
)
def test_the_correction_budgets_have_no_source_ceiling(updates: dict[str, Any]) -> None:
    # Decision 315: deadline, rounds, references and extra calls are profile values.
    parsed = correction(**updates)
    assert {key: getattr(parsed, key) for key in updates} == updates


def test_the_extra_call_limit_is_three_in_every_committed_profile_and_a_blank_is_refused() -> None:
    # Decision 476: the generation-correction request limit follows the deployment default 3.
    carried = 0
    for profile in (*PROFILES, "configs/evaluation/r3-gen-8gb-correction.example.yaml"):
        raw = yaml.safe_load((ROOT / profile).read_text(encoding="utf-8"))
        block = (raw.get("generation_pipeline") or {}).get("correction")
        if block is not None:
            assert block["max_extra_vlm_calls"] == 3, profile
            carried += 1
    assert carried >= 4
    payload = generation_correction_payload()
    del payload["max_extra_vlm_calls"]
    with pytest.raises(ValidationError, match="declare every setting explicitly"):
        GenerationCorrectionSettings.model_validate(payload)
    for blank in ("", "~", "none"):
        with pytest.raises(ValidationError, match="max_extra_vlm_calls"):
            correction(max_extra_vlm_calls=blank)


def test_after_generation_needs_a_provider_profile() -> None:
    with pytest.raises(ValidationError, match="needs provider_profile_id"):
        correction(mode="after_generation")
    assert correction(mode="after_generation", provider_profile_id="p-1").mode == "after_generation"


def _dev_raw() -> dict[str, Any]:
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return raw


def _validate(raw: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(raw)


def test_the_dev_profile_declares_correction_off_with_the_user_default_policy() -> None:
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    pipeline = settings.generation_pipeline
    assert pipeline is not None and pipeline.correction is not None
    assert pipeline.correction.mode == "off"
    assert pipeline.correction.correct_when == "not_passed"


@pytest.mark.parametrize("profile", PROFILES)
def test_no_committed_profile_turns_correction_on(profile: str) -> None:
    settings = load_runtime_settings(profile, ROOT).settings
    pipeline = settings.generation_pipeline
    assert pipeline is not None and not pipeline.enabled
    assert pipeline.correction is None or pipeline.correction.mode == "off"


def test_an_absent_block_is_correction_off_and_leaves_the_dump_unchanged() -> None:
    raw = _dev_raw()
    del raw["generation_pipeline"]["correction"]
    settings = resolve_runtime_settings(_validate(raw), ROOT).settings
    pipeline = settings.generation_pipeline
    assert pipeline is not None and pipeline.correction is None
    assert "correction" not in pipeline.model_dump(mode="json")


def test_after_generation_needs_the_correction_service_block() -> None:
    raw = _dev_raw()
    raw["generation_pipeline"]["correction"].update(
        mode="after_generation", provider_profile_id="profile-1"
    )
    assert _validate(raw).generation_pipeline is not None
    # Without the correction block a partial result is unavailable too (decision 321(3)).
    raw["policy"]["allow_partial_result"] = False
    raw["generation_pipeline"]["correction"]["permissions"]["partial_result"] = False
    raw["correction"] = None
    with pytest.raises(ValidationError, match="after_generation needs correction"):
        _validate(raw)


def test_a_changed_correction_setting_changes_the_profile_dump() -> None:
    raw = _dev_raw()
    base = _validate(raw).model_dump_json()
    raw["generation_pipeline"]["correction"]["correct_when"] = "always"
    assert _validate(raw).model_dump_json() != base


@pytest.mark.parametrize(
    ("artifact_root", "expected"),
    [
        ("./runs/generation", "runs/generation"),
        ("runs\\gen/./jobs", "runs/gen/jobs"),
        ("runs/a/b", "runs/a/b"),
    ],
)
def test_the_correction_output_nests_inside_the_generation_artifact_root(
    artifact_root: str, expected: str
) -> None:
    from image_correction.config import generation_correction_output_root

    assert generation_correction_output_root(artifact_root) == expected


@pytest.mark.parametrize(
    "artifact_root",
    ["models/generation", "../runs/x", "runs/../x", "/runs/x", "runs/ba d", "runs/.x"],
)
def test_after_generation_refuses_an_artifact_root_that_is_not_a_safe_run_directory(
    artifact_root: str,
) -> None:
    raw = _dev_raw()
    raw["generation_pipeline"]["store"]["artifact_root"] = artifact_root
    # Correction off never looks at the location.
    _validate(raw)
    raw["generation_pipeline"]["correction"].update(
        mode="after_generation", provider_profile_id="profile-1"
    )
    with pytest.raises(ValidationError, match="safe directory below runs"):
        _validate(raw)


def test_the_dev_artifact_root_accepts_after_generation() -> None:
    raw = _dev_raw()
    raw["generation_pipeline"]["correction"].update(
        mode="after_generation", provider_profile_id="profile-1"
    )
    assert _validate(raw).generation_pipeline is not None


def _with_permissions(raw: dict[str, Any], **permissions: bool) -> dict[str, Any]:
    block = raw["generation_pipeline"]["correction"]["permissions"]
    block.update({key: value for key, value in permissions.items() if key == "partial_result"})
    with_permission_flags(
        block,
        **{key: value for key, value in permissions.items() if key != "partial_result"},
    )
    return raw


@pytest.mark.parametrize("profile", PROFILES)
def test_every_committed_profile_starts_the_generation_flow_closed(profile: str) -> None:
    # Decision 499(2) supersedes 319(6) for partial_result only: the handoff may ask for a
    # labelled partial result exactly where the deployment policy permits it.
    settings = load_runtime_settings(profile, ROOT).settings
    pipeline = settings.generation_pipeline
    assert pipeline is not None
    if pipeline.correction is not None:
        assert pipeline.correction.permissions.model_dump(mode="json") == {
            "pose_change": False,
            "layout_change": False,
            "global_edit": False,
            "partial_result": settings.policy.allow_partial_result,
            # R-259: the closed flow asks for the five kinds that never needed a flag.
            "change_kind_ceiling": change_kind_ceiling_payload(),
        }


@pytest.mark.parametrize("key", ["pose_change", "layout_change", "global_edit", "partial_result"])
def test_every_permission_must_be_declared(key: str) -> None:
    payload = generation_correction_payload()
    del payload["permissions"][key]  # type: ignore[attr-defined]
    with pytest.raises(ValidationError, match="must declare every key"):
        GenerationCorrectionSettings.model_validate(payload)


@pytest.mark.parametrize("bad", [1, "true", None])
def test_permissions_are_strict_booleans(bad: object) -> None:
    payload = generation_correction_payload()
    payload["permissions"]["global_edit"] = bad  # type: ignore[index]
    with pytest.raises(ValidationError, match="global_edit"):
        GenerationCorrectionSettings.model_validate(payload)


def test_a_widening_permission_takes_effect_only_inside_the_deployment_policy() -> None:
    raw = _with_permissions(_dev_raw(), layout_change=True, global_edit=True)
    assert raw["policy"]["allow_layout_change"] and raw["policy"]["allow_global_edit"]
    pipeline = _validate(raw).generation_pipeline
    assert pipeline is not None
    permissions = pipeline.correction.permissions
    assert permissions.layout_change and permissions.global_edit and not permissions.pose_change
    for key, policy_key in (
        ("layout_change", "allow_layout_change"),
        ("global_edit", "allow_global_edit"),
    ):
        wider = _with_permissions(_dev_raw(), **{key: True})
        with_policy_flags(wider["policy"], **{policy_key: False})
        with pytest.raises(ValidationError, match=f"permissions.{key} exceeds"):
            _validate(wider)


def test_pose_change_needs_layout_change() -> None:
    with pytest.raises(ValidationError, match="pose_change requires layout_change"):
        _validate(_with_permissions(_dev_raw(), pose_change=True))
    assert _validate(_with_permissions(_dev_raw(), pose_change=True, layout_change=True))


def test_a_partial_result_permission_stays_inside_the_deployment_policy() -> None:
    wider = _with_permissions(_dev_raw(), partial_result=True)
    wider["policy"]["allow_partial_result"] = False
    assert not wider["policy"].get("allow_partial_result", False)
    with pytest.raises(ValidationError, match=r"permissions\.partial_result exceeds"):
        _validate(wider)
    opened = _with_permissions(_dev_raw(), partial_result=True)
    opened["policy"]["allow_partial_result"] = True
    pipeline = _validate(opened).generation_pipeline
    assert pipeline is not None and pipeline.correction.permissions.partial_result


def test_a_deployment_that_permits_a_partial_result_needs_the_automatic_review_mode() -> None:
    raw = _dev_raw()
    raw["policy"]["allow_partial_result"] = True
    assert _validate(raw).policy.allow_partial_result
    for key in (
        "automatic_protected_evidence",
        "automatic_global_pass",
        "automatic_plural_approval",
        "automatic_count_pass",
        "automatic_add",
        "automatic_count_removal",
        "count_verifier_qualification",
    ):
        raw["correction"]["review"].pop(key, None)
    raw["correction"]["review"]["mode"] = "always_review"
    with pytest.raises(ValidationError, match=r"requires correction\.review\.mode automatic"):
        _validate(raw)


def test_the_bare_runs_directory_is_no_safe_run_directory_for_a_correction_output() -> None:
    from image_correction.config import generation_correction_output_root

    with pytest.raises(ValueError, match="safe directory below runs"):
        generation_correction_output_root("runs")


def test_a_store_rooted_at_runs_contains_the_failure_capture_directories_and_is_refused() -> None:
    # Decision 555 (1A): a failure-capture directory must itself be a subdirectory of ``runs/``,
    # so a store rooted at ``runs`` would always own it and is refused whatever the correction
    # mode. No committed or documented profile does that: every one roots its stores one level
    # below (``runs/generation``, ``runs/corrections``), which stays apart.
    raw = _dev_raw()
    raw["generation_pipeline"]["store"]["artifact_root"] = "runs"
    with pytest.raises(ValidationError, match=r"must not overlap generation_pipeline\.store"):
        _validate(raw)
