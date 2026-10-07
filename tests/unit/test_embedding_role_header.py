"""Prompt ownership on the external embedding path (R3-E2 PM decision 1).

Evidence class: ``mock or contract``. The OpenAI embeddings clients, the knowledge
runtime adapter and the embed-serve HTTP app are the real implementations; transports
and model backends are labelled test doubles, and nothing reaches the network.

Invariant under test: on every path exactly one owner applies the prompt. A client-owned
path formats only Qwen queries and sends no role header; a server-owned path sends raw
text plus the role header, and the server selects the prompt from that role.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import openai
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from image_correction import knowledge_production
from image_correction import openai_embeddings as embedding_module
from image_correction.config import RuntimeSettings, load_runtime_settings, resolve_runtime_settings
from image_correction.embedding_gemma2_artifacts import EmbeddingGemma2Prompts
from image_correction.embedding_server import compose_managed_embedding_service
from image_correction.knowledge_runtime import (
    ExternalEmbeddingRuntime,
    KnowledgeRuntimeConfigurationError,
)
from image_correction.managed_embeddings import (
    ManagedEmbeddingBackendResult,
    ManagedEmbeddingSettings,
)
from image_correction.openai_embeddings import (
    EMBEDDING_INPUT_KIND_HEADER,
    AsyncOpenAIEmbeddingClient,
    EmbeddingBatchResult,
    OpenAIEmbeddingClient,
    OpenAIEmbeddingConfig,
    OpenAIEmbeddingError,
)
from image_correction.openai_transport_safety import FORBIDDEN_AMBIENT_OPENAI_VARIABLES
from image_correction.qwen_embedding_backend import format_qwen_embedding_query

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


def _response(count: int, *, model: str = "reviewed-embedding-model") -> dict[str, object]:
    return {
        "object": "list",
        "model": model,
        "data": [
            {"object": "embedding", "index": index, "embedding": [1.0, 0.0, 0.0]}
            for index in range(count)
        ],
    }


class RecordingTransport:
    """Test double: records every async call and answers with unit vectors."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.closed = 0

    async def create_embeddings(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        return _response(len(kwargs["input_texts"]))

    async def close(self) -> None:
        self.closed += 1


class RecordingSyncTransport:
    """Test double: records every synchronous call and answers with unit vectors."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.closed = 0

    def create_embeddings(self, **kwargs: Any) -> object:
        self.calls.append(kwargs)
        return _response(len(kwargs["input_texts"]))

    def close(self) -> None:
        self.closed += 1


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
        evidence = await client.probe(
            ("raw text",),
            backend_revision="embed-serve-test",
            input_kind=kind,  # type: ignore[arg-type]
        )
    with OpenAIEmbeddingClient(settings, lambda: SECRET, transport=sync_transport) as sync:
        sync.embed(("raw text",), input_kind=kind)  # type: ignore[arg-type]

    assert result.vectors == ((1.0, 0.0, 0.0),)
    assert evidence.observed_batch_size == 1
    for call in [*transport.calls, *sync_transport.calls]:
        assert set(call) == _PLAIN_KEYS | {"extra_headers"}
        assert call["extra_headers"] == {EMBEDDING_INPUT_KIND_HEADER: value}
        assert call["input_texts"] == ("raw text",)
    assert len(transport.calls) == 2 and len(sync_transport.calls) == 1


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

    class Embeddings:
        def create(self, **kwargs: Any) -> object:
            calls.append(("sync", kwargs))
            return _response(1)

    class AsyncEmbeddings:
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
    sync.create_embeddings(**arguments, extra_headers=header)
    sync.create_embeddings(**arguments)
    sync.close()
    asynchronous = embedding_module._OfficialAsyncEmbeddingTransport(
        _header_config(), lambda: SECRET
    )
    await asynchronous.create_embeddings(**arguments, extra_headers=header)
    await asynchronous.create_embeddings(**arguments)
    await asynchronous.close()

    assert [(kind, kwargs.get("extra_headers")) for kind, kwargs in calls] == [
        ("sync", header),
        ("sync", None),
        ("async", header),
        ("async", None),
    ]
    assert calls[0][1]["extra_headers"] is not header
    assert all("extra_body" not in kwargs and "extra_query" not in kwargs for _, kwargs in calls)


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


def _adapter(
    settings: ExternalEmbeddingRuntime,
    client: Any,
) -> knowledge_production._ExternalEmbeddingRuntime:
    return knowledge_production._ExternalEmbeddingRuntime(
        settings,
        settings.instruction,
        lambda: cast(AsyncOpenAIEmbeddingClient, client),
        supports_bounded_cancellation=True,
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
        return response.json()

    async def close(self) -> None:
        return None


def _vector(dimensions: int) -> tuple[float, ...]:
    return (1.0,) + (0.0,) * (dimensions - 1)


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
                    vectors=tuple(_vector(dimensions) for _ in values),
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
                    vectors=tuple(_vector(dimensions) for _ in texts),
                    token_counts=tuple(len(text) for text in texts),
                )

            async def aclose(self) -> None:
                return None

        return Backend()


def _gemma_service_payload(project_root: Path) -> dict[str, Any]:
    payload = load_runtime_settings("configs/dev.yaml", project_root).settings.model_dump(
        mode="python"
    )
    payload["knowledge"]["embedding"].update(
        family="embeddinggemma2",
        model=_GEMMA_MODEL,
        revision=_GEMMA_REVISION,
        snapshot_path=f"./models/embeddings/embeddinggemma-2-{_GEMMA_REVISION}",
        dimensions=768,
        instruction=None,
        query_prompt_name="SearchQuery",
        document_prompt_name="Document",
        modalities=("text",),
        dtype="bfloat16",
        max_length_tokens=512,
    )
    return payload


async def _served_chain(
    composition: Any,
    settings: ExternalEmbeddingRuntime,
) -> list[dict[str, str]]:
    with TestClient(composition.app) as http:
        transport = ServedTransport(http)
        runtime = _adapter(
            settings,
            AsyncOpenAIEmbeddingClient(settings.config, lambda: SECRET, transport=transport),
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
    # The backend receives raw text; its role selects the one prompt it applies.
    assert factory.calls == [("query", ("red scarf",)), ("document", ("Hoan Kiem Lake",))]


async def test_server_owned_qwen_chain_applies_the_instruction_once(
    project_root: Path,
    project_tmp: Path,
) -> None:
    resolved = load_runtime_settings("configs/dev.yaml", project_root)
    knowledge = resolved.settings.knowledge
    assert knowledge is not None and knowledge.embedding.instruction is not None
    factory = RecordingQwenFactory()
    composition = compose_managed_embedding_service(
        resolve_runtime_settings(resolved.settings, project_tmp), backend_factory=factory
    )
    settings = _server_owned(
        "qwen3_embedding",
        config=_header_config(model=_QWEN_MODEL, dimensions=1024, max_response_bytes=1_048_576),
    )

    await _served_chain(composition, settings)

    # Only the server's backend adds the instruction, and only for the query role.
    assert factory.calls == [
        (knowledge.embedding.instruction, ("red scarf",)),
        (None, ("Hoan Kiem Lake",)),
    ]
    assert not any(text.startswith("Instruct:") for _, texts in factory.calls for text in texts)


async def test_default_input_kind_override_selects_the_document_prompt_role(
    project_root: Path,
    project_tmp: Path,
) -> None:
    payload = _gemma_service_payload(project_root)
    payload["knowledge"]["embedding_service"]["default_input_kind"] = "document"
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
