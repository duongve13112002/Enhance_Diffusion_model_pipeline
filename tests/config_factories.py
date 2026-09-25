"""Explicit test-only configuration factories."""

from pathlib import Path

import yaml

from image_correction.config import ManagedServiceApiSettings, SegmentationSettings, VisionSettings
from image_correction.qwen_client import QwenClientConfig as RuntimeQwenClientConfig


class TestQwenClientConfig(RuntimeQwenClientConfig):
    """Use explicit test-owned sampler values with the production config type."""

    def __init__(self, **kwargs: object) -> None:
        remote = kwargs.get("allow_remote_endpoint") is True
        kwargs.setdefault("structured_output", "json_schema")
        kwargs.setdefault("sampling_temperature", 0.0)
        kwargs.setdefault("sampling_top_p", 0.95)
        kwargs.setdefault("sampling_top_k", None if remote else 40)
        kwargs.setdefault("sampling_min_p", None if remote else 0.05)
        kwargs.setdefault("sampling_presence_penalty", 0.0)
        super().__init__(**kwargs)  # type: ignore[arg-type]


def managed_vision_payload() -> dict[str, object]:
    """Read the explicit development Qwen profile for test-only variations."""

    profile = Path(__file__).resolve().parents[1] / "configs" / "dev.yaml"
    payload = yaml.safe_load(profile.read_text(encoding="utf-8"))
    return payload["vision"]


def managed_vision_settings(**overrides: object) -> VisionSettings:
    return VisionSettings.model_validate(managed_vision_payload() | overrides)


def managed_segmentation_settings() -> SegmentationSettings:
    """Build the formerly implicit SAM service profile for bounded unit tests."""

    return SegmentationSettings(
        worker_startup_timeout_seconds=180.0,
        service=ManagedServiceApiSettings(
            service_id="sam3",
            bind_host="127.0.0.1",
            port=8090,
            allow_remote_bind=False,
            server_workers=1,
            server_backlog=256,
            keep_alive_timeout_seconds=5,
            graceful_shutdown_seconds=20,
            access_log_enabled=True,
            proxy_headers_enabled=False,
            server_header_enabled=False,
        ),
    )
