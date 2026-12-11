"""Reader-2 explicit policy admission; CPU only, no provider/client construction."""

import copy
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import ImageReaderSettings, LanguageFieldsSettings, RuntimeSettings

ROOT = Path(__file__).resolve().parents[2]


def fields():
    return yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))[
        "requirement_planner"
    ]["language_fields"]


def test_missing_model_reader_block_refuses_even_when_parent_off():
    raw = fields()
    del raw["model_text_reader"]
    with pytest.raises(ValidationError, match="declare every"):
        LanguageFieldsSettings.model_validate(raw)


@pytest.mark.parametrize("key", ImageReaderSettings.model_fields)
def test_every_model_reader_setting_is_required(key):
    raw = fields()
    del raw["model_text_reader"][key]
    with pytest.raises(ValidationError):
        LanguageFieldsSettings.model_validate(raw)


def test_nondefault_required_mode_policy_round_trips_without_reader_fallback():
    raw = fields()
    raw["mode"] = "required"
    # Test-only C11 e3 keys (required under mode required): no split call.
    raw.update(mixed_span_repair_max_calls=0, mixed_span_repair_timeout_seconds=30.0)
    raw["mixed_span_repair_max_split_items"] = 64
    raw["model_text_reader"] = {
        "mode": "judge",
        "provider_id": "gemini",
        "role": "prompt_enhancer",
        "require_different_model": True,
        "timeout_seconds": 3.25,
        "max_calls": 9,
        "max_unbound_rereads": 4,
    }
    checked = LanguageFieldsSettings.model_validate(raw)
    assert checked.model_text_reader.model_dump() == raw["model_text_reader"]
    # Decision 936: the call allowance the cloud projections use is the cap plus the re-reads.
    assert checked.model_text_reader.max_total_calls == 9 + 4
    assert checked.image_reader.mode == "off"
    raw["mode"] = "off"
    del raw["mixed_span_repair_max_calls"], raw["mixed_span_repair_timeout_seconds"]
    del raw["mixed_span_repair_max_split_items"]
    with pytest.raises(ValidationError, match=r"model_text_reader\.mode off"):
        LanguageFieldsSettings.model_validate(raw)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("mode", "automatic"),
        ("provider_id", "qwen"),
        ("role", "missing"),
        ("timeout_seconds", 0.0),
        ("timeout_seconds", float("nan")),
        ("max_calls", 0),
        ("max_calls", True),
        ("max_unbound_rereads", -1),
        ("max_unbound_rereads", True),
        ("max_unbound_rereads", 1.0),
        ("max_unbound_rereads", None),
        ("require_different_model", 1),
    ],
)
def test_invalid_model_reader_policy_refuses(key, value):
    raw = fields()
    raw["model_text_reader"][key] = value
    with pytest.raises(ValidationError):
        LanguageFieldsSettings.model_validate(raw)


def test_cloud_model_reader_requires_its_own_enabled_window():
    raw = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    changed = copy.deepcopy(raw)
    changed["requirement_planner"]["language_fields"]["mode"] = "required"
    changed["requirement_planner"]["language_fields"].update(
        mixed_span_repair_max_calls=0,
        mixed_span_repair_timeout_seconds=30.0,
        mixed_span_repair_max_split_items=64,
    )  # test-only C11 e3 keys
    changed["requirement_planner"]["language_fields"]["model_text_reader"].update(
        mode="judge", provider_id="claude"
    )
    with pytest.raises(ValidationError, match="reader"):
        RuntimeSettings.model_validate(changed)
