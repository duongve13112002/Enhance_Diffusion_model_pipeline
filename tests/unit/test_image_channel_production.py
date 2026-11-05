"""Production index build with the reference-image channel (T-VL-EMBED, decision 558).

Every embedding service here is a labelled CPU double: no model is loaded and no image is
inferred. The harness is the one the Gemma auto-bundle test uses (an external, server-owned,
image-capable identity swapped into a built service), so the build, activation and restore paths
are the production ones.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from image_correction.config import KnowledgeImageChannelSettings
from image_correction.embedding_families import EMBEDDINGGEMMA2_MODEL
from image_correction.knowledge_runtime import (
    ImageChannelRuntime,
    KnowledgeRuntimeConfigurationError,
)
from image_correction.openai_embeddings import EmbeddingBatchResult
from image_correction.rights_classes import RIGHTS_CLASS_PREFIX, RightsClassUse
from tests.unit import test_embedding_role_header as wire
from tests.unit import test_knowledge_auto_bundle_service as service
from tests.unit import test_knowledge_digest_v2 as digest
from tests.unit import test_knowledge_index as index_fixture

DIMENSIONS = 128
test_owned_windows_acl = service.test_owned_windows_acl


def _channel(**overrides: Any) -> ImageChannelRuntime:
    values: dict[str, Any] = {
        "top_k": 3,
        "min_cosine": 0.2,
        "rrf_k": 60,
        "text_weight": 1.0,
        "image_weight": 1.0,
        "max_images_per_build": 4,
        "image_max_soft_tokens": 1280,
        "max_image_bytes": 4_096,
        "max_image_pixels": 1_000_000,
        "allowed_media_types": ("image/png",),
    }
    values.update(overrides)
    settings = KnowledgeImageChannelSettings.model_validate(values)
    return ImageChannelRuntime(
        settings=settings,
        image_max_soft_tokens=settings.image_max_soft_tokens,
        max_image_bytes=settings.max_image_bytes,
        max_image_pixels=settings.max_image_pixels,
        allowed_media_types=frozenset(settings.allowed_media_types),
    )


class _ImageEmbedding(digest._GemmaEmbedding):
    """Labelled CPU vectors; one unit vector per image, in the document direction."""

    def __init__(self, *, wrong_identity: bool = False) -> None:
        super().__init__()
        self.wrong_identity = wrong_identity
        self.image_calls: list[tuple[tuple[str, int], int, bool]] = []

    @property
    def supports_images(self) -> bool:
        return True

    async def embed_images(
        self,
        images: Any,
        *,
        max_image_bytes: int,
        bind_identity: bool = False,
    ) -> EmbeddingBatchResult:
        for media_type, data in images:
            self.image_calls.append(((media_type, len(data)), max_image_bytes, bind_identity))
        identity = await self.service_info()
        return EmbeddingBatchResult(
            model=EMBEDDINGGEMMA2_MODEL,
            dimensions=DIMENSIONS,
            vectors=tuple((0.0, 1.0) + (0.0,) * (DIMENSIONS - 2) for _ in images),
            response_sha256="f" * 64,
            prompt_tokens=len(images),
            identity_sha256="0" * 64 if self.wrong_identity else identity.sha256(),
        )


def _external_runtime(
    env: SimpleNamespace,
    channel: ImageChannelRuntime | None,
    rights_class_uses: dict[str, frozenset[RightsClassUse]] | None = None,
) -> None:
    """Swap the dev runtime for an external image-capable binding (as the Gemma test does)."""

    runtime = env.service._runtime
    retrieval = runtime.retrieval.model_copy(
        update={
            "embedding_model": EMBEDDINGGEMMA2_MODEL,
            "embedding_revision": "test-runtime-v1",
            "dimensions": DIMENSIONS,
            **({} if rights_class_uses is None else {"rights_class_uses": rights_class_uses}),
        }
    )
    env.service._runtime = replace(
        runtime,
        managed_embedding=None,
        external_embedding=wire._server_owned(
            config=wire._header_config(model=EMBEDDINGGEMMA2_MODEL, dimensions=DIMENSIONS),
            backend_revision="test-runtime-v1",
        ),
        retrieval=retrieval,
        image_channel=channel,
    )


async def _build_status(env: SimpleNamespace, key: str = "build") -> Any:
    await env.service.start_index_build(actor_id="curator-1", idempotency_key=key)
    return await index_fixture._wait_until_ready(env.service)


async def test_build_embeds_each_asset_once_and_binds_the_image_channel(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _ImageEmbedding()
    channel = _channel()
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        _external_runtime(env, channel)
        await service._activate(env.service)

        assert len(embedding.image_calls) == 1
        (media_type, size), max_bytes, bound = embedding.image_calls[0]
        assert (media_type, max_bytes, bound) == ("image/png", channel.max_image_bytes, True)
        assert size <= channel.max_image_bytes
        active = env.service._active
        descriptor = active.snapshot.descriptor
        assert descriptor.image_channel_sha256 is not None
        embedded = [record for record in active.snapshot.records if record.image_vector]
        assert embedded and all(len(record.image_vector or ()) == DIMENSIONS for record in embedded)
        # A restart restores the same index only under the same bounds and identity.
        restored = env.service._load_active_snapshot()
        assert restored is not None
        assert restored.snapshot.descriptor.image_channel_sha256 == descriptor.image_channel_sha256


async def test_an_asset_count_equal_to_the_build_bound_is_embedded(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _ImageEmbedding()
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        _external_runtime(env, _channel(max_images_per_build=1))
        status = await _build_status(env)
        assert status.state == "ready"
        assert len(embedding.image_calls) == 1


async def test_a_null_channel_embeds_no_image_even_when_the_service_could(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _ImageEmbedding()
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        _external_runtime(env, None)
        await service._activate(env.service)

        assert embedding.image_calls == []
        active = env.service._active
        assert active.snapshot.descriptor.image_channel_sha256 is None
        assert all(record.image_vector is None for record in active.snapshot.records)


async def test_the_in_process_managed_runtime_refuses_an_image_channel(
    project_root: Path, project_tmp: Path
) -> None:
    async with service._service(project_root, project_tmp, activate=False) as env:
        env.service._runtime = replace(env.service._runtime, image_channel=_channel())
        status = await _build_status(env)
        assert status.state == "failed"
        assert env.service._active is None


async def test_a_wrong_batch_identity_cannot_publish_an_image_index(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _ImageEmbedding(wrong_identity=True)
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        _external_runtime(env, _channel())
        status = await _build_status(env)
        assert status.state == "failed"
        assert env.service._active is None


@pytest.mark.parametrize(
    ("uses", "state", "image_calls"),
    [
        ({"rnd_noncommercial": frozenset({RightsClassUse.TEXT_INDEX})}, "failed", 0),
        (
            {
                "rnd_noncommercial": frozenset(
                    {RightsClassUse.TEXT_INDEX, RightsClassUse.IMAGE_INDEX}
                )
            },
            "ready",
            1,
        ),
    ],
    ids=("text-only-class-sends-no-pixels", "image-index-class-embeds"),
)
async def test_the_rights_class_decides_whether_pixels_are_embedded(
    project_root: Path,
    project_tmp: Path,
    uses: dict[str, frozenset[RightsClassUse]],
    state: str,
    image_calls: int,
) -> None:
    embedding = _ImageEmbedding()
    async with service._service(
        project_root,
        project_tmp,
        embedding=embedding,
        activate=False,
        license_id=f"{RIGHTS_CLASS_PREFIX}rnd_noncommercial",
    ) as env:
        _external_runtime(env, _channel(), uses)
        status = await _build_status(env)
        assert status.state == state
        assert len(embedding.image_calls) == image_calls


@pytest.mark.parametrize(
    "bounds",
    [{"max_image_bytes": 8}, {"max_image_pixels": 1}, {"allowed_media_types": ("image/webp",)}],
    ids=("bytes", "pixels", "media-type"),
)
async def test_an_image_outside_the_channel_bounds_fails_the_build_without_a_request(
    project_root: Path, project_tmp: Path, bounds: dict[str, Any]
) -> None:
    embedding = _ImageEmbedding()
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        _external_runtime(env, _channel(**bounds))
        status = await _build_status(env)
        assert status.state == "failed"
        assert embedding.image_calls == []


@pytest.mark.parametrize(
    "restored",
    [
        _channel(image_max_soft_tokens=560),
        None,
    ],
    ids=("other-visual-token-bound", "channel-turned-off"),
)
async def test_an_index_built_under_another_channel_is_rebuilt_never_converted(
    project_root: Path, project_tmp: Path, restored: ImageChannelRuntime | None
) -> None:
    embedding = _ImageEmbedding()
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        _external_runtime(env, _channel())
        await service._activate(env.service)
        env.service._runtime = replace(env.service._runtime, image_channel=restored)
        with pytest.raises(KnowledgeRuntimeConfigurationError, match="Rebuild"):
            env.service._load_active_snapshot()


async def test_a_text_only_index_is_rebuilt_when_the_channel_is_turned_on(
    project_root: Path, project_tmp: Path
) -> None:
    embedding = _ImageEmbedding()
    async with service._service(
        project_root, project_tmp, embedding=embedding, activate=False
    ) as env:
        _external_runtime(env, None)
        await service._activate(env.service)
        env.service._runtime = replace(env.service._runtime, image_channel=_channel())
        with pytest.raises(KnowledgeRuntimeConfigurationError, match="Rebuild"):
            env.service._load_active_snapshot()
