"""Offline plan-runner contracts with labelled process doubles."""

from __future__ import annotations

import contextlib
import json
import subprocess
import tempfile
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction import vast_host

ROOT = Path(__file__).resolve().parents[2]
HOSTS = ("l40s-host.json", "rtx5090-host.json")
EVENT_WAIT_SECONDS = 30


# L40S-only plan minutes: the scoped render (6, f139e196) and the Qwen HTTP qualification
# `plan-qwen-http` (20, 700ec636) that the selected L40S reference editor requires.
@pytest.mark.parametrize(("host", "host_only_minutes"), [(HOSTS[0], 6 + 20), (HOSTS[1], 0)])
@pytest.mark.parametrize(
    ("jobs", "fetch_minutes", "total"), [(0, 22, 430), (1, 68, 476), (2, 36, 444)]
)
def test_committed_fetch_estimate_matches_execution(
    host: str,
    host_only_minutes: int,
    jobs: int,
    fetch_minutes: int,
    total: int,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    host_path = ROOT / "configs/vast" / host
    if jobs:
        raw = json.loads(host_path.read_bytes())
        raw["fetch_jobs"] = jobs
        host_path = tmp_path / host
        host_path.write_text(json.dumps(raw), encoding="utf-8")
    profile = vast_host.load_host_profile(host_path)
    assert profile.fetch_jobs == jobs
    steps = tuple(
        replace(step, requires_credentials=())
        for step in profile.steps
        if step.parallel_group == "fetch"
    )
    capacity = jobs or len(steps)
    slots_filled = threading.Event()
    lock = threading.Lock()
    active: set[str] = set()
    peak = 0
    launched: list[str] = []
    completed_before_overlap: list[str] = []

    class ProcessDouble:
        def __init__(self, step_id: str) -> None:
            self.step_id = step_id

        def wait(self, timeout: float) -> int:
            assert timeout == next(
                s.timeout_minutes * 60 for s in steps if s.step_id == self.step_id
            )
            met_capacity = slots_filled.wait(2)
            with lock:
                if not met_capacity:
                    completed_before_overlap.append(self.step_id)
                active.remove(self.step_id)
            return 0

    def popen(argv: list[str], **kwargs: Any) -> Any:
        nonlocal peak
        step_id = argv[argv.index("--only") + 1]
        assert kwargs["start_new_session"] is True
        kwargs["stdout"].write(step_id.encode("ascii"))
        launched.append(step_id)
        with lock:
            active.add(step_id)
            peak = max(peak, len(active))
            if peak == capacity:
                slots_filled.set()
        return ProcessDouble(step_id)

    assert vast_host.main(["steps", "--host-profile", str(host_path)]) == 0
    assert (
        f"total estimate: {total + host_only_minutes} min "
        f"(deadline {profile.session.deadline_minutes:.0f} min, "
        f"{profile.session.finish_reserve_minutes:.0f} min kept"
    ) in capsys.readouterr().out
    assert vast_host.total_minutes(steps, fetch_jobs=profile.fetch_jobs) == fetch_minutes
    results = vast_host.run_plan(
        profile,
        tmp_path,
        tmp_path,
        steps=steps,
        context={"host_profile": host},
        physical_mib=46068,
        dry_run=False,
        popen=popen,
        ignore_unselected_dependencies=True,
    )

    assert launched == [step.step_id for step in steps]
    assert completed_before_overlap == []
    assert peak == capacity
    assert [result.step_id for result in results] == launched
    assert all(result.outcome == "passed" for result in results)
    assert all(
        (tmp_path / f"{step_id}.log").read_text(encoding="utf-8") == step_id for step_id in launched
    )


@pytest.mark.parametrize("invalid", [None, -1, True, 1.5, "2"])
def test_fetch_jobs_refuses_missing_or_invalid_limit(invalid: object) -> None:
    raw = json.loads((ROOT / "configs/vast" / HOSTS[0]).read_bytes())
    if invalid is None:
        del raw["fetch_jobs"]
    else:
        raw["fetch_jobs"] = invalid
    with pytest.raises(vast_host.VastHostError, match="fetch_jobs"):
        vast_host.parse_host_profile(raw)


@pytest.mark.parametrize(
    "change",
    [
        {"gpu": True},
        {"parallel_group": "other"},
        {"phase": "plan"},
        {"depends_on": ["artifacts-vlm"]},
    ],
)
def test_fetch_group_refuses_unsupported_members(change: dict[str, object]) -> None:
    raw = json.loads((ROOT / "configs/vast" / HOSTS[0]).read_bytes())
    step = next(step for step in raw["steps"] if step["id"] == "artifacts-sam3")
    step.update(change)
    with pytest.raises(vast_host.VastHostError, match="parallel_group"):
        vast_host.parse_host_profile(raw)


def _run_with_doubles(
    tmp_path: Path,
    steps: Sequence[vast_host.StepSpec],
    popen: Callable[..., Any],
    *,
    jobs: int = 2,
    deadline: vast_host.DeadlineGuard | None = None,
    cut_ids: frozenset[str] = frozenset(),
) -> list[vast_host.StepResult]:
    profile = vast_host.load_host_profile(ROOT / "configs/vast" / HOSTS[0])
    return vast_host.run_plan(
        replace(profile, fetch_jobs=jobs),
        tmp_path,
        tmp_path,
        steps=steps,
        context={},
        physical_mib=46068,
        dry_run=False,
        popen=popen,
        deadline=deadline,
        cut_ids=cut_ids,
    )


def _fetches() -> tuple[vast_host.StepSpec, ...]:
    profile = vast_host.load_host_profile(ROOT / "configs/vast" / HOSTS[0])
    return tuple(
        replace(step, command=(step.step_id,), depends_on=(), requires_credentials=())
        for step in profile.steps
        if step.parallel_group == "fetch"
    )


def _track_fetch_waits(monkeypatch: pytest.MonkeyPatch) -> dict[str, Future[Any]]:
    waits: dict[str, Future[Any]] = {}

    class TrackingExecutor(ThreadPoolExecutor):
        def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
            future = super().submit(fn, *args, **kwargs)
            owner = getattr(fn, "__self__", None)
            if isinstance(owner, vast_host._RunningFetch) and fn == owner.wait:
                waits[owner.step.step_id] = future
            return future

    monkeypatch.setattr(vast_host, "ThreadPoolExecutor", TrackingExecutor)
    return waits


@pytest.mark.parametrize("check", ["deadline", "file", "approval"])
def test_failure_during_admission_preparation_blocks_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, check: str
) -> None:
    blocking, candidate, pending = _fetches()[:3]
    waits = _track_fetch_waits(monkeypatch)
    fail = threading.Event()
    launched: list[str] = []
    input_name = "prepared-input"
    (tmp_path / input_name).touch()

    def release_failure() -> None:
        fail.set()
        assert waits[blocking.step_id].result(EVENT_WAIT_SECONDS)[0] == 1

    def refusal(_guard: vast_host.DeadlineGuard, step: vast_host.StepSpec) -> None:
        if step == candidate:
            release_failure()

    resolve_in_root = vast_host.resolve_in_root

    def resolve(root: Path, relative: str) -> Path:
        if relative == input_name:
            release_failure()
        return resolve_in_root(root, relative)

    if check == "deadline":
        monkeypatch.setattr(vast_host.DeadlineGuard, "refusal", refusal)
    else:
        monkeypatch.setattr(vast_host, "resolve_in_root", resolve)
        if check == "file":
            candidate = replace(candidate, requires_files=(input_name,))
        else:
            candidate = replace(candidate, requires_source_approvals=(input_name,))

    class ProcessDouble:
        def __init__(self, step_id: str) -> None:
            self.step_id = step_id

        def wait(self, timeout: float) -> int:
            if self.step_id == blocking.step_id:
                assert fail.wait(EVENT_WAIT_SECONDS)
                return 1
            return 0

    def popen(argv: list[str], **_kwargs: object) -> ProcessDouble:
        launched.append(argv[0])
        return ProcessDouble(argv[0])

    monkeypatch.setattr(vast_host, "terminate_process_group", lambda *_args, **_kwargs: None)
    results = _run_with_doubles(
        tmp_path,
        (blocking, candidate, pending),
        popen,
        deadline=vast_host.DeadlineGuard(0, 480, clock=lambda: 0),
    )

    assert launched == [blocking.step_id]
    reason = f"blocking_step_{blocking.step_id}_failed"
    assert [(item.step_id, item.outcome, item.reason) for item in results] == [
        (blocking.step_id, "failed", "exit_code_1"),
        (candidate.step_id, "not_run", reason),
        (pending.step_id, "not_run", reason),
    ]
    assert results[1].log is None
    assert not (tmp_path / f"{candidate.step_id}.log").exists()


def test_peer_timeout_can_start_termination_during_other_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _fetches()[1:3]
    waits = _track_fetch_waits(monkeypatch)
    second_waiting = threading.Event()
    first_stopping = threading.Event()
    second_stopping = threading.Event()
    coordinator = threading.current_thread()
    stopped: list[str] = []
    overlapped: list[bool] = []

    class ProcessDouble:
        def __init__(self, step_id: str) -> None:
            self.step_id = step_id

        def wait(self, timeout: float) -> int:
            if self.step_id == first.step_id:
                assert second_waiting.wait(EVENT_WAIT_SECONDS)
            else:
                second_waiting.set()
                assert first_stopping.wait(EVENT_WAIT_SECONDS)
            raise subprocess.TimeoutExpired(self.step_id, timeout)

    def stop(process: ProcessDouble, **_kwargs: object) -> None:
        stopped.append(process.step_id)
        if process.step_id == first.step_id:
            first_stopping.set()
            assert waits[second.step_id].result(EVENT_WAIT_SECONDS)[0] is None
            # The original inline stop cannot admit peer cleanup until this call returns.
            if threading.current_thread() is not coordinator:
                second_stopping.wait(EVENT_WAIT_SECONDS)
            overlapped.append(second_stopping.is_set())
        else:
            second_stopping.set()

    monkeypatch.setattr(vast_host, "terminate_process_group", stop)
    results = _run_with_doubles(tmp_path, (first, second), lambda argv, **_: ProcessDouble(argv[0]))

    assert overlapped == [True]
    assert stopped == [first.step_id, second.step_id]
    assert [(item.outcome, item.reason) for item in results] == [("failed", "timeout")] * 2


def test_blocking_failure_during_log_open_prevents_actual_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocking, candidate, pending = _fetches()[:3]
    waits = _track_fetch_waits(monkeypatch)
    fail = threading.Event()
    launched: list[str] = []
    log_opened = threading.Event()
    real_open = Path.open

    def open_log(path: Path, *args: Any, **kwargs: Any) -> Any:
        if path == tmp_path / f"{candidate.step_id}.log":
            log_opened.set()
            fail.set()
            assert waits[blocking.step_id].result(EVENT_WAIT_SECONDS)[0] == 1
        return real_open(path, *args, **kwargs)

    class ProcessDouble:
        def __init__(self, step_id: str) -> None:
            self.step_id = step_id

        def wait(self, timeout: float) -> int:
            if self.step_id == blocking.step_id:
                assert fail.wait(EVENT_WAIT_SECONDS)
                return 1
            return 0

    def popen(argv: list[str], **_kwargs: object) -> ProcessDouble:
        launched.append(argv[0])
        return ProcessDouble(argv[0])

    monkeypatch.setattr(Path, "open", open_log)
    monkeypatch.setattr(vast_host, "terminate_process_group", lambda *_args, **_kwargs: None)
    results = _run_with_doubles(tmp_path, (blocking, candidate, pending), popen)
    assert log_opened.is_set()
    assert launched == [blocking.step_id]
    reason = f"blocking_step_{blocking.step_id}_failed"
    assert [(item.outcome, item.reason) for item in results] == [
        ("failed", "exit_code_1"),
        ("not_run", reason),
        ("not_run", reason),
    ]
    assert results[1].log is None
    assert not (tmp_path / f"{candidate.step_id}.log").exists()


def test_peer_can_start_timeout_stop_while_optional_admission_is_preparing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second, candidate = _fetches()[1:4]
    waits = _track_fetch_waits(monkeypatch)
    first_stopping = threading.Event()
    second_expires = threading.Event()
    second_stopping = threading.Event()
    release_first_stop = threading.Event()
    first_reaped = threading.Event()
    stopped: list[str] = []
    overlapped: list[bool] = []

    class ProcessDouble:
        def __init__(self, step_id: str) -> None:
            self.step_id = step_id

        def wait(self, timeout: float) -> int:
            if self.step_id == second.step_id:
                assert second_expires.wait(EVENT_WAIT_SECONDS)
            elif self.step_id != first.step_id:
                return 0
            raise subprocess.TimeoutExpired(self.step_id, timeout)

    def stop(process: ProcessDouble, **_kwargs: object) -> None:
        stopped.append(process.step_id)
        if process.step_id == first.step_id:
            first_stopping.set()
            assert release_first_stop.wait(EVENT_WAIT_SECONDS)
            first_reaped.set()
        elif process.step_id == second.step_id:
            second_stopping.set()

    def refusal(_guard: vast_host.DeadlineGuard, step: vast_host.StepSpec) -> None:
        if step == second:
            assert waits[first.step_id].result(EVENT_WAIT_SECONDS)[0] is None
        if step == candidate and not overlapped:
            try:
                assert first_stopping.wait(EVENT_WAIT_SECONDS)
                second_expires.set()
                assert waits[second.step_id].result(EVENT_WAIT_SECONDS)[0] is None
                overlapped.append(second_stopping.wait(1))
            finally:
                release_first_stop.set()

    monkeypatch.setattr(vast_host.DeadlineGuard, "refusal", refusal)
    monkeypatch.setattr(vast_host, "terminate_process_group", stop)
    results = _run_with_doubles(
        tmp_path,
        (first, second, candidate),
        lambda argv, **_: ProcessDouble(argv[0]),
        jobs=3,
        deadline=vast_host.DeadlineGuard(0, 480, clock=lambda: 0),
    )

    assert overlapped == [True]
    assert stopped == [first.step_id, second.step_id]
    assert first_reaped.is_set()
    assert [(item.outcome, item.reason) for item in results] == [
        ("failed", "timeout"),
        ("failed", "timeout"),
        ("passed", "ok"),
    ]


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    boundary=st.sampled_from(
        ("clock", "argv", "file", "approval", "log", "recheck", "spawn", "close")
    ),
    jobs=st.sampled_from((0, 2, 3)),
    blocking_timeout=st.booleans(),
    expiry_first=st.booleans(),
)
def test_fetch_admission_and_timeout_interleavings(
    tmp_path: Path, boundary: str, jobs: int, blocking_timeout: bool, expiry_first: bool
) -> None:
    # Each generated schedule gets a fresh run directory and its own patches and events.
    run_dir = Path(tempfile.mkdtemp(dir=tmp_path))
    blocking, optional, candidate, pending = _fetches()[:4]
    candidate = replace(
        candidate, requires_files=("input",), requires_source_approvals=("approval",)
    )
    for name in ("input", "approval"):
        (run_dir / name).touch()
    use_optional = jobs != 2
    steps = (
        (blocking, optional, candidate, pending) if use_optional else (blocking, candidate, pending)
    )
    phase = {step.step_id: threading.Event() for step in steps}
    stop_started = {step.step_id: threading.Event() for step in steps}
    release_optional_cleanup = threading.Event()
    publish_attempted = threading.Event()
    trace: list[tuple[str, str]] = []
    coordinator = threading.get_ident()
    inside_spawn = boundary == "spawn"
    admitted = boundary in ("spawn", "close")

    class AdmissionLock:
        def __init__(self) -> None:
            self.lock = threading.Lock()
            self.owner: int | None = None

        def __enter__(self) -> None:
            issue = threading.get_ident()
            if issue != coordinator:
                publish_attempted.set()
            self.lock.acquire()
            self.owner = issue

        def __exit__(self, *_args: object) -> None:
            if self.owner != coordinator:
                trace.append(("publish", blocking.step_id))
            self.owner = None
            self.lock.release()

    class ProcessDouble:
        def __init__(self, step_id: str) -> None:
            self.step_id = step_id

        def wait(self, timeout: float) -> int:
            assert phase[self.step_id].wait(EVENT_WAIT_SECONDS)
            if self.step_id == blocking.step_id and not stop_started[self.step_id].is_set():
                if blocking_timeout:
                    raise subprocess.TimeoutExpired(self.step_id, timeout)
                return 1
            if self.step_id == optional.step_id and not stop_started[self.step_id].is_set():
                raise subprocess.TimeoutExpired(self.step_id, timeout)
            return -15

    def stop(process: ProcessDouble, **_kwargs: object) -> None:
        step_id = process.step_id
        trace.append(("stop", step_id))
        stop_started[step_id].set()
        phase[step_id].set()
        if use_optional and expiry_first and step_id == optional.step_id:
            assert release_optional_cleanup.wait(EVENT_WAIT_SECONDS)
        trace.append(("reap", step_id))

    def drive() -> None:
        try:
            if use_optional and expiry_first:
                phase[optional.step_id].set()
                assert stop_started[optional.step_id].wait(EVENT_WAIT_SECONDS)
            phase[blocking.step_id].set()
            if inside_spawn:
                assert publish_attempted.wait(EVENT_WAIT_SECONDS)
                if blocking_timeout:
                    assert stop_started[blocking.step_id].wait(EVENT_WAIT_SECONDS)
                assert ("publish", blocking.step_id) not in trace
            else:
                observe_failure()
        finally:
            release_optional_cleanup.set()

    def observe_failure() -> None:
        assert waits[blocking.step_id].result(EVENT_WAIT_SECONDS)[0] == (
            None if blocking_timeout else 1
        )

    def popen(argv: list[str], **_kwargs: object) -> ProcessDouble:
        assert gate.owner == coordinator
        trace.append(("spawn", argv[0]))
        if argv[0] == candidate.step_id and inside_spawn:
            drive()
        return ProcessDouble(argv[0])

    clock_calls = 0

    def refusal(_guard: vast_host.DeadlineGuard, step: vast_host.StepSpec) -> None:
        nonlocal clock_calls
        if step == candidate:
            clock_calls += 1
            if (boundary, clock_calls) in (("clock", 1), ("recheck", 2)):
                drive()

    real_format = vast_host.format_command
    real_resolve = vast_host.resolve_in_root
    real_open = Path.open

    def format_command(command: Sequence[str], context: dict[str, str]) -> list[str]:
        if boundary == "argv" and command == candidate.command:
            drive()
        return real_format(command, context)

    def resolve(root: Path, relative: str) -> Path:
        if (boundary, relative) in (("file", "input"), ("approval", "approval")):
            drive()
        return real_resolve(root, relative)

    @contextlib.contextmanager
    def close_log(log: Any) -> Any:
        with log:
            yield log
            if inside_spawn:
                observe_failure()
            else:
                drive()

    def open_log(path: Path, *args: Any, **kwargs: Any) -> Any:
        if path == run_dir / f"{candidate.step_id}.log":
            if boundary == "log":
                drive()
            if admitted:
                return close_log(real_open(path, *args, **kwargs))
        return real_open(path, *args, **kwargs)

    gate = AdmissionLock()
    with pytest.MonkeyPatch.context() as patch:
        waits = _track_fetch_waits(patch)
        patch.setattr(vast_host, "threading", SimpleNamespace(Lock=lambda: gate))
        patch.setattr(vast_host.DeadlineGuard, "refusal", refusal)
        patch.setattr(vast_host, "format_command", format_command)
        patch.setattr(vast_host, "resolve_in_root", resolve)
        patch.setattr(vast_host, "terminate_process_group", stop)
        patch.setattr(Path, "open", open_log)
        results = _run_with_doubles(
            run_dir, steps, popen, jobs=jobs, deadline=vast_host.DeadlineGuard(0, 480)
        )

    # This schedule has a spare slot. The model admits the candidate only if spawn beats
    # publication, and assigns cancellation only to work that has no observed result.
    expected_spawns = [blocking.step_id]
    expected_stops = [blocking.step_id] if blocking_timeout else []
    blocked = f"blocking_step_{blocking.step_id}_failed"
    expected_results = [("failed", "timeout" if blocking_timeout else "exit_code_1")]
    if use_optional:
        expected_spawns.append(optional.step_id)
        expected_stops.append(optional.step_id)
        expected_results.append(("failed", "timeout") if expiry_first else ("not_run", blocked))
    if admitted:
        expected_spawns.append(candidate.step_id)
        expected_stops.append(candidate.step_id)
    expected_results.extend([("not_run", blocked)] * 2)
    published = trace.index(("publish", blocking.step_id))
    assert [step_id for event, step_id in trace[:published] if event == "spawn"] == expected_spawns
    assert all(event != "spawn" for event, _ in trace[published:])
    assert sorted(step_id for event, step_id in trace if event == "stop") == sorted(expected_stops)
    assert sorted(step_id for event, step_id in trace if event == "reap") == sorted(expected_stops)
    assert [item.step_id for item in results] == [step.step_id for step in steps]
    assert [(item.outcome, item.reason) for item in results] == expected_results
    assert (run_dir / f"{candidate.step_id}.log").exists() == admitted


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(jobs=st.sampled_from((1, 2)), reverse_reap_order=st.booleans())
def test_fetch_slot_remains_occupied_until_reap(
    tmp_path: Path, jobs: int, reverse_reap_order: bool
) -> None:
    run_dir = Path(tempfile.mkdtemp(dir=tmp_path))
    steps = _fetches()[1 : jobs + 2]
    expiring, candidate = steps[:-1], steps[-1]
    filled = threading.Event()
    reaped = {step.step_id: threading.Event() for step in expiring}
    stop_started = {step.step_id: threading.Event() for step in expiring}
    release = {step.step_id: threading.Event() for step in expiring}
    reap_order = tuple(reversed(expiring)) if reverse_reap_order else expiring
    launched: list[str] = []

    class ProcessDouble:
        def __init__(self, step_id: str) -> None:
            self.step_id = step_id

        def wait(self, timeout: float) -> int:
            if self.step_id == candidate.step_id:
                return 0
            assert filled.wait(EVENT_WAIT_SECONDS)
            raise subprocess.TimeoutExpired(self.step_id, timeout)

    def popen(argv: list[str], **_kwargs: object) -> ProcessDouble:
        launched.append(argv[0])
        if argv[0] == candidate.step_id:
            try:
                assert any(event.is_set() for event in reaped.values())
            finally:
                for event in release.values():
                    event.set()
        return ProcessDouble(argv[0])

    def stop(process: ProcessDouble, **_kwargs: object) -> None:
        stop_started[process.step_id].set()
        assert release[process.step_id].wait(EVENT_WAIT_SECONDS)
        reaped[process.step_id].set()

    def wait_for_slot(futures: Sequence[Future[Any]], *, return_when: str) -> Any:
        filled.set()
        observed = [waits[step.step_id] for step in expiring]
        for step, future in zip(expiring, observed, strict=True):
            assert future.result(EVENT_WAIT_SECONDS)[0] is None
            assert stop_started[step.step_id].wait(EVENT_WAIT_SECONDS)
        if futures and all(future not in observed for future in futures):
            # The coordinator has observed each timeout. Release one reap to free one slot.
            release[reap_order[0].step_id].set()
        return wait(futures, return_when=return_when)

    with pytest.MonkeyPatch.context() as patch:
        waits = _track_fetch_waits(patch)
        patch.setattr(vast_host, "wait", wait_for_slot)
        patch.setattr(vast_host, "terminate_process_group", stop)
        results = _run_with_doubles(run_dir, steps, popen, jobs=jobs)

    assert launched == [step.step_id for step in steps]
    assert all(event.is_set() for event in reaped.values())
    assert [(item.outcome, item.reason) for item in results] == [
        *(("failed", "timeout") for _ in expiring),
        ("passed", "ok"),
    ]


def test_blocking_abort_joins_timeout_cleanup_and_stops_live_peer_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocking, expired, running, pending = _fetches()[:4]
    waits = _track_fetch_waits(monkeypatch)
    peer_waiting = threading.Event()
    timeout_stopping = threading.Event()
    peer_stopping = threading.Event()
    timeout_reaped = threading.Event()
    peer_reaped = threading.Event()
    stopped: list[str] = []
    launched: list[str] = []

    class ProcessDouble:
        def __init__(self, step_id: str) -> None:
            self.step_id = step_id

        def wait(self, timeout: float) -> int:
            if self.step_id == expired.step_id:
                assert peer_waiting.wait(EVENT_WAIT_SECONDS)
                raise subprocess.TimeoutExpired(self.step_id, timeout)
            if self.step_id == blocking.step_id:
                assert timeout_stopping.wait(EVENT_WAIT_SECONDS)
                return 1
            assert self.step_id == running.step_id
            peer_waiting.set()
            assert peer_stopping.wait(EVENT_WAIT_SECONDS)
            peer_reaped.set()
            return -15

    def stop(process: ProcessDouble, **_kwargs: object) -> None:
        stopped.append(process.step_id)
        if process.step_id == expired.step_id:
            timeout_stopping.set()
            assert peer_stopping.wait(EVENT_WAIT_SECONDS)
            assert waits[running.step_id].result(EVENT_WAIT_SECONDS)[0] == -15
            timeout_reaped.set()
        else:
            assert process.step_id == running.step_id
            peer_stopping.set()
            assert timeout_reaped.wait(EVENT_WAIT_SECONDS)

    def popen(argv: list[str], **_kwargs: object) -> ProcessDouble:
        launched.append(argv[0])
        return ProcessDouble(argv[0])

    monkeypatch.setattr(vast_host, "terminate_process_group", stop)
    results = _run_with_doubles(tmp_path, (blocking, expired, running, pending), popen, jobs=3)

    assert launched == [blocking.step_id, expired.step_id, running.step_id]
    assert stopped == [expired.step_id, running.step_id]
    assert timeout_reaped.is_set() and peer_reaped.is_set()
    reason = f"blocking_step_{blocking.step_id}_failed"
    assert [(item.outcome, item.reason) for item in results] == [
        ("failed", "exit_code_1"),
        ("failed", "timeout"),
        ("not_run", reason),
        ("not_run", reason),
    ]
    assert results[2].log == f"{running.step_id}.log"
    assert results[3].log is None


@pytest.mark.parametrize("operation", ["wait", "stop"])
@pytest.mark.parametrize("enqueued", [False, True])
def test_cleanup_dispatch_failure_still_stops_each_child_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str, enqueued: bool
) -> None:
    running, candidate = _fetches()[1:3]
    waiting = threading.Event()
    stopping = threading.Event()
    reaped = threading.Event()
    launched: list[str] = []
    stopped: list[str] = []

    class InterruptingExecutor(ThreadPoolExecutor):
        def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> Future[Any]:
            owner = getattr(fn, "__self__", None)
            if (
                isinstance(owner, vast_host._RunningFetch)
                and owner.step == candidate
                and fn.__name__ == operation
            ):
                assert waiting.wait(EVENT_WAIT_SECONDS)
                if enqueued:
                    super().submit(fn, *args, **kwargs)
                raise RuntimeError("worker arming interrupted")
            return super().submit(fn, *args, **kwargs)

    class ProcessDouble:
        def __init__(self, step_id: str) -> None:
            self.step_id = step_id

        def wait(self, timeout: float) -> int:
            waiting.set()
            assert stopping.wait(EVENT_WAIT_SECONDS)
            reaped.set()
            return -15

    def stop(process: ProcessDouble, **_kwargs: object) -> None:
        stopped.append(process.step_id)
        stopping.set()

    def popen(argv: list[str], **_kwargs: object) -> ProcessDouble:
        launched.append(argv[0])
        return ProcessDouble(argv[0])

    monkeypatch.setattr(vast_host, "ThreadPoolExecutor", InterruptingExecutor)
    monkeypatch.setattr(vast_host, "terminate_process_group", stop)
    with pytest.raises(RuntimeError, match="worker arming interrupted"):
        _run_with_doubles(tmp_path, (running, candidate), popen)
    assert launched == stopped == [running.step_id]
    assert reaped.is_set()
    assert not (tmp_path / f"{candidate.step_id}.log").exists()


@pytest.mark.parametrize("failure", ["wait", "stop"])
def test_fetch_worker_error_aborts_and_joins_other_children(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    failing, peer, pending = _fetches()[1:4]
    peer_waiting = threading.Event()
    peer_stopping = threading.Event()
    peer_reaped = threading.Event()
    launched: list[str] = []
    stopped: list[str] = []

    class ProcessDouble:
        def __init__(self, step_id: str) -> None:
            self.step_id = step_id

        def wait(self, timeout: float) -> int:
            if self.step_id == failing.step_id:
                assert peer_waiting.wait(EVENT_WAIT_SECONDS)
                if failure == "wait":
                    raise RuntimeError("wait failed")
                raise subprocess.TimeoutExpired(self.step_id, timeout)
            peer_waiting.set()
            assert peer_stopping.wait(EVENT_WAIT_SECONDS)
            peer_reaped.set()
            return -15

    def stop(process: ProcessDouble, **_kwargs: object) -> None:
        stopped.append(process.step_id)
        if process.step_id == failing.step_id and failure == "stop":
            raise RuntimeError("stop failed")
        if process.step_id == peer.step_id:
            peer_stopping.set()

    def popen(argv: list[str], **_kwargs: object) -> ProcessDouble:
        launched.append(argv[0])
        return ProcessDouble(argv[0])

    monkeypatch.setattr(vast_host, "terminate_process_group", stop)
    with pytest.raises(RuntimeError, match=f"{failure} failed"):
        _run_with_doubles(tmp_path, (failing, peer, pending), popen)
    assert launched == [failing.step_id, peer.step_id]
    assert sorted(stopped) == sorted(launched)
    assert peer_reaped.is_set()


@pytest.mark.parametrize("preexisting_log", [False, True])
def test_fetch_refuses_late_deadline_or_occupied_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, preexisting_log: bool
) -> None:
    (candidate,) = _fetches()[1:2]
    log_path = tmp_path / f"{candidate.step_id}.log"
    if preexisting_log:
        log_path.write_bytes(b"prior result")
    elapsed = 0.0
    real_open = Path.open

    def open_log(path: Path, *args: Any, **kwargs: Any) -> Any:
        nonlocal elapsed
        if path == log_path:
            elapsed = 60.0
        return real_open(path, *args, **kwargs)

    def popen(_argv: list[str], **_kwargs: object) -> None:
        pytest.fail("a rejected fetch reached popen")

    monkeypatch.setattr(Path, "open", open_log)
    guard = vast_host.DeadlineGuard(0, candidate.minutes, clock=lambda: elapsed)
    (result,) = _run_with_doubles(tmp_path, (candidate,), popen, deadline=guard)
    if preexisting_log:
        assert (result.outcome, result.reason) == ("failed", "start_failed")
        assert result.log is None
        assert log_path.read_bytes() == b"prior result"
    else:
        assert result.outcome == "not_run"
        assert result.reason.startswith("deadline:elapsed=1.0m+")
        assert result.log is None
        assert not log_path.exists()


def test_blocking_fetch_failure_cancels_in_flight_member_and_stops_plan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failed, peer, queued, later = _fetches()[:4]
    later = replace(later, parallel_group=None)
    peer_started = threading.Event()
    cancelled = threading.Event()
    reaped = threading.Event()
    launched: list[str] = []

    class ProcessDouble:
        def __init__(self, step_id: str) -> None:
            self.step_id = step_id

        def wait(self, timeout: float) -> int:
            if self.step_id == failed.step_id:
                assert peer_started.wait(2)
                return 1
            assert cancelled.wait(2)
            reaped.set()
            return -15

    def popen(argv: list[str], **_kwargs: object) -> ProcessDouble:
        launched.append(argv[0])
        if argv[0] == peer.step_id:
            peer_started.set()
        return ProcessDouble(argv[0])

    def stop(process: ProcessDouble, **_kwargs: object) -> None:
        assert process.step_id == peer.step_id
        cancelled.set()

    monkeypatch.setattr(vast_host, "terminate_process_group", stop)
    results = _run_with_doubles(tmp_path, (failed, peer, queued, later), popen)
    assert launched == [failed.step_id, peer.step_id]
    assert reaped.is_set()
    reason = f"blocking_step_{failed.step_id}_failed"
    assert [(item.outcome, item.reason) for item in results] == [
        ("failed", "exit_code_1"),
        ("not_run", reason),
        ("not_run", reason),
        ("not_run", reason),
    ]
    assert results[1].log == f"{peer.step_id}.log"
    assert results[2].log is None


def test_optional_fetch_timeout_terminates_only_its_process_and_gates_dependents(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    required, optional, dependent, independent = _fetches()[:4]
    dependent = replace(dependent, parallel_group=None, depends_on=(optional.step_id,))
    independent = replace(independent, parallel_group=None, depends_on=(required.step_id,))
    stopped = threading.Event()
    terminated: list[str] = []

    class ProcessDouble:
        def __init__(self, step_id: str) -> None:
            self.step_id = step_id

        def wait(self, timeout: float) -> int:
            if self.step_id == required.step_id:
                assert stopped.wait(2)
            if self.step_id == optional.step_id:
                assert timeout == optional.timeout_minutes * 60
                raise subprocess.TimeoutExpired(self.step_id, timeout)
            return 0

    def stop(process: ProcessDouble, **_kwargs: object) -> None:
        terminated.append(process.step_id)
        stopped.set()

    monkeypatch.setattr(vast_host, "terminate_process_group", stop)
    results = _run_with_doubles(
        tmp_path,
        (required, optional, dependent, independent),
        lambda argv, **_: ProcessDouble(argv[0]),
    )
    assert terminated == [optional.step_id]
    assert [(item.outcome, item.reason) for item in results] == [
        ("passed", "ok"),
        ("failed", "timeout"),
        ("not_run", f"dependency_{optional.step_id}_not_passed"),
        ("passed", "ok"),
    ]


def test_fetch_deadline_uses_elapsed_group_time_after_filtering_cuts(tmp_path: Path) -> None:
    first, second, cut, at_limit, refused = _fetches()[:5]
    at_limit = replace(at_limit, minutes=13, parallel_group=None)
    refused = replace(refused, minutes=14, parallel_group=None)
    elapsed = 437 * 60.0
    second_launched = threading.Event()
    launched: list[str] = []

    class ProcessDouble:
        def wait(self, timeout: float) -> int:
            nonlocal elapsed
            if not second_launched.is_set():
                assert second_launched.wait(2)
            elapsed = 447 * 60.0
            return 0

    def popen(argv: list[str], **_kwargs: object) -> ProcessDouble:
        launched.append(argv[0])
        if argv[0] == second.step_id:
            second_launched.set()
        return ProcessDouble()

    guard = vast_host.DeadlineGuard(0, 480, clock=lambda: elapsed, reserve_minutes=20)
    results = _run_with_doubles(
        tmp_path,
        (first, second, cut, at_limit, refused),
        popen,
        deadline=guard,
        cut_ids=frozenset({cut.step_id}),
    )
    assert launched == [first.step_id, second.step_id, at_limit.step_id]
    assert [item.reason for item in results] == [
        "ok",
        "ok",
        "cut_order",
        "ok",
        "deadline:elapsed=447.0m+estimate=14.0m>limit=460.0m",
    ]
