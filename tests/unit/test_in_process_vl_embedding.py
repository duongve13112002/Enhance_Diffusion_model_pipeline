"""The in-process managed embedding hosts the Qwen3-VL default for text (decision 560).

Evidence class: ``unit`` with a role-aware backend double (never live inference). The same
validated settings must give the in-process runtime and ``embed-serve`` one served identity,
the image modality stays with ``embed-serve``, and the other families keep their routes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.embedding_families import EmbeddingRunIdentity
from image_correction.embedding_server import qwen3_vl_embedding_identity
from image_correction.knowledge_production import compose_production_embedding_runtime
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    assemble_knowledge_runtime_settings,
)
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingSettings,
)
from tests.support.embedding_service_profile import (
    QWEN3_VL_TEXT_ENGINE,
    managed_knowledge_dev_payload,
)


class _RoleBackend:
    def __init__(self, dimensions: int, seen: list[tuple[str, int]]) -> None:
        self._dimensions = dimensions
        self._seen = seen

    async def encode_role(
        self, inputs: Sequence[object], *, role: str
    ) -> ManagedEmbeddingBackendResult:
        self._seen.append((role, len(inputs)))
        vector = tuple(1.0 if index == 0 else 0.0 for index in range(self._dimensions))
        return ManagedEmbeddingBackendResult(
            vectors=tuple(vector for _ in inputs), token_counts=tuple(1 for _ in inputs)
        )

    async def aclose(self) -> None:
        return None


class _RoleFactory:
    def __init__(self) -> None:
        self.seen: list[tuple[str, int]] = []

    async def __call__(self, settings: ManagedEmbeddingSettings, *, device_id: str) -> _RoleBackend:
        return _RoleBackend(settings.dimensions, self.seen)


def _runtime(project_root: Path, **overrides: Any) -> Any:
    payload = managed_knowledge_dev_payload(project_root)
    payload["knowledge"]["embedding"] = {
        **payload["knowledge"]["embedding"],
        **QWEN3_VL_TEXT_ENGINE,
        **overrides,
    }
    settings = RuntimeSettings.model_validate(payload)
    return assemble_knowledge_runtime_settings(resolve_runtime_settings(settings, project_root))


@pytest.mark.asyncio
async def test_the_in_process_runtime_serves_qwen3_vl_text_with_the_embed_serve_identity(
    project_root: Path,
) -> None:
    runtime = _runtime(project_root)
    factory = _RoleFactory()
    embeddings = compose_production_embedding_runtime(runtime, managed_backend_factory=factory)
    try:
        identity = await embeddings.service_info()
        queries = await embeddings.embed(["một cái bát"], input_kind="query")
        documents = await embeddings.embed(["a bowl", "a cup"], input_kind="document")
    finally:
        await embeddings.close()

    served = EmbeddingRunIdentity.model_validate(
        qwen3_vl_embedding_identity(runtime.managed_embedding).as_dict()
    )
    assert identity == served
    assert identity.family == "qwen3_vl_embedding" and identity.dimensions == 1024
    assert identity.modalities == ("text",)
    # Queries and documents reach the backend under their own roles.
    assert ("query", 1) in factory.seen and ("document", 2) in factory.seen
    assert len(queries.vectors) == 1 and len(documents.vectors) == 2


def test_the_in_process_runtime_refuses_the_image_modality_of_qwen3_vl(
    project_root: Path,
) -> None:
    runtime = _runtime(project_root)
    managed = runtime.managed_embedding.model_copy(update={"modalities": ("text", "image")})

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="text only"):
        compose_production_embedding_runtime(
            replace(runtime, managed_embedding=managed), managed_backend_factory=_RoleFactory()
        )


def test_the_in_process_runtime_still_refuses_an_unsupported_family(project_root: Path) -> None:
    runtime = _runtime(project_root)
    managed = runtime.managed_embedding.model_copy(update={"family": "embeddinggemma2"})

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="supports only qwen3_embedding"):
        compose_production_embedding_runtime(
            replace(runtime, managed_embedding=managed), managed_backend_factory=_RoleFactory()
        )
