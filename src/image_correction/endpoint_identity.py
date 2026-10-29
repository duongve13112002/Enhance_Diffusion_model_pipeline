"""Pure identity of one replica, read from its keyed service-info (pre-mortem class 16).

Replicas of one service must agree on what they serve before a client sends them work. Each
function keeps only artifact-bound fields (service name, model, dimensions, provenance), never a
per-process value (``replica_id``, counters, residency, capacity), and returns a digest, or
``None`` when the document does not name the service the client expects, so an endpoint that
answers with another service or an incomplete document is never verified.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

# Protocol-bound service names, as each service reports them in service-info.
DINO_SCHEMA = "dino-v1"
OCR_SCHEMA = "ocr-v1"
EMBEDDING_SERVICE = "managed-embedding"
SAM3_SERVICE = "sam3-segmentation"
VLM_SERVICE = "qwen-vlm-gateway"


def _digest(service: str, fields: Mapping[str, Any]) -> str:
    text = json.dumps(
        {"service": service, **fields}, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _pick(document: Mapping[str, Any], keys: tuple[str, ...]) -> dict[str, Any] | None:
    picked: dict[str, Any] = {}
    for key in keys:
        value = document.get(key)
        if value is None or isinstance(value, bool):
            return None
        picked[key] = value
    return picked


def _of(
    document: Mapping[str, Any], service_key: str, service: str, keys: tuple[str, ...]
) -> str | None:
    if document.get(service_key) != service:
        return None
    fields = _pick(document, keys)
    if fields is None:
        return None
    try:
        return _digest(service, fields)
    except (TypeError, ValueError):
        return None


def dino_identity_of(document: Mapping[str, Any]) -> str | None:
    return _of(document, "schema", DINO_SCHEMA, ("identity_sha256", "model", "dimensions"))


def ocr_identity_of(document: Mapping[str, Any]) -> str | None:
    return _of(document, "schema", OCR_SCHEMA, ("identity_sha256", "model", "reader"))


def embedding_identity_of(document: Mapping[str, Any]) -> str | None:
    return _of(
        document, "service", EMBEDDING_SERVICE, ("model", "dimensions", "family", "identity")
    )


def sam3_identity_of(document: Mapping[str, Any]) -> str | None:
    return _of(document, "service", SAM3_SERVICE, ("provenance",))


def vlm_identity_of(document: Mapping[str, Any]) -> str | None:
    return _of(document, "service", VLM_SERVICE, ("model",))
