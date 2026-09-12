"""Validated Sprint 1 configuration without credential loading."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal
from urllib.parse import urlsplit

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
MAX_QWEN_GPU_DEVICES = 16
WORKER_BATCH_ENVELOPE_OVERHEAD_BYTES = 1_024
WORKER_RESPONSE_ENVELOPE_OVERHEAD_BYTES = 1_024
WORKER_RESPONSE_BYTES_PER_QUERY = 512
WORKER_RESPONSE_BYTES_PER_REQUEST = 1_024
SAM3_REPOSITORY = "facebook/sam3"
SAM3_REVISION = "3c879f39826c281e95690f02c7821c4de09afae7"
SAM3_ARTIFACT_MANIFEST_PATH = (
    "./configs/artifacts/sam3-facebook-3c879f39826c281e95690f02c7821c4de09afae7.json"
)
SAM3_MODEL_SNAPSHOT_PATH = "./models/sam3/facebook-sam3-3c879f39826c281e95690f02c7821c4de09afae7"
SAM3_ARTIFACT_MANIFEST_SHA256 = "44bf04805d21af7f7517150c84711a6b69b7618880493c325b8c594850a2f06c"
SDXL_INPAINT_REPOSITORY = "diffusers/stable-diffusion-xl-1.0-inpainting-0.1"
SDXL_INPAINT_REVISION = "115134f363124c53c7d878647567d04daf26e41e"
SDXL_INPAINT_ARTIFACT_MANIFEST_PATH = (
    "./configs/artifacts/sdxl-inpaint-115134f363124c53c7d878647567d04daf26e41e.json"
)
SDXL_INPAINT_MODEL_SNAPSHOT_PATH = (
    "./models/editors/sdxl-inpaint-115134f363124c53c7d878647567d04daf26e41e"
)
SDXL_INPAINT_ARTIFACT_MANIFEST_SHA256 = (
    "ff6647acde1ccaaefda017302f50591adf75345d947e6f65470c3148af13508b"
)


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
    def download_requires_network_permission(self) -> ModelSetupSettings:
        if self.download_missing and not self.allow_network:
            raise ValueError("download_missing requires allow_network")
        return self


class VisionSettings(FrozenConfigModel):
    provider: Literal["openai_compatible"] = "openai_compatible"
    deployment_mode: Literal["managed_local", "external"] = "managed_local"
    base_url: str = "http://127.0.0.1:8080/v1"
    allow_remote_endpoint: StrictBool = False
    service_api_key_file: str | None = None
    model_alias: str = "qwen35-2b"
    required_weight_format: Literal["gguf"] = "gguf"
    required_quantization_bits: Literal[2] = 2
    quantization_variant: str | None = "UD-Q2_K_XL"
    artifact_repository: str | None = "unsloth/Qwen3.5-2B-GGUF"
    artifact_revision: str | None = "f6d5376be1edb4d416d56da11e5397a961aca8ae"
    gguf_filename: str | None = "Qwen3.5-2B-UD-Q2_K_XL.gguf"
    gguf_sha256: str | None = "dbcf28421dece9c86884f9da5a2291c8214be7920623f1fcb663ed8f58b38ccb"
    mmproj_filename: str | None = "mmproj-F16.gguf"
    mmproj_sha256: str | None = "7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7"
    artifact_manifest_path: str | None = "./models/qwen35-2b/.artifact-manifest.json"
    gguf_model_path: str | None = "./models/qwen35-2b/Qwen3.5-2B-UD-Q2_K_XL.gguf"
    mmproj_path: str | None = "./models/qwen35-2b/mmproj-F16.gguf"
    runtime_os: Literal["windows", "linux"] | None = "windows"
    runtime_architecture: Literal["x86_64", "aarch64"] | None = "x86_64"
    runtime_accelerator: Literal["cpu", "cuda", "rocm", "vulkan"] | None = "cuda"
    runtime_distribution: Literal["release_archive", "source_build"] | None = "release_archive"
    runtime_release: str | None = "b10883"
    runtime_revision: str | None = "91f6a6cf361385700bbe15981f0f39909df77498"
    runtime_artifact_manifest_path: str | None = (
        "./configs/artifacts/llama-b10883-windows-x86_64-cuda13.json"
    )
    runtime_executable_path: str | None = (
        "./models/llama.cpp/windows-x86_64-cuda-b10883/llama-server.exe"
    )
    placement: Literal["cpu", "cuda"] | None = "cuda"
    thinking: Literal[False] = False
    structured_output: Literal["capability_checked"] = "capability_checked"
    context_size: StrictInt = Field(default=16_384, ge=1_024, le=262_144)
    max_output_tokens: StrictInt = Field(default=4_096, ge=1, le=65_536)
    max_response_bytes: StrictInt = Field(default=1_048_576, ge=1, le=16_777_216)
    max_image_bytes: StrictInt = Field(default=16_777_216, ge=1, le=134_217_728)
    max_total_image_bytes: StrictInt = Field(default=67_108_864, ge=1, le=536_870_912)
    image_min_tokens: StrictInt = Field(default=1_024, ge=1, le=16_384)
    image_max_tokens: StrictInt = Field(default=1_024, ge=1, le=16_384)
    request_timeout_seconds: StrictFloat = Field(default=120.0, gt=0, le=3_600)
    startup_timeout_seconds: StrictFloat = Field(default=180.0, gt=0, le=600)
    shutdown_timeout_seconds: StrictFloat = Field(default=10.0, gt=0, le=600)
    transport_retries: Literal[0] = 0
    server_parallel_slots: StrictInt | None = Field(default=2, ge=2, le=16)
    server_gpu_layers: StrictInt | None = Field(default=99, ge=0, le=1_000)
    server_device: str | None = "CUDA0"
    server_strategy: Literal["replicated", "sharded"] | None = None
    server_gpu_devices: tuple[str, ...] | None = None
    server_split_mode: Literal["none", "layer", "row", "tensor"] | None = None
    server_tensor_split: tuple[StrictFloat, ...] | None = None
    server_main_gpu: StrictInt | None = Field(default=None, ge=0, le=255)
    server_failure_cooldown_seconds: StrictFloat | None = Field(default=1.0, gt=0, le=60)
    mmproj_offload: StrictBool | None = True

    @field_validator("required_quantization_bits", "thinking", mode="before")
    @classmethod
    def require_exact_invariants(cls, value: object, info: ValidationInfo) -> object:
        field_name = info.field_name
        expected: object = 2 if field_name == "required_quantization_bits" else False
        if type(value) is not type(expected) or value != expected:
            raise ValueError("vision safety invariant has the wrong exact type or value")
        return value

    @field_validator("transport_retries", mode="before")
    @classmethod
    def require_exact_runtime_invariants(cls, value: object, info: ValidationInfo) -> object:
        if type(value) is not int or value != 0:
            raise ValueError("vision runtime invariant has the wrong exact value")
        return value

    @model_validator(mode="after")
    def validate_deployment_and_artifacts(self) -> VisionSettings:
        from image_correction.qwen_client import validate_base_url

        validate_base_url(
            self.base_url,
            allow_remote_endpoint=self.allow_remote_endpoint,
        )
        if self.deployment_mode == "external":
            if not self.allow_remote_endpoint:
                raise ValueError("external vision deployment requires remote endpoint approval")
            if self.service_api_key_file is None:
                raise ValueError("external vision deployment requires a service credential file")
        elif self.allow_remote_endpoint or self.service_api_key_file is not None:
            raise ValueError("managed-local vision deployment cannot use remote credentials")
        artifact_values = (
            self.artifact_repository,
            self.artifact_revision,
            self.gguf_filename,
            self.gguf_sha256,
            self.mmproj_filename,
            self.mmproj_sha256,
            self.artifact_manifest_path,
            self.gguf_model_path,
            self.mmproj_path,
            self.runtime_release,
            self.runtime_revision,
            self.runtime_executable_path,
            self.runtime_os,
            self.runtime_architecture,
            self.runtime_accelerator,
            self.runtime_distribution,
            self.runtime_artifact_manifest_path,
        )
        if self.deployment_mode == "managed_local" and any(
            value is None for value in artifact_values
        ):
            raise ValueError("managed-local vision deployment requires pinned artifacts")
        if self.deployment_mode == "external" and any(
            value is not None for value in artifact_values
        ):
            raise ValueError("external vision deployment cannot claim local artifacts")
        local_server_values = (
            self.placement,
            self.server_parallel_slots,
            self.server_gpu_layers,
            self.mmproj_offload,
            self.server_failure_cooldown_seconds,
        )
        if self.deployment_mode == "managed_local" and any(
            value is None for value in local_server_values
        ):
            raise ValueError("managed-local vision deployment requires server settings")
        if self.deployment_mode == "external" and (
            any(value is not None for value in local_server_values)
            or self.server_device is not None
        ):
            raise ValueError("external vision deployment cannot configure server placement")
        if (
            self.deployment_mode == "managed_local"
            and self.placement == "cpu"
            and (
                self.server_gpu_layers != 0
                or self.server_device is not None
                or self.mmproj_offload is not False
            )
        ):
            raise ValueError("CPU vision placement cannot allocate GPU resources")
        if (
            self.deployment_mode == "managed_local"
            and self.placement == "cuda"
            and (
                self.server_gpu_layers == 0
                or (self.server_device is None and not self.server_gpu_devices)
            )
        ):
            raise ValueError("CUDA vision placement requires an explicit GPU device")
        strategy = self.server_strategy or "replicated"
        devices = self.server_gpu_devices or (
            (self.server_device,) if self.server_device is not None else ()
        )
        if self.deployment_mode == "external" and any(
            value is not None
            for value in (
                self.server_strategy,
                self.server_gpu_devices,
                self.server_split_mode,
                self.server_tensor_split,
                self.server_main_gpu,
                self.server_failure_cooldown_seconds,
            )
        ):
            raise ValueError("external vision deployment cannot claim local GPU topology")
        if self.deployment_mode == "managed_local":
            if (
                (not 0 < len(devices) <= MAX_QWEN_GPU_DEVICES and self.placement == "cuda")
                or len(devices) != len(set(devices))
                or any(
                    re.fullmatch(r"CUDA(?:0|[1-9][0-9]{0,2})", device) is None for device in devices
                )
            ):
                raise ValueError("Qwen GPU device topology is invalid")
            if self.placement == "cpu" and devices:
                raise ValueError("CPU vision placement cannot configure GPU devices")
            if self.placement == "cuda" and not devices:
                raise ValueError("CUDA vision placement requires GPU devices")
            if (
                self.server_gpu_devices is not None
                and self.server_device is not None
                and self.server_device != devices[0]
            ):
                raise ValueError("legacy Qwen server_device must match the first GPU device")
            if strategy == "replicated" and any(
                value is not None
                for value in (
                    self.server_split_mode,
                    self.server_tensor_split,
                    self.server_main_gpu,
                )
            ):
                raise ValueError("replicated Qwen servers cannot configure sharding flags")
            if strategy == "sharded":
                if len(devices) < 2 or self.server_split_mode in {None, "none"}:
                    raise ValueError("sharded Qwen requires multiple devices and split mode")
                if self.server_main_gpu is not None and self.server_split_mode != "row":
                    raise ValueError("Qwen main GPU is supported only for row split mode")
                if self.server_main_gpu is not None and self.server_main_gpu >= len(devices):
                    raise ValueError("Qwen main GPU index exceeds configured devices")
                if self.server_split_mode == "tensor":
                    weights = self.server_tensor_split
                    if (
                        weights is None
                        or len(weights) != len(devices)
                        or any(not math.isfinite(weight) or weight <= 0 for weight in weights)
                    ):
                        raise ValueError("tensor-split weights must match Qwen devices")
                elif self.server_tensor_split is not None:
                    raise ValueError("tensor-split weights require tensor split mode")
        for digest in (self.gguf_sha256, self.mmproj_sha256):
            if digest is not None and not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError("vision artifact sha256 is invalid")
        for revision in (self.artifact_revision, self.runtime_revision):
            if revision is not None and not re.fullmatch(r"[0-9a-f]{40}", revision):
                raise ValueError("vision artifact revision must be immutable")
        for filename in (self.gguf_filename, self.mmproj_filename):
            if filename is not None and Path(filename).name != filename:
                raise ValueError("vision artifact filename must not contain a path")
        if self.max_total_image_bytes < self.max_image_bytes:
            raise ValueError("total image budget cannot be smaller than one image budget")
        if self.image_min_tokens > self.image_max_tokens:
            raise ValueError("minimum image tokens cannot exceed the maximum")
        if self.runtime_accelerator == "rocm" and self.runtime_os != "linux":
            raise ValueError("ROCm vision runtime requires Linux")
        if self.deployment_mode == "managed_local":
            manifest = str(self.runtime_artifact_manifest_path).replace("\\", "/")
            if (
                self.runtime_distribution == "release_archive"
                and not manifest.startswith("configs/")
                and not manifest.startswith("./configs/")
            ):
                raise ValueError("release runtime manifest must be a project config")
            if (
                self.runtime_distribution == "source_build"
                and not manifest.startswith("models/")
                and not manifest.startswith("./models/")
            ):
                raise ValueError("source-build manifest must be stored with the runtime")
        return self


class SegmentationSettings(FrozenConfigModel):
    backend: Literal["transformers_sam3"] = "transformers_sam3"
    deployment_mode: Literal["managed_local", "external"] = "managed_local"
    base_url: str = "http://127.0.0.1:8090/v1"
    allow_remote_endpoint: StrictBool = False
    service_api_key_file: str | None = None
    artifact_repository: str | None = SAM3_REPOSITORY
    artifact_revision: str | None = SAM3_REVISION
    artifact_manifest_path: str | None = SAM3_ARTIFACT_MANIFEST_PATH
    model_snapshot_path: str | None = SAM3_MODEL_SNAPSHOT_PATH
    local_files_only: Literal[True] = True
    offline_only_startup: Literal[True] = True
    device: Literal["cpu", "cuda"] | None = "cuda"
    dtype: Literal["float32", "float16", "bfloat16"] | None = "bfloat16"
    attention_backend: Literal["sdpa", "eager"] | None = "sdpa"
    image_resolution: Literal[1008] | None = 1008
    instance_threshold: StrictFloat = Field(default=0.5, ge=0, le=1)
    mask_threshold: StrictFloat = Field(default=0.5, ge=0, le=1)
    reuse_vision_features: StrictBool = True
    max_queries_per_request: StrictInt = Field(default=16, ge=1, le=128)
    max_query_bytes: StrictInt = Field(default=4_096, ge=1, le=65_536)
    max_image_bytes: StrictInt = Field(default=16_777_216, ge=1, le=134_217_728)
    max_image_pixels: StrictInt = Field(default=16_777_216, ge=1, le=67_108_864)
    max_request_body_bytes: StrictInt = Field(default=33_554_432, ge=1, le=268_435_456)
    max_queue_depth: StrictInt = Field(default=32, ge=2, le=4_096)
    max_batch_size: StrictInt = Field(default=2, ge=2, le=32)
    max_concurrent_requests: StrictInt = Field(default=2, ge=2, le=128)
    batch_window_milliseconds: StrictInt = Field(default=10, ge=0, le=1_000)
    request_deadline_seconds: StrictFloat = Field(default=120.0, gt=0, le=3_600)
    gpu_ids: tuple[StrictInt, ...] | None = (0,)
    gpu_count: StrictInt | None = Field(default=1, ge=0)
    max_gpu_workers: StrictInt | None = Field(default=1, ge=0)
    worker_shutdown_seconds: StrictFloat | None = Field(default=2.0, gt=0, le=60)
    worker_kill_seconds: StrictFloat | None = Field(default=2.0, gt=0, le=60)
    worker_max_frame_bytes: StrictInt | None = Field(
        default=134_217_728,
        ge=1,
        le=536_870_912,
    )
    worker_max_response_bytes: StrictInt | None = Field(
        default=134_217_728,
        ge=1,
        le=536_870_912,
    )
    worker_cpu_threads: StrictInt | None = Field(default=1, ge=1, le=64)
    resource_residency: Literal["unload_when_idle"] = "unload_when_idle"
    idle_grace_seconds: Literal[0] = 0
    allow_warm_pool: Literal[False] = False

    @field_validator("local_files_only", "offline_only_startup", mode="before")
    @classmethod
    def require_exact_local_only(cls, value: object) -> object:
        if value is not True:
            raise ValueError("segmentation offline-only invariant must be the boolean true")
        return value

    @field_validator("idle_grace_seconds", "allow_warm_pool", mode="before")
    @classmethod
    def require_exact_unload_invariants(cls, value: object, info: ValidationInfo) -> object:
        expected: object = 0 if info.field_name == "idle_grace_seconds" else False
        if type(value) is not type(expected) or value != expected:
            raise ValueError("segmentation unload-when-idle invariant has the wrong value")
        return value

    @field_validator("worker_shutdown_seconds", "worker_kill_seconds", mode="before")
    @classmethod
    def require_finite_worker_timeouts(cls, value: object) -> object:
        if value is None:
            return value
        if isinstance(value, bool) or not isinstance(value, float) or not math.isfinite(value):
            raise ValueError("segmentation worker timeout must be a finite float")
        return value

    @model_validator(mode="after")
    def validate_deployment_and_limits(self) -> SegmentationSettings:
        from image_correction.qwen_client import validate_base_url

        validate_base_url(
            self.base_url,
            allow_remote_endpoint=self.allow_remote_endpoint,
        )
        if self.max_request_body_bytes < self.max_image_bytes:
            raise ValueError("segmentation request body budget cannot be smaller than image budget")
        if self.max_batch_size > self.max_concurrent_requests:
            raise ValueError("segmentation batch size cannot exceed concurrent request limit")
        if self.worker_max_frame_bytes is not None:
            required_frame_bytes = minimum_worker_frame_bytes(
                max_image_bytes=self.max_image_bytes,
                max_request_body_bytes=self.max_request_body_bytes,
                max_batch_size=self.max_batch_size,
            )
            if self.worker_max_frame_bytes < required_frame_bytes:
                raise ValueError(
                    "segmentation worker frame must cover one maximum micro-batch: "
                    "1024 + batch_size * (base64(max_image_bytes) + "
                    "max_request_body_bytes + 1024)"
                )
        if self.worker_max_response_bytes is not None:
            minimum_response_bytes = minimum_worker_response_bytes(
                max_queries_per_request=self.max_queries_per_request,
                max_batch_size=self.max_batch_size,
            )
            if self.worker_max_response_bytes < minimum_response_bytes:
                raise ValueError(
                    "segmentation worker response budget cannot represent every "
                    "resource_limited query outcome"
                )
            if (
                self.worker_max_frame_bytes is not None
                and self.worker_max_response_bytes > self.worker_max_frame_bytes
            ):
                raise ValueError("segmentation worker response budget exceeds its frame budget")
        local_artifacts = (
            self.artifact_repository,
            self.artifact_revision,
            self.artifact_manifest_path,
            self.model_snapshot_path,
        )
        local_execution = (
            self.device,
            self.dtype,
            self.attention_backend,
            self.image_resolution,
            self.gpu_ids,
            self.gpu_count,
            self.max_gpu_workers,
            self.worker_shutdown_seconds,
            self.worker_kill_seconds,
            self.worker_max_frame_bytes,
            self.worker_max_response_bytes,
            self.worker_cpu_threads,
        )
        if self.deployment_mode == "managed_local":
            if self.allow_remote_endpoint or self.service_api_key_file is not None:
                raise ValueError("managed-local segmentation cannot use remote credentials")
            if local_artifacts != (
                SAM3_REPOSITORY,
                SAM3_REVISION,
                SAM3_ARTIFACT_MANIFEST_PATH,
                SAM3_MODEL_SNAPSHOT_PATH,
            ):
                raise ValueError("managed-local segmentation requires the approved SAM3 snapshot")
            if any(value is None for value in local_execution):
                raise ValueError("managed-local segmentation requires local execution settings")
            if self.device == "cpu" and self.dtype != "float32":
                raise ValueError("CPU segmentation requires float32")
            if self.gpu_ids is None or self.gpu_count is None or self.max_gpu_workers is None:
                raise ValueError("managed-local segmentation GPU settings are incomplete")
            if len(set(self.gpu_ids)) != len(self.gpu_ids):
                raise ValueError("segmentation gpu_ids must be unique")
            if self.gpu_count != len(self.gpu_ids):
                raise ValueError("segmentation gpu_count must match gpu_ids")
            if self.device == "cuda" and self.max_gpu_workers != self.gpu_count:
                raise ValueError("CUDA segmentation requires one worker for every selected GPU")
            if self.max_gpu_workers > self.max_concurrent_requests:
                raise ValueError("segmentation concurrency must admit every selected GPU worker")
            if self.device == "cuda" and (self.gpu_count == 0 or self.max_gpu_workers == 0):
                raise ValueError("CUDA segmentation requires at least one GPU worker")
            if self.device == "cpu" and (
                self.gpu_count != 0 or self.max_gpu_workers != 0 or self.gpu_ids != ()
            ):
                raise ValueError("CPU segmentation cannot allocate GPU workers")
        else:
            if not self.allow_remote_endpoint:
                raise ValueError("external segmentation requires remote endpoint approval")
            if self.service_api_key_file is None:
                raise ValueError("external segmentation requires a service credential file")
            if any(value is not None for value in local_artifacts):
                raise ValueError("external segmentation cannot claim local artifacts")
            if any(value is not None for value in local_execution):
                raise ValueError("external segmentation cannot claim local execution settings")
        return self


def minimum_worker_frame_bytes(
    *,
    max_image_bytes: int,
    max_request_body_bytes: int,
    max_batch_size: int,
) -> int:
    """Return a conservative frame bound for JSON/base64 worker micro-batches."""

    base64_image_bytes = 4 * ((max_image_bytes + 2) // 3)
    per_request_bytes = (
        base64_image_bytes + max_request_body_bytes + WORKER_BATCH_ENVELOPE_OVERHEAD_BYTES
    )
    return WORKER_BATCH_ENVELOPE_OVERHEAD_BYTES + max_batch_size * per_request_bytes


def minimum_worker_response_bytes(
    *,
    max_queries_per_request: int,
    max_batch_size: int,
) -> int:
    """Reserve compact explicit outcomes for every query in one worker result frame."""

    return WORKER_RESPONSE_ENVELOPE_OVERHEAD_BYTES + max_batch_size * (
        WORKER_RESPONSE_BYTES_PER_REQUEST
        + max_queries_per_request * WORKER_RESPONSE_BYTES_PER_QUERY
    )


class GeminiEditorSettings(FrozenConfigModel):
    enabled: StrictBool = True
    model: Literal["gemini-3.1-flash-lite-image"] = "gemini-3.1-flash-lite-image"
    api_key_file: str = "./.secrets/gemini.api-key"
    mask_mode: Literal["visual_hint"] = "visual_hint"
    output_resolution: Literal[1024] = 1024
    thinking_level: Literal["minimal", "high"] = "minimal"
    max_calls_per_run: StrictInt = Field(default=6, ge=1, le=6)
    max_concurrent_requests: StrictInt = Field(default=2, ge=2, le=6)
    max_image_bytes: StrictInt = Field(default=16_777_216, ge=1, le=134_217_728)
    max_total_image_bytes: StrictInt = Field(default=67_108_864, ge=1, le=268_435_456)
    max_output_bytes: StrictInt = Field(default=16_777_216, ge=1, le=67_108_864)
    request_timeout_seconds: StrictFloat = Field(default=180.0, gt=0, le=600)
    transport_retries: Literal[0] = 0

    @field_validator("transport_retries", mode="before")
    @classmethod
    def require_zero_retries(cls, value: object) -> object:
        if type(value) is not int or value != 0:
            raise ValueError("Gemini editing does not permit automatic retries")
        return value

    @model_validator(mode="after")
    def validate_image_budgets(self) -> GeminiEditorSettings:
        if self.max_total_image_bytes < self.max_image_bytes:
            raise ValueError("Gemini total image budget cannot be smaller than one image")
        return self


class LocalEditorSettings(FrozenConfigModel):
    backend: Literal["sdxl_inpaint"] = "sdxl_inpaint"
    deployment_mode: Literal["managed_local", "external"] = "managed_local"
    base_url: str = "http://127.0.0.1:8100/v1"
    allow_remote_endpoint: StrictBool = False
    service_api_key_file: str | None = None
    artifact_repository: str | None = SDXL_INPAINT_REPOSITORY
    artifact_revision: str | None = SDXL_INPAINT_REVISION
    artifact_manifest_path: str | None = SDXL_INPAINT_ARTIFACT_MANIFEST_PATH
    model_snapshot_path: str | None = SDXL_INPAINT_MODEL_SNAPSHOT_PATH
    local_files_only: Literal[True] = True
    offline_only_startup: Literal[True] = True
    mask_mode: Literal["native_mask"] = "native_mask"
    mask_white_means_edit: Literal[True] = True
    device: Literal["cpu", "cuda"] | None = "cuda"
    dtype: Literal["float32", "float16", "bfloat16"] | None = "float16"
    source_min_side: StrictInt | None = Field(default=64, ge=8, le=8_192)
    source_max_side: StrictInt | None = Field(default=1_536, ge=8, le=8_192)
    source_max_pixels: StrictInt | None = Field(default=1_572_864, ge=64, le=67_108_864)
    source_size_multiple: StrictInt | None = Field(default=8, ge=1, le=128)
    inference_steps: StrictInt = Field(default=20, ge=1, le=100)
    guidance_scale: StrictFloat = Field(default=8.0, ge=0, le=30)
    strength: StrictFloat = Field(default=0.99, gt=0, lt=1)
    enable_model_cpu_offload: StrictBool | None = True
    enable_vae_tiling: StrictBool | None = True
    enable_vae_slicing: StrictBool | None = True
    max_image_bytes: StrictInt = Field(default=16_777_216, ge=1, le=134_217_728)
    max_image_pixels: StrictInt = Field(default=16_777_216, ge=1, le=67_108_864)
    max_request_body_bytes: StrictInt = Field(default=67_108_864, ge=1, le=268_435_456)
    max_output_bytes: StrictInt = Field(default=16_777_216, ge=1, le=67_108_864)
    max_queue_depth: StrictInt = Field(default=16, ge=2, le=1_024)
    max_batch_size: StrictInt = Field(default=2, ge=2, le=8)
    max_concurrent_requests: StrictInt = Field(default=2, ge=2, le=32)
    batch_window_milliseconds: StrictInt = Field(default=10, ge=0, le=1_000)
    request_deadline_seconds: StrictFloat = Field(default=300.0, gt=0, le=3_600)
    gpu_ids: tuple[StrictInt, ...] | None = (0,)
    gpu_count: StrictInt | None = Field(default=1, ge=0)
    max_gpu_workers: StrictInt | None = Field(default=1, ge=0)
    worker_shutdown_seconds: StrictFloat | None = Field(default=5.0, gt=0, le=60)
    worker_kill_seconds: StrictFloat | None = Field(default=5.0, gt=0, le=60)
    worker_max_frame_bytes: StrictInt | None = Field(default=134_217_728, ge=1, le=536_870_912)
    worker_cpu_threads: StrictInt | None = Field(default=2, ge=1, le=64)
    resource_residency: Literal["unload_when_idle"] = "unload_when_idle"
    idle_grace_seconds: Literal[0] = 0
    allow_warm_pool: Literal[False] = False

    @field_validator(
        "local_files_only",
        "offline_only_startup",
        "mask_white_means_edit",
        mode="before",
    )
    @classmethod
    def require_true_invariants(cls, value: object) -> object:
        if value is not True:
            raise ValueError("local editor invariant must be the boolean true")
        return value

    @field_validator("idle_grace_seconds", "allow_warm_pool", mode="before")
    @classmethod
    def require_unload_invariants(cls, value: object, info: ValidationInfo) -> object:
        expected: object = 0 if info.field_name == "idle_grace_seconds" else False
        if type(value) is not type(expected) or value != expected:
            raise ValueError("local editor warm residency is forbidden")
        return value

    @model_validator(mode="after")
    def validate_deployment_and_limits(self) -> LocalEditorSettings:
        from image_correction.qwen_client import validate_base_url

        validate_base_url(self.base_url, allow_remote_endpoint=self.allow_remote_endpoint)
        if self.max_request_body_bytes < self.max_image_bytes:
            raise ValueError("editor request budget cannot be smaller than one image")
        if self.max_batch_size > self.max_concurrent_requests:
            raise ValueError("editor batch size cannot exceed concurrency")
        local_artifacts = (
            self.artifact_repository,
            self.artifact_revision,
            self.artifact_manifest_path,
            self.model_snapshot_path,
        )
        local_execution = (
            self.device,
            self.dtype,
            self.source_min_side,
            self.source_max_side,
            self.source_max_pixels,
            self.source_size_multiple,
            self.enable_model_cpu_offload,
            self.enable_vae_tiling,
            self.enable_vae_slicing,
            self.gpu_ids,
            self.gpu_count,
            self.max_gpu_workers,
            self.worker_shutdown_seconds,
            self.worker_kill_seconds,
            self.worker_max_frame_bytes,
            self.worker_cpu_threads,
        )
        if self.deployment_mode == "managed_local":
            if self.allow_remote_endpoint or self.service_api_key_file is not None:
                raise ValueError("managed local editor cannot use remote credentials")
            if local_artifacts != (
                SDXL_INPAINT_REPOSITORY,
                SDXL_INPAINT_REVISION,
                SDXL_INPAINT_ARTIFACT_MANIFEST_PATH,
                SDXL_INPAINT_MODEL_SNAPSHOT_PATH,
            ):
                raise ValueError("managed local editor requires the approved SDXL snapshot")
            if any(value is None for value in local_execution):
                raise ValueError("managed local editor requires local execution settings")
            assert self.gpu_ids is not None
            assert self.gpu_count is not None
            assert self.max_gpu_workers is not None
            assert self.source_min_side is not None
            assert self.source_max_side is not None
            assert self.source_max_pixels is not None
            assert self.source_size_multiple is not None
            smallest_valid_side = (
                (self.source_min_side + self.source_size_multiple - 1)
                // self.source_size_multiple
                * self.source_size_multiple
            )
            if (
                self.source_min_side > self.source_max_side
                or smallest_valid_side > self.source_max_side
                or self.source_max_pixels < smallest_valid_side**2
                or self.source_max_pixels > self.max_image_pixels
            ):
                raise ValueError("editor source-canvas bounds are contradictory")
            assert self.worker_max_frame_bytes is not None
            from image_correction.editor_worker_protocol import minimum_result_frame_bytes

            if self.worker_max_frame_bytes < minimum_result_frame_bytes(
                max_output_bytes=self.max_output_bytes,
                max_batch_size=self.max_batch_size,
            ):
                raise ValueError("editor worker frame cannot contain a maximum result batch")
            if len(set(self.gpu_ids)) != len(self.gpu_ids):
                raise ValueError("editor gpu_ids must be unique")
            if self.gpu_count != len(self.gpu_ids):
                raise ValueError("editor gpu_count must match gpu_ids")
            if self.device == "cuda" and self.max_gpu_workers != self.gpu_count:
                raise ValueError("CUDA editor requires one worker for every selected GPU")
            if self.max_gpu_workers > self.max_concurrent_requests:
                raise ValueError("editor concurrency must admit every selected GPU worker")
            if self.device == "cuda" and (self.gpu_count == 0 or self.max_gpu_workers == 0):
                raise ValueError("CUDA editor requires a GPU worker")
            if self.device == "cpu" and (
                self.dtype != "float32"
                or self.gpu_ids != ()
                or self.gpu_count != 0
                or self.max_gpu_workers != 0
                or self.enable_model_cpu_offload
            ):
                raise ValueError("CPU editor cannot allocate GPU resources")
        else:
            if not self.allow_remote_endpoint or self.service_api_key_file is None:
                raise ValueError("external editor requires HTTPS approval and credential")
            if any(value is not None for value in (*local_artifacts, *local_execution)):
                raise ValueError("external editor cannot claim local artifacts or execution")
        if self.artifact_revision is not None and not re.fullmatch(
            r"[0-9a-f]{40}", self.artifact_revision
        ):
            raise ValueError("editor artifact revision must be immutable")
        return self


class EditorSettings(FrozenConfigModel):
    default_provider: Literal["local"] = "local"
    gemini: GeminiEditorSettings = GeminiEditorSettings()
    local: LocalEditorSettings = LocalEditorSettings()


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
    placement_approval: Literal["review_required", "approved_scope"] = "review_required"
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
    def require_exact_disabled_residency(cls, value: object, info: ValidationInfo) -> object:
        field_name = info.field_name
        expected: object = 0 if field_name == "idle_grace_seconds" else False
        if type(value) is not type(expected) or value != expected:
            raise ValueError("warm residency invariant has the wrong exact type or value")
        return value

    @model_validator(mode="after")
    def gpu_count_matches_ids(self) -> ExecutionSettings:
        if len(set(self.gpu_ids)) != len(self.gpu_ids):
            raise ValueError("gpu_ids must be unique")
        if self.gpu_count != len(self.gpu_ids):
            raise ValueError("gpu_count must match gpu_ids")
        if self.max_gpu_workers != self.gpu_count:
            raise ValueError("execution requires one worker budget for every selected GPU")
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

    @model_validator(mode="after")
    def validate_managed_qwen_topology(self) -> RuntimeSettings:
        vision = self.vision
        if vision.deployment_mode != "managed_local":
            return self
        devices = vision.server_gpu_devices or (
            (vision.server_device,) if vision.server_device is not None else ()
        )
        if vision.placement == "cuda":
            device_ids = tuple(int(device.removeprefix("CUDA")) for device in devices)
            if device_ids != self.execution.gpu_ids:
                raise ValueError("managed Qwen devices must match execution GPU IDs")
        parsed = urlsplit(vision.base_url)
        assert parsed.port is not None
        replica_count = (
            max(1, len(devices)) if (vision.server_strategy or "replicated") == "replicated" else 1
        )
        last_port = parsed.port + replica_count - 1
        if last_port > 65_535:
            raise ValueError("Qwen replica port range exceeds the loopback port limit")
        occupied_ports: set[int] = set()
        for deployment_mode, base_url in (
            (self.segmentation.deployment_mode, self.segmentation.base_url),
            (self.editor.local.deployment_mode, self.editor.local.base_url),
        ):
            other = urlsplit(base_url)
            if (
                deployment_mode == "managed_local"
                and other.hostname == "127.0.0.1"
                and other.port is not None
            ):
                occupied_ports.add(other.port)
        if any(port in occupied_ports for port in range(parsed.port, last_port + 1)):
            raise ValueError("Qwen replica port range collides with another managed service")
        return self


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
        "gemini": _resolve_direct_secret(project_paths, settings.editor.gemini.api_key_file),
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
        "segmentation_snapshot": settings.segmentation.model_snapshot_path,
        "embedding_model": settings.retrieval.embedding_model_path,
        "editor_snapshot": settings.editor.local.model_snapshot_path,
    }
    for name, configured in optional_model_paths.items():
        if configured is not None:
            components[name] = project_paths.resolve(
                configured,
                approved_directories={"models"},
            )
    if settings.vision.runtime_executable_path is not None:
        components["vision_runtime_executable"] = project_paths.resolve(
            settings.vision.runtime_executable_path,
            approved_directories={"build", "models"},
        )
    if settings.vision.runtime_artifact_manifest_path is not None:
        components["vision_runtime_manifest"] = project_paths.resolve(
            settings.vision.runtime_artifact_manifest_path,
            approved_directories={"configs", "models"},
        )
    if settings.segmentation.artifact_manifest_path is not None:
        components["segmentation_artifact_manifest"] = project_paths.resolve(
            settings.segmentation.artifact_manifest_path,
            approved_directories={"configs"},
        )
    if settings.editor.local.artifact_manifest_path is not None:
        components["editor_artifact_manifest"] = project_paths.resolve(
            settings.editor.local.artifact_manifest_path,
            approved_directories={"configs"},
        )
    if settings.vision.service_api_key_file is not None:
        credentials["qwen_service"] = _resolve_direct_secret(
            project_paths,
            settings.vision.service_api_key_file,
        )
    if settings.segmentation.service_api_key_file is not None:
        credentials["sam3_service"] = _resolve_direct_secret(
            project_paths,
            settings.segmentation.service_api_key_file,
        )
    if settings.editor.local.service_api_key_file is not None:
        credentials["editor_service"] = _resolve_direct_secret(
            project_paths,
            settings.editor.local.service_api_key_file,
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
