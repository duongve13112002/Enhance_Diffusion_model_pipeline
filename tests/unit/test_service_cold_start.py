"""Cold-start recorder, gate and per-service load tallies (S6; R-254, R-255, R-261).

Everything here runs on labelled doubles: a scripted clock, a mutable counters source and tiny
ASGI apps. No model is loaded and no figure below is a measurement of a real service.
"""

from __future__ import annotations

import asyncio
import math
import threading
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.service_cold_start import (
    COLD_START_BASIS,
    ColdStartRecorder,
    LoadReading,
    combine_loads,
)
from image_correction.service_signal_front import (
    ColdStartGate,
    SignalContext,
    SignalCounters,
    SignalFront,
    SignalPolicy,
    with_signal_front,
)
from image_correction.service_signals import Replication, parse_ready_reading

DIGEST = "a" * 64
OTHER_DIGEST = "b" * 64


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def recorder(clock: Clock | None = None, profile: str | None = DIGEST) -> ColdStartRecorder:
    return ColdStartRecorder(
        profile_sha256=profile, replica_id="replica-1", clock=Clock() if clock is None else clock
    )


def load(total: int = 0, seconds: float | None = None, scope: str = "model_load") -> LoadReading:
    return LoadReading(loads_total=total, seconds_last=seconds, scope=scope)


def cold_open(rec: ColdStartRecorder, total: int = 0) -> Any:
    return rec.open(serving=True, loaded=False, loading=False, load=load(total))


# --- the reading before and after a measurement --------------------------------------------


def test_a_new_recorder_reads_null_and_zero_bound_to_its_identity() -> None:
    reading = recorder().reading()
    assert reading.seconds_last is None
    assert reading.cold_starts_total == 0
    assert reading.load_seconds_last is None
    assert reading.load_scope is None
    assert reading.profile_sha256 == DIGEST
    assert reading.replica_id == "replica-1"
    assert reading.wire()["basis"] == COLD_START_BASIS


def test_an_opener_that_ends_2xx_after_a_load_records_the_elapsed_monotonic_time() -> None:
    clock = Clock()
    rec = recorder(clock)
    ticket = cold_open(rec, total=0)
    assert ticket is not None
    clock.advance(7.25)
    assert rec.close(ticket, status=200, load=load(1, 3.5, "worker_spawn_to_ready")) is True
    reading = rec.reading()
    assert reading.seconds_last == 7.25
    assert reading.cold_starts_total == 1
    assert reading.load_seconds_last == 3.5
    assert reading.load_scope == "worker_spawn_to_ready"


def test_a_load_that_was_not_timed_still_records_the_request_and_leaves_the_load_null() -> None:
    clock = Clock()
    rec = recorder(clock)
    ticket = cold_open(rec)
    clock.advance(2.0)
    assert rec.close(ticket, status=200, load=load(1, None)) is True
    reading = rec.reading()
    assert reading.seconds_last == 2.0
    assert reading.load_seconds_last is None


# --- who may open a period ------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"serving": False, "loaded": False, "loading": False, "load": load(0)},
        {"serving": True, "loaded": True, "loading": False, "load": load(0)},
        {"serving": True, "loaded": False, "loading": True, "load": load(0)},
        {"serving": True, "loaded": False, "loading": False, "load": None},
        {"serving": 1, "loaded": False, "loading": False, "load": load(0)},
        {"serving": True, "loaded": 0, "loading": False, "load": load(0)},
        {"serving": True, "loaded": False, "loading": 0, "load": load(0)},
    ],
)
def test_only_a_serving_empty_countable_service_opens_a_period(kwargs: dict[str, Any]) -> None:
    assert recorder().open(**kwargs) is None


def test_a_recorder_without_a_profile_identity_is_disabled_and_always_null() -> None:
    rec = recorder(profile=None)
    assert rec.enabled is False
    assert cold_open(rec) is None
    assert rec.reading().seconds_last is None


@pytest.mark.parametrize("digest", ["", "A" * 64, "a" * 63, "g" * 64, 5, b"a" * 64])
def test_a_profile_identity_must_be_a_lowercase_sha256(digest: Any) -> None:
    with pytest.raises(ValueError):
        ColdStartRecorder(profile_sha256=digest, replica_id="r")


def test_a_joiner_never_opens_a_second_period_and_never_records() -> None:
    clock = Clock()
    rec = recorder(clock)
    opener = cold_open(rec)
    assert cold_open(rec) is None
    clock.advance(1.0)
    assert rec.close(opener, status=200, load=load(1, 1.0)) is True
    assert rec.reading().cold_starts_total == 1


@pytest.mark.parametrize("status", [None, 100, 199, 300, 404, 429, 500, 503, True, "200", 200.0])
def test_an_opener_that_does_not_end_2xx_records_nothing_and_frees_the_period(
    status: Any,
) -> None:
    rec = recorder()
    ticket = cold_open(rec)
    assert rec.close(ticket, status=status, load=load(1, 1.0)) is False
    assert rec.reading().cold_starts_total == 0
    assert rec.reading().seconds_last is None
    assert cold_open(rec) is not None


def test_a_2xx_answer_without_a_counted_load_records_nothing() -> None:
    rec = recorder()
    ticket = cold_open(rec, total=3)
    assert rec.close(ticket, status=200, load=load(3, 1.0)) is False
    assert rec.reading().cold_starts_total == 0


def test_a_service_that_cannot_count_at_the_answer_records_nothing() -> None:
    rec = recorder()
    ticket = cold_open(rec)
    assert rec.close(ticket, status=200, load=None) is False
    assert rec.reading().seconds_last is None


def test_a_ticket_closes_once_and_a_stale_ticket_cannot_record() -> None:
    clock = Clock()
    rec = recorder(clock)
    first = cold_open(rec)
    assert rec.close(first, status=500, load=load(1)) is False
    second = cold_open(rec)
    # The first ticket's period is over: it can neither close nor record again.
    assert rec.close(first, status=200, load=load(1)) is False
    clock.advance(1.0)
    assert rec.close(second, status=200, load=load(1)) is True
    assert rec.close(second, status=200, load=load(2)) is False
    assert rec.reading().cold_starts_total == 1


def test_a_clock_that_runs_backwards_records_nothing() -> None:
    clock = Clock()
    rec = recorder(clock)
    ticket = cold_open(rec)
    clock.advance(-5.0)
    assert rec.close(ticket, status=200, load=load(1)) is False
    assert rec.reading().seconds_last is None


def test_every_cold_period_after_an_unload_records_again_and_counts() -> None:
    clock = Clock()
    rec = recorder(clock)
    for index in range(3):
        ticket = cold_open(rec, total=index)
        clock.advance(float(index + 1))
        assert rec.close(ticket, status=200, load=load(index + 1, 0.5)) is True
        assert rec.reading().seconds_last == float(index + 1)
    assert rec.reading().cold_starts_total == 3


def test_a_new_process_does_not_inherit_a_value() -> None:
    clock = Clock()
    old = recorder(clock)
    ticket = cold_open(old)
    clock.advance(1.0)
    old.close(ticket, status=200, load=load(1))
    fresh = ColdStartRecorder(profile_sha256=OTHER_DIGEST, replica_id="replica-2", clock=clock)
    assert fresh.reading().seconds_last is None
    assert fresh.reading().cold_starts_total == 0


def test_racing_admissions_open_exactly_one_period() -> None:
    rec = recorder()
    barrier = threading.Barrier(16)
    tickets: list[Any] = []

    def admit() -> None:
        barrier.wait()
        ticket = cold_open(rec)
        if ticket is not None:
            tickets.append(ticket)

    threads = [threading.Thread(target=admit) for _ in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(tickets) == 1


# --- load readings --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"loads_total": -1, "seconds_last": None, "scope": "model_load"},
        {"loads_total": True, "seconds_last": None, "scope": "model_load"},
        {"loads_total": 1.0, "seconds_last": None, "scope": "model_load"},
        {"loads_total": 1, "seconds_last": -0.1, "scope": "model_load"},
        {"loads_total": 1, "seconds_last": math.nan, "scope": "model_load"},
        {"loads_total": 1, "seconds_last": math.inf, "scope": "model_load"},
        {"loads_total": 1, "seconds_last": True, "scope": "model_load"},
        {"loads_total": 1, "seconds_last": "1", "scope": "model_load"},
        {"loads_total": 1, "seconds_last": 1.0, "scope": ""},
        {"loads_total": 1, "seconds_last": 1.0, "scope": "Model Load"},
        {"loads_total": 1, "seconds_last": 1.0, "scope": "x" * 65},
        {"loads_total": 1, "seconds_last": 1.0, "scope": None},
    ],
)
def test_a_load_reading_refuses_a_value_that_is_not_a_measurement(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        LoadReading(**kwargs)


def test_combined_loads_sum_the_counts_and_report_the_slowest() -> None:
    assert combine_loads([], scope="worker_load") is None
    single = combine_loads([(2, 4.0)], scope="worker_load")
    assert single == LoadReading(2, 4.0, "worker_load")
    many = combine_loads([(1, 2.0), (1, 9.5), (0, None)], scope="worker_load")
    assert many == LoadReading(2, 9.5, "worker_load_slowest")
    untimed = combine_loads([(1, None), (1, None)], scope="worker_load")
    assert untimed is not None and untimed.seconds_last is None


# --- property: the recorder against a model ---------------------------------------------------

_OPS = st.lists(
    st.tuples(
        st.sampled_from(["cold", "warm", "loading", "stopped", "join"]),
        st.sampled_from([200, 201, 204, 400, 429, 500, 503, None]),
        st.booleans(),  # whether the service loaded something in the meantime
        st.floats(min_value=0.0, max_value=50.0, allow_nan=False),
    ),
    max_size=40,
)


@settings(max_examples=150, deadline=None)
@given(_OPS)
def test_the_count_is_the_number_of_successful_cold_openers_and_the_value_is_theirs(
    operations: list[tuple[str, int | None, bool, float]],
) -> None:
    clock = Clock()
    rec = recorder(clock)
    expected_total = 0
    expected_last: float | None = None
    loads = 0
    for kind, status, loaded_something, elapsed in operations:
        if kind == "join":
            opener = cold_open(rec, loads)
            if opener is None:
                continue
            # A joiner arrives while the opener's period is open: it never opens and never records.
            assert cold_open(rec, loads) is None
            clock.advance(elapsed)
            if loaded_something:
                loads += 1
            recorded = rec.close(opener, status=status, load=load(loads, 0.1))
        else:
            ticket = rec.open(
                serving=kind != "stopped",
                loaded=kind == "warm",
                loading=kind == "loading",
                load=load(loads),
            )
            if ticket is None:
                assert kind != "cold"
                continue
            clock.advance(elapsed)
            if loaded_something:
                loads += 1
            recorded = rec.close(ticket, status=status, load=load(loads, 0.1))
        success = status is not None and 200 <= status < 300 and loaded_something
        assert recorded is success
        if success:
            expected_total += 1
            expected_last = elapsed
    reading = rec.reading()
    assert reading.cold_starts_total == expected_total
    # The scripted clock sits at 100+: the difference of two floats near it is not exact.
    assert (reading.seconds_last is None) == (expected_last is None)
    if expected_last is not None:
        assert reading.seconds_last == pytest.approx(expected_last, abs=1e-9)
    assert (reading.seconds_last is None) == (expected_total == 0)


# --- the gate on a real ASGI app --------------------------------------------------------------


class Service:
    """A counters source whose "load" is driven by the request handler."""

    def __init__(self) -> None:
        self.loaded = False
        self.loading = False
        self.loads = 0
        self.state = "serving"
        self.timed: float | None = 1.5
        self.reading_fails = False
        self.has_load = True

    def counters(self) -> SignalCounters:
        if self.reading_fails:
            raise RuntimeError("unreadable")
        return SignalCounters(
            state=self.state,  # type: ignore[arg-type]
            requests_limit=4,
            requests_active=0,
            queue_limit=0,
            queue_depth=0,
            slots_total=1,
            slots_busy=0,
            loaded=self.loaded,
            loading=self.loading,
            unit="requests",
            load=LoadReading(self.loads, self.timed, "model_load") if self.has_load else None,
        )


def front_for(
    service: Service, clock: Clock, profile: str | None = DIGEST
) -> tuple[SignalFront, SignalPolicy]:
    policy = SignalPolicy(retry_after_seconds=5, metrics_enabled=True, ready_public=False)
    context = SignalContext(policy, Replication(True, ()), None, profile)
    front = context.front("test-service", service)
    front.cold_start = ColdStartRecorder(
        profile_sha256=profile, replica_id=front.replica_id, clock=clock
    )
    return front, policy


def work_app(service: Service, clock: Clock, *, status: int = 200, seconds: float = 4.0) -> Any:
    """An ASGI app that "loads the model" when the service holds nothing, then answers."""

    async def app(scope: Any, receive: Any, send: Any) -> None:
        if not service.loaded:
            service.loaded = True
            service.loads += 1
        clock.advance(seconds)
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    return app


async def call(app: Any, method: str = "POST", path: str = "/v1/work") -> int:
    status = 0

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]

    await app({"type": "http", "method": method, "path": path, "headers": []}, receive, send)
    return status


def test_the_first_request_after_nothing_was_loaded_is_the_cold_start() -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)
    gate = ColdStartGate(work_app(service, clock, seconds=6.0), front=front)

    assert asyncio.run(call(gate)) == 200

    capacity, _counters = front.capacity()
    assert capacity.cold_start_seconds_last == 6.0
    assert capacity.cold_starts_total == 1
    block = front.info_block()["cold_start"]
    assert block["seconds_last"] == 6.0
    assert block["load_seconds_last"] == 1.5
    assert block["load_scope"] == "model_load"
    assert block["profile_sha256"] == DIGEST
    assert block["replica_id"] == front.replica_id
    assert block["basis"] == COLD_START_BASIS


def test_a_warm_request_and_a_second_request_record_nothing_new() -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)
    gate = ColdStartGate(work_app(service, clock, seconds=6.0), front=front)
    asyncio.run(call(gate))
    clock.advance(1000.0)
    asyncio.run(call(gate))
    assert front.cold_start.reading().cold_starts_total == 1
    assert front.cold_start.reading().seconds_last == 6.0


def test_after_an_unload_the_next_request_is_cold_again() -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)
    gate = ColdStartGate(work_app(service, clock, seconds=3.0), front=front)
    asyncio.run(call(gate))
    service.loaded = False
    asyncio.run(call(gate))
    assert front.cold_start.reading().cold_starts_total == 2


@pytest.mark.parametrize("status", [400, 404, 429, 500, 503])
def test_a_failed_first_request_records_nothing_and_the_next_cold_one_still_can(
    status: int,
) -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)
    asyncio.run(call(ColdStartGate(work_app(service, clock, status=status), front=front)))
    assert front.cold_start.reading().seconds_last is None
    service.loaded = False
    asyncio.run(call(ColdStartGate(work_app(service, clock, seconds=2.0), front=front)))
    assert front.cold_start.reading().seconds_last == 2.0


def test_a_route_that_answers_without_loading_records_nothing() -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)

    async def no_load(scope: Any, receive: Any, send: Any) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    asyncio.run(call(ColdStartGate(no_load, front=front), method="GET", path="/v1/limits"))
    assert front.cold_start.reading().cold_starts_total == 0


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/ready"),
        ("GET", "/health"),
        ("GET", "/metrics"),
        ("GET", "/v1/service-info"),
        ("POST", "/v1/drain"),
    ],
)
def test_signal_and_drain_requests_never_open_a_period(method: str, path: str) -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)
    asyncio.run(call(ColdStartGate(work_app(service, clock), front=front), method, path))
    assert front.cold_start.reading().cold_starts_total == 0


def test_a_draining_or_failed_service_never_counts_a_cold_start() -> None:
    for state in ("draining", "closed", "failed", "starting"):
        clock, service = Clock(), Service()
        service.state = state
        front, _ = front_for(service, clock)
        asyncio.run(call(ColdStartGate(work_app(service, clock), front=front)))
        assert front.cold_start.reading().cold_starts_total == 0, state


def test_an_unreadable_source_opens_nothing_and_changes_no_answer() -> None:
    clock, service = Clock(), Service()
    service.reading_fails = True
    front, _ = front_for(service, clock)
    assert asyncio.run(call(ColdStartGate(work_app(service, clock), front=front))) == 200
    assert front.cold_start.reading().cold_starts_total == 0


def test_a_service_that_cannot_count_its_loads_stays_unmeasured() -> None:
    clock, service = Clock(), Service()
    service.has_load = False
    front, _ = front_for(service, clock)
    asyncio.run(call(ColdStartGate(work_app(service, clock), front=front)))
    assert front.cold_start.reading().seconds_last is None


def test_a_front_without_a_profile_identity_records_nothing() -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock, profile=None)
    asyncio.run(call(ColdStartGate(work_app(service, clock), front=front)))
    assert front.cold_start.reading().seconds_last is None


def test_an_app_that_raises_closes_the_period_without_a_record_and_propagates() -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)

    async def boom(scope: Any, receive: Any, send: Any) -> None:
        service.loaded = True
        service.loads += 1
        raise RuntimeError("handler failed")

    with pytest.raises(RuntimeError):
        asyncio.run(call(ColdStartGate(boom, front=front)))
    assert front.cold_start.reading().cold_starts_total == 0
    service.loaded = False
    asyncio.run(call(ColdStartGate(work_app(service, clock), front=front)))
    assert front.cold_start.reading().cold_starts_total == 1


def test_a_response_that_never_finishes_records_nothing() -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)

    async def streaming(scope: Any, receive: Any, send: Any) -> None:
        service.loaded = True
        service.loads += 1
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"x", "more_body": True})

    asyncio.run(call(ColdStartGate(streaming, front=front)))
    assert front.cold_start.reading().cold_starts_total == 0


def test_a_cancelled_opener_closes_its_period_and_records_nothing() -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)

    async def scenario() -> None:
        started = asyncio.Event()

        async def slow(scope: Any, receive: Any, send: Any) -> None:
            service.loaded = True
            service.loads += 1
            started.set()
            await asyncio.sleep(60)

        task = asyncio.create_task(call(ColdStartGate(slow, front=front)))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert front.cold_start.reading().cold_starts_total == 0
    assert cold_open(front.cold_start, 1) is not None


def test_a_joiner_during_the_load_does_not_record_and_the_opener_does() -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)

    async def scenario() -> tuple[int, int]:
        release = asyncio.Event()

        async def app(scope: Any, receive: Any, send: Any) -> None:
            if not service.loaded:
                await release.wait()
                service.loaded = True
                service.loads += 1
            clock.advance(5.0)
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"{}"})

        gate = ColdStartGate(app, front=front)
        first = asyncio.create_task(call(gate))
        await asyncio.sleep(0)
        second = asyncio.create_task(call(gate))
        await asyncio.sleep(0)
        release.set()
        return await first, await second

    assert asyncio.run(scenario()) == (200, 200)
    assert front.cold_start.reading().cold_starts_total == 1


def test_the_capacity_block_with_a_measurement_passes_the_shared_parser() -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)
    asyncio.run(call(ColdStartGate(work_app(service, clock, seconds=2.5), front=front)))
    status, body = front.ready_response()
    reading = parse_ready_reading(status, body)
    assert reading is not None
    assert reading.capacity.cold_start_seconds_last == 2.5
    assert reading.capacity.cold_starts_total == 1


def test_the_metrics_publish_the_gauge_only_after_a_measurement() -> None:
    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)
    assert "service_cold_start_seconds" not in (front.metrics_text() or "")
    asyncio.run(call(ColdStartGate(work_app(service, clock, seconds=2.5), front=front)))
    assert 'service_cold_start_seconds{service="test-service"} 2.5' in (front.metrics_text() or "")


def test_a_validated_profile_binds_its_digest_and_a_composition_double_reads_null() -> None:
    from pathlib import Path

    from image_correction.dino_settings import load_dino_service_settings
    from image_correction.service_cold_start import profile_identity_sha256
    from tests.support.signal_doubles import signal_settings

    root = Path(__file__).resolve().parents[2]
    profile = load_dino_service_settings("configs/services/dino.example.yaml", root).settings
    context = SignalContext.from_runtime(profile)
    assert context.profile_sha256 == profile_identity_sha256(profile)
    assert len(context.profile_sha256 or "") == 64
    # A different profile is a different identity.
    other = profile.model_copy(
        update={"scaling": profile.scaling.model_copy(update={"max_replicas": 1})}
    )
    assert profile_identity_sha256(other) == profile_identity_sha256(profile)
    changed = profile.model_copy(
        update={"scaling": profile.scaling.model_copy(update={"drain_deadline_seconds": 77})}
    )
    assert profile_identity_sha256(changed) != profile_identity_sha256(profile)
    structural = SignalContext.from_runtime(signal_settings())  # type: ignore[arg-type]
    assert structural.profile_sha256 is None


def test_with_signal_front_installs_the_gate_inside_the_other_middleware() -> None:
    from fastapi import FastAPI
    from starlette.testclient import TestClient

    clock, service = Clock(), Service()
    front, _ = front_for(service, clock)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.post("/v1/work")
    async def work() -> dict[str, bool]:
        if not service.loaded:
            service.loaded = True
            service.loads += 1
        clock.advance(3.0)
        return {"ok": True}

    with_signal_front(app, front, drain=None)
    client = TestClient(app)
    # The keyed signal routes need the service key in production; the gate itself does not.
    assert client.post("/v1/work").status_code == 200
    assert front.cold_start.reading().seconds_last == 3.0
    assert any(item.cls is ColdStartGate for item in app.user_middleware)
