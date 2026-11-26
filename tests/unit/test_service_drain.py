"""S2: the graceful drain of a service listener (decisions 371, 373; scaling note section 6).

Requirements R-254 and R-255. Labelled in-memory sources and handlers stand in for a service;
the per-service wiring tests sit beside each service's own signal tests. The listener tests run
the real uvicorn ``DrainingServer`` on a loopback port; the subprocess tests send a real
SIGTERM (Linux) or CTRL_BREAK (Windows) to ``tests/support/drain_child.py``.
"""

from __future__ import annotations

import asyncio
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from unittest import mock

import httpx
import pytest
import uvicorn
import yaml
from fastapi import FastAPI
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError
from uvicorn.config import STARTUP_FAILURE

from image_correction import service_drain
from image_correction.config import ConfigurationError, RuntimeSettings, load_runtime_settings
from image_correction.service_boundary import InboundKeyMiddleware
from image_correction.service_drain import (
    DRAIN_CANCELLED_CODE,
    DRAIN_CLOSE_FAILED,
    DRAIN_FAILED_EXIT_STATUS,
    DRAIN_PROOF_MISSING,
    DRAIN_STOPPED_RESIDENT_EXIT_STATUS,
    DRAINING_CODE,
    DrainController,
    DrainError,
    DrainHooks,
    DrainingServer,
    counters_released,
    counters_stopped_resident,
    drain_trigger_for_signal,
    draining_runner,
    serve_listener,
)
from image_correction.service_signal_front import (
    DrainGate,
    SignalContext,
    SignalCounters,
    SignalPolicy,
    close_service,
    is_signal_request,
    with_signal_front,
)
from image_correction.service_signals import Replication
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
CHILD = ROOT / "tests" / "support" / "drain_child.py"
KEY = b"Bearer TEST_ONLY_drain_key"
HEADERS = {"Authorization": KEY.decode()}
RETRY_AFTER_SECONDS = 7
# Test-only bound on every wait; a hang fails the test instead of the run.
WAIT_SECONDS = 20.0


class Source:
    """Mutable labelled double of a service's counters."""

    def __init__(self) -> None:
        self.active = 0
        self.closed = False
        self.fail = False
        # A resident member: the model stays loaded and release proof ``none`` is declared.
        self.resident_model = False
        self.fault: str | None = None
        self.stranded = False
        self.busy_slots = 0

    def counters(self) -> SignalCounters:
        if self.fail:
            raise RuntimeError("source unreadable")
        return SignalCounters(
            state="closed" if self.closed else "serving",
            requests_limit=4,
            requests_active=self.active,
            queue_limit=0,
            queue_depth=0,
            slots_total=1,
            slots_busy=self.busy_slots,
            loaded=self.resident_model or not self.closed,
            release_proof_none=self.resident_model,
            fault_code=self.fault,
            stranded=self.stranded,
            unit="requests",
        )


class Service:
    """A labelled service: ``/work`` waits on ``gate``, ``/read`` answers at once."""

    def __init__(
        self,
        drain: DrainController | None,
        *,
        close_error: BaseException | None = None,
        proof: Callable[[], bool] | None = None,
        reads: bool = False,
        shape: Any = "object",
        authorized: Callable[[Any], bool] | None = None,
        admitted: Callable[[Any], bool] | None = None,
        resident: bool = False,
        counters_resident: bool | None = None,
    ) -> None:
        self.source = Source()
        # ``resident`` is the hook, ``counters_resident`` the counters' release proof ``none``
        # (they differ only in the tests that prove neither alone reaches ``stopped_resident``).
        self.source.resident_model = resident if counters_resident is None else counters_resident
        self.drain = drain
        self.gate = asyncio.Event()
        self.entered = asyncio.Event()
        self.events: list[str] = []
        self.close_error = close_error
        self.close_hold: asyncio.Event | None = None
        self.state_at_close: str | None = None
        context = SignalContext(
            SignalPolicy(RETRY_AFTER_SECONDS, False, False), Replication(True, ()), drain
        )
        self.front = context.front("drain-test", self.source)
        self.hooks = DrainHooks(
            close=self.close,
            release_proof=proof,
            resident=resident,
            reads_admitted=reads,
            admitted_while_draining=admitted,
            error_shape=shape,
            authorized=authorized,
        )
        front = self.front

        @asynccontextmanager
        async def lifespan(_: FastAPI) -> AsyncIterator[None]:
            try:
                yield
            finally:
                self.events.append("lifespan_shutdown")
                await close_service(front, self.close)

        app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
        with_signal_front(app, front, drain=self.hooks)

        @app.post("/work")
        async def work() -> dict[str, bool]:
            self.entered.set()
            try:
                await self.gate.wait()
            except asyncio.CancelledError:
                self.events.append("work_cancelled")
                raise
            self.events.append("work_done")
            return {"worked": True}

        @app.get("/read")
        async def read() -> dict[str, bool]:
            return {"read": True}

        @app.post("/stop")
        async def stop() -> dict[str, bool]:
            self.events.append("stop")
            return {"stopped": True}

        self.app = app

    async def close(self) -> None:
        self.events.append("close")
        self.state_at_close = None if self.drain is None else self.drain.state
        if self.close_hold is not None:
            await self.close_hold.wait()
        if self.close_error is not None:
            raise self.close_error
        self.source.closed = True

    def keyed(self) -> Any:
        return InboundKeyMiddleware(
            self.app, expected_authorization=KEY, public_paths=self.front.policy.public_paths
        )


def _client(app: Any, base_url: str = "http://drain") -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base_url)


async def _until(predicate: Callable[[], bool]) -> None:
    async def poll() -> None:
        while not predicate():
            await asyncio.sleep(0.005)

    await asyncio.wait_for(poll(), WAIT_SECONDS)


# --- controller --------------------------------------------------------------------------


@pytest.mark.parametrize("deadline", [True, -1, 1.5, "5", None])
def test_the_controller_refuses_an_invalid_deadline(deadline: object) -> None:
    with pytest.raises(DrainError):
        DrainController(deadline_seconds=deadline)  # type: ignore[arg-type]


def test_a_controller_serves_exactly_one_service() -> None:
    drain = DrainController(deadline_seconds=1)
    Service(drain)
    with pytest.raises(DrainError, match="exactly one service"):
        Service(drain)


def test_a_served_front_without_hooks_is_refused() -> None:
    context = SignalContext(
        SignalPolicy(1, False, False), Replication(True, ()), DrainController(deadline_seconds=1)
    )
    with pytest.raises(DrainError, match="drain hooks"):
        with_signal_front(FastAPI(), context.front("t", Source()), drain=None)


def test_a_request_refuses_at_once_and_a_second_one_only_expedites() -> None:
    drain = DrainController(deadline_seconds=30)
    assert drain.state == "serving" and not drain.refusing
    drain.request("sigterm")
    assert drain.state == "draining" and drain.refusing and drain.trigger == "sigterm"
    drain.request("http")
    # A repeated HTTP drain is idempotent; a second operator signal expedites.
    assert drain.trigger == "sigterm" and not drain._expedited
    drain.request("sigint")
    assert drain.trigger == "sigterm" and drain._expedited


@pytest.mark.parametrize(
    ("order", "expedited"),
    [
        (("http", "sigterm"), False),
        (("http", "sigbreak"), False),
        (("http", "http", "sigint"), False),
        (("http", "sigterm", "sigterm"), True),
        (("http", "sigterm", "http"), False),
        (("server", "sigterm"), False),
        (("server", "sigterm", "sigint"), True),
        (("sigterm", "http"), False),
        (("sigterm", "sigterm"), True),
        (("sigint", "http", "sigbreak"), True),
    ],
)
def test_only_an_operator_signal_after_an_earlier_one_expedites(
    order: tuple[str, ...], expedited: bool
) -> None:
    """The pre-stop hook (``POST /v1/drain``) then the orchestrator's signal keeps the deadline."""
    clock = [5.0]
    drain = DrainController(deadline_seconds=30, clock=lambda: clock[0])
    for index, trigger in enumerate(order):
        clock[0] += index
        drain.request(trigger)  # type: ignore[arg-type]
    assert drain.trigger == order[0] and drain._requested_at == 5.0
    assert drain._expedited is expedited


@pytest.mark.asyncio
async def test_a_signal_after_an_http_drain_waits_for_the_running_request() -> None:
    drain = DrainController(deadline_seconds=30)
    service = Service(drain)
    async with _client(service.app) as client:
        held = asyncio.create_task(client.post("/work"))
        await asyncio.wait_for(service.entered.wait(), WAIT_SECONDS)
        drain.request("http")
        drain.ensure_running()
        drain.request("sigterm")
        await asyncio.sleep(0.2)
        # The orchestrator's SIGTERM after the hook neither cancels nor closes early.
        assert not held.done() and service.events == [] and drain.state == "draining"
        service.gate.set()
        assert (await asyncio.wait_for(held, WAIT_SECONDS)).status_code == 200
    await _until(lambda: drain.finished)
    assert service.events == ["work_done", "close"] and drain.state == "closed"


@pytest.mark.parametrize(
    ("sig_name", "trigger"),
    [("SIGTERM", "sigterm"), ("SIGINT", "sigint"), ("SIGBREAK", "sigbreak")],
)
def test_each_handled_signal_names_its_trigger(sig_name: str, trigger: str) -> None:
    sig = getattr(signal, sig_name, None)
    if sig is None:
        pytest.skip(f"{sig_name} does not exist on {sys.platform}")
    assert drain_trigger_for_signal(sig) == trigger


@pytest.mark.asyncio
async def test_an_idle_drain_closes_and_proves_the_release() -> None:
    drain = DrainController(deadline_seconds=30)
    service = Service(drain)
    drain.request("http")
    drain.ensure_running()
    await _until(lambda: drain.finished)
    assert drain.state == "closed" and drain.failure_code is None
    assert service.events == ["close"]


@pytest.mark.parametrize(
    ("close_error", "proof", "code"),
    [
        (None, lambda: False, DRAIN_PROOF_MISSING),
        (None, lambda: 1, DRAIN_PROOF_MISSING),
        (RuntimeError("labelled close failure"), None, DRAIN_CLOSE_FAILED),
        (TimeoutError(), None, DRAIN_CLOSE_FAILED),
    ],
)
@pytest.mark.asyncio
async def test_a_failed_close_or_missing_proof_is_failed_never_closed(
    close_error: BaseException | None, proof: Callable[[], Any] | None, code: str
) -> None:
    drain = DrainController(deadline_seconds=30)
    service = Service(drain, close_error=close_error, proof=proof)
    drain.request("sigterm")
    drain.ensure_running()
    await _until(lambda: drain.finished)
    assert drain.state == "failed" and drain.failure_code == code
    # The failure is visible: liveness fails with the code, readiness stays 503.
    assert service.front.health_failure() == code
    assert service.front.ready_response()[0] == 503


@pytest.mark.asyncio
async def test_an_unreadable_source_never_proves_a_release() -> None:
    drain = DrainController(deadline_seconds=0)
    service = Service(drain)
    service.source.fail = True
    drain.request("sigterm")
    drain.ensure_running()
    await _until(lambda: drain.finished)
    assert drain.state == "failed" and drain.failure_code == DRAIN_PROOF_MISSING


# --- the third outcome: a clean stop that proves no release (S5 fix round 1) ---------------


async def _drain_to_the_end(drain: DrainController) -> None:
    drain.request("sigterm")
    drain.ensure_running()
    await _until(lambda: drain.finished)


@pytest.mark.asyncio
async def test_a_clean_resident_stop_is_stopped_resident_not_closed_and_not_failed() -> None:
    drain = DrainController(deadline_seconds=0)
    service = Service(drain, resident=True)
    await _drain_to_the_end(drain)
    assert drain.state == "stopped_resident" and drain.failure_code is None
    assert service.events == ["close"] and drain.refusing and drain.finished
    # Every reader sees "stopped, not released": liveness and readiness fail like a closed
    # service, the proof never holds, and the outcome is not a release for any consumer.
    assert service.front.health_failure() == "closed"
    status, body = service.front.ready_response()
    assert status == 503 and body["reason"] == "service_closed"
    counters = service.front.counters()
    assert counters.state == "closed" and counters.loaded and counters.release_proof_none
    assert counters_released(counters) is False
    assert drain.state not in {"closed", "failed"}


@pytest.mark.parametrize(
    ("resident", "counters_resident", "change", "state", "code"),
    [
        # A managed service whose counters claim ``none`` cannot reach it: it is refused.
        (False, True, {}, "failed", DRAIN_PROOF_MISSING),
        # The hook alone grants nothing: counters that prove a release are still ``closed``,
        # counters that do not (still loaded) fail.
        (True, False, {}, "closed", None),
        (True, False, {"resident_model": False, "busy_slots": 1}, "failed", DRAIN_PROOF_MISSING),
        # A resident stop with a fault, a stranded resource, a busy slot or an unreadable source.
        (True, True, {"fault": "gpu_lease_stranded"}, "failed", DRAIN_PROOF_MISSING),
        (True, True, {"stranded": True}, "failed", DRAIN_PROOF_MISSING),
        (True, True, {"busy_slots": 1}, "failed", DRAIN_PROOF_MISSING),
        (True, True, {"fail": True}, "failed", DRAIN_PROOF_MISSING),
    ],
)
@pytest.mark.asyncio
async def test_only_a_resident_hook_with_none_counters_and_no_work_left_stops_resident(
    resident: bool, counters_resident: bool, change: dict[str, Any], state: str, code: str | None
) -> None:
    drain = DrainController(deadline_seconds=0)
    service = Service(drain, resident=resident, counters_resident=counters_resident)
    for key, value in change.items():
        setattr(service.source, key, value)
    await _drain_to_the_end(drain)
    assert drain.state == state and drain.failure_code == code


@pytest.mark.asyncio
async def test_a_failed_close_of_a_resident_service_is_failed_never_stopped_resident() -> None:
    drain = DrainController(deadline_seconds=0)
    Service(drain, resident=True, close_error=RuntimeError("labelled close failure"))
    await _drain_to_the_end(drain)
    assert drain.state == "failed" and drain.failure_code == DRAIN_CLOSE_FAILED


def test_a_resident_service_supplies_no_release_proof() -> None:
    drain = DrainController(deadline_seconds=1)
    source = Source()

    async def close() -> None:
        return None

    with pytest.raises(DrainError, match="no release proof"):
        drain.bind(DrainHooks(close=close, release_proof=lambda: True, resident=True), source)


def _counters(**changes: Any) -> SignalCounters:
    values: dict[str, Any] = {
        "state": "closed",
        "requests_limit": 4,
        "requests_active": 0,
        "queue_limit": 0,
        "queue_depth": 0,
        "slots_total": 1,
        "slots_busy": 0,
        "loaded": True,
        "release_proof_none": True,
        "unit": "requests",
    }
    values.update(changes)
    return SignalCounters(**values)


def test_release_proof_none_can_never_be_a_release_and_only_a_clean_stop_is_resident() -> None:
    clean = _counters()
    assert counters_stopped_resident(clean) and not counters_released(clean)
    # Even a service that unloaded everything but declares ``none`` proves no release.
    assert not counters_released(_counters(loaded=False))
    assert counters_released(_counters(loaded=False, release_proof_none=False))
    for change in (
        {"release_proof_none": False},
        {"state": "serving"},
        {"state": "failed"},
        {"fault_code": "x"},
        {"stranded": True},
        {"slots_busy": 1},
    ):
        assert not counters_stopped_resident(_counters(**change)), change


def test_the_exit_statuses_are_distinct_and_the_resident_stop_is_not_a_release() -> None:
    statuses = {0, STARTUP_FAILURE, DRAIN_FAILED_EXIT_STATUS, DRAIN_STOPPED_RESIDENT_EXIT_STATUS}
    assert len(statuses) == 4 and DRAIN_STOPPED_RESIDENT_EXIT_STATUS == 5


@pytest.mark.asyncio
async def test_the_deadline_cancels_the_stuck_request_then_closes_then_proves() -> None:
    clock = [0.0]
    drain = DrainController(deadline_seconds=30, clock=lambda: clock[0])
    service = Service(drain)
    async with _client(service.app) as client:
        stuck = asyncio.create_task(client.post("/work"))
        await asyncio.wait_for(service.entered.wait(), WAIT_SECONDS)
        drain.request("sigterm")
        drain.ensure_running()
        await asyncio.sleep(0.2)
        # Before the deadline the request is waited for, not cancelled.
        assert not stuck.done() and drain.state == "draining" and drain.in_flight == 1
        clock[0] = 30.0
        response = await asyncio.wait_for(stuck, WAIT_SECONDS)
    await _until(lambda: drain.finished)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == DRAIN_CANCELLED_CODE
    assert response.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
    assert service.events == ["work_cancelled", "close"]
    assert drain.state == "closed" and drain.in_flight == 0


@pytest.mark.asyncio
async def test_the_state_is_closing_from_the_deadline_cancel_until_the_close_hook_runs() -> None:
    # S2 review N2: the drain must stop admitting reads and stop requests the moment it cancels
    # the stuck work, not one loop tick later when the close hook begins.
    clock = [0.0]
    drain = DrainController(deadline_seconds=30, clock=lambda: clock[0])
    service = Service(drain, reads=True)
    seen: dict[str, str] = {}

    @service.app.post("/probe")
    async def probe() -> dict[str, bool]:
        service.entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            seen["at_cancel"] = drain.state
            raise
        return {"never": True}

    async with _client(service.app) as client:
        stuck = asyncio.create_task(client.post("/probe"))
        await asyncio.wait_for(service.entered.wait(), WAIT_SECONDS)
        drain.request("sigterm")
        drain.ensure_running()
        await asyncio.sleep(0.2)
        assert drain.state == "draining"
        clock[0] = 30.0
        await asyncio.wait_for(stuck, WAIT_SECONDS)
    await _until(lambda: drain.finished)
    assert seen == {"at_cancel": "closing"}
    assert service.state_at_close == "closing"
    assert drain.state == "closed"


@pytest.mark.asyncio
async def test_an_in_flight_request_finishes_before_the_close() -> None:
    drain = DrainController(deadline_seconds=30)
    service = Service(drain)
    async with _client(service.app) as client:
        held = asyncio.create_task(client.post("/work"))
        await asyncio.wait_for(service.entered.wait(), WAIT_SECONDS)
        drain.request("http")
        drain.ensure_running()
        await asyncio.sleep(0.2)
        assert service.events == []
        service.gate.set()
        response = await asyncio.wait_for(held, WAIT_SECONDS)
    await _until(lambda: drain.finished)
    assert response.status_code == 200
    assert service.events == ["work_done", "close"] and drain.state == "closed"


@pytest.mark.asyncio
async def test_drain_time_reads_are_served_but_never_hold_the_drain_open() -> None:
    drain = DrainController(deadline_seconds=30)
    service = Service(drain, reads=True)
    reading = asyncio.Event()

    @service.app.get("/slow-read")
    async def slow_read() -> dict[str, bool]:
        reading.set()
        await asyncio.Event().wait()
        return {"read": False}

    async with _client(service.app) as client:
        held = asyncio.create_task(client.post("/work"))
        await asyncio.wait_for(service.entered.wait(), WAIT_SECONDS)
        drain.request("http")
        assert (await client.get("/read")).status_code == 200
        refused = await client.post("/work")
        assert refused.status_code == 503
        assert refused.json()["error"]["code"] == DRAINING_CODE
        slow = asyncio.create_task(client.get("/slow-read"))
        await asyncio.wait_for(reading.wait(), WAIT_SECONDS)
        drain.ensure_running()
        service.gate.set()
        # The work ends; the open read does not keep the drain from closing.
        assert (await asyncio.wait_for(held, WAIT_SECONDS)).status_code == 200
        cancelled = await asyncio.wait_for(slow, WAIT_SECONDS)
        await _until(lambda: drain.finished)
        assert cancelled.status_code == 503
        assert cancelled.json()["error"]["code"] == DRAIN_CANCELLED_CODE
        assert drain.state == "closed"
        # Once the close began, reads are refused too: a closed store cannot answer them.
        late = await client.get("/read")
        assert late.status_code == 503 and late.json()["error"]["code"] == DRAINING_CODE


def _stops(scope: Any) -> bool:
    return scope.get("method") == "POST" and scope.get("path") == "/stop"


@pytest.mark.asyncio
async def test_a_work_stopping_request_is_admitted_only_while_draining() -> None:
    """F2: admission by effect. ``/stop`` and ``/work`` are both POST; only the first is named."""
    drain = DrainController(deadline_seconds=30)
    service = Service(drain, admitted=_stops)
    service.close_hold = asyncio.Event()
    async with _client(service.app) as client:
        assert (await client.post("/stop")).status_code == 200
        held = asyncio.create_task(client.post("/work"))
        await asyncio.wait_for(service.entered.wait(), WAIT_SECONDS)
        drain.request("http")
        drain.ensure_running()
        stop = await client.post("/stop")
        assert stop.status_code == 200 and stop.json() == {"stopped": True}
        # A sibling of the same method, and a read (reads were not declared), stay refused.
        for refused in (await client.post("/work"), await client.get("/read")):
            assert refused.status_code == 503
            assert refused.json()["error"]["code"] == DRAINING_CODE
            assert refused.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
        service.gate.set()
        assert (await asyncio.wait_for(held, WAIT_SECONDS)).status_code == 200
        await _until(lambda: "close" in service.events)
        # Once the close began the stop request is refused like any other request.
        assert drain.state == "closing"
        late = await client.post("/stop")
        assert late.status_code == 503 and late.json()["error"]["code"] == DRAINING_CODE
        service.close_hold.set()
        await _until(lambda: drain.finished)
    assert service.events.count("stop") == 2 and drain.state == "closed"


@pytest.mark.asyncio
async def test_a_stop_request_is_waited_for_by_the_drain_not_cancelled_early() -> None:
    drain = DrainController(deadline_seconds=30)
    service = Service(drain, admitted=lambda scope: scope.get("path") == "/stop-slow")
    holding = asyncio.Event()
    release = asyncio.Event()

    @service.app.post("/stop-slow")
    async def stop_slow() -> dict[str, bool]:
        holding.set()
        await release.wait()
        service.events.append("stop_done")
        return {"stopped": True}

    async with _client(service.app) as client:
        work = asyncio.create_task(client.post("/work"))
        await asyncio.wait_for(service.entered.wait(), WAIT_SECONDS)
        drain.request("http")
        drain.ensure_running()
        slow = asyncio.create_task(client.post("/stop-slow"))
        await asyncio.wait_for(holding.wait(), WAIT_SECONDS)
        service.gate.set()
        assert (await asyncio.wait_for(work, WAIT_SECONDS)).status_code == 200
        await asyncio.sleep(0.2)
        # Unlike a read, a stop request holds the drain open until it finishes.
        assert drain.in_flight == 1 and not drain.finished
        assert service.events == ["work_done"]
        release.set()
        assert (await asyncio.wait_for(slow, WAIT_SECONDS)).status_code == 200
    await _until(lambda: drain.finished)
    assert service.events == ["work_done", "stop_done", "close"] and drain.state == "closed"


@pytest.mark.parametrize("admits", [lambda scope: 1, lambda scope: "yes", lambda scope: None])
@pytest.mark.asyncio
async def test_an_allowlist_that_does_not_say_true_admits_nothing(
    admits: Callable[[Any], Any],
) -> None:
    drain = DrainController(deadline_seconds=30)
    service = Service(drain, admitted=admits)
    drain.request("sigterm")
    async with _client(service.app) as client:
        refused = await client.post("/stop")
    assert refused.status_code == 503 and refused.json()["error"]["code"] == DRAINING_CODE
    assert "stop" not in service.events


@pytest.mark.asyncio
async def test_an_allowlist_that_raises_admits_nothing() -> None:
    def broken(scope: Any) -> bool:
        raise RuntimeError("labelled allowlist failure")

    drain = DrainController(deadline_seconds=30)
    service = Service(drain, admitted=broken)
    drain.request("sigterm")
    async with _client(service.app) as client:
        refused = await client.post("/stop")
    assert refused.status_code == 503 and refused.json()["error"]["code"] == DRAINING_CODE
    assert "stop" not in service.events


@pytest.mark.asyncio
async def test_a_cancel_after_the_response_started_is_not_answered_twice() -> None:
    """F4: the gate answers 503 ``drain_cancelled`` only while no response has started."""
    drain = DrainController(deadline_seconds=0)
    source = Source()
    closed = asyncio.Event()

    async def close() -> None:
        source.closed = True
        closed.set()

    hooks = DrainHooks(close=close, release_proof=lambda: True)
    drain.bind(hooks, source)
    sent: list[dict[str, Any]] = []
    started = asyncio.Event()

    async def streaming(scope: Any, receive: Any, send: Any) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        started.set()
        await asyncio.Event().wait()

    async def receive() -> dict[str, Any]:
        raise AssertionError("the request body is never read")

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    gate = DrainGate(streaming, drain=drain, hooks=hooks)
    request = asyncio.create_task(
        gate({"type": "http", "method": "GET", "path": "/s"}, receive, send)
    )
    await asyncio.wait_for(started.wait(), WAIT_SECONDS)
    assert drain.in_flight == 1
    drain.request("sigterm")
    drain.ensure_running()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(request, WAIT_SECONDS)
    await _until(lambda: drain.finished)
    assert [message["type"] for message in sent] == ["http.response.start"]
    assert drain.in_flight == 0 and drain.state == "closed"


@pytest.mark.asyncio
async def test_the_close_runs_once_when_the_lifespan_also_closes() -> None:
    drain = DrainController(deadline_seconds=30)
    service = Service(drain)
    async with service.app.router.lifespan_context(service.app):
        drain.request("sigterm")
        drain.ensure_running()
        await _until(lambda: drain.finished)
    assert service.events == ["close", "lifespan_shutdown"]
    assert drain.state == "closed"


@pytest.mark.asyncio
async def test_a_lifespan_close_before_a_drain_keeps_its_outcome() -> None:
    drain = DrainController(deadline_seconds=30)
    service = Service(drain)
    async with service.app.router.lifespan_context(service.app):
        pass
    assert drain.state == "closed"
    drain.request("sigterm")
    drain.ensure_running()
    await _until(lambda: drain.finished)
    assert drain.state == "closed" and service.events == ["lifespan_shutdown", "close"]


# --- the front and the gate ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_post_drain_is_keyed_idempotent_and_outside_every_cap() -> None:
    drain = DrainController(deadline_seconds=30)
    service = Service(drain)
    assert is_signal_request({"method": "POST", "path": "/v1/drain"})
    assert not is_signal_request({"method": "POST", "path": "/v1/drain/"})
    assert not is_signal_request({"method": "GET", "path": "/v1/drain"})
    async with _client(service.keyed()) as client:
        held = asyncio.create_task(client.post("/work", headers=HEADERS))
        await asyncio.wait_for(service.entered.wait(), WAIT_SECONDS)
        for headers in ({}, {"Authorization": "Bearer wrong"}):
            assert (await client.post("/v1/drain", headers=headers)).status_code == 401
        assert drain.state == "serving"
        first = await client.post("/v1/drain", headers=HEADERS)
        second = await client.post("/v1/drain", headers=HEADERS)
        assert first.status_code == second.status_code == 202
        assert first.json() == {"state": "draining", "deadline_seconds": 30}
        assert drain.trigger == "http"
        # The drain request is a signal request: it was never counted as in-flight work.
        assert drain.in_flight == 1
        ready = await client.get("/ready", headers=HEADERS)
        assert ready.status_code == 503 and ready.json()["reason"] == DRAINING_CODE
        assert ready.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
        refused = await client.post("/work", headers=HEADERS)
        assert refused.status_code == 503
        assert refused.json() == {
            "error": {"code": DRAINING_CODE, "message": "The service is draining."}
        }
        assert refused.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
        # Draining is not a liveness failure: a restart would not help.
        assert service.front.health_failure() is None
        service.gate.set()
        assert (await asyncio.wait_for(held, WAIT_SECONDS)).status_code == 200
        await _until(lambda: drain.finished)
    assert drain.state == "closed"


@pytest.mark.asyncio
async def test_correction_shaped_refusals_use_the_string_error() -> None:
    drain = DrainController(deadline_seconds=30)
    service = Service(drain, shape="string")
    drain.request("sigterm")
    async with _client(service.app) as client:
        refused = await client.post("/work")
    assert refused.status_code == 503 and refused.json() == {"error": DRAINING_CODE}
    assert refused.headers["retry-after"] == str(RETRY_AFTER_SECONDS)


@pytest.mark.asyncio
async def test_an_unauthorized_request_learns_nothing_about_the_drain() -> None:
    """SAM 3 and the editor check their key in the handler; the gate passes others to it."""
    drain = DrainController(deadline_seconds=30)
    service = Service(drain, authorized=lambda scope: dict(scope["headers"]).get(b"x-key") == b"k")
    drain.request("sigterm")
    async with _client(service.app) as client:
        keyed = await client.post("/work", headers={"x-key": "k"})
        unkeyed = await client.get("/read")
    assert keyed.status_code == 503 and keyed.json()["error"]["code"] == DRAINING_CODE
    # Without the key the request reached its handler, which answered as it always does.
    assert unkeyed.status_code == 200


# --- event orders (Hypothesis) ------------------------------------------------------------

EVENTS = st.lists(st.sampled_from(["end", "signal", "http", "deadline"]), max_size=6)


async def _scenario(events: list[str], close_ok: bool, proof_ok: bool, first: str) -> None:
    clock = [0.0]
    closes: list[str] = []
    drain = DrainController(deadline_seconds=10, clock=lambda: clock[0])
    source = Source()

    async def close() -> None:
        closes.append("close")
        if not close_ok:
            raise RuntimeError("labelled close failure")
        source.closed = True

    drain.bind(DrainHooks(close=close, release_proof=lambda: proof_ok), source)
    ended = asyncio.Event()
    outcome: list[str] = []

    async def request() -> None:
        try:
            await ended.wait()
            outcome.append("completed")
        except asyncio.CancelledError:
            outcome.append("cancelled")

    task = asyncio.create_task(request())
    drain.admit(task)
    task.add_done_callback(drain.release)
    await asyncio.sleep(0)
    drain.request(first)  # type: ignore[arg-type]
    drain.ensure_running()
    expected = None
    # Only an operator signal after an earlier operator signal expedites; the HTTP hook never
    # counts as the earlier one (F1).
    signalled = first != "http"
    for event in events:
        if event == "end":
            ended.set()
            expected = expected or "completed"
        elif event == "deadline":
            clock[0] += 10.0
            expected = expected or "cancelled"
        elif event == "signal":
            drain.request("sigint")
            if signalled:
                expected = expected or "cancelled"
            signalled = True
        else:
            # A repeated HTTP drain decides nothing.
            drain.request("http")
        for _ in range(4):
            await asyncio.sleep(0)
    clock[0] += 10.0
    await asyncio.wait_for(_until(lambda: drain.finished), WAIT_SECONDS)
    # Oracle: the first deciding event decides the request; nothing skips the one close; the
    # outcome is ``closed`` exactly when the close returned and the proof held.
    assert outcome == [expected or "cancelled"]
    assert closes == ["close"]
    if close_ok and proof_ok:
        assert drain.state == "closed" and drain.failure_code is None
    else:
        assert drain.state == "failed"
        assert drain.failure_code == (DRAIN_PROOF_MISSING if close_ok else DRAIN_CLOSE_FAILED)
    assert drain.state != "serving" and drain.refusing


@given(
    events=EVENTS,
    close_ok=st.booleans(),
    proof_ok=st.booleans(),
    first=st.sampled_from(["sigterm", "http"]),
)
def test_every_event_order_ends_in_one_close_and_a_truthful_state(
    events: list[str], close_ok: bool, proof_ok: bool, first: str
) -> None:
    with mock.patch.object(service_drain, "_POLL_SECONDS", 0):
        asyncio.run(_scenario(events, close_ok, proof_ok, first))


# --- the real uvicorn listener ------------------------------------------------------------


def test_installed_uvicorn_keeps_the_hooks_the_drain_relies_on() -> None:
    """D1-D6: a uvicorn upgrade that moves these must fail here, not in production."""
    from uvicorn.server import HANDLED_SIGNALS

    assert uvicorn.__version__ == "0.52.4"
    expected = {signal.SIGINT, signal.SIGTERM}
    if sys.platform == "win32":
        expected.add(signal.SIGBREAK)
    assert set(HANDLED_SIGNALS) == expected
    server = uvicorn.Server(uvicorn.Config(FastAPI()))
    assert (server.should_exit, server.force_exit, server._captured_signals) == (False, False, [])
    for name in ("handle_exit", "on_tick", "main_loop", "shutdown", "capture_signals"):
        assert callable(getattr(uvicorn.Server, name)), name
    assert DrainingServer.handle_exit is not uvicorn.Server.handle_exit
    assert DrainingServer.on_tick is not uvicorn.Server.on_tick


async def _listen(
    service: Service, drain: DrainController
) -> tuple[DrainingServer, asyncio.Task[None], str]:
    config = uvicorn.Config(
        service.keyed(), host="127.0.0.1", port=0, log_level="warning", lifespan="on"
    )
    server = DrainingServer(config, drain)
    task = asyncio.create_task(server.serve())
    await _until(lambda: server.started or task.done())
    assert server.started
    port = server.servers[0].sockets[0].getsockname()[1]
    return server, task, f"http://127.0.0.1:{port}"


@pytest.mark.asyncio
async def test_sigterm_keeps_the_listener_open_while_ready_answers_draining() -> None:
    drain = DrainController(deadline_seconds=30)
    service = Service(drain)
    server, task, base = await _listen(service, drain)
    try:
        async with httpx.AsyncClient(base_url=base, timeout=WAIT_SECONDS) as held_client:
            held = asyncio.create_task(held_client.post("/work", headers=HEADERS))
            await asyncio.wait_for(service.entered.wait(), WAIT_SECONDS)
            server.handle_exit(signal.SIGTERM, None)
            await asyncio.sleep(0.3)
            # A new TCP connection still reaches the listener and reads the drain.
            async with httpx.AsyncClient(base_url=base, timeout=WAIT_SECONDS) as fresh:
                ready = await fresh.get("/ready", headers=HEADERS)
                refused = await fresh.post("/work", headers=HEADERS)
            assert ready.status_code == 503 and ready.json()["reason"] == DRAINING_CODE
            assert refused.status_code == 503
            assert refused.json()["error"]["code"] == DRAINING_CODE
            assert refused.headers["retry-after"] == str(RETRY_AFTER_SECONDS)
            assert service.front.health_failure() is None
            assert not server.should_exit and not server.force_exit
            service.gate.set()
            assert (await asyncio.wait_for(held, WAIT_SECONDS)).status_code == 200
        await asyncio.wait_for(task, WAIT_SECONDS)
    finally:
        service.gate.set()
        if not task.done():
            server.force_exit = server.should_exit = True
            await asyncio.wait_for(task, WAIT_SECONDS)
    assert drain.state == "closed"
    assert service.events == ["work_done", "close", "lifespan_shutdown"]
    # The signal is not re-raised after the drain: the exit status is the drain's outcome.
    assert server._captured_signals == []


@pytest.mark.asyncio
async def test_a_second_ctrl_c_expedites_but_never_skips_the_close() -> None:
    """D4: stock uvicorn sets ``force_exit`` on a second SIGINT and skips the lifespan close."""
    drain = DrainController(deadline_seconds=3_600)
    service = Service(drain)
    server, task, base = await _listen(service, drain)
    try:
        async with httpx.AsyncClient(base_url=base, timeout=WAIT_SECONDS) as client:
            held = asyncio.create_task(client.post("/work", headers=HEADERS))
            await asyncio.wait_for(service.entered.wait(), WAIT_SECONDS)
            server.handle_exit(signal.SIGINT, None)
            await asyncio.sleep(0.3)
            server.handle_exit(signal.SIGINT, None)
            response = await asyncio.wait_for(held, WAIT_SECONDS)
        await asyncio.wait_for(task, WAIT_SECONDS)
    finally:
        service.gate.set()
        if not task.done():
            server.force_exit = server.should_exit = True
            await asyncio.wait_for(task, WAIT_SECONDS)
    assert not server.force_exit
    assert response.status_code == 503
    assert response.json()["error"]["code"] == DRAIN_CANCELLED_CODE
    assert service.events == ["work_cancelled", "close", "lifespan_shutdown"]
    assert drain.state == "closed"


def _serve_in_thread(service: Service, drain: DrainController) -> list[BaseException | None]:
    outcome: list[BaseException | None] = []

    def run() -> None:
        try:
            serve_listener(service.app, drain=drain, host="127.0.0.1", port=0, log_level="warning")
            outcome.append(None)
        except BaseException as error:  # the test reads the exit
            outcome.append(error)

    thread = threading.Thread(target=run, name="drain-listener-test")
    thread.start()
    thread.join(WAIT_SECONDS)
    assert not thread.is_alive()
    return outcome


def test_a_failed_close_ends_the_listener_with_the_drain_failure_status() -> None:
    """D5: stock uvicorn only logs a failed lifespan shutdown and exits 0."""
    drain = DrainController(deadline_seconds=0)
    drain.request("sigterm")
    service = Service(drain, close_error=RuntimeError("labelled close failure"))
    (outcome,) = _serve_in_thread(service, drain)
    assert isinstance(outcome, SystemExit) and outcome.code == DRAIN_FAILED_EXIT_STATUS
    assert drain.state == "failed" and drain.failure_code == DRAIN_CLOSE_FAILED


def test_a_clean_resident_stop_ends_the_listener_with_its_own_status() -> None:
    drain = DrainController(deadline_seconds=0)
    drain.request("sigterm")
    service = Service(drain, resident=True)
    (outcome,) = _serve_in_thread(service, drain)
    assert isinstance(outcome, SystemExit) and outcome.code == DRAIN_STOPPED_RESIDENT_EXIT_STATUS
    assert outcome.code not in {0, DRAIN_FAILED_EXIT_STATUS}
    assert drain.state == "stopped_resident" and service.events == ["close", "lifespan_shutdown"]


def test_a_resident_service_with_a_failed_close_still_exits_with_the_failure_status() -> None:
    drain = DrainController(deadline_seconds=0)
    drain.request("sigterm")
    service = Service(drain, resident=True, close_error=RuntimeError("labelled close failure"))
    (outcome,) = _serve_in_thread(service, drain)
    assert isinstance(outcome, SystemExit) and outcome.code == DRAIN_FAILED_EXIT_STATUS
    assert drain.state == "failed" and drain.failure_code == DRAIN_CLOSE_FAILED


def test_a_managed_service_that_claims_none_exits_with_the_failure_status() -> None:
    drain = DrainController(deadline_seconds=0)
    drain.request("sigterm")
    service = Service(drain, counters_resident=True)
    (outcome,) = _serve_in_thread(service, drain)
    assert isinstance(outcome, SystemExit) and outcome.code == DRAIN_FAILED_EXIT_STATUS
    assert drain.failure_code == DRAIN_PROOF_MISSING


def test_a_proven_drain_ends_the_listener_normally() -> None:
    drain = DrainController(deadline_seconds=0)
    drain.request("sigterm")
    service = Service(drain)
    assert _serve_in_thread(service, drain) == [None]
    assert drain.state == "closed" and service.events == ["close", "lifespan_shutdown"]


def test_the_runner_refuses_a_listener_without_a_drain_before_binding() -> None:
    with pytest.raises(DrainError, match="drain_deadline_seconds"):
        draining_runner(None)(FastAPI(), host="127.0.0.1", port=0)
    drain = DrainController(deadline_seconds=1)
    for kwargs in ({"workers": 2}, {"reload": True}):
        with pytest.raises(DrainError, match="one server process"):
            serve_listener(FastAPI(), drain=drain, host="127.0.0.1", port=0, **kwargs)
    with pytest.raises(DrainError, match="needs its drain"):
        serve_listener(FastAPI(), drain=None, host="127.0.0.1", port=0)  # type: ignore[arg-type]


# --- real signals to a child process ------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _drain_child_by_signal(send: Callable[[subprocess.Popen[bytes]], None], **popen: Any) -> None:
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [sys.executable, "-B", str(CHILD), str(port), "3", "30"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        **popen,
    )
    try:
        with httpx.Client(base_url=base, timeout=WAIT_SECONDS) as client:
            deadline = time.monotonic() + WAIT_SECONDS
            while True:
                try:
                    if client.get("/ready").status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                assert time.monotonic() < deadline and process.poll() is None
                time.sleep(0.05)
            held: list[int] = []

            def hold() -> None:
                with httpx.Client(base_url=base, timeout=WAIT_SECONDS) as own:
                    held.append(own.get("/hold").status_code)

            holder = threading.Thread(target=hold, name="drain-child-hold")
            holder.start()
            # The hold lasts 3 s; the signal goes out while it is admitted and running.
            time.sleep(0.5)
            send(process)
            draining = None
            while time.monotonic() < deadline:
                draining = client.get("/ready")
                if draining.status_code == 503:
                    break
                time.sleep(0.05)
            assert draining is not None and draining.json() == {"ready": False}
            refused = client.post("/work")
            assert refused.status_code == 503 and refused.headers["retry-after"] == "7"
            holder.join(WAIT_SECONDS)
            assert held == [200]
        assert process.wait(WAIT_SECONDS) == 0, process.stderr.read() if process.stderr else ""
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(WAIT_SECONDS)
        if process.stderr is not None:
            process.stderr.close()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows never generates SIGTERM (S2 D7)")
def test_linux_sigterm_drains_a_child_listener() -> None:
    _drain_child_by_signal(lambda process: process.send_signal(signal.SIGTERM))


@pytest.mark.skipif(sys.platform != "win32", reason="CTRL_BREAK is a Windows console event")
def test_windows_ctrl_break_drains_a_child_listener() -> None:
    def ctrl_break(process: subprocess.Popen[bytes]) -> None:
        try:
            os.kill(process.pid, signal.CTRL_BREAK_EVENT)  # type: ignore[attr-defined]
        except OSError as error:
            pytest.skip(f"no console to deliver CTRL_BREAK: {error.__class__.__name__}")

    _drain_child_by_signal(
        ctrl_break,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,  # type: ignore[attr-defined]
    )


# --- configuration ------------------------------------------------------------------------


def _profiles() -> list[Path]:
    return [
        path
        for path in sorted(tracked_configs(ROOT, "*.yaml"))
        if not path.name.endswith(".local.yaml")
        and "service_profile" in (yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    ]


def _revalidated(relative: str, **changes: Any) -> RuntimeSettings:
    payload = load_runtime_settings(relative, ROOT).settings.model_dump(mode="python")
    for dotted, value in changes.items():
        node = payload
        *parents, leaf = dotted.split("__")
        for name in parents:
            node = node[name]
        node[leaf] = value
    return RuntimeSettings.model_validate(payload)


def test_every_profile_declares_a_deadline_covering_its_cited_floor() -> None:
    """Q3: each value is at least the profile's longest served timeout, which it cites."""
    swept = 0
    for path in _profiles():
        relative = path.relative_to(ROOT).as_posix()
        settings = load_runtime_settings(relative, ROOT).settings
        deadline = settings.scaling.drain_deadline_seconds
        assert type(deadline) is int, relative
        lines = path.read_text(encoding="utf-8").splitlines()
        (index,) = [i for i, line in enumerate(lines) if "drain_deadline_seconds:" in line]
        floor = settings.drain_floor()
        if floor is None:
            assert "no section of this profile serves a request timeout" in lines[index - 1]
        else:
            key, seconds = floor
            assert deadline >= seconds, relative
            assert re.search(rf">= {re.escape(key)} \({seconds:g}\)", lines[index - 1]), relative
        swept += 1
    assert swept >= 48


@pytest.mark.parametrize("deadline", [1_400, 2_000])
def test_a_non_default_deadline_reaches_the_listener_drain(deadline: int) -> None:
    settings = _revalidated(
        "configs/services/correction.example.yaml", scaling__drain_deadline_seconds=deadline
    )
    drain = SignalContext.from_runtime(settings).drain
    assert drain is not None and drain.deadline_seconds == deadline


def _example(service: str) -> str:
    return f"configs/services/{service}.example.yaml"


@pytest.mark.parametrize(
    ("service", "key", "floor"),
    [
        ("correction", "correction.service.candidate_timeout_seconds", 1400),
        ("vlm", "vision.service.request_timeout_seconds", 300),
        # SAM 3 and the editor serve the end-to-end budget: a cold worker start plus inference.
        ("sam3", "segmentation.end_to_end_deadline_seconds", 300),
        ("sam3-b3", "segmentation.end_to_end_deadline_seconds", 600),
        ("editor-sdxl", "editor.local.end_to_end_deadline_seconds", 480),
        ("embedding", "embedding.api.request_timeout_seconds", 65),
        ("dino", "dino.request_timeout_seconds", 120),
        ("ocr", "ocr.request_timeout_seconds", 600),
        ("knowledge", "knowledge.api.request_timeout_seconds", 120),
    ],
)
def test_a_deadline_shorter_than_the_served_timeout_is_refused_naming_it(
    service: str, key: str, floor: int
) -> None:
    relative = _example(service)
    assert _revalidated(relative, scaling__drain_deadline_seconds=floor).scaling
    with pytest.raises(ValidationError) as refused:
        _revalidated(relative, scaling__drain_deadline_seconds=floor - 1)
    assert f"is shorter than {key} ({floor})" in str(refused.value)


@pytest.mark.parametrize("value", [-1, 1.5, True, "600"])
def test_an_invalid_deadline_value_is_refused(value: object) -> None:
    with pytest.raises(ValidationError):
        _revalidated(_example("sam3"), scaling__drain_deadline_seconds=value)


@pytest.mark.parametrize(
    "scaling", [{"max_replicas": 1}, {"max_replicas": 1, "drain_deadline_seconds": None}]
)
def test_the_loader_refuses_a_profile_without_a_drain_deadline(
    project_tmp: Path, scaling: dict[str, object]
) -> None:
    payload = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    payload["scaling"] = scaling
    configs = project_tmp / "configs"
    configs.mkdir()
    (configs / "no-drain.yaml").write_text(yaml.safe_dump(payload), encoding="utf-8")
    with pytest.raises(ConfigurationError, match=r"scaling\.drain_deadline_seconds explicitly"):
        load_runtime_settings("configs/no-drain.yaml", project_tmp)


# Q5: the shutdown keys S2 touched carry no source ceiling; their lower bounds still hold.
CEILING_FREE = [
    ("sam3", "segmentation__service__graceful_shutdown_seconds", 601, 0),
    ("vlm", "vision__service__graceful_shutdown_seconds", 601, 0),
    ("knowledge", "knowledge__embedding__close_timeout_seconds", 3_601.0, 0.0),
    ("embedding", "embedding__api__server_graceful_shutdown_seconds", 601, 0),
    ("dino", "dino__api__server_graceful_shutdown_seconds", 601, 0),
    ("knowledge", "knowledge__api__server_graceful_shutdown_seconds", 601, 0),
    ("correction", "correction__service__graceful_shutdown_seconds", 601.0, 0.0),
]


@pytest.mark.parametrize(("service", "dotted", "above", "below"), CEILING_FREE)
def test_a_shutdown_key_accepts_a_value_above_the_removed_ceiling(
    service: str, dotted: str, above: object, below: object
) -> None:
    settings = _revalidated(_example(service), **{dotted: above})
    node: Any = settings
    for name in dotted.split("__"):
        node = getattr(node, name)
    assert node == above
    with pytest.raises(ValidationError):
        _revalidated(_example(service), **{dotted: below})


async def _never() -> None:
    await asyncio.sleep(60.0)


@pytest.mark.asyncio
async def test_startup_work_that_finishes_first_returns_its_result_or_its_own_failure() -> None:
    drain = DrainController(deadline_seconds=1)

    async def value() -> int:
        return 7

    async def broken() -> int:
        raise ValueError("start-up step failed")

    assert await drain.run_startup(value()) == 7
    with pytest.raises(ValueError, match="start-up step failed"):
        await drain.run_startup(broken())
    assert not drain.requested


@pytest.mark.asyncio
async def test_a_stop_request_cancels_startup_work_and_aborts_the_start_up() -> None:
    drain = DrainController(deadline_seconds=1)
    cancelled = asyncio.Event()

    async def work() -> None:
        try:
            await _never()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    runner = asyncio.ensure_future(drain.run_startup(work()))
    await asyncio.sleep(0.1)
    drain.request("sigint")
    drain.request("sigint")
    with pytest.raises(service_drain.StartupInterruptedError):
        await asyncio.wait_for(runner, timeout=5.0)
    assert cancelled.is_set()
    # The requests stay recorded: the second operator signal is not lost.
    assert drain.requested
    assert drain._expedited is True


@pytest.mark.asyncio
async def test_startup_work_is_awaited_to_its_end_after_the_cancel_never_abandoned() -> None:
    drain = DrainController(deadline_seconds=1)
    finished = asyncio.Event()

    async def work() -> None:
        try:
            await _never()
        except asyncio.CancelledError:
            # An owned cleanup that outlives the cancel (a shielded unload).
            await asyncio.sleep(0.3)
            finished.set()
            raise

    runner = asyncio.ensure_future(drain.run_startup(work()))
    await asyncio.sleep(0.1)
    drain.request("sigterm")
    with pytest.raises(service_drain.StartupInterruptedError):
        await asyncio.wait_for(runner, timeout=5.0)
    assert finished.is_set()


@pytest.mark.asyncio
async def test_a_stop_requested_before_the_work_starts_runs_none_of_it() -> None:
    drain = DrainController(deadline_seconds=1)
    drain.request("sigterm")
    ran: list[int] = []

    async def work() -> None:
        ran.append(1)

    with pytest.raises(service_drain.StartupInterruptedError):
        await drain.run_startup(work())
    assert ran == []


@pytest.mark.asyncio
async def test_cancelling_the_start_up_cancels_its_work() -> None:
    drain = DrainController(deadline_seconds=1)
    cancelled = asyncio.Event()

    async def work() -> None:
        try:
            await _never()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    runner = asyncio.ensure_future(drain.run_startup(work()))
    await asyncio.sleep(0.1)
    runner.cancel()
    with pytest.raises(asyncio.CancelledError):
        await runner
    assert cancelled.is_set()
