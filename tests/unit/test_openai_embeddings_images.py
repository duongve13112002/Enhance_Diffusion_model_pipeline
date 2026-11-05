"""The embedding client's image path: wire shape, role acknowledgement, identity (T-VL-EMBED).

Evidence class: ``unit`` with a labelled in-process transport; no network and no model. The wire is
the vLLM-style ``messages`` form, one conversation per image, ``data:`` URIs only. The image role is
fixed by the modality, so the endpoint must echo ``image-v1`` or the reply is refused.
"""

from __future__ import annotations

import base64
from typing import Any

import pytest

from image_correction.openai_embeddings import (
    AsyncOpenAIEmbeddingClient,
    EmbeddingRoleReply,
    OpenAIEmbeddingConfig,
    OpenAIEmbeddingError,
)
from tests.unit.test_openai_embeddings import SECRET, config, response

DIGEST = "c" * 64
PNG = b"\x89PNG\r\n\x1a\nunit-test-bytes"


def _config(**overrides: Any) -> OpenAIEmbeddingConfig:
    return config(backend_extension_policy="input_kind_header_v1", **overrides)


class ImageTransport:
    """Labelled double: records the call and returns a scripted role reply."""

    def __init__(self, reply: object | None = None, *, with_method: bool = True) -> None:
        self.reply = reply
        self.calls: list[dict[str, Any]] = []
        self.closed = 0
        if not with_method:
            self.create_image_embeddings = None  # type: ignore[assignment]

    async def create_image_embeddings(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        if self.reply is None:
            return EmbeddingRoleReply(response=response(), acknowledged_input_kind="image-v1")
        return self.reply

    async def create_embeddings(self, **kwargs: Any) -> object:  # pragma: no cover - unused
        raise AssertionError("the image path must not use the text operation")

    async def close(self) -> None:
        self.closed += 1


def _client(transport: ImageTransport, **overrides: Any) -> AsyncOpenAIEmbeddingClient:
    return AsyncOpenAIEmbeddingClient(_config(**overrides), lambda: SECRET, transport=transport)


@pytest.mark.asyncio
async def test_images_travel_as_one_data_uri_conversation_each() -> None:
    transport = ImageTransport()
    result = await _client(transport).embed_images(
        [("image/png", PNG), ("image/jpeg", b"jpeg-bytes")], max_image_bytes=64
    )
    assert result.vectors == ((1.0, 2.0, 3.0), (4.0, 5.0, 6.0))
    (call,) = transport.calls
    assert call["model"] == "reviewed-embedding-model" and call["dimensions"] == 3
    assert call["bind_identity"] is False
    expected = [
        [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{media};base64,{base64.b64encode(data).decode()}"
                        },
                    }
                ],
            }
        ]
        for media, data in (("image/png", PNG), ("image/jpeg", b"jpeg-bytes"))
    ]
    assert call["conversations"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("echo", [None, "document", "query", "image-v2", ""])
async def test_an_endpoint_that_does_not_echo_the_image_role_is_refused(echo: str | None) -> None:
    transport = ImageTransport(
        EmbeddingRoleReply(response=response(), acknowledged_input_kind=echo)
    )
    with pytest.raises(OpenAIEmbeddingError) as raised:
        await _client(transport).embed_images([("image/png", PNG)], max_image_bytes=64)
    assert raised.value.code == "embedding_role_not_acknowledged"


@pytest.mark.asyncio
async def test_a_bare_response_without_a_role_reply_is_refused() -> None:
    transport = ImageTransport(response())
    with pytest.raises(OpenAIEmbeddingError) as raised:
        await _client(transport).embed_images([("image/png", PNG)], max_image_bytes=64)
    assert raised.value.code == "embedding_role_not_acknowledged"


@pytest.mark.asyncio
async def test_identity_binding_requires_a_valid_digest_and_returns_it() -> None:
    good = ImageTransport(
        EmbeddingRoleReply(
            response=response(indexes=(0,), vectors=((1.0, 2.0, 3.0),), _identity_sha256=DIGEST),
            acknowledged_input_kind="image-v1",
        )
    )
    result = await _client(good).embed_images(
        [("image/png", PNG)], max_image_bytes=64, bind_identity=True
    )
    assert result.identity_sha256 == DIGEST
    assert good.calls[0]["bind_identity"] is True
    for bad in (None, "", "not-a-digest", DIGEST.upper(), DIGEST[:-1]):
        transport = ImageTransport(
            EmbeddingRoleReply(
                response=response(indexes=(0,), vectors=((1.0, 2.0, 3.0),), _identity_sha256=bad),
                acknowledged_input_kind="image-v1",
            )
        )
        with pytest.raises(OpenAIEmbeddingError) as raised:
            await _client(transport).embed_images(
                [("image/png", PNG)], max_image_bytes=64, bind_identity=True
            )
        assert raised.value.code == "embedding_identity_unavailable"


@pytest.mark.asyncio
async def test_a_transport_without_image_support_is_refused() -> None:
    transport = ImageTransport(with_method=False)
    with pytest.raises(OpenAIEmbeddingError) as raised:
        await _client(transport).embed_images([("image/png", PNG)], max_image_bytes=64)
    assert raised.value.code == "embedding_image_unsupported"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("images", "bound", "code"),
    [
        ([], 64, "embedding_batch_size_invalid"),
        ([("image/png", PNG)] * 5, 64, "embedding_batch_size_invalid"),
        ([("image/gif", PNG)], 64, "embedding_input_invalid"),
        ([("image/png", b"")], 64, "embedding_input_invalid"),
        ([("image/png", "text")], 64, "embedding_input_invalid"),
        ([("image/png", PNG, 1)], 64, "embedding_input_invalid"),
        ([("image/png", PNG)], 4, "embedding_input_too_large"),
        ([("image/png", PNG)], 0, "embedding_input_invalid"),
        ([("image/png", PNG)], True, "embedding_input_invalid"),
    ],
)
async def test_bad_batches_fail_before_the_transport(
    images: list[Any], bound: Any, code: str
) -> None:
    transport = ImageTransport()
    with pytest.raises(OpenAIEmbeddingError) as raised:
        await _client(transport).embed_images(images, max_image_bytes=bound)
    assert raised.value.code == code
    assert transport.calls == []


@pytest.mark.asyncio
async def test_a_closed_client_refuses_images() -> None:
    transport = ImageTransport()
    instance = _client(transport)
    await instance.close()
    with pytest.raises(OpenAIEmbeddingError) as raised:
        await instance.embed_images([("image/png", PNG)], max_image_bytes=64)
    assert raised.value.code == "embedding_client_closed"
    assert transport.calls == []
