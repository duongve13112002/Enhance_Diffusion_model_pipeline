"""The qualified Qwen ``input`` wire is byte-identical after R3-E2 (acceptance criterion 1).

Evidence class: ``mock or contract``. A deterministic test-double backend serves
``configs/dev.yaml`` and every case's status, response headers and body are digested.
The golden digests were produced by this module's ``wire_digests`` run against the
pre-R3-E2 source tree (commit ``e538fb6``, a ``git archive`` export) and against the
R3-E2 tree; both runs printed the same values, which are frozen below. The backend's
values are dyadic fractions, so their JSON text is identical on every platform.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from image_correction.config import load_runtime_settings, resolve_runtime_settings
from image_correction.embedding_server import compose_managed_embedding_service
from image_correction.managed_embeddings import ManagedEmbeddingBackendResult

_MODEL = "Qwen/Qwen3-Embedding-0.6B"
_HEADER = "X-Image-Correction-Input-Kind"
_MESSAGES = [{"role": "user", "content": "x"}]
CASES: dict[str, tuple[dict[str, Any], dict[str, str]]] = {
    "single_default": ({"model": _MODEL, "input": "Hoan Kiem Lake"}, {}),
    "batch_query": (
        {"model": _MODEL, "input": ["Hanoi", "uniform"], "encoding_format": "float"},
        {_HEADER: "query-v1"},
    ),
    "batch_document": (
        {"model": _MODEL, "input": ["Hanoi", "uniform"], "dimensions": 1024},
        {_HEADER: "document-v1"},
    ),
    "image_header": ({"model": _MODEL, "input": "x"}, {_HEADER: "image-v1"}),
    "wrong_model": ({"model": "other", "input": "x"}, {}),
    "wrong_dimensions": ({"model": _MODEL, "input": "x", "dimensions": 768}, {}),
    "extra_field": ({"model": _MODEL, "input": "x", "user": "u"}, {}),
    "base64": ({"model": _MODEL, "input": "x", "encoding_format": "base64"}, {}),
    "messages": ({"model": _MODEL, "messages": _MESSAGES}, {}),
    "messages_and_input": ({"model": _MODEL, "input": "x", "messages": _MESSAGES}, {}),
    "null_input": ({"model": _MODEL, "input": None}, {}),
    "missing_input": ({"model": _MODEL}, {}),
    "empty_list": ({"model": _MODEL, "input": []}, {}),
    "blank": ({"model": _MODEL, "input": "   "}, {}),
    "int_input": ({"model": _MODEL, "input": [1, 2]}, {}),
}
# sha256 of the canonical JSON of {status, headers without date and request id, body}.
GOLDEN: dict[str, str] = {
    "single_default": "17d0063bd2f70a2f35d45b86b1a8672bfec61fc7bf297bf45d6dc4346e05d872",
    "batch_query": "21a53b0efec39d4ec661a6aae9336d5fbb0adb05792c4f62a8cadec2d3791875",
    "batch_document": "65d1b272dfc0edbde7222a1eaac668558fed944f48b0bf55f0b5a72cf853e283",
    "image_header": "dca0ba3237608e00d9a8358e675d63e022ab72ec64a427a3c0035e853a3c47b6",
    "wrong_model": "60b3cb96cd28378c641d53ca894a5ee8c230509681a9f7651448857491c0a32e",
    "wrong_dimensions": "7854e49ffe2f1a2faa757cd5fe993e613a4bcd5f56f8aa876f4b36fbc6c83d6a",
    "extra_field": "bb0dec5d55b975ef0bb921644fa1fcf4508d9154a1dc245954d00eeb07d5ba04",
    "base64": "bb0dec5d55b975ef0bb921644fa1fcf4508d9154a1dc245954d00eeb07d5ba04",
    "messages": "bb0dec5d55b975ef0bb921644fa1fcf4508d9154a1dc245954d00eeb07d5ba04",
    "messages_and_input": "bb0dec5d55b975ef0bb921644fa1fcf4508d9154a1dc245954d00eeb07d5ba04",
    "null_input": "bb0dec5d55b975ef0bb921644fa1fcf4508d9154a1dc245954d00eeb07d5ba04",
    "missing_input": "bb0dec5d55b975ef0bb921644fa1fcf4508d9154a1dc245954d00eeb07d5ba04",
    "empty_list": "4425184d5808261efb39ed23a3ee43ef1d195accb0bebe0127f3284f16ec88ef",
    "blank": "4425184d5808261efb39ed23a3ee43ef1d195accb0bebe0127f3284f16ec88ef",
    "int_input": "bb0dec5d55b975ef0bb921644fa1fcf4508d9154a1dc245954d00eeb07d5ba04",
}


class _DyadicBackend:
    """Test double: deterministic vectors whose values are exact binary fractions."""

    def __init__(self, dimensions: int) -> None:
        self._dimensions = dimensions

    async def encode(
        self,
        input_texts: Sequence[str],
        *,
        instruction: str | None,
    ) -> ManagedEmbeddingBackendResult:
        await asyncio.sleep(0)
        rows = []
        for text in input_texts:
            seed = hashlib.sha256(f"{instruction or ''}|{text}".encode()).digest()
            rows.append(
                tuple(
                    ((seed[index % 32] + index) % 251) / 256.0 for index in range(self._dimensions)
                )
            )
        return ManagedEmbeddingBackendResult(
            vectors=tuple(rows),
            token_counts=tuple(len(text) for text in input_texts),
        )

    async def aclose(self) -> None:
        return None


class _DyadicFactory:
    async def __call__(self, settings: Any, *, device_id: str) -> _DyadicBackend:
        assert device_id in settings.device_ids
        return _DyadicBackend(settings.dimensions)


def wire_digests(project_root: Path, runtime_root: Path) -> dict[str, tuple[int, str]]:
    """Serve every case once and return ``{case: (status, digest)}``."""

    settings = load_runtime_settings("configs/dev.yaml", project_root).settings
    composition = compose_managed_embedding_service(
        resolve_runtime_settings(settings, runtime_root),
        backend_factory=_DyadicFactory(),
    )
    digests: dict[str, tuple[int, str]] = {}
    with TestClient(composition.app) as client:
        for name, (payload, headers) in CASES.items():
            response = client.post("/v1/embeddings", json=payload, headers=headers)
            kept = {
                key: value
                for key, value in response.headers.items()
                if key.lower() not in {"x-request-id", "date"}
            }
            canonical = json.dumps(
                {"status": response.status_code, "headers": kept, "body": response.text},
                sort_keys=True,
            )
            digests[name] = (
                response.status_code,
                hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
            )
    return digests


def test_legacy_input_wire_is_byte_identical(project_root: Path, project_tmp: Path) -> None:
    digests = wire_digests(project_root, project_tmp)

    assert {name: digest for name, (_status, digest) in digests.items()} == GOLDEN
    assert digests["single_default"][0] == 200
    assert digests["batch_document"][0] == 200
    # A Qwen service still answers the new multimodal fields with the old 400.
    for name in ("base64", "messages", "messages_and_input", "extra_field"):
        assert digests[name] == digests["extra_field"]
        assert digests[name][0] == 400
