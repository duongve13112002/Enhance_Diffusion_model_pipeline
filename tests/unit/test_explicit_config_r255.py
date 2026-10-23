"""R-255: segmentation, execution, ADD and adapter settings have no hidden source default.

Each setting is declared by the profile, refused when missing or out of range, and a
non-default value reaches the validated object.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import ExecutionSettings, RuntimeSettings, load_runtime_settings
from image_correction.gemini_editor import GeminiEditorSettings
from image_correction.model_artifacts import (
    AcceleratorRuntime,
    ArtifactPlatform,
    RuntimeArchitecture,
    RuntimeOperatingSystem,
)
from tests.config_factories import (
    make_correction_api_limits,
    make_editor_service_config,
    make_execution_settings,
    make_gemini_editor_settings,
    make_llama_build_config,
    make_qwen_server_config,
    make_sam3_external_client_config,
)
from tests.support.tracked_configs import tracked_configs

WINDOWS_CUDA = ArtifactPlatform(
    RuntimeOperatingSystem.WINDOWS, RuntimeArchitecture.X86_64, AcceleratorRuntime.CUDA
)
ROOT = Path(__file__).resolve().parents[2]
PROFILE = "configs/dev.yaml"
SEGMENTATION_KEYS = (
    # B3: device, GPUs and workers moved into the required resources block.
    "resources",
    "gpu_lease",
    "dtype",
    "attention_backend",
    "allow_tf32",
    "instance_threshold",
    "mask_threshold",
    "reuse_vision_features",
    "max_queries_per_request",
    "max_query_bytes",
    "max_image_bytes",
    "max_image_pixels",
    "max_request_body_bytes",
    "max_queue_depth",
    "max_batch_size",
    "max_concurrent_requests",
    "batch_window_milliseconds",
    "request_deadline_seconds",
)
EXECUTION_KEYS = (
    "gpu_ids",
    "max_gpu_workers",
    "max_concurrent_requests",
    "max_edit_rounds",
    "max_extra_vlm_calls",
    "resource_residency",
    "idle_grace_seconds",
    "allow_warm_pool",
    "warm_pool",
    "gpu_sharing",
)
ADD_KEYS = (
    "placement_mode",
    "placement_fallback",
    "placement_mode_by_route",
    "editor_placed",
)


def payload() -> dict[str, Any]:
    return load_runtime_settings(PROFILE, ROOT).settings.model_dump(mode="python")


@pytest.mark.parametrize("key", SEGMENTATION_KEYS)
def test_a_missing_segmentation_key_is_refused(key: str) -> None:
    data = payload()
    del data["segmentation"][key]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(data)


def test_a_non_default_segmentation_value_reaches_the_settings() -> None:
    data = payload()
    data["segmentation"]["instance_threshold"] = 0.61
    data["segmentation"]["max_queries_per_request"] = 7
    settings = RuntimeSettings.model_validate(data).segmentation
    assert settings is not None
    assert (settings.instance_threshold, settings.max_queries_per_request) == (0.61, 7)


@pytest.mark.parametrize(
    ("key", "invalid"),
    [
        ("instance_threshold", 1.5),
        ("max_queries_per_request", 0),
        ("max_batch_size", 1),
        ("batch_window_milliseconds", -1),
        ("batch_window_milliseconds", None),
        ("request_deadline_seconds", 0.0),
    ],
)
def test_an_out_of_range_segmentation_value_is_refused(key: str, invalid: object) -> None:
    data = payload()
    data["segmentation"][key] = invalid
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize("milliseconds", [1_001, 60_000, 10**9])
def test_the_segmentation_batch_window_has_no_source_ceiling(milliseconds: int) -> None:
    # Decision 315: the window is a deployment choice; its floor and type stay checked above.
    data = payload()
    data["segmentation"]["batch_window_milliseconds"] = milliseconds
    settings = RuntimeSettings.model_validate(data).segmentation
    assert settings is not None and settings.batch_window_milliseconds == milliseconds


@pytest.mark.parametrize("key", EXECUTION_KEYS)
def test_a_missing_execution_key_is_refused(key: str) -> None:
    data = payload()
    del data["execution"][key]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(data)


def test_no_execution_key_is_omittable() -> None:
    assert set(EXECUTION_KEYS) == set(ExecutionSettings.model_fields)


def test_every_committed_profile_declares_the_residency_keys() -> None:
    """Decision 315: today's value (unload when idle, no pool, no sharing) is written down."""

    for path in sorted(tracked_configs(ROOT, "*.yaml")):
        block = yaml.safe_load(path.read_text(encoding="utf-8")).get("execution")
        if block is None:
            continue
        assert block["resource_residency"] == "unload_when_idle", path
        assert block["idle_grace_seconds"] == 0, path
        assert block["allow_warm_pool"] is False, path
        assert "warm_pool" in block, path
        assert "gpu_sharing" in block, path
        assert block["warm_pool"] is None, path
        assert block["gpu_sharing"] is None, path


def test_a_full_profile_without_execution_or_service_profile_is_refused() -> None:
    """A whole omitted block must not be filled by a placeholder default."""

    data = payload()
    del data["execution"]
    assert data["service_profile"] is None
    with pytest.raises(ValueError, match="must declare execution explicitly"):
        RuntimeSettings.model_validate(data)


def test_a_non_default_execution_value_reaches_the_settings() -> None:
    data = payload()
    data["execution"]["max_edit_rounds"] = 1
    data["execution"]["max_extra_vlm_calls"] = 5
    settings = RuntimeSettings.model_validate(data).execution
    assert (settings.max_edit_rounds, settings.max_extra_vlm_calls) == (1, 5)


@pytest.mark.parametrize(
    ("key", "invalid"), [("max_edit_rounds", 0), ("max_edit_rounds", -1), ("max_edit_rounds", None)]
)
def test_an_out_of_range_execution_value_is_refused(key: str, invalid: object) -> None:
    data = payload()
    data["execution"][key] = invalid
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize(
    ("rounds", "accepted"),
    [(1, True), (100, True), (101, True), (10**6, True), (0, False), (-1, False)],
)
def test_execution_settings_bound_the_edit_rounds_on_their_own(rounds: int, accepted: bool) -> None:
    if accepted:
        assert make_execution_settings(max_edit_rounds=rounds).max_edit_rounds == rounds
    else:
        with pytest.raises(ValueError):
            make_execution_settings(max_edit_rounds=rounds)


def add_block(data: dict[str, Any]) -> dict[str, Any]:
    block = data["correction"]["review"]["automatic_add"]
    assert isinstance(block, dict)
    return block


@pytest.mark.parametrize("key", ADD_KEYS)
def test_a_missing_automatic_add_key_is_refused(key: str) -> None:
    data = payload()
    del add_block(data)[key]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(data)


def test_a_non_default_placement_fallback_reaches_the_settings() -> None:
    data = payload()
    add_block(data)["placement_mode_by_route"] = {}
    add_block(data)["editor_placed"] = None
    add_block(data)["placement_fallback"] = "replan"
    try:
        settings = RuntimeSettings.model_validate(data)
    except ValueError as error:
        # ``replan`` needs a fallback service; the refusal names that, not a missing key.
        assert "fallback" in str(error)
        return
    assert settings.correction is not None
    assert settings.correction.review.automatic_add is not None
    assert settings.correction.review.automatic_add.placement_fallback == "replan"


def test_an_invalid_placement_fallback_is_refused() -> None:
    data = payload()
    add_block(data)["placement_fallback"] = "retry"
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(data)


def test_a_missing_gemini_output_resolution_is_refused() -> None:
    data = payload()
    del data["editor"]["gemini"]["output_resolution"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(data)


@pytest.mark.parametrize("resolution", [512, 2048, 4096])
def test_a_gemini_resolution_the_model_does_not_document_is_refused(resolution: int) -> None:
    data = payload()
    data["editor"]["gemini"]["output_resolution"] = resolution
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(data)


def test_the_gemini_adapter_requires_every_limit() -> None:
    with pytest.raises(ValueError):
        GeminiEditorSettings.model_validate({})
    assert make_gemini_editor_settings(max_concurrency=4).max_concurrency == 4
    with pytest.raises(ValueError):
        make_gemini_editor_settings(output_resolution=2048)


def test_adapter_dataclasses_have_no_limit_defaults() -> None:
    from image_correction.correction_api import CorrectionApiLimits
    from image_correction.editor_service import EditorServiceConfig
    from image_correction.llama_build import LlamaBuildConfig
    from image_correction.qwen_service import QwenServerConfig
    from image_correction.sam3_client import Sam3ExternalClientConfig

    with pytest.raises(TypeError):
        CorrectionApiLimits()  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        EditorServiceConfig()  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        QwenServerConfig()  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        Sam3ExternalClientConfig()  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        LlamaBuildConfig(WINDOWS_CUDA)  # type: ignore[call-arg]


def test_adapter_overrides_reach_the_objects() -> None:
    assert make_correction_api_limits(max_parts=9).max_parts == 9
    editor = make_editor_service_config(
        max_image_bytes=1_000_000,
        max_image_pixels=1_000_000,
        max_request_body_bytes=2_000_000,
        max_output_bytes=1_000_000,
        max_queue_size=4,
        max_batch_size=1,
        max_concurrent_requests=2,
        batch_window_seconds=0.0,
        request_deadline_seconds=30.0,
        worker_count=1,
        worker_startup_timeout_seconds=7.0,
        shutdown_timeout_seconds=9.0,
    )
    assert (editor.shutdown_timeout_seconds, editor.worker_startup_timeout_seconds) == (9.0, 7.0)
    qwen = make_qwen_server_config(
        executable_path=Path("llama-server"),
        model_path=Path("model.gguf"),
        mmproj_path=Path("mmproj.gguf"),
        thinking=False,
        reasoning_budget_tokens=0,
        parallel_slots=5,
    )
    assert qwen.parallel_slots == 5
    assert (
        make_sam3_external_client_config(
            base_url="https://sam.example.invalid:8443/v1",
            authorization_value="dummy-token",
            timeout_seconds=7.0,
        ).timeout_seconds
        == 7.0
    )
    assert make_llama_build_config(WINDOWS_CUDA, parallel_jobs=6).parallel_jobs == 6
