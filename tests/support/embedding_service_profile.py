"""Standalone ``embedding`` section payloads for the embed-serve tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)

EMBEDDING_EXAMPLE = "configs/services/embedding.example.yaml"
# The full profile whose knowledge section still describes the managed Qwen engine and listener.
ENGINE_SOURCE_PROFILE = "configs/dev.yaml"


def embedding_service_payload(
    project_root: Path,
    *,
    engine: dict[str, Any] | None = None,
    api: dict[str, Any] | None = None,
    scaling: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """A standalone ``embedding`` profile carrying the dev profile's engine and listener.

    ``engine``, ``api`` and ``scaling`` merge key by key over their sections; ``resources`` and
    ``gpu_lease`` are replaced whole when given. A longer ``api.request_timeout_seconds`` needs
    a ``scaling.drain_deadline_seconds`` at least as long (S2).
    """

    payload = load_runtime_settings(EMBEDDING_EXAMPLE, project_root).settings.model_dump(
        mode="python"
    )
    source = load_runtime_settings(ENGINE_SOURCE_PROFILE, project_root).settings.model_dump(
        mode="python"
    )
    section = payload["embedding"]
    section["engine"] = source["knowledge"]["embedding"]
    section["api"] = source["knowledge"]["embedding_service"]
    section["engine"].update(engine or {})
    section["api"].update(api or {})
    payload["scaling"].update(scaling or {})
    return payload


def embedding_service_resolved(
    project_root: Path,
    runtime_root: Path,
    *,
    engine: dict[str, Any] | None = None,
    api: dict[str, Any] | None = None,
    scaling: dict[str, Any] | None = None,
) -> ResolvedRuntimeSettings:
    payload = embedding_service_payload(project_root, engine=engine, api=api, scaling=scaling)
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), runtime_root)
