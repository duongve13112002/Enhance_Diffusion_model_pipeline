"""Validated Sprint 1 configuration without credential loading."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    ValidationInfo,
    field_validator,
    model_validator,
)

from .paths import ProjectPathError, ProjectPaths


MAX_CONFIG_BYTES = 262_144


class ConfigurationError(ValueError):
    """Raised when configuration cannot be loaded without changing its meaning."""


class FrozenConfigModel(BaseModel):
    """Base class for immutable configuration with strict unknown-field handling."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class PathSettings(FrozenConfigModel):
    project_root: Literal["."] = "."
    model_root: str = "./models"
    cache_root: str = "./.cache"
    temp_root: str = "./.tmp"
    wheelhouse_root: str = "./wheelhouse"
    build_root: str = "./build"
    output_root: str = "./runs"
    secret_root: str = "./.secrets"


class ModelSetupSettings(FrozenConfigModel):
    download_missing: StrictBool = False
    allow_network: StrictBool = False
    inference_local_only: StrictBool = True
    hf_token_file: str = "./.secrets/huggingface.token"

    @model_validator(mode="after")
    def download_requires_network_permission(self) -> "ModelSetupSettings":
        if self.download_missing and not self.allow_network:
            raise ValueError("download_missing requires allow_network")
        return self


class VisionSettings(FrozenConfigModel):
    provider: Literal["openai_compatible"] = "openai_compatible"
    base_url: str = "http://127.0.0.1:8080/v1"
    model_alias: str = "qwen35-2b"
    required_weight_format: Literal["gguf"] = "gguf"
    required_quantization_bits: Literal[2] = 2
    quantization_variant: str | None = None
    artifact_manifest_path: str | None = None
    gguf_model_path: str | None = None
    mmproj_path: str | None = None
    placement: Literal["cpu", "cuda"] = "cpu"
    thinking: Literal[False] = False
    structured_output: Literal["capability_checked"] = "capability_checked"

    @field_validator("required_quantization_bits", "thinking", mode="before")
    @classmethod
    def require_exact_invariants(cls, value: object, info: ValidationInfo) -> object:
        field_name = info.field_name
        expected: object = 2 if field_name == "required_quantization_bits" else False
        if type(value) is not type(expected) or value != expected:
            raise ValueError("vision safety invariant has the wrong exact type or value")
        return value


class SegmentationSettings(FrozenConfigModel):
    backend: Literal["transformers_sam3"] = "transformers_sam3"
    model_path: str | None = None
    local_files_only: Literal[True] = True
    device: Literal["cpu", "cuda"] = "cuda"
    dtype: Literal["float32", "float16", "bfloat16"] = "bfloat16"
    image_profile: str = "pretrained_default"
    instance_threshold: StrictFloat = Field(default=0.5, ge=0, le=1)
    mask_threshold: StrictFloat = Field(default=0.5, ge=0, le=1)
    reuse_vision_features: StrictBool = True
    worker_lifecycle: Literal["per_request"] = "per_request"

    @field_validator("local_files_only", mode="before")
    @classmethod
    def require_exact_local_only(cls, value: object) -> object:
        if value is not True:
            raise ValueError("local_files_only must be the boolean true")
        return value


class EditorSettings(FrozenConfigModel):
    provider: Literal["gemini", "local"] = "gemini"
    model: str = "gemini-3.1-flash-image"
    mask_mode: Literal["none", "visual_hint", "native_mask"] = "visual_hint"
    visual_mask_guide: StrictBool = True
    api_key_file: str = "./.secrets/gemini.api-key"


class RetrievalSettings(FrozenConfigModel):
    backend: Literal["local_semantic_index"] = "local_semantic_index"
    device: Literal["cpu", "cuda"] = "cpu"
    knowledge_path: str = "./data/knowledge.jsonl"
    embedding_model_path: str | None = None


class PolicySettings(FrozenConfigModel):
    allow_cloud: StrictBool = False
    allow_pose_change: StrictBool = False
    allow_layout_change: StrictBool = False
    allow_global_edit: StrictBool = False
    placement_approval: Literal["review_required", "approved"] = "review_required"
    preservation_mode: Literal["pixel_exact", "semantic"] = "pixel_exact"
    require_same_size: StrictBool = True
    reference_asset_paste: Literal[False] = False
    generated_region_reinsert: Literal[False] = False

    @field_validator("reference_asset_paste", "generated_region_reinsert", mode="before")
    @classmethod
    def require_exact_false(cls, value: object) -> object:
        if value is not False:
            raise ValueError("safety invariant must be the boolean false")
        return value


class ExecutionSettings(FrozenConfigModel):
    strategy: Literal["dynamic_queue"] = "dynamic_queue"
    gpu_ids: tuple[StrictInt, ...] = (0,)
    gpu_count: StrictInt = Field(default=1, ge=0)
    max_gpu_workers: StrictInt = Field(default=1, ge=0)
    max_concurrent_requests: StrictInt = Field(default=1, ge=1)
    max_edit_rounds: StrictInt = Field(default=1, ge=1)
    max_extra_vlm_calls: StrictInt = Field(default=1, ge=0)
    resource_residency: Literal["unload_when_idle"] = "unload_when_idle"
    idle_grace_seconds: Literal[0] = 0
    allow_warm_pool: Literal[False] = False
    save_artifacts: StrictBool = True

    @field_validator("idle_grace_seconds", "allow_warm_pool", mode="before")
    @classmethod
    def require_exact_disabled_residency(
        cls, value: object, info: ValidationInfo
    ) -> object:
        field_name = info.field_name
        expected: object = 0 if field_name == "idle_grace_seconds" else False
        if type(value) is not type(expected) or value != expected:
            raise ValueError("warm residency invariant has the wrong exact type or value")
        return value

    @model_validator(mode="after")
    def gpu_count_matches_ids(self) -> "ExecutionSettings":
        if len(set(self.gpu_ids)) != len(self.gpu_ids):
            raise ValueError("gpu_ids must be unique")
        if self.gpu_count != len(self.gpu_ids):
            raise ValueError("gpu_count must match gpu_ids")
        if self.max_gpu_workers > self.gpu_count:
            raise ValueError("max_gpu_workers cannot exceed gpu_count")
        return self


class RuntimeSettings(FrozenConfigModel):
    schema_version: Literal["0.5"] = "0.5"
    profile: str = Field(min_length=1, max_length=128)
    paths: PathSettings = PathSettings()
    model_setup: ModelSetupSettings = ModelSetupSettings()
    vision: VisionSettings = VisionSettings()
    segmentation: SegmentationSettings = SegmentationSettings()
    editor: EditorSettings = EditorSettings()
    retrieval: RetrievalSettings = RetrievalSettings()
    policy: PolicySettings = PolicySettings()
    execution: ExecutionSettings = ExecutionSettings()


@dataclass(frozen=True, slots=True)
class ResolvedRuntimeSettings:
    """Configuration plus normalized project-local paths, but never secret values."""

    settings: RuntimeSettings
    project_paths: ProjectPaths
    managed_paths: Mapping[str, Path]
    credential_paths: Mapping[str, Path]
    component_paths: Mapping[str, Path]


_MANAGED_PATHS: dict[str, tuple[str, frozenset[str]]] = {
    "model_root": ("model_root", frozenset({"models"})),
    "cache_root": ("cache_root", frozenset({".cache"})),
    "temp_root": ("temp_root", frozenset({".tmp"})),
    "wheelhouse_root": ("wheelhouse_root", frozenset({"wheelhouse"})),
    "build_root": ("build_root", frozenset({"build"})),
    "output_root": ("output_root", frozenset({"runs"})),
    "secret_root": ("secret_root", frozenset({".secrets"})),
}


def _resolve_direct_secret(project_paths: ProjectPaths, configured_path: str) -> Path:
    relative = Path(configured_path)
    if relative.is_absolute() or len(relative.parts) != 2 or relative.parts[0] != ".secrets":
        raise ConfigurationError("credential path must be a direct child of .secrets")
    return project_paths.resolve(relative, approved_directories={".secrets"})


def resolve_runtime_settings(
    settings: RuntimeSettings,
    project_root: str | Path,
) -> ResolvedRuntimeSettings:
    """Resolve every managed location against one explicit project root."""

    project_paths = ProjectPaths(Path(project_root))
    managed: dict[str, Path] = {}
    for result_name, (field_name, approved) in _MANAGED_PATHS.items():
        configured = getattr(settings.paths, field_name)
        managed[result_name] = project_paths.resolve(configured, approved_directories=approved)

    credentials = {
        "huggingface": _resolve_direct_secret(project_paths, settings.model_setup.hf_token_file),
        "gemini": _resolve_direct_secret(project_paths, settings.editor.api_key_file),
    }
    components = {
        "knowledge": project_paths.resolve(
            settings.retrieval.knowledge_path,
            approved_directories={"data"},
        )
    }
    optional_model_paths = {
        "vision_artifact_manifest": settings.vision.artifact_manifest_path,
        "vision_gguf": settings.vision.gguf_model_path,
        "vision_mmproj": settings.vision.mmproj_path,
        "segmentation_model": settings.segmentation.model_path,
        "embedding_model": settings.retrieval.embedding_model_path,
    }
    for name, configured in optional_model_paths.items():
        if configured is not None:
            components[name] = project_paths.resolve(
                configured,
                approved_directories={"models"},
            )
    return ResolvedRuntimeSettings(
        settings=settings,
        project_paths=project_paths,
        managed_paths=MappingProxyType(managed.copy()),
        credential_paths=MappingProxyType(credentials.copy()),
        component_paths=MappingProxyType(components.copy()),
    )


def load_runtime_settings(
    config_path: str | Path,
    project_root: str | Path,
) -> ResolvedRuntimeSettings:
    """Load one project-local YAML file without reading either configured credential."""

    try:
        project_paths = ProjectPaths(Path(project_root))
        resolved_config = project_paths.resolve(
            config_path,
            approved_directories={"configs"},
            require_exists=True,
        )
        with resolved_config.open("rb") as handle:
            encoded = handle.read(MAX_CONFIG_BYTES + 1)
        if len(encoded) > MAX_CONFIG_BYTES:
            raise ConfigurationError("configuration exceeds the size limit")
        raw = yaml.safe_load(encoded.decode("utf-8"))
    except (OSError, ProjectPathError, UnicodeError, yaml.YAMLError) as error:
        raise ConfigurationError("configuration could not be loaded") from error
    if not isinstance(raw, dict):
        raise ConfigurationError("configuration root must be a mapping")
    try:
        settings = RuntimeSettings.model_validate(raw)
        return resolve_runtime_settings(settings, project_paths.root)
    except (ValueError, TypeError) as error:
        raise ConfigurationError("configuration did not pass validation") from error
