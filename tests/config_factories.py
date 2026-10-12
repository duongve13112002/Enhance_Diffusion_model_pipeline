"""Explicit test-only configuration factories."""

import shutil
import time
from collections.abc import Callable
from functools import cache
from pathlib import Path
from types import SimpleNamespace

import yaml

from image_correction.config import (
    FLUX2_KLEIN_COMPONENT_MANIFEST_SHA256,
    FLUX2_KLEIN_REVISION,
    QWEN21_METADATA_MANIFEST_SHA256,
    QWEN21_REVISION,
    GpuSharingSettings,
    ManagedServiceApiSettings,
    SegmentationSettings,
    ServiceTlsSettings,
    VisionSettings,
)
from image_correction.editor_package_identity import (
    PACKAGE_IDENTITY_SCHEMA,
    EditorPackageIdentity,
    configured_package_identity,
)
from image_correction.editor_safetensors import (
    SAFETENSORS_PROVIDER_ID,
    SAFETENSORS_RUNTIME_REVISION,
)
from image_correction.model_artifacts import APPROVED_QWEN_MODEL_ID
from image_correction.paths import ProjectPaths
from image_correction.qwen_client import QwenClientConfig as RuntimeQwenClientConfig
from image_correction.vlm_evidence import EvidenceWriteFailurePolicy, VlmCompletionEvidenceSink
from image_correction.vlm_runtime import VlmRequestParameters


def verification_settings(scope: str = "model", **overrides: object) -> dict[str, object]:
    """Return an explicit test-owned ``verification`` block: the Qwen self-check."""

    block: dict[str, object] = {
        "provider_id": "qwen",
        "model_id": APPROVED_QWEN_MODEL_ID,
        "protocol": "observation_first_v1",
        "timeout_seconds": 120.0,
        "independence_scope": scope,
    }
    block.update(overrides)
    return block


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
        "max_output_tokens": 4_096,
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
        "base_url": "http://127.0.0.1:8095",
        "allow_remote_endpoint": False,
        "api_key_file": ".secrets/dino-identity-test.key",
        "tls_ca_bundle_file": None,
        "model": "dino-test-model",
        "connect_timeout_seconds": 2.0,
        "read_timeout_seconds": 10.0,
        "total_deadline_seconds": 30.0,
        "max_attempts": 2,
        "retry_backoff_seconds": 0.5,
        "max_response_bytes": 1_048_576,
    }
    block.update(overrides)
    return block


def generation_acceptance_payload(**overrides: object) -> dict[str, object]:
    """Return the explicit ``generation_pipeline.acceptance`` block of the tracked profiles."""

    block: dict[str, object] = {
        "identity_metric": "report",
        "selection": "automatic",
        "selection_deadline_seconds": 3_600,
        "dino": None,
        "max_identity_references_per_call": 4,
        "max_identity_extra_calls": 1,
    }
    block.update(overrides)
    return block


def managed_vision_payload() -> dict[str, object]:
    """Read the explicit development Qwen profile for test-only variations."""

    profile = Path(__file__).resolve().parents[1] / "configs" / "dev.yaml"
    payload = yaml.safe_load(profile.read_text(encoding="utf-8"))
    return payload["vision"]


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


def managed_segmentation_settings() -> SegmentationSettings:
    """Build the formerly implicit SAM service profile for bounded unit tests."""

    return SegmentationSettings(
        allow_tf32=False,
        worker_startup_timeout_seconds=180.0,
        tls_ca_bundle_file=None,
        gpu_sharing=host_lease_sharing(),
        service=ManagedServiceApiSettings(
            service_id="sam3",
            bind_host="127.0.0.1",
            port=8090,
            allow_remote_bind=False,
            inbound_api_key_file=None,
            tls=plaintext_loopback_tls(),
            server_workers=1,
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


def generation_admission_payload(**overrides: object) -> dict[str, object]:
    """Return the explicit ``generation_pipeline.admission`` block of the tracked dev profile."""

    block: dict[str, object] = {
        "max_concurrent_jobs": 2,
        "max_queue_jobs": 8,
        "max_concurrent_heavy_stages": 1,
        "generator_busy_retries": 2,
        "generator_busy_backoff_seconds": 5.0,
        "max_prompt_characters": 8_192,
        "default_allow_cloud": False,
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
    }
    block.update(overrides)
    return block


def generation_pipeline_payload(
    client: dict[str, object] | None,
    *,
    generator_id: str = "qwen-image-2.1",
    default: int = 2,
    enabled: bool = False,
    host_class: str = "local",
    host_scope: str = "any",
    prompt_budget: dict[str, object] | None = None,
    batch: dict[str, object] | None = None,
) -> dict[str, object]:
    """A raw ``generation_pipeline`` block holding one registered generator.

    ``prompt_budget`` defaults to the approved tokenizer binding of the client's family,
    because an enabled generator is refused without one (R-245); a disabled-policy client
    keeps it too, so enabling a test generator is a one-field change. ``batch`` defaults to
    the provisional block of the tracked dev profile when a client is defined.
    """

    entry: dict[str, object] = {"kind": "openai_images", "host_scope": host_scope, "client": client}
    budget = prompt_budget
    if budget is None and client is not None:
        budget = generator_prompt_budget_payload(client)
    if budget is not None:
        entry["prompt_budget"] = budget
    if client is not None:
        entry["batch"] = generator_batch_payload() if batch is None else batch
    return {
        "enabled": enabled,
        "host_class": host_class,
        "default_generator": generator_id,
        "n": {"default": default},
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


def generator_prompt_budget_payload(client: dict[str, object]) -> dict[str, object] | None:
    """The raw approved ``prompt_budget`` of a raw client block, or ``None`` if untraced."""

    request = client["request"]
    assert isinstance(request, dict)
    if "guidance_mode" in request:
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
        "thinking_level": "minimal",
        "max_calls_per_job": 4,
        "max_calls_total": 20,
        "call_ledger_path": "./.tmp/gemini-generation-call-ledger.sqlite3",
        "max_transport_attempts": 1,
        "max_concurrent_requests": 2,
        "request_timeout_seconds": 180.0,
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
    }
    return {**block, **changes}
