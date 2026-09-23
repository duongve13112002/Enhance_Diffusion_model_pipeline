from __future__ import annotations

from pathlib import Path

import pytest

import image_correction.config as config_module
from image_correction.config import (
    SAM3_ARTIFACT_MANIFEST_PATH,
    SAM3_ARTIFACT_MANIFEST_SHA256,
    SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
    SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256,
    SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
    SDXL_INPAINT_REPOSITORY,
    SDXL_INPAINT_REVISION,
    ConfigurationError,
    ExecutionSettings,
    ModelSetupSettings,
    PathSettings,
    RuntimeSettings,
    load_runtime_settings,
    minimum_worker_frame_bytes,
    minimum_worker_response_bytes,
    resolve_runtime_settings,
)
from image_correction.model_artifacts import load_artifact_manifest
from image_correction.paths import ProjectPaths
from tests.config_factories import managed_segmentation_settings


def _profile_payload(path: str) -> dict[str, object]:
    root = Path(__file__).resolve().parents[2]
    return load_runtime_settings(path, root).settings.model_dump(mode="python")


def test_managed_segmentation_requires_explicit_service_runner_settings() -> None:
    payload = _profile_payload("configs/dev.yaml")
    segmentation = payload["segmentation"]
    assert isinstance(segmentation, dict)
    segmentation.pop("service")

    with pytest.raises(ValueError, match="requires service runner settings"):
        RuntimeSettings.model_validate(payload)


def test_editor_backend_selector_keeps_sdxl_explicit_and_flux_artifacts_disjoint() -> None:
    payload = _profile_payload("configs/dev.yaml")
    local = payload["editor"]["local"]
    assert isinstance(local, dict)
    local.update(
        backend="sdxl_inpainting",
        artifact_repository=SDXL_INPAINT_REPOSITORY,
        artifact_revision=SDXL_INPAINT_REVISION,
        artifact_manifest_path=SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
        model_snapshot_path=SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
        transformer_artifact_repository=None,
        transformer_artifact_revision=None,
        transformer_artifact_manifest_path=None,
        transformer_gguf_path=None,
        text_encoder_artifact_repository=None,
        text_encoder_artifact_revision=None,
        text_encoder_artifact_manifest_path=None,
        text_encoder_gguf_path=None,
        weellm_revision=None,
        weellm_prefetch=None,
        weellm_cache_to_ram=None,
        weellm_vram_budget_gb=None,
        weellm_vram_reserve_gb=None,
        weellm_ram_budget_gb=None,
    )

    settings = RuntimeSettings.model_validate(payload)

    assert settings.editor.local.backend == "sdxl_inpainting"
    assert settings.editor.local.dtype == "float16"
    missing_dtype = settings.model_dump(mode="python")
    del missing_dtype["editor"]["local"]["dtype"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(missing_dtype)
    local["transformer_gguf_path"] = "./models/editors/flux/transformer.gguf"
    with pytest.raises(ValueError, match="only its approved snapshot"):
        RuntimeSettings.model_validate(payload)


def test_qwen_multi_gpu_replica_and_sharded_topologies_validate_strictly() -> None:
    payload = RuntimeSettings(
        profile="qwen-topology",
        segmentation=managed_segmentation_settings(),
    ).model_dump(mode="python")
    vision = payload["vision"]
    vision.update(
        {
            "server_strategy": "sharded",
            "server_gpu_devices": ("CUDA0", "CUDA1"),
            "server_split_mode": "tensor",
            "server_tensor_split": (1.0, 2.0),
            "server_main_gpu": None,
        }
    )
    payload["execution"].update({"gpu_ids": (0, 1), "gpu_count": 2, "max_gpu_workers": 2})
    settings = RuntimeSettings.model_validate(payload)
    assert settings.vision.server_gpu_devices == ("CUDA0", "CUDA1")

    vision["server_tensor_split"] = (1.0,)
    with pytest.raises(ValueError, match="tensor-split weights"):
        RuntimeSettings.model_validate(payload)
    vision.update(
        {
            "server_strategy": "replicated",
            "server_split_mode": "layer",
            "server_tensor_split": None,
            "server_main_gpu": None,
        }
    )
    with pytest.raises(ValueError, match="replicated"):
        RuntimeSettings.model_validate(payload)


def test_qwen_topology_rejects_main_gpu_device_mismatch_and_port_collisions() -> None:
    with pytest.raises(ValueError, match="main GPU"):
        RuntimeSettings.model_validate(
            {
                "profile": "tensor-main-gpu",
                "segmentation": managed_segmentation_settings().model_dump(mode="python"),
                "vision": {
                    "server_strategy": "sharded",
                    "server_gpu_devices": ("CUDA0", "CUDA1"),
                    "server_split_mode": "tensor",
                    "server_tensor_split": (1.0, 1.0),
                    "server_main_gpu": 1,
                },
                "execution": {"gpu_ids": (0, 1), "gpu_count": 2, "max_gpu_workers": 2},
            }
        )
    for devices in (("CUDA0,CUDA1", "CUDA2"), ("cuda0",), ("CUDA01",)):
        with pytest.raises(ValueError, match="device topology"):
            RuntimeSettings.model_validate(
                {
                    "profile": "invalid-device-selector",
                    "segmentation": managed_segmentation_settings().model_dump(mode="python"),
                    "vision": {"server_gpu_devices": devices, "server_device": devices[0]},
                }
            )
    with pytest.raises(ValueError, match="execution GPU IDs"):
        RuntimeSettings.model_validate(
            {
                "profile": "device-mismatch",
                "segmentation": managed_segmentation_settings().model_dump(mode="python"),
                "vision": {"server_gpu_devices": ("CUDA0", "CUDA1")},
            }
        )
    with pytest.raises(ValueError, match="collides"):
        RuntimeSettings.model_validate(
            {
                "profile": "port-collision",
                "segmentation": managed_segmentation_settings().model_dump(mode="python"),
                "vision": {"server_gpu_devices": tuple(f"CUDA{index}" for index in range(11))},
                "execution": {
                    "gpu_ids": tuple(range(11)),
                    "gpu_count": 11,
                    "max_gpu_workers": 11,
                },
            }
        )


def test_dev_configuration_resolves_without_reading_credentials(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)

    assert resolved.settings.schema_version == "0.5"
    assert resolved.settings.policy.preservation_mode == "pixel_exact"
    assert resolved.settings.execution.resource_residency == "unload_when_idle"
    assert resolved.credential_paths["huggingface"].name == "huggingface.token"
    assert resolved.credential_paths["gemini"].name == "gemini.api-key"
    assert "knowledge" not in resolved.component_paths
    assert resolved.component_paths["knowledge_database"].is_relative_to(project_root)
    assert resolved.settings.vision.artifact_revision == (
        "f6d5376be1edb4d416d56da11e5397a961aca8ae"
    )
    assert resolved.settings.vision.runtime_os == "windows"
    assert resolved.component_paths["vision_runtime_executable"].is_relative_to(project_root)
    assert resolved.settings.segmentation.artifact_revision == (
        "3c879f39826c281e95690f02c7821c4de09afae7"
    )
    assert resolved.settings.segmentation.max_concurrent_requests == 2
    assert resolved.settings.segmentation.max_batch_size == 2
    assert resolved.component_paths["segmentation_snapshot"].is_relative_to(project_root)
    assert resolved.component_paths["segmentation_artifact_manifest"].is_relative_to(project_root)
    assert resolved.settings.editor.gemini.model == "gemini-3.1-flash-lite-image"
    assert resolved.settings.editor.gemini.max_calls_per_run == 5
    planner = resolved.settings.requirement_planner
    assert planner is not None
    assert planner.qwen_provider == "configured_vision"
    assert planner.max_concurrent_requests == 2
    assert planner.max_queue_depth == 16
    assert planner.gemini_fallback.enabled is False
    assert resolved.component_paths["gemini_call_ledger"].is_relative_to(project_root)
    assert resolved.settings.editor.local.max_concurrent_requests == 2
    assert resolved.settings.editor.local.max_batch_size == 2
    assert resolved.settings.editor.local.backend == "sdxl_inpainting"
    assert resolved.settings.editor.local.dtype == "float16"
    assert resolved.settings.editor.local.model_package_id is None
    assert resolved.settings.editor.local.model_family is None
    assert resolved.settings.editor.local.minimum_host_ram_gb == 4.0
    assert resolved.settings.editor.local.minimum_device_vram_gb == 1.0
    assert resolved.settings.editor.local.maximum_ram_fraction == 0.85
    assert resolved.settings.editor.local.maximum_vram_fraction == 0.85
    assert resolved.settings.editor.local.resource_probe_timeout_seconds == 5.0
    assert resolved.settings.editor.local.source_max_side == 1536
    assert resolved.settings.editor.local.source_max_pixels == 1_572_864
    assert resolved.component_paths["editor_snapshot"].is_relative_to(project_root)
    assert resolved.component_paths["editor_artifact_manifest"].is_relative_to(project_root)


def test_flux_editor_profile_selects_exact_project_local_bundle(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/flux2-klein-native-mask.example.yaml", project_root)

    assert resolved.settings.editor.local.backend == "flux2_klein_native_mask"
    assert resolved.settings.editor.local.dtype == "bfloat16"
    assert resolved.settings.editor.local.model_package_id == (
        "flux2-klein-4b-distilled-native-mask-gguf-v1"
    )
    assert resolved.settings.editor.local.model_family == "flux2"
    assert resolved.settings.editor.local.model_variant == "flux2_klein_4b_distilled"
    assert resolved.settings.editor.local.model_task == "native_mask_edit"
    assert resolved.settings.editor.local.model_package_layout == "architecture_components"
    assert resolved.settings.editor.local.model_primary_format == "gguf"
    assert resolved.settings.editor.local.model_quantization_profile == (
        "transformer-q4-k-m-text-encoder-q5-k-m"
    )
    assert resolved.settings.editor.local.model_source_key_convention == "bfl_flux2"
    assert resolved.settings.editor.local.model_package_support_status == (
        "implemented_private_evaluation"
    )
    assert resolved.settings.editor.local.source_size_multiple == 16
    assert resolved.settings.editor.local.source_max_pixels == 1_048_576
    assert resolved.settings.editor.local.weellm_vram_budget_gb == 6.0
    assert resolved.settings.editor.local.weellm_vram_reserve_gb == 1.0
    assert resolved.settings.editor.local.weellm_ram_budget_gb == 16.0
    assert resolved.settings.editor.local.weellm_prefetch is False
    assert resolved.settings.editor.local.minimum_host_ram_gb == 4.0
    assert resolved.settings.editor.local.minimum_device_vram_gb == 1.0
    assert resolved.component_paths["editor_transformer_gguf"].is_relative_to(project_root)
    assert resolved.component_paths["editor_text_encoder_gguf"].is_relative_to(project_root)


def test_flux_package_identity_cannot_be_relabelled_by_configuration(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings("configs/flux2-klein-native-mask.example.yaml", project_root)
    payload = resolved.settings.model_dump(mode="python")
    payload["editor"]["local"]["model_task"] = "generation"

    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_flux_dtype_defaults_to_bfloat16_and_rejects_float16() -> None:
    defaults = RuntimeSettings(
        profile="no-editor-selected",
        segmentation=managed_segmentation_settings(),
    )
    assert defaults.editor.local is None
    assert defaults.requirement_planner is None
    payload = _profile_payload("configs/flux2-klein-native-mask.example.yaml")
    defaults = RuntimeSettings.model_validate(payload)
    assert defaults.editor.local is not None

    assert defaults.editor.local.backend == "flux2_klein_native_mask"
    assert defaults.editor.local.dtype == "bfloat16"
    assert defaults.editor.local.weellm_vram_budget_gb == 6.0
    assert defaults.editor.local.weellm_vram_reserve_gb == 1.0
    assert defaults.editor.local.weellm_ram_budget_gb == 16.0
    assert defaults.editor.local.weellm_prefetch is False
    payload = defaults.model_dump(mode="python")
    payload["editor"]["local"]["dtype"] = "float16"

    with pytest.raises(ValueError, match="dtype"):
        RuntimeSettings.model_validate(payload)

    payload = defaults.model_dump(mode="python")
    payload["editor"]["local"]["weellm_vram_budget_gb"] = 6.0
    payload["editor"]["local"]["weellm_vram_reserve_gb"] = 5.5
    with pytest.raises(ValueError, match="reserve"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("field", ["maximum_ram_fraction", "maximum_vram_fraction"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), 0.0, -0.5])
def test_editor_resource_fraction_rejects_nonfinite_or_nonpositive_values(
    field: str,
    value: float,
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["editor"]["local"][field] = value

    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_editor_resource_fraction_above_one_remains_explicit_for_runtime_normalization() -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["editor"]["local"]["maximum_ram_fraction"] = 1.25
    payload["editor"]["local"]["maximum_vram_fraction"] = 2.0

    settings = RuntimeSettings.model_validate(payload)

    assert settings.editor.local is not None
    assert settings.editor.local.maximum_ram_fraction == 1.25
    assert settings.editor.local.maximum_vram_fraction == 2.0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("minimum_host_ram_gb", 0.0),
        ("minimum_device_vram_gb", -1.0),
        ("resource_probe_timeout_seconds", 0.0),
        ("resource_probe_timeout_seconds", 61.0),
        ("resource_probe_timeout_seconds", float("inf")),
    ],
)
def test_editor_resource_limits_reject_invalid_configuration(
    field: str,
    value: float,
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["editor"]["local"][field] = value

    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_cpu_worker_counts_and_shutdown_budgets_are_effective_non_default_overrides() -> None:
    from image_correction.editor_service import editor_service_config_from_settings
    from image_correction.sam3_service import sam3_service_config_from_settings

    payload = _profile_payload("configs/dev.yaml")
    segmentation = payload["segmentation"]
    segmentation.update(
        device="cpu",
        dtype="float32",
        gpu_ids=(),
        gpu_count=0,
        max_gpu_workers=0,
        max_cpu_workers=3,
        worker_shutdown_seconds=1.25,
        worker_kill_seconds=0.75,
        max_concurrent_requests=4,
    )
    local = payload["editor"]["local"]
    assert isinstance(local, dict)
    local.update(
        backend="sdxl_inpainting",
        artifact_repository=SDXL_INPAINT_REPOSITORY,
        artifact_revision=SDXL_INPAINT_REVISION,
        artifact_manifest_path=SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
        model_snapshot_path=SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
        transformer_artifact_repository=None,
        transformer_artifact_revision=None,
        transformer_artifact_manifest_path=None,
        transformer_gguf_path=None,
        text_encoder_artifact_repository=None,
        text_encoder_artifact_revision=None,
        text_encoder_artifact_manifest_path=None,
        text_encoder_gguf_path=None,
        weellm_revision=None,
        weellm_prefetch=None,
        weellm_cache_to_ram=None,
        weellm_vram_budget_gb=None,
        weellm_vram_reserve_gb=None,
        weellm_ram_budget_gb=None,
        device="cpu",
        dtype="float32",
        gpu_ids=(),
        gpu_count=0,
        max_gpu_workers=0,
        max_cpu_workers=2,
        worker_shutdown_seconds=2.5,
        worker_kill_seconds=1.5,
        max_concurrent_requests=4,
        enable_model_cpu_offload=False,
    )
    settings = RuntimeSettings.model_validate(payload)
    resolved = type("Resolved", (), {"settings": settings})()

    sam_config = sam3_service_config_from_settings(resolved)
    editor_config = editor_service_config_from_settings(resolved)

    assert sam_config.worker_count == 3
    assert sam_config.shutdown_timeout_seconds == 2.0
    assert editor_config.worker_count == 2
    assert editor_config.shutdown_timeout_seconds == 4.0


def test_sam3_manifest_pin_describes_only_the_transformers_snapshot(project_root: Path) -> None:
    manifest = load_artifact_manifest(ProjectPaths(project_root), SAM3_ARTIFACT_MANIFEST_PATH)

    assert manifest.sha256 == SAM3_ARTIFACT_MANIFEST_SHA256
    assert manifest.repository == "facebook/sam3"
    assert manifest.revision == "3c879f39826c281e95690f02c7821c4de09afae7"
    assert "model.safetensors" in {item.filename for item in manifest.files}
    assert "sam3.pt" not in {item.filename for item in manifest.files}


def test_sdxl_manifest_pin_describes_only_the_fp16_diffusers_snapshot(
    project_root: Path,
) -> None:
    manifest = load_artifact_manifest(
        ProjectPaths(project_root), SDXL_INPAINT_ARTIFACT_MANIFEST_PATH
    )

    assert manifest.sha256 == SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256
    assert manifest.repository == "diffusers/stable-diffusion-xl-1.0-inpainting-0.1"
    assert manifest.revision == "115134f363124c53c7d878647567d04daf26e41e"
    filenames = {item.filename for item in manifest.files}
    assert "unet/diffusion_pytorch_model.fp16.safetensors" in filenames
    assert "unet/diffusion_pytorch_model.safetensors" not in filenames


def test_config_rejects_path_outside_project(project_root: Path) -> None:
    settings = RuntimeSettings(
        profile="bad",
        paths=PathSettings(model_root="C:/outside"),
        segmentation=managed_segmentation_settings(),
    )

    with pytest.raises(ValueError):
        resolve_runtime_settings(settings, project_root)


def test_config_rejects_component_model_path_outside_project(project_root: Path) -> None:
    settings = RuntimeSettings.model_validate(
        {
            "profile": "bad-component",
            "segmentation": {
                **managed_segmentation_settings().model_dump(mode="python"),
                "model_snapshot_path": "C:/outside/sam3",
            },
        }
    )
    with pytest.raises(ValueError):
        resolve_runtime_settings(settings, project_root)


def test_config_rejects_download_without_network_permission() -> None:
    with pytest.raises(ValueError):
        ModelSetupSettings(download_missing=True, allow_network=False)


def test_config_rejects_gpu_count_mismatch() -> None:
    with pytest.raises(ValueError):
        ExecutionSettings(gpu_ids=(0,), gpu_count=2, max_gpu_workers=1)

    with pytest.raises(ValueError, match="every selected GPU"):
        ExecutionSettings(gpu_ids=(0, 1), gpu_count=2, max_gpu_workers=1)


def test_config_rejects_warm_pool() -> None:
    with pytest.raises(ValueError):
        ExecutionSettings(allow_warm_pool=True)  # type: ignore[arg-type]


def test_model_rejects_unknown_fields() -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(
            {"schema_version": "0.5", "profile": "test", "unknown": True}
        )


def test_loader_rejects_config_outside_configs_directory(
    project_root: Path, project_tmp: Path
) -> None:
    config = project_tmp / "valid.yaml"
    config.write_text('schema_version: "0.5"\nprofile: test\n', encoding="utf-8")

    with pytest.raises(ValueError):
        load_runtime_settings(config, project_root)


def test_loader_applies_a_file_size_bound(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(config_module, "MAX_CONFIG_BYTES", 10)

    with pytest.raises(ConfigurationError, match="size limit"):
        load_runtime_settings("configs/dev.yaml", project_root)


def test_resolved_path_maps_are_immutable(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    with pytest.raises(TypeError):
        resolved.managed_paths["model_root"] = project_root  # type: ignore[index]


@pytest.mark.parametrize(
    "payload",
    [
        {"profile": "strict", "policy": {"allow_cloud": "yes"}},
        {"profile": "strict", "policy": {"allow_global_edit": 1}},
        {"profile": "strict", "execution": {"gpu_count": True}},
        {"profile": "strict", "execution": {"allow_warm_pool": 0}},
        {"profile": "strict", "vision": {"thinking": 0}},
        {"profile": "strict", "segmentation": {"local_files_only": 1}},
    ],
)
def test_configuration_rejects_policy_type_coercion(payload: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_linux_profile_uses_platform_specific_runtime_without_changing_contracts(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings("configs/linux-h200.yaml", project_root)

    assert resolved.settings.vision.runtime_os == "linux"
    assert resolved.settings.vision.runtime_accelerator == "cuda"
    assert resolved.settings.vision.runtime_executable_path is not None
    assert not resolved.settings.vision.runtime_executable_path.endswith(".exe")
    assert resolved.settings.schema_version == "0.5"


@pytest.mark.parametrize("config_name", ["configs/dev.yaml", "configs/linux-h200.yaml"])
def test_managed_sam3_profiles_fit_one_maximum_micro_batch_in_worker_frame(
    project_root: Path,
    config_name: str,
) -> None:
    segmentation = load_runtime_settings(config_name, project_root).settings.segmentation
    assert segmentation.worker_max_frame_bytes is not None
    assert segmentation.worker_max_response_bytes is not None
    assert segmentation.worker_max_frame_bytes >= minimum_worker_frame_bytes(
        max_image_bytes=segmentation.max_image_bytes,
        max_request_body_bytes=segmentation.max_request_body_bytes,
        max_batch_size=segmentation.max_batch_size,
    )
    assert segmentation.worker_max_response_bytes >= minimum_worker_response_bytes(
        max_queries_per_request=segmentation.max_queries_per_request,
        max_batch_size=segmentation.max_batch_size,
    )
    assert segmentation.worker_max_response_bytes <= segmentation.worker_max_frame_bytes
    assert segmentation.max_batch_size == 2


def test_segmentation_rejects_frame_smaller_than_one_maximum_micro_batch() -> None:
    required = minimum_worker_frame_bytes(
        max_image_bytes=16_777_216,
        max_request_body_bytes=33_554_432,
        max_batch_size=2,
    )
    settings = RuntimeSettings.model_validate(
        {
            "profile": "sam3-frame-boundary",
            "segmentation": {
                **managed_segmentation_settings().model_dump(mode="python"),
                "worker_max_frame_bytes": required,
                "worker_max_response_bytes": required,
            },
        }
    )
    assert settings.segmentation.worker_max_frame_bytes == required
    with pytest.raises(ValueError, match="maximum micro-batch"):
        RuntimeSettings.model_validate(
            {
                "profile": "sam3-frame-unsafe",
                "segmentation": {"worker_max_frame_bytes": required - 1},
            }
        )


def test_segmentation_rejects_unsafe_batch_growth_without_lowering_concurrency() -> None:
    with pytest.raises(ValueError, match="maximum micro-batch"):
        RuntimeSettings.model_validate(
            {
                "profile": "sam3-unsafe-batch",
                "segmentation": {"max_batch_size": 3, "max_concurrent_requests": 3},
            }
        )


def test_segmentation_rejects_response_budget_larger_than_its_frame() -> None:
    with pytest.raises(ValueError, match="response budget exceeds"):
        RuntimeSettings.model_validate(
            {
                "profile": "sam3-response-frame-conflict",
                "segmentation": {
                    "worker_max_frame_bytes": 134_217_728,
                    "worker_max_response_bytes": 134_217_729,
                },
            }
        )


def test_external_qwen_profile_requires_https_and_opaque_service_key_path(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings("configs/external-qwen.example.yaml", project_root)

    assert resolved.settings.vision.deployment_mode == "external"
    assert resolved.settings.vision.base_url.startswith("https://")
    assert resolved.settings.vision.runtime_os is None
    assert resolved.settings.vision.server_device is None
    assert resolved.settings.vision.context_size is None
    assert resolved.settings.vision.image_min_tokens is None
    assert resolved.settings.vision.image_max_tokens is None
    assert resolved.settings.vision.startup_timeout_seconds is None
    assert resolved.settings.vision.shutdown_timeout_seconds is None
    assert "vision_gguf" not in resolved.component_paths
    assert resolved.credential_paths["qwen_service"].name == "qwen-service.api-key"


def test_external_qwen_profile_rejects_insecure_or_unpinned_local_claims() -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(
            {
                "profile": "bad-external",
                "vision": {
                    "deployment_mode": "external",
                    "base_url": "http://qwen.internal.example:8080/v1",
                    "allow_remote_endpoint": True,
                    "service_api_key_file": ".secrets/qwen-service.api-key",
                },
            }
        )


def test_external_sam3_profile_requires_https_and_never_resolves_local_artifacts(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings("configs/external-sam3.example.yaml", project_root)

    assert resolved.settings.segmentation.deployment_mode == "external"
    assert resolved.settings.segmentation.base_url.startswith("https://")
    assert resolved.settings.segmentation.model_snapshot_path is None
    assert "segmentation_snapshot" not in resolved.component_paths
    assert "segmentation_artifact_manifest" not in resolved.component_paths
    assert resolved.credential_paths["sam3_service"].name == "sam3-service.api-key"
    assert resolved.settings.segmentation.worker_shutdown_seconds is None
    assert resolved.settings.segmentation.worker_kill_seconds is None
    assert resolved.settings.segmentation.worker_max_frame_bytes is None
    assert resolved.settings.segmentation.worker_cpu_threads is None


def test_external_editor_profile_requires_https_and_never_claims_local_artifacts(
    project_root: Path,
) -> None:
    resolved = load_runtime_settings("configs/external-editor.example.yaml", project_root)
    local = resolved.settings.editor.local
    assert local is not None

    assert local.deployment_mode == "external"
    assert local.backend is None
    assert local.base_url.startswith("https://")
    assert local.model_snapshot_path is None
    assert "editor_snapshot" not in resolved.component_paths
    assert "editor_artifact_manifest" not in resolved.component_paths
    assert resolved.credential_paths["editor_service"].name == "editor-service.api-key"
    assert local.worker_shutdown_seconds is None
    assert local.source_min_side is None
    assert local.source_max_side is None
    assert local.minimum_host_ram_gb is None
    assert local.minimum_device_vram_gb is None
    assert local.maximum_ram_fraction is None
    assert local.maximum_vram_fraction is None
    assert local.resource_probe_timeout_seconds is None

    payload = resolved.settings.model_dump(mode="python")
    payload["editor"]["local"]["backend"] = "flux2_klein_native_mask"
    with pytest.raises(ValueError, match="identity comes from capabilities"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("section", ["gemini", "local"])
def test_editor_profiles_reject_implicit_operational_defaults(section: str) -> None:
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate({"profile": "implicit-editor", "editor": {section: {}}})


@pytest.mark.parametrize(
    "editor",
    [
        {"gemini": {"model": "gemini-3.1-flash-image"}},
        {"gemini": {"max_calls_per_run": 6}},
        {"gemini": {"transport_retries": 1}},
        {"local": {"max_concurrent_requests": 1}},
        {"local": {"max_batch_size": 1}},
        {"local": {"gpu_ids": (0, 1), "gpu_count": 2, "max_gpu_workers": 1}},
        {
            "local": {
                "gpu_ids": (0, 1, 2),
                "gpu_count": 3,
                "max_gpu_workers": 3,
                "max_concurrent_requests": 2,
            }
        },
        {"local": {"allow_warm_pool": True}},
        {"local": {"mask_white_means_edit": False}},
        {"local": {"source_min_side": 1537}},
        {"local": {"source_max_pixels": 20_000_000}},
        {"local": {"source_size_multiple": 0}},
        {"local": {"worker_max_frame_bytes": 1_000_000}},
    ],
)
def test_editor_profiles_reject_unapproved_or_sequential_settings(
    editor: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate({"profile": "invalid-editor", "editor": editor})


def test_external_editor_rejects_local_execution_claims() -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(
            {
                "profile": "invalid-external-editor",
                "editor": {
                    "local": {
                        "deployment_mode": "external",
                        "base_url": "https://editor.internal.example:8443/v1",
                        "allow_remote_endpoint": True,
                        "service_api_key_file": ".secrets/editor-service.api-key",
                    }
                },
            }
        )


@pytest.mark.parametrize(
    "planner",
    [
        {"max_concurrent_requests": 1},
        {"max_queue_depth": 1_025},
        {"request_timeout_seconds": 0.0},
        {"cleanup_timeout_seconds": 0.0},
        {"max_response_bytes": 1_048_577},
        {"gemini_fallback": {"transport_retries": 1}},
    ],
)
def test_requirement_planner_rejects_sequential_or_unbounded_settings(
    planner: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(
            {"profile": "invalid-planner", "requirement_planner": planner}
        )


def test_requirement_planner_profiles_reject_implicit_operational_defaults() -> None:
    payload = _profile_payload("configs/dev.yaml")
    del payload["requirement_planner"]["max_queue_depth"]
    with pytest.raises(ValueError, match="planner profile must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)

    payload = _profile_payload("configs/dev.yaml")
    payload["requirement_planner"]["request_timeout_seconds"] = 100.0
    payload["requirement_planner"]["cleanup_timeout_seconds"] = 100.0
    with pytest.raises(ValueError, match="cleanup timeout"):
        RuntimeSettings.model_validate(payload)

    payload = _profile_payload("configs/dev.yaml")
    payload["requirement_planner"]["cleanup_timeout_seconds"] = 5.0
    with pytest.raises(ValueError, match="both managed Qwen stop phases"):
        RuntimeSettings.model_validate(payload)

    payload = _profile_payload("configs/dev.yaml")
    payload["requirement_planner"]["gemini_ledger_busy_timeout_ms"] = 777
    configured = RuntimeSettings.model_validate(payload)
    assert configured.requirement_planner is not None
    assert configured.requirement_planner.gemini_ledger_busy_timeout_ms == 777

    payload = _profile_payload("configs/dev.yaml")
    del payload["requirement_planner"]["gemini_fallback"]["model"]
    with pytest.raises(ValueError, match="fallback profile must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)


def test_requirement_planner_cloud_fallback_requires_policy_and_shared_gemini_boundary() -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["requirement_planner"]["gemini_fallback"]["enabled"] = True
    with pytest.raises(ValueError, match="allow_cloud"):
        RuntimeSettings.model_validate(payload)

    payload["policy"]["allow_cloud"] = True
    gemini = payload["editor"]["gemini"]
    assert isinstance(gemini, dict)
    gemini["enabled"] = False
    with pytest.raises(ValueError, match="shared Gemini credential"):
        RuntimeSettings.model_validate(payload)

    payload["editor"]["gemini"]["enabled"] = True
    settings = RuntimeSettings.model_validate(payload)
    assert settings.requirement_planner is not None
    assert settings.requirement_planner.gemini_fallback.model == "gemini-3.1-flash-lite"


@pytest.mark.parametrize(
    "segmentation",
    [
        {
            "deployment_mode": "external",
            "base_url": "http://sam3.internal.example:8090/v1",
            "allow_remote_endpoint": True,
            "service_api_key_file": ".secrets/sam3-service.api-key",
            "artifact_repository": None,
            "artifact_revision": None,
            "artifact_manifest_path": None,
            "model_snapshot_path": None,
            "device": None,
            "dtype": None,
            "attention_backend": None,
            "gpu_ids": None,
            "gpu_count": None,
            "max_gpu_workers": None,
            "worker_shutdown_seconds": None,
            "worker_kill_seconds": None,
            "worker_max_frame_bytes": None,
            "worker_cpu_threads": None,
        },
        {"max_concurrent_requests": 1},
        {"max_batch_size": 1},
        {"max_gpu_workers": 0},
        {"gpu_ids": (0, 1), "gpu_count": 2, "max_gpu_workers": 1},
        {
            "gpu_ids": (0, 1, 2),
            "gpu_count": 3,
            "max_gpu_workers": 3,
            "max_concurrent_requests": 2,
        },
        {"offline_only_startup": False},
        {"resource_residency": "warm"},
    ],
)
def test_segmentation_rejects_insecure_or_sequential_profiles(
    segmentation: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate({"profile": "invalid-sam3", "segmentation": segmentation})


@pytest.mark.parametrize(
    "segmentation",
    [
        {"worker_shutdown_seconds": True},
        {"worker_shutdown_seconds": float("nan")},
        {"worker_kill_seconds": float("inf")},
        {"worker_kill_seconds": 0.0},
        {"worker_shutdown_seconds": 60.1},
        {"worker_max_frame_bytes": True},
        {"worker_max_frame_bytes": 536_870_913},
        {"worker_max_frame_bytes": 33_554_431},
        {"worker_cpu_threads": 0},
        {"worker_cpu_threads": 65},
        {"worker_cpu_threads": True},
    ],
)
def test_segmentation_rejects_invalid_local_worker_limits(
    segmentation: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(
            {"profile": "invalid-sam3-worker", "segmentation": segmentation}
        )


@pytest.mark.parametrize(
    "vision",
    [
        {"transport_retries": 1},
        {"image_min_tokens": 2_000, "image_max_tokens": 1_000},
        {"runtime_os": "windows", "runtime_accelerator": "rocm"},
    ],
)
def test_vision_profile_rejects_invalid_runtime_invariants(
    vision: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate({"profile": "invalid-vision", "vision": vision})


def test_cpu_vision_placement_is_authoritative() -> None:
    settings = RuntimeSettings.model_validate(
        {
            "profile": "cpu-qwen",
            "segmentation": managed_segmentation_settings().model_dump(mode="python"),
            "vision": {
                "placement": "cpu",
                "server_gpu_layers": 0,
                "server_device": None,
                "mmproj_offload": False,
            },
        }
    )
    assert settings.vision.server_gpu_layers == 0
    assert settings.vision.server_device is None
    assert settings.vision.mmproj_offload is False

    with pytest.raises(ValueError, match="cannot allocate GPU"):
        RuntimeSettings.model_validate({"profile": "bad-cpu-qwen", "vision": {"placement": "cpu"}})


def test_correction_profile_consumes_non_default_service_and_store_overrides(
    project_tmp: Path,
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    correction = payload["correction"]
    execution = payload["execution"]
    assert isinstance(correction, dict)
    assert isinstance(execution, dict)
    service = correction["service"]
    store = correction["store"]
    review = correction["review"]
    assert isinstance(service, dict)
    assert isinstance(store, dict)
    assert isinstance(review, dict)
    service["port"] = 8071
    service["request_timeout_seconds"] = 45.0
    service["max_concurrent_jobs"] = 3
    store["database_path"] = "./runs/test-correction/jobs.sqlite3"
    store["artifact_root"] = "./runs/test-correction/artifacts"
    review["mode"] = "always_review"
    execution["max_concurrent_requests"] = 3

    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)

    assert resolved.settings.correction is not None
    assert resolved.settings.correction.service.port == 8071
    assert resolved.settings.correction.service.request_timeout_seconds == 45.0
    assert resolved.settings.correction.review.mode == "always_review"
    assert resolved.component_paths["correction_database"].is_relative_to(project_tmp)
    assert resolved.component_paths["correction_artifact_root"].is_relative_to(project_tmp)


@pytest.mark.parametrize(
    ("boundary", "origin", "error"),
    [
        ("knowledge", "*", "origin is invalid"),
        ("knowledge", "http://127.0.0.1:5173/", "origin is invalid"),
        ("knowledge", "HTTP://127.0.0.1:5173", "origin must be normalized"),
        ("correction", "null", "origin is invalid"),
        ("correction", "http://EXAMPLE.test", "origin must be normalized"),
        ("correction", "https://user@example.test", "origin is invalid"),
    ],
)
def test_api_profiles_reject_unsafe_or_noncanonical_origins(
    boundary: str,
    origin: str,
    error: str,
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    if boundary == "knowledge":
        payload["knowledge"]["api"]["allowed_origins"] = [origin]
    else:
        payload["correction"]["service"]["allowed_origins"] = [origin]
    with pytest.raises(ValueError, match=error):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("boundary", ["knowledge", "correction"])
def test_development_identity_rejects_non_loopback_origin(boundary: str) -> None:
    payload = _profile_payload("configs/dev.yaml")
    if boundary == "knowledge":
        payload["knowledge"]["api"]["allowed_origins"] = ["https://curator.example.test"]
    else:
        payload["correction"]["service"]["allowed_origins"] = ["https://correction.example.test"]
    with pytest.raises(ValueError, match="origins must be loopback"):
        RuntimeSettings.model_validate(payload)


def test_correction_request_timeout_is_explicit_and_bounded() -> None:
    payload = _profile_payload("configs/dev.yaml")
    del payload["correction"]["service"]["request_timeout_seconds"]
    with pytest.raises(ValueError, match="request_timeout_seconds"):
        RuntimeSettings.model_validate(payload)

    payload = _profile_payload("configs/dev.yaml")
    payload["correction"]["service"]["request_timeout_seconds"] = 1200.0
    with pytest.raises(ValueError, match="smaller than the job deadline"):
        RuntimeSettings.model_validate(payload)


def test_correction_profile_rejects_unknown_route_and_undercut_admission() -> None:
    payload = _profile_payload("configs/dev.yaml")
    correction = payload["correction"]
    assert isinstance(correction, dict)
    candidate = correction["candidate_policy"]
    assert isinstance(candidate, dict)
    candidate["ordered_service_ids"] = ("missing",)
    with pytest.raises(ValueError, match="unknown editor service"):
        RuntimeSettings.model_validate(payload)

    payload = _profile_payload("configs/dev.yaml")
    correction = payload["correction"]
    assert isinstance(correction, dict)
    service = correction["service"]
    assert isinstance(service, dict)
    service["max_concurrent_jobs"] = 3
    with pytest.raises(ValueError, match="execution concurrency"):
        RuntimeSettings.model_validate(payload)


def test_managed_service_runner_rejects_identity_evidence_and_bind_mismatch() -> None:
    payload = _profile_payload("configs/dev.yaml")
    segmentation = payload["segmentation"]
    assert isinstance(segmentation, dict)
    service = segmentation["service"]
    assert isinstance(service, dict)
    service["port"] = 8091
    with pytest.raises(ValueError, match="service bind"):
        RuntimeSettings.model_validate(payload)

    payload = _profile_payload("configs/dev.yaml")
    editor = payload["editor"]
    assert isinstance(editor, dict)
    local = editor["local"]
    assert isinstance(local, dict)
    service = local["service"]
    assert isinstance(service, dict)
    service["capability_evidence_sha256"] = None
    with pytest.raises(ValueError, match="path and hash"):
        RuntimeSettings.model_validate(payload)
