"""``correction.global_structure``: declared, overridable, refused if absent or bad (R-028).

Decisions 512, 315 and pre-mortem 8.1, 8.4, 8.5. Every committed profile carries the block; the
values are uncalibrated placeholders that are measured and recorded but decide nothing while
``automatic_global_pass`` is not ``structure_verified``. The block has no source default and no
source ceiling.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.candidate_coordinator import candidate_settings_from_runtime
from image_correction.config import CorrectionSettings, RuntimeSettings, load_runtime_settings
from image_correction.correction_composition import (
    global_structure_decides_from,
    global_structure_parameters_from,
)
from image_correction.global_structure_metrics import GlobalStructureParameters
from image_correction.reviewed_authorizations import runtime_config_sha256
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
PROFILES = sorted(
    path
    for path in tracked_configs(ROOT, "*.yaml")
    if "overlays" not in path.relative_to(ROOT).parts
    and isinstance(yaml.safe_load(path.read_text(encoding="utf-8")), dict)
    and isinstance(yaml.safe_load(path.read_text(encoding="utf-8")).get("correction"), dict)
)
FIELDS = tuple(GlobalStructureParameters.model_fields)
ALTERNATIVE: dict[str, Any] = {
    "edge_agreement_min": 0.9,
    "largest_changed_component_max_fraction": 0.2,
    "min_changed_area_fraction": 0.01,
    "min_edge_pixel_fraction": 0.02,
    "edge_min_gradient": 64,
    "edge_density_fraction": 0.25,
    "edge_match_tolerance_px": 3,
    "changed_dilation_px": 4,
    "min_dimension_px": 32,
    "analysis_max_side_px": 384,
    "max_image_pixels": 33_554_432,
}


def dev_payload() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def test_the_profile_set_under_test_is_not_empty() -> None:
    assert len(PROFILES) >= 12


@pytest.mark.parametrize("path", PROFILES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_every_correction_profile_declares_the_block_and_stays_dark(path: Path) -> None:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))["correction"]
    assert set(raw["global_structure"]) == set(FIELDS)
    # Profiles outside automatic mode omit the key; the others keep it dark.
    assert raw["review"].get("automatic_global_pass") in (None, "completed_unverified_only")
    assert "structure_calibration" not in raw["review"]
    GlobalStructureParameters(**raw["global_structure"])


def test_the_block_has_no_source_default_and_no_source_ceiling() -> None:
    """Decision 315: a deployment number is a profile value, never a source constant."""

    assert CorrectionSettings.model_fields["global_structure"].is_required()
    for name, field in GlobalStructureParameters.model_fields.items():
        assert field.is_required(), name
    # Integer values carry no upper bound; a fraction is bounded by its own domain only.
    for name in (
        "edge_min_gradient",
        "edge_match_tolerance_px",
        "changed_dilation_px",
        "min_dimension_px",
        "analysis_max_side_px",
        "max_image_pixels",
    ):
        metadata = GlobalStructureParameters.model_fields[name].metadata
        assert not any(hasattr(item, "le") or hasattr(item, "lt") for item in metadata), name
    huge = GlobalStructureParameters(**(ALTERNATIVE | {"max_image_pixels": 10**12}))
    assert huge.max_image_pixels == 10**12


def test_a_profile_without_the_block_is_refused() -> None:
    payload = dev_payload()
    del payload["correction"]["global_structure"]
    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


def test_structure_verified_cannot_be_selected_without_the_block() -> None:
    payload = dev_payload()
    review = payload["correction"]["review"]
    review["automatic_global_pass"] = "structure_verified"
    review["structure_calibration"] = {"run_id": "calib-run-1", "report_sha256": "b" * 64}
    selected = RuntimeSettings.model_validate(copy.deepcopy(payload)).correction
    assert selected is not None and selected.review.automatic_global_pass == "structure_verified"
    del payload["correction"]["global_structure"]
    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("field", FIELDS)
def test_each_value_can_be_overridden_and_changes_the_profile_and_the_pipeline_input(
    field: str,
) -> None:
    payload = dev_payload()
    baseline = RuntimeSettings.model_validate(copy.deepcopy(payload))
    assert baseline.correction is not None
    assert payload["correction"]["global_structure"][field] != ALTERNATIVE[field]
    payload["correction"]["global_structure"][field] = ALTERNATIVE[field]
    override = RuntimeSettings.model_validate(payload)
    assert override.correction is not None
    assert getattr(override.correction.global_structure, field) == ALTERNATIVE[field]
    assert override.model_dump(mode="json") != baseline.model_dump(mode="json")
    assert runtime_config_sha256(SimpleNamespace(settings=override)) != runtime_config_sha256(
        SimpleNamespace(settings=baseline)
    )
    # The value reaches both consumers: the pipeline route and the coordinator settings.
    assert getattr(global_structure_parameters_from(override), field) == ALTERNATIVE[field]
    candidate = candidate_settings_from_runtime(
        replace(load_runtime_settings("configs/dev.yaml", ROOT), settings=override)
    )
    assert candidate.global_structure is not None
    assert getattr(candidate.global_structure, field) == ALTERNATIVE[field]


@pytest.mark.parametrize("field", FIELDS)
def test_a_missing_value_is_refused(field: str) -> None:
    payload = dev_payload()
    del payload["correction"]["global_structure"][field]
    with pytest.raises(ValueError, match="global_structure"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("edge_agreement_min", "high"),
        ("edge_agreement_min", 0.0),
        ("edge_agreement_min", 1.01),
        ("edge_agreement_min", float("nan")),
        ("largest_changed_component_max_fraction", -0.1),
        ("largest_changed_component_max_fraction", float("inf")),
        ("min_changed_area_fraction", 0),
        ("min_edge_pixel_fraction", 1.0),
        ("edge_density_fraction", 1.0),
        ("edge_density_fraction", True),
        ("edge_min_gradient", 0),
        ("edge_match_tolerance_px", -1),
        ("changed_dilation_px", 1.5),
        ("min_dimension_px", 2),
        ("analysis_max_side_px", 2),
        ("max_image_pixels", 0),
        ("max_image_pixels", "67108864"),
    ],
)
def test_an_invalid_value_is_refused(field: str, bad: Any) -> None:
    payload = dev_payload()
    payload["correction"]["global_structure"][field] = bad
    with pytest.raises(ValueError, match="global_structure"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("floor", "maximum"), [(0.2, 0.1), (0.1000001, 0.1), (1.0, 0.99), (0.5, 0.0001)]
)
def test_a_floor_above_the_component_maximum_is_refused(floor: float, maximum: float) -> None:
    """F4 (B1 fix 1): the floor would silently switch the maximum off."""

    payload = dev_payload()
    block = payload["correction"]["global_structure"]
    block["min_changed_area_fraction"] = floor
    block["largest_changed_component_max_fraction"] = maximum
    with pytest.raises(ValueError, match="min_changed_area_fraction must not exceed"):
        RuntimeSettings.model_validate(payload)


def test_a_floor_equal_to_the_component_maximum_is_accepted() -> None:
    payload = dev_payload()
    block = payload["correction"]["global_structure"]
    block["min_changed_area_fraction"] = block["largest_changed_component_max_fraction"] = 0.05
    assert RuntimeSettings.model_validate(payload).correction is not None


def test_the_deciding_mode_is_the_structure_verified_selection_and_nothing_else() -> None:
    """F1 (B1 fix 1): the pixel verdict decides only when the profile selects the structure mode."""

    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert global_structure_decides_from(settings) is False
    payload = dev_payload()
    review = payload["correction"]["review"]
    calibration = {"run_id": "calib-run-1", "report_sha256": "b" * 64}
    for mode, expected in (("completed_unverified_only", False), ("structure_verified", True)):
        review["automatic_global_pass"] = mode
        review.pop("structure_calibration", None)
        if expected:
            review["structure_calibration"] = calibration
        assert global_structure_decides_from(RuntimeSettings.model_validate(payload)) is expected
    with pytest.raises(TypeError):
        global_structure_decides_from(object())


@pytest.mark.parametrize("path", PROFILES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_no_committed_profile_lets_the_pixel_verdict_decide(path: Path) -> None:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))["correction"]["review"]
    assert raw.get("automatic_global_pass") != "structure_verified"


@pytest.mark.parametrize("block", [None, {}, [], "on", {"edge_agreement_min": 0.8}])
def test_a_malformed_block_is_refused(block: object) -> None:
    payload = dev_payload()
    payload["correction"]["global_structure"] = block
    with pytest.raises(ValueError, match="global_structure"):
        RuntimeSettings.model_validate(payload)


def test_an_unknown_key_in_the_block_is_refused() -> None:
    payload = dev_payload()
    payload["correction"]["global_structure"]["margin"] = 4
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(payload)


def test_the_parameter_accessor_needs_correction_settings() -> None:
    with pytest.raises(TypeError):
        global_structure_parameters_from(object())
    settings = load_runtime_settings("configs/dev.yaml", ROOT).settings
    assert settings.correction is not None
    assert global_structure_parameters_from(settings) == settings.correction.global_structure


def test_the_production_coordinator_settings_carry_the_profile_block() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    candidate = candidate_settings_from_runtime(resolved)
    assert resolved.settings.correction is not None
    assert candidate.global_structure == resolved.settings.correction.global_structure
