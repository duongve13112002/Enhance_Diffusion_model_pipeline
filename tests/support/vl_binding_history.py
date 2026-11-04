"""The knowledge embedding binding before decision 560, for the older digest-pin tables.

Decision 560 moved the committed external-client knowledge binding from Qwen3-Embedding-0.6B
(service on port 8093) to Qwen3-VL-Embedding-2B (service on port 8099; 8095 is the Surya OCR
port). Every digest table that predates it is proved by reverting exactly those four values
(family, model, backend revision and the loopback endpoint port) in the current resolved payload;
nothing else moved. A profile that does not carry the new binding is returned unchanged.
"""

from __future__ import annotations

from typing import Any

OLD_FAMILY = "qwen3_embedding"
OLD_MODEL = "Qwen/Qwen3-Embedding-0.6B"
OLD_BACKEND_REVISION = "qwen3-embedding-service-2026-09-19"
OLD_URL = "http://127.0.0.1:8093/v1"
NEW_FAMILY = "qwen3_vl_embedding"
NEW_MODEL = "Qwen/Qwen3-VL-Embedding-2B"
NEW_BACKEND_REVISION = "qwen3-vl-embedding-service-2026-11-04"
NEW_URL = "http://127.0.0.1:8099/v1"


def revert_vl_binding_payload(payload: dict[str, Any]) -> None:
    """Put the 0.6B binding back into an identity payload (in place)."""

    knowledge = payload.get("knowledge")
    if knowledge is None:
        return
    embedding = knowledge["embedding"]
    if embedding["family"] != NEW_FAMILY:
        return
    assert embedding["model"] == NEW_MODEL
    assert embedding["backend_revision"] == NEW_BACKEND_REVISION
    embedding.update(family=OLD_FAMILY, model=OLD_MODEL, backend_revision=OLD_BACKEND_REVISION)
    for endpoint in embedding["endpoints"]:
        if endpoint["url"] == NEW_URL:
            endpoint["url"] = OLD_URL


def revert_vl_binding_settings(settings: Any) -> Any:
    """Return a copy of resolved settings with the 0.6B binding put back."""

    knowledge = settings.knowledge
    if knowledge is None or knowledge.embedding.family != NEW_FAMILY:
        return settings
    embedding = knowledge.embedding
    endpoints = tuple(
        endpoint.model_copy(update={"url": OLD_URL}) if endpoint.url == NEW_URL else endpoint
        for endpoint in embedding.endpoints
    )
    old = embedding.model_copy(
        update={
            "family": OLD_FAMILY,
            "model": OLD_MODEL,
            "backend_revision": OLD_BACKEND_REVISION,
            "endpoints": endpoints,
        }
    )
    return settings.model_copy(
        update={"knowledge": knowledge.model_copy(update={"embedding": old})}
    )
