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
from tests.config_factories import generation_correction_payload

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
        ({"timeout_seconds": 86_401}, "timeout_seconds"),
        ({"timeout_seconds": True}, "timeout_seconds"),
        ({"timeout_seconds": 1.5}, "timeout_seconds"),
        ({"provider_profile_id": ""}, "provider_profile_id"),
        ({"provider_profile_id": "bad id"}, "provider_profile_id"),
        ({"provider_profile_id": "../x"}, "provider_profile_id"),
        ({"preservation_mode": "loose"}, "preservation_mode"),
        ({"max_edit_rounds": -1}, "max_edit_rounds"),
        ({"max_edit_rounds": 101}, "max_edit_rounds"),
        ({"max_reference_images": 65}, "max_reference_images"),
        ({"max_extra_vlm_calls": 101}, "max_extra_vlm_calls"),
        ({"unknown_field": 1}, "unknown_field"),
    ],
)
def test_the_correction_block_refuses_invalid_values(updates: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        correction(**updates)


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
    ["runs", "models/generation", "../runs/x", "runs/../x", "/runs/x", "runs/ba d", "runs/.x"],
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
