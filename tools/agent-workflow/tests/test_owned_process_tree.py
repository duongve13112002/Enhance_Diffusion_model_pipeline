"""Owned containment contracts; every kernel/process effect is a labelled double."""

from __future__ import annotations

import ctypes
import io
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world
from test_cli_worker_agy import launcher as launcher

tree = agy.module("owned_process_tree")
spawn = agy.module("agy_spawn")


class Gate:
    def __init__(self, events):
        self.events, self.closed = events, False

    def write(self, value):
        self.events.append(("go", value))
        return len(value)

    def flush(self):
        self.events.append("flush")

    def close(self):
        self.closed = True
        self.events.append("gate-close")


class Process:
    pid = 67891
    _handle = 2**40 + 7

    def __init__(self, events):
        self.events, self.returncode = events, None
        self.stdin = Gate(events)

    def wait(self, timeout):
        self.events.append(("parent-wait", timeout))
        self.returncode = 0 if self.returncode is None else self.returncode
        return self.returncode

    def kill(self):
        self.events.append("childless-kill")
        self.returncode = -9


class Group:
    """Synthetic assigned process set; no kernel calls or PIDs are queried."""

    def __init__(self, events, *, stuck=False):
        self.events, self.proc = events, None
        self.stuck, self.terminated = stuck, False

    def assign(self, proc):
        self.events.append("assign")
        self.proc = proc

    def resume(self, proc):
        assert proc is self.proc
        self.events.append("resume")

    def drain(self, deadline):
        if self.active():
            raise tree.TreeError("synthetic live descendants at deadline")
        self.wait_members(deadline)

    def wait_members(self, deadline):
        if self.active():
            raise tree.TreeError("synthetic unsignaled members")
        return 1

    def stop_monitor(self, deadline):
        pass  # Labelled set model has no monitoring thread.

    def active(self):
        result = 1 if self.stuck else int(self.proc is not None and self.proc.returncode is None)
        self.events.append(("active", result))
        return result

    def terminate(self, deadline=None):
        self.events.append("terminate")
        self.terminated = True
        if self.proc is not None:
            self.proc.returncode = -9

    def close(self):
        self.events.append("job-close")


@pytest.fixture
def owned_world(tmp_path, request):
    events = []
    worker = {"session_id": "synthetic-owned-tree", "cwd": str(tmp_path)}
    proc, group = Process(events), Group(events)
    controller = tree.OwnedTree(
        worker,
        tmp_path / "owners",
        tmp_path / "python.exe",
        tmp_path / "agy_spawn.py",
        lambda *a: True,
        platform=getattr(request, "param", "win32"),
        job_factory=lambda: group,
    )
    yield SimpleNamespace(
        events=events, worker=worker, proc=proc, group=group, controller=controller
    )
    # Only these labelled doubles are removed from host ownership after assertions.
    tree.PENDING.pop(str(controller.receipt), None)


def start(w, on_spawn=None):
    def popen(command, **options):
        assert command[:6] == [
            str(w.controller.python),
            "-B",
            "-I",
            "-S",
            str(w.controller.wrapper),
            "--",
        ]
        assert command[6:] == ["synthetic-agy", "--sandbox"]
        assert options["stdin"] == subprocess.PIPE
        assert options["start_new_session"] is False
        assert options["creationflags"] & tree.CREATE_SUSPENDED
        w.events.append("spawn-gated")
        return w.proc

    def record(proc, receipt):
        assert proc is w.proc and w.group.proc is proc
        w.events.append("record-owner")
        return 123.0

    w.controller.start(
        ["synthetic-agy", "--sandbox"],
        {},
        on_spawn or record,
        popen=popen,
        cleanup_timeout_seconds=3,
    )


def test_wrapper_is_assigned_and_recorded_before_go(owned_world):
    w = owned_world
    start(w)
    assert w.events[:5] == ["spawn-gated", "assign", "record-owner", "resume", ("go", tree.GO)]
    assert w.controller.released and w.proc.stdin.closed
    assert json.loads(w.controller.receipt.read_text("utf8"))["state"] == "running"
    w.proc.wait(2)
    assert w.controller.finish(3, 17, True, 50) is False
    assert w.worker["_owned_process_exit"] is True and not w.controller.receipt.exists()
    assert w.events[-2:] == [("active", 0), "job-close"]


@pytest.mark.parametrize("fault", [None, "query", "witness", "live", "close", "no_spawn"])
def test_probe_observes_the_owned_job_before_close_and_receipt_removal(
    owned_world, monkeypatch, fault
):
    w = owned_world
    stop = {"run": "double-run", "kind": "deadline", "stop_mono_ns": tree.time.monotonic_ns()}
    w.worker["_probe_exit_stop"] = lambda: stop
    if fault != "no_spawn":
        start(w)
    seen = []

    def fail(*args):
        raise OSError("synthetic Job error")

    def close():
        seen.append(w.worker["_native_exit_observation"]["proof"])
        assert w.controller.receipt.is_file() and w.proc.returncode is not None
        if fault == "close":
            fail()

    if fault == "query":
        monkeypatch.setattr(w.group, "active", fail)
    elif fault == "witness":
        monkeypatch.setattr(w.group, "wait_members", fail)
    elif fault == "live":
        w.group.stuck = True
        monkeypatch.setattr(w.proc, "wait", lambda **kwargs: fail())
    if fault != "no_spawn":
        monkeypatch.setattr(w.group, "close", close)
    if fault in {"query", "witness", "live", "close"}:
        with pytest.raises(OSError, match="synthetic Job error"):
            w.controller.finish(3, 17, False)
    else:
        w.controller.finish(3, 17, False)
    snapshot = w.worker.get("_native_exit_observation")
    if fault == "no_spawn":
        assert snapshot is None
        return
    assert snapshot["session_id"] == w.worker["session_id"]
    assert {k: snapshot[k] for k in stop} == stop
    if fault in {"query", "witness", "live"}:
        assert snapshot["error"] is True and snapshot["proof"] is None and not seen
        if fault == "live":
            assert snapshot["last_live"]["active_processes"] == 1
            assert snapshot["last_live"]["mono_ns"] >= stop["stop_mono_ns"]
    else:
        assert snapshot["error"] is False and seen == [snapshot["proof"]]
        assert snapshot["proof"]["mono_ns"] >= stop["stop_mono_ns"]
        assert snapshot["proof"]["active_processes"] == 0
        assert snapshot["proof"]["leader_reaped"] is True
        assert snapshot["proof"]["signaled_members"] == 1
        assert w.controller.receipt.exists() is (fault == "close")


@pytest.mark.parametrize("failure", ["assign", "owner", "gate", "popen"])
def test_launcher_failures_never_release_unassigned_worker_and_reap(
    owned_world, monkeypatch, failure
):
    w = owned_world

    def fail(*a, **kw):
        raise OSError("synthetic " + failure)

    if failure == "assign":
        monkeypatch.setattr(w.group, "assign", fail)
    if failure == "gate":
        monkeypatch.setattr(w.proc.stdin, "write", fail)
    with pytest.raises(OSError):
        if failure == "popen":
            w.controller.start(
                ["synthetic"], {}, lambda *a: 123.0, popen=fail, cleanup_timeout_seconds=3
            )
        else:
            start(w, fail if failure == "owner" else None)
    if failure in {"assign", "owner", "popen"}:
        assert not any(isinstance(x, tuple) and x[0] == "go" for x in w.events)
    w.controller.finish(2, 5, False)
    assert w.worker["_owned_process_exit"] is True
    assert str(w.controller.receipt) not in tree.PENDING


def test_zero_member_barrier_is_required_even_after_parent_wait(owned_world, monkeypatch):
    w = owned_world
    start(w)
    w.proc.wait(2)
    w.group.stuck = True

    def cannot_establish(*a, **kw):
        raise tree.TreeError("synthetic tree still contains a descendant")

    monkeypatch.setattr(tree, "wait_empty", cannot_establish)
    with pytest.raises(tree.TreeError, match="descendant"):
        w.controller.finish(3, 17, True, 50)
    assert not w.controller.empty and w.worker["_owned_process_exit"] is False
    assert w.worker["tree_unverified"] is True
    assert str(w.controller.receipt) in tree.PENDING
    assert "job-close" not in w.events


def test_parent_that_leaves_descendants_is_incomplete_after_safe_reap(owned_world):
    w = owned_world
    start(w)
    w.proc.wait(2)
    w.proc.returncode = None  # Synthetic descendant remains in the assigned set.
    assert w.controller.finish(2, 1, True, 20) is True
    assert w.worker["_owned_process_exit"] is True and "terminate" in w.events


def test_member_that_leaves_inside_the_settle_is_not_a_leak(owned_world):
    """Labelled double of the hidden console host (decision 756): one member for a few polls after the
    natural exit, then gone. The settle waits for it; nothing is terminated."""
    w = owned_world
    start(w)
    w.proc.wait(2)
    polls = iter([1, 1, 1])  # snapshot plus two settle polls; later polls report an empty job
    w.group.active = lambda: next(polls, 0)
    assert w.controller.finish(3, 17, True, 1000) is False
    assert "terminate" not in w.events
    assert w.worker["_owned_process_exit"] is True and w.controller.empty


def test_member_that_outlasts_the_settle_is_a_leak_and_is_terminated(owned_world):
    w = owned_world
    start(w)
    w.proc.wait(2)
    w.proc.returncode = None  # one member stays until terminate() ends it
    started = tree.time.monotonic()
    assert w.controller.finish(3, 17, True, 30) is True  # reported as a leak, as without a settle
    assert tree.time.monotonic() - started >= 0.03  # the settle really waited before judging
    assert "terminate" in w.events and w.worker["_owned_process_exit"] is True


def test_settle_never_runs_past_the_exit_deadline():
    clock, sleeps = [0.0], []

    def sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    group = SimpleNamespace(active=lambda: 1)
    left = tree.settle_members(group, 0.05, 10_000, clock=lambda: clock[0], sleep=sleep)
    assert left == 1 and clock[0] == pytest.approx(0.05)


def test_settle_returns_zero_as_soon_as_the_job_is_empty():
    clock, sleeps = [0.0], []
    counts = iter([1, 1, 0])

    def sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    group = SimpleNamespace(active=lambda: next(counts))
    assert tree.settle_members(group, 9.0, 1000, clock=lambda: clock[0], sleep=sleep) == 0
    assert sleeps == pytest.approx([0.1, 0.1])  # settle / SETTLE_POLL_STEPS


@pytest.mark.parametrize("bad", [None, 0, -5, True, 1.5, "100"])
def test_a_natural_exit_refuses_a_missing_or_invalid_settle(owned_world, bad):
    w = owned_world
    start(w)
    w.proc.wait(2)
    with pytest.raises(tree.TreeError, match="settle_milliseconds"):
        w.controller.finish(3, 17, True, bad)
    assert not w.controller.empty and w.worker["_owned_process_exit"] is False
    assert w.worker["tree_unverified"] is True  # fail closed: ownership retained, no success


def test_a_non_natural_finish_needs_no_settle(owned_world):
    w = owned_world
    start(w)
    assert w.controller.finish(3, 17, False) is False
    assert "terminate" in w.events


def test_poll_override_and_deadline_are_observable_without_sleeping():
    current, sleeps = [0.0], []
    group = SimpleNamespace(active=lambda: 1)

    def sleep(seconds):
        sleeps.append(seconds)
        current[0] += seconds

    with pytest.raises(tree.TreeError, match="deadline"):
        tree.wait_empty(group, 0.025, 10, clock=lambda: current[0], sleep=sleep)
    assert sleeps == pytest.approx([0.01, 0.01, 0.005])
    assert current[0] == pytest.approx(0.025)


@pytest.mark.parametrize("data", [b"", b"x", b"\x00"])
def test_wrapper_eof_or_wrong_gate_byte_starts_nothing(monkeypatch, data):
    monkeypatch.setattr(spawn.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(data)))
    monkeypatch.setattr(
        spawn.subprocess, "call", lambda *a, **k: pytest.fail("unreleased worker started")
    )
    assert spawn.main(["--", "synthetic-agy"]) == 1


def test_wrapper_forwards_only_after_go_and_keeps_child_foreground(monkeypatch):
    calls = []
    monkeypatch.setattr(spawn.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(tree.GO)))
    monkeypatch.setattr(spawn.subprocess, "call", lambda *a, **k: calls.append((a, k)) or 23)
    assert spawn.main(["--", "synthetic-agy", "--sandbox"]) == 23
    assert calls == [((["synthetic-agy", "--sandbox"],), {"stdin": subprocess.DEVNULL})]


class Function:
    def __init__(self, name, kernel):
        self.name, self.kernel = name, kernel

    def __call__(self, *args):
        self.kernel.calls.append((self.name, args))
        if self.kernel.failure == self.name:
            return 0
        if self.name == "CreateJobObjectW":
            assert args == (None, None)
            return 2**40 + 11
        if self.name == "SetInformationJobObject":
            if args[1] == 9:
                assert args[3] == ctypes.sizeof(tree.ExtendedLimits)
                assert args[2]._obj.BasicLimitInformation.LimitFlags == 0x2000
            else:
                assert args[1] == 7 and args[3] == ctypes.sizeof(tree.CompletionPort)
                assert args[2]._obj.key == tree.COMPLETION_KEY
        if self.name == "CreateIoCompletionPort":
            return 2**40 + 19
        if self.name == "QueryInformationJobObject":
            assert args[1] == 1 and args[3] == ctypes.sizeof(tree.Accounting)
            args[2]._obj.ActiveProcesses = self.kernel.members
        return 1


class Kernel:
    def __init__(self, failure=None):
        self.failure, self.calls, self.members = failure, [], 3
        for name in [
            "CreateJobObjectW",
            "SetInformationJobObject",
            "AssignProcessToJobObject",
            "QueryInformationJobObject",
            "TerminateJobObject",
            "CloseHandle",
            "CreateToolhelp32Snapshot",
            "Thread32First",
            "Thread32Next",
            "OpenThread",
            "GetProcessIdOfThread",
            "ResumeThread",
            "IsProcessInJob",
            "CreateIoCompletionPort",
            "GetQueuedCompletionStatus",
            "GetLastError",
            "OpenProcess",
            "GetProcessId",
            "GetProcessTimes",
            "WaitForSingleObject",
            "PostQueuedCompletionStatus",
        ]:
            setattr(self, name, Function(name, self))


def test_win32_abi_layout_widths_and_typed_calls(monkeypatch):
    assert ctypes.sizeof(tree.Accounting) == 48
    assert tree.Accounting.ActiveProcesses.offset == 40
    assert ctypes.sizeof(tree.ExtendedLimits) == (
        144 if ctypes.sizeof(ctypes.c_void_p) == 8 else 112
    )
    kernel = Kernel()
    job = tree.WindowsJob(kernel)
    monkeypatch.setattr(
        job, "retain", lambda pid, leader=False: None
    )  # ABI-only seam; witness contracts separate.
    monkeypatch.setattr(job, "capture", lambda *args: None)
    thread = SimpleNamespace(start=lambda: None, is_alive=lambda: False)
    monkeypatch.setattr(tree.threading, "Thread", lambda **kw: thread)
    job.assign(SimpleNamespace(pid=77, _handle=2**40 + 7))
    assert kernel.calls[-1][1] == (2**40 + 11, 2**40 + 7)
    assert job.active() == 3
    job.terminate(__import__("time").monotonic() + 3)
    job.close()
    assert job.handle is None
    assert kernel.CreateJobObjectW.restype is ctypes.c_void_p
    assert len(kernel.QueryInformationJobObject.argtypes) == 5


@pytest.mark.parametrize(
    "name",
    [
        "CreateJobObjectW",
        "SetInformationJobObject",
        "AssignProcessToJobObject",
        "QueryInformationJobObject",
        "TerminateJobObject",
        "CloseHandle",
    ],
)
def test_every_win32_failure_refuses_and_retains_authority(name):
    kernel = Kernel(name)
    with pytest.raises(tree.TreeError):
        job = tree.WindowsJob(kernel)
        if name == "AssignProcessToJobObject":
            job.assign(SimpleNamespace(_handle=123))
        elif name == "QueryInformationJobObject":
            job.active()
        elif name == "TerminateJobObject":
            job.terminate(__import__("time").monotonic() + 3)
        else:
            job.close()


def test_posix_group_requires_matching_creation_identity_before_signal(monkeypatch):
    calls = []
    monkeypatch.setattr(tree, "POSIX_SIGNALS", SimpleNamespace(SIGKILL=9))
    monkeypatch.setattr(
        tree,
        "POSIX_OS",
        SimpleNamespace(getpgid=lambda pid: pid, killpg=lambda pid, sig: calls.append((pid, sig))),
    )
    group = tree.PosixGroup(SimpleNamespace(pid=123), lambda: False)
    with pytest.raises(tree.TreeError, match="identity"):
        group.terminate()
    assert calls == []
    group.identity_matches = lambda: True
    group.terminate()
    assert calls == [(123, 9)]


def test_posix_group_absence_never_proves_descendant_exit(monkeypatch):
    group = tree.PosixGroup(SimpleNamespace(pid=123), lambda: True)

    def fail(*a):
        raise ProcessLookupError()

    monkeypatch.setattr(tree, "POSIX_OS", SimpleNamespace(killpg=fail))
    with pytest.raises(tree.TreeError, match="cannot prove descendant exit"):
        group.active()

    def denied(*a):
        raise PermissionError()

    monkeypatch.setattr(tree, "POSIX_OS", SimpleNamespace(killpg=denied))
    with pytest.raises(tree.TreeError, match="cannot prove descendant exit"):
        group.active()


@pytest.mark.parametrize("reason", ["query", "terminate", "deadline"])
@pytest.mark.parametrize(
    "outcome", ["success", "failure", "timeout", "cancel", "launcher_exception"]
)
def test_all_turn_paths_keep_lease_identity_and_refuse_reset_until_tree_empty(
    launcher, monkeypatch, reason, outcome
):
    w = launcher
    events = w.events
    proc, group = Process(events), Group(events, stuck=True)

    def factory(worker, owner_dir, python, wrapper, identity):
        controller = tree.OwnedTree(
            worker,
            owner_dir,
            python,
            wrapper,
            identity,
            platform="win32",
            job_factory=lambda: group,
        )
        w.controller = controller
        return controller

    monkeypatch.setattr(tree, "factory", factory)
    monkeypatch.setattr(w.cw, "launch_turn", w.real_launch)
    monkeypatch.setattr(w.cw.subprocess, "Popen", lambda *a, **k: proc)
    monkeypatch.setattr(w.cw, "own_start", lambda pid: 123.0)
    original_wait = proc.wait

    def wait(timeout):
        if proc.returncode is None:
            if outcome == "timeout":
                raise subprocess.TimeoutExpired("synthetic-parent", timeout)
            if outcome == "cancel":
                raise KeyboardInterrupt()
            proc.returncode = 1 if outcome == "failure" else 0
        return original_wait(timeout)

    monkeypatch.setattr(proc, "wait", wait)
    if outcome == "launcher_exception":
        monkeypatch.setattr(
            proc.stdin, "write", lambda value: (_ for _ in ()).throw(OSError("synthetic gate"))
        )

    def fail(*a, **kw):
        raise tree.TreeError("synthetic " + reason)

    if reason == "query":
        monkeypatch.setattr(group, "active", fail)
    elif reason == "terminate":
        monkeypatch.setattr(group, "terminate", fail)
    else:
        monkeypatch.setattr(tree, "wait_empty", fail)
    try:
        assert w.invoke(*w.start) == 1
        entry = w.cw.load()["worker"]
        assert entry["status"] == "error incomplete" and entry["tree_unverified"] is True
        assert entry["worker_pid"] == proc.pid
        assert Path(entry["tree_owner"]).is_file()
        assert "acl-after" not in events and Path(entry["agy"]["scratch"]).exists()
        assert list((w.root / w.cfg["runtime"]["acl"]["lease_dir"]).glob("*.lock"))
        with pytest.raises(ValueError, match="lease is held"):
            w.invoke(*w.start)
        with pytest.raises(SystemExit, match="PM must inspect"):
            w.invoke("retire", "--name", "worker", "--force")
    finally:
        if hasattr(w, "controller"):
            tree.PENDING.pop(str(w.controller.receipt), None)


def test_poll_override_reaches_actual_containment_barrier(launcher, monkeypatch):
    w = launcher
    w.cfg["runtime"]["tree_poll_milliseconds"] = 7
    w.config.write_text(json.dumps(w.cfg), encoding="utf8")
    seen = []
    monkeypatch.setattr(w.cw, "launch_turn", w.real_launch)
    proc = Process(w.events)
    group = Group(w.events)
    monkeypatch.setattr(w.cw.subprocess, "Popen", lambda *a, **k: proc)
    monkeypatch.setattr(w.cw, "own_start", lambda pid: 123.0)
    monkeypatch.setattr(
        tree,
        "factory",
        lambda worker, directory, python, wrapper, identity: tree.OwnedTree(
            worker,
            directory,
            python,
            wrapper,
            identity,
            platform="win32",
            job_factory=lambda: group,
        ),
    )
    real = tree.wait_empty

    def barrier(group, deadline, poll):
        seen.append(poll)
        return real(group, deadline, poll)

    monkeypatch.setattr(tree, "wait_empty", barrier)
    assert w.invoke(*w.start) == 1  # Empty synthetic stdout is an incomplete turn.
    assert seen == [7] and w.events.index(("active", 0)) < w.events.index("acl-after")


@pytest.mark.parametrize(
    "outcome",
    [
        "success",
        "failure",
        "timeout",
        "cancel",
        "gate_exception",
        "registry_exception",
        "popen_exception",
        "factory_exception",
    ],
)
def test_completed_tree_barrier_precedes_reset_on_every_path(launcher, monkeypatch, outcome):
    from agy_stream_double import stream_text  # the stream-json shape the host parser requires

    w = launcher
    proc, group = Process(w.events), Group(w.events)
    controllers = []

    def fail(*a, **k):
        raise OSError("synthetic " + outcome)

    def factory(worker, owner_dir, python, wrapper, identity):
        if outcome == "factory_exception":
            fail()
        controller = tree.OwnedTree(
            worker,
            owner_dir,
            python,
            wrapper,
            identity,
            platform="win32",
            job_factory=lambda: group,
        )
        controllers.append(controller)
        return controller

    def popen(command, **options):
        if outcome == "popen_exception":
            fail()
        options["stdout"].write(stream_text([]))
        return proc

    original_wait = proc.wait

    def wait(timeout):
        if proc.returncode is None:
            if outcome == "timeout":
                raise subprocess.TimeoutExpired("synthetic", timeout)
            if outcome == "cancel":
                raise KeyboardInterrupt()
            proc.returncode = 1 if outcome == "failure" else 0
        return original_wait(timeout)

    monkeypatch.setattr(tree, "factory", factory)
    monkeypatch.setattr(proc, "wait", wait)
    monkeypatch.setattr(w.cw, "launch_turn", w.real_launch)
    monkeypatch.setattr(w.cw.subprocess, "Popen", popen)
    monkeypatch.setattr(w.cw, "own_start", lambda pid: 123.0)
    if outcome == "gate_exception":
        monkeypatch.setattr(proc.stdin, "write", fail)
    if outcome == "registry_exception":
        monkeypatch.setattr(w.cw, "update_entry", fail)
    if outcome == "cancel":
        with pytest.raises(KeyboardInterrupt):
            w.invoke(*w.start)
    else:
        assert w.invoke(*w.start) == (0 if outcome == "success" else 1)
    assert "acl-after" in w.events
    if controllers:
        assert controllers[0].empty is True
        assert ("active", 0) in w.events
        assert w.events.index(("active", 0)) < w.events.index("acl-after")
    assert not list((w.root / w.cfg["runtime"]["acl"]["lease_dir"]).glob("*.lock"))
    entry = w.cw.load()["worker"]
    assert "tree_unverified" not in entry and "worker_pid" not in entry


@pytest.mark.parametrize("owned_world", ["linux"], indirect=True)
def test_linux_production_refuses_before_wrapper_or_go(owned_world, monkeypatch):
    w = owned_world
    calls = []
    monkeypatch.setattr(
        tree,
        "POSIX_OS",
        SimpleNamespace(killpg=lambda *a: (_ for _ in ()).throw(ProcessLookupError())),
    )

    def popen(command, **options):
        calls.append(options)
        return w.proc

    with pytest.raises(tree.TreeError, match="unsupported"):
        w.controller.start(
            ["synthetic"], {}, lambda *a: 123.0, popen=popen, cleanup_timeout_seconds=3
        )
    assert not calls and ("go", tree.GO) not in w.events


@pytest.mark.parametrize("owned_world", ["linux"], indirect=True)
def test_posix_unverifiable_leader_never_opens_gate_and_reaps_childless_wrapper(
    owned_world, monkeypatch
):
    w = owned_world
    monkeypatch.setattr(
        tree,
        "POSIX_OS",
        SimpleNamespace(killpg=lambda *a: (_ for _ in ()).throw(ProcessLookupError())),
    )
    with pytest.raises(tree.TreeError, match="unsupported"):
        w.controller.start(
            ["synthetic"],
            {},
            lambda *a: None,
            popen=lambda *a, **k: w.proc,
            cleanup_timeout_seconds=3,
        )
    assert not any(isinstance(x, tuple) and x[0] == "go" for x in w.events)
    with pytest.raises(tree.TreeError, match="unsupported"):
        w.controller.finish(2, 3, False)
    assert "childless-kill" not in w.events and w.controller.empty


@pytest.mark.parametrize("value", [0, -1, True, 0.5, "10"])
def test_invalid_tree_poll_profile_refuses(agy_world, value):
    with pytest.raises(ValueError):
        agy.validate_runtime({**agy_world.cfg["runtime"], "tree_poll_milliseconds": value})


def test_unverified_tree_refuses_before_any_version_or_worker_spawn(agy_world):
    worker = {**agy_world.worker, "tree_unverified": True}
    with pytest.raises(ValueError, match="PM must inspect"):
        agy.preflight(
            worker, runner=lambda *a, **k: pytest.fail("unverified worker reached native CLI")
        )


@pytest.mark.parametrize("failure", ["registry", "owner_receipt"])
def test_bookkeeping_exception_and_unknown_exit_keep_recorded_pid_and_creation(
    launcher, monkeypatch, failure
):
    w = launcher
    proc, group = Process(w.events), Group(w.events)
    controllers = []

    def factory(worker, directory, python, wrapper, identity):
        controller = tree.OwnedTree(
            worker,
            directory,
            python,
            wrapper,
            identity,
            platform="win32",
            job_factory=lambda: group,
        )
        controllers.append(controller)
        if failure == "owner_receipt":
            original = controller.record

            def record(state):
                if state == "assigned":
                    raise OSError("synthetic owner receipt update failure")
                return original(state)

            monkeypatch.setattr(controller, "record", record)
        return controller

    def failed_bookkeeping(*a, **k):
        raise OSError("synthetic registry write failure")

    def failed_accounting():
        raise tree.TreeError("synthetic accounting failure")

    monkeypatch.setattr(tree, "factory", factory)
    monkeypatch.setattr(w.cw, "launch_turn", w.real_launch)
    monkeypatch.setattr(w.cw.subprocess, "Popen", lambda *a, **k: proc)
    monkeypatch.setattr(w.cw, "own_start", lambda pid: 123.0)
    if failure == "registry":
        monkeypatch.setattr(w.cw, "update_entry", failed_bookkeeping)
    monkeypatch.setattr(group, "active", failed_accounting)
    try:
        assert w.invoke(*w.start) == 1
        entry = w.cw.load()["worker"]
        assert entry["worker_pid"] == proc.pid and entry["worker_created"] == 123.0
        owner = json.loads(Path(entry["tree_owner"]).read_text("utf8"))
        assert owner["pid"] == proc.pid and owner["created"] == 123.0
        assert entry["tree_unverified"] is True and "acl-after" not in w.events
        assert not any(isinstance(x, tuple) and x[0] == "go" for x in w.events)
    finally:
        for controller in controllers:
            tree.PENDING.pop(str(controller.receipt), None)


@pytest.mark.parametrize("stage", ["after_lease", "after_preflight"])
@pytest.mark.parametrize("replacement", ["session", "worktree"])
def test_send_refuses_registry_replacement_outside_its_acquired_lease(
    launcher, monkeypatch, stage, replacement
):
    import contextlib

    w = launcher
    assert w.invoke(*w.start) == 0
    w.events.clear()
    acl = agy.module("worktree_acl")
    original_lease = acl.lease

    def replace():
        data = w.cw.load()
        entry = data["worker"]
        entry["session_id"] = "replacement-session"
        if replacement == "worktree":
            other = w.cwd.parent / "replacement"
            other.mkdir(exist_ok=True)
            entry["agy"] = agy.resolve_worker(
                w.cfg, "agy-dev", w.root, other, "worker", w.config, {}
            )
            entry["cwd"] = str(other)
        data["worker"] = entry
        w.cw.save(data)

    @contextlib.contextmanager
    def lease(*a, **kw):
        with original_lease(*a, **kw) as owned:
            if stage == "after_lease":
                replace()
            yield owned

    monkeypatch.setattr(acl, "lease", lease)
    if stage == "after_preflight":
        monkeypatch.setattr(agy, "preflight", lambda *a: replace())
    with pytest.raises(SystemExit, match="lease binding changed"):
        w.invoke("send", "--name", "worker", "--message-file", str(w.message))
    assert "turn" not in w.events and "acl-before" not in w.events
    assert w.cw.load()["worker"]["session_id"] == "replacement-session"


@pytest.mark.parametrize("session", [None, ""])
def test_missing_native_session_identity_refuses_before_lease(launcher, monkeypatch, session):
    w = launcher
    assert w.invoke(*w.start) == 0
    data = w.cw.load()
    data["worker"]["session_id"] = session
    w.cw.save(data)
    w.events.clear()
    monkeypatch.setattr(
        agy.module("worktree_acl"), "lease", lambda *a: pytest.fail("invalid session leased")
    )
    with pytest.raises(SystemExit, match="session identity is missing"):
        w.invoke("send", "--name", "worker", "--message-file", str(w.message))
    assert "turn" not in w.events and "acl-before" not in w.events
