"""Prompt ownership on the external embedding path (R3-E2 PM decision 1).

Evidence class: ``mock or contract``. The OpenAI embeddings clients, the knowledge
runtime adapter and the embed-serve HTTP app are the real implementations; transports
and model backends are labelled test doubles, and nothing reaches the network.

Invariant under test: on every path exactly one owner applies the prompt. A client-owned
path formats only Qwen queries and sends no role header; a server-owned path sends raw
text plus the role header, and the server selects the prompt from that role.

Second invariant (attempt 2, review-1 P2): the role header is used only on the strength
of ``openai_embeddings_role_probe_v1`` evidence naming the exact external service, and
every role request must be echoed by the endpoint. Plain evidence, absent evidence,
mismatched evidence or an unechoed role fails closed.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import openai
import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import knowledge_production
from image_correction import openai_embeddings as embedding_module
from image_correction.config import RuntimeSettings, load_runtime_settings, resolve_runtime_settings
from image_correction.embedding_gemma2_artifacts import EmbeddingGemma2Prompts
from image_correction.embedding_server import compose_managed_embedding_service
from image_correction.knowledge_production import compose_production_embedding_runtime
from image_correction.knowledge_runtime import (
    ExternalEmbeddingRuntime,
    KnowledgeRuntimeConfigurationError,
    assemble_knowledge_runtime_settings,
    load_external_embedding_capability_evidence,
    verify_external_embedding_capability_evidence,
)
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingSettings,
)
from image_correction.openai_embeddings import (
    EMBEDDING_INPUT_KIND_HEADER,
    EMBEDDING_ROLE_PROBE_REVISION,
    AsyncOpenAIEmbeddingClient,
    EmbeddingBatchResult,
    EmbeddingProbeEvidence,
    EmbeddingRoleProbeEvidence,
    EmbeddingRoleReply,
    OpenAIEmbeddingClient,
    OpenAIEmbeddingConfig,
    OpenAIEmbeddingError,
)
from image_correction.openai_transport_safety import FORBIDDEN_AMBIENT_OPENAI_VARIABLES
from image_correction.qwen_embedding_backend import format_qwen_embedding_query
from tests.support.embedding_service_profile import (
    embedding_service_payload,
    embedding_service_resolved,
)

SECRET = "unit-test-secret-never-expose"
INSTRUCTION = "Represent the query for retrieval:"
_PLAIN_KEYS = {"input_texts", "model", "dimensions", "encoding_format", "timeout_seconds"}
_GEMMA_MODEL = "google/embeddinggemma-2"
_GEMMA_REVISION = "914f7f89142e33e77833254d9c9b90c3cef7303b"
_QWEN_MODEL = "Qwen/Qwen3-Embedding-0.6B"
_PROMPTS = EmbeddingGemma2Prompts(
    query_prompt_name="SearchQuery",
    query="task: search result | query: ",
    document_prompt_name="Document",
    document="title: none | text: ",
)


def _config(**overrides: Any) -> OpenAIEmbeddingConfig:
    values: dict[str, Any] = {
        "protocol": "openai_embeddings",
        "protocol_revision": "openai-3.13.0",
        "endpoint_route": "/embeddings",
        "base_url": "https://embeddings.internal.example:8443/v1",
        "model": "reviewed-embedding-model",
        "dimensions": 3,
        "encoding_format": "float",
        "max_batch_size": 4,
        "max_concurrent_requests": 2,
        "request_timeout_seconds": 2.0,
        "max_input_characters": 64,
        "max_response_bytes": 4_096,
        "transport_retries": 0,
        "backend_extension_policy": "forbid",
    }
    values.update(overrides)
    return OpenAIEmbeddingConfig.model_validate(values)


def _header_config(**overrides: Any) -> OpenAIEmbeddingConfig:
    return _config(backend_extension_policy="input_kind_header_v1", **overrides)


_ROLE_VECTORS = {None: [1.0, 0.0, 0.0], "query-v1": [1.0, 0.0, 0.0], "document-v1": [0.0, 1.0, 0.0]}


def _response(
    count: int,
    *,
    model: str = "reviewed-embedding-model",
    vector: Sequence[float] = (1.0, 0.0, 0.0),
) -> dict[str, object]:
    return {
        "object": "list",
        "model": model,
        "data": [
            {"object": "embedding", "index": index, "embedding": list(vector)}
            for index in range(count)
        ],
    }


def _role_reply(kwargs: Mapping[str, Any]) -> object:
    """Answer like this project's embed-serve: a role-specific vector and the role echo."""

    headers = kwargs.get("extra_headers")
    if headers is None:
        return _response(len(kwargs["input_texts"]))
    role = headers[EMBEDDING_INPUT_KIND_HEADER]
    return EmbeddingRoleReply(
        response=_response(len(kwargs["input_texts"]), vector=_ROLE_VECTORS[role]),
        acknowledged_input_kind=role,
    )


class RecordingTransport:
    """Test double: records every async call; role calls get a role vector and the echo."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.closed = 0

    async def create_embeddings(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        return _role_reply(kwargs)

    async def close(self) -> None:
        self.closed += 1


class RecordingSyncTransport:
    """Synchronous test double with the same role-aware answers."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.closed = 0

    def create_embeddings(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        return _role_reply(kwargs)

    def close(self) -> None:
        self.closed += 1


class HeaderIgnoringTransport:
    """Test double of a plain OpenAI-compatible endpoint: it accepts ``extra_headers``
    but neither echoes nor applies the role (the review-1 probe double)."""

    def __init__(self, *, model: str = "reviewed-embedding-model", dimensions: int = 3) -> None:
        self.calls: list[dict[str, Any]] = []
        self._model = model
        self._vector = (1.0,) + (0.0,) * (dimensions - 1)

    async def create_embeddings(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        return _response(len(kwargs["input_texts"]), model=self._model, vector=self._vector)

    async def close(self) -> None:
        return None


class HeaderIgnoringSyncTransport:
    """Synchronous twin of ``HeaderIgnoringTransport``."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def create_embeddings(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        return _response(len(kwargs["input_texts"]))

    def close(self) -> None:
        return None


class ScriptedRoleTransport:
    """Test double returning a role reply with a scripted echo and vector per role."""

    def __init__(self, echoes: Mapping[str, object], vectors: Mapping[str, Sequence[float]]):
        self._echoes = echoes
        self._vectors = vectors

    async def create_embeddings(self, **kwargs: Any) -> object:
        return self._reply(kwargs)

    def _reply(self, kwargs: Mapping[str, Any]) -> object:
        role = kwargs["extra_headers"][EMBEDDING_INPUT_KIND_HEADER]
        return EmbeddingRoleReply(
            response=_response(len(kwargs["input_texts"]), vector=self._vectors[role]),
            acknowledged_input_kind=cast(Any, self._echoes[role]),
        )

    async def close(self) -> None:
        return None


class ScriptedRoleSyncTransport(ScriptedRoleTransport):
    def create_embeddings(self, **kwargs: Any) -> object:  # type: ignore[override]
        return self._reply(kwargs)

    def close(self) -> None:  # type: ignore[override]
        return None


class NoSeamTransport:
    """Test double with the pre-R3-E2 keyword set and no ``extra_headers`` seam."""

    def __init__(self) -> None:
        self.calls = 0
        self.closed = 0

    async def create_embeddings(
        self,
        *,
        input_texts: Sequence[str],
        model: str,
        dimensions: int | None,
        encoding_format: str,
        timeout_seconds: float,
    ) -> object:
        self.calls += 1
        return _response(len(input_texts))

    async def close(self) -> None:
        self.closed += 1


class NoSeamSyncTransport:
    """Synchronous test double without the ``extra_headers`` seam."""

    def __init__(self) -> None:
        self.calls = 0

    def create_embeddings(
        self,
        *,
        input_texts: Sequence[str],
        model: str,
        dimensions: int | None,
        encoding_format: str,
        timeout_seconds: float,
    ) -> object:
        self.calls += 1
        return _response(len(input_texts))

    def close(self) -> None:
        return None


@pytest.mark.parametrize("policy", ["forbid", "input_kind_header_v1"])
def test_config_accepts_the_two_extension_policies(policy: str) -> None:
    assert _config(backend_extension_policy=policy).backend_extension_policy == policy


@pytest.mark.parametrize("policy", ["extra_body", "input_kind_header_v2", "", None])
def test_config_rejects_every_other_extension_policy(policy: object) -> None:
    with pytest.raises(ValidationError):
        _config(backend_extension_policy=policy)


async def test_forbid_policy_keeps_the_plain_call_shape_and_refuses_a_role() -> None:
    transport = RecordingTransport()
    sync_transport = RecordingSyncTransport()
    async with AsyncOpenAIEmbeddingClient(_config(), lambda: SECRET, transport=transport) as client:
        await client.embed(("first", "second"))
        for kind in ("query", "document"):
            with pytest.raises(OpenAIEmbeddingError) as caught:
                await client.embed(("first",), input_kind=kind)  # type: ignore[arg-type]
            assert caught.value.code == "embedding_extension_forbidden"
    with OpenAIEmbeddingClient(_config(), lambda: SECRET, transport=sync_transport) as sync:
        sync.embed(("first",))
        with pytest.raises(OpenAIEmbeddingError) as sync_caught:
            sync.embed(("first",), input_kind="document")
        assert sync_caught.value.code == "embedding_extension_forbidden"

    assert [set(call) for call in transport.calls] == [_PLAIN_KEYS]
    assert [set(call) for call in sync_transport.calls] == [_PLAIN_KEYS]
    assert transport.calls[0]["input_texts"] == ("first", "second")
    assert transport.closed == 1 and sync_transport.closed == 1


@pytest.mark.parametrize(("kind", "value"), [("query", "query-v1"), ("document", "document-v1")])
async def test_header_policy_sends_raw_text_and_only_the_role_header(
    kind: str,
    value: str,
) -> None:
    transport = RecordingTransport()
    sync_transport = RecordingSyncTransport()
    settings = _header_config()
    async with AsyncOpenAIEmbeddingClient(settings, lambda: SECRET, transport=transport) as client:
        result = await client.embed(("raw text",), input_kind=kind)  # type: ignore[arg-type]
    with OpenAIEmbeddingClient(settings, lambda: SECRET, transport=sync_transport) as sync:
        sync_result = sync.embed(("raw text",), input_kind=kind)  # type: ignore[arg-type]

    assert result.vectors == sync_result.vectors == (tuple(_ROLE_VECTORS[value]),)
    for call in [*transport.calls, *sync_transport.calls]:
        assert set(call) == _PLAIN_KEYS | {"extra_headers"}
        assert call["extra_headers"] == {EMBEDDING_INPUT_KIND_HEADER: value}
        assert call["input_texts"] == ("raw text",)
    assert len(transport.calls) == 1 and len(sync_transport.calls) == 1


async def test_role_probe_records_both_acknowledged_roles_with_distinct_vectors() -> None:
    transport = RecordingTransport()
    sync_transport = RecordingSyncTransport()
    settings = _header_config()
    async with AsyncOpenAIEmbeddingClient(settings, lambda: SECRET, transport=transport) as client:
        evidence = await client.probe_roles(("raw text",), backend_revision="embed-serve-test")
    with OpenAIEmbeddingClient(settings, lambda: SECRET, transport=sync_transport) as sync:
        sync_evidence = sync.probe_roles(("raw text",), backend_revision="embed-serve-test")

    assert evidence == sync_evidence
    assert evidence.probe_revision == EMBEDDING_ROLE_PROBE_REVISION
    assert evidence.backend_extension_policy == "input_kind_header_v1"
    assert [
        (role.input_kind, role.header_value, role.acknowledged_value) for role in evidence.roles
    ] == [
        ("query", "query-v1", "query-v1"),
        ("document", "document-v1", "document-v1"),
    ]
    assert evidence.roles[0].vectors_sha256 != evidence.roles[1].vectors_sha256
    assert [call["extra_headers"] for call in transport.calls] == [
        {EMBEDDING_INPUT_KIND_HEADER: "query-v1"},
        {EMBEDDING_INPUT_KIND_HEADER: "document-v1"},
    ]
    assert all(call["input_texts"] == ("raw text",) for call in transport.calls)


async def test_each_probe_refuses_the_policy_it_cannot_qualify() -> None:
    async with (
        AsyncOpenAIEmbeddingClient(
            _header_config(), lambda: SECRET, transport=RecordingTransport()
        ) as header_client,
        AsyncOpenAIEmbeddingClient(
            _config(), lambda: SECRET, transport=RecordingTransport()
        ) as plain_client,
    ):
        with pytest.raises(OpenAIEmbeddingError) as plain_on_header:
            await header_client.probe(("x",), backend_revision="r")
        with pytest.raises(OpenAIEmbeddingError) as role_on_forbid:
            await plain_client.probe_roles(("x",), backend_revision="r")
    with (
        OpenAIEmbeddingClient(
            _header_config(), lambda: SECRET, transport=RecordingSyncTransport()
        ) as sync,
        pytest.raises(OpenAIEmbeddingError) as sync_plain,
    ):
        sync.probe(("x",), backend_revision="r")
    with (
        OpenAIEmbeddingClient(
            _config(), lambda: SECRET, transport=RecordingSyncTransport()
        ) as sync,
        pytest.raises(OpenAIEmbeddingError) as sync_role,
    ):
        sync.probe_roles(("x",), backend_revision="r")

    assert {
        error.value.code for error in (plain_on_header, role_on_forbid, sync_plain, sync_role)
    } == {"embedding_probe_policy_mismatch"}


async def test_role_requests_fail_closed_on_an_endpoint_that_ignores_the_header() -> None:
    # Review-1 P2 reproduction: a plain endpoint accepts but ignores the role header.
    transport = HeaderIgnoringTransport()
    sync_transport = HeaderIgnoringSyncTransport()
    async with AsyncOpenAIEmbeddingClient(
        _header_config(), lambda: SECRET, transport=transport
    ) as client:
        for call in (
            client.embed(("lake",), input_kind="query"),
            client.embed(("lake",), input_kind="document"),
            client.probe_roles(("lake",), backend_revision="r"),
        ):
            with pytest.raises(OpenAIEmbeddingError) as caught:
                await call
            assert caught.value.code == "embedding_role_not_acknowledged"
        assert client._active_requests == 0
    with OpenAIEmbeddingClient(_header_config(), lambda: SECRET, transport=sync_transport) as sync:
        for kind in ("query", "document"):
            with pytest.raises(OpenAIEmbeddingError) as sync_caught:
                sync.embed(("lake",), input_kind=kind)  # type: ignore[arg-type]
            assert sync_caught.value.code == "embedding_role_not_acknowledged"
        with pytest.raises(OpenAIEmbeddingError) as sync_probe:
            sync.probe_roles(("lake",), backend_revision="r")
        assert sync_probe.value.code == "embedding_role_not_acknowledged"
        assert sync._active_requests == 0
    assert len(transport.calls) == 3 and len(sync_transport.calls) == 3


_DISTINCT = {"query-v1": (1.0, 0.0, 0.0), "document-v1": (0.0, 1.0, 0.0)}


@pytest.mark.parametrize(
    ("echoes", "vectors", "code"),
    [
        # Missing, swapped, recased, repeated or extended echoes are not acknowledgements.
        ({"query-v1": None, "document-v1": None}, _DISTINCT, "embedding_role_not_acknowledged"),
        (
            {"query-v1": "document-v1", "document-v1": "query-v1"},
            _DISTINCT,
            "embedding_role_not_acknowledged",
        ),
        (
            {"query-v1": "QUERY-V1", "document-v1": "document-v1"},
            _DISTINCT,
            "embedding_role_not_acknowledged",
        ),
        (
            {"query-v1": "query-v1", "document-v1": "document-v1, document-v1"},
            _DISTINCT,
            "embedding_role_not_acknowledged",
        ),
        (
            {"query-v1": "query-v1 ", "document-v1": "document-v1"},
            _DISTINCT,
            "embedding_role_not_acknowledged",
        ),
        # An echo without role processing: both roles yield the same vectors.
        (
            {"query-v1": "query-v1", "document-v1": "document-v1"},
            {"query-v1": (1.0, 0.0, 0.0), "document-v1": (1.0, 0.0, 0.0)},
            "embedding_role_not_processed",
        ),
    ],
)
async def test_role_probe_requires_an_exact_echo_and_role_processing(
    echoes: dict[str, object],
    vectors: dict[str, Sequence[float]],
    code: str,
) -> None:
    async with AsyncOpenAIEmbeddingClient(
        _header_config(), lambda: SECRET, transport=ScriptedRoleTransport(echoes, vectors)
    ) as client:
        with pytest.raises(OpenAIEmbeddingError) as caught:
            await client.probe_roles(("lake",), backend_revision="r")
    with (
        OpenAIEmbeddingClient(
            _header_config(),
            lambda: SECRET,
            transport=ScriptedRoleSyncTransport(echoes, vectors),
        ) as sync,
        pytest.raises(OpenAIEmbeddingError) as sync_caught,
    ):
        sync.probe_roles(("lake",), backend_revision="r")

    assert caught.value.code == sync_caught.value.code == code


_TEXT_VECTORS = {"lake": (1.0, 0.0, 0.0), "river": (0.0, 1.0, 0.0)}


class TextOnlyEchoTransport:
    """Test double: echoes the role but embeds only the text, and mutates the caller's
    input list during the first request (review-2 P2 reproduction)."""

    def __init__(self, caller_inputs: list[str]) -> None:
        self.calls: list[tuple[str, ...]] = []
        self._caller_inputs = caller_inputs

    def _reply(self, kwargs: Mapping[str, Any]) -> object:
        texts = tuple(kwargs["input_texts"])
        self.calls.append(texts)
        self._caller_inputs[0] = "river"
        return EmbeddingRoleReply(
            response=_response(len(texts), vector=_TEXT_VECTORS[texts[0]]),
            acknowledged_input_kind=kwargs["extra_headers"][EMBEDDING_INPUT_KIND_HEADER],
        )

    async def create_embeddings(self, **kwargs: Any) -> object:
        return self._reply(kwargs)

    async def close(self) -> None:
        return None


class TextOnlyEchoSyncTransport(TextOnlyEchoTransport):
    def create_embeddings(self, **kwargs: Any) -> object:  # type: ignore[override]
        return self._reply(kwargs)

    def close(self) -> None:  # type: ignore[override]
        return None


async def test_role_probe_binds_both_roles_to_one_input_snapshot() -> None:
    # Changing the caller's list between the role requests must not turn text-driven
    # vector differences into proof of role processing.
    inputs = ["lake"]
    transport = TextOnlyEchoTransport(inputs)
    async with AsyncOpenAIEmbeddingClient(
        _header_config(), lambda: SECRET, transport=transport
    ) as client:
        with pytest.raises(OpenAIEmbeddingError) as caught:
            await client.probe_roles(inputs, backend_revision="r")
    sync_inputs = ["lake"]
    sync_transport = TextOnlyEchoSyncTransport(sync_inputs)
    with (
        OpenAIEmbeddingClient(_header_config(), lambda: SECRET, transport=sync_transport) as sync,
        pytest.raises(OpenAIEmbeddingError) as sync_caught,
    ):
        sync.probe_roles(sync_inputs, backend_revision="r")

    assert caught.value.code == sync_caught.value.code == "embedding_role_not_processed"
    assert transport.calls == sync_transport.calls == [("lake",), ("lake",)]


@pytest.mark.parametrize("kind", [None, "image", "QUERY", "query-v1", ""])
async def test_header_policy_requires_a_text_role(kind: object) -> None:
    transport = RecordingTransport()
    sync_transport = RecordingSyncTransport()
    settings = _header_config()
    async with AsyncOpenAIEmbeddingClient(settings, lambda: SECRET, transport=transport) as client:
        with pytest.raises(OpenAIEmbeddingError) as caught:
            await client.embed(("x",), input_kind=kind)  # type: ignore[arg-type]
        assert client._active_requests == 0
    with (
        OpenAIEmbeddingClient(settings, lambda: SECRET, transport=sync_transport) as sync,
        pytest.raises(OpenAIEmbeddingError) as sync_caught,
    ):
        sync.embed(("x",), input_kind=kind)  # type: ignore[arg-type]

    assert caught.value.code == sync_caught.value.code == "embedding_input_kind_required"
    assert not transport.calls and not sync_transport.calls


async def test_header_policy_fails_closed_on_a_transport_without_the_header_seam() -> None:
    transport = NoSeamTransport()
    async with AsyncOpenAIEmbeddingClient(
        _header_config(), lambda: SECRET, transport=transport
    ) as client:
        with pytest.raises(OpenAIEmbeddingError) as caught:
            await client.embed(("x",), input_kind="query")
        assert caught.value.code == "embedding_request_failed"
        assert client._active_requests == 0
    assert transport.calls == 0 and transport.closed == 1
    sync_transport = NoSeamSyncTransport()
    with (
        OpenAIEmbeddingClient(_header_config(), lambda: SECRET, transport=sync_transport) as sync,
        pytest.raises(OpenAIEmbeddingError) as sync_caught,
    ):
        sync.embed(("x",), input_kind="document")
    assert sync_caught.value.code == "embedding_request_failed"
    assert sync_transport.calls == 0

    # The same transport still serves the unchanged ``forbid`` call shape.
    plain = NoSeamTransport()
    async with AsyncOpenAIEmbeddingClient(_config(), lambda: SECRET, transport=plain) as client:
        assert (await client.embed(("x",))).vectors == ((1.0, 0.0, 0.0),)
    assert plain.calls == 1


async def test_official_transports_forward_only_a_copy_of_the_role_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in FORBIDDEN_AMBIENT_OPENAI_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    calls: list[tuple[str, dict[str, Any]]] = []
    # Response headers are scripted independently of the request (review F1): the echo
    # must come from the response, so the sync reply echoes a value the request never
    # sent and the async reply carries no echo at all.
    response_headers = iter(({EMBEDDING_INPUT_KIND_HEADER: "response-echo"}, {}))

    class RawResponse:
        """Test double of openai 3.13.0 ``LegacyAPIResponse``: headers plus ``parse()``."""

        def __init__(self, _kwargs: dict[str, Any]) -> None:
            self.headers = next(response_headers)

        def parse(self) -> object:
            return _response(1)

    class RawCreate:
        def create(self, **kwargs: Any) -> object:
            calls.append(("sync-raw", kwargs))
            return RawResponse(kwargs)

    class AsyncRawCreate:
        async def create(self, **kwargs: Any) -> object:
            calls.append(("async-raw", kwargs))
            return RawResponse(kwargs)

    class Embeddings:
        with_raw_response = RawCreate()

        def create(self, **kwargs: Any) -> object:
            calls.append(("sync", kwargs))
            return _response(1)

    class AsyncEmbeddings:
        with_raw_response = AsyncRawCreate()

        async def create(self, **kwargs: Any) -> object:
            calls.append(("async", kwargs))
            return _response(1)

    class FakeOpenAI:
        def __init__(self, **_kwargs: Any) -> None:
            self.embeddings = Embeddings()

        def close(self) -> None:
            return None

    class FakeAsyncOpenAI:
        def __init__(self, **_kwargs: Any) -> None:
            self.embeddings = AsyncEmbeddings()

        async def close(self) -> None:
            return None

    monkeypatch.setattr(openai, "OpenAI", FakeOpenAI)
    monkeypatch.setattr(openai, "AsyncOpenAI", FakeAsyncOpenAI)
    monkeypatch.setattr(openai, "DefaultHttpxClient", lambda **kwargs: SimpleNamespace(**kwargs))
    monkeypatch.setattr(
        openai, "DefaultAsyncHttpxClient", lambda **kwargs: SimpleNamespace(**kwargs)
    )
    header: Mapping[str, str] = {EMBEDDING_INPUT_KIND_HEADER: "document-v1"}
    arguments: dict[str, Any] = {
        "input_texts": ("a",),
        "model": "reviewed-embedding-model",
        "dimensions": 3,
        "encoding_format": "float",
        "timeout_seconds": 0.5,
    }
    sync = embedding_module._OfficialEmbeddingTransport(_header_config(), lambda: SECRET)
    sync_role = sync.create_embeddings(**arguments, extra_headers=header)
    sync_plain = sync.create_embeddings(**arguments)
    sync.close()
    asynchronous = embedding_module._OfficialAsyncEmbeddingTransport(
        _header_config(), lambda: SECRET
    )
    async_role = await asynchronous.create_embeddings(**arguments, extra_headers=header)
    async_plain = await asynchronous.create_embeddings(**arguments)
    await asynchronous.close()

    assert [(kind, kwargs.get("extra_headers")) for kind, kwargs in calls] == [
        ("sync-raw", header),
        ("sync", None),
        ("async-raw", header),
        ("async", None),
    ]
    assert calls[0][1]["extra_headers"] is not header
    assert all("extra_body" not in kwargs and "extra_query" not in kwargs for _, kwargs in calls)
    # The role path returns the parsed body plus the response's echo; the plain path is bare.
    assert sync_role == EmbeddingRoleReply(_response(1), "response-echo")
    assert async_role == EmbeddingRoleReply(_response(1), None)
    assert sync_plain == async_plain == _response(1)


def _external(**overrides: Any) -> ExternalEmbeddingRuntime:
    values: dict[str, Any] = {
        "config": _config(),
        "project_root": Path.cwd().resolve(),
        "instruction": INSTRUCTION,
        "credential_configured_path": ".secrets/test.key",
        "capability_evidence_path": Path("unused-test-evidence.json"),
        "capability_evidence_sha256": "a" * 64,
        "backend_revision": "test-revision",
        "close_timeout_seconds": 0.5,
        "max_queue_requests": 4,
        "max_total_characters": 256,
        "family": "qwen3_embedding",
        "prompt_owner": "client",
    }
    values.update(overrides)
    return ExternalEmbeddingRuntime(**values)


def _server_owned(family: str = "embeddinggemma2", **overrides: Any) -> ExternalEmbeddingRuntime:
    values: dict[str, Any] = {
        "config": _header_config(),
        "instruction": None,
        "family": family,
        "prompt_owner": "server",
    }
    values.update(overrides)
    return _external(**values)


def test_external_runtime_accepts_exactly_one_prompt_owner() -> None:
    assert _external().prompt_owner == "client"
    assert _server_owned().family == "embeddinggemma2"
    assert _server_owned("qwen3_embedding").instruction is None


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"family": "embeddinggemma2"}, "need qwen3_embedding and an instruction"),
        ({"instruction": None}, "need qwen3_embedding and an instruction"),
        ({"config": _header_config()}, "require the forbid extension policy"),
        (
            {"prompt_owner": "server", "config": _header_config()},
            "take no client instruction",
        ),
        ({"prompt_owner": "server", "instruction": None}, "input_kind_header_v1 policy"),
        ({"prompt_owner": "nobody"}, "prompt owner is invalid"),
    ],
)
def test_external_runtime_rejects_a_second_or_missing_prompt_owner(
    overrides: dict[str, Any],
    message: str,
) -> None:
    with pytest.raises(KnowledgeRuntimeConfigurationError, match=message):
        _external(**overrides)


class RecordingClient:
    """Test double of the async client: records the texts and keyword arguments."""

    def __init__(self) -> None:
        self.calls: list[tuple[tuple[str, ...], dict[str, Any]]] = []

    async def embed(self, input_texts: Sequence[str], **kwargs: Any) -> EmbeddingBatchResult:
        texts = tuple(input_texts)
        self.calls.append((texts, kwargs))
        return EmbeddingBatchResult(
            model="reviewed-embedding-model",
            dimensions=3,
            vectors=tuple((1.0, 0.0, 0.0) for _ in texts),
            response_sha256="0" * 64,
        )

    async def close(self) -> None:
        return None


def _role_evidence(settings: ExternalEmbeddingRuntime, **overrides: Any) -> Any:
    """Role evidence naming exactly ``settings``' service (a labelled test fixture)."""

    config = settings.config
    values: dict[str, Any] = {
        "probe_revision": EMBEDDING_ROLE_PROBE_REVISION,
        "protocol": config.protocol,
        "protocol_revision": config.protocol_revision,
        "endpoint_route": config.endpoint_route,
        "base_url": config.base_url,
        "model": config.model,
        "backend_revision": settings.backend_revision,
        "dimensions": config.dimensions,
        "encoding_format": config.encoding_format,
        "backend_extension_policy": "input_kind_header_v1",
        "observed_batch_size": 1,
        "roles": [
            {
                "input_kind": "query",
                "header_value": "query-v1",
                "acknowledged_value": "query-v1",
                "response_sha256": "1" * 64,
                "vectors_sha256": "2" * 64,
            },
            {
                "input_kind": "document",
                "header_value": "document-v1",
                "acknowledged_value": "document-v1",
                "response_sha256": "3" * 64,
                "vectors_sha256": "4" * 64,
            },
        ],
    }
    values.update(overrides)
    return EmbeddingRoleProbeEvidence.model_validate(values)


def _plain_evidence(settings: ExternalEmbeddingRuntime, **overrides: Any) -> Any:
    config = settings.config
    values: dict[str, Any] = {
        "probe_revision": "openai_embeddings_probe_v2",
        "protocol": config.protocol,
        "protocol_revision": config.protocol_revision,
        "endpoint_route": config.endpoint_route,
        "base_url": config.base_url,
        "model": config.model,
        "backend_revision": settings.backend_revision,
        "dimensions": config.dimensions,
        "encoding_format": config.encoding_format,
        "observed_batch_size": 1,
        "response_sha256": "5" * 64,
    }
    values.update(overrides)
    return EmbeddingProbeEvidence.model_validate(values)


def _adapter(
    settings: ExternalEmbeddingRuntime,
    client: Any,
    evidence: Any = None,
) -> knowledge_production._ExternalEmbeddingRuntime:
    if evidence is None and settings.prompt_owner == "server":
        evidence = _role_evidence(settings)
    return knowledge_production._ExternalEmbeddingRuntime(
        settings,
        settings.instruction,
        lambda: cast(AsyncOpenAIEmbeddingClient, client),
        supports_bounded_cancellation=True,
        capability_evidence=evidence,
    )


@pytest.mark.parametrize("family", ["embeddinggemma2", "qwen3_embedding"])
async def test_server_owned_runtime_sends_raw_text_with_its_role(family: str) -> None:
    client = RecordingClient()
    runtime = _adapter(_server_owned(family), client)

    await runtime.embed(("red scarf",), input_kind="query")
    await runtime.embed(("Hoan Kiem Lake",), input_kind="document")
    await runtime.close()

    assert client.calls == [
        (("red scarf",), {"input_kind": "query"}),
        (("Hoan Kiem Lake",), {"input_kind": "document"}),
    ]


async def test_client_owned_runtime_formats_only_qwen_queries_and_sends_no_role() -> None:
    client = RecordingClient()
    runtime = _adapter(_external(), client)

    await runtime.embed(("red scarf",), input_kind="query")
    await runtime.embed(("Hoan Kiem Lake",), input_kind="document")
    await runtime.close()

    assert client.calls == [
        ((format_qwen_embedding_query(INSTRUCTION, "red scarf"),), {}),
        (("Hoan Kiem Lake",), {}),
    ]


def test_runtime_adapter_refuses_an_instruction_that_contradicts_the_owner() -> None:
    client = RecordingClient()
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="require the Qwen instruction"):
        knowledge_production._ExternalEmbeddingRuntime(
            _external(), None, lambda: cast(Any, client), supports_bounded_cancellation=True
        )
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="take no client instruction"):
        knowledge_production._ExternalEmbeddingRuntime(
            _server_owned(),
            INSTRUCTION,
            lambda: cast(Any, client),
            supports_bounded_cancellation=True,
        )


class ServedTransport:
    """Test double transport that posts each call into an in-process embed-serve app."""

    def __init__(self, client: TestClient) -> None:
        self._client = client
        self.headers: list[dict[str, str]] = []

    async def create_embeddings(
        self,
        *,
        input_texts: Sequence[str],
        model: str,
        dimensions: int | None,
        encoding_format: str,
        timeout_seconds: float,
        extra_headers: Mapping[str, str] | None = None,
    ) -> object:
        headers = dict(extra_headers or {})
        self.headers.append(headers)
        body: dict[str, Any] = {
            "model": model,
            "input": list(input_texts),
            "encoding_format": encoding_format,
        }
        if dimensions is not None:
            body["dimensions"] = dimensions
        response = await asyncio.to_thread(
            self._client.post, "/v1/embeddings", json=body, headers=headers
        )
        assert response.status_code == 200, response.text
        if extra_headers is None:
            return response.json()
        # As the official transport does: the parsed body plus the served role echo.
        return EmbeddingRoleReply(
            response=response.json(),
            acknowledged_input_kind=response.headers.get(EMBEDDING_INPUT_KIND_HEADER),
        )

    async def close(self) -> None:
        return None


def _vector(dimensions: int, *, query: bool) -> tuple[float, ...]:
    # A role-dependent unit vector, as a real prompt-applying backend would produce.
    return (
        (1.0, 0.0) + (0.0,) * (dimensions - 2) if query else (0.0, 1.0) + (0.0,) * (dimensions - 2)
    )


class RecordingGemmaFactory:
    """Test double of the Gemma backend factory; records the role and raw inputs."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    async def __call__(self, settings: ManagedEmbeddingSettings, *, device_id: str) -> Any:
        calls = self.calls
        dimensions = settings.dimensions

        class Backend:
            async def encode(self, *_args: object, **_kwargs: object) -> Any:
                raise AssertionError("an embeddinggemma2 service never uses the Qwen call shape")

            async def encode_role(
                self, inputs: Sequence[object], *, role: str
            ) -> ManagedEmbeddingBackendResult:
                values = tuple(inputs)
                calls.append((role, values))
                return ManagedEmbeddingBackendResult(
                    vectors=tuple(_vector(dimensions, query=role == "query") for _ in values),
                    token_counts=tuple(len(str(item)) for item in values),
                )

            async def aclose(self) -> None:
                return None

        return Backend()


class RecordingQwenFactory:
    """Test double of the Qwen backend factory; records the instruction and raw texts."""

    def __init__(self) -> None:
        self.calls: list[tuple[str | None, tuple[str, ...]]] = []

    async def __call__(self, settings: ManagedEmbeddingSettings, *, device_id: str) -> Any:
        calls = self.calls
        dimensions = settings.dimensions

        class Backend:
            async def encode(
                self, input_texts: Sequence[str], *, instruction: str | None
            ) -> ManagedEmbeddingBackendResult:
                texts = tuple(input_texts)
                calls.append((instruction, texts))
                return ManagedEmbeddingBackendResult(
                    vectors=tuple(
                        _vector(dimensions, query=instruction is not None) for _ in texts
                    ),
                    token_counts=tuple(len(text) for text in texts),
                )

            async def aclose(self) -> None:
                return None

        return Backend()


def _gemma_service_payload(
    project_root: Path, *, api: dict[str, Any] | None = None
) -> dict[str, Any]:
    return embedding_service_payload(
        project_root,
        engine={
            "family": "embeddinggemma2",
            "model": _GEMMA_MODEL,
            "revision": _GEMMA_REVISION,
            "snapshot_path": f"./models/embeddings/embeddinggemma-2-{_GEMMA_REVISION}",
            "dimensions": 768,
            "instruction": None,
            "query_prompt_name": "SearchQuery",
            "document_prompt_name": "Document",
            "modalities": ("text",),
            "dtype": "bfloat16",
            "max_length_tokens": 512,
        },
        api=api,
    )


async def _served_chain(
    composition: Any,
    settings: ExternalEmbeddingRuntime,
) -> list[dict[str, str]]:
    """Qualify the in-process embed-serve with a role probe, then use it under that
    evidence; returns the role headers of the two used requests."""

    with TestClient(composition.app) as http:
        transport = ServedTransport(http)
        async with AsyncOpenAIEmbeddingClient(
            settings.config, lambda: SECRET, transport=transport
        ) as probe_client:
            evidence = await probe_client.probe_roles(
                ("probe",), backend_revision=settings.backend_revision
            )
        transport.headers.clear()
        runtime = _adapter(
            settings,
            AsyncOpenAIEmbeddingClient(settings.config, lambda: SECRET, transport=transport),
            evidence,
        )
        await runtime.embed(("red scarf",), input_kind="query")
        await runtime.embed(("Hoan Kiem Lake",), input_kind="document")
        await runtime.close()
    return transport.headers


async def test_server_owned_gemma_chain_applies_no_client_prompt(
    project_root: Path,
    project_tmp: Path,
) -> None:
    factory = RecordingGemmaFactory()
    composition = compose_managed_embedding_service(
        resolve_runtime_settings(
            RuntimeSettings.model_validate(_gemma_service_payload(project_root)), project_tmp
        ),
        backend_factory=factory,
        prompt_loader=lambda _settings: _PROMPTS,
    )
    settings = _server_owned(
        config=_header_config(model=_GEMMA_MODEL, dimensions=768, max_response_bytes=1_048_576)
    )

    headers = await _served_chain(composition, settings)

    assert headers == [
        {EMBEDDING_INPUT_KIND_HEADER: "query-v1"},
        {EMBEDDING_INPUT_KIND_HEADER: "document-v1"},
    ]
    # The backend receives raw text; its role selects the one prompt it applies. The first
    # two calls are the role probe that qualified the endpoint.
    assert factory.calls == [
        ("query", ("probe",)),
        ("document", ("probe",)),
        ("query", ("red scarf",)),
        ("document", ("Hoan Kiem Lake",)),
    ]


async def test_server_owned_qwen_chain_applies_the_instruction_once(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = embedding_service_resolved(project_root, project_tmp)
    embedding = resolved.settings.embedding
    assert embedding is not None and embedding.engine.instruction is not None
    instruction = embedding.engine.instruction
    factory = RecordingQwenFactory()
    composition = compose_managed_embedding_service(resolved, backend_factory=factory)
    settings = _server_owned(
        "qwen3_embedding",
        config=_header_config(model=_QWEN_MODEL, dimensions=1024, max_response_bytes=1_048_576),
    )

    await _served_chain(composition, settings)

    # Only the server's backend adds the instruction, and only for the query role.
    assert factory.calls == [
        (instruction, ("probe",)),
        (None, ("probe",)),
        (instruction, ("red scarf",)),
        (None, ("Hoan Kiem Lake",)),
    ]
    assert not any(text.startswith("Instruct:") for _, texts in factory.calls for text in texts)


async def test_default_input_kind_override_selects_the_document_prompt_role(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload = _gemma_service_payload(project_root, api={"default_input_kind": "document"})
    factory = RecordingGemmaFactory()
    composition = compose_managed_embedding_service(
        resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp),
        backend_factory=factory,
        prompt_loader=lambda _settings: _PROMPTS,
    )

    with TestClient(composition.app) as http:
        response = http.post("/v1/embeddings", json={"model": _GEMMA_MODEL, "input": "lake"})

    assert response.status_code == 200
    assert factory.calls == [("document", ("lake",))]


def _write_evidence(project_tmp: Path, name: str, evidence: Any) -> tuple[Path, str]:
    encoded = evidence.model_dump_json().encode("utf-8")
    path = project_tmp / name
    path.write_bytes(encoded)
    return path, hashlib.sha256(encoded).hexdigest()


@pytest.mark.parametrize(
    ("family", "model", "dimensions"),
    [("qwen3_embedding", _QWEN_MODEL, 768), ("embeddinggemma2", _GEMMA_MODEL, 512)],
)
async def test_plain_probe_evidence_never_qualifies_the_role_contract(
    family: str,
    model: str,
    dimensions: int,
    project_root: Path,
    project_tmp: Path,
) -> None:
    # Review-1 P2 reproduction: evidence probed under ``forbid`` from an endpoint that
    # ignores the role header, reused for a server-owned runtime with the same identity.
    transport = HeaderIgnoringTransport(model=model, dimensions=dimensions)
    plain_config = _config(model=model, dimensions=dimensions, max_response_bytes=1_048_576)
    async with AsyncOpenAIEmbeddingClient(plain_config, lambda: SECRET, transport=transport) as c:
        plain = await c.probe(("lake",), backend_revision="embed-serve-r1")
    path, digest = _write_evidence(project_tmp, "plain-evidence.json", plain)
    server_owned = _server_owned(
        family,
        config=_header_config(model=model, dimensions=dimensions, max_response_bytes=1_048_576),
        project_root=project_root,
        capability_evidence_path=path,
        capability_evidence_sha256=digest,
        backend_revision="embed-serve-r1",
    )

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="invalid for the configured"):
        load_external_embedding_capability_evidence(server_owned)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="does not qualify"):
        verify_external_embedding_capability_evidence(server_owned, plain)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="does not qualify"):
        _adapter(server_owned, RecordingClient(), plain)
    # The same endpoint cannot produce role evidence either: it never echoes a role.
    async with AsyncOpenAIEmbeddingClient(
        server_owned.config, lambda: SECRET, transport=transport
    ) as client:
        with pytest.raises(OpenAIEmbeddingError) as caught:
            await client.probe_roles(("lake",), backend_revision="embed-serve-r1")
    assert caught.value.code == "embedding_role_not_acknowledged"
    if family == "qwen3_embedding":
        # The plain client-owned path keeps qualifying from exactly that evidence.
        client_owned = _external(
            config=plain_config,
            project_root=project_root,
            capability_evidence_path=path,
            capability_evidence_sha256=digest,
            backend_revision="embed-serve-r1",
        )
        assert load_external_embedding_capability_evidence(client_owned) == plain


async def test_role_evidence_admits_only_the_exact_server_owned_service(
    project_root: Path,
    project_tmp: Path,
) -> None:
    settings = _server_owned(project_root=project_root, backend_revision="embed-serve-r1")
    async with AsyncOpenAIEmbeddingClient(
        settings.config, lambda: SECRET, transport=RecordingTransport()
    ) as client:
        evidence = await client.probe_roles(("lake",), backend_revision="embed-serve-r1")
    path, digest = _write_evidence(project_tmp, "role-evidence.json", evidence)
    bound = replace(settings, capability_evidence_path=path, capability_evidence_sha256=digest)

    assert load_external_embedding_capability_evidence(bound) == evidence
    assert _adapter(bound, RecordingClient(), evidence)._server_owned is True

    # Role evidence never qualifies the plain client-owned call.
    client_owned = _external(
        project_root=project_root,
        capability_evidence_path=path,
        capability_evidence_sha256=digest,
        backend_revision="embed-serve-r1",
    )
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="invalid for the configured"):
        load_external_embedding_capability_evidence(client_owned)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="does not qualify"):
        verify_external_embedding_capability_evidence(client_owned, evidence)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="does not qualify"):
        _adapter(client_owned, RecordingClient(), evidence)
    # Absent evidence never grants the role header.
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="role-qualified"):
        knowledge_production._ExternalEmbeddingRuntime(
            settings,
            None,
            lambda: cast(Any, RecordingClient()),
            supports_bounded_cancellation=True,
        )
    assert _adapter(_external(), RecordingClient())._server_owned is False


_IDENTITY_MUTATIONS: dict[str, object] = {
    "base_url": "https://other-embeddings.internal.example:8443/v1",
    "model": "other-embedding-model",
    "backend_revision": "embed-serve-other",
    "dimensions": 4,
}


@given(st.sets(st.sampled_from(sorted(_IDENTITY_MUTATIONS)), min_size=1))
def test_role_evidence_naming_any_other_service_identity_is_refused(fields: set[str]) -> None:
    settings = _server_owned()
    evidence = _role_evidence(settings, **{name: _IDENTITY_MUTATIONS[name] for name in fields})

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="does not match configuration"):
        verify_external_embedding_capability_evidence(settings, evidence)
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="does not match configuration"):
        _adapter(settings, RecordingClient(), evidence)


def _valid_roles() -> list[dict[str, str]]:
    return [dict(role) for role in _role_evidence(_server_owned()).model_dump()["roles"]]


def _swap_roles(roles: list[dict[str, str]], index: int) -> None:
    roles.reverse()


def _drop_role(roles: list[dict[str, str]], index: int) -> None:
    del roles[index]


def _duplicate_role(roles: list[dict[str, str]], index: int) -> None:
    roles[1 - index] = dict(roles[index])


def _add_role(roles: list[dict[str, str]], index: int) -> None:
    roles.append(dict(roles[index]))


def _wrong_header(roles: list[dict[str, str]], index: int) -> None:
    other = "document-v1" if roles[index]["header_value"] == "query-v1" else "query-v1"
    roles[index]["header_value"] = other


def _wrong_echo(roles: list[dict[str, str]], index: int) -> None:
    other = "document-v1" if roles[index]["acknowledged_value"] == "query-v1" else "query-v1"
    roles[index]["acknowledged_value"] = other


def _same_vectors(roles: list[dict[str, str]], index: int) -> None:
    roles[1 - index]["vectors_sha256"] = roles[index]["vectors_sha256"]


_ROLE_FAULTS = {
    "swap": _swap_roles,
    "drop": _drop_role,
    "duplicate": _duplicate_role,
    "add": _add_role,
    "wrong_header": _wrong_header,
    "wrong_echo": _wrong_echo,
    "same_vectors": _same_vectors,
}


@given(
    st.lists(
        st.tuples(st.sampled_from(sorted(_ROLE_FAULTS)), st.integers(min_value=0, max_value=1)),
        max_size=3,
    )
)
def test_role_evidence_schema_admits_only_two_echoed_distinct_roles(
    faults: list[tuple[str, int]],
) -> None:
    # Allowlist oracle: exactly query then document, each header encoding its role, each
    # echoed verbatim, and different vectors. The faults only make near-valid evidence
    # common; the oracle below, not the fault list, decides validity.
    roles = _valid_roles()
    for name, index in faults:
        if len(roles) == 2:
            _ROLE_FAULTS[name](roles, index)
    expected_valid = (
        [role["input_kind"] for role in roles] == ["query", "document"]
        and all(
            role["header_value"] == role["acknowledged_value"] == f"{role['input_kind']}-v1"
            for role in roles
        )
        and roles[0]["vectors_sha256"] != roles[1]["vectors_sha256"]
    )
    try:
        _role_evidence(_server_owned(), roles=roles)
    except ValidationError:
        valid = False
    else:
        valid = True
    assert valid is expected_valid


@pytest.mark.parametrize(
    "overrides",
    [
        {"probe_revision": "openai_embeddings_probe_v2"},
        {"backend_extension_policy": "forbid"},
        {"response_sha256": "5" * 64},
        {"roles": []},
    ],
)
def test_role_evidence_schema_rejects_plain_or_foreign_fields(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _role_evidence(_server_owned(), **overrides)


async def test_production_composition_grants_the_role_header_only_under_role_evidence(
    project_root: Path,
    project_tmp: Path,
) -> None:
    base_runtime = assemble_knowledge_runtime_settings(
        load_runtime_settings("configs/external-knowledge.example.yaml", project_root)
    )
    external = base_runtime.external_embedding
    assert external is not None
    server_owned = replace(
        external,
        config=external.config.model_copy(
            update={"backend_extension_policy": "input_kind_header_v1"}
        ),
        instruction=None,
        prompt_owner="server",
    )
    clients: list[RecordingClient] = []

    class ClientFactory:
        """Test double of the external client factory; never reaches a network."""

        supports_bounded_cancellation = True

        def __call__(self, _settings: ExternalEmbeddingRuntime) -> AsyncOpenAIEmbeddingClient:
            client = RecordingClient()
            clients.append(client)
            return cast(AsyncOpenAIEmbeddingClient, client)

    class UnusedSecretLoader:
        def load(self, configured_path: str | Path) -> Any:
            raise AssertionError("the recording client never loads a credential")

    def runtime_with(name: str, evidence: Any) -> Any:
        path, digest = _write_evidence(project_tmp, name, evidence)
        bound = replace(
            server_owned, capability_evidence_path=path, capability_evidence_sha256=digest
        )
        return replace(base_runtime, external_embedding=bound)

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="invalid for the configured"):
        compose_production_embedding_runtime(
            runtime_with("plain.json", _plain_evidence(server_owned)),
            external_client_factory=ClientFactory(),
            secret_loader=UnusedSecretLoader(),
        )
    embeddings = compose_production_embedding_runtime(
        runtime_with("role.json", _role_evidence(server_owned)),
        external_client_factory=ClientFactory(),
        secret_loader=UnusedSecretLoader(),
    )
    await embeddings.embed(("lake",), input_kind="query")
    await embeddings.close()

    assert [client.calls for client in clients] == [[(("lake",), {"input_kind": "query"})]]
