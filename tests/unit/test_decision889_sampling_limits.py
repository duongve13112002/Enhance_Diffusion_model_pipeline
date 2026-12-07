"""Offline admission checks for decision 889's sampling and SDXL prompt settings."""

from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from image_correction.config import LocalEditorSettings, VisionSettings, load_profile_yaml

ROOT = Path(__file__).resolve().parents[2]


def _profile(name: str) -> dict[str, Any]:
    return cast(dict[str, Any], load_profile_yaml((ROOT / "configs" / name).read_text("utf-8")))


def test_vllm_temperature_limit_is_required_and_controls_base_and_stage() -> None:
    values = _profile("vlm-vllm.example.yaml")["vision"]
    stages = dict(values["stage_overrides"])
    stages["planner"] = {**(stages["planner"] or {}), "sampling_temperature": 2.5}
    values.update(sampling_temperature=2.25, stage_overrides=stages)

    with pytest.raises(ValidationError, match="temperature exceeds"):
        VisionSettings.model_validate(values)
    settings = VisionSettings.model_validate({**values, "sampling_temperature_max": 2.5})
    assert settings.request_parameters("base").temperature == 2.25
    assert settings.request_parameters("planner").temperature == 2.5
    values.pop("sampling_temperature_max")
    with pytest.raises(ValidationError, match="vision profile must declare every setting"):
        VisionSettings.model_validate(values)


def test_sdxl_negative_prompt_limit_is_required_and_controls_admission() -> None:
    values = _profile("services/editor-sdxl.example.yaml")["editor"]["local"]
    values["negative_prompt"] = "x" * (values["max_negative_prompt_characters"] + 1)
    with pytest.raises(ValidationError, match="negative_prompt exceeds"):
        LocalEditorSettings.model_validate(values)
    max_chars = len(values["negative_prompt"])
    settings = LocalEditorSettings.model_validate(
        {**values, "max_negative_prompt_characters": max_chars}
    )
    assert settings.negative_prompt == values["negative_prompt"]
    values.pop("max_negative_prompt_characters")
    with pytest.raises(ValidationError, match="local editor profile must declare every setting"):
        LocalEditorSettings.model_validate(values)
