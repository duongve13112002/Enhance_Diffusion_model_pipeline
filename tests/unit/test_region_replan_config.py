"""``correction.region_replan_max_attempts``: declared, overridable, refused if absent or bad.

R3-ALWAYS-IMAGE B4b (example E6, decision 315): the cap is a validated profile value with no
source default and no source ceiling; the production hook reads exactly the profile's value.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from image_correction.config import CorrectionSettings, RuntimeSettings, load_runtime_settings
from image_correction.correction_production import _region_replan_hook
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
def test_every_correction_capable_profile_declares_the_cap(path: Path) -> None:
    correction = yaml.safe_load(path.read_text(encoding="utf-8"))["correction"]
    value = correction.get("region_replan_max_attempts")
    assert type(value) is int and value == 1


def test_dev_profile_declares_today_s_value_and_accepts_other_non_negative_values() -> None:
    payload = dev_payload()
    assert payload["correction"]["region_replan_max_attempts"] == 1
    baseline = RuntimeSettings.model_validate(payload)
    assert baseline.correction is not None
    assert baseline.correction.region_replan_max_attempts == 1
    for value in (0, 2, 3, 1000):
        payload["correction"]["region_replan_max_attempts"] = value
        override = RuntimeSettings.model_validate(payload)
        assert override.correction is not None
        assert override.correction.region_replan_max_attempts == value
        assert override.model_dump(mode="json") != baseline.model_dump(mode="json")


def test_a_profile_without_the_key_is_refused() -> None:
    payload = dev_payload()
    del payload["correction"]["region_replan_max_attempts"]
    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("value", [-1, -1000, 1.5, 1.0, "1", "", None, True, False, [], {}])
def test_an_invalid_cap_is_refused(value: object) -> None:
    payload = dev_payload()
    payload["correction"]["region_replan_max_attempts"] = value
    with pytest.raises(ValueError, match="region_replan_max_attempts"):
        RuntimeSettings.model_validate(payload)


def test_the_field_has_no_source_ceiling_and_no_source_default() -> None:
    """Decision 315: a user-chosen number is a profile value, never a source constant."""

    field = CorrectionSettings.model_fields["region_replan_max_attempts"]
    assert field.is_required()
    assert {type(item).__name__ for item in field.metadata} == {"Ge", "Strict"}
    assert not any(hasattr(item, "le") or hasattr(item, "lt") for item in field.metadata)


def _resolved(value: int) -> object:
    payload = dev_payload()
    payload["correction"]["region_replan_max_attempts"] = value
    return replace(
        load_runtime_settings("configs/dev.yaml", ROOT),
        settings=RuntimeSettings.model_validate(payload),
    )


@pytest.mark.parametrize("value", [0, 1, 4])
def test_the_cap_reaches_the_gate_hook(value: int) -> None:
    """The setting has an effect: the hook carries exactly the profile's value."""

    hook = _region_replan_hook(
        _resolved(value),  # type: ignore[arg-type]
        lambda: None,  # type: ignore[arg-type,return-value]
    )
    assert hook.max_attempts == value
