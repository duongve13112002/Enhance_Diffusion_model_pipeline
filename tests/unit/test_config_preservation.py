"""Configuration tests for the explicit per-route preservation strategy (R2 WP11)."""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path

import pytest

from image_correction.config import (
    MAX_FEATHER_PIXEL_PASSES,
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
)
from image_correction.correction_composition import technical_profiles_from_runtime
from image_correction.deterministic_composite import (
    MAX_INNER_FEATHER_PX,
    MAX_PNG_COMPRESS_LEVEL,
    CandidateColorMetadata,
    PreservationStrategyName,
)

ROOT = Path(__file__).resolve().parents[2]
COMPOSITE_PROFILES = {
    "configs/dev.yaml": {"flux2-klein", "sdxl", "qwen-image"},
    "configs/external-sglang-qwen-image-2-1.example.yaml": None,
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": None,
    "configs/external-vllm-omni-flux2-klein.example.yaml": None,
}
NATIVE_PROFILES = (
    "configs/linux-h200.yaml",
    "configs/r1-c06-three-route-evaluation.example.yaml",
    "configs/r1-gemini-planner-e2e.example.yaml",
    "configs/r1-private-flux-evaluation.example.yaml",
    "configs/r1-white-mug-e2e.example.yaml",
)
# Managed routes write untagged PNGs; external runtimes are not qualified (P3-A).
COMPOSITE_COLOR = {
    "configs/dev.yaml": "untagged",
    "configs/external-sglang-qwen-image-2-1.example.yaml": "undeclared",
    "configs/external-vllm-omni-flux2-klein-9b.example.yaml": "undeclared",
    "configs/external-vllm-omni-flux2-klein.example.yaml": "undeclared",
}


def _payload(path: str = "configs/dev.yaml") -> dict[str, object]:
    return load_runtime_settings(path, ROOT).settings.model_dump(mode="python")


def _preservation(payload: dict[str, object]) -> dict[str, dict[str, object]]:
    correction = payload["correction"]
    assert isinstance(correction, dict)
    preservation = correction["preservation"]
    assert isinstance(preservation, dict)
    return preservation


def _resolved(settings: RuntimeSettings) -> ResolvedRuntimeSettings:
    return replace(load_runtime_settings("configs/dev.yaml", ROOT), settings=settings)


@pytest.mark.parametrize("path", sorted(COMPOSITE_PROFILES))
def test_composite_profiles_name_every_route_explicitly(path: str) -> None:
    resolved = load_runtime_settings(path, ROOT)
    correction = resolved.settings.correction
    assert correction is not None
    assert set(correction.preservation) == set(correction.technical_verification)
    expected = COMPOSITE_PROFILES[path]
    if expected is not None:
        assert set(correction.preservation) == expected
    profiles = technical_profiles_from_runtime(resolved)
    for route, settings in correction.preservation.items():
        assert settings.strategy == "deterministic_composite"
        assert settings.inner_feather_px == 0 and settings.png_compress_level == 6
        assert settings.max_feather_pixel_passes == 1_073_741_824
        assert settings.candidate_color_metadata == COMPOSITE_COLOR[path]
        strategy = profiles[route].preservation
        assert strategy.name is PreservationStrategyName.DETERMINISTIC_COMPOSITE
        technical = correction.technical_verification[route]
        assert strategy.max_final_bytes == technical.max_candidate_bytes
        assert strategy.max_image_pixels == technical.max_image_pixels


@pytest.mark.parametrize("path", NATIVE_PROFILES)
def test_native_profiles_stay_native_only(path: str) -> None:
    resolved = load_runtime_settings(path, ROOT)
    correction = resolved.settings.correction
    assert correction is not None
    assert {item.strategy for item in correction.preservation.values()} == {"native_only"}
    for strategy in (
        item.preservation for item in technical_profiles_from_runtime(resolved).values()
    ):
        assert not strategy.is_composite
        assert strategy.candidate_color_metadata is None


def test_non_default_feather_and_compression_reach_the_route_strategy() -> None:
    payload = _payload()
    _preservation(payload)["sdxl"].update(inner_feather_px=8, png_compress_level=9)
    settings = RuntimeSettings.model_validate(payload)
    strategy = technical_profiles_from_runtime(_resolved(settings))["sdxl"].preservation
    assert (strategy.inner_feather_px, strategy.png_compress_level) == (8, 9)
    # A per-route override leaves the other routes untouched.
    other = technical_profiles_from_runtime(_resolved(settings))["flux2-klein"].preservation
    assert (other.inner_feather_px, other.png_compress_level) == (0, 6)


NATIVE_ENTRY: dict[str, object] = {
    "strategy": "native_only",
    "inner_feather_px": None,
    "png_compress_level": None,
    "max_feather_pixel_passes": None,
    "candidate_color_metadata": None,
}


def test_candidate_color_metadata_reaches_the_route_strategy() -> None:
    # dev declares its managed routes untagged (R2 WP12-A0 P3-A, pending review).
    payload = _payload()
    settings = RuntimeSettings.model_validate(payload)
    profiles = technical_profiles_from_runtime(_resolved(settings))
    assert profiles["sdxl"].preservation.candidate_color_metadata is (
        CandidateColorMetadata.UNTAGGED
    )
    # A non-default per-route override reaches only that route.
    payload = _payload()
    _preservation(payload)["sdxl"]["candidate_color_metadata"] = "undeclared"
    settings = RuntimeSettings.model_validate(payload)
    profiles = technical_profiles_from_runtime(_resolved(settings))
    assert profiles["sdxl"].preservation.candidate_color_metadata is (
        CandidateColorMetadata.UNDECLARED
    )
    assert profiles["flux2-klein"].preservation.candidate_color_metadata is (
        CandidateColorMetadata.UNTAGGED
    )


def test_a_route_can_be_switched_back_to_native_only_by_configuration() -> None:
    payload = _payload()
    # Ordered routes share one strategy, so the switch covers every ordered route.
    for route in ("sdxl", "flux2-klein", "qwen-image"):
        _preservation(payload)[route] = dict(NATIVE_ENTRY)
    settings = RuntimeSettings.model_validate(payload)
    strategy = technical_profiles_from_runtime(_resolved(settings))["sdxl"].preservation
    assert strategy.name is PreservationStrategyName.NATIVE_ONLY


def test_ordered_routes_must_share_one_strategy() -> None:
    payload = _payload()
    _preservation(payload)["sdxl"] = dict(NATIVE_ENTRY)
    with pytest.raises(ValueError, match="share one preservation strategy"):
        RuntimeSettings.model_validate(payload)
    # A route outside the ordered policy may still differ (qwen-image is not ordered).
    payload = _payload()
    _preservation(payload)["qwen-image"] = dict(NATIVE_ENTRY)
    RuntimeSettings.model_validate(payload)


def test_automatic_review_is_refused_for_composite_routes() -> None:
    payload = _payload()
    correction = payload["correction"]
    assert isinstance(correction, dict)
    correction["review"]["mode"] = "automatic"
    with pytest.raises(ValueError, match="review evidence is bound first"):
        RuntimeSettings.model_validate(payload)


def test_feather_work_is_bounded_by_max_feather_pixel_passes() -> None:
    # dev: 67,108,864 pixels and a 2^30 budget admit a feather of at most 16.
    payload = _payload()
    _preservation(payload)["sdxl"]["inner_feather_px"] = 16
    RuntimeSettings.model_validate(payload)
    payload = _payload()
    _preservation(payload)["sdxl"]["inner_feather_px"] = 17
    with pytest.raises(ValueError, match="exceeds max_feather_pixel_passes"):
        RuntimeSettings.model_validate(payload)
    # A larger explicit budget admits the widest band; the value reaches no route default.
    payload = _payload()
    _preservation(payload)["sdxl"].update(
        inner_feather_px=MAX_INNER_FEATHER_PX,
        max_feather_pixel_passes=MAX_INNER_FEATHER_PX * 67_108_864,
    )
    settings = RuntimeSettings.model_validate(payload)
    correction = settings.correction
    assert correction is not None
    assert correction.preservation["sdxl"].max_feather_pixel_passes == 64 * 67_108_864
    assert MAX_FEATHER_PIXEL_PASSES == MAX_INNER_FEATHER_PX * 268_435_456


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"strategy": "composite"}, "strategy"),
        ({"inner_feather_px": MAX_INNER_FEATHER_PX + 1}, "inner_feather_px"),
        ({"inner_feather_px": -1}, "inner_feather_px"),
        ({"inner_feather_px": True}, "inner_feather_px"),
        ({"inner_feather_px": 1.0}, "inner_feather_px"),
        ({"png_compress_level": MAX_PNG_COMPRESS_LEVEL + 1}, "png_compress_level"),
        ({"max_feather_pixel_passes": -1}, "max_feather_pixel_passes"),
        ({"max_feather_pixel_passes": MAX_FEATHER_PIXEL_PASSES + 1}, "max_feather_pixel_passes"),
        ({"max_feather_pixel_passes": 1.0}, "max_feather_pixel_passes"),
        ({"inner_feather_px": None}, "requires inner_feather_px"),
        ({"png_compress_level": None}, "requires inner_feather_px"),
        ({"max_feather_pixel_passes": None}, "requires inner_feather_px"),
        ({"candidate_color_metadata": None}, "candidate_color_metadata"),
        ({"candidate_color_metadata": "srgb"}, "candidate_color_metadata"),
        ({"candidate_color_metadata": True}, "candidate_color_metadata"),
        ({"strategy": "native_only"}, "must set composite settings to null"),
        ({"unknown": 1}, "unknown"),
    ],
)
def test_invalid_route_strategy_settings_fail(updates: dict[str, object], message: str) -> None:
    payload = _payload()
    _preservation(payload)["sdxl"].update(updates)
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    "key",
    [
        "strategy",
        "inner_feather_px",
        "png_compress_level",
        "max_feather_pixel_passes",
        "candidate_color_metadata",
    ],
)
def test_every_strategy_key_is_required(key: str) -> None:
    payload = _payload()
    del _preservation(payload)["sdxl"][key]
    with pytest.raises(ValueError, match=key):
        RuntimeSettings.model_validate(payload)


def test_preservation_block_and_route_entries_are_mandatory() -> None:
    payload = _payload()
    correction = payload["correction"]
    assert isinstance(correction, dict)
    missing_block = copy.deepcopy(payload)
    del missing_block["correction"]["preservation"]  # type: ignore[index]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(missing_block)
    missing_route = copy.deepcopy(payload)
    del _preservation(missing_route)["sdxl"]
    with pytest.raises(ValueError, match="exactly the verified routes"):
        RuntimeSettings.model_validate(missing_route)
    extra_route = copy.deepcopy(payload)
    _preservation(extra_route)["unknown-route"] = dict(_preservation(extra_route)["sdxl"])
    with pytest.raises(ValueError, match="exactly the verified routes"):
        RuntimeSettings.model_validate(extra_route)
