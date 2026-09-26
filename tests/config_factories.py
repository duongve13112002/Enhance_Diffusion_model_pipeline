"""Explicit test-only configuration factories."""

import time
from collections.abc import Callable
from pathlib import Path

import yaml

from image_correction.config import (
    GpuSharingSettings,
    ManagedServiceApiSettings,
    SegmentationSettings,
    ServiceTlsSettings,
    VisionSettings,
)
from image_correction.qwen_client import QwenClientConfig as RuntimeQwenClientConfig
from image_correction.vlm_evidence import EvidenceWriteFailurePolicy, VlmCompletionEvidenceSink
from image_correction.vlm_runtime import VlmRequestParameters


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
