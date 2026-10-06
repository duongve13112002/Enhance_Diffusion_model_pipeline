"""Configuration tests for the per-route bounded-drift thresholds (R3-P, decision 153)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.correction_composition import technical_profiles_from_runtime
from tests.bounded_drift_fixtures import bounded_drift_payload

ROOT = Path(__file__).resolve().parents[2]


def _payload() -> dict[str, Any]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def _technical(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return payload["correction"]["technical_verification"]


def test_bounded_drift_mode_requires_thresholds_on_every_verified_route() -> None:
    payload = _payload()
    payload["policy"]["preservation_mode"] = "bounded_drift"
    with pytest.raises(ValueError, match="threshold set on every verified route"):
        RuntimeSettings.model_validate(payload)
    routes = sorted(_technical(payload))
    for route in routes[:-1]:
        _technical(payload)[route]["bounded_drift"] = bounded_drift_payload()
    with pytest.raises(ValueError, match="threshold set on every verified route"):
        RuntimeSettings.model_validate(payload)
    _technical(payload)[routes[-1]]["bounded_drift"] = bounded_drift_payload()
    settings = RuntimeSettings.model_validate(payload)
    assert settings.policy.preservation_mode == "bounded_drift"


def test_non_default_thresholds_reach_only_their_route() -> None:
    payload = _payload()
    for settings in _technical(payload).values():
        settings["bounded_drift"] = bounded_drift_payload()
    _technical(payload)["sdxl-images-edit"]["bounded_drift"] = bounded_drift_payload(
        local={"max_leak_ratio": 0.03}, seam={"seam_band_px": 3}
    )
    resolved = replace(
        load_runtime_settings("configs/dev.yaml", ROOT),
        settings=RuntimeSettings.model_validate(payload),
    )
    profiles = technical_profiles_from_runtime(resolved)
    changed = profiles["sdxl-images-edit"].bounded_drift
    other = profiles["flux2-klein-images-edit"].bounded_drift
    assert changed is not None and other is not None
    assert (changed.local.max_leak_ratio, changed.seam.seam_band_px) == (0.03, 3)
    assert (other.local.max_leak_ratio, other.seam.seam_band_px) == (0.02, 2)


def test_an_absent_threshold_set_keeps_the_configuration_digest() -> None:
    # exclude_if drops an absent set from the dump, so profiles that do not declare it
    # keep the configuration digest their stored evidence was bound to.
    dumped = load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="json")
    for settings in dumped["correction"]["technical_verification"].values():
        assert "bounded_drift" not in settings
    payload = _payload()
    _technical(payload)["sdxl-images-edit"]["bounded_drift"] = bounded_drift_payload()
    declared = RuntimeSettings.model_validate(payload).model_dump(mode="json")
    assert "bounded_drift" in declared["correction"]["technical_verification"]["sdxl-images-edit"]


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("local", "max_leak_ratio", 0.9),
        ("local", "min_edge_ssim", 0.0),
        ("common", "max_working_bytes", 1),
        ("seam", "seam_band_px", 0),
        ("common", "unknown", 1),
    ],
)
def test_invalid_thresholds_fail_configuration_loading(
    section: str, field: str, value: object
) -> None:
    payload = _payload()
    _technical(payload)["sdxl-images-edit"]["bounded_drift"] = bounded_drift_payload(
        **{section: {field: value}}
    )
    with pytest.raises(ValueError, match=field):
        RuntimeSettings.model_validate(payload)


def test_tracked_profiles_declare_the_preservation_mode() -> None:
    # ATK-CFG-02: the preservation mode is a material setting, so every tracked profile
    # with a policy block writes it explicitly and a later change of the source default
    # can never silently move an existing deployment to another mode.
    checked: list[str] = []
    for path in sorted((ROOT / "configs").rglob("*.yaml")):
        if path.name.endswith(".local.yaml"):
            continue
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(document, dict) or not isinstance(document.get("policy"), dict):
            continue
        relative = path.relative_to(ROOT).as_posix()
        checked.append(relative)
        assert "preservation_mode" in document["policy"], relative
        # Until the calibration separates its sets (N057), no tracked profile selects
        # bounded drift.
        assert document["policy"]["preservation_mode"] != "bounded_drift", relative
    assert {"configs/dev.yaml", "configs/linux-h200.yaml"} <= set(checked)
    assert load_runtime_settings(
        "configs/linux-h200.yaml", ROOT
    ).settings.policy.preservation_mode == ("pixel_exact")
