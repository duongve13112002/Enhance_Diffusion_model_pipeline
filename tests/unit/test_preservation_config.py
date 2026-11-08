"""Configuration contract of the exterior-preservation metric (R-060, R3-PRES-REPORT)."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    ConfigurationError,
    CorrectionTechnicalVerificationSettings,
    ResolvedRuntimeSettings,
    load_runtime_settings,
)
from image_correction.correction_composition import technical_profiles_from_runtime
from image_correction.preservation_calibration import (
    PreservationCalibrationManifest,
    RowLabel,
)
from tests.support.preservation_calibration_fixtures import (
    PRE_REGISTRATION_BYTES,
    bad_rows,
    manifest,
    parameters,
    write,
)
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
REPORT_ROUTE = "flux2-klein-images-edit"
OFF_ROUTE = "sdxl-images-edit"
MANIFEST_PATH = "runs/preservation/route.manifest.json"
PRE_REGISTRATION_PATH = "docs/note/pre-registration.md"

OVERRIDES: dict[str, Any] = {
    "tile_px": 32,
    "exterior_margin_px": 2,
    "max_registration_shift_px": 6.0,
    "registration_min_overlap_fraction": 0.6,
    "registration_trim_fraction": 0.2,
    "local_shift_radius_px": 2,
    "colour_fit_trim_fraction": 0.2,
    "colour_fit_max_samples": 50_000,
    "max_colour_gain_deviation": 0.2,
    "max_colour_offset": 30.0,
    "min_exterior_tiles": 3,
    "min_tile_exterior_fraction": 0.6,
    "min_measured_exterior_fraction": 0.7,
    "tile_delta_e_threshold": 3.0,
    "tile_structure_threshold": 3.0,
    "pass_max_flagged_tile_ratio": 0.05,
    "reject_above_flagged_tile_ratio": 0.2,
}


def _data() -> dict[str, Any]:
    return yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))


def _load(tmp_path: Path, data: dict[str, Any]) -> ResolvedRuntimeSettings:
    directory = tmp_path / "configs"
    directory.mkdir(exist_ok=True)
    (directory / "test.yaml").write_text(yaml.safe_dump(data), encoding="utf-8", newline="\n")
    return load_runtime_settings("configs/test.yaml", tmp_path)


def _refused(tmp_path: Path, data: dict[str, Any], pattern: str) -> None:
    # The loader wraps validation errors; the precise reason lives on the cause.
    with pytest.raises(ConfigurationError) as info:
        _load(tmp_path, data)
    text = f"{info.value} {info.value.__cause__}"
    assert re.search(pattern, text), text


def _block(**parameter_overrides: Any) -> dict[str, Any]:
    return {"parameters": parameters(**parameter_overrides).model_dump(mode="python")}


def _calibration(sha256: str, **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "manifest_path": MANIFEST_PATH,
        "manifest_sha256": sha256,
        "pre_registration_path": PRE_REGISTRATION_PATH,
        "max_miss_rate_upper_bound": 0.05,
        "confidence": 0.95,
    }
    values.update(overrides)
    return values


def _route(data: dict[str, Any], route: str = REPORT_ROUTE, **updates: Any) -> dict[str, Any]:
    profile = data["correction"]["technical_verification"][route]
    profile.update(updates)
    return profile


def _install(tmp_path: Path, recorded: PreservationCalibrationManifest) -> str:
    target = tmp_path / MANIFEST_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    _install_pre_registration(tmp_path)
    return write(target, recorded)


def _install_pre_registration(
    tmp_path: Path, content: bytes = PRE_REGISTRATION_BYTES, location: str = PRE_REGISTRATION_PATH
) -> None:
    target = tmp_path / location
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)


def _gate_data(sha256: str, *, route: str = REPORT_ROUTE, **calibration: Any) -> dict[str, Any]:
    data = _data()
    block = _block()
    block["calibration"] = _calibration(sha256, **calibration)
    _route(data, route, outside_support_mode="gate", preservation_metric=block)
    return data


def test_tracked_profiles_declare_disabled_metrics_and_off_or_report() -> None:
    for path in sorted(tracked_configs(ROOT, "*.yaml", recursive=False)):
        text = path.read_text(encoding="utf-8")
        if "technical_verification:" not in text or path.name.startswith("preservation-"):
            continue
        profile = yaml.safe_load(text).get("correction") or {}
        for route, settings in (profile.get("technical_verification") or {}).items():
            assert "preservation_metric" in settings, (path.name, route)
            assert settings["preservation_metric"] is None, (path.name, route)
            assert settings["outside_support_mode"] in {"off", "report"}, (path.name, route)


def test_disabled_metric_is_retained_as_null_in_the_dump() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)
    correction = resolved.settings.model_dump(mode="json")["correction"]
    assert all(
        "preservation_metric" in profile and profile["preservation_metric"] is None
        for profile in correction["technical_verification"].values()
    )


def test_report_block_reaches_only_its_route_without_a_manifest(tmp_path: Path) -> None:
    data = _data()
    _route(data, preservation_metric=_block())
    profiles = technical_profiles_from_runtime(_load(tmp_path, data))
    binding = profiles[REPORT_ROUTE].preservation_metric
    assert binding is not None and binding.calibration_manifest_sha256 is None
    assert binding.parameters == parameters()
    assert profiles[REPORT_ROUTE].outside_support_mode == "report"
    assert all(
        profile.preservation_metric is None
        for route, profile in profiles.items()
        if route != REPORT_ROUTE
    )


@pytest.mark.parametrize("field", sorted(OVERRIDES))
def test_every_parameter_override_reaches_the_route_profile(tmp_path: Path, field: str) -> None:
    data = _data()
    _route(data, preservation_metric=_block(**{field: OVERRIDES[field]}))
    binding = technical_profiles_from_runtime(_load(tmp_path, data))[
        REPORT_ROUTE
    ].preservation_metric
    assert binding is not None
    assert getattr(binding.parameters, field) == OVERRIDES[field]
    assert getattr(binding.parameters, field) != getattr(parameters(), field)


@pytest.mark.parametrize("field", [*sorted(OVERRIDES), "metric_id"])
def test_every_parameter_is_required_explicitly(tmp_path: Path, field: str) -> None:
    data = _data()
    block = _block()
    del block["parameters"][field]
    _route(data, preservation_metric=block)
    _refused(tmp_path, data, field)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("metric_id", "dists_v1"),
        ("metric_id", "aligned_tiled_residual_v2"),
        ("tile_px", 7),
        ("tile_px", 16.0),
        ("tile_px", True),
        ("exterior_margin_px", -1),
        ("max_registration_shift_px", float("nan")),
        ("max_registration_shift_px", float("inf")),
        ("max_registration_shift_px", -1.0),
        ("registration_min_overlap_fraction", 0.0),
        ("registration_trim_fraction", 0.5),
        ("colour_fit_max_samples", 10),
        ("max_colour_gain_deviation", 1.5),
        ("min_exterior_tiles", 0),
        ("min_tile_exterior_fraction", 0.0),
        ("min_tile_exterior_fraction", 1.5),
        ("min_measured_exterior_fraction", 0.0),
        ("min_measured_exterior_fraction", float("nan")),
        ("tile_delta_e_threshold", 0.0),
        ("tile_structure_threshold", float("nan")),
        ("pass_max_flagged_tile_ratio", -0.1),
        ("reject_above_flagged_tile_ratio", 1.1),
        ("unknown_key", 1),
    ],
    ids=str,
)
def test_invalid_parameter_values_are_refused(field: str, value: Any) -> None:
    block = _block()
    block["parameters"][field] = value
    settings = copy.deepcopy(_data()["correction"]["technical_verification"][REPORT_ROUTE])
    settings["preservation_metric"] = block
    with pytest.raises(ValidationError):
        CorrectionTechnicalVerificationSettings.model_validate(settings)


@pytest.mark.parametrize("shift", [65.0, 1_000.0])
def test_the_registration_shift_has_no_source_ceiling(shift: float) -> None:
    # Decision 315: the search window is a tuning value of the profile; NaN, inf and negatives
    # stay refused (rows above).
    block = _block()
    block["parameters"]["max_registration_shift_px"] = shift
    settings = copy.deepcopy(_data()["correction"]["technical_verification"][REPORT_ROUTE])
    settings["preservation_metric"] = block
    parsed = CorrectionTechnicalVerificationSettings.model_validate(settings)
    metric = parsed.preservation_metric
    assert metric.parameters.max_registration_shift_px == shift  # type: ignore[union-attr]


def test_unknown_metric_id_is_named_as_unsupported() -> None:
    settings = copy.deepcopy(_data()["correction"]["technical_verification"][REPORT_ROUTE])
    block = _block()
    block["parameters"]["metric_id"] = "dists_v1"
    settings["preservation_metric"] = block
    with pytest.raises(ValidationError, match="unsupported"):
        CorrectionTechnicalVerificationSettings.model_validate(settings)


def test_decision_band_order_is_enforced() -> None:
    settings = copy.deepcopy(_data()["correction"]["technical_verification"][REPORT_ROUTE])
    block = _block()
    block["parameters"].update(pass_max_flagged_tile_ratio=0.5, reject_above_flagged_tile_ratio=0.1)
    settings["preservation_metric"] = block
    with pytest.raises(ValidationError, match="cannot exceed"):
        CorrectionTechnicalVerificationSettings.model_validate(settings)


def test_off_mode_refuses_the_block(tmp_path: Path) -> None:
    data = _data()
    _route(data, OFF_ROUTE, preservation_metric=_block())
    _refused(tmp_path, data, "requires outside_support_mode report or gate")


def test_report_mode_refuses_a_calibration_block(tmp_path: Path) -> None:
    data = _data()
    block = _block()
    block["calibration"] = _calibration("a" * 64)
    _route(data, preservation_metric=block)
    _refused(tmp_path, data, "report is uncalibrated")


def test_gate_without_any_block_is_refused_at_load(tmp_path: Path) -> None:
    data = _data()
    _route(data, outside_support_mode="gate")
    _refused(tmp_path, data, "gate requires calibration")


def test_gate_with_parameters_but_no_calibration_is_refused_at_load(tmp_path: Path) -> None:
    data = _data()
    _route(data, outside_support_mode="gate", preservation_metric=_block())
    _refused(tmp_path, data, "gate requires calibration")


def test_gate_with_a_missing_manifest_file_is_refused(tmp_path: Path) -> None:
    _refused(tmp_path, _gate_data("a" * 64), "gate requires calibration")


def test_gate_loads_with_a_matching_hash_bound_manifest(tmp_path: Path) -> None:
    sha256 = _install(tmp_path, manifest(route=REPORT_ROUTE))
    profiles = technical_profiles_from_runtime(_load(tmp_path, _gate_data(sha256)))
    profile = profiles[REPORT_ROUTE]
    assert profile.outside_support_mode == "gate"
    assert profile.preservation_metric is not None
    assert profile.preservation_metric.calibration_manifest_sha256 == sha256


def test_gate_is_refused_when_the_manifest_digest_differs(tmp_path: Path) -> None:
    _install(tmp_path, manifest(route=REPORT_ROUTE))
    _refused(tmp_path, _gate_data("0" * 64), "digest differs")


def test_gate_is_refused_when_the_manifest_file_changed(tmp_path: Path) -> None:
    sha256 = _install(tmp_path, manifest(route=REPORT_ROUTE))
    target = tmp_path / MANIFEST_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    data["label_protocol_id"] = "changed-protocol"
    target.write_text(json.dumps(data), encoding="utf-8")
    _refused(tmp_path, _gate_data(sha256), "digest differs")


def test_gate_is_refused_for_a_manifest_of_another_route(tmp_path: Path) -> None:
    sha256 = _install(tmp_path, manifest(route="another-route"))
    _refused(tmp_path, _gate_data(sha256), "different route")


def test_gate_is_refused_when_parameters_changed_after_calibration(tmp_path: Path) -> None:
    sha256 = _install(tmp_path, manifest(route=REPORT_ROUTE))
    data = _gate_data(sha256)
    _route(data)["preservation_metric"]["parameters"]["tile_delta_e_threshold"] = 2.4
    _refused(tmp_path, data, "different metric parameters")


def test_gate_is_refused_for_a_stale_implementation_version(tmp_path: Path) -> None:
    stale = manifest(route=REPORT_ROUTE).model_copy(update={"metric_implementation_version": "0"})
    sha256 = _install(tmp_path, stale)
    _refused(tmp_path, _gate_data(sha256), "stale")


def test_gate_bound_override_decides_acceptance(tmp_path: Path) -> None:
    # Thirty zero-miss rows reach 9.5%: refused at 0.05, accepted when the user sets 0.10.
    sha256 = _install(tmp_path, manifest(bad_rows(30), route=REPORT_ROUTE))
    _refused(tmp_path, _gate_data(sha256), "upper bound exceeds")
    loaded = _load(tmp_path, _gate_data(sha256, max_miss_rate_upper_bound=0.10))
    assert technical_profiles_from_runtime(loaded)[REPORT_ROUTE].outside_support_mode == "gate"


def test_gate_confidence_override_must_match_the_manifest(tmp_path: Path) -> None:
    sha256 = _install(tmp_path, manifest(bad_rows(59), route=REPORT_ROUTE, confidence=0.9))
    _refused(tmp_path, _gate_data(sha256), "confidence")
    _load(tmp_path, _gate_data(sha256, confidence=0.9))


def test_gate_is_refused_without_bad_evaluation_rows(tmp_path: Path) -> None:
    rows = tuple(row.model_copy(update={"label": RowLabel.GOOD}) for row in bad_rows(60))
    sha256 = _install(tmp_path, manifest(rows, route=REPORT_ROUTE))
    _refused(tmp_path, _gate_data(sha256), "no bad evaluation rows")


@pytest.mark.parametrize(
    "location",
    ["models/m.json", "../outside.json", "configs/../models/m.json", "tmp-absolute"],
    ids=str,
)
def test_gate_manifest_path_must_stay_in_the_approved_project_directories(
    tmp_path: Path, location: str
) -> None:
    sha256 = _install(tmp_path, manifest(route=REPORT_ROUTE))
    if location == "tmp-absolute":
        location = str((tmp_path.parent / "elsewhere.json").resolve())
    _refused(tmp_path, _gate_data(sha256, manifest_path=location), "gate requires calibration")


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_miss_rate_upper_bound": 0.0},
        {"max_miss_rate_upper_bound": 1.0},
        {"max_miss_rate_upper_bound": float("nan")},
        {"confidence": 0.0},
        {"confidence": 1.0},
        {"manifest_sha256": "xyz"},
        {"manifest_path": ""},
        {"pre_registration_path": ""},
        {"unknown": 1},
    ],
    ids=str,
)
def test_invalid_calibration_values_are_refused(overrides: dict[str, Any]) -> None:
    settings = copy.deepcopy(_data()["correction"]["technical_verification"][REPORT_ROUTE])
    block = _block()
    block["calibration"] = _calibration("a" * 64, **overrides)
    settings.update(outside_support_mode="gate", preservation_metric=block)
    with pytest.raises(ValidationError):
        CorrectionTechnicalVerificationSettings.model_validate(settings)


@pytest.mark.parametrize(
    "key",
    [
        "manifest_path",
        "manifest_sha256",
        "pre_registration_path",
        "max_miss_rate_upper_bound",
        "confidence",
    ],
)
def test_every_calibration_key_is_required(key: str) -> None:
    settings = copy.deepcopy(_data()["correction"]["technical_verification"][REPORT_ROUTE])
    block = _block()
    block["calibration"] = _calibration("a" * 64)
    del block["calibration"][key]
    settings.update(outside_support_mode="gate", preservation_metric=block)
    with pytest.raises(ValidationError, match=key):
        CorrectionTechnicalVerificationSettings.model_validate(settings)


def test_a_configured_metric_requires_numpy_at_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util

    real = importlib.util.find_spec

    def without_numpy(name: str, *args: Any, **kwargs: Any) -> Any:
        return None if name == "numpy" else real(name, *args, **kwargs)

    data = _data()
    _route(data, preservation_metric=_block())
    monkeypatch.setattr(importlib.util, "find_spec", without_numpy)
    _refused(tmp_path, data, "requires numpy")


def test_the_request_dataclass_has_no_hidden_gate_default() -> None:
    from image_correction.technical_verifier import TechnicalVerificationRequest

    field = TechnicalVerificationRequest.model_fields["outside_support_mode"]
    assert field.is_required()


def test_example_fragment_validates_as_report_and_as_gate() -> None:
    fragment = yaml.safe_load(
        (ROOT / "docs/examples/preservation-metric.example.yaml").read_text(encoding="utf-8")
    )
    settings = fragment["technical_verification"]["example-route"]
    report = CorrectionTechnicalVerificationSettings.model_validate(copy.deepcopy(settings))
    assert report.outside_support_mode == "report"
    assert report.preservation_metric is not None
    assert report.preservation_metric.parameters.metric_id == "aligned_tiled_residual_v1"
    gate = copy.deepcopy(settings)
    gate["outside_support_mode"] = "gate"
    gate["preservation_metric"]["calibration"] = _calibration("a" * 64)
    assert (
        CorrectionTechnicalVerificationSettings.model_validate(gate).outside_support_mode == "gate"
    )


def test_example_label_round_config_matches_the_kit_schema() -> None:
    from image_correction.preservation_label_kit import LabelRoundConfig

    raw = json.loads(
        (ROOT / "configs/preservation-label-round.example.json").read_text(encoding="utf-8")
    )
    assert LabelRoundConfig.model_validate(raw).routes


def test_gate_is_refused_when_the_pre_registration_file_is_missing(tmp_path: Path) -> None:
    sha256 = _install(tmp_path, manifest(route=REPORT_ROUTE))
    (tmp_path / PRE_REGISTRATION_PATH).unlink()
    _refused(tmp_path, _gate_data(sha256), "gate requires calibration")


def test_gate_is_refused_when_the_pre_registration_file_changed(tmp_path: Path) -> None:
    sha256 = _install(tmp_path, manifest(route=REPORT_ROUTE))
    _install_pre_registration(tmp_path, PRE_REGISTRATION_BYTES + b" edited after labelling")
    _refused(tmp_path, _gate_data(sha256), "pre-registration file digest differs")


def test_gate_pre_registration_path_override_selects_the_checked_file(tmp_path: Path) -> None:
    sha256 = _install(tmp_path, manifest(route=REPORT_ROUTE))
    _install_pre_registration(tmp_path, b"unrelated")
    other = "configs/pre-registration-copy.md"
    _install_pre_registration(tmp_path, PRE_REGISTRATION_BYTES, other)
    _refused(tmp_path, _gate_data(sha256), "pre-registration file digest differs")
    loaded = _load(tmp_path, _gate_data(sha256, pre_registration_path=other))
    assert technical_profiles_from_runtime(loaded)[REPORT_ROUTE].outside_support_mode == "gate"


@pytest.mark.parametrize(
    "location",
    ["models/pre.md", "../outside.md", "docs/../models/pre.md", "tmp-absolute"],
    ids=str,
)
def test_gate_pre_registration_path_must_stay_in_the_approved_project_directories(
    tmp_path: Path, location: str
) -> None:
    sha256 = _install(tmp_path, manifest(route=REPORT_ROUTE))
    if location == "tmp-absolute":
        location = str((tmp_path.parent / "elsewhere.md").resolve())
    elif location == "models/pre.md":
        # A matching file in an unapproved directory must still be refused by location.
        _install_pre_registration(tmp_path, PRE_REGISTRATION_BYTES, location)
    _refused(
        tmp_path, _gate_data(sha256, pre_registration_path=location), "gate requires calibration"
    )


def test_gate_is_refused_for_an_oversized_pre_registration_file(tmp_path: Path) -> None:
    from image_correction.preservation_calibration import MAX_PRE_REGISTRATION_BYTES

    sha256 = _install(tmp_path, manifest(route=REPORT_ROUTE))
    _install_pre_registration(tmp_path, b"x" * (MAX_PRE_REGISTRATION_BYTES + 1))
    _refused(tmp_path, _gate_data(sha256), "size bound")


def test_report_mode_does_not_require_a_pre_registration_file(tmp_path: Path) -> None:
    data = _data()
    _route(data, preservation_metric=_block())
    _load(tmp_path, data)
