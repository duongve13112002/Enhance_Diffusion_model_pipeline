"""``requirement_planner.edit_fold_check`` (T-FOLD-RISKS, decision 562; R-261, decision 315).

Committed value ``off`` in every shipped profile, a non-default override that reaches the
settings and the composed services, and a refusal for each missing or invalid value.
"""

from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import EditFoldCheckSettings, RequirementPlannerSettings
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]


def planner_raw() -> dict[str, Any]:
    # Decision 1011: the committed block omits ``planner_provider_id`` (it compiles from
    # ``vlm_role_backends.edit_planner``); a standalone planner block states it.
    block = copy.deepcopy(
        yaml.safe_load((ROOT / "configs/dev.yaml").read_text("utf-8"))["requirement_planner"]
    )
    block["planner_provider_id"] = "local"
    return block


def test_every_shipped_profile_commits_the_check_off() -> None:
    seen = 0
    for path in tracked_configs(ROOT):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        block = raw.get("requirement_planner") if isinstance(raw, dict) else None
        if not isinstance(block, dict) or "sqlite_driver" not in block:
            continue
        seen += 1
        assert block["edit_fold_check"] == {"mode": "off", "timeout_seconds": 60.0}, path
    assert seen >= 21


def test_a_non_default_value_of_each_key_reaches_the_settings() -> None:
    raw = planner_raw()
    raw["edit_fold_check"] = {"mode": "cross_check", "timeout_seconds": 12.5}
    parsed = RequirementPlannerSettings.model_validate(raw)
    assert parsed.edit_fold_check.mode == "cross_check"
    assert parsed.edit_fold_check.timeout_seconds == 12.5


def test_a_missing_planner_key_is_refused_not_defaulted() -> None:
    raw = planner_raw()
    del raw["edit_fold_check"]
    with pytest.raises(ValidationError, match="every setting explicitly"):
        RequirementPlannerSettings.model_validate(raw)


@pytest.mark.parametrize("key", ["mode", "timeout_seconds"])
def test_a_missing_leaf_is_refused_not_defaulted(key: str) -> None:
    block: dict[str, Any] = {"mode": "off", "timeout_seconds": 5.0}
    del block[key]
    with pytest.raises(ValidationError, match="every setting explicitly"):
        EditFoldCheckSettings.model_validate(block)


@pytest.mark.parametrize(
    "block",
    [
        {"mode": "on", "timeout_seconds": 5.0},
        {"mode": False, "timeout_seconds": 5.0},
        {"mode": "off", "timeout_seconds": 0},
        {"mode": "off", "timeout_seconds": 0.0},
        {"mode": "off", "timeout_seconds": -1.0},
        {"mode": "off", "timeout_seconds": math.inf},
        {"mode": "off", "timeout_seconds": math.nan},
        {"mode": "off", "timeout_seconds": "5"},
        {"mode": "off", "timeout_seconds": True},
        {"mode": "off", "timeout_seconds": 5.0, "extra": 1},
    ],
)
def test_an_invalid_leaf_is_refused(block: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        EditFoldCheckSettings.model_validate(block)


def test_cross_check_needs_a_check_timeout_inside_the_planner_deadline() -> None:
    raw = planner_raw()
    raw["edit_fold_check"] = {
        "mode": "cross_check",
        "timeout_seconds": raw["request_timeout_seconds"],
    }
    with pytest.raises(ValidationError, match="smaller than"):
        RequirementPlannerSettings.model_validate(raw)


def test_cross_check_is_refused_for_a_gemini_primary_planner() -> None:
    raw = planner_raw()
    raw["edit_fold_check"] = {"mode": "cross_check", "timeout_seconds": 5.0}
    raw["planner_provider_id"] = "gemini"
    raw["local_attempts"] = None
    raw["gemini_planner"] = {
        "model": "gemini-3.1-flash-lite",
        "transport_retries": 0,
        "repair_attempts": 0,
        "sampling_temperature": None,
        "response_format_mode": "provider_json_schema",
        "max_output_tokens": 8192,
        "image_transfer": {
            "max_transfer_bytes": 4_194_304,
            "max_edge_px": 1024,
            "min_edge_px": 256,
            "max_aspect_error": 0.01,
        },
        "trust_env": False,
    }
    with pytest.raises(ValidationError, match="cannot answer the order check"):
        RequirementPlannerSettings.model_validate(raw)
    # The same backend with the check off is not refused for that reason.
    raw["edit_fold_check"] = {"mode": "off", "timeout_seconds": 5.0}
    try:
        RequirementPlannerSettings.model_validate(raw)
    except ValidationError as error:
        assert "cannot answer the order check" not in str(error)
