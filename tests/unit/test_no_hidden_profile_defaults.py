"""D9 and residual source defaults (decision 315): profile classes carry no hidden value.

``VisionSettings``, ``GeminiEditorSettings`` and ``LocalEditorSettings`` already refuse a profile
that omits a key (their before-validators), so a source default could only mislead a reader of the
class. The structural test pins that the fields allowed to have a default are exactly the
documented optional keys; the per-field tests show an override works and an omission is refused.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel, ValidationError

from image_correction import config as config_module
from image_correction.config import GeminiEditorSettings, LocalEditorSettings, VisionSettings

ROOT = Path(__file__).resolve().parents[2]
DEV = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))

# Fields that may keep a class default, each with the reason.
# Optional keys: absent means null.
VISION_DEFAULTED = frozenset(config_module._OPTIONAL_VISION_KEYS)
LOCAL_EDITOR_DEFAULTED = frozenset(
    {*config_module._LOCAL_EDITOR_OPTIONAL_KEYS, "flux_global_edit"}  # optional keys
)
GEMINI_EDITOR_DEFAULTED: frozenset[str] = frozenset()

CASES: tuple[tuple[type[BaseModel], dict[str, Any], frozenset[str]], ...] = (
    (VisionSettings, DEV["vision"], VISION_DEFAULTED),
    (GeminiEditorSettings, DEV["editor"]["gemini"], GEMINI_EDITOR_DEFAULTED),
    (LocalEditorSettings, DEV["editor"]["local"], LOCAL_EDITOR_DEFAULTED),
)
IDS = [case[0].__name__ for case in CASES]


@pytest.mark.parametrize(("cls", "payload", "defaulted"), CASES, ids=IDS)
def test_only_the_documented_optional_fields_have_a_source_default(
    cls: type[BaseModel], payload: dict[str, Any], defaulted: frozenset[str]
) -> None:
    has_default = {name for name, field in cls.model_fields.items() if not field.is_required()}
    assert has_default == defaulted
    cls.model_validate(copy.deepcopy(payload))


@pytest.mark.parametrize(("cls", "payload", "defaulted"), CASES, ids=IDS)
def test_omitting_any_required_field_is_refused(
    cls: type[BaseModel], payload: dict[str, Any], defaulted: frozenset[str]
) -> None:
    for name in sorted(set(cls.model_fields) - defaulted):
        incomplete = {key: value for key, value in payload.items() if key != name}
        with pytest.raises(ValueError, match="every setting"):
            cls.model_validate(copy.deepcopy(incomplete))


OVERRIDES: tuple[tuple[type[BaseModel], str, object], ...] = (
    # Decision 465: the per-image budget cannot be below image_transfer.max_transfer_bytes (the
    # dev profile's 16 MiB), so a non-default value lies above it.
    (VisionSettings, "max_image_bytes", 20_971_520),
    (VisionSettings, "max_total_image_bytes", 33_554_432),
    (VisionSettings, "request_timeout_seconds", 301.0),
    # Decision 1217: not below reference_transfer.max_transfer_bytes (the profile's 14,680,064).
    (GeminiEditorSettings, "max_image_bytes", 15_728_640),
    (GeminiEditorSettings, "max_total_image_bytes", 33_554_432),
    (GeminiEditorSettings, "request_timeout_seconds", 61.0),
    (GeminiEditorSettings, "max_concurrent_requests", 3),
    (LocalEditorSettings, "max_image_bytes", 2_097_152),
    (LocalEditorSettings, "inference_steps", 7),
    (LocalEditorSettings, "guidance_scale", 3.5),
    (LocalEditorSettings, "request_deadline_seconds", 450.0),
    (LocalEditorSettings, "worker_memory_poll_seconds", 0.037),
)


@pytest.mark.parametrize(("cls", "field", "value"), OVERRIDES, ids=lambda item: str(item)[:40])
def test_a_non_default_value_is_taken_from_the_profile(
    cls: type[BaseModel], field: str, value: object
) -> None:
    payload = next(item[1] for item in CASES if item[0] is cls)
    built = cls.model_validate({**copy.deepcopy(payload), field: value})
    assert getattr(built, field) == value


@pytest.mark.parametrize(("cls", "field", "value"), OVERRIDES, ids=lambda item: str(item)[:40])
def test_an_invalid_value_is_refused_not_replaced_by_a_default(
    cls: type[BaseModel], field: str, value: object
) -> None:
    payload = next(item[1] for item in CASES if item[0] is cls)
    for invalid in (None, "x", -1, True):
        if invalid is None and field in {"inference_steps", "guidance_scale"}:
            continue  # a nullable local-editor field (SDXL declares them)
        with pytest.raises(ValidationError):
            cls.model_validate({**copy.deepcopy(payload), field: invalid})
