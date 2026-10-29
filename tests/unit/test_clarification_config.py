"""``correction.clarification``: declared, overridable, refused if absent or bad (R-260, R-070).

The behaviour is proved in ``test_clarification_flow.py``; this module proves the profile
contract and that both values reach the gate.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from image_correction.config import (
    CorrectionClarificationSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.requirement_runtime import _clarification_limit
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


def resolved_with(enabled: bool, limit: int):  # type: ignore[no-untyped-def]
    payload = dev_payload()
    payload["correction"]["clarification"] = {
        "enabled": enabled,
        "max_question_characters": limit,
    }
    return replace(
        load_runtime_settings("configs/dev.yaml", ROOT),
        settings=RuntimeSettings.model_validate(payload),
    )


def test_the_profile_set_under_test_is_not_empty() -> None:
    assert len(PROFILES) >= 12


@pytest.mark.parametrize("path", PROFILES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_every_correction_capable_profile_declares_both_values(path: Path) -> None:
    correction = yaml.safe_load(path.read_text(encoding="utf-8"))["correction"]
    block = correction.get("clarification")
    assert isinstance(block, dict) and set(block) == {"enabled", "max_question_characters"}
    assert type(block["enabled"]) is bool
    assert type(block["max_question_characters"]) is int and block["max_question_characters"] >= 1


def test_dev_profile_declares_today_s_values_and_accepts_other_ones() -> None:
    payload = dev_payload()
    assert payload["correction"]["clarification"] == {
        "enabled": True,
        "max_question_characters": 200,
    }
    baseline = RuntimeSettings.model_validate(payload)
    payload["correction"]["clarification"] = {"enabled": False, "max_question_characters": 37}
    override = RuntimeSettings.model_validate(payload)
    assert override.correction is not None and baseline.correction is not None
    assert override.correction.clarification.enabled is False
    assert override.correction.clarification.max_question_characters == 37
    assert override.model_dump(mode="json") != baseline.model_dump(mode="json")


def test_a_profile_without_the_block_is_refused() -> None:
    payload = dev_payload()
    del payload["correction"]["clarification"]
    with pytest.raises(ValueError, match="must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("value", ["true", "false", 1, 0, None, "", [], {}, 1.0])
def test_a_non_boolean_switch_is_refused(value: object) -> None:
    payload = dev_payload()
    payload["correction"]["clarification"]["enabled"] = value
    with pytest.raises(ValueError, match="enabled"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("value", [0, -1, -200, True, False, "200", 200.0, None, [], {}])
def test_an_invalid_question_limit_is_refused(value: object) -> None:
    payload = dev_payload()
    payload["correction"]["clarification"]["max_question_characters"] = value
    with pytest.raises(ValueError, match="max_question_characters"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("missing", ["enabled", "max_question_characters"])
def test_a_missing_key_in_the_block_is_refused(missing: str) -> None:
    payload = dev_payload()
    del payload["correction"]["clarification"][missing]
    with pytest.raises(ValueError, match=missing):
        RuntimeSettings.model_validate(payload)


def test_an_extra_key_in_the_block_is_refused() -> None:
    payload = dev_payload()
    payload["correction"]["clarification"]["extra"] = True
    with pytest.raises(ValueError, match="extra"):
        RuntimeSettings.model_validate(payload)


def test_the_block_model_is_strict_and_frozen() -> None:
    block = CorrectionClarificationSettings(enabled=True, max_question_characters=5)
    assert block.max_question_characters == 5
    with pytest.raises(ValueError):
        CorrectionClarificationSettings(
            enabled="yes",  # type: ignore[arg-type]
            max_question_characters=5,
        )
    with pytest.raises(ValueError):
        block.enabled = False  # type: ignore[misc]


@pytest.mark.parametrize(
    ("enabled", "limit", "expected"),
    [(True, 200, 200), (True, 37, 37), (False, 200, None), (False, 37, None)],
)
def test_the_values_reach_the_gate_limit(enabled: bool, limit: int, expected: int | None) -> None:
    """Off is ``None`` (the gate then ignores every question); on is exactly the profile value."""

    assert _clarification_limit(resolved_with(enabled, limit)) == expected
