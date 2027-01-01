"""Explicit test-only configuration factories."""

import math
import shutil
import time
from collections.abc import Callable
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import yaml
from fastapi import FastAPI

from image_correction.change_kinds import grants_from_pairs, legacy_pairs
from image_correction.config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    FLUX2_KLEIN_REVISION,
    QWEN21_METADATA_MANIFEST_SHA256,
    QWEN21_REVISION,
    SAM3_ARTIFACT_MANIFEST_PATH,
    SAM3_MODEL_SNAPSHOT_PATH,
    SAM3_REPOSITORY,
    SAM3_REVISION,
    ExecutionSettings,
    GpuLeaseSettings,
    GpuSharingSettings,
    ManagedServiceApiSettings,
    QueueSettings,
    RuntimeSettings,
    ScalingSettings,
    SegmentationSettings,
    ServiceTlsSettings,
    SignalsSettings,
    VisionSettings,
)
from image_correction.correction_api import CorrectionApiLimits, create_correction_app
from image_correction.editor_client import EditorExternalClientConfig
from image_correction.editor_package_identity import (
    PACKAGE_IDENTITY_SCHEMA,
    EditorPackageIdentity,
    configured_package_identity,
)
from image_correction.editor_process import EditorProcessConfig
from image_correction.editor_safetensors import (
    SAFETENSORS_PROVIDER_ID,
    SAFETENSORS_RUNTIME_REVISION,
)
from image_correction.editor_service import EditorServiceConfig
from image_correction.flux2_editor import Flux2BackendConfig
from image_correction.gemini_editor import GeminiEditorSettings
from image_correction.gemini_flash_lite_planner import GeminiFlashLitePlannerSettings
from image_correction.image_transfer import ImageTransferSettings
from image_correction.llama_build import LlamaBuildConfig
from image_correction.local_editor import SdxlBackendConfig
from image_correction.model_artifacts import (
    APPROVED_QWEN_MODEL_ID,
    APPROVED_VLM_GGUF_IDENTITIES,
    ArtifactPlatform,
)
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import QwenClientConfig as RuntimeQwenClientConfig
from image_correction.qwen_service import QwenServerConfig
from image_correction.requirement_planner import RequirementPlannerService
from image_correction.resource_settings import ResourceSettings
from image_correction.sam3_client import Sam3ExternalClientConfig
from image_correction.vlm_evidence import EvidenceWriteFailurePolicy, VlmCompletionEvidenceSink
from image_correction.vlm_runtime import VlmRequestParameters

# Test-only: today's reviewed Gemini ids; source never pins a model (the profile's model_id does).
GEMINI_FLASH_LITE_IMAGE_MODEL = "gemini-3.1-flash-lite-image"
GEMINI_FLASH_LITE_PLANNER_MODEL = "gemini-3.1-flash-lite"


def verification_settings(scope: str = "model", **overrides: object) -> dict[str, object]:
    """Return an explicit test-owned ``verification`` block: the Qwen self-check."""

    block: dict[str, object] = {
        "provider_id": "local",
        "attesting_providers": ["local"],
        "model_id": APPROVED_QWEN_MODEL_ID,
        "protocol": "observation_first_v1",
        "timeout_seconds": 120.0,
        "independence_scope": scope,
        "max_response_bytes": 1048576,
        "max_prompt_bytes": 294912,
        "max_images": 66,
        "transport_error_retries": 1,
        # Test-owned b1fix values: the committed profiles carry the same off block.
        "output_failure_capture": {
            "enabled": False,
            "directory": "./runs/verifier-output-failures",
            "max_bytes": 262144,
        },
    }
    block.update(overrides)
    return block


def declared_vlm_identity(raw: dict[str, Any]) -> str | None:
    """The VLM id the loader binds for a raw runtime profile, else ``None``.

    The same order as ``RuntimeSettings.validate_verification_selection``: a ``vision.served_model``
    block pins the id first; otherwise the ``vlm.providers[*].model_id`` of the descriptors bound
    to the ``vision`` connection (which must agree on one id); with none bound the loader falls
    back to the wire alias ``vision.model_alias``. A profile without a ``vision`` block declares
    no VLM (``None``).
    """

    vision = raw.get("vision")
    if not vision:
        return None
    served = vision.get("served_model")
    if served:
        return str(served["served_model_id"])
    providers = (raw.get("vlm") or {}).get("providers") or {}
    bound = {
        str(descriptor["model_id"])
        for descriptor in providers.values()
        if descriptor.get("connection") == "vision"
    }
    if not bound:
        return str(vision["model_alias"])
    if len(bound) != 1:
        raise AssertionError(f"vision connection binds {sorted(bound)} VLM ids, expected one")
    return next(iter(bound))


def verification_identity_problem(raw: dict[str, Any]) -> str | None:
    """Why the profile's verification identity is not its own VLM identity, else ``None``.

    With no declared VLM the loader's own rule applies: an approved VLM id.
    """

    model_id = raw["verification"]["model_id"]
    declared = declared_vlm_identity(raw)
    if declared is None:
        if model_id in APPROVED_VLM_GGUF_IDENTITIES:
            return None
        return f"verification.model_id {model_id!r} is not an approved VLM id"
    if model_id != declared:
        return f"verification.model_id {model_id!r} is not the declared VLM {declared!r}"
    return None


def vlm_evidence_sink(
    output_directory: Path,
    *,
    persist_reasoning_text: bool = False,
    on_write_failure: EvidenceWriteFailurePolicy = "fail",
    retention_seconds: int = 604_800,
    max_records: int = 10_000,
    clock: Callable[[], float] = time.time,
) -> VlmCompletionEvidenceSink:
    """Return a test-owned sink with the tracked-profile evidence policy by default."""

    return VlmCompletionEvidenceSink(
        output_directory,
        persist_reasoning_text=persist_reasoning_text,
        on_write_failure=on_write_failure,
        retention_seconds=retention_seconds,
        max_records=max_records,
        clock=clock,
    )


def vlm_request_parameters(**overrides: object) -> VlmRequestParameters:
    """Return explicit test-owned request settings equal to the dev base stage."""

    values: dict[str, object] = {
        "thinking": False,
        "thinking_budget_tokens": None,
        "max_output_tokens": 8_192,
        "temperature": 0.0,
        "top_p": 0.95,
        "top_k": 40,
        "min_p": 0.05,
        "presence_penalty": 0.0,
        "frequency_penalty": 0.0,
        "repetition_penalty": 1.0,
        "seed": None,
        "stop": (),
    }
    values.update(overrides)
    return VlmRequestParameters(**values)  # type: ignore[arg-type]


class TestQwenClientConfig(RuntimeQwenClientConfig):
    """Use explicit test-owned sampler values with the production config type.

    Legacy ``sampling_*`` and ``max_output_tokens`` keyword arguments are translated
    into ``VlmRequestParameters`` so older transport tests keep their exact values.
    """

    def __init__(self, **kwargs: object) -> None:
        remote = kwargs.get("allow_remote_endpoint") is True
        # R-255: the production type has no defaults; these are the test-owned values.
        kwargs.setdefault("timeout_seconds", 60.0)
        kwargs.setdefault("max_response_bytes", 1_048_576)
        kwargs.setdefault("max_image_bytes", 16_777_216)
        kwargs.setdefault("max_total_image_bytes", 67_108_864)
        kwargs.setdefault(
            "image_transfer",
            ImageTransferSettings(
                max_transfer_bytes=16_777_216,
                max_edge_px=16_384,
                min_edge_px=512,
                max_aspect_error=0.01,
            ),
        )
        kwargs.setdefault("transport_retries", 0)
        kwargs.setdefault("allow_remote_endpoint", False)
        kwargs.setdefault("structured_output", "json_schema")
        kwargs.setdefault("runtime", "llama_cpp")
        kwargs.setdefault("stage_role", "base")
        if "request" not in kwargs:
            legacy = {
                "sampling_temperature": "temperature",
                "sampling_top_p": "top_p",
                "sampling_top_k": "top_k",
                "sampling_min_p": "min_p",
                "sampling_presence_penalty": "presence_penalty",
                "max_output_tokens": "max_output_tokens",
            }
            request_values: dict[str, object] = {
                "top_k": None if remote else 40,
                "min_p": None if remote else 0.05,
            }
            for old_name, new_name in legacy.items():
                if old_name in kwargs:
                    request_values[new_name] = kwargs.pop(old_name)
            kwargs["request"] = vlm_request_parameters(**request_values)
        super().__init__(**kwargs)  # type: ignore[arg-type]


_REFERENCE_FREE = {
    "reference_evaluation_enabled": False,
    "reference_hard_limit": 0,
    "reference_soft_limit": 0,
    "reference_overflow_mode": "strict",
    "max_total_reference_pixels": 1,
}


def _filled(kwargs: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    return {**defaults, **kwargs}


def make_sam3_external_client_config(**kwargs: Any) -> Sam3ExternalClientConfig:
    """Test-owned values for the settings the production types require (R-255)."""

    return Sam3ExternalClientConfig(
        **_filled(
            kwargs,
            {
                "timeout_seconds": 120.0,
                "max_image_bytes": 16_777_216,
                "max_image_pixels": 16_777_216,
                "max_request_body_bytes": 33_554_432,
                "max_response_bytes": 134_217_728,
            },
        )
    )


def make_correction_api_limits(**kwargs: Any) -> CorrectionApiLimits:
    return CorrectionApiLimits(
        **_filled(
            kwargs,
            {
                "max_metadata_bytes": 2 * 1024 * 1024,
                "max_image_bytes": 32 * 1024 * 1024,
                "max_total_body_bytes": 256 * 1024 * 1024,
                "max_image_pixels": 67_108_864,
                "max_parts": 68,
                "max_deadline_seconds": 3_600.0,
                "cleanup_timeout_seconds": 5.0,
            },
        )
    )


def make_correction_app(**kwargs: Any) -> FastAPI:
    kwargs.setdefault("limits", make_correction_api_limits())
    return create_correction_app(**kwargs)


def make_editor_external_client_config(**kwargs: Any) -> EditorExternalClientConfig:
    return EditorExternalClientConfig(
        **_filled(
            kwargs,
            {
                "edit_source_orientation": "preserve_bytes",
                "max_concurrent_requests": 2,
                "max_prompt_characters": 16_384,
                "reference_contract_version": "0.1",
                "reference_hard_limit": 0,
                "max_total_reference_pixels": 1,
            },
        )
    )


def make_editor_process_config(**kwargs: Any) -> EditorProcessConfig:
    return EditorProcessConfig(**_filled(kwargs, {"memory_poll_seconds": 0.2}))


def make_editor_service_config(**kwargs: Any) -> EditorServiceConfig:
    return EditorServiceConfig(
        **_filled(
            kwargs,
            {
                "edit_source_orientation": "preserve_bytes",
                "shutdown_timeout_seconds": 5.0,
                **_REFERENCE_FREE,
            },
        )
    )


def make_flux2_backend_config(**kwargs: Any) -> Flux2BackendConfig:
    return Flux2BackendConfig(
        **_filled(
            kwargs,
            {"max_prompt_characters": 16_384, "reference_size_policy": None, **_REFERENCE_FREE},
        )
    )


def make_sdxl_backend_config(**kwargs: Any) -> SdxlBackendConfig:
    # B3: a CUDA SDXL child needs its byte budget; test-owned 8 GB values (7 GiB, reserve 0).
    gpu_budget = {"vram_budget_bytes": 7 << 30, "vram_reserve_bytes": 0}
    defaults = {"max_prompt_characters": 16_384, "max_negative_prompt_characters": 1_024}
    if kwargs.get("device") == "cuda":
        defaults.update(gpu_budget)
    return SdxlBackendConfig(**_filled(kwargs, defaults))


def make_llama_build_config(platform: ArtifactPlatform, **kwargs: Any) -> LlamaBuildConfig:
    return LlamaBuildConfig(
        platform,
        **_filled(
            kwargs,
            {
                "allow_network": False,
                "parallel_jobs": 2,
                "timeout_seconds": 1_800.0,
                "cuda_architectures": (),
            },
        ),
    )


def make_qwen_server_config(**kwargs: Any) -> QwenServerConfig:
    return QwenServerConfig(
        **_filled(
            kwargs,
            {
                "host": "127.0.0.1",
                "port": 8080,
                "model_alias": APPROVED_QWEN_MODEL_ID,
                "context_size": 16_384,
                "parallel_slots": 2,
                "gpu_layers": 99,
                "device": "CUDA0",
                "image_min_tokens": 1_024,
                "image_max_tokens": 1_024,
                "startup_timeout_seconds": 120.0,
                "shutdown_timeout_seconds": 10.0,
                "poll_interval_seconds": 0.1,
                "probe_timeout_seconds": 2.0,
                "mmproj_offload": True,
            },
        )
    )


def make_gemini_editor_settings(**kwargs: Any) -> GeminiEditorSettings:
    defaults = {
        "max_input_image_bytes": 16_777_216,
        "max_total_input_bytes": 256 * 1024 * 1024,
        "max_input_pixels": 16_777_216,
    }
    limits = defaults | kwargs
    reference_bytes = min(14_680_064, limits["max_total_input_bytes"])
    return GeminiEditorSettings(
        **_filled(
            kwargs,
            {
                "reference_manifest_required": False,
                "model_id": GEMINI_FLASH_LITE_IMAGE_MODEL,
                "secret_path": ".secrets/gemini.api-key",
                "thinking_level": "minimal",
                "output_resolution": 1024,
                "timeout_seconds": 120.0,
                "max_concurrency": 2,
                "max_reference_images": 4,
                **defaults,
                "max_candidate_bytes": 64 * 1024 * 1024,
                "max_output_pixels": 4_194_304,
                "edit_source_orientation": "preserve_bytes",
                "reference_transfer": {
                    "max_edge_px": 2048,
                    "min_edge_px": 1,
                    "max_pixels": min(4_194_304, limits["max_input_pixels"]),
                    "max_transfer_bytes": min(limits["max_input_image_bytes"], reference_bytes),
                    "max_total_transfer_bytes": reference_bytes,
                    "max_original_bytes": 67_108_864,
                    "max_decode_pixels": 16_777_216,
                    "max_total_decode_pixels": 67_108_864,
                    "max_aspect_error": 0.02,
                },
                "max_safe_transport_attempts": 1,
                "trust_env": False,
            },
        )
    )


def make_gemini_planner_settings(**kwargs: Any) -> GeminiFlashLitePlannerSettings:
    return GeminiFlashLitePlannerSettings(
        **_filled(
            kwargs,
            {
                "model_id": GEMINI_FLASH_LITE_PLANNER_MODEL,
                "secret_path": ".secrets/gemini.api-key",
                "timeout_seconds": 120.0,
                "max_response_bytes": 1_048_576,
                "sampling_temperature": None,
                "image_transfer": {
                    "max_transfer_bytes": 4_194_304,
                    "max_edge_px": 1024,
                    "min_edge_px": 256,
                    "max_aspect_error": 0.01,
                },
                "trust_env": False,
            },
        )
    )


def make_requirement_planner_service[PlannerT: RequirementPlannerService](
    service_class: type[PlannerT] = RequirementPlannerService,  # type: ignore[assignment]
    /,
    **kwargs: Any,
) -> PlannerT:
    # Decision 1011: the service has one backend. A test that still spells "no fallback" passes;
    # one that names a second provider fails here, never silently ignored.
    if kwargs.get("fallback") is None:
        kwargs.pop("fallback", None)
    if kwargs.get("fallback_enabled", False) is False:
        kwargs.pop("fallback_enabled", None)
    if "qwen" in kwargs:
        # Tests that still name the primary ``qwen`` keep doing so; the service says ``primary``.
        kwargs = {("primary" if key == "qwen" else key): value for key, value in kwargs.items()}
    return service_class(
        **_filled(
            kwargs,
            {
                "local_attempts": 2,
                "max_concurrency": 2,
                "max_queue_size": 8,
                "timeout_seconds": 120.0,
                "cleanup_timeout_seconds": 25.0,
                "max_response_bytes": 1_048_576,
                # The fold's second key is off unless a test turns it on.
                "order_check_timeout_seconds": None,
                # T-LANG-MODEL-FIRST: the v7 protocol unless a test turns the fields on.
                "language_fields_mode": "off",
            },
        )
    )


# The reviewed transformer manifests the tracked profiles bind for each GGUF package.
_GGUF_TRANSFORMER_MANIFESTS = {
    "flux2_klein_native_mask": (
        "./configs/artifacts/"
        "flux2-klein-transformer-q4-k-m-0084d1df98e2e2137fe776d55170bc4792ec1d66.json"
    ),
    "qwen_image_2_1": (
        "./configs/artifacts/"
        "qwen-image-2.1-transformer-q4-k-m-9413f0d899d055df39504a93561ca4671d11e3b6.json"
    ),
}


@cache
def gguf_package_identity(backend: str) -> EditorPackageIdentity:
    """The approved GGUF package identity, recomputed from the tracked reviewed manifest."""

    root = Path(__file__).resolve().parents[1]
    local = SimpleNamespace(
        backend=backend,
        safetensors_package=None,
        transformer_artifact_manifest_path=_GGUF_TRANSFORMER_MANIFESTS[backend],
    )
    return configured_package_identity(ProjectPaths(root), local)


def copy_gguf_package_manifests(root: Path) -> None:
    """Copy the reviewed GGUF transformer manifests into a test-owned project root.

    The served and package-identity checks recompute a listener's identity from them
    (R2 P4a, D3); a temporary root otherwise lacks the tracked ``configs/artifacts``.
    """

    source = Path(__file__).resolve().parents[1]
    for relative in _GGUF_TRANSFORMER_MANIFESTS.values():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)


def safetensors_package_identity(backend: str) -> EditorPackageIdentity:
    """A synthetic materialized-snapshot identity with the adapter's real labels.

    Test-only digests: no reviewed safetensors package exists locally (D3 live is
    not_run), so tests use it as the configured package another layout must refuse.
    """

    flux = backend == "flux2_klein_native_mask"
    package_id = (
        "flux2-klein-4b-distilled-safetensors-snapshot-v1"
        if flux
        else "qwen-image-2.1-safetensors-snapshot-v1"
    )
    return EditorPackageIdentity(
        schema_version=PACKAGE_IDENTITY_SCHEMA,
        backend_id=backend,  # type: ignore[arg-type]
        package_id=package_id,
        layout="complete_diffusers_snapshot",
        weight_format="safetensors",
        quantization_profile="bfloat16",
        source_key_convention="diffusers",
        manifest_sha256s=("a" * 64,),
        transformer_digest="b" * 64,
        provider_id=SAFETENSORS_PROVIDER_ID,
        model_id=package_id,
        model_revision=FLUX2_KLEIN_REVISION if flux else QWEN21_REVISION,
        runtime_revision=SAFETENSORS_RUNTIME_REVISION,
    )


def generation_dino_client_payload(**overrides: object) -> dict[str, object]:
    """Return an explicit test-owned DINO identity client block (a dummy key path)."""

    block: dict[str, object] = {
        "endpoints": [{"url": "http://127.0.0.1:8095"}],
        "dispatch": endpoint_dispatch_payload(idempotent=True, max_endpoint_attempts=2),
        "allow_remote_endpoint": False,
        "api_key_file": ".secrets/dino-identity-test.key",
        "tls_ca_bundle_file": None,
        "model": "dino-test-model",
        "connect_timeout_seconds": 2.0,
        "read_timeout_seconds": 10.0,
        "total_deadline_seconds": 30.0,
        "retry_backoff_seconds": 0.5,
        "max_response_bytes": 1_048_576,
    }
    # Test shorthand for the two moved keys: ``base_url`` names the one endpoint and
    # ``max_attempts`` the dispatch total; every other override is a section key as written.
    if "base_url" in overrides:
        block["endpoints"] = [{"url": overrides.pop("base_url")}]
    if "max_attempts" in overrides:
        block["dispatch"] = endpoint_dispatch_payload(
            idempotent=True, max_endpoint_attempts=overrides.pop("max_attempts")
        )
    block.update(overrides)
    return block


def text_reader_payload(reader_id: str = "surya", **overrides: object) -> dict[str, object]:
    """Return an explicit test-owned ``text_verification.readers`` entry (a dummy key path).

    Same shorthand as ``generation_dino_client_payload``; the port and key file follow the reader.
    """

    ports = {"surya": 8095, "paddleocr_vl": 8096}
    values: dict[str, object] = {
        "base_url": f"http://127.0.0.1:{ports.get(reader_id, 8097)}",
        "api_key_file": f".secrets/ocr-{reader_id}-test.key",
        "model": f"{reader_id}-test-model",
        **overrides,
    }
    return {**generation_dino_client_payload(**values), "reader_id": reader_id}


def text_verification_payload(**overrides: object) -> dict[str, object]:
    """Return an explicit two-reader ``text_verification`` block with a quorum of two."""

    block: dict[str, object] = {
        "default_mode": "lenient",
        "min_agreeing_readers": 2,
        "readers": [text_reader_payload("surya"), text_reader_payload("paddleocr_vl")],
        "max_expected_texts": 8,
        "max_expected_text_characters": 200,
    }
    block.update(overrides)
    return block


def endpoint_dispatch_payload(**overrides: object) -> dict[str, object]:
    """Return an explicit single-endpoint ``dispatch`` block (``readings: none``, no polling)."""

    block: dict[str, object] = {
        "policy": "least_loaded",
        "readings": "none",
        "idempotent": False,
        "capacity_poll_seconds": 5.0,
        "capacity_ttl_seconds": 15.0,
        "cooldown_seconds": 10.0,
        "max_endpoint_attempts": 1,
    }
    block.update(overrides)
    return block


def generation_identity_judge_payload(**overrides: object) -> dict[str, object]:
    """Return the explicit ``acceptance.identity_judge`` block of the tracked profiles (local)."""

    block: dict[str, object] = {
        "provider_id": "local",
        "model_id": None,
        "vlm_stage": "audit",
        "max_calls_per_job": None,
        "timeout_seconds": 300,
    }
    block.update(overrides)
    return block


def generation_candidate_leak_check_payload(**overrides: object) -> dict[str, object]:
    """Return the explicit off ``acceptance.candidate_leak_check`` block of tracked profiles."""

    block: dict[str, object] = {
        "mode": "off",
        "min_span_bytes": None,
        "check_reference_image_text": False,
        "check_reference_descriptions": False,
        "watermark_check": "off",
        "timeout_seconds": None,
    }
    block.update(overrides)
    return block


def generation_acceptance_payload(**overrides: object) -> dict[str, object]:
    """Return the explicit ``generation_pipeline.acceptance`` block of the tracked profiles."""

    block: dict[str, object] = {
        "identity_metric": "report",
        "predicate_negatives": "legacy",
        "selection": "automatic",
        "selection_deadline_seconds": 3_600,
        "dino": None,
        "max_identity_references_per_call": 4,
        "max_identity_extra_calls": 1,
        "identity_judge": generation_identity_judge_payload(),
        "identity_without_reference": "cap",
        "quoted_identity_exempt": True,
        "candidate_leak_check": generation_candidate_leak_check_payload(),
    }
    block.update(overrides)
    return block


def keep_unchanged_off_payload() -> dict[str, object]:
    """The required ``keep_unchanged`` block switched off, with the profiles' other values.

    Off keeps the editor output of a fixture written before the restoration step (0f27e6a5).
    """

    return {
        "enabled": False,
        "difference_threshold": 15.0,
        "blur_sigma": 8.0,
        "transition_width": 60.0,
        "color_match": True,
        "max_global_restored_fraction": 0.0,
        "global_edit_policy": "skip_restore",
        "request_override": "allow",
    }


def managed_vision_payload() -> dict[str, object]:
    """Read the explicit development Qwen profile for test-only variations."""

    profile = Path(__file__).resolve().parents[1] / "configs" / "dev.yaml"
    payload = yaml.safe_load(profile.read_text(encoding="utf-8"))
    return payload["vision"]


def managed_vision_on_gpus(gpu_ids: tuple[int, ...]) -> dict[str, Any]:
    """The development Qwen payload with ``resources`` on ``gpu_ids`` (each GPU its budget)."""

    payload = managed_vision_payload()
    resources = dict(cast(dict[str, Any], payload["resources"]))
    budget = next(iter(resources["gpu_vram_budget_bytes"].values()))
    resources.update(gpu_ids=list(gpu_ids), gpu_vram_budget_bytes=dict.fromkeys(gpu_ids, budget))
    return {**payload, "resources": resources}


def managed_vision_settings(**overrides: object) -> VisionSettings:
    return VisionSettings.model_validate(managed_vision_payload() | overrides)


def plaintext_loopback_tls() -> ServiceTlsSettings:
    """Return the explicit loopback-only listener transport of the tracked profiles."""

    return ServiceTlsSettings(
        mode="none",
        certificate_file=None,
        private_key_file=None,
        trusted_proxy_addresses=(),
    )


def host_lease_sharing(
    *, lease_timeout_seconds: float = 60.0, lease_directory: str = "./.tmp/gpu-leases"
) -> GpuSharingSettings:
    """Return the tracked full-profile GPU sharing policy for one managed service."""

    return GpuSharingSettings(
        mode="host_lease",
        lease_directory=lease_directory,
        lease_timeout_seconds=lease_timeout_seconds,
        host_service_set=None,
    )


def make_execution_settings(**kwargs: Any) -> ExecutionSettings:
    """Test-owned execution values: the profile declares them, the type has no defaults (R-255)."""

    return ExecutionSettings.model_validate(
        {
            "gpu_ids": (0,),
            "max_gpu_workers": 1,
            "max_concurrent_requests": 1,
            "max_edit_rounds": 1,
            "max_extra_vlm_calls": 1,
            "resource_residency": "unload_when_idle",
            "idle_grace_seconds": 0,
            "allow_warm_pool": False,
            "warm_pool": None,
            "gpu_sharing": None,
        }
        | kwargs
    )


def make_runtime_settings(**kwargs: Any) -> RuntimeSettings:
    """Build a full single-host profile that declares ``execution`` like a committed one."""

    from tests.support.qualification import TEST_QUALIFICATION

    kwargs.setdefault("qualification", TEST_QUALIFICATION)
    # Explicit role of the synthetic full-runtime fixture.
    kwargs.setdefault("service_profile", None)
    # Explicit unit-only configuration; production schemas never select these values.
    kwargs.setdefault(
        "paths", {"cache_root": "./.cache", "temp_root": "./.tmp", "output_root": "./runs"}
    )
    kwargs.setdefault(
        "policy",
        {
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
    )
    kwargs.setdefault("execution", make_execution_settings())
    # Test-owned values: the type has no defaults (G9b); a committed profile declares both.
    kwargs.setdefault("scaling", ScalingSettings(max_replicas=1))
    kwargs.setdefault(
        "signals",
        SignalsSettings(retry_after_seconds=5, metrics_enabled=False, ready_public=False),
    )
    return RuntimeSettings(**kwargs)


# The SAM 3 ``resources`` block of ``configs/dev.yaml`` (B3).
SAM3_DEV_RESOURCES: dict[str, Any] = {
    "device": "cuda",
    "gpu_ids": [0],
    "workers_per_gpu": 1,
    "gpu_vram_budget_bytes": {0: 3 << 30},
    "gpu_reserve_bytes": 1 << 30,
    "ram_budget_bytes": 4 << 30,
    "cpu_threads": 1,
    "share": "time_shared",
    "cap": "allocator_fraction",
    "lifecycle": {
        "unload": "on_drain",
        "idle_timeout_seconds": None,
        "release_proof": "process_exit",
    },
}


def managed_segmentation_settings() -> SegmentationSettings:
    """Build the formerly implicit SAM service profile for bounded unit tests."""

    return SegmentationSettings(
        backend="transformers_sam3",
        deployment_mode="managed_local",
        base_url="http://127.0.0.1:8090/v1",
        dispatch=endpoint_dispatch_payload(),
        allow_remote_endpoint=False,
        service_api_key_file=None,
        artifact_repository=SAM3_REPOSITORY,
        artifact_revision=SAM3_REVISION,
        artifact_manifest_path=SAM3_ARTIFACT_MANIFEST_PATH,
        model_snapshot_path=SAM3_MODEL_SNAPSHOT_PATH,
        dtype="bfloat16",
        attention_backend="sdpa",
        instance_threshold=0.5,
        mask_threshold=0.5,
        reuse_vision_features=True,
        max_queries_per_request=16,
        max_query_bytes=4_096,
        max_image_bytes=16_777_216,
        max_image_pixels=16_777_216,
        max_request_body_bytes=33_554_432,
        max_queue_depth=32,
        max_batch_size=2,
        max_concurrent_requests=2,
        batch_window_milliseconds=10,
        request_deadline_seconds=120.0,
        worker_shutdown_seconds=2.0,
        worker_kill_seconds=2.0,
        worker_max_frame_bytes=134_217_728,
        worker_max_response_bytes=134_217_728,
        allow_tf32=False,
        worker_startup_timeout_seconds=180.0,
        tls_ca_bundle_file=None,
        warm_pool=None,
        resources=ResourceSettings.model_validate(SAM3_DEV_RESOURCES),
        gpu_lease=GpuLeaseSettings(
            lease_directory="./.tmp/gpu-leases", lease_timeout_seconds=60.0, host_service_set=None
        ),
        service=ManagedServiceApiSettings(
            service_id="sam3",
            bind_host="127.0.0.1",
            port=8090,
            allow_remote_bind=False,
            inbound_api_key_file=None,
            tls=plaintext_loopback_tls(),
            server_backlog=256,
            keep_alive_timeout_seconds=5,
            graceful_shutdown_seconds=20,
            access_log_enabled=True,
            proxy_headers_enabled=False,
            server_header_enabled=False,
        ),
    )


def generation_deadlines_payload(**overrides: object) -> dict[str, object]:
    """Return the explicit ``generation_pipeline.deadlines`` block of the tracked dev profile."""

    block: dict[str, object] = {
        "job_seconds": 7_200,
        "planning_seconds": 300,
        "retrieval_seconds": 300,
        "enhancement_seconds": 600,
        "generation_seconds": 3_600,
        "verification_seconds": 1_800,
    }
    block.update(overrides)
    return block


def generation_store_payload(**overrides: object) -> dict[str, object]:
    """Return the explicit ``generation_pipeline.store`` block (project-relative paths)."""

    block: dict[str, object] = {
        "max_resumes_bound": 10,
        "sqlite_driver": "stdlib",
        "sqlite_minimum_version": "3.40.0",
        "sqlite_accepted_risk": "test-owned store; WAL-reset fix not required for unit tests",
        "database_path": "./data/generation/jobs.sqlite3",
        "artifact_root": "./runs/generation",
        "busy_timeout_ms": 5_000,
        "idempotency_ttl_seconds": 86_400,
        "retention_seconds": 604_800,
        "max_recovery_jobs": 1_000,
        "interruption_policy": "fail",
        "max_resumes_per_job": 2,
    }
    block.update(overrides)
    return block


def queue_settings_payload(**overrides: object) -> dict[str, object]:
    """Return the explicit ``queue`` block both services have in the tracked dev profile."""

    return {
        "disk_budget_bytes": 4_294_967_296,
        "min_free_bytes": 2_147_483_648,
        "max_wait_seconds": None,
        "input_read_retry_seconds": 30.0,
        "scan_interval_seconds": 5.0,
        "max_concurrent_uploads": 4,
        "fairness": "tenant_fifo",
        **overrides,
    }


def queue_settings(**overrides: object) -> QueueSettings:
    """The queue block with a one-byte disk reserve, so a full test disk never decides a test."""

    values = {"min_free_bytes": 1, **overrides}
    return QueueSettings.model_validate(queue_settings_payload(**values))


class EmptyQueue:
    """Test double: the waiting queue of a store double that no public request ever enters."""

    def recover(self) -> None:
        return None

    def pending_claim(self, *, after: int = 0) -> None:
        return None

    def expire_next(self) -> None:
        return None

    def claim_next(self, *, execution_seconds: float) -> None:
        return None

    def waiting_count(self) -> int:
        return 0

    def receipt(self, job_id: str) -> None:
        return None

    def find(self, *, actor_id: str, idempotency_key: str) -> None:
        return None

    def position(self, job_id: str, *, actor_id: str) -> None:
        return None


def generation_admission_payload(**overrides: object) -> dict[str, object]:
    """Return the explicit ``generation_pipeline.admission`` block of the tracked dev profile."""

    block: dict[str, object] = {
        "max_concurrent_jobs": 2,
        "queue": queue_settings_payload(),
        "max_concurrent_heavy_stages": 1,
        "generator_busy_retries": 2,
        "generator_busy_backoff_seconds": 5.0,
        "max_prompt_characters": 8_192,
        "default_allow_cloud": False,
        "prompt_text_hold_entries": 32,
        "prompt_text_hold_bytes": 4_194_304,
        "prompt_text_hold_seconds": 3600.0,
        "verdict_reason_characters": 1024,
        "verdict_rows_bytes": 131072,
    }
    block.update(overrides)
    return block


def generation_correction_payload(**overrides: object) -> dict[str, object]:
    """Return the explicit ``generation_pipeline.correction`` block of the tracked dev profile."""

    block: dict[str, object] = {
        "mode": "off",
        "correct_when": "not_passed",
        "timeout_seconds": 3_600,
        "provider_profile_id": None,
        "preservation_mode": "semantic",
        "max_edit_rounds": 1,
        "max_reference_images": 4,
        "max_extra_vlm_calls": 1,
        "permissions": {
            "pose_change": False,
            "layout_change": False,
            "global_edit": False,
            "partial_result": False,
            "change_kind_ceiling": change_kind_ceiling_payload(),
        },
        # Decision 930: off with correction off (the validator refuses enabled with mode off).
        "count_repair": {"enabled": False, "max_rounds": 1, "trigger": "count_only"},
        # Corfix (decision 943): the removal route of an attested prompt negative.
        "attested_removal": {"route": "sam_mask"},
    }
    block.update(overrides)
    return block


def change_kind_ceiling_payload(
    *, pose: bool = False, layout: bool = False, global_edit: bool = False
) -> list[dict[str, str]]:
    """The R-259 ceiling that today's three flags translate to (profile list form)."""

    return [
        {"kind": grant.kind.value, "scope": grant.scope.value}
        for grant in grants_from_pairs(
            legacy_pairs(pose=pose, layout=layout, global_edit=global_edit)
        )
    ]


def with_permission_flags(
    permissions: dict[str, Any],
    *,
    pose_change: bool | None = None,
    layout_change: bool | None = None,
    global_edit: bool | None = None,
) -> dict[str, Any]:
    """Set generation permission flags and keep ``change_kind_ceiling`` in agreement."""

    for key, value in (
        ("pose_change", pose_change),
        ("layout_change", layout_change),
        ("global_edit", global_edit),
    ):
        if value is not None:
            permissions[key] = value
    permissions["change_kind_ceiling"] = change_kind_ceiling_payload(
        pose=permissions["pose_change"],
        layout=permissions["layout_change"],
        global_edit=permissions["global_edit"],
    )
    return permissions


def with_policy_flags(
    policy: dict[str, Any],
    *,
    allow_pose_change: bool | None = None,
    allow_layout_change: bool | None = None,
    allow_global_edit: bool | None = None,
) -> dict[str, Any]:
    """Set deployment policy flags and keep ``change_kind_ceiling`` in agreement."""

    for key, value in (
        ("allow_pose_change", allow_pose_change),
        ("allow_layout_change", allow_layout_change),
        ("allow_global_edit", allow_global_edit),
    ):
        if value is not None:
            policy[key] = value
    policy["change_kind_ceiling"] = change_kind_ceiling_payload(
        pose=policy.get("allow_pose_change", False),
        layout=policy.get("allow_layout_change", False),
        global_edit=policy["allow_global_edit"],
    )
    return policy


def generation_pipeline_payload(
    client: dict[str, object] | None,
    *,
    generator_id: str = "qwen-image-2.1",
    default: int = 2,
    when_count_requirement: int | None = None,
    enabled: bool = False,
    host_class: str = "local",
    host_scope: str = "any",
    prompt_budget: dict[str, object] | None = None,
    batch: dict[str, object] | None = None,
    output_geometry: dict[str, object] | None = None,
) -> dict[str, object]:
    """A raw ``generation_pipeline`` block holding one registered generator.

    ``prompt_budget`` defaults to the approved tokenizer binding of the client's family,
    because an enabled generator is refused without one (R-245); a disabled-policy client
    keeps it too, so enabling a test generator is a one-field change. ``batch`` defaults to
    the provisional block of the tracked dev profile and ``output_geometry`` to the client's
    own ``request.size`` as the only entry when a client is defined.
    """

    entry: dict[str, object] = {"kind": "openai_images", "host_scope": host_scope, "client": client}
    budget = prompt_budget
    if budget is None and client is not None:
        budget = generator_prompt_budget_payload(client)
    if budget is not None:
        entry["prompt_budget"] = budget
    if client is not None:
        entry["batch"] = generator_batch_payload() if batch is None else batch
        entry["output_geometry"] = (
            generator_output_geometry_payload(client)
            if output_geometry is None
            else output_geometry
        )
    return {
        "enabled": enabled,
        "host_class": host_class,
        "dispatch_original_on_planner_schema_rejection": True,
        "dispatch_original_on_local_planner_schema_rejection": False,
        "dispatch_original_on_planner_unavailable": False,
        "default_generator": generator_id,
        # Decision 929: ``when_count_requirement`` defaults to ``default`` (no raise) in tests.
        "n": {
            "default": default,
            "when_count_requirement": (
                default if when_count_requirement is None else when_count_requirement
            ),
        },
        "generators": {generator_id: entry},
    }


def generator_batch_payload(**overrides: object) -> dict[str, object]:
    """The raw ``generators.<id>.batch`` block of the tracked dev profile (provisional)."""

    block: dict[str, object] = {
        "status": "provisional",
        "measurement_sha256": None,
        "measured_binding_sha256": None,
        "parallel_calls": 1,
        "seconds_per_call": None,
    }
    block.update(overrides)
    return block


def generator_output_geometry_payload(client: dict[str, object]) -> dict[str, object]:
    """A raw ``output_geometry`` serving only the client's ``request.size`` (by default)."""

    request = client["request"]
    assert isinstance(request, dict)
    size = request["size"]
    assert isinstance(size, str)
    width, height = (int(side) for side in size.split("x"))
    divisor = math.gcd(width, height)
    ratio = f"{width // divisor}:{height // divisor}"
    return {"default_aspect_ratio": ratio, "aspect_sizes": {ratio: size}}


def generator_prompt_budget_payload(client: dict[str, object]) -> dict[str, object] | None:
    """The raw approved ``prompt_budget`` of a raw client block, or ``None`` if untraced."""

    request = client["request"]
    assert isinstance(request, dict)
    if "geometry_multiple" in request:
        return {
            "rule": "flux2_klein_4b_chat",
            "tokenizer_path": "./models/editors/flux2-klein-native-mask/components/tokenizer",
            "tokenizer_manifest_sha256": FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
        }
    if client["runtime"] == "vllm_omni":
        return None
    return {
        "rule": "qwen_image21_raw",
        "tokenizer_path": "./models/editors/qwen-image-2.1/official/processor",
        "tokenizer_manifest_sha256": QWEN21_METADATA_MANIFEST_SHA256,
    }


def generator_client(
    raw: dict[str, object], generator_id: str = "qwen-image-2.1"
) -> dict[str, object]:
    """The raw client block of one generator in a loaded profile mapping."""

    pipeline = raw["generation_pipeline"]
    assert isinstance(pipeline, dict)
    client = pipeline["generators"][generator_id]["client"]
    assert isinstance(client, dict)
    return client


def gemini_generator_payload(**changes: object) -> dict[str, object]:
    """A raw ``generation_pipeline.generators.<id>`` entry of the cloud Gemini kind.

    Mirrors ``configs/overlays/gemini-generator.example.yaml`` (a test guards the match).
    """

    block: dict[str, object] = {
        "kind": "gemini",
        "enabled": True,
        "model": "gemini-3.1-flash-lite-image",
        "api_key_file": "./.secrets/gemini.api-key",
        "image_size": "1K",
        "aspect_ratio": None,
        "allowed_aspect_ratios": [
            "1:1",
            "2:3",
            "3:2",
            "3:4",
            "4:3",
            "4:5",
            "5:4",
            "9:16",
            "16:9",
            "21:9",
            "1:8",
            "8:1",
            "1:4",
            "4:1",
        ],
        "thinking_level": "minimal",
        "max_calls_per_job": 4,
        "max_calls_total": 20,
        "call_ledger_path": "./.tmp/gemini-generation-call-ledger.sqlite3",
        "max_transport_attempts": 1,
        "max_concurrent_requests": 2,
        "request_timeout_seconds": 180.0,
        "trust_env": False,
        "max_candidate_bytes": 16_777_216,
        "max_output_pixels": 4_194_304,
        "cloud_references": "forbidden",
        "require_cloud_retention": True,
        "max_reference_images": 4,
        "max_reference_image_bytes": 16_777_216,
        "max_total_reference_bytes": 67_108_864,
        "max_input_tokens": 65_536,
        "max_tokens_per_character": 4,
        "max_prompt_characters": 8_192,
        "max_tokens_per_reference_image": 2_240,
    }
    return {**block, **changes}


def glossary_payload(**overrides: object) -> dict[str, object]:
    """Return an explicit test-owned ``glossary`` configuration mapping."""

    block: dict[str, object] = {
        "path": "./data/glossary.csv",
        "source_column": None,
        "target_column": None,
        "render_mode": "replace",
        "split_parenthetical_aliases": True,
        "diacritic_fold_min_words": 2,
        "apply_to_concept_selection": True,
    }
    block.update(overrides)
    return block
