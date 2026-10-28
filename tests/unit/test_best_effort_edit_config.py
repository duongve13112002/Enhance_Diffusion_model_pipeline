"""``correction.best_effort_edit.enabled``: declared, overridable, refused if absent or bad.

R3-ALWAYS-IMAGE B3b-1 declares the setting; B3b-2 reads it (``candidate_settings_from_runtime``).
These tests prove the profile contract; the behaviour is proved in ``test_best_effort_flow.py``
and the runtime mapping is the last test of this module.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from image_correction.candidate_coordinator import candidate_settings_from_runtime
from image_correction.config import (
    CorrectionBestEffortEditSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import is_partial_overlay

ROOT = Path(__file__).resolve().parents[2]
PROFILES = sorted(
    path
    for path in tracked_configs(ROOT, "*.yaml")
    if not is_partial_overlay(path.relative_to(ROOT).as_posix())
    and isinstance(yaml.safe_load(path.read_text(encoding="utf-8")), dict)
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


@pytest.mark.parametrize("enabled", [True, False])
def test_the_switch_reaches_the_candidate_coordinator_settings(enabled: bool) -> None:
    """The setting has an effect: the coordinator reads exactly the profile's value."""

    payload = dev_payload()
    payload["correction"]["best_effort_edit"]["enabled"] = enabled
    resolved = replace(
        load_runtime_settings("configs/dev.yaml", ROOT),
        settings=RuntimeSettings.model_validate(payload),
    )
    assert candidate_settings_from_runtime(resolved).best_effort_edit is enabled
