"""G9a (decision 315): fields that had a hidden source default are now required profile values.

Each case deletes one key from the committed development profile and expects a refusal: a
missing field is never completed from the source (the refusal names the key or says that the
block must declare every setting). The override side is covered by the preservation tests (mask
dilation) and by the planner ledger path test below.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import RuntimeSettings

ROOT = Path(__file__).resolve().parents[2]
DEV = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))


def _qwen_route(raw: dict[str, Any]) -> dict[str, Any]:
    route: dict[str, Any] = raw["editor"]["local_services"]["qwen-image"]["qwen_image"]
    return route


def _images_route(raw: dict[str, Any]) -> dict[str, Any]:
    route: dict[str, Any] = raw["editor"]["openai_images_routes"]["sdxl-images-edit"]
    return route


CASES: tuple[tuple[str, Callable[[dict[str, Any]], dict[str, Any]], str], ...] = (
    ("vision-provider", lambda raw: raw["vision"], "provider"),
    ("vision-protocol", lambda raw: raw["vision"], "protocol"),
    ("qwen-condition-size-policy", _qwen_route, "condition_size_policy"),
    ("images-prompt-projection", _images_route, "prompt_projection"),
    ("planner-enabled", lambda raw: raw["requirement_planner"], "enabled"),
    ("planner-ledger-path", lambda raw: raw["requirement_planner"], "gemini_call_ledger_path"),
    ("policy-preservation-mode", lambda raw: raw["policy"], "preservation_mode"),
    ("policy-allow-global-edit", lambda raw: raw["policy"], "allow_global_edit"),
)


def test_the_committed_profile_validates() -> None:
    RuntimeSettings.model_validate(copy.deepcopy(DEV))


@pytest.mark.parametrize(("case", "block", "key"), CASES, ids=[case[0] for case in CASES])
def test_a_missing_value_is_refused_and_never_completed_from_source(
    case: str, block: Callable[[dict[str, Any]], dict[str, Any]], key: str
) -> None:
    raw = copy.deepcopy(DEV)
    del block(raw)[key]
    # Some blocks name the key, others refuse with "must declare every setting".
    with pytest.raises(ValueError, match=rf"{key}|every setting|must declare"):
        RuntimeSettings.model_validate(raw)


def test_a_planner_ledger_path_other_than_the_former_default_is_accepted() -> None:
    raw = copy.deepcopy(DEV)
    raw["requirement_planner"]["gemini_call_ledger_path"] = "./runs/planner-own-ledger.sqlite3"
    settings = RuntimeSettings.model_validate(raw)
    assert settings.requirement_planner is not None
    assert (
        settings.requirement_planner.gemini_call_ledger_path == "./runs/planner-own-ledger.sqlite3"
    )
