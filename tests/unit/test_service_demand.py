"""R3-SERVICE-RESOURCES S6 (decisions 371, 418): the ``service_demand_waiting`` gauge.

The gauge counts the logical calls a client admitted that have no endpoint to send to yet (the
dispatch run's last step was ``probe`` or ``wait``). It is fed by the S3 dispatch runs, closed to
five service names, never negative, and exported only by a process that asked for it.
"""

from __future__ import annotations

import asyncio
import pathlib
import re
from typing import Any

import pytest
from fastapi import FastAPI
from hypothesis import given
from hypothesis import strategies as st
from starlette.testclient import TestClient

from image_correction.client_dispatch import DispatchError, DispatchRun, EndpointPool
from image_correction.endpoint_identity import (
    EMBEDDING_SERVICE,
    SAM3_SERVICE,
    VLM_SERVICE,
    vlm_identity_of,
)
from image_correction.endpoint_settings import DispatchSettings
from image_correction.sdk_dispatch import AsyncSdkDispatcher, SyncSdkDispatcher, build_sdk_pool
from image_correction.service_demand import (
    DEMAND_SERVICES,
    METRIC_NAME,
    PROCESS_DEMAND,
    DemandGauge,
)
from image_correction.service_signal_front import SignalContext, SignalCounters, SignalPolicy
from image_correction.service_signals import Replication
from tests.config_factories import endpoint_dispatch_payload

URL = "https://a.example:8443/v1"

# The label values are the ``service`` labels the target services publish themselves.
SAM3 = "sam3-segmentation"
VLM = "qwen-vlm-gateway"
EMBEDDING = "managed-embedding"
DINO = "dino"
EDITOR = "local-editor"
CORRECTION = "correction"


class Clock:
    def __init__(self) -> None:
        self.t = 1_000.0

    def __call__(self) -> float:
        return self.t


def make_pool(
    clock: Clock, gauge: DemandGauge | None, service: str | None = SAM3, attempts: int = 3
) -> EndpointPool:
    return EndpointPool(
        (URL,),
        retry_class="pure_compute",
        idempotent=False,
        policy="ordered",
        readings="none",
        capacity_poll_seconds=1.0,
        capacity_ttl_seconds=1.0,
        cooldown_seconds=1.0,
        max_endpoint_attempts=attempts,
        clock=clock,
        service=service,  # type: ignore[arg-type]
        demand=gauge,
    )


def cooling_run(pool: EndpointPool, deadline: float) -> DispatchRun:
    """A run whose next step is a wait: its first attempt was refused with a Retry-After."""
    first = pool.run(deadline)
    step = first.step()
    assert step.kind == "send" and step.url is not None
    first.finish(step.url, "refused_before_start", "30")
    return pool.run(deadline)


# --- the gauge -----------------------------------------------------------------------------


def test_the_service_set_is_closed_and_a_typo_is_refused() -> None:
    gauge = DemandGauge()
    for name in DEMAND_SERVICES:
        gauge.declare(name)
    assert tuple(gauge.snapshot()) == DEMAND_SERVICES
    with pytest.raises(ValueError, match="unknown demand service"):
        gauge.declare("sam-3")
    with pytest.raises(ValueError, match="unknown demand service"):
        gauge.begin(object(), VLM + " ", deadline=1.0, clock=lambda: 0.0)
    with pytest.raises(ValueError, match="unknown demand service"):
        make_pool(Clock(), DemandGauge(), service="sam-3")
    # The short pre-fix names are no longer labels: one string joins the two series.
    for old in ("sam3", "vlm", "embedding", "generation"):
        with pytest.raises(ValueError, match="unknown demand service"):
            gauge.declare(old)


def test_each_demand_label_is_the_label_its_target_service_publishes() -> None:
    """The gauge counts demand on a target; a scraper joins it to the target's own series."""
    assert DEMAND_SERVICES == (
        SAM3_SERVICE,
        VLM_SERVICE,
        EMBEDDING_SERVICE,
        DINO,
        EDITOR,
        CORRECTION,
    )
    root = pathlib.Path(__file__).resolve().parents[2] / "src" / "image_correction"
    publishers = {
        SAM3_SERVICE: "sam3_service.py",
        VLM_SERVICE: "vlm_gateway.py",
        EMBEDDING_SERVICE: "embedding_server.py",
        DINO: "dino_server.py",
        EDITOR: "editor_service.py",
        CORRECTION: "correction_jobs_api.py",
    }
    for label, module in publishers.items():
        text = (root / module).read_text(encoding="utf-8")
        assert re.search(rf'signals\.front\(\s*"{re.escape(label)}"', text), (label, module)


def test_a_snapshot_lists_only_the_declared_services_with_zero_when_idle() -> None:
    gauge = DemandGauge()
    assert gauge.snapshot() == {}
    gauge.declare(VLM)
    assert gauge.snapshot() == {VLM: 0}


def test_a_waiting_call_counts_until_it_ends_and_ending_twice_is_harmless() -> None:
    gauge = DemandGauge()
    run, other = object(), object()
    clock = Clock()
    gauge.begin(run, SAM3, deadline=clock.t + 10, clock=clock)
    gauge.begin(other, SAM3, deadline=clock.t + 10, clock=clock)
    gauge.begin(run, SAM3, deadline=clock.t + 10, clock=clock)
    assert gauge.snapshot() == {SAM3: 2}
    gauge.end(run)
    gauge.end(run)
    gauge.end(object())
    assert gauge.snapshot() == {SAM3: 1}


def test_a_call_whose_caller_vanished_is_dropped_at_its_deadline() -> None:
    gauge = DemandGauge()
    clock = Clock()
    gauge.begin(object(), DINO, deadline=clock.t + 5, clock=clock)
    assert gauge.snapshot() == {DINO: 1}
    clock.t += 5
    assert gauge.snapshot() == {DINO: 0}


# --- the dispatch run feeds it ---------------------------------------------------------------


def test_a_run_counts_while_it_waits_and_stops_counting_when_it_sends() -> None:
    clock, gauge = Clock(), DemandGauge()
    pool = make_pool(clock, gauge)
    assert gauge.snapshot() == {SAM3: 0}
    run = cooling_run(pool, clock.t + 100)
    assert run.step().kind == "wait"
    assert gauge.snapshot() == {SAM3: 1}
    clock.t += 31
    step = run.step()
    assert step.kind == "send" and step.url is not None
    assert gauge.snapshot() == {SAM3: 0}
    run.finish(step.url, "completed")


def test_a_call_still_probing_for_an_endpoint_counts_as_waiting() -> None:
    clock, gauge = Clock(), DemandGauge()
    pool = EndpointPool(
        (URL, "https://b.example:8443/v1"),
        retry_class="pure_compute",
        idempotent=False,
        policy="ordered",
        readings="service_signals",
        capacity_poll_seconds=1.0,
        capacity_ttl_seconds=2.0,
        cooldown_seconds=1.0,
        max_endpoint_attempts=3,
        identity_of=vlm_identity_of,
        clock=clock,
        service=VLM,
        demand=gauge,
    )
    run = pool.run(clock.t + 100)
    step = run.step()
    assert step.kind == "probe" and step.url is not None
    assert gauge.snapshot() == {VLM: 1}
    run.abandon_probe(step)
    assert gauge.snapshot() == {VLM: 0}


def test_a_run_that_stops_at_its_deadline_stops_counting() -> None:
    clock, gauge = Clock(), DemandGauge()
    pool = make_pool(clock, gauge)
    run = cooling_run(pool, clock.t + 10)
    assert run.step().kind == "wait"
    assert gauge.snapshot() == {SAM3: 1}
    clock.t += 10
    assert run.step().kind == "stop"
    assert gauge.snapshot() == {SAM3: 0}


def test_a_closed_run_stops_counting_and_closing_twice_is_harmless() -> None:
    clock, gauge = Clock(), DemandGauge()
    pool = make_pool(clock, gauge)
    run = cooling_run(pool, clock.t + 100)
    run.step()
    assert gauge.snapshot() == {SAM3: 1}
    run.close()
    run.close()
    assert gauge.snapshot() == {SAM3: 0}


def test_a_step_that_raises_leaves_no_registration() -> None:
    clock, gauge = Clock(), DemandGauge()
    pool = make_pool(clock, gauge)
    run = cooling_run(pool, clock.t + 100)
    run.step()
    assert gauge.snapshot() == {SAM3: 1}
    # A call that was completed elsewhere must not be stepped again: the misuse is refused and
    # the registration goes with it.
    run._outcomes.append("completed")
    with pytest.raises(DispatchError, match="completed call"):
        run.step()
    assert gauge.snapshot() == {SAM3: 0}


def test_a_closed_waiter_stops_counting_and_an_abandoned_attempt_never_counted() -> None:
    clock, gauge = Clock(), DemandGauge()
    pool = make_pool(clock, gauge)
    waiting = cooling_run(pool, clock.t + 100)
    waiting.step()
    assert gauge.snapshot() == {SAM3: 1}
    waiting.close()
    assert gauge.snapshot() == {SAM3: 0}
    clock.t += 31
    waiting2 = pool.run(clock.t + 100)
    step = waiting2.step()
    assert step.url is not None
    waiting2.abandon(step.url)
    assert gauge.snapshot() == {SAM3: 0}


def test_two_waiting_calls_count_twice_and_a_pool_without_a_service_counts_nothing() -> None:
    clock, gauge = Clock(), DemandGauge()
    pool = make_pool(clock, gauge)
    first, second = cooling_run(pool, clock.t + 100), pool.run(clock.t + 100)
    first.step()
    second.step()
    assert gauge.snapshot() == {SAM3: 2}
    anonymous = make_pool(clock, gauge, service=None)
    cooling_run(anonymous, clock.t + 100).step()
    assert gauge.snapshot() == {SAM3: 2}


def test_a_pool_without_a_gauge_argument_reports_to_the_process_gauge() -> None:
    clock = Clock()
    pool = make_pool(clock, None, service=EMBEDDING)
    run = cooling_run(pool, clock.t + 100)
    try:
        run.step()
        assert PROCESS_DEMAND.snapshot()[EMBEDDING] >= 1
    finally:
        run.close()


# --- the dispatchers release a cancelled wait --------------------------------------------------


def sdk_pool(clock: Clock, gauge: DemandGauge) -> EndpointPool:
    settings = DispatchSettings.model_validate(
        endpoint_dispatch_payload(readings="none", policy="ordered", max_endpoint_attempts=3)
    )
    pool = build_sdk_pool((URL,), settings, vlm_identity_of, clock, service=VLM)
    pool._demand = gauge  # a private gauge keeps the process gauge out of the assertion
    gauge.declare(VLM)
    return pool


class Cancelled(BaseException):
    pass


def test_the_sync_dispatcher_ends_the_count_when_its_pause_is_interrupted() -> None:
    clock, gauge = Clock(), DemandGauge()
    pool = sdk_pool(clock, gauge)
    first = pool.run(clock.t + 100)
    sent = first.step()
    assert sent.url is not None
    first.finish(sent.url, "refused_before_start", "30")

    def interrupted(seconds: float) -> None:
        assert gauge.snapshot() == {VLM: 1}
        raise Cancelled

    dispatcher = SyncSdkDispatcher(
        pool, ca_bundle=None, auth_headers=dict, clock=clock, sleep=interrupted
    )
    with pytest.raises(Cancelled):
        dispatcher.call(lambda url, timeout: "unreachable", 100.0)
    assert gauge.snapshot() == {VLM: 0}


def test_the_async_dispatcher_ends_the_count_when_its_pause_is_cancelled() -> None:
    clock, gauge = Clock(), DemandGauge()
    pool = sdk_pool(clock, gauge)
    first = pool.run(clock.t + 100)
    sent = first.step()
    assert sent.url is not None
    first.finish(sent.url, "refused_before_start", "30")

    async def interrupted(seconds: float) -> None:
        assert gauge.snapshot() == {VLM: 1}
        raise Cancelled

    async def never(url: str, timeout: float) -> str:
        return "unreachable"

    dispatcher = AsyncSdkDispatcher(
        pool, ca_bundle=None, auth_headers=dict, clock=clock, sleep=interrupted
    )
    with pytest.raises(Cancelled):
        asyncio.run(dispatcher.call(never, 100.0))
    assert gauge.snapshot() == {VLM: 0}


# --- the signal front exports it ---------------------------------------------------------------


class Source:
    def counters(self) -> SignalCounters:
        return SignalCounters(
            state="serving",
            requests_limit=4,
            requests_active=0,
            queue_limit=0,
            queue_depth=0,
            slots_total=1,
            slots_busy=0,
            loaded=False,
            unit="requests",
        )


def front(demand: DemandGauge | None) -> Any:
    policy = SignalPolicy(retry_after_seconds=5, metrics_enabled=True, ready_public=False)
    return SignalContext(policy, Replication(True, ())).front("test", Source(), demand=demand)


def metrics_of(demand: DemandGauge | None) -> str:
    app = FastAPI()
    from image_correction.service_signal_front import install_signal_routes

    install_signal_routes(app, front(demand))
    response = TestClient(app).get("/metrics")
    assert response.status_code == 200
    return response.text


def test_metrics_and_service_info_export_the_waiting_demand_by_target_service() -> None:
    clock, gauge = Clock(), DemandGauge()
    pool = make_pool(clock, gauge, service=SAM3)
    make_pool(clock, gauge, service=VLM)
    cooling_run(pool, clock.t + 100).step()
    text = metrics_of(gauge)
    assert f"# TYPE {METRIC_NAME} gauge" in text
    assert f'{METRIC_NAME}{{service="{SAM3}"}} 1' in text
    assert f'{METRIC_NAME}{{service="{VLM}"}} 0' in text
    assert front(gauge).info_block()["demand_waiting"] == {SAM3: 1, VLM: 0}


def test_a_front_without_a_gauge_exports_no_demand() -> None:
    assert METRIC_NAME not in metrics_of(None)
    assert "demand_waiting" not in front(None).info_block()


def test_a_gauge_with_no_declared_service_exports_no_line() -> None:
    text = metrics_of(DemandGauge())
    assert METRIC_NAME not in text
    assert front(DemandGauge()).info_block()["demand_waiting"] == {}


def test_only_the_correction_process_passes_the_process_gauge() -> None:
    root = pathlib.Path(__file__).resolve().parents[2] / "src" / "image_correction"
    users = sorted(
        path.name
        for path in root.glob("*.py")
        if "demand=PROCESS_DEMAND" in path.read_text(encoding="utf-8")
    )
    assert users == ["correction_jobs_api.py"]


# --- property: the count is always the number of live registrations ----------------------------


Operation = tuple[str, int, str, int]


@given(
    st.lists(
        st.tuples(
            st.sampled_from(["begin", "end", "tick"]),
            st.integers(min_value=0, max_value=4),
            st.sampled_from(list(DEMAND_SERVICES)),
            st.integers(min_value=1, max_value=6),
        ),
        max_size=40,
    )
)
def test_property_the_count_equals_the_live_registrations_and_is_never_negative(
    operations: list[Operation],
) -> None:
    clock, gauge = Clock(), DemandGauge()
    runs = [object() for _ in range(5)]
    model: dict[int, tuple[str, float]] = {}
    declared: set[str] = set()
    for action, index, service, span in operations:
        if action == "begin":
            gauge.begin(runs[index], service, deadline=clock.t + span, clock=clock)
            declared.add(service)
            model[index] = (service, clock.t + span)
        elif action == "end":
            gauge.end(runs[index])
            model.pop(index, None)
        else:
            clock.t += span
        live = {key: value for key, value in model.items() if value[1] > clock.t}
        expected = {
            name: sum(1 for value in live.values() if value[0] == name)
            for name in DEMAND_SERVICES
            if name in declared
        }
        snapshot = gauge.snapshot()
        assert snapshot == expected
        assert all(count >= 0 for count in snapshot.values())
        model = live
