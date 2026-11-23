"""Generation output-size fixture shared by geometry and preflight tests."""

import copy
from typing import Any

from image_correction.config import GenerationOutputSizeSettings
from tests.unit.generation_pipeline_doubles import GENERATOR, pipeline_settings

CAP = 1_048_576
TOLERANCE = 0.005
BLOCK: dict[str, Any] = {
    "policy": "first_reference",
    "pixel_budget": CAP,
    "max_aspect_error": TOLERANCE,
    "aspect_clamp": {"enabled": False, "min": "1:2", "max": "2:1"},
}


def block(**updates: Any) -> GenerationOutputSizeSettings:
    return GenerationOutputSizeSettings.model_validate({**copy.deepcopy(BLOCK), **updates})


def local():
    return pipeline_settings().generators[GENERATOR]
