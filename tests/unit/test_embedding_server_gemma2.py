"""Multimodal wire, role routing and micro-batching of an embeddinggemma2 service (R3-E2).

Evidence class: ``mock or contract``. The backend is a labelled role-aware test double;
the HTTP boundary, the ``messages`` parser, Pillow decoding, the scheduler and the
response encodings are the real implementations.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import struct
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

import image_correction.embedding_gemma2_backend as gemma_backend_module
from image_correction.config import ResolvedRuntimeSettings
from image_correction.embedding_families import embeddinggemma2_prompt_identity
from image_correction.embedding_gemma2_artifacts import (
    EmbeddingGemma2ArtifactError,
    EmbeddingGemma2Prompts,
)
from image_correction.embedding_inputs import EmbeddingImage
from image_correction.embedding_server import (
    compose_managed_embedding_service,
    create_managed_embedding_app,
    encode_base64_embedding,
    served_embedding_identity,
)
from image_correction.knowledge_runtime import KnowledgeRuntimeConfigurationError
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingSettings,
)
from tests.support.embedding_service_profile import embedding_service_resolved

_MODEL = "google/embeddinggemma-2"
_REVISION = "914f7f89142e33e77833254d9c9b90c3cef7303b"
_HEADER = "X-Image-Correction-Input-Kind"
_PROMPTS = EmbeddingGemma2Prompts(
    query_prompt_name="SearchQuery",
    query="task: search result | query: ",
    document_prompt_name="Document",
    document="title: none | text: ",
)


def _gemma_engine(**overrides: object) -> dict[str, Any]:
    embedding: dict[str, Any] = {}
    embedding.update(
        family="embeddinggemma2",
        model=_MODEL,
        revision=_REVISION,
        snapshot_path=f"./models/embeddings/embeddinggemma-2-{_REVISION}",
        dimensions=768,
        instruction=None,
        query_prompt_name="SearchQuery",
        document_prompt_name="Document",
        modalities=("text", "image"),
        image_max_soft_tokens=70,
        max_images_per_input=1,
        max_image_bytes=65_536,
        max_image_pixels=4_096,
        allowed_image_media_types=("image/png", "image/jpeg", "image/webp"),
        dtype="bfloat16",
        max_length_tokens=512,
    )
    embedding.update(overrides)
    return embedding


def _resolved(
    project_root: Path, runtime_root: Path, **overrides: object
) -> ResolvedRuntimeSettings:
    return embedding_service_resolved(project_root, runtime_root, engine=_gemma_engine(**overrides))


def _vector(key: str, dimensions: int) -> tuple[float, ...]:
    seed = hashlib.sha256(key.encode("utf-8")).digest()
    return tuple(((seed[index % 32] + index) % 251) / 256.0 for index in range(dimensions))


class RoleBackend:
    """Test double of a family backend that owns its prompts and embeds by role."""

    def __init__(self, dimensions: int, calls: list[tuple[str, tuple[Any, ...]]]) -> None:
        self._dimensions = dimensions
        self._calls = calls

    async def encode(self, input_texts: Sequence[str], *, instruction: str | None) -> Any:
        raise AssertionError("an embeddinggemma2 service never uses the Qwen call shape")

    async def encode_role(
        self,
        inputs: Sequence[object],
        *,
        role: str,
    ) -> ManagedEmbeddingBackendResult:
        values = tuple(inputs)
        self._calls.append((role, values))
        await asyncio.sleep(0.03)
        keys = [item.sha256 if isinstance(item, EmbeddingImage) else str(item) for item in values]
        return ManagedEmbeddingBackendResult(
            vectors=tuple(_vector(f"{role}|{key}", self._dimensions) for key in keys),
            token_counts=tuple(74 if role == "image" else len(str(key)) + 1 for key in keys),
        )

    async def aclose(self) -> None:
        return None


class RoleFactory:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def __call__(self, settings: ManagedEmbeddingSettings, *, device_id: str) -> Any:
        assert settings.family == "embeddinggemma2"
        assert device_id in settings.device_ids
        return RoleBackend(settings.dimensions, self.calls)


def _compose(project_root: Path, project_tmp: Path, **overrides: object) -> Any:
    factory = RoleFactory()
    composition = compose_managed_embedding_service(
        _resolved(project_root, project_tmp, **overrides),
        backend_factory=factory,
        prompt_loader=lambda _settings: _PROMPTS,
    )
    return composition, factory


def _image_bytes(
    image_format: str = "PNG",
    size: tuple[int, int] = (8, 6),
    color: tuple[int, int, int] = (200, 30, 10),
) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=image_format)
    return buffer.getvalue()


def _data_uri(data: bytes, media_type: str = "image/png") -> str:
    return f"data:{media_type};base64,{base64.b64encode(data).decode('ascii')}"


def _image_message(url: str) -> list[dict[str, Any]]:
    return [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": url}}]}]


def _text_message(text: str) -> list[dict[str, Any]]:
    return [{"role": "user", "content": [{"type": "text", "text": text}]}]


def test_service_info_reports_the_family_modalities_and_prompt_identity(
    project_root: Path,
    project_tmp: Path,
) -> None:
    composition, _factory = _compose(project_root, project_tmp)

    with TestClient(composition.app) as client:
        info = client.get("/v1/service-info").json()

    expected = embeddinggemma2_prompt_identity(
        allow_tf32=False,
        query_prompt=_PROMPTS.query,
        document_prompt=_PROMPTS.document,
        dtype="bfloat16",
        max_length_tokens=512,
        dimensions=768,
        modalities=("text", "image"),
    ).as_dict()
    assert info["schema_version"] == "0.2"
    assert (info["model"], info["dimensions"], info["family"]) == (_MODEL, 768, "embeddinggemma2")
    assert info["modalities"] == ["text", "image"]
    assert info["encoding_formats"] == ["float", "base64"]
    assert info["identity"] == expected
    assert (
        info["identity"]["query_prompt_sha256"]
        == hashlib.sha256(b"task: search result | query: ").hexdigest()
    )
    assert (
        info["identity"]["document_prompt_sha256"]
        == hashlib.sha256(b"title: none | text: ").hexdigest()
    )


def test_text_input_and_messages_reach_the_backend_raw_with_their_role(
    project_root: Path,
    project_tmp: Path,
) -> None:
    composition, factory = _compose(project_root, project_tmp)

    with TestClient(composition.app) as client:
        default = client.post("/v1/embeddings", json={"model": _MODEL, "input": "Hanoi"})
        document = client.post(
            "/v1/embeddings",
            json={"model": _MODEL, "input": ["Hanoi", "uniform"]},
            headers={_HEADER: "document-v1"},
        )
        message = client.post(
            "/v1/embeddings",
            json={"model": _MODEL, "messages": _text_message("Hoan Kiem")},
            headers={_HEADER: "query-v1"},
        )
        string_content = client.post(
            "/v1/embeddings",
            json={"model": _MODEL, "messages": [[{"role": "user", "content": "lake"}]]},
            headers={_HEADER: "document-v1"},
        )

    assert [response.status_code for response in (default, document, message, string_content)] == [
        200
    ] * 4
    assert default.headers[_HEADER] == "query-v1"
    assert document.headers[_HEADER] == "document-v1"
    assert string_content.headers[_HEADER] == "document-v1"
    # The server never prefixes: the backend owns the prompts and selects them by role.
    assert factory.calls == [
        ("query", ("Hanoi",)),
        ("document", ("Hanoi", "uniform")),
        ("query", ("Hoan Kiem",)),
        ("document", ("lake",)),
    ]
    assert len(document.json()["data"]) == 2
    assert document.json()["usage"]["prompt_tokens"] == 6 + 8


def test_a_transparent_png_still_drops_alpha_for_this_family(
    project_root: Path,
    project_tmp: Path,
) -> None:
    # T-VL-EMBED attempt 3: only the Qwen3-VL family composites alpha onto white (the card's
    # path); the shared decoder default of every other family is unchanged.
    composition, factory = _compose(project_root, project_tmp)
    buffer = io.BytesIO()
    Image.new("RGBA", (8, 6), (200, 30, 10, 0)).save(buffer, format="PNG")

    with TestClient(composition.app) as client:
        response = client.post(
            "/v1/embeddings",
            json={"model": _MODEL, "messages": _image_message(_data_uri(buffer.getvalue()))},
        )

    assert response.status_code == 200
    ((_role, (image,)),) = factory.calls
    assert image.pixels.getcolors() == [(8 * 6, (200, 30, 10))]


@pytest.mark.parametrize(
    ("image_format", "media_type"),
    [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")],
)
def test_image_messages_embed_under_the_image_role_without_a_prefix(
    project_root: Path,
    project_tmp: Path,
    image_format: str,
    media_type: str,
) -> None:
    composition, factory = _compose(project_root, project_tmp)
    data = _image_bytes(image_format)

    with TestClient(composition.app) as client:
        response = client.post(
            "/v1/embeddings",
            json={"model": _MODEL, "messages": _image_message(_data_uri(data, media_type))},
        )

    assert response.status_code == 200
    assert response.headers[_HEADER] == "image-v1"
    ((role, images),) = factory.calls
    assert role == "image"
    (image,) = images
    assert isinstance(image, EmbeddingImage)
    assert (image.media_type, image.sha256) == (media_type, hashlib.sha256(data).hexdigest())
    assert (image.width, image.height) == (8, 6)
    assert image.pixels.mode == "RGB"
    assert response.json()["usage"]["prompt_tokens"] == 74


def _animated_png() -> bytes:
    buffer = io.BytesIO()
    first = Image.new("RGB", (4, 4), (1, 2, 3))
    first.save(
        buffer,
        format="PNG",
        save_all=True,
        append_images=[Image.new("RGB", (4, 4), (9, 9, 9))],
    )
    return buffer.getvalue()


_PNG = _image_bytes()


@pytest.mark.parametrize(
    ("messages", "headers", "status", "code"),
    [
        (
            [{"role": "user", "content": [{"type": "video_url", "video_url": {"url": "x"}}]}],
            {},
            400,
            "modality_not_supported",
        ),
        (
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_audio", "input_audio": {"data": "", "format": "wav"}}
                    ],
                }
            ],
            {},
            400,
            "modality_not_supported",
        ),
        (
            [{"role": "user", "content": [{"type": "audio_url", "audio_url": {"url": "x"}}]}],
            {},
            400,
            "modality_not_supported",
        ),
        (
            [{"role": "user", "content": [{"type": "file", "file": {}}]}],
            {},
            400,
            "modality_not_supported",
        ),
        (_image_message("https://example.invalid/cat.png"), {}, 400, "image_invalid"),
        (_image_message("file:///etc/passwd"), {}, 400, "image_invalid"),
        (_image_message("data:image/png,raw-not-base64"), {}, 400, "image_invalid"),
        (_image_message("data:image/gif;base64,R0lGODlhAQABAAAAACw="), {}, 400, "image_invalid"),
        (_image_message("data:image/png;base64,@@@not-base64@@@"), {}, 400, "image_invalid"),
        (_image_message(_data_uri(_image_bytes("JPEG"), "image/png")), {}, 400, "image_invalid"),
        (_image_message(_data_uri(_PNG[:40])), {}, 400, "image_invalid"),
        (_image_message(_data_uri(_animated_png())), {}, 400, "image_invalid"),
        (
            _image_message(_data_uri(b"\x89PNG\r\n\x1a\n" + b"\0" * 65_536)),
            {},
            413,
            "image_too_large",
        ),
        (_image_message(_data_uri(_image_bytes(size=(65, 64)))), {}, 413, "image_too_large"),
        (
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "a lake"},
                        {"type": "image_url", "image_url": {"url": _data_uri(_PNG)}},
                    ],
                }
            ],
            {},
            400,
            "mixed_input_unsupported",
        ),
        (
            [_text_message("a lake"), _image_message(_data_uri(_PNG))],
            {},
            400,
            "mixed_input_unsupported",
        ),
        (_image_message(_data_uri(_PNG)), {_HEADER: "query-v1"}, 400, "input_kind_not_supported"),
        (
            [
                {
                    "role": "user",
                    "content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}],
                }
            ],
            {},
            400,
            "invalid_request",
        ),
        ([{"role": "system", "content": "a"}], {}, 400, "invalid_request"),
        ([{"role": "user", "content": "a", "name": "x"}], {}, 400, "invalid_request"),
        ([{"role": "user", "content": []}], {}, 400, "invalid_request"),
        ([{"role": "user", "content": "   "}], {}, 400, "invalid_request"),
        (
            [[{"role": "user", "content": "a"}, {"role": "user", "content": "b"}]],
            {},
            400,
            "invalid_request",
        ),
        (
            [[{"role": "user", "content": f"q{index}"}] for index in range(33)],
            {},
            400,
            "invalid_request",
        ),
        (
            [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": _data_uri(_PNG), "detail": "high"},
                        }
                    ],
                }
            ],
            {},
            400,
            "invalid_request",
        ),
        ([], {}, 400, "invalid_request"),
    ],
)
def test_documented_rejections_never_reach_the_backend(
    project_root: Path,
    project_tmp: Path,
    messages: object,
    headers: dict[str, str],
    status: int,
    code: str,
) -> None:
    composition, factory = _compose(project_root, project_tmp)

    with TestClient(composition.app) as client:
        response = client.post(
            "/v1/embeddings",
            json={"model": _MODEL, "messages": messages},
            headers=headers,
        )

    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert factory.calls == []


def test_an_encoding_outside_the_configured_types_never_reaches_the_backend(
    project_root: Path,
    project_tmp: Path,
) -> None:
    composition, factory = _compose(
        project_root, project_tmp, allowed_image_media_types=("image/png",)
    )

    with TestClient(composition.app) as client:
        refused = client.post(
            "/v1/embeddings",
            json={
                "model": _MODEL,
                "messages": _image_message(_data_uri(_image_bytes("JPEG"), "image/jpeg")),
            },
        )
        accepted = client.post(
            "/v1/embeddings",
            json={"model": _MODEL, "messages": _image_message(_data_uri(_PNG))},
        )

    assert (refused.status_code, refused.json()["error"]["code"]) == (400, "image_invalid")
    assert accepted.status_code == 200
    assert [role for role, _values in factory.calls] == ["image"]


def test_a_text_only_service_refuses_image_parts(project_root: Path, project_tmp: Path) -> None:
    composition, factory = _compose(
        project_root,
        project_tmp,
        modalities=("text",),
        image_max_soft_tokens=None,
        max_images_per_input=None,
        max_image_bytes=None,
        max_image_pixels=None,
        allowed_image_media_types=(),
    )

    with TestClient(composition.app) as client:
        info = client.get("/v1/service-info").json()
        response = client.post(
            "/v1/embeddings",
            json={"model": _MODEL, "messages": _image_message(_data_uri(_PNG))},
        )

    assert info["modalities"] == ["text"]
    assert (response.status_code, response.json()["error"]["code"]) == (
        400,
        "modality_not_supported",
    )
    assert factory.calls == []


def test_base64_encoding_round_trips_the_float_vectors(
    project_root: Path,
    project_tmp: Path,
) -> None:
    composition, _factory = _compose(project_root, project_tmp)
    image = {"model": _MODEL, "messages": _image_message(_data_uri(_PNG))}

    with TestClient(composition.app) as client:
        as_float = client.post("/v1/embeddings", json={"model": _MODEL, "input": ["a", "b"]})
        as_base64 = client.post(
            "/v1/embeddings",
            json={"model": _MODEL, "input": ["a", "b"], "encoding_format": "base64"},
        )
        image_float = client.post("/v1/embeddings", json=image)
        image_base64 = client.post("/v1/embeddings", json={**image, "encoding_format": "base64"})

    for floats, encoded in ((as_float, as_base64), (image_float, image_base64)):
        assert floats.status_code == encoded.status_code == 200
        for plain, packed in zip(floats.json()["data"], encoded.json()["data"], strict=True):
            assert isinstance(packed["embedding"], str)
            raw = base64.b64decode(packed["embedding"], validate=True)
            assert len(raw) == 4 * 768
            assert list(struct.unpack("<768f", raw)) == plain["embedding"]


@given(st.lists(st.floats(width=32, allow_nan=False, allow_infinity=False), max_size=64))
def test_base64_embedding_is_little_endian_float32(values: list[float]) -> None:
    encoded = encode_base64_embedding(values)
    raw = base64.b64decode(encoded, validate=True)

    assert len(raw) == 4 * len(values)
    assert list(struct.unpack(f"<{len(values)}f", raw)) == values


def test_images_and_text_micro_batch_under_separate_batch_keys(
    project_root: Path,
    project_tmp: Path,
) -> None:
    composition, factory = _compose(project_root, project_tmp, batch_window_seconds=0.2)
    images = [
        {"model": _MODEL, "messages": _image_message(_data_uri(_image_bytes(color=(index, 0, 0))))}
        for index in range(2)
    ]
    texts = [{"model": _MODEL, "input": f"query {index}"} for index in range(2)]

    with TestClient(composition.app) as client:
        with ThreadPoolExecutor(max_workers=2) as pool:
            image_responses = tuple(
                pool.map(lambda body: client.post("/v1/embeddings", json=body), images)
            )
        with ThreadPoolExecutor(max_workers=2) as pool:
            text_responses = tuple(
                pool.map(lambda body: client.post("/v1/embeddings", json=body), texts)
            )
        with ThreadPoolExecutor(max_workers=4) as pool:
            mixed = tuple(
                pool.map(lambda body: client.post("/v1/embeddings", json=body), images + texts)
            )

    assert all(response.status_code == 200 for response in image_responses + text_responses + mixed)
    # Concurrent same-role requests share one backend call (non-sequential execution).
    assert [(role, len(inputs)) for role, inputs in factory.calls[:2]] == [
        ("image", 2),
        ("query", 2),
    ]
    assert composition.service.snapshot().max_observed_batch_requests == 2
    # A batch never mixes the image and text roles.
    for role, inputs in factory.calls:
        kinds = {isinstance(item, EmbeddingImage) for item in inputs}
        assert kinds == ({True} if role == "image" else {False})
    assert sum(len(inputs) for _role, inputs in factory.calls[2:]) == 4


def test_a_gemma_service_never_falls_back_to_the_qwen_call_shape(
    project_root: Path,
    project_tmp: Path,
) -> None:
    class QwenShapedBackend:
        async def encode(self, input_texts: Sequence[str], *, instruction: str | None) -> Any:
            raise AssertionError("must not be called")

        async def aclose(self) -> None:
            return None

    async def factory(_settings: ManagedEmbeddingSettings, *, device_id: str) -> Any:
        return QwenShapedBackend()

    composition = compose_managed_embedding_service(
        _resolved(project_root, project_tmp),
        backend_factory=factory,
        prompt_loader=lambda _settings: _PROMPTS,
    )
    with TestClient(composition.app) as client:
        response = client.post("/v1/embeddings", json={"model": _MODEL, "input": "x"})

    assert (response.status_code, response.json()["error"]["code"]) == (
        503,
        "managed_embedding_failed",
    )


def test_composition_selects_the_family_backend_lazily(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    constructed: list[dict[str, Any]] = []

    class RecordingGemmaFactory:
        def __init__(self, **kwargs: Any) -> None:
            constructed.append(kwargs)

        async def __call__(self, _settings: ManagedEmbeddingSettings, *, device_id: str) -> Any:
            raise AssertionError("composition must not load a worker")

    monkeypatch.setattr(
        gemma_backend_module, "TransformersEmbeddingGemma2BackendFactory", RecordingGemmaFactory
    )
    composition = compose_managed_embedding_service(
        _resolved(project_root, project_tmp),
        prompt_loader=lambda _settings: _PROMPTS,
    )
    assert [set(kwargs) for kwargs in constructed] == [{"prompt_loader"}]
    # The worker applies the very prompt record whose hashes service-info reports.
    assert constructed[0]["prompt_loader"](composition.service.settings) is _PROMPTS


def test_composition_fails_closed_on_unverified_or_mismatched_prompts(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = _resolved(project_root, project_tmp)

    def refuse(_settings: ManagedEmbeddingSettings) -> EmbeddingGemma2Prompts:
        raise EmbeddingGemma2ArtifactError()

    with pytest.raises(KnowledgeRuntimeConfigurationError):
        compose_managed_embedding_service(
            resolved, backend_factory=RoleFactory(), prompt_loader=refuse
        )
    mismatched = EmbeddingGemma2Prompts(
        query_prompt_name="CodeRetrieval",
        query="task: code retrieval | query: ",
        document_prompt_name="Document",
        document="title: none | text: ",
    )
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="prompt names"):
        compose_managed_embedding_service(
            resolved,
            backend_factory=RoleFactory(),
            prompt_loader=lambda _settings: mismatched,
        )


def _qwen_composition(project_root: Path, project_tmp: Path) -> Any:
    return compose_managed_embedding_service(
        embedding_service_resolved(project_root, project_tmp), backend_factory=RoleFactory()
    )


def test_the_app_derives_the_served_identity_and_takes_no_supplied_one(
    project_root: Path,
    project_tmp: Path,
) -> None:
    # Review-1 P3: a supplied identity was compared on four fields only. The builder now
    # derives every field exactly as the composition does, so none can be substituted.
    composition, _factory = _compose(project_root, project_tmp)
    service = composition.service
    api = composition.api_settings
    qwen = _qwen_composition(project_root, project_tmp)
    supplied = embeddinggemma2_prompt_identity(
        allow_tf32=False,
        query_prompt=_PROMPTS.query,
        document_prompt=_PROMPTS.document,
        dtype="bfloat16",
        max_length_tokens=512,
        dimensions=768,
        modalities=("text", "image"),
    )
    for field, value in (
        ("revision", "0" * 40),
        ("dtype", "float32"),
        ("max_length_tokens", 2048),
        ("prompt_template_id", "wrong-template"),
        ("query_prompt_sha256", "0" * 64),
        ("document_prompt_sha256", "0" * 64),
    ):
        with pytest.raises(TypeError):
            create_managed_embedding_app(  # type: ignore[call-arg]
                service=service,
                api_settings=api,
                model=_MODEL,
                dimensions=768,
                identity=replace(supplied, **{field: value}),
            )

    with pytest.raises(ValueError, match="snapshot prompt record"):
        create_managed_embedding_app(
            service=service, api_settings=api, model=_MODEL, dimensions=768
        )
    with pytest.raises(ValueError, match="takes no snapshot prompt record"):
        create_managed_embedding_app(
            service=qwen.service,
            api_settings=qwen.api_settings,
            model=qwen.service.settings.model,
            dimensions=qwen.service.settings.dimensions,
            prompts=_PROMPTS,
        )
    renamed = EmbeddingGemma2Prompts(
        query_prompt_name="CodeRetrieval",
        query=_PROMPTS.query,
        document_prompt_name="Document",
        document=_PROMPTS.document,
    )
    for model, dimensions, prompts in (
        ("Qwen/Qwen3-Embedding-0.6B", 768, _PROMPTS),
        (_MODEL, 512, _PROMPTS),
        (_MODEL, 768, renamed),
    ):
        with pytest.raises(ValueError, match=r"does not match|prompt names"):
            create_managed_embedding_app(
                service=service,
                api_settings=api,
                model=model,
                dimensions=dimensions,
                prompts=prompts,
            )

    # The direct builder and the composition advertise the same complete identity.
    for built, settings, prompts in (
        (composition, service.settings, _PROMPTS),
        (qwen, qwen.service.settings, None),
    ):
        app = create_managed_embedding_app(
            service=built.service,
            api_settings=built.api_settings,
            model=settings.model,
            dimensions=settings.dimensions,
            prompts=prompts,
        )
        expected = served_embedding_identity(settings, prompts).as_dict()
        with TestClient(app) as direct, TestClient(built.app) as composed:
            assert direct.get("/v1/service-info").json()["identity"] == expected
            assert composed.get("/v1/service-info").json()["identity"] == expected
        assert set(expected) == {
            "allow_tf32",
            "family",
            "model",
            "revision",
            "dtype",
            "max_length_tokens",
            "dimensions",
            "modalities",
            "prompt_template_id",
            "query_prompt_sha256",
            "document_prompt_sha256",
        }


@pytest.mark.parametrize(
    "update",
    [
        {"revision": "0" * 40},
        {"model": "google/embeddinggemma-3"},
        {"dtype": "float16"},
        {"max_length_tokens": 1024},
        {"dimensions": 512},
        {"modalities": ("text",)},
    ],
)
def test_served_identity_refuses_settings_that_drift_from_the_approved_identity(
    project_root: Path,
    project_tmp: Path,
    update: dict[str, object],
) -> None:
    composition, _factory = _compose(project_root, project_tmp)
    settings = composition.service.settings
    # ``model_copy`` skips validation: it models a settings record the contract never
    # produced. The derivation must still refuse to describe it as the approved identity
    # whenever a constant field (model, revision) disagrees; derived fields follow it.
    drifted = settings.model_copy(update=update)
    if set(update) <= {"model", "revision"}:
        with pytest.raises(ValueError, match="does not match the served settings"):
            served_embedding_identity(drifted, _PROMPTS)
    else:
        identity = served_embedding_identity(drifted, _PROMPTS)
        field = next(iter(update))
        assert getattr(identity, field) == update[field]
