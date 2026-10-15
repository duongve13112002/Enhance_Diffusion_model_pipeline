"""DINO-owned configuration authority; no qualified shared module imports this file."""

from __future__ import annotations

import math
import re
from dataclasses import replace
from pathlib import Path, PurePosixPath

from pydantic import model_validator

from .config import (
    ConfigurationError,
    ResolvedRuntimeSettings,
    ServiceProfileKind,
    load_service_settings,
    validate_resource_lease,
)
from .config import (
    DinoSettings as DinoProfileShape,
)
from .dino_identity import approved_dino_identity
from .resource_settings import ResourceCapabilities, check_capabilities

# Capability tables (R-254): the allocator-fraction cap, the allocator-zero proof and one worker
# per device slot are what the backend implements; a profile may only pick inside them. A CPU
# block has no GPU memory to prove, so it takes the one value that claims no allocator proof.
DINO_CUDA_CAPABILITIES = ResourceCapabilities(
    caps=frozenset({"allocator_fraction"}),
    shares=frozenset({"time_shared"}),
    unloads=frozenset({"on_drain"}),
    release_proofs=frozenset({"allocator_zero"}),
)
DINO_CPU_CAPABILITIES = ResourceCapabilities(
    caps=frozenset({"none"}),
    shares=frozenset({"exclusive"}),
    unloads=frozenset({"on_drain"}),
    release_proofs=frozenset({"process_exit"}),
)


class DinoSettings(DinoProfileShape):
    """Complete service validation; the shared DTO alone is never service admission."""

    @model_validator(mode="after")
    def validate_contract(self) -> DinoSettings:
        identity = approved_dino_identity(self.family, self.model_variant)
        if (self.model, self.revision, self.dimensions, self.manifest_sha256) != (
            identity.repository,
            identity.revision,
            identity.dimensions,
            identity.manifest_sha256,
        ):
            raise ValueError("DINO approved artifact identity mismatch")
        if not self.allowed_image_media_types or len(set(self.allowed_image_media_types)) != len(
            self.allowed_image_media_types
        ):
            raise ValueError("DINO media types must be nonempty and unique")
        if self.rgb_mean != (0.485, 0.456, 0.406) or self.rgb_std != (0.229, 0.224, 0.225):
            raise ValueError("DINO normalization must match approved artifacts")
        resources = self.resources
        cpu = resources.device == "cpu"
        # Every device slot runs one worker: the lease is one OS lock per GPU and the allocator
        # baseline is per device, so a second worker on a slot would deadlock or fail it.
        if resources.workers_per_gpu != 1:
            raise ValueError("DINO runs exactly one worker per device slot (workers_per_gpu 1)")
        check_capabilities(resources, DINO_CPU_CAPABILITIES if cpu else DINO_CUDA_CAPABILITIES)
        if self.max_batch_size == 1 and self.worker_count < 2:
            raise ValueError("DINO max_batch_size=1 requires worker_count >= 2; worker_count=1")
        if cpu and (self.dtype != "float32" or self.allow_tf32):
            raise ValueError("DINO CPU requires fp32 and TF32 off")
        validate_resource_lease(
            resources,
            self.gpu_lease,
            deadline_seconds=self.request_timeout_seconds,
            label="DINO",
        )
        if self.attention_implementation not in {"eager", "sdpa"}:
            raise ValueError("DINO attempt 1 qualifies only eager/sdpa")
        if (self.fp16_evidence_path is not None) != (self.dtype == "float16") or (
            self.fp16_evidence_sha256 is not None
        ) != (self.dtype == "float16"):
            raise ValueError("DINO float16 requires recorded drift evidence")
        if (
            self.fp16_evidence_sha256 is not None
            and re.fullmatch(r"[0-9a-f]{64}", self.fp16_evidence_sha256) is None
        ):
            raise ValueError("DINO fp16 evidence digest is invalid")
        for name in (
            "request_timeout_seconds",
            "close_timeout_seconds",
            "batch_window_seconds",
            "resource_probe_timeout_seconds",
            "norm_epsilon",
        ):
            if not math.isfinite(getattr(self, name)):
                raise ValueError("DINO deadlines must be finite")
        if self.api.cleanup_timeout_seconds >= self.request_timeout_seconds:
            raise ValueError("DINO cleanup must fit inside the request deadline")
        # Decoded queue + simultaneous HTTP buffers must fit the explicit host budget.
        if self.admission_ram_bytes() > self.max_ram_bytes:
            raise ValueError("DINO RAM budget cannot cover configured admission bounds")
        patch_tokens = (
            (224 // identity.patch_size) ** 2
            if self.preprocessing_mode == "processor"
            else self.max_patch_tokens
        )
        activation_budget = (
            self.max_ram_bytes if cpu else min(resources.gpu_vram_budget_bytes.values())
        )
        if self.activation_bytes(self.max_batch_size, patch_tokens) > activation_budget:
            raise ValueError(
                "DINO max_batch_size x worst-case activation estimate exceeds the "
                "resources.ram_budget_bytes / resources.gpu_vram_budget_bytes budget"
            )
        for name, directory in (
            ("snapshot_path", "models/n4"),
            ("cache_path", ".cache"),
            ("temp_path", ".tmp"),
            ("fp16_evidence_path", "runs"),
        ):
            value = getattr(self, name)
            if value is None:
                continue
            parts = PurePosixPath(value.replace("\\", "/")).parts
            required = PurePosixPath(directory).parts
            if (
                parts[: len(required)] != required
                or len(parts) <= len(required)
                or ".." in parts
                or ":" in value
            ):
                raise ValueError(f"DINO {name} requires a project-local {directory} child")
        return self

    def activation_bytes(self, batch_size: int, patch_tokens: int) -> int:
        # Safety-bound estimate: fp32 eager attention matrix plus activation
        # scratch. Shared by validation and the pre-allocation batch guard;
        # framework/model residency and measured peak remain separate checks.
        identity = approved_dino_identity(self.family, self.model_variant)
        tokens = patch_tokens + 1 + identity.registers
        return batch_size * (
            tokens * tokens * identity.heads * 4 + tokens * identity.dimensions * 16
        )

    def admission_ram_bytes(self) -> int:
        # Decoders can hold another request before admission. Processor scratch
        # bounds uint8 input/stack and float32 conversion/normalization buffers.
        decoded_slots = (
            self.max_queue_depth + self.max_images_per_request * self.api.max_concurrent_requests
        )
        identity = approved_dino_identity(self.family, self.model_variant)
        processing_pixels = (
            max(self.max_image_pixels, 256 * 256)
            if self.preprocessing_mode == "processor"
            else min(self.max_image_pixels, self.max_patch_tokens * identity.patch_size**2)
        )
        return (
            decoded_slots * self.max_image_pixels * 3
            + 10 * self.max_batch_size * self.worker_count * processing_pixels * 3
            + self.api.max_concurrent_requests
            * (2 * self.api.max_request_bytes + self.api.max_response_bytes)
        )


def load_dino_service_settings(
    config_path: str | Path, project_root: str | Path, kind: ServiceProfileKind = "dino"
) -> ResolvedRuntimeSettings:
    """Preserve shared path/security checks, then admit every DINO semantic field."""
    if kind != "dino":
        raise ConfigurationError("DINO loader requires the dino service kind")
    resolved = load_service_settings(config_path, project_root, kind)
    raw = resolved.settings.dino
    if raw is None:
        raise ConfigurationError("DINO service profile requires a dino block")
    try:
        validated = DinoSettings.model_validate(raw.model_dump(mode="python"))
    except ValueError as error:
        # Keep the rejecting rule in the chain, as the shared loader does.
        raise ConfigurationError("DINO service configuration did not pass validation") from error
    # model_copy performs no validation: only install the freshly validated subtype.
    settings = resolved.settings.model_copy(update={"dino": validated})
    return replace(resolved, settings=settings)


def require_dino_service_settings(resolved: ResolvedRuntimeSettings) -> DinoSettings:
    """Refuse a structural-only settings view at DINO composition entry points."""
    settings = resolved.settings.dino
    if not isinstance(settings, DinoSettings):
        raise ConfigurationError("DINO requires its validated service settings loader")
    return settings
