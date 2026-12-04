"""The real managed-embedding refusal code reaches the job record and the log (decision 738).

CPU only: fake backend factories, fake transports and an ASGI test client; no GPU, no network.
Every double here is a labelled test double and is never live evidence.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import openai
import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from test_auto_reference_client import Service, _built, _code
from test_auto_reference_client import _client as reference_client
from test_generation_retrieval import _retrieve, _two_keywords
from test_managed_embeddings import settings as embedding_settings
from test_openai_embeddings import SECRET, FakeSyncTransport, FakeTransport
from test_openai_embeddings import client as async_client
from test_openai_embeddings import config as embedding_config

from image_correction.embedding_families import QWEN3_VL_EMBEDDING_FAMILY
from image_correction.embedding_server import compose_managed_embedding_service
from image_correction.gpu_lease import (
    GPU_LEASE_CONFLICT_CODE,
    GpuLeaseConflictError,
    GpuLeaseTimeoutError,
)
from image_correction.knowledge_production import (
    KnowledgeApiError,
    _embedding_refusal,
    _ExternalEmbeddingRuntime,
    _ManagedEmbeddingRuntime,
)
from image_correction.managed_embeddings import (
    ManagedEmbeddingError,
    ManagedEmbeddingService,
    _failure_cause,
)
from image_correction.openai_embeddings import (
    EMBEDDING_ERROR_CODE_PATTERN,
    OpenAIEmbeddingClient,
    OpenAIEmbeddingError,
    _error_body_fields,
    _OfficialAsyncEmbeddingTransport,
    embedding_error_code,
)
from image_correction.qwen3_vl_embedding_backend import Qwen3VLEmbeddingBackendError
from tests.support.embedding_service_profile import embedding_service_resolved
from tests.unit.generation_retrieval_doubles import GENERATION

RAM = "managed_embedding_ram_unavailable"
VRAM = "managed_embedding_vram_unavailable"
UNAVAILABLE = "managed_embedding_backend_unavailable"
PRIVATE = "private-prompt-text-7431"


class _LibraryError(Exception):
    """A non-package exception with a ``code`` attribute: it must never be passed on."""

    code = "cuda_out_of_memory"


def _failing_factory(error: Exception) -> Any:
    async def factory(_settings: object, *, device_id: str) -> Any:
        raise error

    return factory


def _wire_error(body: object, status: int = 503) -> openai.APIStatusError:
    response = httpx.Response(status, request=httpx.Request("POST", "http://embedding.invalid/x"))
    return openai.APIStatusError("refused", response=response, body=body)


def _body(cause: str | None = RAM, code: str = UNAVAILABLE) -> dict[str, str]:
    body = {"message": "Managed embedding request failed.", "type": "t", "code": code}
    if cause is not None:
        body["cause"] = cause
    return body


# Test 1: the worker keeps the backend code as ``cause`` and logs one line.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "code", "cause"),
    [
        (Qwen3VLEmbeddingBackendError(RAM, "ram"), UNAVAILABLE, RAM),
        (Qwen3VLEmbeddingBackendError(VRAM, "vram"), UNAVAILABLE, VRAM),
        (Qwen3VLEmbeddingBackendError("Bad Code!", "x"), UNAVAILABLE, None),
        (RuntimeError(PRIVATE), UNAVAILABLE, None),
        (_LibraryError(PRIVATE), UNAVAILABLE, None),
        (GpuLeaseTimeoutError("t"), UNAVAILABLE, "gpu_lease_timeout"),
        (GpuLeaseConflictError("c"), GPU_LEASE_CONFLICT_CODE, "gpu_lease_failed"),
    ],
)
async def test_worker_keeps_the_backend_refusal_cause_and_logs_it(
    project_tmp: Path,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    code: str,
    cause: str | None,
) -> None:
    service = ManagedEmbeddingService(embedding_settings(project_tmp), _failing_factory(error))
    with (
        caplog.at_level(logging.WARNING, logger="image_correction.managed_embeddings"),
        pytest.raises(ManagedEmbeddingError) as caught,
    ):
        await service.embed((PRIVATE,))
    await service.close()
    assert (caught.value.code, caught.value.cause) == (code, cause)
    lines = [
        r.getMessage() for r in caplog.records if r.name == "image_correction.managed_embeddings"
    ]
    assert len(lines) == 1
    assert f"code={code}" in lines[0] and f"cause={cause}" in lines[0]
    assert type(error).__name__ in lines[0]
    assert PRIVATE not in lines[0] and PRIVATE not in str(caught.value)


# Test 2: the 503 body keeps ``error.code`` and adds the optional ``error.cause``.
@pytest.mark.parametrize(
    ("error", "cause"), [(Qwen3VLEmbeddingBackendError(RAM, "r"), RAM), (RuntimeError("x"), None)]
)
def test_the_503_body_adds_the_cause_and_keeps_the_documented_code(
    project_root: Path,
    project_tmp: Path,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    cause: str | None,
) -> None:
    resolved = embedding_service_resolved(project_root, project_tmp, api={}, scaling=None)
    composition = compose_managed_embedding_service(
        resolved, backend_factory=_failing_factory(error)
    )
    with (
        caplog.at_level(logging.WARNING, logger="image_correction.embedding_server"),
        TestClient(composition.app) as client,
    ):
        response = client.post(
            "/v1/embeddings", json={"model": "Qwen/Qwen3-Embedding-0.6B", "input": PRIVATE}
        )
    assert response.status_code == 503, response.text
    body = response.json()["error"]
    assert body["code"] == UNAVAILABLE
    assert body.get("cause") == cause
    assert PRIVATE not in response.text
    lines = [
        r.getMessage() for r in caplog.records if r.name == "image_correction.embedding_server"
    ]
    assert len(lines) == 1 and f"cause={cause}" in lines[0] and "status=503" in lines[0]


# Test 3: the client keeps status, service code and cause (async, sync, image transport).
@pytest.mark.asyncio
async def test_async_client_exposes_status_code_and_cause(
    caplog: pytest.LogCaptureFixture,
) -> None:
    instance = async_client(FakeTransport(failure=_wire_error(_body())))
    with (
        caplog.at_level(logging.WARNING, logger="image_correction.openai_embeddings"),
        pytest.raises(OpenAIEmbeddingError) as caught,
    ):
        await instance.embed(("first",))
    error = caught.value
    assert error.code == "embedding_request_failed"
    assert (error.status_code, error.remote_code, error.cause) == (503, UNAVAILABLE, RAM)
    assert error.specific_code == RAM
    assert SECRET not in str(error) and SECRET not in caplog.text
    assert f"cause={RAM}" in caplog.text


@pytest.mark.parametrize(
    ("body", "remote", "cause"),
    [
        (None, None, None),
        ("not a mapping", None, None),
        (_body(cause="Bad Cause!"), UNAVAILABLE, None),
        (_body(code="x" * 65), None, RAM),
        ({"error": _body()}, UNAVAILABLE, RAM),
    ],
)
def test_sync_client_drops_out_of_grammar_codes(
    body: object, remote: str | None, cause: str | None
) -> None:
    transport = FakeSyncTransport(failure=_wire_error(body))
    instance = OpenAIEmbeddingClient(embedding_config(), lambda: SECRET, transport=transport)
    with pytest.raises(OpenAIEmbeddingError) as caught:
        instance.embed(("first",))
    assert (caught.value.status_code, caught.value.remote_code, caught.value.cause) == (
        503,
        remote,
        cause,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content", "cause"),
    [
        (json.dumps({"error": _body()}).encode(), RAM),
        (b"not json", None),
        (b'{"error":{"cause":"' + b"a" * 20_000 + b'"}}', None),
        (b"", None),
    ],
)
async def test_image_transport_reads_a_bounded_error_body_inside_the_stream(
    content: bytes, cause: str | None
) -> None:
    transport = _OfficialAsyncEmbeddingTransport(embedding_config(), lambda: SECRET)
    http_client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _request: httpx.Response(503, content=content))
    )
    transport._http_client = http_client
    try:
        with pytest.raises(OpenAIEmbeddingError) as caught:
            await transport.create_image_embeddings(
                conversations=[{"role": "user", "content": []}],
                model="m",
                dimensions=None,
                timeout_seconds=1.0,
                bind_identity=False,
            )
    finally:
        await http_client.aclose()
        await transport.close()
    assert (caught.value.status_code, caught.value.cause) == (503, cause)
    assert caught.value.retryable is True


# Test 4: knowledge maps a refused embedding to a specific 503/504, never a bare internal_error.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "code"),
    [
        (Qwen3VLEmbeddingBackendError(RAM, "r"), RAM),
        (Qwen3VLEmbeddingBackendError(VRAM, "v"), VRAM),
        (RuntimeError("x"), UNAVAILABLE),
        # The documented dedicated-GPU conflict (docs/gpu-execution.md): handled by its own branch
        # in the runtime, not by the unavailable-code set, and still a 503 with its own code.
        (GpuLeaseConflictError("c"), GPU_LEASE_CONFLICT_CODE),
    ],
)
async def test_the_in_process_runtime_answers_a_specific_503(
    project_tmp: Path, error: Exception, code: str
) -> None:
    service = ManagedEmbeddingService(embedding_settings(project_tmp), _failing_factory(error))
    runtime = _ManagedEmbeddingRuntime(service)
    with pytest.raises(KnowledgeApiError) as caught:
        await runtime.embed(("alpha",), input_kind="document")
    await service.close()
    assert (caught.value.status_code, caught.value.code) == (503, code)


class _RefusingClient:
    def __init__(self, error: OpenAIEmbeddingError) -> None:
        self._error = error

    async def embed(self, *_args: object, **_kwargs: object) -> Any:
        raise self._error

    async def embed_images(self, *_args: object, **_kwargs: object) -> Any:
        raise self._error


def _external_runtime(client: _RefusingClient) -> _ExternalEmbeddingRuntime:
    """A runtime without its profile machinery: test-only, so the real ``embed`` is reached."""

    runtime = object.__new__(_ExternalEmbeddingRuntime)
    runtime._closed = False
    runtime.mistral_identity = None
    runtime._settings = SimpleNamespace(
        family=QWEN3_VL_EMBEDDING_FAMILY,
        max_total_characters=1_000,
        max_queue_requests=2,
        config=SimpleNamespace(request_timeout_seconds=2.0, max_concurrent_requests=1),
    )
    runtime._server_owned = True
    runtime._instruction = None
    runtime._client = client
    runtime._client_factory = lambda: client
    runtime._client_lock = asyncio.Lock()
    runtime._semaphore = asyncio.Semaphore(1)
    runtime._admission_lock = asyncio.Lock()
    runtime._waiting = 0
    runtime._supports_bounded_cancellation = True
    runtime._close_task = None
    return runtime


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["embed", "embed_images"])
async def test_the_external_runtime_answers_the_services_specific_code(path: str) -> None:
    failure = OpenAIEmbeddingError(
        "embedding_request_failed", "x", status_code=503, remote_code=UNAVAILABLE, cause=RAM
    )
    runtime = _external_runtime(_RefusingClient(failure))
    with pytest.raises(KnowledgeApiError) as caught:
        if path == "embed":
            await runtime.embed(("alpha",), input_kind="document")
        else:
            await runtime.embed_images([("image/png", b"x")], max_image_bytes=10)
    assert (caught.value.status_code, caught.value.code) == (503, RAM)


@pytest.mark.parametrize(
    ("status", "remote", "cause", "expected"),
    [
        (503, UNAVAILABLE, RAM, (503, RAM)),
        (503, UNAVAILABLE, None, (503, UNAVAILABLE)),
        (500, "managed_embedding_failed", None, None),
        (500, UNAVAILABLE, "embedding_overloaded", (503, "embedding_overloaded")),
        (501, UNAVAILABLE, "embedding_timeout", (504, "embedding_timeout")),
        (505, UNAVAILABLE, "embedding_identity_mismatch", None),
        (507, UNAVAILABLE, "embedding_overloaded illegal", None),
        (400, UNAVAILABLE, "embedding_overloaded", None),
        (504, "managed_embedding_timeout", None, (504, "managed_embedding_timeout")),
        (503, None, None, (503, "embedding_unavailable")),
        (503, UNAVAILABLE, "private cause", (503, UNAVAILABLE)),
        (400, "managed_embedding_invalid_input", None, None),
        (None, None, None, None),
    ],
)
def test_refusal_mapping_covers_status_and_missing_codes(
    status: int | None,
    remote: str | None,
    cause: str | None,
    expected: tuple[int, str] | None,
) -> None:
    error = OpenAIEmbeddingError(
        "embedding_request_failed", "x", status_code=status, remote_code=remote, cause=cause
    )
    mapped = _embedding_refusal(error)
    assert (None if mapped is None else (mapped.status_code, mapped.code)) == expected
    assert _embedding_refusal(RuntimeError("x")) is None


@pytest.mark.parametrize(
    ("code", "status", "expected"),
    [
        ("embedding_timeout", None, (504, "embedding_timeout")),
        ("embedding_overloaded", None, (503, "embedding_overloaded")),
        ("embedding_request_failed", 502, (503, "embedding_unavailable")),
        ("embedding_request_failed", 503, (503, "embedding_unavailable")),
        ("embedding_request_failed", 504, (504, "embedding_timeout")),
        ("embedding_identity_mismatch", None, None),
        ("embedding_request_failed", None, None),
    ],
)
def test_external_embedding_refusal_maps_only_proven_transients(
    code: str, status: int | None, expected: tuple[int, str] | None
) -> None:
    mapped = _embedding_refusal(OpenAIEmbeddingError(code, "private detail", status_code=status))
    observed = None if mapped is None else (mapped.status_code, mapped.code)
    assert observed == expected, "knowledge discarded a typed transient embedding refusal"
    if mapped is not None:
        assert "private detail" not in str(mapped)


@pytest.mark.parametrize("status", [500, 501, 505, 507])
def test_bare_non_transient_embedding_statuses_stay_unclassified(status: int) -> None:
    error = OpenAIEmbeddingError("embedding_request_failed", "private", status_code=status)
    assert _embedding_refusal(error) is None, "a bare upstream status got transient retry advice"


# Test 5: the retry branch of the auto-reference client keeps the service's code.
def test_a_retried_503_ends_with_the_body_code() -> None:
    body = json.dumps({"error": {"code": RAM, "message": "x"}}).encode()
    service = Service(_built())
    service.queue = [lambda _request: httpx.Response(503, content=body)] * 10
    assert _code(reference_client(service, max_attempts=2)) == RAM
    assert len(service.requests) == 2


@pytest.mark.parametrize("content", [b"", b"not json", b'{"error":{"code":"Bad Code!"}}'])
def test_a_retried_503_without_a_usable_code_keeps_the_status_code(content: bytes) -> None:
    service = Service(_built())
    service.queue = [lambda _request: httpx.Response(503, content=content)] * 10
    assert _code(reference_client(service, max_attempts=2)) == "knowledge_http_503"


# Test 6: the r5 record, reproduced on CPU: the job names the refusal and stays capped text-only.
def test_the_job_record_names_the_refusal_instead_of_internal_error() -> None:
    body = json.dumps({"error": {"code": RAM, "message": "x"}}).encode()
    service = Service(_built())
    service.queue = [lambda _request: httpx.Response(503, content=body)] * 10

    class Client:
        principal_id = GENERATION

        def __init__(self) -> None:
            self._inner = reference_client(service, max_attempts=2)

        def retrieve(self, request: Any, *, now: Any, cancelled: Any) -> Any:
            return self._inner.retrieve(request, now=now, cancelled=cancelled)

    outcome = _retrieve(_two_keywords(), Client)
    assert outcome.bundle.retrieval_failure == RAM
    assert outcome.bundle.status == "text_only"
    assert "retrieval_unavailable" in outcome.bundle.cap_reasons


# Test 8: properties. No input yields a code outside the fixed grammar.
@given(st.one_of(st.text(max_size=200), st.integers(), st.none(), st.binary(max_size=16)))
def test_property_an_error_code_is_fixed_grammar_or_dropped(value: object) -> None:
    result = embedding_error_code(value)
    if result is not None:
        assert result == value and EMBEDDING_ERROR_CODE_PATTERN.fullmatch(result)
        assert len(result) <= 64


_JSON = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=100)),
    lambda inner: st.one_of(
        st.lists(inner, max_size=3),
        st.dictionaries(st.sampled_from(["error", "code", "cause"]), inner),
    ),
    max_leaves=12,
)


@given(_JSON)
def test_property_a_body_never_yields_free_text(body: object) -> None:
    for value in _error_body_fields(body):
        assert value is None or EMBEDDING_ERROR_CODE_PATTERN.fullmatch(value)


@given(st.text(max_size=100))
def test_property_a_worker_cause_is_a_package_code_or_none(text: str) -> None:
    assert _failure_cause(_LibraryError(text)) is None
    cause = _failure_cause(Qwen3VLEmbeddingBackendError(text, "m"))
    assert cause is None or (cause == text and EMBEDDING_ERROR_CODE_PATTERN.fullmatch(cause))
