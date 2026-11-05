"""The knowledge embedding binding before decision 560, for the older digest-pin tables.

Decision 560 moved the committed text-retrieval binding from Qwen3-Embedding-0.6B to
Qwen3-VL-Embedding-2B in two steps; every digest table that predates a step is proved by
reverting exactly the values that step moved in the current resolved payload, nothing else:

- external-client profiles (T-VL-EMBED attempt 2): family, model, backend revision and the
  loopback endpoint port (service on 8099; 8095 is the Surya OCR port);
- in-process ``managed_local`` profiles (attempt 3): family, model, instruction, revision,
  snapshot path and dtype.

Decision 566 then moved ``knowledge.auto_bundle.min_dense_cosine`` from 0.75 to 0.42 in every
profile with the new binding; the same helpers put 0.75 back, so the older tables still hold.
A profile that does not carry the new binding is returned unchanged.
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
# ``knowledge.auto_bundle.min_dense_cosine``: 0.75 before decision 566, the user's 0.42 after it
# (test-only history values; the profiles own the number).
OLD_GATE = 0.75
NEW_GATE = 0.42

# The managed_local engine values attempt 3 replaced (the 0.6B pinned identity).
OLD_MANAGED = {
    "family": OLD_FAMILY,
    "model": OLD_MODEL,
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
NEW_MANAGED = {
    "family": NEW_FAMILY,
    "model": NEW_MODEL,
    "instruction": "Retrieve images or text relevant to the user's query.",
    "revision": "9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda",
    "snapshot_path": (
        "./models/embeddings/qwen3-vl-embedding-2b-9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda"
    ),
    "dtype": "bfloat16",
}


def revert_vl_binding_payload(payload: dict[str, Any]) -> None:
    """Put the 0.6B binding and the pre-566 dense gate back into an identity payload (in place)."""

    knowledge = payload.get("knowledge")
    if knowledge is None:
        return
    embedding = knowledge["embedding"]
    if embedding["family"] != NEW_FAMILY:
        return
    # Decision 566: the committed gate moved with the VL-2B binding in every profile.
    assert knowledge["auto_bundle"]["min_dense_cosine"] == NEW_GATE
    knowledge["auto_bundle"]["min_dense_cosine"] = OLD_GATE
    if embedding["provider"] == "managed_local":
        assert {key: embedding[key] for key in NEW_MANAGED} == NEW_MANAGED
        embedding.update(OLD_MANAGED)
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
    assert knowledge.auto_bundle.min_dense_cosine == NEW_GATE
    knowledge = knowledge.model_copy(
        update={
            "auto_bundle": knowledge.auto_bundle.model_copy(update={"min_dense_cosine": OLD_GATE})
        }
    )
    if embedding.provider == "managed_local":
        old = embedding.model_copy(update=dict(OLD_MANAGED))
    else:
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
