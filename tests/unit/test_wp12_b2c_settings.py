"""Profile override and failure tests of R2 WP12-B2c decisions 59, 63 and 64 and QA P3-5.

Evidence class: ``unit``. Each test edits a copy of a tracked profile's raw YAML and
validates it with the production schema; no evidence file, model, tokenizer or service
is used.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction.config import (
    FLUX_REFERENCE_MAX_PIXELS,
    PROJECT_EDITOR_RUNTIME_ID,
    RuntimeSettings,
)

ROOT = Path(__file__).resolve().parents[2]
R1_PRIVATE = "configs/r1-private-flux-evaluation.example.yaml"
VLLM_OMNI = "configs/external-vllm-omni-flux2-klein.example.yaml"
VLLM_OMNI_9B = "configs/external-vllm-omni-flux2-klein-9b.example.yaml"
DEV = "configs/dev.yaml"
FLUX_ROUTE = "flux2-klein-images-edit"
FLUX_LISTENER = "flux2-klein"
VLLM_ROUTE = "vllm-omni-flux2-klein"
FOUR_B_TOKENIZER = "./models/editors/flux2-klein-native-mask/components/tokenizer"


def _raw(profile: str) -> dict[str, Any]:
    with (ROOT / profile).open(encoding="utf-8") as handle:
        payload = yaml.safe_load(handle)
    assert isinstance(payload, dict)
    return payload


def _validate(payload: dict[str, Any]) -> RuntimeSettings:
    return RuntimeSettings.model_validate(copy.deepcopy(payload))


def _refused(payload: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _validate(payload)


def _listener(payload: dict[str, Any]) -> dict[str, Any]:
    local = payload["editor"]["local_services"][FLUX_LISTENER]
    assert isinstance(local, dict)
    return local


def _binding(payload: dict[str, Any]) -> dict[str, Any]:
    route = payload["editor"]["openai_images_routes"][FLUX_ROUTE]
    assert isinstance(route, dict)
    return route


def test_r1_private_listener_and_binding_declare_the_b2c_values() -> None:
    settings = _validate(_raw(R1_PRIVATE))
    local = settings.editor.local_services[FLUX_LISTENER]
    binding = settings.editor.openai_images_routes[FLUX_ROUTE]
    assert local.max_pixels_per_reference == FLUX_REFERENCE_MAX_PIXELS == 1_048_576
    assert binding.reference_max_pixels == local.max_pixels_per_reference
    assert binding.max_raw_reference_pixels == 16_777_216
    assert binding.runtime_id == PROJECT_EDITOR_RUNTIME_ID == "editor-serve"
    assert binding.prompt_tokenizer_path == FOUR_B_TOKENIZER
    # Only the FLUX.2 Klein reference listener carries a per-reference cap.
    assert settings.editor.local is not None
    assert settings.editor.local.max_pixels_per_reference is None


@pytest.mark.parametrize("cap", [262_144, 1_048_576])
def test_listener_reference_cap_accepts_a_non_default_value(cap: int) -> None:
    """Decision 59: the listener cap is profile data; a smaller one needs a smaller binding."""

    payload = _raw(R1_PRIVATE)
    _listener(payload)["max_pixels_per_reference"] = cap
    _binding(payload)["reference_max_pixels"] = cap
    settings = _validate(payload)
    assert settings.editor.local_services[FLUX_LISTENER].max_pixels_per_reference == cap


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (None, "requires max_pixels_per_reference"),
        # The source size multiple is 16, so one multiple squared is 256.
        (255, "max_pixels_per_reference is outside its supported range"),
        (FLUX_REFERENCE_MAX_PIXELS + 1, "max_pixels_per_reference is outside its supported"),
        ("1048576", "valid integer"),
        (True, "valid integer"),
    ],
)
def test_listener_reference_cap_refuses_an_invalid_value(value: Any, message: str) -> None:
    payload = _raw(R1_PRIVATE)
    _listener(payload)["max_pixels_per_reference"] = value
    _refused(payload, message)


def test_listener_reference_cap_cannot_exceed_the_aggregate_budget() -> None:
    payload = _raw(R1_PRIVATE)
    _listener(payload)["max_total_reference_pixels"] = 1_000_000
    _refused(payload, "max_pixels_per_reference is outside its supported range")


def test_listener_reference_cap_is_required_as_a_key() -> None:
    payload = _raw(R1_PRIVATE)
    del _listener(payload)["max_pixels_per_reference"]
    _refused(payload, "local editor profile must declare every setting explicitly")


@pytest.mark.parametrize(
    ("profile", "listener"),
    [(DEV, "qwen-image"), (DEV, "flux2-klein"), (R1_PRIVATE, None)],
)
def test_listener_reference_cap_is_refused_where_it_does_not_apply(
    profile: str, listener: str | None
) -> None:
    """Qwen-Image-2.1, reference-free FLUX and SDXL listeners declare null."""

    payload = _raw(profile)
    target = (
        payload["editor"]["local"]
        if listener is None
        else payload["editor"]["local_services"][listener]
    )
    target["max_pixels_per_reference"] = 262_144
    _refused(payload, "apply only to a managed FLUX.2 Klein listener with references")


def test_binding_cap_above_the_listener_cap_is_refused() -> None:
    payload = _raw(R1_PRIVATE)
    _listener(payload)["max_pixels_per_reference"] = 262_144
    _refused(payload, "binding reference cap exceeds its managed editor")


@pytest.mark.parametrize("ceiling", [1_048_576, 4_194_304, 67_108_864, 10**12])
def test_raw_reference_ceiling_accepts_a_non_default_value(ceiling: int) -> None:
    """Decision 63: the raw ceiling is profile data above the cap; no source constant bounds it."""

    for profile, section in ((R1_PRIVATE, None), (VLLM_OMNI, "openai_images")):
        payload = _raw(profile)
        target = _binding(payload) if section is None else payload["editor"][section]
        target["max_raw_reference_pixels"] = ceiling
        settings = _validate(payload)
        loaded = (
            settings.editor.openai_images_routes[FLUX_ROUTE]
            if section is None
            else settings.editor.openai_images
        )
        assert loaded is not None and loaded.max_raw_reference_pixels == ceiling


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (None, "max_raw_reference_pixels is required by, and only valid with"),
        (1_048_575, "max_raw_reference_pixels is outside its supported range"),
        ("16777216", "valid integer"),
    ],
)
def test_raw_reference_ceiling_refuses_an_invalid_value(value: Any, message: str) -> None:
    payload = _raw(VLLM_OMNI)
    payload["editor"]["openai_images"]["max_raw_reference_pixels"] = value
    _refused(payload, message)


def test_raw_reference_ceiling_is_refused_without_a_cap() -> None:
    payload = _raw(DEV)
    payload["editor"]["openai_images_routes"]["sdxl-images-edit"]["max_raw_reference_pixels"] = (
        16_777_216
    )
    _refused(payload, "max_raw_reference_pixels is required by, and only valid with")


def test_vllm_examples_bind_the_decision_63_and_64_values() -> None:
    for profile, tokenizer in (
        (VLLM_OMNI, FOUR_B_TOKENIZER),
        (VLLM_OMNI_9B, "./models/editors/flux2-klein-9b/components/tokenizer"),
    ):
        images = _validate(_raw(profile)).editor.openai_images
        assert images is not None
        assert images.reference_max_pixels == images.max_input_pixels == 1_048_576
        assert images.max_raw_reference_pixels == 16_777_216
        assert images.prompt_tokenizer_path == tokenizer


def test_prompt_tokenizer_path_accepts_a_non_default_project_path(project_root: Path) -> None:
    """Decision 64: the path is profile data and resolves inside the project."""

    from image_correction.config import resolve_runtime_settings

    payload = _raw(VLLM_OMNI)
    payload["editor"]["openai_images"]["prompt_tokenizer_path"] = "./models/other/tokenizer"
    resolved = resolve_runtime_settings(_validate(payload), project_root)
    images = resolved.settings.editor.openai_images
    assert images is not None and images.prompt_tokenizer_path == "./models/other/tokenizer"


@pytest.mark.parametrize(
    ("profile", "path", "value", "message"),
    [
        # An external FLUX.2 Klein route is always counted.
        (VLLM_OMNI, ("openai_images",), None, "project-local prompt tokenizer"),
        # The project's managed FLUX route also requires a client-side counter.
        (
            R1_PRIVATE,
            ("openai_images_routes", FLUX_ROUTE),
            None,
            "project-local prompt tokenizer",
        ),
        # P3: a Qwen route now requires its processor path; omitting it is refused.
        (
            DEV,
            ("openai_images_routes", "qwen-image-images-edit"),
            None,
            "project-local prompt tokenizer",
        ),
        # No other model variant has a prompt tokenizer.
        (
            DEV,
            ("openai_images_routes", "sdxl-images-edit"),
            FOUR_B_TOKENIZER,
            "project-local prompt tokenizer",
        ),
    ],
)
def test_prompt_tokenizer_path_is_refused_where_it_does_not_fit(
    profile: str, path: tuple[str, ...], value: Any, message: str
) -> None:
    payload = _raw(profile)
    target = payload["editor"]
    for key in path:
        target = target[key]
    target["prompt_tokenizer_path"] = value
    _refused(payload, message)


def test_managed_binding_must_name_the_project_listener_runtime() -> None:
    """Decision 64: a binding to a managed listener cannot opt out of its token refusal."""

    payload = _raw(R1_PRIVATE)
    binding = _binding(payload)
    binding["runtime_id"] = "vllm-omni"
    _refused(payload, "Images Edit binding differs from its managed editor endpoint")
    binding["prompt_tokenizer_path"] = None
    _refused(payload, "project-local prompt tokenizer")


def test_reference_cap_and_composite_max_resolution_are_exclusive() -> None:
    """WP12-B2c QA P3-5: the cap and a composite downscale never share a route."""

    payload = _raw(VLLM_OMNI)
    preservation = payload["correction"]["preservation"][VLLM_ROUTE]
    # R-024/R-172: the example is native_only; max_resolution needs the composite.
    assert preservation["strategy"] == "native_only"
    preservation.update(
        strategy="deterministic_composite",
        inner_feather_px=0,
        png_compress_level=6,
        max_feather_pixel_passes=1073741824,
        candidate_color_metadata="undeclared",
        restore_resample="bicubic",
        source_resample="bicubic",  # required since cd343b60; dev.yaml's composite routes use it
    )
    preservation["max_resolution"] = 512
    _refused(payload, "cannot combine reference_max_pixels with composite max_resolution")
    # Override: the same downscale loads on a reference-free route.
    payload["editor"]["openai_images"].update(
        max_reference_images=0,
        reference_max_pixels=None,
        reference_long_side=None,
        max_raw_reference_pixels=None,
        reference_size_policy=None,
        prompt_projection="flux_correction_compact_v1",
    )
    settings = _validate(payload)
    assert settings.correction is not None
    assert settings.correction.preservation[VLLM_ROUTE].max_resolution == 512
