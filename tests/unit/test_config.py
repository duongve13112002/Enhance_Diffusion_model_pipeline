from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import image_correction.config as config_module
from image_correction.config import (
    SAM3_ARTIFACT_MANIFEST_PATH,
    SAM3_ARTIFACT_MANIFEST_SHA256,
    SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
    SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256,
    SDXL_INPAINT_MODEL_ID,
    SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
    SDXL_INPAINT_REPOSITORY,
    SDXL_INPAINT_REVISION,
    ConfigurationError,
    GeminiEditorSettings,
    GlossarySettings,
    LocalEditorSettings,
    ModelSetupSettings,
    PathSettings,
    RequirementPlannerSettings,
    RuntimeSettings,
    VisionSettings,
    load_runtime_settings,
    load_service_settings,
    minimum_worker_frame_bytes,
    minimum_worker_response_bytes,
    resolve_runtime_settings,
    runtime_settings_identity_payload,
    runtime_settings_profile_payload,
)
from image_correction.gemini_call_ledger import GEMINI_CALL_LIMIT_STORAGE_BOUND
from image_correction.local_editor import SDXL_MODEL_ID
from image_correction.model_artifacts import load_artifact_manifest
from image_correction.paths import ProjectPaths
from image_correction.vlm_selection import VlmSelectionSettings
from tests.config_factories import (
    glossary_payload,
    make_execution_settings,
    make_runtime_settings,
    managed_segmentation_settings,
    managed_vision_payload,
    verification_settings,
    with_policy_flags,
)
from tests.support.resource_profiles import gpu_resource_overrides
from tests.support.tracked_configs import tracked_configs
from tests.support.tracked_profiles import (
    NONCOMPOSABLE_TRACKED_PROFILES,
    is_non_runtime,
    is_noncomposable,
)
from tests.support.vlm_backend_profiles import with_gemini_planner


def test_qwen_raw_capture_setting_is_forbidden_in_all_planner_profiles() -> None:
    for profile in (
        "configs/dev.yaml",
        "configs/linux-h200.yaml",
        "configs/external-qwen.example.yaml",
        "configs/external-sam3.example.yaml",
        "configs/external-editor.example.yaml",
        "configs/flux2-klein-native-mask.example.yaml",
        "configs/r1-c06-three-route-evaluation.example.yaml",
        "configs/r1-private-flux-evaluation.example.yaml",
        "configs/r1-white-mug-e2e.example.yaml",
        "configs/r1-gemini-planner-e2e.example.yaml",
    ):
        payload = _profile_payload(profile)
        assert "qwen_private_capture" not in payload["requirement_planner"]
        payload["requirement_planner"]["qwen_private_capture"] = {"enabled": True}
        with pytest.raises(ValueError, match="extra_forbidden"):
            RuntimeSettings.model_validate(payload)


def _profile_payload(path: str) -> dict[str, object]:
    root = Path(__file__).resolve().parents[2]
    return load_runtime_settings(path, root).settings.model_dump(mode="python")


def _vision_on_gpus(vision: dict[str, Any], gpu_ids: tuple[int, ...]) -> dict[str, Any]:
    """The vision payload with its ``resources`` on ``gpu_ids`` (each GPU the dev budget)."""

    resources = dict(vision["resources"])
    budget = next(iter(resources["gpu_vram_budget_bytes"].values()))
    resources["gpu_ids"] = list(gpu_ids)
    resources["gpu_vram_budget_bytes"] = dict.fromkeys(gpu_ids, budget)
    return {**vision, "resources": resources}


def _mirror_dev_local(payload: dict[str, object]) -> None:
    """Keep dev's legacy ``editor.local`` and its ``sdxl`` twin one runner (QA P3-3)."""

    editor = payload["editor"]
    assert isinstance(editor, dict)
    editor["local_services"]["sdxl"] = copy.deepcopy(editor["local"])


def test_managed_segmentation_requires_explicit_service_runner_settings() -> None:
    payload = _profile_payload("configs/dev.yaml")
    segmentation = payload["segmentation"]
    assert isinstance(segmentation, dict)
    segmentation["service"] = None

    with pytest.raises(ValueError, match="requires service runner settings"):
        RuntimeSettings.model_validate(payload)
    del segmentation["service"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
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


def test_sdxl_route_identity_matches_live_artifact_and_rejects_legacy_alias() -> None:
    payload = _profile_payload("configs/dev.yaml")
    assert SDXL_INPAINT_MODEL_ID == SDXL_MODEL_ID == "sdxl-inpaint-0.1"
    services = payload["editor"]["services"]
    assert isinstance(services, dict)
    assert services["sdxl"]["model_id"] == SDXL_MODEL_ID
    services["sdxl"]["model_id"] = "sdxl-inpaint-1.0"
    with pytest.raises(ValueError, match="managed project editor route backend or model"):
        RuntimeSettings.model_validate(payload)


def test_qwen_multi_gpu_replica_and_sharded_topologies_validate_strictly() -> None:
    payload = make_runtime_settings(
        verification=verification_settings("model"),
        profile="qwen-topology",
        segmentation=managed_segmentation_settings(),
        vlm=VlmSelectionSettings.model_validate(_profile_payload("configs/dev.yaml")["vlm"]),
        vision=config_module.VisionSettings.model_validate(managed_vision_payload()),
    ).model_dump(mode="python")
    vision = _vision_on_gpus(payload["vision"], (0, 1))
    payload["vision"] = vision
    vision.update(
        {
            "server_strategy": "sharded",
            "server_split_mode": "tensor",
            "server_tensor_split": (1.0, 2.0),
            "server_main_gpu": None,
        }
    )
    payload["execution"].update({"gpu_ids": (0, 1), "max_gpu_workers": 2})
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
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "profile": "tensor-main-gpu",
                "segmentation": managed_segmentation_settings().model_dump(mode="python"),
                "vlm": _profile_payload("configs/dev.yaml")["vlm"],
                "vision": _vision_on_gpus(managed_vision_payload(), (0, 1))
                | {
                    "server_strategy": "sharded",
                    "server_split_mode": "tensor",
                    "server_tensor_split": (1.0, 1.0),
                    "server_main_gpu": 1,
                },
                "execution": make_execution_settings(gpu_ids=(0, 1), max_gpu_workers=2).model_dump(
                    mode="python"
                ),
                "service_profile": None,
            }
        )
    for key, value in (
        ("server_gpu_devices", ("CUDA0",)),
        ("server_device", "CUDA0"),
        ("placement", "cuda"),
        ("gpu_sharing", None),
    ):
        # B3: the pre-``resources`` VLM keys are refused by name, not ignored.
        with pytest.raises(ValueError, match=f"vision no longer accepts {key}"):
            VisionSettings.model_validate(managed_vision_payload() | {key: value})
    with pytest.raises(ValueError, match="execution GPU IDs"):
        RuntimeSettings.model_validate(
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "execution": make_execution_settings(),
                "profile": "device-mismatch",
                "segmentation": managed_segmentation_settings().model_dump(mode="python"),
                "vlm": _profile_payload("configs/dev.yaml")["vlm"],
                "vision": _vision_on_gpus(managed_vision_payload(), (0, 1)),
                "service_profile": None,
            }
        )
    with pytest.raises(ValueError, match="collides"):
        RuntimeSettings.model_validate(
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "profile": "port-collision",
                "segmentation": managed_segmentation_settings().model_dump(mode="python"),
                "vlm": _profile_payload("configs/dev.yaml")["vlm"],
                "vision": _vision_on_gpus(managed_vision_payload(), tuple(range(11))),
                "execution": make_execution_settings(
                    gpu_ids=tuple(range(11)), max_gpu_workers=11
                ).model_dump(mode="python"),
                "service_profile": None,
            }
        )


def test_dev_configuration_resolves_without_reading_credentials(project_root: Path) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)

    assert resolved.settings.schema_version == "0.5"
    assert resolved.settings.policy.preservation_mode == "semantic"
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
    assert planner.provider == "qwen-requirement-planner"
    assert planner.max_concurrent_requests == 2
    assert planner.max_queue_depth == 16
    assert planner.gemini_planner is None and planner.local_attempts == 2
    assert planner.planner_provider_id == "local"
    assert resolved.component_paths["gemini_call_ledger"].is_relative_to(project_root)
    assert resolved.settings.editor.local.max_concurrent_requests == 2
    assert resolved.settings.editor.local.max_batch_size == 2
    assert resolved.settings.editor.local.backend == "sdxl_inpainting"
    assert resolved.settings.editor.local.dtype == "float16"
    assert resolved.settings.editor.local.model_package_id is None
    assert resolved.settings.editor.local.model_family is None
    sdxl_resources = resolved.settings.editor.local.resources
    assert sdxl_resources is not None
    assert sdxl_resources.gpu_vram_budget_bytes == {0: 7 << 30}
    assert sdxl_resources.gpu_reserve_bytes == 0
    assert sdxl_resources.ram_budget_bytes == 4 << 30
    assert sdxl_resources.cap == "allocator_fraction"
    assert resolved.settings.editor.local.resource_probe_timeout_seconds == 5.0
    assert resolved.settings.editor.local.source_max_side == 1536
    assert resolved.settings.editor.local.source_max_pixels == 1_572_864
    assert resolved.component_paths["editor_snapshot"].is_relative_to(project_root)
    assert resolved.component_paths["editor_artifact_manifest"].is_relative_to(project_root)


def test_flux_support_status_rejects_the_retired_private_evaluation_value() -> None:
    payload = _profile_payload("configs/flux2-klein-native-mask.example.yaml")
    flux_local = payload["editor"]["local_services"]["flux2-klein"]
    assert flux_local["model_package_support_status"] == "implemented"
    flux_local["model_package_support_status"] = "implemented_private_evaluation"
    payload["editor"]["local"] = flux_local
    with pytest.raises(ValueError, match="model_package_support_status"):
        RuntimeSettings.model_validate(payload)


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
    assert resolved.settings.editor.local.model_package_support_status == "implemented"
    assert resolved.settings.editor.local.source_size_multiple == 16
    assert resolved.settings.editor.local.source_max_pixels == 1_572_864
    flux_resources = resolved.settings.editor.local.resources
    assert flux_resources is not None
    # The former 6.0 GiB budget minus its 1.0 GiB reserve; WeeLLM still receives 5.0 GiB.
    assert flux_resources.gpu_vram_budget_bytes == {0: 5 << 30}
    assert flux_resources.gpu_reserve_bytes == 1 << 30
    assert flux_resources.ram_budget_bytes == 16 << 30
    assert flux_resources.cap == "library_budget"
    assert resolved.settings.editor.local.weellm_prefetch is False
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


# Every WeeLLM value a FLUX or Qwen-Image profile must refuse: the superseded pre-R2,
# R2 WP1 and R2 pins, an abbreviated form of the current pin, a branch name and an
# absent value (R2 decision 39 moved the pin from df785ea5 to de0fa799; R3 decision
# 158 moved it to f9330d1).
_REFUSED_WEELLM_REVISIONS = [
    "0a60b4d1335d4d79f11bc56d6c17d36be068dc5a",
    "df785ea5ed87b6bc3ef070e528ce1442157b9e35",
    "de0fa799329d24448fbdad65fcea57eaa6d653ba",
    "f9330d1edf9c",
    "main",
    None,
]


@pytest.mark.parametrize(
    ("profile", "service_id"),
    [
        ("configs/flux2-klein-native-mask.example.yaml", None),
        ("configs/r1-c06-three-route-evaluation.example.yaml", "flux2-klein"),
        ("configs/r1-private-flux-evaluation.example.yaml", "flux2-klein"),
        ("configs/dev.yaml", "flux2-klein"),
    ],
)
@pytest.mark.parametrize("revision", _REFUSED_WEELLM_REVISIONS)
def test_flux_profiles_bind_only_the_approved_weellm_commit(
    profile: str, service_id: str | None, revision: str | None
) -> None:
    payload = _profile_payload(profile)
    editor = payload["editor"]
    local = (
        editor["local"]  # type: ignore[index]
        if service_id is None
        else editor["local_services"][service_id]  # type: ignore[index]
    )
    assert local["backend"] == "flux2_klein_native_mask"
    assert local["weellm_revision"] == config_module.WEELLM_REVISION
    assert config_module.WEELLM_REVISION == "f9330d1edf9c93424ba156b278245f153abd6cf7"
    local["weellm_revision"] = revision  # type: ignore[index]

    with pytest.raises(ValueError, match="approved GGUF artifact bundle"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("profile", "service_id"),
    [
        ("configs/qwen-image-2-1.example.yaml", None),
        ("configs/dev.yaml", "qwen-image"),
    ],
)
@pytest.mark.parametrize("revision", _REFUSED_WEELLM_REVISIONS)
def test_qwen_image_profiles_bind_only_the_approved_weellm_commit(
    profile: str, service_id: str | None, revision: str | None
) -> None:
    payload = _profile_payload(profile)
    editor = payload["editor"]
    local = (
        editor["local"]  # type: ignore[index]
        if service_id is None
        else editor["local_services"][service_id]  # type: ignore[index]
    )
    assert local["backend"] == "qwen_image_2_1"
    assert local["weellm_revision"] == config_module.WEELLM_REVISION
    local["weellm_revision"] = revision  # type: ignore[index]

    with pytest.raises(ValueError, match="approved component package"):
        RuntimeSettings.model_validate(payload)


def test_flux_dtype_defaults_to_bfloat16_and_rejects_float16() -> None:
    defaults = make_runtime_settings(
        verification=verification_settings("model"),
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
    assert defaults.editor.local.resources is not None
    assert defaults.editor.local.resources.gpu_vram_budget_bytes == {0: 5 << 30}
    assert defaults.editor.local.weellm_prefetch is False
    payload = defaults.model_dump(mode="python")
    payload["editor"]["local"]["dtype"] = "float16"

    with pytest.raises(ValueError, match="dtype"):
        RuntimeSettings.model_validate(payload)

    # Explicit budgets are validated as configured; real admission checks model fit.
    for key, value in (("gpu_vram_budget_bytes", {0: (1 << 30) - 1}), ("gpu_reserve_bytes", 0)):
        payload = defaults.model_dump(mode="python")
        payload["editor"]["local"]["resources"][key] = value
        configured = type(defaults.editor.local).model_validate(payload["editor"]["local"])
        assert getattr(configured.resources, key) == value


@pytest.mark.parametrize(
    "key",
    [
        "weellm_vram_budget_gb",
        "weellm_vram_reserve_gb",
        "weellm_ram_budget_gb",
        "minimum_host_ram_gb",
        "minimum_device_vram_gb",
        "maximum_ram_fraction",
        "maximum_vram_fraction",
        "device",
        "gpu_ids",
        "gpu_count",
        "max_gpu_workers",
        "max_cpu_workers",
        "worker_cpu_threads",
        "resource_residency",
        "idle_grace_seconds",
        "allow_warm_pool",
        "gpu_sharing",
    ],
)
def test_removed_editor_resource_keys_are_refused_by_name(key: str) -> None:
    payload = _profile_payload("configs/flux2-klein-native-mask.example.yaml")
    payload["editor"]["local"][key] = None

    with pytest.raises(ValueError, match=f"local editor no longer accepts {key}"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("resource_probe_timeout_seconds", 0.0),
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
        dtype="float32",
        worker_shutdown_seconds=1.25,
        worker_kill_seconds=0.75,
        max_concurrent_requests=4,
        **gpu_resource_overrides(workers_per_gpu=3, ram=4 << 30, cpu_threads=1),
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
        dtype="float32",
        worker_shutdown_seconds=2.5,
        worker_kill_seconds=1.5,
        max_concurrent_requests=4,
        enable_model_cpu_offload=False,
        **gpu_resource_overrides(workers_per_gpu=2, ram=4 << 30, cpu_threads=2),
    )
    _mirror_dev_local(payload)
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
    settings = make_runtime_settings(
        verification=verification_settings("model"),
        profile="bad",
        paths=PathSettings(temp_root="./.tmp", output_root="./runs", cache_root="C:/outside"),
        segmentation=managed_segmentation_settings(),
    )

    with pytest.raises(ValueError):
        resolve_runtime_settings(settings, project_root)


def test_config_rejects_component_model_path_outside_project(project_root: Path) -> None:
    settings = RuntimeSettings.model_validate(
        {
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model"),
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
            "execution": make_execution_settings(),
            "profile": "bad-component",
            "segmentation": {
                **managed_segmentation_settings().model_dump(mode="python"),
                "model_snapshot_path": "C:/outside/sam3",
            },
            "service_profile": None,
        }
    )
    with pytest.raises(ValueError):
        resolve_runtime_settings(settings, project_root)


def test_config_rejects_download_without_network_permission() -> None:
    values = _profile_payload("configs/dev.yaml")["model_setup"]
    with pytest.raises(ValueError, match="download_missing requires allow_network"):
        ModelSetupSettings.model_validate(
            values | {"download_missing": True, "allow_network": False}
        )


def test_config_rejects_worker_count_mismatch() -> None:
    assert make_execution_settings(gpu_ids=(0, 1), max_gpu_workers=2).gpu_ids == (0, 1)
    with pytest.raises(ValueError, match="every selected GPU"):
        make_execution_settings(gpu_ids=(0,), max_gpu_workers=2)

    with pytest.raises(ValueError, match="every selected GPU"):
        make_execution_settings(gpu_ids=(0, 1), max_gpu_workers=1)


@pytest.mark.parametrize(
    "removed",
    [{"gpu_count": 1}, {"strategy": "dynamic_queue"}, {"save_artifacts": True}],
)
def test_execution_refuses_removed_restating_keys(removed: dict[str, object]) -> None:
    # Safety-bound: the GPU count is len(gpu_ids), dispatch is always the dynamic queue and
    # durable correction always retains artifacts, so a profile may no longer restate them.
    with pytest.raises(ValueError, match="Extra inputs"):
        make_execution_settings(**removed)


def test_config_rejects_warm_pool() -> None:
    with pytest.raises(ValueError):
        make_execution_settings(allow_warm_pool=True)  # type: ignore[arg-type]


def test_model_rejects_unknown_fields() -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "execution": make_execution_settings(),
                "schema_version": "0.5",
                "profile": "test",
                "unknown": True,
                "service_profile": None,
            }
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
        resolved.managed_paths["cache_root"] = project_root  # type: ignore[index]


@pytest.mark.parametrize(
    "payload",
    [
        {
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "verification": verification_settings("model"),
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
            "execution": make_execution_settings(),
            "profile": "strict",
            "policy": {"allow_cloud": "yes"},
            "service_profile": None,
        },
        {
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "verification": verification_settings("model"),
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
            "execution": make_execution_settings(),
            "profile": "strict",
            "policy": {"allow_global_edit": 1},
            "service_profile": None,
        },
        {
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model"),
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
            "profile": "strict",
            "execution": {"max_gpu_workers": True},
            "service_profile": None,
        },
        {
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model"),
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
            "profile": "strict",
            "execution": {"allow_warm_pool": 0},
            "service_profile": None,
        },
        {
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model"),
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
            "execution": make_execution_settings(),
            "profile": "strict",
            "vlm": _profile_payload("configs/dev.yaml")["vlm"],
            "vision": {"thinking": 0},
            "service_profile": None,
        },
        {
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model"),
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
            "execution": make_execution_settings(),
            "profile": "strict",
            "segmentation": {"allow_tf32": 1},
            "service_profile": None,
        },
    ],
)
def test_configuration_rejects_policy_type_coercion(payload: dict[str, object]) -> None:
    vision_override = payload.get("vision")
    if isinstance(vision_override, dict):
        payload["vision"] = managed_vision_payload() | vision_override
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_qwen_inference_profiles_explicitly_select_effective_settings(
    project_root: Path,
) -> None:
    managed_profiles = (
        "configs/dev.yaml",
        "configs/linux-h200.yaml",
        "configs/r1-gemini-planner-e2e.example.yaml",
        "configs/r1-white-mug-e2e.example.yaml",
        "configs/r1-private-flux-evaluation.example.yaml",
        "configs/r1-c06-three-route-evaluation.example.yaml",
        "configs/external-editor.example.yaml",
        "configs/external-sam3.example.yaml",
        "configs/flux2-klein-native-mask.example.yaml",
    )
    required = {
        "runtime",
        "structured_output",
        "server_reasoning",
        "server_reasoning_budget_tokens",
        "thinking",
        "thinking_budget_tokens",
        "max_output_tokens",
        "sampling_temperature",
        "sampling_top_p",
        "sampling_top_k",
        "sampling_min_p",
        "sampling_presence_penalty",
        "sampling_frequency_penalty",
        "sampling_repetition_penalty",
        "sampling_seed",
        "sampling_stop",
        "stage_overrides",
        "reasoning_evidence",
    }
    for profile in managed_profiles:
        raw = yaml.safe_load((project_root / profile).read_text(encoding="utf-8"))
        vision = raw["vision"]
        assert required.issubset(vision)
        assert vision["runtime"] == "llama_cpp"
        assert vision["structured_output"] == "json_schema"
        assert vision["server_reasoning"] is False
        assert vision["server_reasoning_budget_tokens"] == 0
        # User decision 21: thinking stays off for every stage of every tracked profile.
        assert vision["thinking"] is False
        assert vision["thinking_budget_tokens"] is None
        assert vision["stage_overrides"] == {
            "planner": None,
            "audit": None,
            "verification": None,
        }
        assert vision["max_output_tokens"] == 8_192
        assert vision["sampling_temperature"] == 0.0
        assert vision["sampling_top_p"] == 0.95
        assert vision["sampling_top_k"] == 40
        assert vision["sampling_min_p"] == 0.05
        assert vision["sampling_presence_penalty"] == 0.0
        assert vision["sampling_frequency_penalty"] == 0.0
        assert vision["sampling_repetition_penalty"] == 1.0
        assert vision["sampling_seed"] is None
        assert vision["sampling_stop"] == []
        # R2 WP10 QA P2-1: the write-failure policy and retention bounds are explicit;
        # retention matches the correction store wherever the profile has one.
        store = (raw.get("correction") or {}).get("store") or {}
        assert vision["reasoning_evidence"] == {
            "persist_reasoning_text": False,
            "output_directory": "./runs/vlm-evidence",
            # R2 WP12-A2 decision 26: only the H200 server warns and continues.
            "on_write_failure": (
                "warn_and_continue" if profile == "configs/linux-h200.yaml" else "fail"
            ),
            "retention_seconds": store.get("retention_seconds", 604_800),
            "max_records": 10_000,
        }
    external = yaml.safe_load(
        (project_root / "configs/external-qwen.example.yaml").read_text(encoding="utf-8")
    )["vision"]
    assert required.issubset(external)
    assert external["runtime"] == "llama_cpp"
    assert external["structured_output"] == "json_schema"
    assert external["server_reasoning"] is None
    assert external["server_reasoning_budget_tokens"] is None
    assert external["thinking"] is False
    assert external["sampling_top_k"] is None
    assert external["sampling_min_p"] is None


def test_qwen_inference_profile_overrides_and_fail_closed_boundaries() -> None:
    managed = _profile_payload("configs/dev.yaml")
    vision = managed["vision"]
    vision.update(
        server_reasoning=True,
        server_reasoning_budget_tokens=512,
        thinking=True,
        thinking_budget_tokens=256,
        sampling_temperature=0.4,
        sampling_top_p=0.7,
        sampling_top_k=21,
        sampling_min_p=0.1,
        sampling_presence_penalty=0.3,
        sampling_frequency_penalty=0.2,
        sampling_repetition_penalty=1.1,
        sampling_seed=99,
        sampling_stop=["</answer>"],
    )
    selected = RuntimeSettings.model_validate(managed).vision
    assert selected.server_reasoning is True
    assert selected.server_reasoning_budget_tokens == 512
    base = selected.request_parameters("base")
    assert base.thinking is True
    assert base.thinking_budget_tokens == 256
    assert base.top_k == 21
    assert base.min_p == 0.1
    assert base.frequency_penalty == 0.2
    assert base.repetition_penalty == 1.1
    assert base.seed == 99
    assert base.stop == ("</answer>",)
    assert selected.structured_output == "json_schema"
    json_object = _profile_payload("configs/dev.yaml")
    json_object["vision"]["structured_output"] = "json_object"
    # The backend may not declare a stricter output than the connection serves (decision 1011).
    json_object["vlm_backends"]["local_vlm"]["capabilities"]["structured_output"] = "json_object"
    assert RuntimeSettings.model_validate(json_object).vision.structured_output == "json_object"
    disabled_top_k = _profile_payload("configs/dev.yaml")
    disabled_top_k["vision"]["sampling_top_k"] = 0
    assert RuntimeSettings.model_validate(disabled_top_k).vision.sampling_top_k == 0

    for invalid in (
        {"server_reasoning": True, "server_reasoning_budget_tokens": 0},
        {"server_reasoning": True, "server_reasoning_budget_tokens": 8_192},
        {"server_reasoning": False, "server_reasoning_budget_tokens": 1},
        {"server_reasoning": None},
        {"server_reasoning_budget_tokens": True},
        {"thinking": None},
        {"thinking": "false"},
        {"thinking": True, "thinking_budget_tokens": None},
        {"thinking": True, "thinking_budget_tokens": 8_192},
        {"thinking": False, "thinking_budget_tokens": 1},
        {"thinking_budget_tokens": 0},
        {"sampling_temperature": True},
        {"sampling_temperature": 2.1},
        {"sampling_top_p": 0.0},
        {"sampling_top_k": -1},
        {"sampling_top_k": None},
        {"sampling_min_p": None},
        {"sampling_min_p": float("nan")},
        {"sampling_presence_penalty": 2.1},
        {"sampling_frequency_penalty": -2.1},
        {"sampling_repetition_penalty": 0.0},
        {"sampling_repetition_penalty": 2.5},
        {"sampling_seed": -1},
        {"sampling_seed": 2**31},
        {"sampling_stop": [" padded"]},
        {"sampling_stop": [""]},
        {"sampling_stop": ["a", "b", "c", "d", "e"]},
        {"sampling_stop": ["x" * 65]},
        {"max_output_tokens": 14_336},
        {"structured_output": "capability_checked"},
        {"structured_output": "raw_text"},
        {"structured_output": None},
        {"runtime": "vllm"},
        {"runtime": "ollama"},
        {"runtime_release": "b10882"},
        {"runtime_revision": "0" * 40},
    ):
        payload = _profile_payload("configs/dev.yaml")
        payload["vision"].update(invalid)
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)

    for invalid in (
        {"server_reasoning": False},
        {"server_reasoning": True},
        {"server_reasoning_budget_tokens": 0},
    ):
        payload = _profile_payload("configs/external-qwen.example.yaml")
        payload["vision"].update(invalid)
        with pytest.raises(ValueError, match="server launch defaults"):
            RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("omitted", ["sampling_top_p", "structured_output"])
def test_loaded_qwen_profile_rejects_omitted_inference_setting(
    project_tmp: Path, omitted: str
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    del payload["vision"][omitted]
    profile_root = project_tmp / "explicit-vision-profile"
    config_dir = profile_root / "configs"
    config_dir.mkdir(parents=True)
    # JSON is valid YAML and writes the profile's enum values as their plain strings.
    (config_dir / "invalid.yaml").write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="declare inference settings"):
        load_runtime_settings("configs/invalid.yaml", profile_root)


def test_enabled_qwen_planner_rejects_implicit_vision_profile(project_tmp: Path) -> None:
    payload = _profile_payload("configs/external-editor.example.yaml")
    assert payload["requirement_planner"]["provider"] == "qwen-requirement-planner"
    del payload["vision"]
    # A dump omits a null placement block; a profile file must still declare it.
    payload["placement_planning"] = None
    profile_root = project_tmp / "implicit-vision-profile"
    config_dir = profile_root / "configs"
    config_dir.mkdir(parents=True)
    (config_dir / "invalid.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="requires an explicit vision profile"):
        load_runtime_settings("configs/invalid.yaml", profile_root)


def test_direct_settings_cannot_materialize_hidden_qwen_inference_defaults() -> None:
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        VisionSettings()
    for missing_field in (
        "sampling_temperature",
        "resources",
        "gpu_lease",
        "resource_probe_timeout_seconds",
        "gguf_model_path",
        "server_failure_cooldown_seconds",
    ):
        incomplete = managed_vision_payload()
        del incomplete[missing_field]
        with pytest.raises(ValueError, match="declare every setting explicitly"):
            VisionSettings.model_validate(incomplete)
    no_qwen = make_runtime_settings(
        verification=verification_settings("model"),
        profile="no-qwen",
        segmentation=managed_segmentation_settings(),
    )
    assert no_qwen.vision is None
    with pytest.raises(ConfigurationError, match="not configured"):
        no_qwen.require_vision()
    for profile, cause in (
        ("configs/dev.yaml", "Qwen vision profile is not configured"),
        (
            "configs/r1-c06-three-route-evaluation.example.yaml",
            "requires an explicit vision profile",
        ),
    ):
        payload = _profile_payload(profile)
        del payload["vision"]
        with pytest.raises(ValueError, match=cause):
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


def test_sam_admission_batching_keys_are_required_and_overridable(
    project_root: Path, project_tmp: Path
) -> None:
    required = {
        "max_image_bytes": 16_777_216,
        "max_image_pixels": 16_777_216,
        "max_request_body_bytes": 33_554_432,
        "max_queue_depth": 32,
        "max_batch_size": 2,
        "max_concurrent_requests": 2,
        "batch_window_milliseconds": 10,
        "request_deadline_seconds": 120.0,
    }
    config_dir = project_tmp / "configs"
    config_dir.mkdir()
    path = config_dir / "candidate.yaml"
    base_segmentation = managed_segmentation_settings().model_dump(mode="python")
    baseline = managed_segmentation_settings()
    assert {key: getattr(baseline, key) for key in required} == required
    for key in required:
        omitted = copy.deepcopy(base_segmentation)
        del omitted[key]
        path.write_text(
            yaml.safe_dump({"service_profile": "sam3", "segmentation": omitted}),
            encoding="utf-8",
        )
        with pytest.raises(ConfigurationError, match=rf"declare {key} explicitly"):
            load_runtime_settings("configs/candidate.yaml", project_tmp)

    override_payload = yaml.safe_load(
        (project_root / "configs/external-sam3.example.yaml").read_text(encoding="utf-8")
    )
    override_path = project_root / "configs" / f"sam-declare-p3-{uuid4().hex}.yaml"
    try:
        for key in required:
            changed = copy.deepcopy(override_payload)
            original = changed["segmentation"][key]
            replacement = original + 1 if isinstance(original, int) else original + 1.0
            changed["segmentation"][key] = replacement
            if key == "max_batch_size":
                changed["segmentation"]["max_concurrent_requests"] = 3
            override_path.write_text(yaml.safe_dump(changed), encoding="utf-8")
            loaded = load_runtime_settings(
                override_path.relative_to(project_root).as_posix(), project_root
            ).settings
            assert loaded.segmentation is not None
            assert getattr(loaded.segmentation, key) == replacement
    finally:
        override_path.unlink(missing_ok=True)


# The legacy ``retrieval:`` block (R3 Batch 6, decision 315): every key had a source default and
# no runtime reader, so a profile that still carries the block is refused by name.
REMOVED_RETRIEVAL_BLOCK = {
    "backend": "local_semantic_index",
    "device": "cpu",
    "knowledge_path": "./data/knowledge.jsonl",
    "embedding_model_path": None,
    "transport_retries": None,
    "backend_extension_policy": None,
}


@pytest.mark.parametrize("block", [REMOVED_RETRIEVAL_BLOCK, {}, None])
def test_a_profile_that_still_declares_the_removed_retrieval_block_is_refused(
    project_root: Path, project_tmp: Path, block: dict[str, object] | None
) -> None:
    assert "retrieval" not in RuntimeSettings.model_fields
    payload = yaml.safe_load((project_root / "configs/dev.yaml").read_text(encoding="utf-8"))
    assert "retrieval" not in payload
    # The schema refuses the key by name (the loader wraps this in a redacted ConfigurationError).
    dumped = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    with pytest.raises(ValueError, match="Extra inputs") as refusal:
        RuntimeSettings.model_validate(dumped | {"retrieval": block})
    assert "retrieval" in str(refusal.value)
    config_dir = project_tmp / "configs"
    config_dir.mkdir()
    (config_dir / "candidate.yaml").write_text(
        yaml.safe_dump(payload | {"retrieval": block}), encoding="utf-8"
    )
    with pytest.raises(ConfigurationError):
        load_runtime_settings("configs/candidate.yaml", project_tmp)


def test_null_required_profile_declarations_name_the_explicit_key(
    project_root: Path, project_tmp: Path
) -> None:
    payload = yaml.safe_load((project_root / "configs/dev.yaml").read_text(encoding="utf-8"))
    config_dir = project_tmp / "configs"
    config_dir.mkdir()
    candidate = config_dir / "candidate.yaml"
    cases = [("segmentation", "a full single-host profile must declare segmentation explicitly")]
    cases.extend(
        (f"segmentation.{key}", f"segmentation must declare {key} explicitly")
        for key in config_module.SAM3_ADMISSION_BATCHING_FIELDS
    )
    for field, expected_message in cases:
        raw = copy.deepcopy(payload)
        if "." in field:
            section, key = field.split(".")
            raw[section][key] = None
        else:
            raw[field] = None
        candidate.write_text(yaml.safe_dump(raw), encoding="utf-8")
        with pytest.raises(ConfigurationError, match=expected_message):
            load_runtime_settings("configs/candidate.yaml", project_tmp)
    standalone = copy.deepcopy(payload)
    standalone["service_profile"] = "sam3"
    standalone["segmentation"] = None
    candidate.write_text(yaml.safe_dump(standalone), encoding="utf-8")
    with pytest.raises(
        ConfigurationError,
        match="service profile must declare segmentation explicitly",
    ):
        load_runtime_settings("configs/candidate.yaml", project_tmp)


def test_profiles_added_with_source_defaults_keep_their_former_effective_values(
    project_root: Path,
) -> None:
    sam_profiles = (
        "configs/external-editor.example.yaml",
        "configs/external-embeddings.example.yaml",
        "configs/external-knowledge.example.yaml",
        "configs/external-openai-images.example.yaml",
        "configs/external-qwen.example.yaml",
        "configs/flux2-klein-native-mask.example.yaml",
        "configs/qwen-image-2-1.example.yaml",
        "configs/vlm-llamacpp.example.yaml",
        "configs/vlm-sglang.example.yaml",
        "configs/vlm-vllm-served-model.example.yaml",
        "configs/vlm-vllm.example.yaml",
    )
    former_sam_defaults = {
        "max_image_bytes": 16_777_216,
        "max_image_pixels": 16_777_216,
        "max_request_body_bytes": 33_554_432,
        "max_queue_depth": 32,
        "max_batch_size": 2,
        "max_concurrent_requests": 2,
        "batch_window_milliseconds": 10,
        "request_deadline_seconds": 120.0,
    }
    for config_name in sam_profiles:
        settings = load_runtime_settings(config_name, project_root).settings
        assert {key: getattr(settings.segmentation, key) for key in former_sam_defaults} == (
            former_sam_defaults
        )


def test_segmentation_rejects_frame_smaller_than_one_maximum_micro_batch() -> None:
    required = minimum_worker_frame_bytes(
        max_image_bytes=16_777_216,
        max_request_body_bytes=33_554_432,
        max_batch_size=2,
    )
    settings = RuntimeSettings.model_validate(
        {
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model"),
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
            "execution": make_execution_settings(),
            "profile": "sam3-frame-boundary",
            "segmentation": {
                **managed_segmentation_settings().model_dump(mode="python"),
                "worker_max_frame_bytes": required,
                "worker_max_response_bytes": required,
            },
            "service_profile": None,
        }
    )
    assert settings.segmentation.worker_max_frame_bytes == required
    with pytest.raises(ValueError, match="maximum micro-batch"):
        RuntimeSettings.model_validate(
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "execution": make_execution_settings(),
                "profile": "sam3-frame-unsafe",
                "segmentation": {
                    **managed_segmentation_settings().model_dump(mode="python"),
                    "worker_max_frame_bytes": required - 1,
                },
                "service_profile": None,
            }
        )


def test_segmentation_rejects_unsafe_batch_growth_without_lowering_concurrency() -> None:
    with pytest.raises(ValueError, match="maximum micro-batch"):
        RuntimeSettings.model_validate(
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "execution": make_execution_settings(),
                "profile": "sam3-unsafe-batch",
                "segmentation": {
                    **managed_segmentation_settings().model_dump(mode="python"),
                    "max_batch_size": 3,
                    "max_concurrent_requests": 3,
                },
                "service_profile": None,
            }
        )


def test_segmentation_rejects_response_budget_larger_than_its_frame() -> None:
    with pytest.raises(ValueError, match="response budget exceeds"):
        RuntimeSettings.model_validate(
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "execution": make_execution_settings(),
                "profile": "sam3-response-frame-conflict",
                "segmentation": {
                    **managed_segmentation_settings().model_dump(mode="python"),
                    "worker_max_frame_bytes": 134_217_728,
                    "worker_max_response_bytes": 134_217_729,
                },
                "service_profile": None,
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
    vision = _profile_payload("configs/external-qwen.example.yaml")["vision"]
    assert isinstance(vision, dict)
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "execution": make_execution_settings(),
                "profile": "bad-external",
                "vlm": _profile_payload("configs/dev.yaml")["vlm"],
                "vision": vision
                | {
                    "base_url": "http://qwen.internal.example:8080/v1",
                },
                "service_profile": None,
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
    assert local.resources is None
    assert local.gpu_lease is None
    assert local.resource_probe_timeout_seconds is None

    payload = resolved.settings.model_dump(mode="python")
    payload["editor"]["local"]["backend"] = "flux2_klein_native_mask"
    flux_local = load_runtime_settings(
        "configs/flux2-klein-native-mask.example.yaml", project_root
    ).settings.editor.local
    assert flux_local is not None
    payload["editor"]["local"]["prompt_contract"] = flux_local.prompt_contract
    payload["editor"]["local"]["prompt_projections"] = flux_local.prompt_projections
    with pytest.raises(ValueError, match="identity comes from capabilities"):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("section", ["gemini", "local"])
def test_editor_profiles_reject_implicit_operational_defaults(section: str) -> None:
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        RuntimeSettings.model_validate(
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "execution": make_execution_settings(),
                "profile": "implicit-editor",
                "editor": {section: {}},
                "service_profile": None,
            }
        )


def test_gemini_image_edit_ceiling_is_a_required_profile_value() -> None:
    # Decision 314(1): the per-run image-edit ceiling is the profile's number, not a clamp.
    gemini = _profile_payload("configs/dev.yaml")["editor"]["gemini"]
    assert gemini["max_calls_per_run"] == 5
    assert (
        GeminiEditorSettings.model_validate({**gemini, "max_calls_per_run": 9}).max_calls_per_run
        == 9
    )
    for wide in (5_000, GEMINI_CALL_LIMIT_STORAGE_BOUND):
        assert (
            GeminiEditorSettings.model_validate(
                {**gemini, "max_calls_per_run": wide}
            ).max_calls_per_run
            == wide
        )
    for invalid in (0, -1, GEMINI_CALL_LIMIT_STORAGE_BOUND + 1, True, 5.0, "5"):
        with pytest.raises(ValueError):
            GeminiEditorSettings.model_validate({**gemini, "max_calls_per_run": invalid})
    missing = {key: value for key, value in gemini.items() if key != "max_calls_per_run"}
    with pytest.raises(ValueError):
        GeminiEditorSettings.model_validate(missing)


@pytest.mark.parametrize(
    "editor",
    [
        {"gemini": {"model": "gemini-3.1-flash-image"}},
        {"gemini": {"transport_retries": 1}},
        {"local": {"max_concurrent_requests": 1}},
        {"local": {"max_batch_size": 1}},
        {"local": {"resources": None}},
        {"local": {"mask_white_means_edit": True}},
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
        RuntimeSettings.model_validate(
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "execution": make_execution_settings(),
                "profile": "invalid-editor",
                "editor": editor,
                "service_profile": None,
            }
        )


def test_external_editor_rejects_local_execution_claims() -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "execution": make_execution_settings(),
                "profile": "invalid-external-editor",
                "editor": {
                    "local": {
                        "deployment_mode": "external",
                        "base_url": "https://editor.internal.example:8443/v1",
                        "allow_remote_endpoint": True,
                        "service_api_key_file": ".secrets/editor-service.api-key",
                    }
                },
                "service_profile": None,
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
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "execution": make_execution_settings(),
                "profile": "invalid-planner",
                "requirement_planner": planner,
                "service_profile": None,
            }
        )


def test_cloud_logical_call_counts_are_required_editable_profile_values() -> None:
    # Decision 322: both counts are required, positive and uncapped at the config layer; the
    # routes refuse a count above the supported one by name (see the route tests).
    for key in ("max_planner_logical_calls", "max_editor_logical_calls"):
        payload = _profile_payload("configs/dev.yaml")
        assert payload["correction"]["cloud_budget"][key] == 1
        del payload["correction"]["cloud_budget"][key]
        with pytest.raises(ValueError, match=key):
            RuntimeSettings.model_validate(payload)
        for invalid in (0, -1, True, 2.0, "2"):
            payload = _profile_payload("configs/dev.yaml")
            payload["correction"]["cloud_budget"][key] = invalid
            with pytest.raises(ValueError):
                RuntimeSettings.model_validate(payload)
        payload = _profile_payload("configs/dev.yaml")
        payload["correction"]["cloud_budget"][key] = 5_000
        wide = RuntimeSettings.model_validate(payload)
        assert getattr(wide.correction.cloud_budget, key) == 5_000


@pytest.mark.parametrize(
    "key",
    [
        "max_concurrent_requests",
        "max_queue_depth",
        "request_timeout_seconds",
        "cleanup_timeout_seconds",
        "max_response_bytes",
        "gemini_ledger_busy_timeout_ms",
    ],
)
def test_requirement_planner_operational_values_have_no_source_default(key: str) -> None:
    """R3-CONFIG-CLEANUP A4: the value comes from the profile; a missing one is refused."""

    assert RequirementPlannerSettings.model_fields[key].is_required()
    payload = _profile_payload("configs/dev.yaml")
    declared = payload["requirement_planner"][key]
    del payload["requirement_planner"][key]
    with pytest.raises(ValueError, match="planner profile must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)
    payload = _profile_payload("configs/dev.yaml")
    payload["requirement_planner"][key] = declared + 1 if key != "max_response_bytes" else 4096
    changed = RuntimeSettings.model_validate(payload)
    assert changed.requirement_planner is not None
    assert getattr(changed.requirement_planner, key) != declared


def test_requirement_planner_profiles_reject_implicit_operational_defaults() -> None:
    payload = _profile_payload("configs/dev.yaml")
    del payload["requirement_planner"]["max_queue_depth"]
    with pytest.raises(ValueError, match="planner profile must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)

    payload = _profile_payload("configs/dev.yaml")
    assert payload["requirement_planner"]["gemini_planner_logical_call_limit"] == 6
    del payload["requirement_planner"]["gemini_planner_logical_call_limit"]
    with pytest.raises(ValueError, match="planner profile must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)

    for invalid in (0, GEMINI_CALL_LIMIT_STORAGE_BOUND + 1, True, 4.0):
        payload = _profile_payload("configs/dev.yaml")
        payload["requirement_planner"]["gemini_planner_logical_call_limit"] = invalid
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)

    payload = _profile_payload("configs/dev.yaml")
    payload["requirement_planner"]["gemini_planner_logical_call_limit"] = 4
    configured = RuntimeSettings.model_validate(payload)
    assert configured.requirement_planner is not None
    assert configured.requirement_planner.gemini_planner_logical_call_limit == 4

    # Decisions 314(1), 315: the planner limit has no source clamp below the storage bound.
    payload = _profile_payload("configs/dev.yaml")
    payload["requirement_planner"]["gemini_planner_logical_call_limit"] = 5_000
    wide = RuntimeSettings.model_validate(payload)
    assert wide.requirement_planner is not None
    assert wide.requirement_planner.gemini_planner_logical_call_limit == 5_000

    # The reference-evidence ceiling is its own required, validated profile value.
    payload = _profile_payload("configs/dev.yaml")
    assert payload["requirement_planner"]["gemini_reference_evidence_logical_call_limit"] == 6
    del payload["requirement_planner"]["gemini_reference_evidence_logical_call_limit"]
    with pytest.raises(ValueError, match="planner profile must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)
    for invalid in (0, GEMINI_CALL_LIMIT_STORAGE_BOUND + 1, True, 6.0):
        payload = _profile_payload("configs/dev.yaml")
        payload["requirement_planner"]["gemini_reference_evidence_logical_call_limit"] = invalid
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)
    payload = _profile_payload("configs/dev.yaml")
    payload["requirement_planner"]["gemini_reference_evidence_logical_call_limit"] = 5_000
    overridden = RuntimeSettings.model_validate(payload)
    assert overridden.requirement_planner is not None
    assert overridden.requirement_planner.gemini_reference_evidence_logical_call_limit == 5_000

    payload = _profile_payload("configs/r1-gemini-planner-e2e.example.yaml")
    configured = RuntimeSettings.model_validate(payload)
    assert configured.requirement_planner is not None
    assert configured.requirement_planner.gemini_planner_logical_call_limit == 12
    assert configured.requirement_planner.planner_provider_id == "local"
    assert configured.requirement_planner.local_attempts == 2
    assert configured.requirement_planner.gemini_planner is None
    assert configured.policy.allow_global_edit is True

    with_policy_flags(payload["policy"], allow_global_edit=False)
    restricted = RuntimeSettings.model_validate(payload)
    assert restricted.policy.allow_global_edit is False

    payload = _gemini_planner_payload()
    assert payload["requirement_planner"]["gemini_planner"]["response_format_mode"] == (
        "provider_json_schema"
    )
    del payload["requirement_planner"]["gemini_planner"]["response_format_mode"]
    with pytest.raises(ValueError, match="Gemini planner profile must declare every setting"):
        RuntimeSettings.model_validate(payload)

    for invalid_mode in ("json", "", None, True):
        payload = _gemini_planner_payload()
        payload["requirement_planner"]["gemini_planner"]["response_format_mode"] = invalid_mode
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)

    payload = _gemini_planner_payload(response_format_mode="prompt_only")
    override = RuntimeSettings.model_validate(payload)
    assert override.requirement_planner is not None
    assert override.requirement_planner.gemini_planner is not None
    assert override.requirement_planner.gemini_planner.response_format_mode == "prompt_only"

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

    payload = _gemini_planner_payload()
    del payload["requirement_planner"]["gemini_planner"]["model"]
    with pytest.raises(ValueError, match="Gemini planner profile must declare every setting"):
        RuntimeSettings.model_validate(payload)

    payload = _gemini_planner_payload()
    del payload["requirement_planner"]["gemini_planner"]["sampling_temperature"]
    with pytest.raises(ValueError, match="Gemini planner profile must declare every setting"):
        RuntimeSettings.model_validate(payload)

    for invalid_temperature in (True, -0.1, 2.1, "0.8"):
        payload = _gemini_planner_payload()
        payload["requirement_planner"]["gemini_planner"]["sampling_temperature"] = (
            invalid_temperature
        )
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)

    payload = _gemini_planner_payload(sampling_temperature=0.8)
    configured = RuntimeSettings.model_validate(payload)
    assert configured.requirement_planner is not None
    assert configured.requirement_planner.gemini_planner is not None
    assert configured.requirement_planner.gemini_planner.sampling_temperature == 0.8


def _gemini_planner_payload(**overrides: Any) -> dict[str, Any]:
    """The dev profile with its planner bound to the Gemini backend alone (decision 1011)."""

    return with_gemini_planner(_profile_payload("configs/dev.yaml"), **overrides)


def test_a_gemini_planner_requires_policy_and_the_shared_gemini_boundary() -> None:
    payload = _gemini_planner_payload()
    payload["policy"]["allow_cloud"] = False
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
    assert settings.requirement_planner.gemini_planner is not None
    assert settings.requirement_planner.gemini_planner.model == "gemini-3.1-flash-lite"
    assert settings.requirement_planner.local_attempts is None


@pytest.mark.parametrize("retired", ["chain", "gemini_fallback"])
def test_the_retired_planner_chain_keys_are_refused(retired: str) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["requirement_planner"][retired] = [] if retired == "chain" else {"enabled": False}
    with pytest.raises(ValueError, match="vlm_backend_fallback_refused"):
        RuntimeSettings.model_validate(payload)


def test_a_planner_without_its_backend_binding_is_refused() -> None:
    payload = _profile_payload("configs/dev.yaml")
    del payload["vlm_role_backends"]["edit_planner"]
    with pytest.raises(ValueError, match="vlm_role_backend_missing"):
        RuntimeSettings.model_validate(payload)
    payload = _profile_payload("configs/dev.yaml")
    del payload["requirement_planner"]["local_attempts"]
    with pytest.raises(ValueError, match="planner profile must declare every setting"):
        RuntimeSettings.model_validate(payload)


def test_a_local_planner_declares_its_attempts_and_a_cloud_planner_does_not() -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["requirement_planner"]["local_attempts"] = None
    with pytest.raises(ValueError, match="local_attempts"):
        RuntimeSettings.model_validate(payload)
    for invalid in (0, -1, True, 2.0, "2"):
        payload = _profile_payload("configs/dev.yaml")
        payload["requirement_planner"]["local_attempts"] = invalid
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)
    payload = _profile_payload("configs/dev.yaml")
    payload["requirement_planner"]["local_attempts"] = 1
    planner = RuntimeSettings.model_validate(payload).requirement_planner
    assert planner.local_attempts == 1  # type: ignore[union-attr]
    payload = _gemini_planner_payload()
    payload["requirement_planner"]["local_attempts"] = 2
    with pytest.raises(ValueError, match="local_attempts"):
        RuntimeSettings.model_validate(payload)


_EXTERNAL_SAM3 = {
    "allow_tf32": False,
    "deployment_mode": "external",
    "base_url": "http://sam3.internal.example:8090/v1",
    "allow_remote_endpoint": True,
    "service_api_key_file": ".secrets/sam3-service.api-key",
    "artifact_repository": None,
    "artifact_revision": None,
    "artifact_manifest_path": None,
    "model_snapshot_path": None,
    "resources": None,
    "gpu_lease": None,
    "dtype": None,
    "attention_backend": None,
    "worker_shutdown_seconds": None,
    "worker_kill_seconds": None,
    "worker_max_frame_bytes": None,
    "worker_max_response_bytes": None,
    "worker_startup_timeout_seconds": None,
    "service": None,
}


def _segmentation_settings(
    changes: dict[str, object], resources: dict[str, object] | None = None
) -> RuntimeSettings:
    """Validate the full managed SAM 3 payload with ``changes`` (never a partial payload)."""

    segmentation = managed_segmentation_settings().model_dump(mode="python")
    segmentation.update(copy.deepcopy(changes))
    if resources:
        segmentation["resources"].update(copy.deepcopy(resources))
    return RuntimeSettings.model_validate(
        {
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model"),
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
            "execution": make_execution_settings(),
            "profile": "invalid-sam3",
            "segmentation": segmentation,
            "service_profile": None,
        }
    )


def test_the_segmentation_refusal_base_payload_is_valid() -> None:
    # Positive control: each refusal below changes only its own keys.
    assert _segmentation_settings({}).segmentation is not None


@pytest.mark.parametrize(
    ("changes", "resources"),
    [
        # A plain-HTTP remote endpoint.
        (_EXTERNAL_SAM3, None),
        ({"max_concurrent_requests": 1}, None),
        ({"max_batch_size": 1}, None),
        ({}, {"workers_per_gpu": 0}),
        ({}, {"workers_per_gpu": 2}),
        ({}, {"gpu_ids": [0, 1]}),
        (
            {"max_concurrent_requests": 2},
            {"gpu_ids": [0, 1, 2], "gpu_vram_budget_bytes": dict.fromkeys((0, 1, 2), 3 << 30)},
        ),
        ({"gpu_count": 1}, None),
        (
            {},
            {
                "lifecycle": {
                    "unload": "warm",
                    "idle_timeout_seconds": 60.0,
                    "release_proof": "process_exit",
                }
            },
        ),
    ],
)
def test_segmentation_rejects_insecure_or_sequential_profiles(
    changes: dict[str, object], resources: dict[str, object] | None
) -> None:
    with pytest.raises(ValueError):
        _segmentation_settings(changes, resources)


@pytest.mark.parametrize(
    ("changes", "resources"),
    [
        ({"worker_shutdown_seconds": True}, None),
        ({"worker_shutdown_seconds": float("nan")}, None),
        ({"worker_kill_seconds": float("inf")}, None),
        ({"worker_kill_seconds": 0.0}, None),
        ({"worker_shutdown_seconds": 60.1}, None),
        ({"worker_max_frame_bytes": True}, None),
        ({"worker_max_frame_bytes": 33_554_431}, None),
        ({}, {"cpu_threads": 0}),
        ({}, {"cpu_threads": True}),
    ],
)
def test_segmentation_rejects_invalid_local_worker_limits(
    changes: dict[str, object], resources: dict[str, object] | None
) -> None:
    with pytest.raises(ValueError):
        _segmentation_settings(changes, resources)


def test_segmentation_worker_threads_have_no_source_ceiling() -> None:
    # Decision 315: the pre-B3 64-thread ceiling is gone; the profile chooses.
    settings = _segmentation_settings({}, {"cpu_threads": 65}).segmentation
    assert settings is not None and settings.worker_cpu_threads == 65


@pytest.mark.parametrize(
    "vision",
    [
        {"transport_retries": -1},
        {"transport_retries": True},
        {"image_min_tokens": 2_000, "image_max_tokens": 1_000},
        {"runtime_os": "windows", "runtime_accelerator": "rocm"},
    ],
)
def test_vision_profile_rejects_invalid_runtime_invariants(
    vision: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "execution": make_execution_settings(),
                "profile": "invalid-vision",
                "vlm": _profile_payload("configs/dev.yaml")["vlm"],
                "vision": managed_vision_payload() | vision,
                "service_profile": None,
            }
        )


def test_cpu_vision_placement_is_authoritative() -> None:
    settings = RuntimeSettings.model_validate(
        {
            "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
            "policy": {
                "allow_cloud": False,
                "allow_pose_change": False,
                "allow_layout_change": False,
                "allow_global_edit": False,
                "allow_partial_result": False,
                "change_kind_ceiling": (),
                "placement_approval": "review_required",
                "preservation_mode": "semantic",
                "require_same_size": True,
                "reference_asset_paste": False,
                "generated_region_reinsert": False,
            },
            "verification": verification_settings("model"),
            "scaling": {"max_replicas": 1},
            "signals": {"retry_after_seconds": 5, "metrics_enabled": False, "ready_public": False},
            "execution": make_execution_settings(),
            "profile": "cpu-qwen",
            "segmentation": managed_segmentation_settings().model_dump(mode="python"),
            "vlm": _profile_payload("configs/dev.yaml")["vlm"],
            "vision": managed_vision_payload()
            | {
                "server_gpu_layers": 0,
                "mmproj_offload": False,
                **gpu_resource_overrides(ram=4 << 30, cpu_threads=4),
            },
            "service_profile": None,
        }
    )
    assert settings.vision.server_gpu_layers == 0
    assert settings.vision.placement == "cpu"
    assert settings.vision.server_device is None
    assert settings.vision.server_gpu_devices is None
    assert settings.vision.replica_device_groups() == ()
    assert settings.vision.mmproj_offload is False

    with pytest.raises(ValueError, match="cannot allocate GPU"):
        RuntimeSettings.model_validate(
            {
                "paths": {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"},
                "policy": {
                    "allow_cloud": False,
                    "allow_pose_change": False,
                    "allow_layout_change": False,
                    "allow_global_edit": False,
                    "allow_partial_result": False,
                    "change_kind_ceiling": (),
                    "placement_approval": "review_required",
                    "preservation_mode": "semantic",
                    "require_same_size": True,
                    "reference_asset_paste": False,
                    "generated_region_reinsert": False,
                },
                "verification": verification_settings("model"),
                "scaling": {"max_replicas": 1},
                "signals": {
                    "retry_after_seconds": 5,
                    "metrics_enabled": False,
                    "ready_public": False,
                },
                "execution": make_execution_settings(),
                "profile": "bad-cpu-qwen",
                "vlm": _profile_payload("configs/dev.yaml")["vlm"],
                "vision": managed_vision_payload()
                | gpu_resource_overrides(ram=4 << 30, cpu_threads=4),
                "service_profile": None,
            }
        )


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
    # A partial result needs the automatic review mode (decision 321(3)); the generation
    # permission follows its deployment ceiling.
    payload["policy"]["allow_partial_result"] = False
    payload["generation_pipeline"]["correction"]["permissions"]["partial_result"] = False
    # The automatic_* keys are forbidden outside automatic mode (R3-AUTO-MODE).
    review.pop("automatic_protected_evidence", None)
    review.pop("automatic_global_pass", None)
    review.pop("automatic_plural_approval", None)
    review.pop("automatic_add", None)
    review.pop("automatic_count_removal", None)
    placement = payload["placement_planning"]
    assert isinstance(placement, dict)
    # Without automatic count reading one object kind is placed (I1, decision 282b).
    placement["max_placements_per_audit"] = 1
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
    service = payload["correction"]["service"]
    # Isolate the request/job comparison below the request's 3600 s field ceiling.
    # The three-route dev job floor is higher, so use an explicit two-route override.
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = (
        "flux2-klein-images-edit",
        "sdxl-images-edit",
    )
    service["job_timeout_seconds"] = 3200.0
    service["request_timeout_seconds"] = service["job_timeout_seconds"]
    with pytest.raises(ValueError, match="smaller than the job deadline"):
        RuntimeSettings.model_validate(payload)


def test_dev_route_order_is_flux_only_and_a_qwen_first_override_loads() -> None:
    """Decision 280: FLUX.2 Klein only on dev; the order stays configurable."""
    payload = _profile_payload("configs/dev.yaml")
    assert tuple(payload["correction"]["candidate_policy"]["ordered_service_ids"]) == (
        "flux2-klein-images-edit",
    )
    # One round keeps Qwen's 1080 s editor deadline inside the dev candidate stage.
    payload["execution"]["max_edit_rounds"] = 1
    # Three ordered candidate stages leave the 4500 s dev job no room for the 720 s
    # multi-kind planning stage (decision 282b), so this override places one kind.
    payload["placement_planning"]["max_placements_per_audit"] = 1
    payload["correction"]["service"]["planning_timeout_seconds"] = 240.0
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = (
        "qwen-image-images-edit",
        "flux2-klein-images-edit",
        "sdxl-images-edit",
    )
    # Decision 299c: a Qwen-first order resolves to editor_placed and refuses the composite
    # routes behind it, so the box-mode order is only legal with the per-route map cleared.
    with pytest.raises(ValueError, match="cannot use a deterministic_composite route"):
        RuntimeSettings.model_validate(payload)
    automatic = payload["correction"]["review"]["automatic_add"]
    automatic["placement_mode_by_route"] = {}
    automatic["editor_placed"] = None
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None
    assert settings.correction.candidate_policy.ordered_service_ids[0] == "qwen-image-images-edit"
    payload["correction"]["candidate_policy"]["ordered_service_ids"] = (
        "qwen-image-images-edit",
        "qwen-image-images-edit",
    )
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("seconds", [4800.0, 86400.0, 86400.1, 1e9, 1e18])
def test_correction_job_timeout_has_no_source_ceiling(seconds: float) -> None:
    payload = _profile_payload("configs/dev.yaml")
    correction = payload["correction"]
    assert isinstance(correction, dict)
    service = correction["service"]
    assert isinstance(service, dict)
    service["job_timeout_seconds"] = seconds
    settings = RuntimeSettings.model_validate(payload)
    assert settings.correction is not None
    assert settings.correction.service.job_timeout_seconds == seconds


@pytest.mark.parametrize("seconds", [float("nan"), float("inf"), 0.0, -1.0])
def test_correction_job_timeout_refuses_non_finite_and_non_positive_values(
    seconds: float,
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["correction"]["service"]["job_timeout_seconds"] = seconds
    with pytest.raises(ValueError, match="job_timeout_seconds"):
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


@pytest.mark.parametrize(
    "field",
    [
        "include_source_image",
        "audit_protocol",
    ],
)
def test_language_neutral_planner_settings_are_explicit_and_validated(field: str) -> None:
    payload = _profile_payload("configs/dev.yaml")
    assert payload["requirement_planner"]["include_source_image"] is False
    assert payload["requirement_planner"]["audit_protocol"] == "observation_first_v1"
    del payload["requirement_planner"][field]
    with pytest.raises(ValueError, match="planner profile must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)

    invalid_values: dict[str, tuple[object, ...]] = {
        "include_source_image": ("false", 0, None),
        "audit_protocol": ("free_form", "", None),
    }
    for invalid in invalid_values[field]:
        payload = _profile_payload("configs/dev.yaml")
        payload["requirement_planner"][field] = invalid
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)

    overrides: dict[str, object] = {
        "include_source_image": True,
        "audit_protocol": "full_audit_plan_v06",
    }
    payload = _profile_payload("configs/dev.yaml")
    payload["requirement_planner"][field] = overrides[field]
    if field == "audit_protocol":
        # Placement planning needs the observation-first audit, so it is disabled.
        payload["placement_planning"] = None
        # Automatic ADD placement needs placement planning, so it is switched off too.
        payload["correction"]["review"]["automatic_add"]["enabled"] = False
        # Automatic REMOVE-k needs the observation-first audit too (decision 295 F2).
        payload["correction"]["review"]["automatic_count_removal"]["enabled"] = False
    configured = RuntimeSettings.model_validate(payload)
    assert configured.requirement_planner is not None
    assert getattr(configured.requirement_planner, field) == overrides[field]


def test_every_tracked_planner_profile_declares_the_language_neutral_settings(
    project_root: Path,
) -> None:
    for tracked in tracked_configs(project_root, "*.yaml", recursive=False):
        path = tracked.relative_to(project_root)
        if is_noncomposable(path.as_posix()):
            continue  # cannot load; test_noncomposable_profiles.py proves its refusal
        if is_non_runtime(path.as_posix()):
            continue  # not a runtime profile; see tests/support/tracked_profiles.py
        payload = _profile_payload(path.as_posix())
        assert payload["verification"]["protocol"] == "observation_first_v1", path
        assert "verification_protocol" not in (payload.get("vision") or {}), path
        planner = payload.get("requirement_planner")
        if not planner:
            continue
        assert planner["include_source_image"] is False, path
        assert not {
            "max_atomic_excerpt_units",
            "min_blocking_uncovered_run_units",
            "max_uncovered_unit_fraction",
        }.intersection(planner), path
        assert planner["audit_protocol"] == "observation_first_v1", path


def test_sam_worker_startup_deadline_is_a_validated_non_default_override(
    project_root: Path,
) -> None:
    from image_correction.sam3_service import sam3_service_config_from_settings

    payload = _profile_payload("configs/dev.yaml")
    payload["segmentation"]["worker_startup_timeout_seconds"] = 45.0
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    segmentation = resolved.settings.segmentation
    assert segmentation.end_to_end_deadline_seconds == 165.0
    service = sam3_service_config_from_settings(resolved)
    assert service.worker_startup_timeout_seconds == 45.0
    assert service.end_to_end_deadline_seconds == 165.0


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (None, "local execution settings"),
        (0.0, "greater than 0"),
        (float("inf"), "finite"),
        (True, "finite"),
        (120, "finite"),
        (float("nan"), "finite"),
    ],
)
def test_managed_sam_worker_startup_deadline_rejects_missing_or_invalid_values(
    value: object, message: str
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["segmentation"]["worker_startup_timeout_seconds"] = value
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize("startup", [481.0, 1e9])
def test_managed_sam_worker_startup_deadline_has_no_source_ceiling(startup: float) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["segmentation"]["worker_startup_timeout_seconds"] = startup
    payload["correction"]["service"]["support_timeout_seconds"] = startup + 600.0
    payload["correction"]["service"]["candidate_timeout_seconds"] = startup + 1_800.0
    payload["correction"]["service"]["job_timeout_seconds"] = startup * 8 + 86_400.0
    payload["scaling"]["drain_deadline_seconds"] = int(startup) + 1_800
    validated = RuntimeSettings.model_validate(payload)
    assert validated.segmentation.worker_startup_timeout_seconds == startup


def test_external_sam_rejects_a_worker_startup_deadline() -> None:
    payload = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / "configs/external-sam3.example.yaml").read_text(
            encoding="utf-8"
        )
    )
    assert payload["segmentation"]["worker_startup_timeout_seconds"] is None
    payload["segmentation"]["worker_startup_timeout_seconds"] = 30.0
    with pytest.raises(ValueError, match="cannot claim local execution settings"):
        RuntimeSettings.model_validate(payload)


def test_editor_worker_startup_deadline_is_a_validated_non_default_override(
    project_root: Path,
) -> None:
    from image_correction.editor_service import editor_service_config_from_settings

    payload = _profile_payload("configs/dev.yaml")
    payload["editor"]["local"]["worker_startup_timeout_seconds"] = 45.0
    _mirror_dev_local(payload)
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    local = resolved.settings.editor.local
    assert local is not None
    assert local.end_to_end_deadline_seconds == local.request_deadline_seconds + 45.0
    service = editor_service_config_from_settings(resolved)
    assert service.worker_startup_timeout_seconds == 45.0
    assert service.end_to_end_deadline_seconds == local.end_to_end_deadline_seconds


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (None, "worker_startup_timeout_seconds|local execution|explicit"),
        (0.0, "greater than 0"),
        (float("nan"), "finite"),
        (float("inf"), "finite"),
    ],
)
def test_managed_editor_worker_startup_deadline_rejects_missing_or_invalid_values(
    value: object, message: str
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["editor"]["local"]["worker_startup_timeout_seconds"] = value
    with pytest.raises(ValueError, match=message):
        RuntimeSettings.model_validate(payload)


@pytest.mark.parametrize(("request_seconds", "startup"), [(3_000.0, 700.0), (1e9, 1e9)])
def test_editor_startup_plus_request_deadline_has_no_source_ceiling(
    request_seconds: float, startup: float
) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["editor"]["local"]["request_deadline_seconds"] = request_seconds
    payload["editor"]["local"]["worker_startup_timeout_seconds"] = startup
    _mirror_dev_local(payload)
    # The editor itself accepts the sum; the only refusal left is the cross-field relation that
    # an Images Edit binding must outlast its managed editor (a profile value, not a source cap).
    with pytest.raises(ValueError, match="Images Edit binding timeout undercuts"):
        RuntimeSettings.model_validate(payload)
    route = payload["editor"]["openai_images_routes"]["sdxl-images-edit"]
    route["request_timeout_seconds"] = request_seconds + startup
    payload["scaling"]["drain_deadline_seconds"] = int(request_seconds + startup)
    local = RuntimeSettings.model_validate(payload).editor.local
    assert local is not None
    assert local.end_to_end_deadline_seconds == request_seconds + startup


def test_correction_support_stage_must_cover_sam_startup_plus_request() -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["correction"]["service"]["support_timeout_seconds"] = 299.0
    with pytest.raises(ValueError, match="support stage must cover SAM worker startup"):
        RuntimeSettings.model_validate(payload)


def test_correction_candidate_stage_must_cover_a_cold_editor_start() -> None:
    payload = _profile_payload("configs/dev.yaml")
    service = payload["correction"]["service"]
    service["candidate_timeout_seconds"] = service["support_timeout_seconds"] + 400.0
    # Isolates the editor floor from the batched chain's own floor (test_edit_batching_config).
    payload["correction"].pop("edit_batching")
    with pytest.raises(ValueError, match="candidate stage must cover support"):
        RuntimeSettings.model_validate(payload)


@settings(max_examples=20)
@given(seconds=st.floats(min_value=2400.0, max_value=1e12, allow_nan=False))
def test_correction_job_timeout_floor_property(seconds: float) -> None:
    payload = _profile_payload("configs/dev.yaml")
    correction = payload["correction"]
    assert isinstance(correction, dict)
    service = correction["service"]
    assert isinstance(service, dict)
    service["job_timeout_seconds"] = seconds
    floor = service["planning_timeout_seconds"] + (
        len(correction["candidate_policy"]["ordered_service_ids"])
        * service["candidate_timeout_seconds"]
    )
    if seconds < floor:
        with pytest.raises(ValueError, match="job budget must cover planning plus every ordered"):
            RuntimeSettings.model_validate(payload)
    else:
        validated = RuntimeSettings.model_validate(payload)
        assert validated.correction is not None
        assert validated.correction.service.job_timeout_seconds == seconds


def test_b3_acl_all_tracked_runtime_profiles_still_load(project_root: Path) -> None:
    profiles = subprocess.check_output(
        ["git", "ls-files", "--", "configs"], cwd=project_root, text=True
    ).splitlines()
    # Registered tool documents (own loaders, no runtime schema) are proved elsewhere.
    profiles = [
        name
        for name in profiles
        if name.startswith("configs/") and name.endswith(".yaml") and not is_non_runtime(name)
    ]
    checked = []
    for name in profiles:
        raw = yaml.safe_load((project_root / name).read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or raw.get("schema_version") != "0.5" or "profile" not in raw:
            continue  # Separate case/rubric/WP8/host schemas, not runtime profiles.
        if name in NONCOMPOSABLE_TRACKED_PROFILES:
            with pytest.raises(ValueError, match=NONCOMPOSABLE_TRACKED_PROFILES[name]):
                RuntimeSettings.model_validate(raw)
            with pytest.raises(ConfigurationError):
                load_runtime_settings(name, project_root)
        elif raw.get("service_profile") is not None:
            load_service_settings(name, project_root, raw["service_profile"])
        else:
            load_runtime_settings(name, project_root)
        checked.append(name)
    assert "configs/dev.yaml" in checked and "configs/linux-h200.yaml" in checked
    # Every tracked service profile must load; a fixed count went stale whenever a
    # B3 example profile was added.
    services = [name for name in profiles if name.startswith("configs/services/")]
    assert services and [name for name in checked if name.startswith("configs/services/")] == (
        services
    )
    print(f"Runtime profile sweep: {len(checked)} checked, including registered refusal")


def _flux_listener_projection(project_root: Path) -> dict[str, Any]:
    resolved = load_runtime_settings("configs/flux2-klein-native-mask.example.yaml", project_root)
    return resolved.settings.editor.local.edit_evidence_projection()


def test_recorded_flux_listener_projection_parses_only_in_projection_context(
    project_root: Path,
) -> None:
    """The recorded projection omits the operation policies and re-parses without inventing them."""

    projection = _flux_listener_projection(project_root)
    assert config_module.EDIT_EVIDENCE_EXCLUDED_POLICIES.isdisjoint(projection)
    # Fail-closed outside the evidence context: a FLUX listener must declare its policies.
    with pytest.raises(ValueError, match="images_generations explicitly"):
        LocalEditorSettings.model_validate(projection)
    parsed = LocalEditorSettings.model_validate(
        projection, context=config_module.EDIT_EVIDENCE_PROJECTION_CONTEXT
    )
    assert parsed.edit_evidence_projection() == projection
    assert parsed.images_generations is None and parsed.flux_global_edit is None


def test_recorded_flux_listener_projection_still_requires_every_other_setting(
    project_root: Path,
) -> None:
    projection = _flux_listener_projection(project_root)
    del projection["dtype"]
    with pytest.raises(ValueError, match="declare every setting explicitly"):
        LocalEditorSettings.model_validate(
            projection, context=config_module.EDIT_EVIDENCE_PROJECTION_CONTEXT
        )


_PROJECTION_POLICIES = ("images_generations", "flux_global_edit", "reference_generation")
_FLUX_POLICY_COUPLING = "managed FLUX requires explicit FLUX generation and global edit objects"


def _flux_listener_dumps(project_root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    local = load_runtime_settings(
        "configs/flux2-klein-native-mask.example.yaml", project_root
    ).settings.editor.local
    return local.edit_evidence_projection(), local.model_dump(mode="json")


def _validate_in_projection_context(payload: dict[str, Any]) -> LocalEditorSettings:
    return LocalEditorSettings.model_validate(
        payload, context=config_module.EDIT_EVIDENCE_PROJECTION_CONTEXT
    )


@pytest.mark.parametrize("present", ["images_generations", "flux_global_edit"])
def test_projection_context_refuses_one_present_flux_policy(
    project_root: Path, present: str
) -> None:
    projection, full = _flux_listener_dumps(project_root)
    with pytest.raises(ValueError, match=_FLUX_POLICY_COUPLING):
        _validate_in_projection_context({**projection, present: full[present]})


def test_projection_context_refuses_an_enabled_reference_generation_alone(
    project_root: Path,
) -> None:
    projection, full = _flux_listener_dumps(project_root)
    enabled = {**full["reference_generation"], "enabled": True}
    with pytest.raises(ValueError, match="reference generation requires an enabled generation"):
        _validate_in_projection_context({**projection, "reference_generation": enabled})


@settings(
    database=None,
    derandomize=True,
    deadline=None,
    max_examples=40,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(present=st.sets(st.sampled_from(_PROJECTION_POLICIES)))
def test_projection_context_outcome_follows_the_policy_coupling(
    project_root: Path, present: set[str]
) -> None:
    """Accepted exactly when generation and global edit are both absent or both present."""

    projection, full = _flux_listener_dumps(project_root)
    payload = {**projection, **{name: full[name] for name in present}}
    coupled = ("images_generations" in present) == ("flux_global_edit" in present)
    if not coupled:
        with pytest.raises(ValueError, match=_FLUX_POLICY_COUPLING):
            _validate_in_projection_context(payload)
        return
    parsed = _validate_in_projection_context(payload)
    for name in _PROJECTION_POLICIES:
        assert (getattr(parsed, name) is not None) == (name in present)
    if present == set(_PROJECTION_POLICIES):
        # With every policy recorded the context changes nothing: full validation agrees.
        assert parsed == LocalEditorSettings.model_validate(payload)


def test_requirement_planner_wire_revision_is_explicit_and_standalone() -> None:
    payload = _profile_payload("configs/dev.yaml")
    planner = payload["requirement_planner"]
    assert planner.pop("wire_revision") == "v15"
    with pytest.raises(ValueError, match="planner profile must declare every setting explicitly"):
        RuntimeSettings.model_validate(payload)
    planner["wire_revision"] = "v17"
    with pytest.raises(ValueError, match="wire_revision"):
        RuntimeSettings.model_validate(payload)
    planner["wire_revision"] = "v16"
    validated = RuntimeSettings.model_validate(payload)
    assert validated.requirement_planner is not None
    assert validated.requirement_planner.wire_revision == "v16"
    payload["merged_vlm"]["mode"] = "on"
    with pytest.raises(ValueError, match="planner_wire_revision_unsupported"):
        RuntimeSettings.model_validate(payload)


def test_all_tracked_yaml_profiles_with_mask_dilation_declare_scope() -> None:
    import yaml

    def collect_preservation_blocks(node: object) -> list[dict[str, object]]:
        found: list[dict[str, object]] = []
        if isinstance(node, dict):
            if "mask_dilation_px" in node:
                found.append(node)
            for child in node.values():
                found.extend(collect_preservation_blocks(child))
        elif isinstance(node, list):
            for child in node:
                found.extend(collect_preservation_blocks(child))
        return found

    from pathlib import Path as _Path

    saw_blocks = 0
    for path in tracked_configs(_Path(__file__).resolve().parents[2], "*.yaml"):
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        blocks = collect_preservation_blocks(loaded)
        for block in blocks:
            saw_blocks += 1
            assert block.get("mask_dilation_scope") == "all", f"{path} missing mask_dilation_scope"
    assert saw_blocks >= 12


@pytest.mark.parametrize("bad_scope", [None, "", "ALL", "remove", "none", True, 1])
def test_correction_preservation_refuses_invalid_mask_dilation_scope(bad_scope: object) -> None:
    payload = _profile_payload("configs/dev.yaml")
    payload["correction"]["preservation"]["sdxl-images-edit"]["mask_dilation_scope"] = bad_scope
    with pytest.raises(ValueError):
        RuntimeSettings.model_validate(payload)


def test_correction_preservation_mask_dilation_scope_override_and_refusals() -> None:
    from image_correction.config import runtime_settings_identity_payload
    from image_correction.correction_composition import preservation_strategy_from_settings

    baseline_payload = _profile_payload("configs/dev.yaml")
    sdxl_base = baseline_payload["correction"]["preservation"]["sdxl-images-edit"]
    assert sdxl_base["mask_dilation_scope"] == "all"
    sdxl_base["mask_dilation_px"] = 16
    sdxl_base["max_feather_pixel_passes"] = 1 << 40
    baseline_settings = RuntimeSettings.model_validate(baseline_payload)

    override_payload = _profile_payload("configs/dev.yaml")
    sdxl_override = override_payload["correction"]["preservation"]["sdxl-images-edit"]
    sdxl_override["mask_dilation_px"] = 16
    sdxl_override["max_feather_pixel_passes"] = 1 << 40
    sdxl_override["mask_dilation_scope"] = "remove_only"
    override_settings = RuntimeSettings.model_validate(override_payload)
    assert override_settings.correction is not None
    sdxl_cfg = override_settings.correction.preservation["sdxl-images-edit"]
    assert sdxl_cfg.mask_dilation_scope == "remove_only"
    strategy = preservation_strategy_from_settings(
        sdxl_cfg, max_final_bytes=1 << 20, max_image_pixels=1 << 20
    )
    assert strategy.mask_dilation_scope == "remove_only"
    assert strategy.mask_dilation_px == 16
    # "all" preserves pre-973 identity digest while "remove_only" shifts the config digest.
    identity_sdxl = runtime_settings_identity_payload(baseline_settings)["correction"][
        "preservation"
    ]["sdxl-images-edit"]
    assert "mask_dilation_scope" not in identity_sdxl
    assert runtime_settings_identity_payload(override_settings) != (
        runtime_settings_identity_payload(baseline_settings)
    )

    missing_payload = _profile_payload("configs/dev.yaml")
    missing_payload["correction"]["preservation"]["sdxl-images-edit"].pop("mask_dilation_scope")
    with pytest.raises(ValueError, match="mask_dilation_scope"):
        RuntimeSettings.model_validate(missing_payload)

    native_payload = _profile_payload("configs/dev.yaml")
    native_payload["correction"]["preservation"]["flux2-klein-images-edit"][
        "mask_dilation_scope"
    ] = "remove_only"
    with pytest.raises(ValueError, match="selective mask_dilation_scope"):
        RuntimeSettings.model_validate(native_payload)


def test_correction_preservation_mask_dilation_scope_operation_list_override_and_refusals() -> None:
    """Decision 1004: the scope may name the edit operation kinds that get dilation."""

    from image_correction.audit_plan import EditOperationKind
    from image_correction.config import runtime_settings_identity_payload
    from image_correction.correction_composition import preservation_strategy_from_settings

    def payload_with(scope: object, *, dilation: int = 16, feather: int = 12) -> dict[str, Any]:
        payload = _profile_payload("configs/dev.yaml")
        block = payload["correction"]["preservation"]["sdxl-images-edit"]
        block["mask_dilation_px"] = dilation
        block["inner_feather_px"] = feather
        block["max_feather_pixel_passes"] = 1 << 40
        block["mask_dilation_scope"] = scope
        return payload

    listed = RuntimeSettings.model_validate(payload_with(["remove", "replace", "attribute"]))
    assert listed.correction is not None
    block = listed.correction.preservation["sdxl-images-edit"]
    assert block.mask_dilation_scope == ("remove", "replace", "attribute")
    strategy = preservation_strategy_from_settings(
        block, max_final_bytes=1 << 20, max_image_pixels=1 << 20
    )
    assert strategy.mask_dilation_scope == (
        EditOperationKind.REMOVE,
        EditOperationKind.REPLACE,
        EditOperationKind.ATTRIBUTE,
    )
    identity = runtime_settings_identity_payload(listed)["correction"]["preservation"]
    assert identity["sdxl-images-edit"]["mask_dilation_scope"] == [
        "remove",
        "replace",
        "attribute",
    ]
    # A different operation list is a different profile identity; ``all`` stays omitted.
    other = RuntimeSettings.model_validate(payload_with(["remove"]))
    assert runtime_settings_identity_payload(other) != runtime_settings_identity_payload(listed)
    # The band may equal the ramp.
    RuntimeSettings.model_validate(payload_with(["replace"], dilation=12, feather=12))

    # Empty, duplicate, unknown, wrong-case, nested and count-removal entries are all refused.
    for bad in ([], ["remove", "remove"], ["remove", "paint"], ["REMOVE"], [["remove"]], ["count"]):
        with pytest.raises(ValueError, match="mask_dilation_scope"):
            RuntimeSettings.model_validate(payload_with(bad))
    with pytest.raises(ValueError, match="mask_dilation_px >= inner_feather_px"):
        RuntimeSettings.model_validate(payload_with(["replace"], dilation=8, feather=12))
    with pytest.raises(ValueError, match="mask_dilation_px >= inner_feather_px"):
        RuntimeSettings.model_validate(payload_with("remove_only", dilation=8, feather=12))
    # ``all`` keeps its identity and is exempt from the band rule.
    RuntimeSettings.model_validate(payload_with("all", dilation=8, feather=12))

    native_payload = _profile_payload("configs/dev.yaml")
    native_payload["correction"]["preservation"]["flux2-klein-images-edit"][
        "mask_dilation_scope"
    ] = ["remove"]
    with pytest.raises(ValueError, match="selective mask_dilation_scope"):
        RuntimeSettings.model_validate(native_payload)


def test_glossary_settings_requires_all_fields_has_no_upper_cap_and_accepts_overrides() -> None:
    expected_fields = {
        "path",
        "source_column",
        "target_column",
        "render_mode",
        "split_parenthetical_aliases",
        "diacritic_fold_min_words",
        "apply_to_concept_selection",
    }
    assert set(GlossarySettings.model_fields) == expected_fields
    for key in expected_fields:
        assert GlossarySettings.model_fields[key].is_required()
        incomplete = glossary_payload()
        del incomplete[key]
        with pytest.raises(ValueError):
            GlossarySettings.model_validate(incomplete)

    overridden = GlossarySettings.model_validate(
        glossary_payload(
            path="./data/custom-terms.csv",
            source_column="vi",
            target_column="en",
            render_mode="annotate",
            split_parenthetical_aliases=False,
            diacritic_fold_min_words=10_000,
            apply_to_concept_selection=False,
        )
    )
    assert overridden.path == "./data/custom-terms.csv"
    assert overridden.source_column == "vi"
    assert overridden.target_column == "en"
    assert overridden.render_mode == "annotate"
    assert overridden.split_parenthetical_aliases is False
    assert overridden.diacritic_fold_min_words == 10_000
    assert overridden.apply_to_concept_selection is False

    invalid_cases = [
        {"path": ""},
        {"source_column": "vi", "target_column": None},
        {"source_column": None, "target_column": "en"},
        {"source_column": "   ", "target_column": "en"},
        {"source_column": "same", "target_column": "same"},
        {"render_mode": "append"},
        {"split_parenthetical_aliases": "yes"},
        {"diacritic_fold_min_words": 0},
        {"diacritic_fold_min_words": True},
        {"diacritic_fold_min_words": 2.0},
        {"apply_to_concept_selection": "false"},
        {"unknown_key": True},
    ]
    for patch in invalid_cases:
        with pytest.raises(ValueError):
            GlossarySettings.model_validate(glossary_payload(**patch))


def test_load_runtime_settings_glossary_invariance_roundtrip_and_refusals(
    project_root: Path, project_tmp: Path
) -> None:
    baseline = load_runtime_settings("configs/dev.yaml", project_root)
    assert baseline.glossary is None
    assert "glossary" not in baseline.component_paths
    assert runtime_settings_profile_payload(baseline.settings)["glossary"] is None
    assert "glossary" not in runtime_settings_identity_payload(baseline.settings)

    # Omission of explicit ``glossary`` fails closed in both full and correction profiles.
    for source_yaml in ("configs/dev.yaml", "configs/services/correction.example.yaml"):
        missing_raw = yaml.safe_load((project_root / source_yaml).read_text(encoding="utf-8"))
        del missing_raw["glossary"]
        case_root = project_tmp / f"missing-glossary-{Path(source_yaml).stem}"
        (case_root / "configs").mkdir(parents=True)
        (case_root / "configs" / "profile.yaml").write_text(
            yaml.safe_dump(missing_raw), encoding="utf-8"
        )
        with pytest.raises(ConfigurationError, match="must declare glossary explicitly"):
            load_runtime_settings("configs/profile.yaml", case_root)

    # Non-default valid CSV inside project root compiles and resolves at load time.
    local_root = project_tmp / "valid-glossary-runtime"
    (local_root / "configs").mkdir(parents=True)
    (local_root / "data").mkdir(parents=True)
    csv_path = local_root / "data" / "terms.csv"
    csv_path.write_text('vi,en\n"nón lá",conical hat\n', encoding="utf-8")
    raw = yaml.safe_load((project_root / "configs/dev.yaml").read_text("utf-8"))
    raw["glossary"] = glossary_payload(
        path="./data/terms.csv",
        source_column="vi",
        target_column="en",
        render_mode="annotate",
        split_parenthetical_aliases=False,
        diacritic_fold_min_words=3,
        apply_to_concept_selection=False,
    )
    config_file = local_root / "configs" / "profile.yaml"
    config_file.write_text(yaml.safe_dump(raw), encoding="utf-8")
    resolved = load_runtime_settings("configs/profile.yaml", local_root)
    assert resolved.glossary is not None
    assert resolved.component_paths["glossary"] == csv_path.resolve()
    assert resolved.glossary.render("đội nón lá") == "đội nón lá (conical hat)"
    assert runtime_settings_identity_payload(resolved.settings)["glossary"] == raw["glossary"]
    assert runtime_settings_profile_payload(resolved.settings)["glossary"] == raw["glossary"]

    # Refusals: missing file, outside root, unapproved dirs, bad CSV, symlink escape.
    outside_csv = project_tmp / "outside.csv"
    outside_csv.write_text("nón lá,conical hat\n", encoding="utf-8")
    (local_root / ".secrets").mkdir(parents=True)
    (local_root / ".secrets" / "secret.csv").write_text("nón lá,conical hat\n", encoding="utf-8")
    (local_root / ".git").mkdir(parents=True)
    (local_root / ".git" / "HEAD").write_text("nón lá,conical hat\n", encoding="utf-8")
    for bad_glossary in (
        glossary_payload(path="./data/does-not-exist.csv"),
        glossary_payload(path="../outside.csv"),
        glossary_payload(path="./.secrets/secret.csv"),
        glossary_payload(path="./.git/HEAD"),
        glossary_payload(path="./data/terms.csv", source_column="missing", target_column="en"),
    ):
        bad_raw = dict(raw)
        bad_raw["glossary"] = bad_glossary
        config_file.write_text(yaml.safe_dump(bad_raw), encoding="utf-8")
        with pytest.raises(
            ConfigurationError, match="configuration did not pass validation"
        ) as raised:
            load_runtime_settings("configs/profile.yaml", local_root)
        assert raised.value.__cause__ is not None

    (local_root / "data" / "bad.csv").write_text("only_one_column\n", encoding="utf-8")
    bad_raw = dict(raw)
    bad_raw["glossary"] = glossary_payload(path="./data/bad.csv")
    config_file.write_text(yaml.safe_dump(bad_raw), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="configuration did not pass validation") as raised:
        load_runtime_settings("configs/profile.yaml", local_root)
    assert raised.value.__cause__ is not None

    symlink_path = local_root / "data" / "escape.csv"
    try:
        symlink_path.symlink_to(outside_csv)
    except OSError:
        pass
    else:
        esc_raw = dict(raw)
        esc_raw["glossary"] = glossary_payload(path="./data/escape.csv")
        config_file.write_text(yaml.safe_dump(esc_raw), encoding="utf-8")
        with pytest.raises(
            ConfigurationError, match="configuration did not pass validation"
        ) as raised:
            load_runtime_settings("configs/profile.yaml", local_root)
        assert raised.value.__cause__ is not None


def test_source_selector_scope_settings_are_required_validated_and_overridable(
    project_root: Path, project_tmp: Path
) -> None:
    """R3/N5: ROI selector scope tolerances require explicit valid profile values."""
    from image_correction.config import SupportPreviewSettings
    from image_correction.reviewed_authorizations import runtime_config_sha256

    for source_yaml in ("configs/dev.yaml", "configs/services/correction.example.yaml"):
        base_raw = yaml.safe_load((project_root / source_yaml).read_text(encoding="utf-8"))
        for key in (
            "source_selector_box_margin_fraction",
            "source_selector_min_mask_inside_fraction",
        ):
            missing_raw = copy.deepcopy(base_raw)
            del missing_raw["correction"]["support_preview"][key]
            case_root = project_tmp / f"missing-{Path(source_yaml).stem}-{key}"
            (case_root / "configs").mkdir(parents=True)
            (case_root / "configs" / "profile.yaml").write_text(
                yaml.safe_dump(missing_raw), encoding="utf-8"
            )
            with pytest.raises(ConfigurationError, match="configuration did not pass validation"):
                load_runtime_settings("configs/profile.yaml", case_root)

    base_resolved = load_runtime_settings("configs/dev.yaml", project_root)
    assert base_resolved.settings.correction is not None
    base_sp = base_resolved.settings.correction.support_preview
    assert isinstance(base_sp, SupportPreviewSettings)
    assert base_sp.source_selector_box_margin_fraction == 0.1
    assert base_sp.source_selector_min_mask_inside_fraction == 0.85

    local_root = project_tmp / "selector-scope-override"
    (local_root / "configs").mkdir(parents=True)
    # Reuse tracked dev tree relative artifacts by loading from a minimal copied dev profile.
    from tests.support.tracked_configs import copy_tracked_tree

    copy_tracked_tree(project_root, local_root)
    raw = yaml.safe_load((local_root / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    raw["correction"]["support_preview"]["source_selector_box_margin_fraction"] = 0.2
    raw["correction"]["support_preview"]["source_selector_min_mask_inside_fraction"] = 0.7
    override_file = local_root / "configs" / "override.yaml"
    override_file.write_text(yaml.safe_dump(raw), encoding="utf-8")
    overridden = load_runtime_settings("configs/override.yaml", local_root)
    assert overridden.settings.correction is not None
    sp = overridden.settings.correction.support_preview
    assert sp.source_selector_box_margin_fraction == 0.2
    assert sp.source_selector_min_mask_inside_fraction == 0.7
    assert (
        runtime_settings_identity_payload(overridden.settings)["correction"]["support_preview"][
            "source_selector_box_margin_fraction"
        ]
        == 0.2
    )
    assert (
        runtime_settings_profile_payload(overridden.settings)["correction"]["support_preview"][
            "source_selector_min_mask_inside_fraction"
        ]
        == 0.7
    )
    assert runtime_config_sha256(overridden) != runtime_config_sha256(base_resolved)

    for field, bad_values in (
        ("source_selector_box_margin_fraction", (-0.01, 1.01, float("nan"), True, None, "0.1")),
        (
            "source_selector_min_mask_inside_fraction",
            (0.0, -0.1, 1.01, float("nan"), True, None, "0.85"),
        ),
    ):
        for bad in bad_values:
            bad_raw = copy.deepcopy(raw)
            bad_raw["correction"]["support_preview"][field] = bad
            override_file.write_text(yaml.safe_dump(bad_raw), encoding="utf-8")
            with pytest.raises(ConfigurationError, match="configuration did not pass validation"):
                load_runtime_settings("configs/override.yaml", local_root)
