"""Decision 740: bounded error reads, cancellation and concurrent k isolation.

Pre-mortem items: 15 (error parsing is bounded and non-reflective), 16 (legacy oversize peer,
undersized header), 24 (cancellation during the error read releases everything; concurrent
requests with different k do not leak state).
"""

from __future__ import annotations

import asyncio
import socket
from typing import Any

import httpx
import pytest

from image_correction.auto_reference_client import _MAX_ERROR_BYTES, AutoReferenceClientError
from image_correction.knowledge_auto_bundles import AutoBundleRequest
from tests.unit.test_auto_reference_client import (
    NOW,
    REQUEST,
    Service,
    _BlockingStream,
    _built,
    _client,
    _code,
    _NetworkStream,
    _RecordingSocket,
    _watcher_threads,
)
from tests.unit.test_knowledge_auto_bundle_service import _request_body, _service

BIG = 16_777_216


def _error_response(service: Service, payload: bytes, *, chunk: int) -> httpx.Response:
    chunks = [payload[i : i + chunk] for i in range(0, len(payload), chunk)]
    return httpx.Response(
        422, headers={"content-type": "application/json"}, stream=service.stream(chunks)
    )


def _refusal(
    details: str | None = None, pad: int = 0, bound: int = REQUEST.max_bundle_bytes
) -> bytes:
    # The service echoes the budget the client sent as ``bound_bytes``.
    if details is None:
        details = f'{{"measured_bytes":{bound + 400},"bound_bytes":{bound}}}'
    head = '{"error":{"code":"bundle_exceeds_client_bound","message":"'
    return (head + "x" * pad + '","details":' + details + "}}").encode()


def _raised(service: Service, request: AutoBundleRequest = REQUEST, **settings: Any) -> Any:
    with pytest.raises(AutoReferenceClientError) as raised:
        _client(service, **settings).retrieve(request, now=NOW)
    return raised.value


def test_a_chunked_refusal_is_parsed_and_a_tiny_bundle_budget_does_not_hide_it() -> None:
    service = Service(_built())
    # The body is larger than the 1,024-byte bundle budget: the error read has its own bound.
    payload = _refusal(pad=1_500, bound=1_024)
    assert 1_024 < len(payload) <= _MAX_ERROR_BYTES
    service.queue = [lambda _r: _error_response(service, payload, chunk=7)]
    small = REQUEST.model_copy(update={"max_bundle_bytes": 1_024})
    error = _raised(service, small, max_bundle_bytes=1_024)
    assert (error.code, error.measured_bytes, error.bound_bytes) == (
        "bundle_exceeds_client_bound",
        1_424,
        1_024,
    )


def test_an_error_body_at_the_bound_parses_and_over_it_keeps_only_the_status_code() -> None:
    base = len(_refusal())
    exact = _refusal(pad=_MAX_ERROR_BYTES - base)
    assert len(exact) == _MAX_ERROR_BYTES
    service = Service(_built())
    service.queue = [lambda _r: _error_response(service, exact, chunk=4_096)]
    assert _raised(service).bound_bytes == REQUEST.max_bundle_bytes
    over = _refusal(pad=_MAX_ERROR_BYTES - base + 4_000)
    service = Service(_built())
    service.queue = [lambda _r: _error_response(service, over, chunk=1_024)]
    error = _raised(service)
    assert (error.code, error.measured_bytes, error.bound_bytes) == (
        "knowledge_http_422",
        None,
        None,
    )
    # The read stopped at the chunk that crossed the bound and the stream was closed.
    log = service.streams[0]
    assert log["read"] < -(-len(over) // 1_024) and log.get("closed", 0) >= 1


@pytest.mark.parametrize(
    "payload",
    [
        # Duplicate numeric key: the later value must never win silently.
        b'{"error":{"code":"bundle_exceeds_client_bound","message":"x","details":'
        b'{"measured_bytes":900,"measured_bytes":1,"bound_bytes":500}}}',
        # Excessive nesting is refused by the bounded parser.
        b'{"error":{"code":"bundle_exceeds_client_bound","message":"x","details":'
        + b"[" * 300
        + b"]" * 300
        + b"}}",
    ],
)
def test_duplicate_keys_and_deep_nesting_in_an_error_body_carry_no_number(payload: bytes) -> None:
    service = Service(_built())
    service.queue = [lambda _r: _error_response(service, payload, chunk=64)]
    error = _raised(service)
    assert (error.measured_bytes, error.bound_bytes) == (None, None)
    assert error.code in {"knowledge_http_422", "bundle_exceeds_client_bound"}


def test_an_undersized_header_with_an_oversized_stream_is_refused_while_streaming() -> None:
    service = Service(_built())
    chunks = [b"x" * 512] * 8
    service.queue = [
        lambda _r: httpx.Response(
            200,
            headers={"content-type": "application/json", "content-length": "10"},
            stream=service.stream(chunks),
        )
    ]
    small = REQUEST.model_copy(update={"max_bundle_bytes": 1_024})
    error = _raised(service, small, max_bundle_bytes=1_024)
    assert (error.code, error.bound_bytes) == ("response_too_large", 1_024)
    assert service.streams[0]["read"] == 3 < len(chunks)


def test_a_cancel_during_the_error_read_releases_the_response_and_the_watcher() -> None:
    body = _BlockingStream()
    raw = _RecordingSocket()
    try:
        service = Service(_built())
        service.queue = [
            lambda _r: httpx.Response(
                422,
                headers={"content-type": "application/json"},
                stream=body,
                extensions={"network_stream": _NetworkStream(raw)},
            )
        ]
        assert _code(_client(service), cancelled=body.started.is_set) == "cancelled"
    finally:
        raw.close()
    assert body.woken_by_close is True and body.closes >= 1
    assert raw.shutdowns == [socket.SHUT_RDWR]
    assert len(service.requests) == 1
    assert _watcher_threads() == []


def _limited(job_id: str, k: int) -> AutoBundleRequest:
    return AutoBundleRequest.model_validate(
        {**_request_body(job_id=job_id), "max_bundle_bytes": BIG, "per_keyword_max_references": k}
    )


async def test_concurrent_requests_with_different_k_stay_isolated(
    project_root: Any, project_tmp: Any
) -> None:
    async with _service(project_root, project_tmp) as env:
        service = env.service
        barrier = asyncio.Barrier(2)
        embed = service._embed_identity_bound

        async def gated(*args: Any, **kwargs: Any) -> Any:
            # Both freezes must be inside the embedding step before either continues.
            await asyncio.wait_for(barrier.wait(), timeout=30)
            return await embed(*args, **kwargs)

        service._embed_identity_bound = gated  # type: ignore[method-assign]
        profile_k = service._runtime.auto_bundle.per_keyword_max_references
        one, two = await asyncio.gather(
            service.freeze_auto_bundle(_limited("job-c1", 1), principal_id="correction_retrieval"),
            service.freeze_auto_bundle(_limited("job-c2", 2), principal_id="correction_retrieval"),
        )
        assert (one.threshold_set.per_keyword_max_references, one.job_id) == (1, "job-c1")
        assert (two.threshold_set.per_keyword_max_references, two.job_id) == (2, "job-c2")
        assert all(len(keyword.entries) <= 1 for keyword in one.keywords)
        assert all(len(keyword.entries) <= 2 for keyword in two.keywords)
        assert service._runtime.auto_bundle.per_keyword_max_references == profile_k
