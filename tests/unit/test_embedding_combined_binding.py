"""Combined role/identity wire regressions; real SDK with in-memory HTTP doubles only."""

from __future__ import annotations

import json
from typing import Any, Literal

import httpx2 as httpx
import openai
import pytest

from image_correction.embedding_families import (
    EMBEDDING_IDENTITY_REQUEST_HEADER,
    EMBEDDING_IDENTITY_RESPONSE_HEADER,
    EMBEDDING_IDENTITY_SCHEMA,
)
from image_correction.openai_embeddings import (
    EMBEDDING_INPUT_KIND_HEADER,
    AsyncOpenAIEmbeddingClient,
    EmbeddingBatchResult,
    EmbeddingRoleReply,
    OpenAIEmbeddingClient,
    OpenAIEmbeddingError,
)
from tests.unit import test_embedding_role_header as wire

_RESPONSE_IDENTITY = "ab" * 32


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
@pytest.mark.parametrize("role", ["query", "document"])
@pytest.mark.parametrize(
    "fault,expected_code",
    [
        ("valid", None),
        ("missing_identity", "embedding_identity_unavailable"),
        ("request_identity", "embedding_identity_unavailable"),
        ("uppercase_identity", "embedding_identity_unavailable"),
        ("padded_identity", "embedding_identity_unavailable"),
        ("missing_role", "embedding_role_not_acknowledged"),
        ("wrong_role", "embedding_role_not_acknowledged"),
    ],
)
async def test_combined_echoes_use_one_raw_response(
    monkeypatch: pytest.MonkeyPatch,
    asynchronous: bool,
    role: Literal["query", "document"],
    fault: str,
    expected_code: str | None,
) -> None:
    """Each response echo is scripted independently; a valid body cannot supply it."""

    for name in wire.FORBIDDEN_AMBIENT_OPENAI_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    calls: list[httpx.Request] = []
    role_value = role + "-v1"
    headers = {
        EMBEDDING_INPUT_KIND_HEADER: role_value,
        EMBEDDING_IDENTITY_RESPONSE_HEADER: _RESPONSE_IDENTITY,
    }
    if fault == "missing_identity":
        del headers[EMBEDDING_IDENTITY_RESPONSE_HEADER]
    elif fault == "request_identity":
        # A transport mutant that copies the request sees "0.2", never this digest.
        headers[EMBEDDING_IDENTITY_RESPONSE_HEADER] = EMBEDDING_IDENTITY_SCHEMA
    elif fault == "uppercase_identity":
        headers[EMBEDDING_IDENTITY_RESPONSE_HEADER] = _RESPONSE_IDENTITY.upper()
    elif fault == "padded_identity":
        headers[EMBEDDING_IDENTITY_RESPONSE_HEADER] = _RESPONSE_IDENTITY + " "
    elif fault == "missing_role":
        del headers[EMBEDDING_INPUT_KIND_HEADER]
    elif fault == "wrong_role":
        headers[EMBEDDING_INPUT_KIND_HEADER] = "document-v1" if role == "query" else "query-v1"

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert request.url.path == "/v1/embeddings"
        assert request.headers[EMBEDDING_INPUT_KIND_HEADER] == role_value
        assert request.headers[EMBEDDING_IDENTITY_REQUEST_HEADER] == EMBEDDING_IDENTITY_SCHEMA
        assert json.loads(request.content) == {
            "input": ["raw input"],
            "model": "reviewed-embedding-model",
            "dimensions": 3,
            "encoding_format": "float",
        }
        # Even a body that forges a valid internal field must not replace a missing echo.
        body = wire._response(1) | {"_identity_sha256": "cd" * 32}
        return httpx.Response(200, json=body, headers=headers)

    config = wire._header_config(request_timeout_seconds=30.0)

    def verify(result: EmbeddingBatchResult) -> None:
        assert result.identity_sha256 == _RESPONSE_IDENTITY
        assert result.vectors == ((1.0, 0.0, 0.0),)

    if asynchronous:
        async_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(openai, "DefaultAsyncHttpxClient", lambda **_kwargs: async_http)
        async with AsyncOpenAIEmbeddingClient(config, lambda: wire.SECRET) as client:
            if expected_code is None:
                verify(await client.embed(("raw input",), input_kind=role, bind_identity=True))
            else:
                with pytest.raises(OpenAIEmbeddingError) as caught:
                    await client.embed(("raw input",), input_kind=role, bind_identity=True)
                assert caught.value.code == expected_code
            assert client._active_requests == 0
        assert async_http.is_closed
    else:
        sync_http = httpx.Client(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(openai, "DefaultHttpxClient", lambda **_kwargs: sync_http)
        with OpenAIEmbeddingClient(config, lambda: wire.SECRET) as sync_client:
            if expected_code is None:
                verify(sync_client.embed(("raw input",), input_kind=role, bind_identity=True))
            else:
                with pytest.raises(OpenAIEmbeddingError) as caught:
                    sync_client.embed(("raw input",), input_kind=role, bind_identity=True)
                assert caught.value.code == expected_code
            assert sync_client._active_requests == 0
        assert sync_http.is_closed
    assert len(calls) == 1


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
@pytest.mark.parametrize("reply_shape", ["bare", "role_only", "combined"])
async def test_injected_combined_reply_must_carry_both_echoes(
    asynchronous: bool, reply_shape: str
) -> None:
    """Injected transports also refuse a reply type or body missing a required echo."""

    body: dict[str, Any] = wire._response(1)
    body["_identity_sha256"] = _RESPONSE_IDENTITY
    if reply_shape == "bare":
        reply: object = body
        expected_code = "embedding_role_not_acknowledged"
    elif reply_shape == "role_only":
        reply = EmbeddingRoleReply(wire._response(1), "query-v1")
        expected_code = "embedding_identity_unavailable"
    else:
        reply = EmbeddingRoleReply(body, "query-v1")
        expected_code = None

    def respond(kwargs: dict[str, Any]) -> object:
        assert kwargs["extra_headers"] == {
            EMBEDDING_INPUT_KIND_HEADER: "query-v1",
            EMBEDDING_IDENTITY_REQUEST_HEADER: EMBEDDING_IDENTITY_SCHEMA,
        }
        return reply

    class SyncDouble:
        def create_embeddings(self, **kwargs: Any) -> object:
            return respond(kwargs)

        def close(self) -> None:
            pass

    class AsyncDouble:
        async def create_embeddings(self, **kwargs: Any) -> object:
            return respond(kwargs)

        async def close(self) -> None:
            pass

    if asynchronous:
        async with AsyncOpenAIEmbeddingClient(
            wire._header_config(), lambda: wire.SECRET, transport=AsyncDouble()
        ) as client:
            if expected_code is None:
                assert (
                    await client.embed(("raw",), input_kind="query", bind_identity=True)
                ).identity_sha256 == _RESPONSE_IDENTITY
            else:
                with pytest.raises(OpenAIEmbeddingError) as caught:
                    await client.embed(("raw",), input_kind="query", bind_identity=True)
                assert caught.value.code == expected_code
            assert client._active_requests == 0
    else:
        with OpenAIEmbeddingClient(
            wire._header_config(), lambda: wire.SECRET, transport=SyncDouble()
        ) as sync_client:
            if expected_code is None:
                assert (
                    sync_client.embed(("raw",), input_kind="query", bind_identity=True)
                ).identity_sha256 == _RESPONSE_IDENTITY
            else:
                with pytest.raises(OpenAIEmbeddingError) as caught:
                    sync_client.embed(("raw",), input_kind="query", bind_identity=True)
                assert caught.value.code == expected_code
            assert sync_client._active_requests == 0


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
async def test_identity_opt_in_refuses_client_owned_prompts(asynchronous: bool) -> None:
    if asynchronous:
        transport = wire.RecordingTransport()
        async with AsyncOpenAIEmbeddingClient(
            wire._config(), lambda: wire.SECRET, transport=transport
        ) as client:
            with pytest.raises(OpenAIEmbeddingError) as caught:
                await client.embed(("raw",), bind_identity=True)
        assert not transport.calls
    else:
        sync_transport = wire.RecordingSyncTransport()
        with (
            OpenAIEmbeddingClient(
                wire._config(), lambda: wire.SECRET, transport=sync_transport
            ) as sync_client,
            pytest.raises(OpenAIEmbeddingError) as caught,
        ):
            sync_client.embed(("raw",), bind_identity=True)
        assert not sync_transport.calls
    assert caught.value.code == "embedding_identity_unavailable"
