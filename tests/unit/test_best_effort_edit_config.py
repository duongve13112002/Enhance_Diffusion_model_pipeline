"""``correction.best_effort_edit.enabled``: declared, overridable, refused if absent or bad.

R3-ALWAYS-IMAGE B3b-1 declares the setting; it takes effect only once the plan-less
best-effort request exists (B3b-2), so these tests prove the profile contract, not behaviour.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from image_correction.config import (
    CorrectionBestEffortEditSettings,
    RuntimeSettings,
    load_runtime_settings,
)

ROOT = Path(__file__).resolve().parents[2]
PROFILES = sorted(
    path
    for path in (ROOT / "configs").rglob("*.yaml")
    if isinstance(yaml.safe_load(path.read_text(encoding="utf-8")), dict)
    and isinstance(yaml.safe_load(path.read_text(encoding="utf-8")).get("correction"), dict)
)


def dev_payload() -> dict[str, object]:
    return load_runtime_settings("configs/dev.yaml", ROOT).settings.model_dump(mode="python")


def test_the_profile_set_under_test_is_not_empty() -> None:
    assert len(PROFILES) >= 12


@pytest.mark.parametrize("path", PROFILES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_every_correction_capable_profile_declares_the_switch(path: Path) -> None:
    correction = yaml.safe_load(path.read_text(encoding="utf-8"))["correction"]
    block = correction.get("best_effort_edit")
    assert isinstance(block, dict) and set(block) == {"enabled"}
    assert isinstance(block["enabled"], bool)


def test_dev_profile_declares_today_s_value_and_accepts_the_other_one() -> None:
    payload = dev_payload()
    assert payload["correction"]["best_effort_edit"] == {"enabled": True}
    baseline = RuntimeSettings.model_validate(payload)
    assert baseline.correction is not None and baseline.correction.best_effort_edit.enabled is True
    payload["correction"]["best_effort_edit"]["enabled"] = False
    override = RuntimeSettings.model_validate(payload)
    assert override.correction is not None and override.correction.best_effort_edit.enabled is False
    assert override.model_dump(mode="json") != baseline.model_dump(mode="json")


def test_a_profile_without_the_block_is_refused() -> None:
    payload = dev_payload()
    del payload["correction"]["best_effort_edit"]
    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("value", ["true", "false", 1, 0, None, "", [], {}, 1.0])
def test_a_non_boolean_switch_is_refused(value: object) -> None:
    payload = dev_payload()
    payload["correction"]["best_effort_edit"]["enabled"] = value
    with pytest.raises(ValueError, match="enabled"):
        RuntimeSettings.model_validate(payload)


def test_a_missing_or_extra_key_in_the_block_is_refused() -> None:
    payload = dev_payload()
    payload["correction"]["best_effort_edit"] = {}
    with pytest.raises(ValueError, match="enabled"):
        RuntimeSettings.model_validate(payload)
    payload["correction"]["best_effort_edit"] = {"enabled": True, "extra": True}
    with pytest.raises(ValueError, match="extra"):
        RuntimeSettings.model_validate(payload)


def test_the_block_model_is_strict_and_frozen() -> None:
    assert CorrectionBestEffortEditSettings(enabled=False).enabled is False
    with pytest.raises(ValueError):
        CorrectionBestEffortEditSettings(enabled="yes")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        CorrectionBestEffortEditSettings(enabled=True).enabled = False  # type: ignore[misc]
