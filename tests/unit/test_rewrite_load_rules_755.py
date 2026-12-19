"""Decision 755 load rules of the rewrite bound and the Gemini rewrite's references (D4, C7).

Profiles are the labelled edit-overlay fixtures of the decision-555 tests; nothing is sent.
"""

from __future__ import annotations

from typing import Any

import pytest

from image_correction.gemini_vlm_settings import GEMINI_ENHANCEMENT_STAGE
from tests.unit.test_gemini_edit_profiles import load, refused
from tests.unit.test_vlm_gaps_1a_enhancement import enh_raw


def _local(raw: dict[str, Any]) -> dict[str, Any]:
    """The same profile with the local enhancer (the Gemini stage withdrawn with it)."""

    raw["vlm"]["enhancement"]["provider_id"] = "local"
    raw["vlm_role_backends"]["prompt_enhancement"] = "local_vlm"
    window = raw["gemini_vlm"]
    window["stages"] = [stage for stage in window["stages"] if stage != GEMINI_ENHANCEMENT_STAGE]
    del window["stage_limits"][GEMINI_ENHANCEMENT_STAGE]
    return raw


@pytest.mark.parametrize("route", ["gemini", "local"])
def test_a_rewriting_profile_without_the_rewrite_bound_is_refused(route: str) -> None:
    raw = enh_raw()
    if route == "local":
        raw = _local(raw)
    assert load(raw).vlm is not None  # the fixture as given loads with its bound
    del raw["vlm"]["enhancement"]["rewrite_max_output_tokens"]
    refused(raw, f"rewrite_max_output_tokens is required when the {route} enhancer rewrites")


def test_a_profile_that_never_rewrites_needs_no_rewrite_bound() -> None:
    raw = _local(enh_raw(generation_pipeline__enhancement__mode="off"))
    raw["vlm"]["enhancement"]["mode"] = "off"
    del raw["vlm"]["enhancement"]["rewrite_max_output_tokens"]
    assert load(raw).vlm.enhancement.rewrite_max_output_tokens is None


def _bounded(bound: int) -> dict[str, Any]:
    raw = enh_raw()
    enhancement = raw["vlm"]["enhancement"]
    enhancement["max_output_tokens"] = max(enhancement["max_output_tokens"], bound)
    enhancement["rewrite_max_output_tokens"] = bound
    return raw


def test_the_gemini_rewrite_bound_fits_the_window_bound() -> None:
    window_bound = enh_raw()["gemini_vlm"]["max_output_tokens"]
    settings = load(_bounded(window_bound))
    assert settings.vlm.enhancement.rewrite_max_output_tokens == window_bound
    refused(
        _bounded(window_bound + 1),
        "rewrite_max_output_tokens exceeds gemini_vlm.max_output_tokens",
    )


def test_the_gemini_rewrite_references_need_room_in_one_call() -> None:
    images = enh_raw()["gemini_vlm"]["images"]["max_images_per_call"]
    full = enh_raw(generation_pipeline__enhancement__max_reference_images=images)
    assert load(full).generation_pipeline.enhancement.max_reference_images == images
    refused(
        enh_raw(generation_pipeline__enhancement__max_reference_images=images + 1),
        f"room for {images + 1} image",
    )


def test_the_gemini_rewrite_references_need_an_image_sending_window() -> None:
    raw = enh_raw(generation_pipeline__enhancement__max_reference_images=1)
    raw["gemini_vlm"]["send_images"] = False
    with pytest.raises(Exception, match=r"send_images"):
        load(raw)
