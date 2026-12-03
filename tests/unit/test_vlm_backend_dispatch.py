"""R3-SERVICE-RESOURCES S5 integration with S3: the attached VLM gateway behind client dispatch.

The real gateway app (``create_vlm_gateway_app`` over an attached pool) is reached through the real
OpenAI SDK and the real ``SyncSdkDispatcher`` / ``AsyncSdkDispatcher``, with in-process transports
standing in for the network and a scripted double (``tests/support/vlm_backend_doubles.py``) for the
vLLM server behind the gateway. The bodies, statuses and ``Retry-After`` headers the client reads
are therefore the gateway's real wire, but nothing here proves a real vLLM or SGLang server works
(live qualification is ``not_run``). Nothing opens a socket.

Fail-closed invariants: ``service_starting`` is a try-later refusal that waits only as long as the
call's deadline allows; ``backend_identity_mismatch`` (503 before any work, 502 on a backend
answer) excludes that endpoint for the rest of the call and another endpoint is used only as the
retry class allows; a stopped-resident (drained) gateway is a closed, still-loaded refusal and
never a release.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Any

import httpx
import httpx2
import openai
import pytest
from fastapi.testclient import TestClient

from image_correction.client_dispatch import DispatchRun, DispatchStep
from image_correction.endpoint_identity import vlm_identity_of
from image_correction.endpoint_settings import DispatchSettings
from image_correction.sdk_dispatch import AsyncSdkDispatcher, SyncSdkDispatcher, build_sdk_pool
from image_correction.service_drain import DrainController
from image_correction.service_signals import parse_ready_reading
from image_correction.vlm_runtime import runtime_adapter
from tests.config_factories import endpoint_dispatch_payload
from tests.support.vlm_backend_doubles import ALIAS, ScriptedTransport, chat_reply, good_routes
from tests.unit.test_sdk_dispatch import Clock, _Body
from tests.unit.test_vlm_backend_gateway import (
    AUTH,
    DUMMY_KEY,
    MISMATCH_CODE,
    RETRY_AFTER_SECONDS,
    Attached,
    wait_for_reason,
)

A = "https://a.example:8443/v1"
B = "https://b.example:8443/v1"
MAX_TOKENS_FIELD = runtime_adapter("vllm").max_tokens_field
SWAPPED_MODELS = (200, json.dumps({"data": [{"id": "some-other-model"}]}).encode())
WRONG_ALIAS_ANSWER = chat_reply("some-other-model", id="c1", object="chat.completion", created=0)


def dispatch_block(**overrides: object) -> DispatchSettings:
    return DispatchSettings.model_validate(endpoint_dispatch_payload(**overrides))


class Network:
    """The in-process network: gateway apps by host, for the SDK exchange and the probes."""

    def __init__(self, stack: ExitStack) -> None:
        self._stack = stack
        self.clients: dict[str, TestClient] = {}
        self.gateways: dict[str, Attached] = {}
        self.chats: dict[str, int] = {}
        self.probed: list[tuple[str, str, int, object]] = []

    def serve(self, url: str, gateway: Attached, *, wait: bool = True) -> TestClient:
        host = httpx.URL(url).host
        client = self._stack.enter_context(TestClient(gateway.app))
        self.clients[host] = client
        self.gateways[host] = gateway
        self.chats[host] = 0
        if wait:
            gateway.wait_ready(client)
        return client

    def backend_chats(self, url: str) -> int:
        """Chats that reached the backend double behind the gateway at ``url``."""
        return len(self.gateways[httpx.URL(url).host].urls)

    def exchange(self, request: httpx2.Request) -> httpx2.Response:
        host = request.url.host
        if request.method == "POST":
            self.chats[host] += 1
        headers = {
            name: value
            for name, value in request.headers.items()
            if name in {"authorization", "content-type"}
        }
        answer = self.clients[host].request(
            request.method, request.url.path, content=request.content, headers=headers
        )
        passed = {
            name: value
            for name, value in answer.headers.items()
            if name in {"content-type", "retry-after"}
        }
        return httpx2.Response(answer.status_code, headers=passed, content=answer.content)

    def probe(self, request: httpx.Request) -> httpx.Response:
        answer = self.clients[request.url.host].get(request.url.path, headers=AUTH)
        passed = {
            name: value
            for name, value in answer.headers.items()
            if name in {"content-type", "retry-after"}
        }
        return httpx.Response(answer.status_code, headers=passed, stream=_Body(answer.content))


@pytest.fixture
def network(monkeypatch: pytest.MonkeyPatch) -> Iterator[Network]:
    stack = ExitStack()
    net = Network(stack)
    transport = httpx.MockTransport(net.probe)

    # Subclasses, not lambdas: the SDK runs ``isinstance(client, httpx.Client)`` on a client it
    # is given; the dispatchers build their own probe clients through these names.
    class ProbeClient(httpx.Client):
        def __init__(self, **kw: Any) -> None:
            super().__init__(transport=transport, **{k: v for k, v in kw.items() if k != "verify"})

    class ProbeAsyncClient(httpx.AsyncClient):
        def __init__(self, **kw: Any) -> None:
            super().__init__(transport=transport, **{k: v for k, v in kw.items() if k != "verify"})

    monkeypatch.setattr(httpx, "Client", ProbeClient)
    monkeypatch.setattr(httpx, "AsyncClient", ProbeAsyncClient)
    original = DispatchRun.probe_done

    def recording(
        self: DispatchRun,
        step: DispatchStep,
        status_code: int,
        body: object,
        retry_after: str | None = None,
    ) -> None:
        assert step.url is not None and step.probe is not None
        net.probed.append((step.url, step.probe, status_code, body))
        original(self, step, status_code, body, retry_after)

    monkeypatch.setattr(DispatchRun, "probe_done", recording)
    try:
        yield net
    finally:
        stack.close()


def starting_gateway() -> tuple[Attached, Any]:
    """A gateway whose first poll is held, so it answers 503 ``service_starting``."""
    import threading

    gate = threading.Event()
    transport = ScriptedTransport(good_routes("vllm"))
    transport.routes["/health"] = lambda: (gate.wait(10), (200, b""))[1]
    return Attached("vllm", transport=transport), gate


def swapped_gateway() -> Attached:
    """A gateway whose backend lists another model: every chat is 503 without ``Retry-After``."""
    gateway = Attached("vllm")
    gateway.transport.routes["/v1/models"] = SWAPPED_MODELS
    return gateway


def wrong_answer_gateway() -> Attached:
    """A gateway that is ready but whose backend answers a chat under another model name."""
    return Attached("vllm", upstream=lambda _url, _body: (200, WRONG_ALIAS_ANSWER))


class Calls:
    """One ``invoke`` for the dispatchers: a real SDK client per call over the network double."""

    def __init__(self, network: Network) -> None:
        self.network = network
        self.seen: list[str] = []
        self.errors: list[openai.APIStatusError] = []

    def _client(self, url: str, remaining: float) -> openai.OpenAI:
        return openai.OpenAI(
            api_key=DUMMY_KEY,
            base_url=url,
            max_retries=0,
            timeout=remaining,
            http_client=httpx2.Client(transport=httpx2.MockTransport(self.network.exchange)),
        )

    def invoke(self, url: str, remaining: float) -> str:
        self.seen.append(url)
        with self._client(url, remaining) as client:
            try:
                client.chat.completions.create(
                    model=ALIAS,
                    messages=[{"role": "user", "content": "hi"}],
                    extra_body={MAX_TOKENS_FIELD: 64},
                )
            except openai.APIStatusError as error:
                self.errors.append(error)
                raise
        return url

    async def ainvoke(self, url: str, remaining: float) -> str:
        self.seen.append(url)
        client = openai.AsyncOpenAI(
            api_key=DUMMY_KEY,
            base_url=url,
            max_retries=0,
            timeout=remaining,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(self.network.exchange)),
        )
        async with client:
            try:
                await client.chat.completions.create(
                    model=ALIAS,
                    messages=[{"role": "user", "content": "hi"}],
                    extra_body={MAX_TOKENS_FIELD: 64},
                )
            except openai.APIStatusError as error:
                self.errors.append(error)
                raise
        return url


def sync_dispatcher(
    urls: tuple[str, ...],
    clock: Clock,
    *,
    sleep: Callable[[float], None] | None = None,
    **block: object,
) -> SyncSdkDispatcher:
    settings = dispatch_block(
        readings="service_signals" if len(urls) > 1 else "none", policy="ordered", **block
    )
    pool = build_sdk_pool(urls, settings, vlm_identity_of, clock)
    return SyncSdkDispatcher(
        pool,
        ca_bundle=None,
        auth_headers=lambda: dict(AUTH),
        clock=clock,
        sleep=sleep or clock.sleep,
    )


def code_of(error: openai.APIStatusError) -> object:
    body = error.body
    return body.get("code") if isinstance(body, dict) else None  # type: ignore[union-attr]


# --- service_starting: a try-later refusal that honours the deadline --------------------------


def test_service_starting_waits_the_advised_time_then_succeeds_within_the_deadline(
    network: Network,
) -> None:
    gateway, gate = starting_gateway()
    client = network.serve(A, gateway, wait=False)
    clock, slept = Clock(), []

    def sleep(seconds: float) -> None:
        # The backend becomes ready while the client waits, as a real slow start would.
        slept.append(seconds)
        clock.sleep(seconds)
        gate.set()
        gateway.wait_ready(client)

    try:
        dispatcher = sync_dispatcher((A,), clock, sleep=sleep, max_endpoint_attempts=3)
        calls = Calls(network)
        start = clock.t
        assert dispatcher.call(calls.invoke, 30.0) == A
    finally:
        gate.set()
    (refusal,) = calls.errors
    assert refusal.status_code == 503 and code_of(refusal) == "service_starting"
    assert refusal.response.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
    assert calls.seen == [A, A] and len(gateway.urls) == 1
    # The advice is never shortened: the whole advised time passed before the second attempt.
    assert clock.t - start == pytest.approx(RETRY_AFTER_SECONDS) and sum(slept) == pytest.approx(
        RETRY_AFTER_SECONDS
    )


def test_service_starting_never_waits_past_the_calls_deadline(network: Network) -> None:
    gateway, gate = starting_gateway()
    network.serve(A, gateway, wait=False)
    clock = Clock()
    try:
        dispatcher = sync_dispatcher((A,), clock, max_endpoint_attempts=3)
        calls = Calls(network)
        start = clock.t
        with pytest.raises(openai.APIStatusError) as caught:
            dispatcher.call(calls.invoke, 3.0)
    finally:
        gate.set()
    assert caught.value.status_code == 503 and code_of(caught.value) == "service_starting"
    # One attempt, the advice (7 s) is longer than the 3 s left, so the call ends at its deadline
    # and no second attempt is made after it.
    assert calls.seen == [A] and gateway.urls == []
    assert clock.t - start == pytest.approx(3.0)


def test_a_starting_gateway_is_not_sent_to_while_another_endpoint_is_ready(
    network: Network,
) -> None:
    starting, gate = starting_gateway()
    network.serve(A, starting, wait=False)
    network.serve(B, Attached("vllm"))
    clock = Clock()
    try:
        calls = Calls(network)
        assert sync_dispatcher((A, B), clock).call(calls.invoke, 30.0) == B
    finally:
        gate.set()
    assert calls.seen == [B] and network.chats["a.example"] == 0
    a_readings = [p for p in network.probed if p[0] == A and p[1] == "ready"]
    assert a_readings and all(status == 503 for _, _, status, _ in a_readings)


# --- backend_identity_mismatch: excluded for the call, never retried on that endpoint ---------


@pytest.mark.parametrize("idempotent", [False, True])
def test_a_mismatch_before_any_work_is_never_retried_on_the_same_endpoint(
    network: Network, idempotent: bool
) -> None:
    gateway = swapped_gateway()
    client = network.serve(A, gateway, wait=False)
    wait_for_reason(client, MISMATCH_CODE)
    clock, slept = Clock(), []
    dispatcher = sync_dispatcher(
        (A,),
        clock,
        sleep=lambda seconds: (slept.append(seconds), clock.sleep(seconds))[0],
        idempotent=idempotent,
        max_endpoint_attempts=4,
    )
    calls = Calls(network)
    with pytest.raises(openai.APIStatusError) as caught:
        dispatcher.call(calls.invoke, 30.0)
    assert caught.value.status_code == 503 and code_of(caught.value) == MISMATCH_CODE
    assert "retry-after" not in caught.value.response.headers
    assert calls.seen == [A] and slept == [] and gateway.urls == []


def test_the_same_refusal_without_the_mismatch_code_is_still_retried(network: Network) -> None:
    # The control: a backend that is merely unreachable answers 503 ``upstream_unavailable`` with
    # ``Retry-After`` and the lone endpoint is tried again after the advice, to the profile total.
    gateway = Attached("vllm")
    client = network.serve(A, gateway)
    gateway.transport.routes["/health"] = httpx.ConnectError("refused")
    gateway.wait_ready(client, ready=False)
    clock = Clock()
    calls = Calls(network)
    with pytest.raises(openai.APIStatusError) as caught:
        sync_dispatcher((A,), clock, max_endpoint_attempts=3).call(calls.invoke, 120.0)
    assert code_of(caught.value) == "upstream_unavailable"
    assert calls.seen == [A, A, A]


def test_a_mismatch_before_any_work_moves_to_the_other_endpoint(network: Network) -> None:
    healthy_at_probe = Attached("vllm")
    network.serve(A, healthy_at_probe)
    network.serve(B, Attached("vllm"))
    clock = Clock()
    calls = Calls(network)
    dispatcher = sync_dispatcher((A, B), clock, max_endpoint_attempts=3)

    def swap_then_invoke(url: str, remaining: float) -> str:
        # A was read as ready; its backend is swapped before the chat arrives.
        if not calls.seen:
            healthy_at_probe.transport.routes["/v1/models"] = SWAPPED_MODELS
            wait_for_reason(network.clients["a.example"], MISMATCH_CODE)
        return calls.invoke(url, remaining)

    assert dispatcher.call(swap_then_invoke, 30.0) == B
    (refusal,) = calls.errors
    assert refusal.status_code == 503 and code_of(refusal) == MISMATCH_CODE
    assert calls.seen == [A, B] and healthy_at_probe.urls == []


def test_a_mismatch_in_a_pooled_gateway_is_read_before_any_chat_is_sent(network: Network) -> None:
    network.serve(A, swapped_gateway(), wait=False)
    wait_for_reason(network.clients["a.example"], MISMATCH_CODE)
    network.serve(B, Attached("vllm"))
    calls = Calls(network)
    assert sync_dispatcher((A, B), Clock()).call(calls.invoke, 30.0) == B
    assert calls.seen == [B] and network.chats["a.example"] == 0


@pytest.mark.parametrize("idempotent", [False, True])
def test_a_mismatch_on_a_backend_answer_follows_the_retry_class(
    network: Network, idempotent: bool
) -> None:
    wrong = wrong_answer_gateway()
    network.serve(A, wrong)
    other = Attached("vllm")
    network.serve(B, other)
    calls = Calls(network)
    dispatcher = sync_dispatcher((A, B), Clock(), idempotent=idempotent, max_endpoint_attempts=3)
    if idempotent:
        assert dispatcher.call(calls.invoke, 30.0) == B
        assert calls.seen == [A, B] and len(other.urls) == 1
    else:
        # The answer is a 502: the work may have run, so a call that is not idempotent stops.
        with pytest.raises(openai.APIStatusError) as caught:
            dispatcher.call(calls.invoke, 30.0)
        assert caught.value.status_code == 502 and code_of(caught.value) == MISMATCH_CODE
        assert calls.seen == [A] and other.urls == []
    (answer,) = calls.errors
    assert answer.status_code == 502 and code_of(answer) == MISMATCH_CODE
    assert "retry-after" not in answer.response.headers
    assert len(wrong.urls) == 1  # the endpoint that answered wrongly was used once


def test_an_idempotent_call_never_returns_to_the_endpoint_that_answered_wrongly(
    network: Network,
) -> None:
    wrong = wrong_answer_gateway()
    network.serve(A, wrong)
    calls = Calls(network)
    dispatcher = sync_dispatcher((A,), Clock(), idempotent=True, max_endpoint_attempts=4)
    with pytest.raises(openai.APIStatusError) as caught:
        dispatcher.call(calls.invoke, 30.0)
    assert caught.value.status_code == 502 and code_of(caught.value) == MISMATCH_CODE
    assert calls.seen == [A] and len(wrong.urls) == 1


def test_an_answer_refused_for_another_reason_is_still_retried_by_an_idempotent_call(
    network: Network,
) -> None:
    # The control for the previous test: 502 ``invalid_upstream_response`` is ambiguous but not a
    # mismatch, so the profile total alone bounds the idempotent re-sends on the lone endpoint.
    gateway = Attached("vllm", upstream=lambda _url, _body: (200, b"[1, 2]"))
    network.serve(A, gateway)
    calls = Calls(network)
    with pytest.raises(openai.APIStatusError) as caught:
        sync_dispatcher((A,), Clock(), idempotent=True, max_endpoint_attempts=3).call(
            calls.invoke, 30.0
        )
    assert code_of(caught.value) == "invalid_upstream_response"
    assert calls.seen == [A, A, A] and len(gateway.urls) == 3


@pytest.mark.asyncio
async def test_the_async_dispatcher_excludes_the_endpoint_the_same_way(network: Network) -> None:
    wrong = wrong_answer_gateway()
    network.serve(A, wrong)
    network.serve(B, Attached("vllm"))
    clock = Clock()
    settings = dispatch_block(
        readings="service_signals", policy="ordered", idempotent=True, max_endpoint_attempts=3
    )
    pool = build_sdk_pool((A, B), settings, vlm_identity_of, clock)
    dispatcher = AsyncSdkDispatcher(
        pool,
        ca_bundle=None,
        auth_headers=lambda: dict(AUTH),
        clock=clock,
        sleep=clock.asleep,
    )
    calls = Calls(network)
    try:
        assert await dispatcher.call(calls.ainvoke, 30.0) == B
    finally:
        await dispatcher.close()
    assert calls.seen == [A, B] and len(wrong.urls) == 1
    lone = AsyncSdkDispatcher(
        build_sdk_pool(
            (A,),
            dispatch_block(idempotent=True, max_endpoint_attempts=4),
            vlm_identity_of,
            clock,
        ),
        ca_bundle=None,
        auth_headers=lambda: dict(AUTH),
        clock=clock,
        sleep=clock.asleep,
    )
    again = Calls(network)
    with pytest.raises(openai.APIStatusError):
        await lone.call(again.ainvoke, 30.0)
    assert again.seen == [A]
    await asyncio.sleep(0)


# --- stopped_resident (exit 5): a closed, still-loaded refusal, never a release ---------------


def drained_resident_gateway(network: Network, url: str) -> Attached:
    drain = DrainController(deadline_seconds=0)
    gateway = Attached("vllm", drain=drain)
    client = network.serve(url, gateway)
    assert client.post("/v1/drain", headers=AUTH).status_code == 202
    deadline = time.monotonic() + 10
    while not drain.finished and time.monotonic() < deadline:
        time.sleep(0.01)
    assert drain.state == "stopped_resident"
    return gateway


def test_a_stopped_resident_gateway_reads_closed_and_loaded_and_is_never_sent_to(
    network: Network,
) -> None:
    drained = drained_resident_gateway(network, A)
    network.serve(B, Attached("vllm"))
    calls = Calls(network)
    assert sync_dispatcher((A, B), Clock()).call(calls.invoke, 30.0) == B
    assert calls.seen == [B] and network.chats["a.example"] == 0 and drained.urls == []
    (reading_url, kind, status, body) = next(p for p in network.probed if p[:2] == (A, "ready"))
    assert (reading_url, kind, status) == (A, "ready", 503)
    reading = parse_ready_reading(status, body)
    # The client's own reading: not ready, closed, and the operator's model still resident. The
    # dispatch has no release notion, so nothing it holds can be taken for a release.
    assert reading is not None and reading.ready is False
    assert reading.capacity.state == "closed" and reading.capacity.loaded is True
    assert reading.capacity.accepting is False


def test_a_lone_stopped_resident_gateway_is_a_refusal_not_a_release(network: Network) -> None:
    drained_resident_gateway(network, A)
    calls = Calls(network)
    with pytest.raises(openai.APIStatusError) as caught:
        sync_dispatcher((A,), Clock(), max_endpoint_attempts=2).call(calls.invoke, 60.0)
    assert caught.value.status_code == 503 and code_of(caught.value) == "service_draining"
    assert caught.value.response.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
    assert calls.seen == [A, A] and network.backend_chats(A) == 0
