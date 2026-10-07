"""CPU teardown regressions with labelled child, port and adapter doubles only."""

from __future__ import annotations

import io
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

import image_correction.wp8_live_runtime as runtime
from image_correction.concurrency import ConcurrentBatchScheduler
from image_correction.sam3_contracts import SamResponse, SamWorkItem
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
    session = ServiceSession(Launcher({}), ports, example_resources(), fixed_clock())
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
        with pytest.raises(RuntimeError, match="adapter cleanup failed") as caught:
            service._unload_all()
        assert caught.value.__cause__ is original
        assert [adapter.unloads for adapter in adapters.values()] == [1, 1]
        assert service._adapter_dirty == {first_slot}
        assert service._adapters[first_slot] is adapters[first_slot]
    finally:
        adapters[first_slot].error = None
        service.close(timeout_seconds=17.25)
    assert not service._adapter_dirty


class Worker(threading.Thread):
    """Labelled thread double: never started; failed joins claim not alive."""

    def __init__(self) -> None:
        super().__init__()
        self.error: BaseException | None = None
        self.joins: list[float | None] = []

    def join(self, timeout: float | None = None) -> None:
        self.joins.append(timeout)
        if self.error is not None:
            raise self.error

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
            assert (caught.value.__cause__ if failure is OSError else caught.value) is original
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
        assert isinstance(caught.value, RuntimeError)
        assert caught.value.__cause__ is original
        assert service._adapters[0] is adapters[0]
    finally:
        adapters[0].lookup_error = None
        service.close()
