"""CPU teardown regressions with labelled doubles and a real CPython join injection."""

from __future__ import annotations

import io
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Protocol, cast

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st

import image_correction.sam3_service as sam_module
import image_correction.wp8_live_runtime as runtime
from image_correction.concurrency import (
    ConcurrentBatchScheduler,
    ServiceBusyError,
    _Pending,
    raise_cleanup_failures,
)
from image_correction.gpu_lease import GpuLease
from image_correction.sam3_adapter import Sam3AdapterError
from image_correction.sam3_contracts import SamResponse, SamWorkItem
from image_correction.sam3_process import Sam3ProcessAdapter
from image_correction.sam3_service import Sam3ManagedService, Sam3ServiceConfig
from image_correction.wp8_contracts import ResourceSettings, ServeCommand
from image_correction.wp8_live_io import (
    OWNED_CLEANUP_UNVERIFIED,
    HttpResponse,
    InfrastructureStopError,
)
from image_correction.wp8_live_process import OwnedProjectChild
from image_correction.wp8_live_runtime import (
    Clock,
    OwnedChild,
    ServiceSession,
    ServiceSpec,
    owned_services,
)
from tests.support.residency import unit_free_reservation

EDITOR_URL = "http://127.0.0.1:8100"
CORRECTION_URL = "http://127.0.0.1:8070"


def example_resources(**changes: object) -> ResourceSettings:
    path = Path(__file__).resolve().parents[2] / "configs/evaluation/wp8.example.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return ResourceSettings.model_validate({**raw["resources"], **changes})


def fixed_clock() -> Clock:
    # Fixed labelled clock: ready children require no sleep or real-time polling.
    return Clock(lambda: 0.0, lambda: datetime(2026, 10, 7, tzinfo=UTC), lambda _seconds: None)


def specs() -> tuple[ServiceSpec, ...]:
    return (
        ServiceSpec(ServeCommand.EDITOR, "sdxl-editor", "configs/p.yaml", EDITOR_URL, "editor"),
        ServiceSpec(ServeCommand.CORRECTION, None, "configs/p.yaml", CORRECTION_URL, "correction"),
    )


class Readiness:
    """Labelled HTTP double returning readiness without a listener or network."""

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout_seconds: float,
        max_response_bytes: int,
    ) -> HttpResponse:
        assert url in (f"{EDITOR_URL}/health", f"{CORRECTION_URL}/health/live")
        return HttpResponse(200, b"{}", "application/json")


class Process:
    """Labelled native-process double; no child is spawned."""

    def __init__(self, name: str, events: list[tuple[str, float]]) -> None:
        self.name = name
        self.events = events
        self.failure: BaseException | None = None
        self.cleanup_verified = True

    def poll(self) -> int | None:
        return None

    def process_ids(self) -> tuple[int, ...]:
        return (4242,)

    def stop(self, timeout: float) -> None:
        self.events.append((self.name, timeout))
        if self.failure is not None:
            raise self.failure


class Launcher:
    """Labelled launcher returning real owners around process doubles."""

    def __init__(self, children: dict[str, OwnedProjectChild]) -> None:
        self.children = children

    def launch(self, spec: ServiceSpec) -> OwnedChild:
        return self.children[spec.readiness_base_url]

    def verify_owned(self, spec: ServiceSpec, child: OwnedChild) -> None:
        assert child is self.children[spec.readiness_base_url]


class Ports:
    """Labelled probe recording both configured bounds and injected failures."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, float, float]] = []
        self.failures: dict[str, BaseException | bool] = {}

    def free(self, origin: str) -> bool:
        return True

    def released(self, origin: str, timeout_seconds: float, poll_seconds: float) -> bool:
        self.calls.append((origin, timeout_seconds, poll_seconds))
        result = self.failures.get(origin, True)
        if isinstance(result, BaseException):
            raise result
        return result


@pytest.mark.parametrize("phase", ["stop", "port"])
@pytest.mark.parametrize("failure", [KeyboardInterrupt, SystemExit, OSError])
def test_session_attempts_all_children_after_cleanup_exception(
    monkeypatch: pytest.MonkeyPatch, phase: str, failure: type[BaseException]
) -> None:
    events: list[tuple[str, float]] = []
    processes = {url: Process(url, events) for url in (EDITOR_URL, CORRECTION_URL)}
    clock = fixed_clock()
    children = {
        url: OwnedProjectChild(
            process,
            None,
            io.BytesIO(),
            poll_seconds=0.25,
            monotonic=clock.monotonic,
            sleep=clock.sleep,
        )
        for url, process in processes.items()
    }
    ports = Ports()
    original = failure("labelled cleanup failure")
    if phase == "stop":
        processes[CORRECTION_URL].failure = original
    else:
        ports.failures[CORRECTION_URL] = original
    retained: list[ServiceSession] = []
    monkeypatch.setattr(runtime, "_UNVERIFIED_SERVICE_SESSIONS", retained)
    # Isolate existing leaf retention too; every retained owner is a test double.
    monkeypatch.setattr("image_correction.wp8_live_process._RETAINED", [])
    ready = Readiness()
    observed: list[ServiceSession] = []
    expected = InfrastructureStopError if failure is OSError else failure
    with (
        pytest.raises(expected) as caught,
        owned_services(
            Launcher(children),
            ports,
            example_resources(
                service_stop_timeout_seconds=17.25, release_poll_interval_seconds=0.25
            ),
            clock,
            specs(),
            ready,
            reservation=unit_free_reservation(specs()),
        ) as session,
    ):
        observed.append(session)
    assert events == [(CORRECTION_URL, 17.25), (EDITOR_URL, 17.25)]
    assert ports.calls == [(CORRECTION_URL, 17.25, 0.25), (EDITOR_URL, 17.25, 0.25)]
    assert retained == observed
    assert observed[0]._started == [(specs()[1], children[CORRECTION_URL])]
    if failure is not OSError:
        assert caught.value is original
    else:
        assert isinstance(caught.value, InfrastructureStopError)
        assert caught.value.reason_code == OWNED_CLEANUP_UNVERIFIED
    ports.failures.clear()
    processes[CORRECTION_URL].failure = None
    # An ordinary leaf failure is cached as unverified, so only interrupts and
    # probe failures can be proven clean by an explicit subsequent stop here.
    if phase == "stop" and failure is OSError:
        with pytest.raises(InfrastructureStopError):
            observed[0].stop()
        assert retained == observed
    else:
        observed[0].stop()
        assert observed[0]._started == [] and retained == []


class Child:
    """Labelled protocol double for multiple simultaneous cleanup failures."""

    def __init__(self, error: BaseException | None, events: list[float]) -> None:
        self.error = error
        self.events = events

    def poll(self) -> int | None:
        return None

    def process_ids(self) -> tuple[int, ...]:
        return (4242,)

    def stop(self, timeout_seconds: float) -> bool:
        self.events.append(timeout_seconds)
        if self.error is not None:
            raise self.error
        return True


@pytest.mark.parametrize("initial", [None, OSError("ordinary"), KeyboardInterrupt("first")])
def test_session_normal_stop_and_first_interrupt_precedence(
    monkeypatch: pytest.MonkeyPatch, initial: BaseException | None
) -> None:
    retained: list[ServiceSession] = []
    monkeypatch.setattr(runtime, "_UNVERIFIED_SERVICE_SESSIONS", retained)
    events: list[float] = []
    second = SystemExit("later") if initial is not None else None
    ports = Ports()
    session = ServiceSession(
        Launcher({}), ports, example_resources(), fixed_clock(), unit_free_reservation(specs())
    )
    session._started = [(specs()[0], Child(second, events)), (specs()[1], Child(initial, events))]
    if initial is None:
        session.stop()
        assert not session._started and not retained
        session.stop()
    else:
        expected = initial if isinstance(initial, KeyboardInterrupt) else second
        with pytest.raises(BaseException) as caught:
            session.stop()
        assert caught.value is expected
        assert len(session._started) == 2 and retained == [session]
    assert events == [60.0, 60.0]
    assert ports.calls == [(CORRECTION_URL, 60.0, 1.0), (EDITOR_URL, 60.0, 1.0)]


class Adapter:
    """Labelled SAM adapter double retaining its loaded state on failed unload."""

    def __init__(self) -> None:
        self.error: BaseException | None = None
        self.unloads = 0

    def process_batch(self, items: Sequence[SamWorkItem]) -> tuple[SamResponse, ...]:
        raise AssertionError("no inference is permitted in this teardown test")

    def unload(self) -> None:
        self.unloads += 1
        if self.error is not None:
            raise self.error


@pytest.mark.parametrize("failure", [KeyboardInterrupt, SystemExit, OSError])
def test_sam_unload_attempts_every_dirty_owner_and_retains_failed_slot(
    failure: type[BaseException],
) -> None:
    adapters = {0: Adapter(), 1: Adapter()}
    config = Sam3ServiceConfig(
        max_image_bytes=1_000_000,
        max_request_body_bytes=1_100_000,
        max_queries_per_request=4,
        max_query_bytes=128,
        max_queue_size=4,
        max_batch_size=2,
        max_concurrent_requests=2,
        batch_window_seconds=0.05,
        request_deadline_seconds=2.0,
        worker_startup_timeout_seconds=2.0,
        max_image_pixels=16_777_216,
        worker_count=2,
        shutdown_timeout_seconds=17.25,
    )
    service = Sam3ManagedService(config, adapters.__getitem__)
    service._adapters.update(adapters)
    service._adapter_dirty.update(adapters)
    first_slot = next(iter(service._adapter_dirty))
    original = failure("labelled unload failure")
    adapters[first_slot].error = original
    try:
        expected = RuntimeError if failure is OSError else failure
        with pytest.raises(expected) as caught:
            service._unload_all()
        assert (caught.value.__cause__ if failure is OSError else caught.value) is original
        assert [adapter.unloads for adapter in adapters.values()] == [1, 1]
        assert service._adapter_dirty == {first_slot}
        assert service._adapters[first_slot] is adapters[first_slot]
    finally:
        adapters[first_slot].error = None
        service.close(timeout_seconds=17.25)
    assert not service._adapter_dirty


class ImmediateEvent(threading.Event):
    """Labelled completion wait with no real-time blocking in synthetic join tests."""

    def wait(self, timeout: float | None = None) -> bool:
        return self.is_set()


class Worker(threading.Thread):
    """Labelled thread double: never started; failed joins claim not alive."""

    def __init__(self) -> None:
        super().__init__()
        self.error: BaseException | None = None
        self.joins: list[float | None] = []
        self.done = ImmediateEvent()

    def join(self, timeout: float | None = None) -> None:
        self.joins.append(timeout)
        if self.error is not None:
            raise self.error
        self.done.set()

    def is_alive(self) -> bool:
        return False


@pytest.mark.parametrize("failure", [None, KeyboardInterrupt, SystemExit, OSError])
def test_scheduler_joins_all_workers_and_retains_unknown_join_state(
    failure: type[BaseException] | None,
) -> None:
    scheduler = ConcurrentBatchScheduler[int, int, int](
        lambda items: items,
        max_queue_size=2,
        max_batch_size=2,
        batch_window_seconds=0.0,
        worker_count=2,
        clock=lambda: 100.0,
    )
    workers = {Worker(), Worker()}
    scheduler._workers.update(workers)
    scheduler._worker_done.update({worker: worker.done for worker in workers})
    first = next(iter(scheduler._workers))
    assert isinstance(first, Worker)
    original = failure("labelled join failure") if failure else None
    first.error = original
    try:
        if original is None:
            scheduler.close(timeout_seconds=17.25)
            assert not scheduler._workers and not scheduler._unverified_workers
        else:
            expected = RuntimeError if failure is OSError else type(original)
            with pytest.raises(expected) as caught:
                scheduler.close(timeout_seconds=17.25)
            if failure is OSError:
                assert isinstance(caught.value.__cause__, ExceptionGroup)
                assert original in caught.value.__cause__.exceptions
            else:
                assert caught.value is original
            assert scheduler._workers == {first}
            assert scheduler._unverified_workers == {first}
            assert scheduler.snapshot().worker_count == 1
            assert scheduler._workers == {first}
        assert all(worker.joins == [17.25] for worker in workers)
    finally:
        first.error = None
        scheduler.close(timeout_seconds=17.25)
    assert scheduler.snapshot().worker_count == 0
    assert not scheduler._unverified_workers


def test_sam_close_lookup_interrupt_does_not_skip_remaining_adapters() -> None:
    original = KeyboardInterrupt("labelled close lookup interrupt")
    closed: list[int] = []

    class ClosingAdapter(Adapter):
        """Labelled adapter whose optional close lookup can be interrupted."""

        def __init__(self, slot: int) -> None:
            super().__init__()
            self.slot = slot
            self.lookup_error: BaseException | None = None

        @property
        def close(self) -> Callable[[], None]:
            if self.lookup_error is not None:
                raise self.lookup_error
            return lambda: closed.append(self.slot)

    config = Sam3ServiceConfig(
        max_image_bytes=1_000_000,
        max_request_body_bytes=1_100_000,
        max_queries_per_request=4,
        max_query_bytes=128,
        max_queue_size=4,
        max_batch_size=2,
        max_concurrent_requests=2,
        batch_window_seconds=0.05,
        request_deadline_seconds=2.0,
        worker_startup_timeout_seconds=2.0,
        max_image_pixels=16_777_216,
        worker_count=2,
        shutdown_timeout_seconds=17.25,
    )
    adapters = {0: ClosingAdapter(0), 1: ClosingAdapter(1)}
    service = Sam3ManagedService(config, adapters.__getitem__)
    service._adapters.update(adapters)
    adapters[0].lookup_error = original
    try:
        with pytest.raises(BaseException) as caught:
            service.close()
        assert closed == [1]
        assert caught.value is original
        assert service._adapters[0] is adapters[0]
    finally:
        adapters[0].lookup_error = None
        service.close()


def failure_graph(error: BaseException) -> list[BaseException]:
    """Walk identities, groups and chaining without assuming an acyclic graph."""
    found: list[BaseException] = []
    pending = [error]
    while pending:
        current = pending.pop()
        if any(current is existing for existing in found):
            continue
        found.append(current)
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)
        if current.__cause__ is not None:
            pending.append(current.__cause__)
        if current.__context__ is not None:
            pending.append(current.__context__)
    return found


def service_for(adapters: dict[int, Adapter]) -> Sam3ManagedService:
    count = len(adapters)
    service = Sam3ManagedService(
        Sam3ServiceConfig(
            max_image_bytes=1_000_000,
            max_request_body_bytes=1_100_000,
            max_queries_per_request=4,
            max_query_bytes=128,
            max_queue_size=count,
            max_batch_size=1,
            max_concurrent_requests=count,
            batch_window_seconds=0.0,
            request_deadline_seconds=2.0,
            worker_startup_timeout_seconds=2.0,
            max_image_pixels=16_777_216,
            worker_count=count,
            shutdown_timeout_seconds=17.25,
        ),
        adapters.__getitem__,
    )
    service._adapters.update(adapters)
    service._adapter_dirty.update(adapters)
    return service


@pytest.mark.parametrize("interrupt_type", [KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize("boundary", ["unload", "public_close", "close_lookup"])
def test_sam_mixed_failures_preserve_later_interrupt_and_every_error(
    interrupt_type: type[BaseException], boundary: str
) -> None:
    ordinary = OSError("first owned failure")
    interrupt = interrupt_type("later owned interrupt")
    calls: list[int] = []

    class MixedAdapter(Adapter):
        """Labelled optional-close lookup and unload failure injection."""

        def __init__(self, slot: int, error: BaseException) -> None:
            super().__init__()
            self.slot = slot
            self.error = error

        @property
        def close(self) -> Callable[[], None]:
            calls.append(self.slot)
            if boundary == "close_lookup" and self.error is not None:
                raise self.error
            return lambda: None

    adapters: dict[int, Adapter] = {0: MixedAdapter(0, ordinary), 1: MixedAdapter(1, interrupt)}
    service = service_for(adapters)
    try:
        with pytest.raises(interrupt_type) as caught:
            if boundary == "unload":
                service._unload_all()
            else:
                service.close()
        assert caught.value is interrupt
        assert ordinary in failure_graph(caught.value)
        assert all(adapter.unloads >= 1 for adapter in adapters.values())
        assert service._adapter_dirty == {0, 1}
        assert service._adapters == adapters
        if boundary == "close_lookup":
            assert sorted(calls) == [0, 1]
    finally:
        for adapter in adapters.values():
            adapter.error = None
        service.close()
    assert not service._adapter_cleanup


class SentinelLock(Protocol):
    """Only the real CPython sentinel operations used by the injection."""

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool: ...

    def release(self) -> None: ...

    def locked(self) -> bool: ...


@pytest.mark.skipif(
    sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12),
    reason="raw CPython 3.12 join boundary injection",
)
@pytest.mark.parametrize("interrupt_type", [KeyboardInterrupt, SystemExit])
def test_real_cpython_join_interrupt_cannot_release_blocked_scheduler_owner(
    monkeypatch: pytest.MonkeyPatch, interrupt_type: type[BaseException]
) -> None:
    entered = threading.Event()
    release = threading.Event()
    callback_returned = threading.Event()
    result: list[int] = []

    def process(items: tuple[int, ...]) -> tuple[int, ...]:
        entered.set()
        assert release.wait(timeout=5.0)
        callback_returned.set()
        return items

    scheduler = ConcurrentBatchScheduler[int, int, int](
        process, max_queue_size=1, max_batch_size=1, batch_window_seconds=0.0
    )
    caller = threading.Thread(
        target=lambda: result.append(scheduler.submit(7, key=0, timeout_seconds=5.0))
    )
    caller.start()
    worker: threading.Thread | None = None
    sentinel: SentinelLock | None = None
    original = interrupt_type("injected sentinel acquisition interrupt")
    try:
        assert entered.wait(timeout=2.0)
        worker = next(iter(scheduler._workers))
        done = scheduler._worker_done[worker]
        sentinel = cast(SentinelLock, worker._tstate_lock)  # type: ignore[attr-defined]

        class InterruptLock:
            """Inject only acquire; CPython's real exception handler does the rest."""

            def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
                raise original

            def locked(self) -> bool:
                assert sentinel is not None
                return sentinel.locked()

            def release(self) -> None:
                assert sentinel is not None
                sentinel.release()

        monkeypatch.setattr(worker, "_tstate_lock", InterruptLock())
        with pytest.raises(interrupt_type) as caught:
            scheduler.close(timeout_seconds=0.03)
        assert caught.value is original
        assert not worker.is_alive()  # Real CPython bookkeeping was corrupted.
        assert not callback_returned.is_set() and not done.is_set()
        with pytest.raises(RuntimeError, match="worker cleanup failed"):
            scheduler.close(timeout_seconds=0.03)
        snapshot = scheduler.snapshot()
        assert snapshot.active_batches == snapshot.worker_count == 1
        assert worker in scheduler._workers and worker in scheduler._unverified_workers
        assert not callback_returned.is_set()
    finally:
        # Restore the actual sentinel before releasing the blocked callback, so
        # teardown can join the native thread rather than its corrupted metadata.
        if worker is not None and sentinel is not None:
            if not sentinel.locked():
                assert sentinel.acquire(False)
            monkeypatch.setattr(worker, "_tstate_lock", sentinel)
            monkeypatch.setattr(worker, "_is_stopped", False)
        release.set()
        caller.join(timeout=2.0)
        if worker is not None:
            worker.join(timeout=2.0)
            assert not worker.is_alive()
        assert not caller.is_alive()
        scheduler.close(timeout_seconds=2.0)
    assert result == [7]
    assert scheduler.snapshot().worker_count == 0


@given(
    st.lists(st.sampled_from(["success", "ordinary", "keyboard", "exit"]), min_size=1, max_size=6)
)
def test_ordered_cleanup_outcomes_preserve_owners_interrupts_and_all_failures(
    outcomes: list[str],
) -> None:
    """The same ordered invariant exercises WP8, scheduler, and both SAM loops."""
    failures: list[BaseException | None] = []
    for index, outcome in enumerate(outcomes):
        failures.append(
            {
                "success": None,
                "ordinary": OSError(index),
                "keyboard": KeyboardInterrupt(index),
                "exit": SystemExit(index),
            }[outcome]
        )
    expected_interrupt = next(
        (error for error in failures if isinstance(error, (KeyboardInterrupt, SystemExit))), None
    )

    def verify(call: Callable[[], None]) -> None:
        # Earlier loops must not provide the failure evidence for this loop.
        for error in failures:
            if error is not None:
                error.__cause__ = None
                error.__context__ = None
        if all(error is None for error in failures):
            call()
            return
        with pytest.raises(BaseException) as caught:
            call()
        if expected_interrupt is not None:
            assert caught.value is expected_interrupt
        else:
            assert isinstance(caught.value, RuntimeError)
        graph = failure_graph(caught.value)
        assert all(error is None or error in graph for error in failures)

    events: list[float] = []
    session = ServiceSession(
        Launcher({}), Ports(), example_resources(), fixed_clock(), unit_free_reservation(specs())
    )
    children = [Child(error, events) for error in failures]
    spec = specs()[0]
    session._started = [(spec, child) for child in reversed(children)]
    try:
        verify(session.stop)
        assert len(events) == len(outcomes)
        assert [child for _, child in reversed(session._started)] == [
            child for child in children if child.error is not None
        ]
    finally:
        for child in children:
            child.error = None
        session.stop()

    scheduler = ConcurrentBatchScheduler[int, int, int](
        lambda items: items,
        max_queue_size=len(outcomes),
        max_batch_size=1,
        batch_window_seconds=0.0,
        worker_count=len(outcomes),
    )
    workers = {Worker() for _ in outcomes}
    scheduler._workers.update(workers)
    scheduler._worker_done.update({worker: worker.done for worker in workers})
    # Match the scheduler's actual owner traversal, rather than impose set order.
    ordered_workers = tuple(
        cast(Worker, worker) for worker in scheduler._workers | scheduler._unverified_workers
    )
    for worker, error in zip(ordered_workers, failures, strict=True):
        worker.error = error
    try:
        verify(lambda: scheduler.close(timeout_seconds=0.0))
        assert all(len(worker.joins) == 1 for worker in workers)
        assert scheduler._workers == {worker for worker in workers if worker.error is not None}
        assert scheduler.snapshot().worker_count == len(scheduler._workers)
    finally:
        for worker in workers:
            worker.error = None
        scheduler.close(timeout_seconds=0.0)

    for boundary in ("unload", "close_lookup"):
        calls: list[int] = []

        class OutcomeAdapter(Adapter):
            """Each owner records an attempt and retains state on failure."""

            def __init__(self, slot: int, boundary: str, calls: list[int]) -> None:
                super().__init__()
                self.slot = slot
                self.error = failures[slot]
                self.boundary = boundary
                self.calls = calls

            @property
            def close(self) -> Callable[[], None]:
                if self.boundary == "close_lookup":
                    self.calls.append(self.slot)
                    if self.error is not None:
                        raise self.error
                return lambda: None

        adapters: dict[int, Adapter] = {
            slot: OutcomeAdapter(slot, boundary, calls) for slot in range(len(outcomes))
        }
        service = service_for(adapters)
        # The dirty-set enumeration is the cleanup's traversal order.
        for slot, error in zip(tuple(service._adapter_dirty), failures, strict=True):
            adapters[slot].error = error
        try:
            verify(service._unload_all if boundary == "unload" else service.close)
            assert all(adapter.unloads >= 1 for adapter in adapters.values())
            assert service._adapter_dirty == {
                slot for slot, adapter in adapters.items() if adapter.error is not None
            }
            assert service._adapters == adapters
            if boundary == "close_lookup":
                assert sorted(calls) == list(range(len(outcomes)))
        finally:
            for adapter in adapters.values():
                adapter.error = None
            service.close()


def test_nested_base_exception_group_preserves_first_interrupt_without_loss() -> None:
    first = KeyboardInterrupt("first")
    last = SystemExit("last")
    ordinary = OSError("ordinary")
    errors = [BaseExceptionGroup("nested", [ordinary, first, last]), ValueError("outer")]
    with pytest.raises(KeyboardInterrupt) as caught:
        raise_cleanup_failures(errors, RuntimeError("cleanup"))
    assert caught.value is first
    assert all(error in failure_graph(first) for error in (ordinary, last, errors[1]))


def test_wp8_stop_and_probe_share_one_deadline_even_after_exhaustion() -> None:
    now = [0.0]
    events: list[tuple[str, float]] = []

    class SpendingChild(Child):
        def stop(self, timeout_seconds: float) -> bool:
            events.append(("stop", timeout_seconds))
            now[0] += timeout_seconds
            return True

    class SpendingPorts(Ports):
        def released(self, origin: str, timeout_seconds: float, poll_seconds: float) -> bool:
            events.append(("port", timeout_seconds))
            assert poll_seconds == 0.0
            return True

    session = ServiceSession(
        Launcher({}),
        SpendingPorts(),
        example_resources(service_stop_timeout_seconds=17.25, release_poll_interval_seconds=0.25),
        Clock(lambda: now[0], lambda: datetime(2026, 10, 7, tzinfo=UTC), lambda _s: None),
        unit_free_reservation(specs()),
    )
    session._started = [(spec, SpendingChild(None, [])) for spec in specs()]
    session.stop()
    assert events == [("stop", 17.25), ("port", 0.0), ("stop", 0.0), ("port", 0.0)]


@pytest.mark.parametrize("boundary", ["unload", "close"])
def test_sam_blocked_cleanup_retains_owner_without_renewing_deadline(boundary: str) -> None:
    entered = threading.Event()
    release = threading.Event()
    other_attempted = threading.Event()

    class BlockingAdapter(Adapter):
        def unload(self) -> None:
            entered.set()
            assert release.wait(timeout=5.0)
            super().unload()

        def close(self) -> None:
            if boundary == "close":
                self.unload()

    class OtherAdapter(Adapter):
        def unload(self) -> None:
            other_attempted.set()
            super().unload()

    adapters: dict[int, Adapter] = {0: BlockingAdapter(), 1: OtherAdapter()}
    service = service_for(adapters)
    started = time.monotonic()
    try:
        with pytest.raises(RuntimeError):
            if boundary == "unload":
                service._unload_all(deadline=started + 0.03)
            else:
                service.close(timeout_seconds=0.03)
        assert time.monotonic() - started < 1.0
        assert entered.wait(timeout=1.0) and other_attempted.wait(timeout=1.0)
        assert 0 in service._adapter_dirty
        assert service._adapters[0] is adapters[0]
        assert service._adapter_cleanup
        with pytest.raises(RuntimeError):
            service.close(timeout_seconds=0.0)
        assert service._adapter_cleanup  # Retry does not duplicate or forget running work.
    finally:
        release.set()
        service.close(timeout_seconds=2.0)
    assert not service._adapter_cleanup and not service._adapter_dirty


@given(
    st.lists(
        st.sampled_from([None, OSError, KeyboardInterrupt, SystemExit]), min_size=1, max_size=6
    )
)
def test_ordered_port_failures_preserve_all_owners_and_interrupts(
    failure_types: list[type[BaseException] | None],
) -> None:
    failures = [kind(index) if kind else None for index, kind in enumerate(failure_types)]
    attempted: list[int] = []

    class OutcomePorts(Ports):
        def released(self, origin: str, timeout_seconds: float, poll_seconds: float) -> bool:
            index = len(attempted)
            attempted.append(index)
            error = failures[index]
            if error is not None:
                raise error
            return True

    children = [Child(None, []) for _ in failures]
    session = ServiceSession(
        Launcher({}),
        OutcomePorts(),
        example_resources(),
        fixed_clock(),
        unit_free_reservation(specs()),
    )
    session._started = [(specs()[0], child) for child in reversed(children)]
    try:
        if any(error is not None for error in failures):
            with pytest.raises(BaseException) as caught:
                session.stop()
            first = next(
                (error for error in failures if isinstance(error, (KeyboardInterrupt, SystemExit))),
                None,
            )
            if first is not None:
                assert caught.value is first
            assert all(error is None or error in failure_graph(caught.value) for error in failures)
        else:
            session.stop()
        assert attempted == list(range(len(failures)))
        assert [child for _, child in reversed(session._started)] == [
            child for child, error in zip(children, failures, strict=True) if error is not None
        ]
    finally:
        session._ports = Ports()
        session.stop()


def test_scheduler_join_and_completion_wait_share_remaining_budget() -> None:
    now = [0.0]
    events: list[float] = []

    class SpendingEvent(ImmediateEvent):
        def wait(self, timeout: float | None = None) -> bool:
            assert timeout is not None
            events.append(timeout)
            now[0] += min(2.0, timeout)
            return self.is_set()

    class SpendingWorker(Worker):
        def __init__(self) -> None:
            super().__init__()
            self.done = SpendingEvent()

        def join(self, timeout: float | None = None) -> None:
            assert timeout is not None
            events.append(timeout)
            now[0] += min(7.0, timeout)
            self.done.set()

    scheduler = ConcurrentBatchScheduler[int, int, int](
        lambda items: items,
        max_queue_size=3,
        max_batch_size=1,
        batch_window_seconds=0.0,
        worker_count=3,
        clock=lambda: now[0],
    )
    workers = {SpendingWorker() for _ in range(3)}
    scheduler._workers.update(workers)
    scheduler._worker_done.update({worker: worker.done for worker in workers})
    scheduler.close(timeout_seconds=17.25)
    assert events == [17.25, 10.25, 8.25, 1.25, 0.0, 0.0]
    assert now[0] == 17.25
    assert not scheduler._workers


@pytest.mark.parametrize("timeout", [-1.0, float("nan"), float("inf"), True])
def test_sam_close_validates_timeout_before_changing_ownership(timeout: float) -> None:
    service = service_for({0: Adapter()})
    with pytest.raises(ValueError, match="finite and non-negative"):
        service.close(timeout_seconds=timeout)
    assert not service.closed and service._adapter_dirty == {0}
    service.close()


def test_sam_cleanup_construction_interrupt_attempts_remaining_owner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.sam3_service as sam_module

    original = KeyboardInterrupt("first cleanup construction")
    attempts: list[int] = []

    class FaultedCleanup(sam_module._AdapterCleanup):
        def __init__(self, operation: Callable[[], None]) -> None:
            attempts.append(len(attempts))
            if len(attempts) == 1:
                raise original
            super().__init__(operation)

    service = service_for({0: Adapter(), 1: Adapter()})
    with monkeypatch.context() as patch:
        patch.setattr(sam_module, "_AdapterCleanup", FaultedCleanup)
        with pytest.raises(KeyboardInterrupt) as caught:
            service._unload_all()
        assert caught.value is original
        assert attempts == [0, 1]
        assert len(service._adapter_dirty) == 1
    service.close()


def test_sam_interrupted_wait_attaches_completed_operation_failure_and_attempts_rest() -> None:
    import image_correction.sam3_service as sam_module

    ordinary = OSError("completed unload failed")
    interrupt = KeyboardInterrupt("cleanup wait interrupted")
    attempts: list[int] = []

    class InterruptedEvent(ImmediateEvent):
        def wait(self, timeout: float | None = None) -> bool:
            raise interrupt

    adapters = {0: Adapter(), 1: Adapter()}
    adapters[0].error = ordinary
    service = service_for(adapters)
    completed = sam_module._AdapterCleanup(lambda: None)
    completed.done = InterruptedEvent()
    completed.done.set()
    completed.error = ordinary
    # A labelled already-completed thread double supplies only join evidence.
    completed.thread = Worker()
    service._adapter_cleanup[("unload", 0)] = completed
    original_release = service._release_adapter

    def release(slot: int) -> None:
        attempts.append(slot)
        original_release(slot)

    service._release_adapter = release  # type: ignore[method-assign]
    try:
        with pytest.raises(KeyboardInterrupt) as caught:
            service._unload_all()
        assert caught.value is interrupt
        assert ordinary in failure_graph(interrupt)
        assert attempts == [1]
        assert service._adapter_dirty == {0}
        assert not service._adapter_cleanup
    finally:
        adapters[0].error = None
        service.close()


def test_sam_snapshot_interrupt_preserves_earlier_unload_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ordinary = OSError("owned unload failure")
    interrupt = SystemExit("snapshot interrupted")
    adapters = {0: Adapter(), 1: Adapter()}
    adapters[0].error = ordinary
    service = service_for(adapters)

    def interrupted_snapshot() -> None:
        raise interrupt

    try:
        with monkeypatch.context() as patch:
            patch.setattr(service, "snapshot", interrupted_snapshot)
            with pytest.raises(SystemExit) as caught:
                service.close()
            assert caught.value is interrupt
            assert ordinary in failure_graph(interrupt)
            assert adapters[1].unloads >= 1
            assert service._adapter_dirty == {0}
    finally:
        adapters[0].error = None
        service.close()


def test_sam_lease_release_failure_retains_dirty_slot_and_lease() -> None:
    original = KeyboardInterrupt("owned lease release interrupted")

    class Lease:
        """Labelled lease double, with no file/device allocation."""

        error: BaseException | None = original

        def release(self) -> None:
            if self.error is not None:
                raise self.error

    lease = Lease()
    service = service_for({0: Adapter(), 1: Adapter()})
    service._slot_leases[0] = cast(GpuLease, lease)
    try:
        with pytest.raises(KeyboardInterrupt) as caught:
            service._unload_all()
        assert caught.value is original
        assert service._adapter_dirty == {0}
        assert service._slot_leases[0] is cast(GpuLease, lease)
        assert service._adapters[1].unloads == 1  # type: ignore[attr-defined]
    finally:
        lease.error = None
        service.close()
    assert not service._slot_leases


def test_wp8_false_stop_and_port_results_each_have_failure_evidence() -> None:
    class UnknownChild(Child):
        def stop(self, timeout_seconds: float) -> bool:
            self.events.append(timeout_seconds)
            return False

    ports = Ports()
    ports.failures = {spec.readiness_base_url: False for spec in specs()}
    session = ServiceSession(
        Launcher({}), ports, example_resources(), fixed_clock(), unit_free_reservation(specs())
    )
    session._started = [(spec, UnknownChild(None, [])) for spec in specs()]
    try:
        with pytest.raises(InfrastructureStopError) as caught:
            session.stop()
        assert isinstance(caught.value.__cause__, ExceptionGroup)
        assert len(caught.value.__cause__.exceptions) == 4
        assert len(session._started) == 2
    finally:
        # These labelled owners have no native resources; replace their stop
        # operation with known successful doubles to exercise explicit release.
        session._started = [(spec, Child(None, [])) for spec, _ in session._started]
        ports.failures.clear()
        session.stop()


def test_wp8_native_port_wait_floor_cannot_renew_exhausted_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import image_correction.images_edit_qualification as qualification

    now = [0.0]
    probes: list[float] = []
    stops: list[float] = []

    class SpendingChild(Child):
        def stop(self, timeout_seconds: float) -> bool:
            stops.append(timeout_seconds)
            now[0] += timeout_seconds
            return True

    class NativeRelease(Ports):
        """Real project release loop with a labelled socket-boundary double."""

        def released(self, origin: str, timeout_seconds: float, poll_seconds: float) -> bool:
            return qualification.wait_for_port_release(8100, timeout_seconds, poll_seconds)[0]

    def probe(port: int, timeout_seconds: float, *, host: str = "127.0.0.1") -> str:
        probes.append(timeout_seconds)
        now[0] += timeout_seconds
        return "refused"

    clock = Clock(lambda: now[0], lambda: datetime(2026, 10, 7, tzinfo=UTC), lambda _s: None)
    monkeypatch.setattr(qualification, "time", clock)
    monkeypatch.setattr(qualification, "_probe_port", probe)
    session = ServiceSession(
        Launcher({}),
        NativeRelease(),
        example_resources(service_stop_timeout_seconds=17.25, release_poll_interval_seconds=0.25),
        clock,
        unit_free_reservation(specs()),
    )
    session._started = [(spec, SpendingChild(None, [])) for spec in specs()]
    session.stop()
    assert stops == [17.25, 0.0]
    assert probes == [0.0, 0.0] and now[0] == 17.25


# Attempts 4-5: exception-graph interrupt precedence (A3-S2), stale-consumer removal
# (A3-S1), nested causes (O-P3-2) and start-failure ownership. Ownership is an
# allowlist: only the owned work's own completion signal releases a record, a
# start() failure of any type keeps it, and every owner failure (construction, start,
# wait, operation, join) is collected per owner and flattened in owner order.


@pytest.mark.parametrize("link", ["cause", "context"])
@pytest.mark.parametrize("interrupt_type", [KeyboardInterrupt, SystemExit])
def test_wrapped_interrupt_precedes_later_direct_interrupt_and_keeps_every_failure(
    interrupt_type: type[BaseException], link: str
) -> None:
    wrapped = interrupt_type("wrapped first interrupt")
    other_type = SystemExit if interrupt_type is KeyboardInterrupt else KeyboardInterrupt
    later = other_type("later direct interrupt")
    ordinary = OSError("independent owner failure")
    wrapper = RuntimeError("leaf wrapper")
    if link == "cause":
        wrapper.__cause__ = wrapped
    else:
        wrapper.__context__ = wrapped
    with pytest.raises(BaseException) as caught:
        raise_cleanup_failures([ordinary, wrapper, later], RuntimeError("cleanup"))
    assert caught.value is wrapped
    graph = failure_graph(wrapped)
    assert all(error in graph for error in (ordinary, wrapper, later))


def test_suppressed_context_interrupt_is_still_an_interrupt() -> None:
    # ``raise ... from None`` only hides the context in tracebacks; the interrupt happened.
    interrupt = KeyboardInterrupt("hidden by display flag")
    wrapper = RuntimeError("wrapper")
    wrapper.__context__ = interrupt
    wrapper.__suppress_context__ = True
    with pytest.raises(BaseException) as caught:
        raise_cleanup_failures([wrapper], RuntimeError("cleanup"))
    assert caught.value is interrupt and wrapper in failure_graph(interrupt)


def test_failure_inspection_is_cycle_safe() -> None:
    first = OSError("first")
    second = OSError("second")
    interrupt = SystemExit("behind a chain cycle")
    first.__cause__ = second
    second.__cause__ = first
    second.__context__ = interrupt
    with pytest.raises(BaseException) as caught:
        raise_cleanup_failures([first], RuntimeError("cleanup"))
    assert caught.value is interrupt and first in failure_graph(interrupt)
    # A cycle with no interrupt takes the ordinary path and terminates.
    left = OSError("left")
    right = OSError("right")
    left.__cause__ = right
    right.__context__ = left
    with pytest.raises(RuntimeError) as ordinary:
        raise_cleanup_failures([left], RuntimeError("cleanup"))
    assert ordinary.value.__cause__ is left


@given(
    st.lists(
        st.sampled_from(
            [
                "success",
                "ordinary",
                "keyboard",
                "exit",
                "wrapped_keyboard",
                "wrapped_exit",
                "context_keyboard",
                "context_exit",
            ]
        ),
        min_size=1,
        max_size=6,
    )
)
def test_ordered_wrapped_and_direct_outcomes_choose_the_first_owner_interrupt(
    outcomes: list[str],
) -> None:
    errors: list[BaseException] = []
    interrupts: list[BaseException] = []
    expected: BaseException | None = None
    for index, outcome in enumerate(outcomes):
        if outcome == "success":
            continue
        if outcome == "ordinary":
            errors.append(OSError(index))
            continue
        interrupt: BaseException = (
            KeyboardInterrupt(index) if outcome.endswith("keyboard") else SystemExit(index)
        )
        interrupts.append(interrupt)
        if outcome.startswith("wrapped"):
            wrapper = RuntimeError(index)
            wrapper.__cause__ = interrupt
            errors.append(wrapper)
        elif outcome.startswith("context"):
            wrapper = RuntimeError(index)
            wrapper.__context__ = interrupt
            errors.append(wrapper)
        else:
            errors.append(interrupt)
        if expected is None:
            expected = interrupt
    if not errors:
        raise_cleanup_failures(errors, RuntimeError("cleanup"))
        return
    with pytest.raises(BaseException) as caught:
        raise_cleanup_failures(errors, RuntimeError("cleanup"))
    if expected is None:
        assert isinstance(caught.value, RuntimeError)
    else:
        assert caught.value is expected
    graph = failure_graph(caught.value)
    assert all(error in graph for error in (*errors, *interrupts))


@pytest.mark.parametrize("interrupt_type", [KeyboardInterrupt, SystemExit])
def test_real_sam_leaf_wrapped_interrupt_keeps_precedence_over_sibling_failure(
    interrupt_type: type[BaseException],
) -> None:
    original = interrupt_type("labelled native wait interruption")

    class ExitedProcess:
        """Labelled process double: already exited, its reap wait is interrupted."""

        def poll(self) -> int | None:
            return 0

        def wait(self, timeout: float | None = None) -> int:
            raise original

    # No child, pipe or log exists: only the real adapter's stop state machine runs.
    adapter = object.__new__(Sam3ProcessAdapter)
    adapter.__dict__.update(
        _state_lock=threading.RLock(),
        _process=ExitedProcess(),
        _cleanup_verified=False,
        _healthy=True,
        _closed=False,
        config=SimpleNamespace(kill_seconds=0.1),
    )
    sibling = Adapter()
    service = service_for({0: cast(Adapter, adapter), 1: sibling})
    try:
        with pytest.raises(BaseException) as caught:
            service._unload_all(deadline=time.monotonic() + 2.0)
        assert caught.value is original
        assert any(isinstance(error, Sam3AdapterError) for error in failure_graph(original))
        assert sibling.unloads == 1 and service._adapter_dirty == {0}
    finally:
        # Restore the double to a verified idle owner before final teardown.
        adapter.__dict__.update(_process=None, _cleanup_verified=True)
        service._unload_all(deadline=time.monotonic() + 2.0)
        service._scheduler.close(timeout_seconds=2.0)
    assert not service._adapter_cleanup


def test_nested_cleanup_aggregates_keep_every_failure_across_two_levels() -> None:
    inner_ordinary = OSError("inner ordinary failure")
    inner_interrupt = KeyboardInterrupt("fresh first interrupt")
    with pytest.raises(KeyboardInterrupt) as inner:
        raise_cleanup_failures([inner_ordinary, inner_interrupt], RuntimeError("inner cleanup"))
    assert inner.value is inner_interrupt
    outer_ordinary = ValueError("outer ordinary failure")
    with pytest.raises(KeyboardInterrupt) as outer:
        raise_cleanup_failures([inner.value, outer_ordinary], RuntimeError("outer cleanup"))
    assert outer.value is inner_interrupt
    graph = failure_graph(outer.value)
    assert inner_ordinary in graph and outer_ordinary in graph


def test_public_close_consumer_cannot_remove_a_newer_retained_operation() -> None:
    first_entered = threading.Event()
    first_release = threading.Event()
    second_entered = threading.Event()
    second_release = threading.Event()
    consumer_paused = threading.Event()
    resume_consumer = threading.Event()
    late = SystemExit("late failure of the newer close operation")

    class ClosingAdapter(Adapter):
        """Labelled adapter: call 1 blocks cleanly, call 2 blocks and then fails."""

        def __init__(self) -> None:
            super().__init__()
            self.close_calls = 0

        def close(self) -> None:
            self.close_calls += 1
            if self.close_calls == 1:
                first_entered.set()
                first_release.wait(timeout=5.0)
            elif self.close_calls == 2:
                second_entered.set()
                second_release.wait(timeout=5.0)
                raise late

    adapter = ClosingAdapter()
    service = service_for({0: adapter})
    outcomes: dict[str, str] = {}
    threads: list[threading.Thread] = []
    newer: sam_module._AdapterCleanup | None = None

    def close_in_thread(label: str, timeout: float) -> None:
        try:
            service.close(timeout_seconds=timeout)
            outcomes[label] = "success"
        except BaseException as error:
            outcomes[label] = type(error).__name__

    try:
        with pytest.raises(RuntimeError):
            service.close(timeout_seconds=0.0)
        assert first_entered.wait(timeout=2.0)
        older = service._adapter_cleanup[("close", 0)]
        first_release.set()
        assert older.done.wait(timeout=2.0)
        older.thread.join(timeout=2.0)
        real_join = older.thread.join

        def join_then_pause(timeout: float | None = None) -> None:
            # Labelled scheduling pause after the real join: the completed record has
            # been observed by this consumer but not yet removed from the map.
            real_join(timeout)
            if threading.current_thread().name == "older-consumer":
                consumer_paused.set()
                resume_consumer.wait(timeout=5.0)

        older.thread.join = join_then_pause  # type: ignore[method-assign]
        consumer = threading.Thread(
            target=close_in_thread, args=("older", 2.0), name="older-consumer"
        )
        late_closer = threading.Thread(target=close_in_thread, args=("newer", 0.2))
        threads = [consumer, late_closer]
        consumer.start()
        assert consumer_paused.wait(timeout=2.0)
        service.close(timeout_seconds=2.0)  # Another consumer removes the old record.
        late_closer.start()
        assert second_entered.wait(timeout=2.0)
        newer = service._adapter_cleanup[("close", 0)]
        assert newer is not older and not newer.done.is_set()
        resume_consumer.set()
        for thread in threads:
            thread.join(timeout=3.0)
            assert not thread.is_alive()
        assert outcomes == {"older": "success", "newer": "RuntimeError"}
        # The stale consumer must not delete the replacement owner.
        assert service._adapter_cleanup.get(("close", 0)) is newer
        second_release.set()
        newer.thread.join(timeout=2.0)
        assert newer.done.is_set() and newer.error is late
        with pytest.raises(BaseException) as caught:
            service.close(timeout_seconds=2.0)
        assert caught.value is late
        assert not service._adapter_cleanup
        service.close(timeout_seconds=2.0)
    finally:
        first_release.set()
        second_release.set()
        resume_consumer.set()
        for thread in threads:
            if thread.ident is not None:
                thread.join(timeout=3.0)
        if newer is not None:
            newer.thread.join(timeout=3.0)
        service.close(timeout_seconds=2.0)


def test_release_adapter_keeps_a_lease_installed_after_the_one_it_released() -> None:
    service = service_for({0: Adapter()})

    class NewerLease:
        """Labelled lease double that must survive the older release."""

        def release(self) -> None:
            raise AssertionError("the newer lease was never owned by this release")

    newer = NewerLease()

    class OlderLease:
        """Labelled lease double whose release lets a newer owner install itself."""

        def release(self) -> None:
            service._slot_leases[0] = cast(GpuLease, newer)

    service._slot_leases[0] = cast(GpuLease, OlderLease())
    service._release_adapter(0)
    assert service._slot_leases[0] is cast(GpuLease, newer)
    assert 0 not in service._adapter_dirty
    del service._slot_leases[0]  # The doubles hold no device or file resource.
    service.close(timeout_seconds=2.0)


class StartFaultThread(threading.Thread):
    """Labelled thread double for the two start() failure shapes CPython can produce."""

    def __init__(self, *, mode: str, error: BaseException, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self._mode = mode
        self._error = error

    def start(self) -> None:
        if self._mode == "native":
            # CPython leaves ident unset and the thread not started on this failure.
            raise self._error
        super().start()
        raise self._error  # The wait for the started thread was interrupted.


def faulted_cleanup_class(
    mode: str, error: BaseException, *, nth: int = 0
) -> type[sam_module._AdapterCleanup]:
    """Fault the start() of the nth operation constructed through the patched class."""

    constructed = [0]

    class FaultedStart(sam_module._AdapterCleanup):
        def __init__(self, operation: Callable[[], None]) -> None:
            super().__init__(operation)
            index = constructed[0]
            constructed[0] += 1
            if index == nth:
                self.thread = StartFaultThread(
                    mode=mode,
                    error=error,
                    target=self._run,
                    args=(operation,),
                    daemon=False,
                )

    return FaultedStart


class PreIdentGate:
    """One real thread that is launched but blocked before CPython sets its ident.

    The real ``Thread.start()`` runs; its acknowledgement wait raises ``error`` once the
    native thread demonstrably exists, so ``ident`` is still ``None`` at the raise. This
    uses the CPython 3.12 internals ``_bootstrap_inner`` and ``_started``; the recorded
    launch and ident observations make any other layout fail loudly, not pass vacuously.
    """

    def __init__(self, thread: threading.Thread, error: BaseException) -> None:
        self.thread = thread
        self.error = error
        self.launched = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()
        self.ident_at_raise: list[int | None] = []
        real_bootstrap = threading.Thread.__dict__["_bootstrap_inner"]
        gate = self

        class RaisingStarted(threading.Event):
            def wait(self, timeout: float | None = None) -> bool:
                gate.launched.wait(timeout=5.0)
                gate.ident_at_raise.append(gate.thread.ident)
                raise gate.error

        def bootstrap_inner() -> None:
            gate.launched.set()
            gate.release.wait(timeout=10.0)
            try:
                real_bootstrap(thread)
            finally:
                gate.finished.set()

        thread.__dict__.update(_bootstrap_inner=bootstrap_inner, _started=RaisingStarted())

    def settle(self) -> None:
        self.release.set()
        assert self.finished.wait(timeout=5.0)


def pre_ident_cleanup_class(
    error: BaseException, gates: list[PreIdentGate]
) -> type[sam_module._AdapterCleanup]:
    class PreIdentCleanup(sam_module._AdapterCleanup):
        def __init__(self, operation: Callable[[], None]) -> None:
            super().__init__(operation)
            if not gates:
                gates.append(PreIdentGate(self.thread, error))

    return PreIdentCleanup


def test_sam_native_start_failure_keeps_the_record_and_close_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = RuntimeError("can't start new thread")
    service = service_for({0: Adapter(), 1: Adapter()})
    with monkeypatch.context() as patch:
        patch.setattr(sam_module, "_AdapterCleanup", faulted_cleanup_class("native", error))
        with pytest.raises(RuntimeError) as caught:
            service._unload_all(deadline=time.monotonic() + 0.05)
    assert error in failure_graph(caught.value)
    retained = service._adapter_cleanup[("unload", 0)]
    assert retained.thread.ident is None and not retained.done.is_set()
    assert service._adapter_dirty == {0}  # The other owner was still attempted.
    # Nothing proves the operation owns no work, so cleanup never reports success.
    with pytest.raises(RuntimeError) as closed:
        service.close(timeout_seconds=0.05)
    assert any("unverified" in str(item) for item in failure_graph(closed.value))
    assert service._adapter_cleanup[("unload", 0)] is retained
    assert service._adapter_dirty == {0}
    # Test-owned teardown of the never-started double record.
    del service._adapter_cleanup[("unload", 0)]
    service.close(timeout_seconds=2.0)
    assert not service._adapter_dirty and not service._adapter_cleanup


def test_sam_interrupt_while_start_waits_keeps_the_record_until_its_own_completion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()
    interrupt = KeyboardInterrupt("interrupted start wait")

    class BlockingAdapter(Adapter):
        def unload(self) -> None:
            release.wait(timeout=5.0)
            super().unload()

    service = service_for({0: BlockingAdapter()})
    try:
        with monkeypatch.context() as patch:
            patch.setattr(
                sam_module, "_AdapterCleanup", faulted_cleanup_class("after_start", interrupt)
            )
            with pytest.raises(BaseException) as caught:
                service._unload_all(deadline=time.monotonic() + 0.03)
        assert caught.value is interrupt
        retained = service._adapter_cleanup[("unload", 0)]  # Still owned and running.
        assert not retained.done.is_set() and service._adapter_dirty == {0}
        with pytest.raises(RuntimeError) as closed:
            service.close(timeout_seconds=0.05)
        assert any("unverified" in str(item) for item in failure_graph(closed.value))
        assert service._adapter_cleanup[("unload", 0)] is retained
    finally:
        release.set()
    # Only the operation's own completion signal releases ownership.
    service._unload_all(deadline=time.monotonic() + 2.0)
    assert not service._adapter_dirty and ("unload", 0) not in service._adapter_cleanup
    service.close(timeout_seconds=2.0)
    assert not service._adapter_cleanup


@pytest.mark.parametrize("failure", ["native", "interrupt"])
def test_scheduler_start_failure_withdraws_the_request_and_keeps_the_worker_record(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    real_start = threading.Thread.start
    error: BaseException = (
        RuntimeError("can't start new thread")
        if failure == "native"
        else KeyboardInterrupt("interrupted start wait")
    )
    armed = [True]
    processed: list[tuple[int, ...]] = []

    def process(items: tuple[int, ...]) -> tuple[int, ...]:
        processed.append(items)
        return items

    def start(self: threading.Thread) -> None:
        if self.name.startswith("inference-batch") and armed:
            armed.clear()
            if failure == "native":
                raise error  # CPython leaves a native failure's thread unstarted.
            real_start(self)
            raise error
        real_start(self)

    monkeypatch.setattr(threading.Thread, "start", start)
    scheduler = ConcurrentBatchScheduler[int, int, int](
        process, max_queue_size=2, max_batch_size=1, batch_window_seconds=0.0
    )
    try:
        with pytest.raises(type(error)) as caught:
            scheduler.submit(1, key=0, timeout_seconds=1.0)
        assert caught.value is error
        snapshot = scheduler.snapshot()
        assert snapshot.queue_depth == 0 and snapshot.rejected == 1
        if failure == "native":
            assert snapshot.worker_count == 1  # An unproven start keeps its record.
            # Nothing can ever run a later request, so it is refused at once instead of
            # waiting out its deadline (Opus final review F1).
            assert scheduler.restart_required
            started = time.monotonic()
            with pytest.raises(ServiceBusyError, match="restart"):
                scheduler.submit(2, key=0, timeout_seconds=30.0)
            assert time.monotonic() - started < 5.0
            assert scheduler.snapshot().admitted == 1
            with pytest.raises(RuntimeError):
                scheduler.close(timeout_seconds=0.1)
            assert scheduler.snapshot().worker_count == 1
            assert processed == []
        else:
            # The started worker proves completion itself, then the scheduler recovers.
            assert not scheduler.restart_required
            assert scheduler.submit(2, key=0, timeout_seconds=2.0) == 2
    finally:
        if failure == "native":
            # Test-owned teardown of the never-started double record.
            with scheduler._condition:
                scheduler._workers.clear()
                scheduler._unverified_workers.clear()
                scheduler._worker_done.clear()
        scheduler.close(timeout_seconds=2.0)
    assert scheduler.snapshot().worker_count == 0


def clear_never_started_workers(scheduler: ConcurrentBatchScheduler[Any, Any, Any]) -> None:
    """Test-owned teardown of never-started double records (production never drops them)."""

    with scheduler._condition:
        for worker in tuple(scheduler._workers | scheduler._unverified_workers):
            if worker.ident is None:
                scheduler._workers.discard(worker)
                scheduler._unverified_workers.discard(worker)
                scheduler._worker_done.pop(worker, None)


def native_start_failure_on(monkeypatch: pytest.MonkeyPatch, *, nth: int) -> list[RuntimeError]:
    """Fail the nth scheduler worker start natively (CPython leaves it unstarted)."""

    real_start = threading.Thread.start
    seen = [0]
    raised: list[RuntimeError] = []

    def start(self: threading.Thread) -> None:
        if self.name.startswith("inference-batch"):
            index = seen[0]
            seen[0] += 1
            if index == nth:
                raised.append(RuntimeError("can't start new thread"))
                raise raised[-1]
        real_start(self)

    monkeypatch.setattr(threading.Thread, "start", start)
    return raised


def test_scheduler_with_a_live_worker_still_refuses_work_after_a_failed_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two workers: the first starts, the second fails. Serving on at silently reduced
    # capacity would hide the restart-required state, so every later request is refused.
    raised = native_start_failure_on(monkeypatch, nth=1)
    scheduler = ConcurrentBatchScheduler[int, int, int](
        lambda items: items,
        max_queue_size=4,
        max_batch_size=1,
        batch_window_seconds=0.0,
        worker_count=2,
    )
    try:
        with pytest.raises(RuntimeError) as caught:
            scheduler.submit(1, key=0, timeout_seconds=2.0)
        assert caught.value is raised[0]
        assert scheduler.restart_required
        snapshot = scheduler.snapshot()
        assert snapshot.queue_depth == 0 and snapshot.rejected == 1
        for item in (2, 3):
            with pytest.raises(ServiceBusyError, match="restart"):
                scheduler.submit(item, key=0, timeout_seconds=30.0)
        assert scheduler.snapshot().admitted == 1
    finally:
        clear_never_started_workers(scheduler)
        scheduler.close(timeout_seconds=2.0)
    assert scheduler.snapshot().worker_count == 0


def test_scheduler_start_failure_refuses_every_queued_request_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A request already queued when a later start fails gets the refusal, not a wait
    # until its own deadline. Queue it while no worker can take it, then fail the start.
    scheduler = ConcurrentBatchScheduler[int, int, int](
        lambda items: items,
        max_queue_size=4,
        max_batch_size=1,
        batch_window_seconds=0.0,
    )
    queued: Future[int] = Future()
    with scheduler._condition:
        scheduler._pending.append(_Pending(7, 0, 0.0, time.monotonic() + 30.0, queued))
        scheduler._admitted += 1
    raised = native_start_failure_on(monkeypatch, nth=0)
    try:
        with pytest.raises(RuntimeError) as caught:
            scheduler.submit(8, key=0, timeout_seconds=30.0)
        assert caught.value is raised[0]
        error = queued.exception(timeout=0)
        assert isinstance(error, ServiceBusyError) and "restart" in str(error)
        snapshot = scheduler.snapshot()
        assert snapshot.queue_depth == 0 and snapshot.rejected == 2
    finally:
        clear_never_started_workers(scheduler)
        scheduler.close(timeout_seconds=2.0)


def test_sam_health_reports_a_scheduler_that_needs_a_restart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = service_for({0: Adapter()})
    assert service.lifecycle_snapshot()["healthy"] is True
    raised = native_start_failure_on(monkeypatch, nth=0)
    try:
        with pytest.raises(RuntimeError) as caught:
            service._scheduler.submit(
                cast(SamWorkItem, object()), key="sam3-transformers-v0.1", timeout_seconds=2.0
            )
        assert caught.value is raised[0]
        assert service.lifecycle_snapshot()["healthy"] is False
        with pytest.raises(ServiceBusyError, match="restart"):
            service._scheduler.submit(
                cast(SamWorkItem, object()), key="sam3-transformers-v0.1", timeout_seconds=30.0
            )
    finally:
        clear_never_started_workers(service._scheduler)
        service.close(timeout_seconds=2.0)


def test_scheduler_start_ownership_keeps_every_record_until_its_own_completion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_start = threading.Thread.start
    mode = ["native"]

    def start(self: threading.Thread) -> None:
        if self.name.startswith("inference-batch") and mode:
            if mode.pop() == "native":
                raise RuntimeError("can't start new thread")
            real_start(self)
            raise KeyboardInterrupt("interrupted start wait")
        real_start(self)

    monkeypatch.setattr(threading.Thread, "start", start)
    scheduler = ConcurrentBatchScheduler[int, int, int](
        lambda items: items,
        max_queue_size=2,
        max_batch_size=1,
        batch_window_seconds=0.0,
        worker_count=2,
    )
    with scheduler._condition:  # Hold the lock so a started worker cannot finish early.
        with pytest.raises(RuntimeError):
            scheduler._ensure_workers_locked()
        assert len(scheduler._workers) == 1 and len(scheduler._worker_done) == 1
        (never_started,) = scheduler._workers
        assert never_started.ident is None
        mode.append("interrupt")
        with pytest.raises(KeyboardInterrupt):
            scheduler._ensure_workers_locked()
        assert len(scheduler._workers) == 2 and len(scheduler._worker_done) == 2
    try:
        with pytest.raises(RuntimeError):
            scheduler.close(timeout_seconds=0.2)
        # The started worker signalled completion itself; the never-started one is owned.
        assert scheduler._workers == {never_started}
        assert scheduler.snapshot().worker_count == 1
    finally:
        with scheduler._condition:  # Test-owned teardown of the never-started double.
            scheduler._workers.clear()
            scheduler._unverified_workers.clear()
            scheduler._worker_done.clear()
        scheduler.close(timeout_seconds=2.0)
    assert scheduler.snapshot().worker_count == 0


@pytest.mark.parametrize("error_type", [RuntimeError, MemoryError, OSError])
def test_scheduler_pre_ident_start_wait_error_keeps_the_launched_worker_record(
    monkeypatch: pytest.MonkeyPatch, error_type: type[Exception]
) -> None:
    # A4-S1: an ordinary exception from the start wait follows a real native launch, so a
    # missing ident is no evidence of a failed launch and must not release the record.
    error = error_type("ordinary start-wait failure")
    real_start = threading.Thread.start
    gates: list[PreIdentGate] = []
    processed: list[tuple[int, ...]] = []

    def process(items: tuple[int, ...]) -> tuple[int, ...]:
        processed.append(items)
        return items

    def start(self: threading.Thread) -> None:
        if self.name.startswith("inference-batch") and not gates:
            gates.append(PreIdentGate(self, error))
        real_start(self)

    monkeypatch.setattr(threading.Thread, "start", start)
    scheduler = ConcurrentBatchScheduler[int, int, int](
        process, max_queue_size=2, max_batch_size=1, batch_window_seconds=0.0
    )
    try:
        with pytest.raises(BaseException) as caught:
            scheduler.submit(1, key=0, timeout_seconds=1.0)
        assert caught.value is error
        assert gates and gates[0].launched.is_set() and gates[0].ident_at_raise == [None]
        snapshot = scheduler.snapshot()
        assert snapshot.queue_depth == 0 and snapshot.rejected == 1
        assert snapshot.worker_count == 1  # The launched, pre-ident worker is still owned.
        with pytest.raises(BaseException) as closed:
            scheduler.close(timeout_seconds=0.1)
        assert isinstance(closed.value, RuntimeError)
        assert scheduler.snapshot().worker_count == 1 and processed == []
    finally:
        for gate in gates:
            gate.settle()
        scheduler.close(timeout_seconds=2.0)
    assert scheduler.snapshot().worker_count == 0


@pytest.mark.parametrize("error_type", [RuntimeError, MemoryError, OSError])
def test_sam_pre_ident_start_wait_error_keeps_the_record_and_the_late_interrupt(
    monkeypatch: pytest.MonkeyPatch, error_type: type[Exception]
) -> None:
    # A4-S1 at the SAM site, including the late interrupt the launched operation raises.
    error = error_type("ordinary start-wait failure")
    late = SystemExit("late failure of the launched close operation")
    closes: list[int] = []

    class LateClosing(Adapter):
        def close(self) -> None:
            closes.append(1)
            if len(closes) == 1:
                raise late

    service = service_for({0: LateClosing()})
    gates: list[PreIdentGate] = []
    try:
        with monkeypatch.context() as patch:
            patch.setattr(sam_module, "_AdapterCleanup", pre_ident_cleanup_class(error, gates))
            with pytest.raises(BaseException) as first:
                service.close(timeout_seconds=0.3)
        assert not isinstance(first.value, (KeyboardInterrupt, SystemExit))
        assert error in failure_graph(first.value)
        gate = gates[0]
        assert gate.launched.is_set() and gate.ident_at_raise == [None]
        record = service._adapter_cleanup[("close", 0)]
        assert record.thread is gate.thread and not record.done.is_set()
        with pytest.raises(BaseException) as second:
            service.close(timeout_seconds=0.1)
        assert isinstance(second.value, RuntimeError)
        assert service._adapter_cleanup[("close", 0)] is record and not closes
        gate.settle()
        assert record.done.is_set() and record.error is late
        with pytest.raises(BaseException) as late_close:
            service.close(timeout_seconds=2.0)
        assert late_close.value is late  # The lost interrupt surfaces by identity.
        assert not service._adapter_cleanup
        service.close(timeout_seconds=2.0)
    finally:
        for gate in gates:
            gate.settle()


@pytest.mark.parametrize("interrupt_type", [KeyboardInterrupt, SystemExit])
def test_sam_public_close_first_owner_interrupt_wins_over_a_later_start_failure(
    monkeypatch: pytest.MonkeyPatch, interrupt_type: type[BaseException]
) -> None:
    # A4-S2: owner 0 fails with an interrupt, owner 1's start fails with an exception that
    # carries a different interrupt; collection phase must not change owner order.
    other_type = SystemExit if interrupt_type is KeyboardInterrupt else KeyboardInterrupt
    first = interrupt_type("owner 0 close interrupt")
    second = other_type("interrupt carried by owner 1 start failure")
    start_failure = RuntimeError("can't start new thread")
    start_failure.__cause__ = second
    closes: list[int] = []

    class InterruptedClose(Adapter):
        def close(self) -> None:
            closes.append(1)
            if len(closes) == 1:
                raise first

    service = service_for({0: InterruptedClose(), 1: Adapter()})
    with monkeypatch.context() as patch:
        patch.setattr(
            sam_module, "_AdapterCleanup", faulted_cleanup_class("native", start_failure, nth=1)
        )
        with pytest.raises(BaseException) as caught:
            service.close(timeout_seconds=0.3)
    try:
        assert caught.value is first
        graph = failure_graph(first)
        assert start_failure in graph and second in graph
        assert service._adapter_cleanup[("close", 1)].thread.ident is None
    finally:
        service._adapter_cleanup.pop(("close", 1), None)  # Test-owned never-started double.
    service.close(timeout_seconds=2.0)


@pytest.mark.parametrize("interrupt_type", [KeyboardInterrupt, SystemExit])
def test_sam_public_close_first_owner_interrupt_wins_over_a_later_construction_failure(
    monkeypatch: pytest.MonkeyPatch, interrupt_type: type[BaseException]
) -> None:
    # Sibling of A4-S2: a construction failure is observed before any wait, yet it must
    # not outrank an earlier owner's operation interrupt.
    other_type = SystemExit if interrupt_type is KeyboardInterrupt else KeyboardInterrupt
    first = interrupt_type("owner 0 close interrupt")
    later = other_type("owner 1 construction interrupt")
    closes: list[int] = []
    constructed = [0]

    class InterruptedClose(Adapter):
        def close(self) -> None:
            closes.append(1)
            if len(closes) == 1:
                raise first

    class FaultedConstruction(sam_module._AdapterCleanup):
        def __init__(self, operation: Callable[[], None]) -> None:
            constructed[0] += 1
            if constructed[0] == 2:
                raise later
            super().__init__(operation)

    service = service_for({0: InterruptedClose(), 1: Adapter()})
    with monkeypatch.context() as patch:
        patch.setattr(sam_module, "_AdapterCleanup", FaultedConstruction)
        with pytest.raises(BaseException) as caught:
            service.close(timeout_seconds=0.3)
    assert caught.value is first and later in failure_graph(first)
    service.close(timeout_seconds=2.0)


COLLECTOR_KINDS = [
    "ok",
    "op_ordinary",
    "op_keyboard",
    "op_exit",
    "native_keyboard",
    "native_exit",
    "construction_keyboard",
    "construction_exit",
]


class SettlingThread(threading.Thread):
    """Labelled double: real start, then its instantaneous owned operation settles."""

    def __init__(self, settled: threading.Event, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._settled = settled

    def start(self) -> None:
        super().start()
        self._settled.wait(timeout=5.0)


@given(st.lists(st.sampled_from(COLLECTOR_KINDS), min_size=1, max_size=4))
def test_production_collector_flattens_every_owner_failure_in_owner_order(
    kinds: list[str],
) -> None:
    injected: list[BaseException | None] = []
    interrupts: list[BaseException | None] = []
    operations: list[tuple[int, Callable[[], None]]] = []
    for slot, kind in enumerate(kinds):
        interrupt: BaseException | None = None
        if kind.endswith("keyboard"):
            interrupt = KeyboardInterrupt(slot)
        elif kind.endswith("exit"):
            interrupt = SystemExit(slot)
        error: BaseException | None
        if kind == "ok":
            error = None
        elif kind == "op_ordinary":
            error = OSError(slot)
        elif kind.startswith("native"):
            error = RuntimeError(slot)
            error.__cause__ = interrupt
        else:
            error = interrupt
        injected.append(error)
        interrupts.append(interrupt)

        def operation(error: BaseException | None = error, kind: str = kind) -> None:
            if kind.startswith("op_") and error is not None:
                raise error

        operations.append((slot, operation))

    constructed = [0]

    class FaultedCleanup(sam_module._AdapterCleanup):
        def __init__(self, operation: Callable[[], None]) -> None:
            index = constructed[0]
            constructed[0] += 1
            kind, error = kinds[index], injected[index]
            if kind.startswith("construction"):
                assert error is not None
                raise error
            super().__init__(operation)
            if kind.startswith("native"):
                assert error is not None
                self.thread = StartFaultThread(
                    mode="native", error=error, target=self._run, args=(operation,)
                )
            else:
                self.thread = SettlingThread(self.done, target=self._run, args=(operation,))

    service = service_for({slot: Adapter() for slot in range(len(kinds))})
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sam_module, "_AdapterCleanup", FaultedCleanup)
        errors = service._cleanup_operations("close", operations, time.monotonic() + 0.02)
    graph = [item for error in errors for item in failure_graph(error)]
    for error in injected:
        assert error is None or any(error is item for item in graph)
    expected = next((item for item in interrupts if item is not None), None)
    if expected is None:
        assert not any(isinstance(item, (KeyboardInterrupt, SystemExit)) for item in graph)
    else:
        with pytest.raises(BaseException) as caught:
            raise_cleanup_failures(errors, RuntimeError("cleanup"))
        assert caught.value is expected
    for key, record in tuple(service._adapter_cleanup.items()):
        assert record.thread.ident is None  # Only never-started doubles stay owned.
        del service._adapter_cleanup[key]


def test_worker_restart_failure_still_completes_ownership_and_notifies_waiters() -> None:
    restart_error = RuntimeError("worker restart failed")
    scheduler = ConcurrentBatchScheduler[int, int, int](
        lambda items: items, max_queue_size=2, max_batch_size=1, batch_window_seconds=0.0
    )

    def failing_restart() -> None:
        raise restart_error

    # Labelled doubles: no worker body runs, a queued request makes the exit restart.
    scheduler._worker = lambda: None  # type: ignore[method-assign]
    scheduler._ensure_workers_locked = failing_restart  # type: ignore[method-assign]
    scheduler._pending.append(_Pending[int, int, int](1, 0, 0.0, 10.0, Future[int]()))
    waiting = threading.Event()
    woken: list[bool] = []

    def waiter() -> None:
        with scheduler._condition:
            waiting.set()
            woken.append(scheduler._condition.wait(timeout=3.0))

    thread = threading.Thread(target=waiter)
    thread.start()
    try:
        assert waiting.wait(timeout=2.0)
        done = threading.Event()
        with pytest.raises(RuntimeError) as caught:
            scheduler._run_worker(done)
        assert caught.value is restart_error and done.is_set()
    finally:
        thread.join(timeout=5.0)
    assert woken == [True]  # Notified by the failing restart, not by the wait timeout.
