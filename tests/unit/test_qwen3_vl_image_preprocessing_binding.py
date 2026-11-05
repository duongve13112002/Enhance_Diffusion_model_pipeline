"""Image preprocessing and pixel bounds bound into the Qwen3-VL identity echo and digest.

Evidence class: ``unit`` / ``contract`` (T-VL-EMBED fix round 1, reviews A F-4/F-5/F-7 and
B B-6). The service is the real FastAPI app over a labelled test-double backend; the client uses
a labelled in-memory transport. No model is loaded.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from image_correction.embedding_families import (
    QWEN3_VL_IMAGE_PREPROCESSING_VERSION,
    QWEN3_VL_MIN_IMAGE_PIXELS,
    QWEN3_VL_PIXELS_PER_TOKEN,
    QWEN3_VL_RESIZE_FACTOR,
    EmbeddingRunIdentity,
    qwen3_vl_image_preprocessing,
    qwen3_vl_prompt_identity,
)
from image_correction.embedding_server import compose_managed_embedding_service
from image_correction.knowledge_api import KnowledgeApiError
from image_correction.knowledge_auto_bundles import SERVICE_PRINCIPAL_ID
from image_correction.knowledge_production import (
    _channel_preprocessing,
    _require_channel_preprocessing,
)
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingSettings,
)
from image_correction.openai_embeddings import AsyncOpenAIEmbeddingClient, OpenAIEmbeddingError
from image_correction.reference_image_channel import image_channel_digest
from tests.support.embedding_service_profile import (
    QWEN3_VL_TEXT_ENGINE,
    embedding_service_resolved,
)
from tests.unit import test_embedding_role_header as wire
from tests.unit import test_knowledge_auto_bundle_service as service
from tests.unit import test_knowledge_digest_v2 as digest

TOKENS = 70
IDENTITY_TOKENS = {"instruction": "Retrieve images or text relevant to the user's query."}


def _engine(**overrides: Any) -> dict[str, Any]:
    return {
        **QWEN3_VL_TEXT_ENGINE,
        "dimensions": 1024,
        "modalities": ("text", "image"),
        "image_max_soft_tokens": TOKENS,
        "max_images_per_input": 1,
        "max_image_bytes": 65_536,
        "max_image_pixels": 4_096,
        "allowed_image_media_types": ("image/png",),
        **overrides,
    }


class _Backend:
    async def encode(self, input_texts: Sequence[str], *, instruction: str | None) -> Any:
        raise AssertionError("a role-aware family never uses the Qwen call shape")

    async def encode_role(
        self, inputs: Sequence[object], *, role: str
    ) -> ManagedEmbeddingBackendResult:
        return ManagedEmbeddingBackendResult(
            vectors=tuple((0.5,) * 1024 for _ in inputs), token_counts=tuple(1 for _ in inputs)
        )

    async def aclose(self) -> None:
        return None


async def _factory(settings: ManagedEmbeddingSettings, *, device_id: str) -> Any:
    return _Backend()


def _service_info(project_root: Path, project_tmp: Path, engine: dict[str, Any]) -> dict[str, Any]:
    composition = compose_managed_embedding_service(
        embedding_service_resolved(project_root, project_tmp, engine=engine),
        backend_factory=_factory,
    )
    with TestClient(composition.app) as client:
        response = client.get("/v1/service-info")
    assert response.status_code == 200
    payload: dict[str, Any] = response.json()
    return payload


def test_the_preprocessing_block_is_derived_from_the_visual_token_budget() -> None:
    assert qwen3_vl_image_preprocessing(TOKENS) == {
        "version": QWEN3_VL_IMAGE_PREPROCESSING_VERSION,
        "resize_factor": QWEN3_VL_RESIZE_FACTOR,
        "min_pixels": QWEN3_VL_MIN_IMAGE_PIXELS,
        "max_pixels": TOKENS * QWEN3_VL_PIXELS_PER_TOKEN,
        "image_max_soft_tokens": TOKENS,
    }
    assert qwen3_vl_image_preprocessing(1280) != qwen3_vl_image_preprocessing(TOKENS)


@pytest.mark.parametrize("tokens", [0, -1, True])
def test_a_non_positive_or_boolean_token_budget_is_refused(tokens: Any) -> None:
    with pytest.raises(ValueError, match="positive visual-token count"):
        qwen3_vl_image_preprocessing(tokens)


def test_an_image_serving_vl_service_echoes_the_block_its_client_derives(
    project_root: Path, project_tmp: Path
) -> None:
    info = _service_info(project_root, project_tmp, _engine())

    assert info["image_preprocessing"] == qwen3_vl_image_preprocessing(TOKENS)
    assert EmbeddingRunIdentity.from_service_info(info).modalities == ("text", "image")
    assert EmbeddingRunIdentity.image_preprocessing_of(info) == info["image_preprocessing"]


def test_a_text_only_vl_service_echoes_no_block_and_stays_readable(
    project_root: Path, project_tmp: Path
) -> None:
    info = _service_info(project_root, project_tmp, dict(QWEN3_VL_TEXT_ENGINE))

    assert "image_preprocessing" not in info
    assert EmbeddingRunIdentity.from_service_info(info).modalities == ("text",)


def test_a_non_default_visual_token_budget_changes_the_echoed_bounds(
    project_root: Path, project_tmp: Path
) -> None:
    info = _service_info(project_root, project_tmp, _engine(image_max_soft_tokens=1280))

    assert info["image_preprocessing"]["max_pixels"] == 1280 * QWEN3_VL_PIXELS_PER_TOKEN
    assert info["image_preprocessing"] != qwen3_vl_image_preprocessing(TOKENS)


@pytest.mark.parametrize(
    "tamper",
    [
        lambda block: block.pop("version"),
        lambda block: block.update(version="qwen-vl-utils-0.0.14-card-v0"),
        lambda block: block.update(resize_factor=28),
        lambda block: block.update(min_pixels=1),
        lambda block: block.update(max_pixels=block["max_pixels"] + 1),
        lambda block: block.update(image_max_soft_tokens=TOKENS + 1),
        lambda block: block.update(image_max_soft_tokens=True),
        lambda block: block.update(extra="unvetted"),
    ],
)
def test_a_changed_or_partial_block_fails_closed(
    project_root: Path, project_tmp: Path, tamper: Any
) -> None:
    info = _service_info(project_root, project_tmp, _engine())
    tamper(info["image_preprocessing"])

    with pytest.raises(ValueError):
        EmbeddingRunIdentity.from_service_info(info)
    with pytest.raises(ValueError):
        EmbeddingRunIdentity.image_preprocessing_of(info)


def test_an_image_serving_service_without_the_block_is_refused(
    project_root: Path, project_tmp: Path
) -> None:
    info = _service_info(project_root, project_tmp, _engine())
    del info["image_preprocessing"]

    with pytest.raises(ValueError, match="must echo image_preprocessing"):
        EmbeddingRunIdentity.from_service_info(info)


class _Transport(wire.RecordingTransport):
    payload: object = None

    async def get_service_info(self) -> object:
        return self.payload


async def test_the_client_reads_the_block_from_the_same_service_info(
    project_root: Path, project_tmp: Path
) -> None:
    transport = _Transport()
    transport.payload = _service_info(project_root, project_tmp, _engine())
    client = AsyncOpenAIEmbeddingClient(wire._config(), lambda: wire.SECRET, transport=transport)
    try:
        assert await client.image_preprocessing() == qwen3_vl_image_preprocessing(TOKENS)
        assert isinstance(transport.payload, dict)
        transport.payload = {
            k: v for k, v in transport.payload.items() if k != "image_preprocessing"
        }
        with pytest.raises(OpenAIEmbeddingError) as caught:
            await client.image_preprocessing()
        assert caught.value.code == "embedding_identity_unavailable"
    finally:
        await client.close()


def _vl_identity() -> EmbeddingRunIdentity:
    values: dict[str, Any] = {
        **IDENTITY_TOKENS,
        "dtype": "bfloat16",
        "max_length_tokens": 8192,
        "dimensions": 1024,
        "modalities": ("text", "image"),
        "allow_tf32": False,
    }
    return EmbeddingRunIdentity.model_validate(qwen3_vl_prompt_identity(**values).as_dict())


class _Images:
    def __init__(self, echo: object) -> None:
        self._echo = echo

    async def image_preprocessing(self) -> object:
        return self._echo


async def test_the_build_binds_the_block_only_when_the_service_echoes_it() -> None:
    expected = qwen3_vl_image_preprocessing(TOKENS)

    bound = await _require_channel_preprocessing(_Images(dict(expected)), _vl_identity(), TOKENS)

    assert bound == expected


@pytest.mark.parametrize(
    "echo",
    [
        qwen3_vl_image_preprocessing(TOKENS + 1),
        {},
        None,
        {**qwen3_vl_image_preprocessing(TOKENS), "version": "x"},
    ],
)
async def test_the_build_refuses_another_echoed_pipeline_or_bound(echo: object) -> None:
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="image preprocessing"):
        await _require_channel_preprocessing(_Images(echo), _vl_identity(), TOKENS)


async def test_the_build_refuses_a_client_that_cannot_read_the_echo() -> None:
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="image preprocessing"):
        await _require_channel_preprocessing(object(), _vl_identity(), TOKENS)


async def test_a_family_without_a_vendored_pipeline_needs_no_echo() -> None:
    gemma = digest._gemma()

    assert _channel_preprocessing(gemma, TOKENS) is None
    assert await _require_channel_preprocessing(object(), gemma, TOKENS) is None


def _digest(**overrides: Any) -> str:
    values: dict[str, Any] = {
        "identity_sha256": "a" * 64,
        "image_max_soft_tokens": TOKENS,
        "assets": (("record-1", "b" * 64),),
    }
    values.update(overrides)
    return image_channel_digest(**values)


def test_the_image_channel_digest_binds_the_preprocessing_block() -> None:
    block = qwen3_vl_image_preprocessing(TOKENS)
    bound = _digest(preprocessing=block)

    assert bound != _digest()
    assert bound == _digest(preprocessing=dict(reversed(list(block.items()))))
    for key, other in (
        ("version", "v2"),
        ("resize_factor", 28),
        ("min_pixels", 1),
        ("max_pixels", 2),
    ):
        assert _digest(preprocessing={**block, key: other}) != bound


def test_a_digest_without_a_block_keeps_the_form_other_families_always_had() -> None:
    assert _digest(preprocessing=None) == _digest()


class _VlDrift(service._KeywordEmbedding):
    """Labelled double: the 0.6B identity while the index is built, then the Qwen3-VL one."""

    drifted = False

    async def service_info(self) -> EmbeddingRunIdentity:
        return _vl_identity() if self.drifted else await super().service_info()


async def test_an_index_built_under_the_0_6b_identity_is_refused_under_the_vl_identity(
    project_root: Path, project_tmp: Path
) -> None:
    # Review A F-7: the end-to-end refusal (not only identity inequality) for the VL swap.
    embedding = _VlDrift()
    async with service._service(project_root, project_tmp, embedding=embedding) as env:
        embedding.drifted = True
        with pytest.raises(KnowledgeApiError) as caught:
            await env.service.freeze_auto_bundle(
                service._request(), principal_id=SERVICE_PRINCIPAL_ID
            )
        assert caught.value.code == "embedding_identity_mismatch"
        assert "query" not in embedding.input_kinds
        assert service._operation_files(env.service) == []
