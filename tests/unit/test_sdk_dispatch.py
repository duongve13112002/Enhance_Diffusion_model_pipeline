"""Endpoint dispatch around the SDK clients of the VLM and the embedding service (R3 S3).

The probes run over an in-process ``httpx.MockTransport`` and the per-endpoint SDK transports
are labelled fakes; nothing opens a socket or calls a model. Fail-closed invariants: only a
refusal before start, a failed connect, or (for an idempotent call) a lost reply moves a call to
another endpoint; a definite answer is surfaced unchanged; a keyed ``/ready`` probe carries the
service key; every wait ends at the call's deadline.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any, ClassVar

import httpx
import openai
import pytest

from image_correction import openai_embeddings as embeddings_module
from image_correction import qwen_client as qwen_module
from image_correction.client_dispatch import DispatchError
from image_correction.config import load_runtime_settings
from image_correction.endpoint_settings import DispatchSettings
from image_correction.qwen_client import (
    AsyncQwenClient,
    QwenClient,
    QwenClientConfig,
    qwen_client_config_from_settings,
)
from image_correction.sdk_dispatch import (
    AsyncSdkDispatcher,
    SyncSdkDispatcher,
    build_sdk_pool,
    classify_sdk_failure,
)
from image_correction.service_signals import ready_body
from tests.config_factories import endpoint_dispatch_payload
from tests.unit.test_service_dispatch import _reading

ROOT = Path(__file__).resolve().parents[2]
A = "https://a.example:8443/v1"
B = "https://b.example:8443/v1"
REQUEST = httpx.Request("POST", "https://a.example:8443/v1/chat/completions")


class Clock:
    def __init__(self) -> None:
        self.t = 500.0

    def __call__(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        assert seconds >= 0
        self.t += seconds

    async def asleep(self, seconds: float) -> None:
        self.sleep(seconds)


def status_error(status: int, headers: dict[str, str] | None = None) -> openai.APIStatusError:
    response = httpx.Response(status, headers=headers or {}, request=REQUEST)
    cls: type[openai.APIStatusError] = {
        429: openai.RateLimitError,
        400: openai.BadRequestError,
        500: openai.InternalServerError,
        502: openai.InternalServerError,
        503: openai.InternalServerError,
        504: openai.InternalServerError,
    }[status]
    return cls("failed", response=response, body=None)


def connect_failure() -> openai.APIConnectionError:
    error = openai.APIConnectionError(request=REQUEST)
    error.__cause__ = httpx.ConnectError("refused", request=REQUEST)
    return error


def caused_by(error: BaseException, cause: BaseException) -> BaseException:
    error.__cause__ = cause
    return error


def connect_timeout() -> openai.APITimeoutError:
    """What the SDK raises for a connect timeout: ``APITimeoutError`` from the httpx error."""
    error = openai.APITimeoutError(request=REQUEST)
    error.__cause__ = httpx.ConnectTimeout("black hole")
    return error


def dispatch(**overrides: Any) -> DispatchSettings:
    return DispatchSettings.model_validate(
        endpoint_dispatch_payload(readings="service_signals", **overrides)
    )


class Replicas:
    """The scripted probes of a set of replicas, served through ``httpx.MockTransport``."""

    def __init__(self, **docs: dict[str, Any]) -> None:
        self.info = {
            "a.example": {"service": "qwen-vlm-gateway", "model": "m"},
            "b.example": {"service": "qwen-vlm-gateway", "model": "m"},
        }
        self.info.update({host.replace("_", "."): doc for host, doc in docs.items()})
        self.free = {"a.example": 4, "b.example": 4}
        self.auth: list[str | None] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        self.auth.append(request.headers.get("authorization"))
        if request.url.path == "/v1/service-info":
            return _json_response(200, self.info[host])
        assert request.url.path == "/ready"
        reading = _reading(limit=4, active=4 - self.free[host])
        status, body = ready_body(reading.ready, reading.capacity)
        return _json_response(status, body)


class _Body(httpx.SyncByteStream, httpx.AsyncByteStream):
    """A streamed body, so the dispatcher's ``iter_raw`` sees an unconsumed response."""

    def __init__(self, data: bytes) -> None:
        self.data = data

    def __iter__(self) -> Iterator[bytes]:
        yield self.data

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self.data


def _json_response(status: int, document: object) -> httpx.Response:
    return httpx.Response(
        status,
        headers={"content-type": "application/json"},
        stream=_Body(json.dumps(document).encode("utf-8")),
    )


@pytest.fixture
def replicas(monkeypatch: pytest.MonkeyPatch) -> Replicas:
    served = Replicas()
    real_client, real_async = httpx.Client, httpx.AsyncClient
    transport = httpx.MockTransport(served.handler)
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: real_client(transport=transport, **_plain(kw))
    )
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real_async(transport=transport, **_plain(kw))
    )
    return served


def _plain(kwargs: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in kwargs.items() if k != "verify"}


def pool_and_auth(clock: Clock, settings: DispatchSettings | None = None) -> Any:
    from image_correction.endpoint_identity import vlm_identity_of

    chosen = settings or dispatch(policy="ordered", max_endpoint_attempts=3)
    pool = build_sdk_pool((A, B), chosen, vlm_identity_of, clock)
    return pool, (lambda: {"Authorization": "Bearer service-key"})


# --- classification --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (status_error(429, {"retry-after": "7"}), ("refused_before_start", "7")),
        (status_error(503), ("refused_before_start", None)),
        (status_error(502), ("ambiguous", None)),
        (status_error(504), ("ambiguous", None)),
        (openai.APITimeoutError(request=REQUEST), ("ambiguous", None)),
        (TimeoutError(), ("ambiguous", None)),
        (connect_failure(), ("not_sent", None)),
        (openai.APIConnectionError(request=REQUEST), ("ambiguous", None)),
        # F8: a connect timeout is raised before any byte is written (httpcore 1.0.9
        # ``_connect``), a read timeout or a reset after the upload; the SDK wraps both.
        (connect_timeout(), ("not_sent", None)),
        (
            caused_by(openai.APITimeoutError(request=REQUEST), httpx.ReadTimeout("slow")),
            ("ambiguous", None),
        ),
        (
            caused_by(openai.APIConnectionError(request=REQUEST), httpx.ConnectTimeout("x")),
            ("not_sent", None),
        ),
        (
            caused_by(openai.APIConnectionError(request=REQUEST), httpx.ReadError("reset")),
            ("ambiguous", None),
        ),
        (
            caused_by(openai.APITimeoutError(request=REQUEST), httpx.WriteTimeout("body")),
            ("ambiguous", None),
        ),
        (status_error(400), (None, None)),
        (status_error(500), (None, None)),
        (ValueError("bad"), (None, None)),
    ],
)
def test_a_failure_is_classified_by_what_it_proves(
    error: BaseException, expected: tuple[str | None, str | None]
) -> None:
    assert classify_sdk_failure(error) == expected


# --- the synchronous dispatcher -----------------------------------------------------------------


def run_sync(
    replicas: Replicas,
    script: dict[str, list[BaseException | str]],
    *,
    settings: DispatchSettings | None = None,
    timeout: float = 30.0,
) -> tuple[Any, list[str], Clock]:
    clock = Clock()
    pool, auth = pool_and_auth(clock, settings)
    dispatcher = SyncSdkDispatcher(
        pool, ca_bundle=None, auth_headers=auth, clock=clock, sleep=clock.sleep
    )
    seen: list[str] = []

    def invoke(url: str, remaining: float) -> str:
        assert 0 < remaining <= timeout
        seen.append(url)
        step = script[url].pop(0) if script[url] else "ok"
        if isinstance(step, BaseException):
            raise step
        return f"{step}@{url}"

    try:
        return dispatcher.call(invoke, timeout), seen, clock
    finally:
        dispatcher.close()


def test_the_first_free_endpoint_takes_the_call_after_identity_and_capacity_probes(
    replicas: Replicas,
) -> None:
    result, seen, _ = run_sync(replicas, {A: [], B: []})
    assert result == f"ok@{A}" and seen == [A]
    # Class 13/16: the keyed /ready and service-info probes carried the service key.
    assert replicas.auth and set(replicas.auth) == {"Bearer service-key"}


def test_a_refusal_before_start_moves_to_the_other_endpoint(replicas: Replicas) -> None:
    result, seen, _ = run_sync(replicas, {A: [status_error(429, {"retry-after": "1"})], B: []})
    assert result == f"ok@{B}" and seen == [A, B]


def test_a_failed_connect_moves_to_the_other_endpoint(replicas: Replicas) -> None:
    result, seen, _ = run_sync(replicas, {A: [connect_failure()], B: []})
    assert result == f"ok@{B}" and seen == [A, B]


def test_a_lost_reply_is_not_re_sent_unless_the_call_is_idempotent(replicas: Replicas) -> None:
    with pytest.raises(openai.APITimeoutError):
        run_sync(replicas, {A: [openai.APITimeoutError(request=REQUEST)], B: []})
    result, seen, _ = run_sync(
        replicas,
        {A: [openai.APITimeoutError(request=REQUEST)], B: []},
        settings=dispatch(policy="ordered", idempotent=True, max_endpoint_attempts=3),
    )
    assert result == f"ok@{B}" and seen == [A, B]


def test_a_connect_timeout_moves_on_even_when_the_call_is_not_idempotent(
    replicas: Replicas,
) -> None:
    # F8: nothing was sent, so the black-holed replica costs the call one attempt, not the call.
    result, seen, _ = run_sync(replicas, {A: [connect_timeout()], B: []})
    assert result == f"ok@{B}" and seen == [A, B]


def test_an_idempotent_call_returns_to_a_tried_endpoint_up_to_the_profile_total(
    replicas: Replicas,
) -> None:
    lost = openai.APITimeoutError(request=REQUEST)
    many = dispatch(policy="ordered", idempotent=True, max_endpoint_attempts=5)
    result, seen, _ = run_sync(replicas, {A: [lost, lost], B: [lost, lost]}, settings=many)
    assert result.startswith("ok@") and len(seen) == 5 and seen[:2] == [A, B]
    # The total is a profile value: with 3 the same script ends the call unanswered.
    three = dispatch(policy="ordered", idempotent=True, max_endpoint_attempts=3)
    with pytest.raises(openai.APITimeoutError):
        run_sync(replicas, {A: [lost, lost], B: [lost, lost]}, settings=three)


def test_a_cancelled_probe_frees_the_probe_slot_without_judging_the_endpoint() -> None:
    class Cancelled(BaseException):
        pass

    class Stub:
        def stream(self, *args: Any, **kwargs: Any) -> Any:
            raise Cancelled

    clock = Clock()
    pool, auth = pool_and_auth(clock)
    dispatcher = SyncSdkDispatcher(
        pool, ca_bundle=None, auth_headers=auth, clock=clock, sleep=clock.sleep
    )
    dispatcher._probe_client = Stub()
    run = pool.run(clock.t + 30.0)
    step = run.step()
    assert step.kind == "probe" and step.url is not None
    assert pool._slots[step.url].probing
    with pytest.raises(Cancelled):
        dispatcher._probe(run, step)
    slot = pool._slots[step.url]
    assert not slot.probing and slot.cooldown_until == 0.0


def test_a_definite_answer_is_surfaced_once_and_never_retried(replicas: Replicas) -> None:
    script: dict[str, list[BaseException | str]] = {A: [status_error(400)], B: []}
    with pytest.raises(openai.BadRequestError):
        run_sync(replicas, script)
    assert script[B] == []


def test_an_endpoint_serving_another_model_is_never_used(replicas: Replicas) -> None:
    replicas.info["b.example"] = {"service": "qwen-vlm-gateway", "model": "other"}
    replicas.free["a.example"] = 0
    with pytest.raises(TimeoutError):
        run_sync(replicas, {A: [], B: []}, timeout=10.0)


def test_every_endpoint_excluded_is_a_dispatch_error_not_a_hang(replicas: Replicas) -> None:
    replicas.info["a.example"] = {"service": "someone-else"}
    replicas.info["b.example"] = {"service": "someone-else"}
    with pytest.raises((DispatchError, TimeoutError)):
        run_sync(replicas, {A: [], B: []}, timeout=6.0)


def test_all_saturated_ends_at_the_deadline(replicas: Replicas) -> None:
    replicas.free["a.example"] = 0
    replicas.free["b.example"] = 0
    with pytest.raises(TimeoutError):
        run_sync(replicas, {A: [], B: []}, timeout=9.0)


def test_a_saturated_endpoint_that_frees_up_is_used_within_the_deadline(
    replicas: Replicas,
) -> None:
    replicas.free["a.example"] = 0
    replicas.free["b.example"] = 0
    clock = Clock()
    pool, auth = pool_and_auth(clock)
    calls = {"n": 0}

    def sleep(seconds: float) -> None:
        clock.sleep(seconds)
        calls["n"] += 1
        if calls["n"] == 2:
            replicas.free["b.example"] = 4

    dispatcher = SyncSdkDispatcher(
        pool, ca_bundle=None, auth_headers=auth, clock=clock, sleep=sleep
    )
    assert dispatcher.call(lambda url, remaining: url, 30.0) == B
    dispatcher.close()


# --- the asynchronous dispatcher ------------------------------------------------------------------


async def run_async(
    replicas: Replicas,
    script: dict[str, list[BaseException | str]],
    *,
    settings: DispatchSettings | None = None,
    timeout: float = 30.0,
) -> tuple[Any, list[str]]:
    clock = Clock()
    pool, auth = pool_and_auth(clock, settings)
    dispatcher = AsyncSdkDispatcher(
        pool, ca_bundle=None, auth_headers=auth, clock=clock, sleep=clock.asleep
    )
    seen: list[str] = []

    async def invoke(url: str, remaining: float) -> str:
        seen.append(url)
        step = script[url].pop(0) if script[url] else "ok"
        if isinstance(step, BaseException):
            raise step
        return f"{step}@{url}"

    try:
        return await dispatcher.call(invoke, timeout), seen
    finally:
        await dispatcher.close()


@pytest.mark.asyncio
async def test_async_refusal_moves_on_and_a_lost_reply_does_not(replicas: Replicas) -> None:
    result, seen = await run_async(replicas, {A: [status_error(503)], B: []})
    assert result == f"ok@{B}" and seen == [A, B]
    with pytest.raises(openai.APITimeoutError):
        await run_async(replicas, {A: [openai.APITimeoutError(request=REQUEST)], B: []})


@pytest.mark.asyncio
async def test_an_async_cancelled_probe_frees_the_probe_slot(replicas: Replicas) -> None:
    class Stub:
        def stream(self, *args: Any, **kwargs: Any) -> Any:
            raise asyncio.CancelledError

    clock = Clock()
    pool, auth = pool_and_auth(clock)
    dispatcher = AsyncSdkDispatcher(
        pool, ca_bundle=None, auth_headers=auth, clock=clock, sleep=clock.asleep
    )
    dispatcher._probe_client = Stub()
    run = pool.run(clock.t + 30.0)
    step = run.step()
    assert step.kind == "probe" and step.url is not None
    assert pool._slots[step.url].probing
    with pytest.raises(asyncio.CancelledError):
        await dispatcher._probe(run, step)
    slot = pool._slots[step.url]
    assert not slot.probing and slot.cooldown_until == 0.0


@pytest.mark.asyncio
async def test_async_invoke_cancelled_mid_send_records_an_ambiguous_attempt(
    replicas: Replicas,
) -> None:
    # The request may have been written: the attempt is closed as ambiguous (not abandoned),
    # so the slot is free and the pool does not treat the cancelled send as proof of nothing.
    clock = Clock()
    pool, auth = pool_and_auth(clock)
    started = asyncio.Event()
    dispatcher = AsyncSdkDispatcher(
        pool, ca_bundle=None, auth_headers=auth, clock=clock, sleep=clock.asleep
    )

    async def hang(url: str, remaining: float) -> str:
        started.set()
        await asyncio.sleep(3600)
        return url

    task = asyncio.create_task(dispatcher.call(hang, 30.0))
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert all(slot.in_flight == 0 for slot in pool._slots.values())
    await dispatcher.close()


@pytest.mark.asyncio
async def test_async_wait_is_cancellable_and_leaves_no_open_attempt(replicas: Replicas) -> None:
    replicas.free["a.example"] = 0
    replicas.free["b.example"] = 0
    clock = Clock()
    pool, auth = pool_and_auth(clock)
    started = asyncio.Event()

    async def sleep(seconds: float) -> None:
        started.set()
        await asyncio.sleep(3600)

    dispatcher = AsyncSdkDispatcher(
        pool, ca_bundle=None, auth_headers=auth, clock=clock, sleep=sleep
    )

    async def never(url: str, remaining: float) -> str:
        raise AssertionError("nothing may be sent while every endpoint is saturated")

    task = asyncio.create_task(dispatcher.call(never, 30.0))
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await dispatcher.close()


# --- the VLM and embedding clients choose the dispatching transport ------------------------------


class FakeChat:
    created: ClassVar[list[str]] = []

    def __init__(self, config: QwenClientConfig, credential_provider: Any) -> None:
        self.url = config.base_url
        assert config.endpoints == () and config.dispatch is None
        FakeChat.created.append(self.url)
        self.calls = 0

    def create_completion(self, **kwargs: Any) -> Any:
        self.calls += 1
        return f"completion@{self.url}"

    def close(self) -> None:
        pass


class FakeAsyncChat(FakeChat):
    async def create_completion(self, **kwargs: Any) -> Any:
        self.calls += 1
        return f"completion@{self.url}"

    async def close(self) -> None:  # type: ignore[override]
        pass


def _vlm_config(endpoints: tuple[str, ...], settings: DispatchSettings | None) -> QwenClientConfig:
    resolved = load_runtime_settings("configs/external-qwen.example.yaml", ROOT)
    base = qwen_client_config_from_settings(resolved, stage="audit")
    return dataclasses.replace(
        base,
        base_url=endpoints[0],
        endpoints=endpoints,
        dispatch=settings,
        transport_retries=0,
    )


def test_qwen_config_needs_endpoints_and_dispatch_together_and_the_first_is_the_base_url() -> None:
    settings = dispatch(policy="ordered")
    with pytest.raises(ValueError, match="set together"):
        _vlm_config((A, B), None)
    base = _vlm_config((A, B), settings)
    with pytest.raises(ValueError, match="set together"):
        dataclasses.replace(base, endpoints=())
    with pytest.raises(ValueError, match="first configured endpoint"):
        dataclasses.replace(base, base_url=B)


def test_the_qwen_config_from_a_profile_carries_the_endpoint_list() -> None:
    resolved = load_runtime_settings("configs/external-qwen.example.yaml", ROOT)
    config = qwen_client_config_from_settings(resolved, stage="audit")
    vision = resolved.settings.require_vision()
    assert config.endpoints == tuple(entry.url for entry in vision.endpoints)
    assert config.dispatch == vision.dispatch
    managed = qwen_client_config_from_settings(
        resolved, stage="audit", base_url="http://127.0.0.1:9/v1"
    )
    assert managed.endpoints == () and managed.dispatch is None


def test_qwen_client_dispatches_over_its_endpoints(
    replicas: Replicas, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(qwen_module, "_OfficialOpenAITransport", FakeChat)
    FakeChat.created = []
    config = _vlm_config((A, B), dispatch(policy="ordered"))
    client = QwenClient(project_root=ROOT, config=config, credential_provider=lambda: "service-key")
    try:
        reply = client._transport.create_completion(
            messages=(), model="m", timeout_seconds=10.0, max_output_tokens=5, response_schema=None
        )
    finally:
        client.close()
    assert reply == f"completion@{A}" and FakeChat.created == [A, B]
    assert set(replicas.auth) == {"Bearer service-key"}


@pytest.mark.asyncio
async def test_async_qwen_client_dispatches_over_its_endpoints(
    replicas: Replicas, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(qwen_module, "_OfficialAsyncOpenAITransport", FakeAsyncChat)
    FakeAsyncChat.created = []
    replicas.free["a.example"] = 0
    config = _vlm_config((A, B), dispatch(policy="ordered"))
    client = AsyncQwenClient(
        project_root=ROOT, config=config, credential_provider=lambda: "service-key"
    )
    try:
        reply = await client._async_transport.create_completion(
            messages=(), model="m", timeout_seconds=10.0, max_output_tokens=5, response_schema=None
        )
    finally:
        await client.close()
    assert reply == f"completion@{B}"


def test_a_profile_without_dispatch_keeps_the_single_sdk_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(qwen_module, "_OfficialOpenAITransport", FakeChat)
    FakeChat.created = []
    config = (
        _vlm_config((A,), None)
        if False
        else dataclasses.replace(
            _vlm_config((A,), dispatch(policy="ordered")), endpoints=(), dispatch=None
        )
    )
    client = QwenClient(project_root=ROOT, config=config, credential_provider=lambda: "k")
    assert isinstance(client._transport, FakeChat)
    client.close()


class FakeEmbedding:
    created: ClassVar[list[str]] = []

    def __init__(self, config: Any, credential_provider: Any) -> None:
        self.url = config.base_url
        assert config.endpoints == () and config.dispatch is None
        FakeEmbedding.created.append(self.url)

    def create_embeddings(self, **kwargs: Any) -> Any:
        return f"embedding@{self.url}"

    async def get_service_info(self) -> object:
        return {"from": self.url}

    def close(self) -> None:
        pass


class FakeAsyncEmbedding(FakeEmbedding):
    async def create_embeddings(self, **kwargs: Any) -> Any:  # type: ignore[override]
        return f"embedding@{self.url}"

    async def close(self) -> None:  # type: ignore[override]
        pass


def _embedding_config(settings: DispatchSettings | None, endpoints: tuple[str, ...]) -> Any:
    return embeddings_module.OpenAIEmbeddingConfig.model_validate(
        {
            "protocol": "openai_embeddings",
            "protocol_revision": "openai-3.13.0",
            "endpoint_route": "/embeddings",
            "base_url": endpoints[0],
            "model": "reviewed-embedding-model",
            "dimensions": 3,
            "encoding_format": "float",
            "max_batch_size": 4,
            "max_concurrent_requests": 2,
            "request_timeout_seconds": 5.0,
            "max_input_characters": 64,
            "max_response_bytes": 4_096,
            "transport_retries": 0,
            "backend_extension_policy": "forbid",
            "endpoints": list(endpoints) if settings is not None else [],
            "dispatch": settings,
        }
    )


def test_embedding_config_needs_endpoints_and_dispatch_together() -> None:
    plain = _embedding_config(None, (A,)).model_dump()
    with pytest.raises(ValueError, match="set together"):
        embeddings_module.OpenAIEmbeddingConfig.model_validate({**plain, "endpoints": [A]})
    with pytest.raises(ValueError, match="first configured endpoint"):
        embeddings_module.OpenAIEmbeddingConfig.model_validate(
            {
                **_embedding_config(dispatch(), (A, B)).model_dump(),
                "base_url": B,
            }
        )


def test_embedding_client_dispatches_and_reads_service_info_from_the_first_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(embeddings_module, "_OfficialEmbeddingTransport", FakeEmbedding)
    monkeypatch.setattr(embeddings_module, "_OfficialAsyncEmbeddingTransport", FakeAsyncEmbedding)
    FakeEmbedding.created = []
    served = Replicas()
    served.info = {
        "a.example": {
            "service": "managed-embedding",
            "model": "m",
            "dimensions": 3,
            "family": "f",
            "identity": "i",
        },
        "b.example": {
            "service": "managed-embedding",
            "model": "m",
            "dimensions": 3,
            "family": "f",
            "identity": "i",
        },
    }
    transport = httpx.MockTransport(served.handler)
    real_client = httpx.Client
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: real_client(transport=transport, **_plain(kw))
    )
    config = _embedding_config(dispatch(policy="ordered", idempotent=True), (A, B))
    client = embeddings_module.OpenAIEmbeddingClient(config, lambda: "service-key")
    try:
        reply = client._transport.create_embeddings(
            input_texts=["x"],
            model="reviewed-embedding-model",
            dimensions=3,
            encoding_format="float",
            timeout_seconds=5.0,
        )
    finally:
        client.close()
    assert reply == f"embedding@{A}" and FakeEmbedding.created == [A, B]
    assert set(served.auth) == {"Bearer service-key"}


@pytest.mark.asyncio
async def test_async_embedding_service_info_comes_from_the_first_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(embeddings_module, "_OfficialAsyncEmbeddingTransport", FakeAsyncEmbedding)
    config = _embedding_config(dispatch(policy="ordered"), (A, B))
    client = embeddings_module.AsyncOpenAIEmbeddingClient(config, lambda: "service-key")
    try:
        assert await client._transport.get_service_info() == {"from": A}
    finally:
        await client.close()
