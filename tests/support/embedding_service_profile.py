"""Standalone ``embedding`` section payloads for the embed-serve tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from image_correction.config import (
    ResolvedRuntimeSettings,
    RuntimeSettings,
    load_profile_yaml,
    load_runtime_settings,
    resolve_runtime_settings,
)
from tests.support.tracked_configs import tracked_configs

EMBEDDING_EXAMPLE = "configs/services/embedding.example.yaml"
# A full profile whose knowledge section still describes the managed Qwen engine.
# ``configs/dev.yaml`` moved to the external loopback binding (decision 426); this profile
# carries the same managed block.
ENGINE_SOURCE_PROFILE = "configs/r1-white-mug-e2e.example.yaml"
# Decision 560 moved every committed profile to Qwen3-VL-Embedding-2B. The Qwen3-Embedding-0.6B
# family stays supported and tested, so the helpers below turn the committed engine back into the
# 0.6B text engine these suites were written for (test-only data, the pinned 0.6B identity).
LEGACY_QWEN3_ENGINE: dict[str, Any] = {
    "family": "qwen3_embedding",
    "model": "Qwen/Qwen3-Embedding-0.6B",
    "instruction": (
        "Given an image-correction requirement, retrieve applicable authoritative reference "
        "evidence."
    ),
    "revision": "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
    "snapshot_path": (
        "./models/embeddings/qwen3-embedding-0.6b-97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
    ),
    "dtype": "float16",
}


# The committed default (decision 560) as engine overrides over the 0.6B text engine above.
QWEN3_VL_TEXT_ENGINE: dict[str, Any] = {
    "family": "qwen3_vl_embedding",
    "model": "Qwen/Qwen3-VL-Embedding-2B",
    "instruction": "Retrieve images or text relevant to the user's query.",
    "revision": "9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda",
    "snapshot_path": (
        "./models/embeddings/qwen3-vl-embedding-2b-9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda"
    ),
    "dtype": "bfloat16",
}


def committed_embedding_profiles() -> list[str]:
    """Find full standalone embedding profiles, including evaluation variants."""
    root = Path(__file__).resolve().parents[2]
    return [
        path.relative_to(root).as_posix()
        for path in tracked_configs(root)
        if load_profile_yaml(path.read_text(encoding="utf-8")).get("service_profile") == "embedding"
    ]


def swap_in_managed_knowledge_embedding(payload: dict[str, Any], project_root: Path) -> None:
    """Replace a payload's external ``knowledge.embedding`` with the in-process binding.

    For tests that exercise the in-process managed path (the curator's refusal of it, injected
    backend factories, the host-GPU check); the tracked profiles bind the external loopback
    service since decision 426.
    """

    source = load_runtime_settings(ENGINE_SOURCE_PROFILE, project_root).settings.model_dump(
        mode="python"
    )
    payload["knowledge"]["embedding"] = {**source["knowledge"]["embedding"], **LEGACY_QWEN3_ENGINE}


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
    preload: bool = False,
    priming: float | None = None,
) -> dict[str, Any]:
    """A standalone ``embedding`` profile carrying the dev profile's engine and listener.

    ``engine``, ``api`` and ``scaling`` merge key by key over their sections; ``resources`` and
    ``gpu_lease`` are replaced whole when given. A longer ``api.request_timeout_seconds`` needs
    a ``scaling.drain_deadline_seconds`` at least as long (S2). ``preload`` sets
    ``embedding.preload_libraries_at_startup``; the tests default to false so a serve test never
    imports the real model libraries (test-only; the committed profiles say true). ``priming``
    sets ``embedding.startup_priming_timeout_seconds`` (None = no start-up self-test).
    """

    payload = load_runtime_settings(EMBEDDING_EXAMPLE, project_root).settings.model_dump(
        mode="python"
    )
    source = load_runtime_settings(ENGINE_SOURCE_PROFILE, project_root).settings.model_dump(
        mode="python"
    )
    section = payload["embedding"]
    section["engine"] = {**source["knowledge"]["embedding"], **LEGACY_QWEN3_ENGINE}
    section["api"].update(
        bind_host="127.0.0.1",
        allow_remote_bind=False,
        inbound_api_key_file=None,
        tls={
            "mode": "none",
            "certificate_file": None,
            "private_key_file": None,
            "trusted_proxy_addresses": [],
        },
    )
    section["engine"].update(engine or {})
    section["api"].update(api or {})
    section["preload_libraries_at_startup"] = preload
    section["startup_priming_timeout_seconds"] = priming
    payload["scaling"].update(scaling or {})
    return payload


def embedding_service_resolved(
    project_root: Path,
    runtime_root: Path,
    *,
    engine: dict[str, Any] | None = None,
    api: dict[str, Any] | None = None,
    scaling: dict[str, Any] | None = None,
    preload: bool = False,
    priming: float | None = None,
) -> ResolvedRuntimeSettings:
    payload = embedding_service_payload(
        project_root, engine=engine, api=api, scaling=scaling, preload=preload, priming=priming
    )
    return resolve_runtime_settings(RuntimeSettings.model_validate(payload), runtime_root)
