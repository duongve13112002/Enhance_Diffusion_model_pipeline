"""Explicit test-only configuration factories."""

from image_correction.config import ManagedServiceApiSettings, SegmentationSettings


def managed_segmentation_settings() -> SegmentationSettings:
    """Build the formerly implicit SAM service profile for bounded unit tests."""

    return SegmentationSettings(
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
        )
    )
