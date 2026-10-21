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
# A full profile whose knowledge section still describes the managed Qwen engine and listener.
# ``configs/dev.yaml`` moved to the external loopback binding (decision 426); this profile
# carries the same managed block.
ENGINE_SOURCE_PROFILE = "configs/r1-white-mug-e2e.example.yaml"


def swap_in_managed_knowledge_embedding(payload: dict[str, Any], project_root: Path) -> None:
    """Replace a payload's external ``knowledge.embedding`` and listener with the managed pair.

    For tests that exercise the in-process managed path (the curator's refusal of it, injected
    backend factories, the host-GPU check); the tracked profiles bind the external loopback
    service since decision 426.
    """

    source = load_runtime_settings(ENGINE_SOURCE_PROFILE, project_root).settings.model_dump(
        mode="python"
    )
    payload["knowledge"]["embedding"] = source["knowledge"]["embedding"]
    payload["knowledge"]["embedding_service"] = source["knowledge"]["embedding_service"]


def managed_knowledge_dev_payload(project_root: Path) -> dict[str, Any]:
    """``configs/dev.yaml`` with the managed knowledge embedding it carried before decision 426."""

    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    swap_in_managed_knowledge_embedding(payload, project_root)
    return payload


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
