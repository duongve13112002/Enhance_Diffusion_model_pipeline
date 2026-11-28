"""Host regression models: native launcher children must be owned before they exist."""

from __future__ import annotations

import contextlib
import ctypes
import subprocess
import sys
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_cli_worker_codex import cb, cw
from test_owned_process_tree import Group, Process, tree
from test_worktree_acl import acl_world as acl_world


class LauncherJob(Group):
    """Labelled model of a venv launcher -> base interpreter -> sleeper tree."""

    def __init__(self, events):
        super().__init__(events)
        self.children = []

    def create_children(self, owned):
        self.children.extend(
            [
                {"level": "base-interpreter", "owned": owned, "alive": True},
                {"level": "sleeper", "owned": owned, "alive": True},
            ]
        )

    def resume(self, proc):
        super().resume(proc)
        assert self.proc is proc
        self.create_children(True)

    def active(self):
        return super().active() + sum(child["owned"] and child["alive"] for child in self.children)

    def terminate(self, deadline=None):
        super().terminate(deadline)
        for child in self.children:
            if child["owned"]:
                child["alive"] = False


def model(tmp_path):
    events = []
    group, process = LauncherJob(events), Process(events)

    def popen(command, **options):
        process.options = options
        if not options.get("creationflags", 0) & 4:
            group.create_children(False)  # Original bug: native child precedes assignment.
        events.append("popen")
        return process

    process.poll = lambda: process.returncode
    worker = {"session_id": "two-level-launcher-model", "cwd": str(tmp_path)}
    controller = tree.OwnedTree(
        worker,
        tmp_path / "owners",
        tmp_path / "python.exe",
        tmp_path / "wrapper.py",
        lambda *a: True,
        platform="win32",
        job_factory=lambda: group,
    )
    return SimpleNamespace(
        events=events, group=group, proc=process, worker=worker, controller=controller, popen=popen
    )


def test_launcher_two_level_children_are_owned_before_first_instruction(tmp_path):
    w = model(tmp_path)
    before_resume = []
    try:
        w.controller.start(
            ["inert-worker"],
            {},
            lambda *a: before_resume.append(list(w.group.children)) or 123.0,
            popen=w.popen,
            cleanup_timeout_seconds=3,
        )
        assert before_resume == [[]], "native interpreter already existed before assignment"
        assert w.proc.options["creationflags"] & 4
        assert w.proc.options["creationflags"] & 0x08000000  # decision 756: no console window
        assert w.events.index("assign") < w.events.index("resume")
        assert len(w.group.children) == 2 and all(c["owned"] for c in w.group.children)
        w.controller.finish(2, 5, False)
        assert not any(c["alive"] for c in w.group.children)
    finally:
        tree.PENDING.pop(str(w.controller.receipt), None)


@pytest.mark.parametrize("outcome", ["timeout", "normal_with_descendants", "cancel"])
def test_codex_stop_never_falls_back_to_parent_when_taskkill_refuses(
    tmp_path, monkeypatch, outcome
):
    w = model(tmp_path)
    w.worker.update(
        backend="codex",
        codex={
            "command": ["inert-worker"],
            "check_timeout_seconds": 17,
            "owned_exit_settle_milliseconds": 5,
        },
    )
    calls = []
    monkeypatch.setattr(cb, "executable_identity", lambda *a: None)  # Identity-only labelled seam.
    monkeypatch.setattr(cw, "NATIVE_WINDOWS", True)
    monkeypatch.setattr(
        cw,
        "sys",
        SimpleNamespace(executable="inert-bootstrap.exe", modules=sys.modules),
    )
    monkeypatch.setattr(cw, "own_start", lambda pid: 123.0)
    monkeypatch.setattr(cw, "update_entry", lambda *a, **k: True)
    monkeypatch.setattr(cw, "mark_error", lambda *a, **k: None)
    monkeypatch.setattr(cw, "kill_tree", lambda *a: calls.append("refused-taskkill") or False)
    monkeypatch.setattr(cw.subprocess, "Popen", w.popen)
    monkeypatch.setattr(tree, "factory", lambda *a, **k: w.controller)
    monkeypatch.setattr(tree, "time", SimpleNamespace(monotonic=lambda: 100.0))
    deadlines = []
    original_drain = w.group.drain

    def drain(deadline):
        deadlines.append(deadline)
        return original_drain(deadline)

    monkeypatch.setattr(w.group, "drain", drain)
    waited = [False]

    def wait(timeout):
        if not waited[0]:
            waited[0] = True
            if outcome == "timeout":
                raise subprocess.TimeoutExpired("inert-worker", timeout)
            if outcome == "cancel":
                raise KeyboardInterrupt()
        if outcome == "normal_with_descendants" and w.proc.returncode is None:
            w.proc.returncode = 0
        return w.proc.returncode or 0

    monkeypatch.setattr(w.proc, "wait", wait)
    try:
        if outcome == "normal_with_descendants":
            with pytest.raises(tree.TreeError, match="descendants"):
                cw.launch_turn("model", w.worker, ["inert-worker"], {}, tmp_path / "turn.log", 1)
        elif outcome == "cancel":
            with pytest.raises(KeyboardInterrupt):
                cw.launch_turn("model", w.worker, ["inert-worker"], {}, tmp_path / "turn.log", 1)
        else:
            assert (
                cw.launch_turn("model", w.worker, ["inert-worker"], {}, tmp_path / "turn.log", 1)
                == -9
            )
        assert calls == [], "prebound job shutdown must not depend on taskkill admission"
        assert not any(c["alive"] for c in w.group.children)
        assert w.worker["_owned_process_exit"] is True
        assert deadlines == [117.0], "configured Codex cleanup budget was ignored"
    finally:
        tree.PENDING.pop(str(w.controller.receipt), None)


def test_windows_unowned_stop_is_an_error_without_leader_kill(monkeypatch):
    monkeypatch.setattr(cw, "NATIVE_WINDOWS", True)
    monkeypatch.setattr(cw, "kill_tree", lambda *a: False)
    proc = SimpleNamespace(pid=123, poll=lambda: None, kill=lambda: pytest.fail("leader-only kill"))
    with pytest.raises(tree.TreeError, match="ownership"):
        cw.stop_worker(proc, 123.0)


@given(st.integers(min_value=0, max_value=2**32 - 1))
def test_property_suspend_preserves_flags_and_never_allows_breakaway(flags):
    refused = 0x01000000 | 0x00000008 | 0x00000010  # breakaway, detach, own console (decision 756)
    if flags & refused:
        with pytest.raises(tree.TreeError):
            tree.suspended_options({"creationflags": flags})
    else:
        result = tree.suspended_options({"creationflags": flags})
        assert result["creationflags"] == flags | 4 | 0x08000000
        assert result["start_new_session"] is False


def test_worker_launch_options_carry_the_no_window_flag():
    """Decision 756: the worker CLI's console window is hidden; `finish()` settles the console host's brief
    job membership instead (settle tests in test_owned_process_tree.py). Unflagged launch options must fail here."""
    assert tree.suspended_options({})["creationflags"] & 0x08000000
    assert tree.suspended_options({"creationflags": 0x200})["creationflags"] == (
        0x200 | 0x08000000 | 4
    )


@pytest.mark.parametrize("flag", [0x10, 0x8])
def test_worker_launch_refuses_its_own_console_or_detach(flag):
    with pytest.raises(tree.TreeError):
        tree.suspended_options({"creationflags": flag})


@given(st.integers(min_value=0, max_value=2**32 - 1))
def test_property_windowless_options_or_the_flag_and_refuse_own_consoles(flags):
    if flags & (0x10 | 0x8):
        with pytest.raises(tree.TreeError):
            tree.windowless_options({"creationflags": flags})
    else:
        result = tree.windowless_options({"creationflags": flags, "cwd": "x"})
        assert result == {"creationflags": flags | 0x08000000, "cwd": "x"}


def test_windowless_options_do_not_depend_on_the_platform_probe(monkeypatch):
    monkeypatch.setattr(
        tree.spawn_flags(), "NATIVE_WINDOWS", False
    )  # run() only ever reaches this on Windows
    assert tree.windowless_options({})["creationflags"] == 0x08000000


class KernelFunction:
    def __init__(self, kernel, name):
        self.kernel, self.name = kernel, name

    def __call__(self, *args):
        k = self.kernel
        k.calls.append((self.name, args))
        if self.name == "GetLastError":
            return k.error
        if self.name == "CreateJobObjectW":
            return 2**40 + 1
        if self.name == "CreateIoCompletionPort":
            return 2**40 + 2
        if self.name == "CreateToolhelp32Snapshot":
            return 2**40 + 3
        if self.name == "IsProcessInJob":
            args[2]._obj.value = int(k.member)
        if self.name in {"Thread32First", "Thread32Next"}:
            k.index = 0 if self.name == "Thread32First" else k.index + 1
            if k.index >= len(k.threads):
                k.error = tree.NO_MORE_FILES
                return 0
            args[1]._obj.pid, args[1]._obj.tid = k.threads[k.index]
            args[1]._obj.size = k.entry_size
        if self.name == "OpenThread":
            return 2**40 + 4 if k.can_open else 0
        if self.name == "GetProcessIdOfThread":
            return k.opened_pid
        if self.name == "ResumeThread":
            return k.suspend_count
        if self.name == "QueryInformationJobObject":
            args[2]._obj.ActiveProcesses = k.members
        if self.name == "GetQueuedCompletionStatus":
            args[2]._obj.value = k.key
            k.members = 0 if k.drains else k.members
            k.error = 258
            return int(k.delivery)
        return 1


class KernelDouble:
    def __init__(self, threads):
        self.threads, self.calls, self.index, self.error = threads, [], 0, 0
        self.entry_size = ctypes.sizeof(tree.ThreadEntry)
        self.member, self.can_open, self.opened_pid, self.suspend_count = True, True, 77, 1
        self.members, self.drains, self.delivery, self.key = 1, True, True, 1

    def __getattr__(self, name):
        function = KernelFunction(self, name)
        setattr(self, name, function)
        return function


@given(st.lists(st.tuples(st.sampled_from([77, 99]), st.integers(1, 1000)), max_size=6))
def test_property_resume_requires_one_owned_primary_thread(threads):
    kernel = KernelDouble(threads)
    job = tree.WindowsJob(kernel)
    try:
        if sum(pid == 77 for pid, tid in threads) == 1:
            job.resume(SimpleNamespace(pid=77, _handle=2**40 + 9))
            assert sum(name == "ResumeThread" for name, args in kernel.calls) == 1
        else:
            with pytest.raises(tree.TreeError):
                job.resume(SimpleNamespace(pid=77, _handle=2**40 + 9))
            assert not any(name == "ResumeThread" for name, args in kernel.calls)
    finally:
        job.close()


@pytest.mark.parametrize(
    "field,value",
    [
        ("member", False),
        ("can_open", False),
        ("opened_pid", 88),
        ("suspend_count", 0),
        ("suspend_count", 2),
        ("entry_size", 0),
    ],
)
def test_primary_thread_failures_are_explicit_and_close_handles(field, value):
    kernel = KernelDouble([(77, 123)])
    setattr(kernel, field, value)
    job = tree.WindowsJob(kernel)
    with pytest.raises(tree.TreeError):
        job.resume(SimpleNamespace(pid=77, _handle=9))
    job.close()
    assert job.handle is None and job.port is None


@pytest.mark.parametrize("delivery", [True, False])
def test_completion_notification_is_never_the_exit_proof(delivery, monkeypatch):
    kernel = KernelDouble([])
    kernel.delivery = delivery
    job = tree.WindowsJob(kernel)

    def wake(timeout):
        kernel.GetQueuedCompletionStatus(
            job.port,
            ctypes.byref(tree.DWORD()),
            ctypes.byref(tree.SIZE_T()),
            ctypes.byref(tree.HANDLE()),
            0,
        )

    monkeypatch.setattr(job.changed, "wait", wake)
    try:
        job.drain(__import__("time").monotonic() + 2)
        assert kernel.members == 0
        assert sum(name == "QueryInformationJobObject" for name, args in kernel.calls) >= 2
    finally:
        job.close()


@pytest.mark.parametrize(
    "failure",
    [None, "timeout", "live-descendants", "assign", "resume", "accounting", "terminate", "drain"],
)
def test_native_helper_owns_before_communicate_and_keeps_failed_ownership(
    tmp_path, monkeypatch, failure
):
    events = []
    group, process = Group(events), Process(events)
    monkeypatch.setattr(tree, "NATIVE_WINDOWS", True)
    monkeypatch.setattr(tree, "WindowsJob", lambda: group)

    def popen(command, **options):
        assert options["creationflags"] & 4
        assert (
            options["creationflags"] & 0x08000000
        )  # decision 756: native helper children have no window
        events.append("spawn-suspended")
        return process

    communicating = [False]

    def communicate(value=None, timeout=None):
        assert events.index("assign") < events.index("resume")
        if communicating[0]:
            assert value is None and 0 <= timeout <= 7
            events.append("pipe-drain")
            return b"stdout", b"stderr"
        communicating[0] = True
        assert value == b"input" and timeout == 7
        if failure == "timeout":
            raise subprocess.TimeoutExpired("inert-helper", timeout)
        process.returncode = 0
        return b"stdout", b"stderr"

    monkeypatch.setattr(tree.subprocess, "Popen", popen)
    monkeypatch.setattr(process, "communicate", communicate, raising=False)
    before = set(tree.PENDING)
    if failure in {"assign", "resume", "accounting", "terminate", "drain"}:
        method = "active" if failure == "accounting" else failure
        monkeypatch.setattr(
            group, method, lambda *args: (_ for _ in ()).throw(tree.TreeError(failure))
        )
    if failure == "live-descendants":
        group.stuck = True
    try:
        if failure is None:
            result = tree.run(
                ["inert-helper"], input=b"input", capture_output=True, timeout=7, cwd=tmp_path
            )
            assert (result.returncode, result.stdout, result.stderr) == (0, b"stdout", b"stderr")
            assert set(tree.PENDING) == before
        else:
            with pytest.raises((tree.TreeError, subprocess.TimeoutExpired)):
                tree.run(
                    ["inert-helper"], input=b"input", capture_output=True, timeout=7, cwd=tmp_path
                )
            if failure in {"terminate", "drain", "live-descendants", "accounting"}:
                assert set(tree.PENDING) > before
            else:
                assert set(tree.PENDING) == before
        assert "childless-kill" not in events or failure == "assign"
        if failure == "timeout":
            assert "pipe-drain" in events and process.stdin.closed
    finally:
        for token in set(tree.PENDING) - before:
            tree.PENDING.pop(token)


@pytest.mark.parametrize("timeout", [None, True, 0, -1, float("inf"), float("nan")])
def test_native_helper_refuses_unbounded_cleanup_before_spawn(monkeypatch, timeout):
    monkeypatch.setattr(tree, "NATIVE_WINDOWS", True)
    monkeypatch.setattr(tree.subprocess, "Popen", lambda *a, **k: pytest.fail("unbounded spawn"))
    with pytest.raises(ValueError, match="positive timeout"):
        tree.run(["inert-helper"], timeout=timeout)


def test_helper_result_waits_for_stop_barrier_even_after_venv_parent_exits(monkeypatch):
    events = []
    group, process = Group(events), Process(events)
    process.returncode = 0
    process.communicate = lambda *a, **k: (b"done", b"")
    # Labelled model: native base-interpreter accounting can outlast parent wait.
    group.active = lambda: 0 if group.terminated else 1
    monkeypatch.setattr(tree, "NATIVE_WINDOWS", True)
    monkeypatch.setattr(tree, "WindowsJob", lambda: group)
    monkeypatch.setattr(tree.subprocess, "Popen", lambda *a, **k: process)
    result = tree.run(["inert-helper"], timeout=7)
    assert result.returncode == 0 and group.terminated
    assert group.active() == 0 and "job-close" in events


@pytest.mark.parametrize("kind", ["worker", "helper"])
def test_unverified_codex_or_native_helper_retains_worktree_lease(acl_world, monkeypatch, kind):
    root, wt, cfg, _calls, _run = acl_world
    if kind == "helper":
        owner = object.__new__(tree.CommandOwner)  # Labelled ownership-only double.
        owner.worker, owner.empty = {"cwd": str(root)}, False
    else:
        owner = SimpleNamespace(worker={"cwd": str(wt)}, empty=False)
    tree.PENDING["synthetic-failed-stop"] = owner
    monkeypatch.setattr(cw, "ROOT", root)
    monkeypatch.setattr(cw, "worker_command", lambda *a: 0)
    try:
        assert tree.pending_for(wt)
        assert not tree.pending_for(root.parent / "unrelated")
        with pytest.raises(cw.sibling("worktree_acl").TreeUnverifiedError, match="lease retained"):
            cw.execute_leased_command(
                None, SimpleNamespace(cmd="start", cwd=str(wt)), {"codex": {"acl": cfg}}, None
            )
        assert list((root / cfg["lease_dir"]).glob("*.lock"))
    finally:
        tree.PENDING.pop("synthetic-failed-stop")


def test_retirement_refuses_a_held_native_turn_lease(acl_world, monkeypatch):
    root, wt, cfg, _calls, _run = acl_world
    entry = {"backend": "codex", "codex": {"acl": cfg}, "cwd": str(wt), "session_id": "unit-retire"}
    monkeypatch.setattr(cw, "ROOT", root)
    monkeypatch.setattr(cw, "RegistryLock", contextlib.nullcontext)
    monkeypatch.setattr(cw, "load", lambda: {"worker": entry})
    monkeypatch.setattr(
        cb, "stored_codex_problem", lambda *a: None
    )  # Binding-only resolved shape double.
    acl = cw.sibling("worktree_acl")
    with acl.lease(root, wt, cfg) as receipt:
        with pytest.raises(SystemExit, match="lease is held"):
            cw.leased_worker_command(None, SimpleNamespace(cmd="retire", name="worker"), None, None)
        assert receipt.exists(), "retirement must preserve the failed stop's lease"


def test_retirement_holds_exclusive_lease_through_cleanup(acl_world, monkeypatch):
    root, wt, cfg, _calls, _run = acl_world
    entry = {"backend": "codex", "codex": {"acl": cfg}, "cwd": str(wt), "session_id": "unit-retire"}
    monkeypatch.setattr(cw, "ROOT", root)
    monkeypatch.setattr(cw, "load", lambda: {"worker": entry})
    monkeypatch.setattr(
        cb, "stored_codex_problem", lambda *a: None
    )  # Binding-only resolved shape double.
    acl = cw.sibling("worktree_acl")

    def cleanup(*args):
        with pytest.raises(ValueError, match="lease is held"), acl.lease(root, wt, cfg):
            pytest.fail("another turn overlapped retirement cleanup")
        return 0

    monkeypatch.setattr(cw, "worker_command", cleanup)
    assert (
        cw.leased_worker_command(None, SimpleNamespace(cmd="retire", name="worker"), None, None)
        == 0
    )
    assert not list((root / cfg["lease_dir"]).glob("*.lock"))


def test_retirement_refuses_replaced_registry_binding(acl_world, monkeypatch):
    root, wt, cfg, _calls, _run = acl_world
    entry = {"backend": "codex", "codex": {"acl": cfg}, "cwd": str(wt), "session_id": "original"}
    replacement = {**entry, "session_id": "replacement"}
    reads = iter([{"worker": entry}, {"worker": entry}, {"worker": replacement}])
    monkeypatch.setattr(cw, "ROOT", root)
    monkeypatch.setattr(cw, "RegistryLock", contextlib.nullcontext)
    monkeypatch.setattr(cw, "load", lambda: next(reads))
    monkeypatch.setattr(
        cb, "stored_codex_problem", lambda *a: None
    )  # Binding-only resolved shape double.
    with pytest.raises(SystemExit, match="binding changed before retirement"):
        cw.leased_worker_command(None, SimpleNamespace(cmd="retire", name="worker"), None, None)
    assert "status" not in replacement
