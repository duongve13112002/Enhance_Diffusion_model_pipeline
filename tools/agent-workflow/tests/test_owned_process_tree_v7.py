"""Merged v6 findings: labelled identity, race and failure models; no native spawns."""

from __future__ import annotations

import ast
import contextlib
import inspect
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fake_launcher_tree import reap_handles
from hypothesis import given
from hypothesis import strategies as st
from test_owned_process_tree import Group, Process, tree
from test_owned_process_tree_host import KernelDouble, cb, cw, model
from test_worktree_acl import acl_world as acl_world


class ExitingJob(Group):
    """Accounting is zero while an identity-bound member has not signaled."""

    def __init__(self, events):
        super().__init__(events)
        self.closed = False

    def wait_members(self, deadline):
        self.events.append(("member-fence", deadline))
        raise tree.TreeError("unsignaled descendant witness")

    def drain(self, deadline):
        tree.wait_empty(self, deadline, 10)

    def close(self):
        self.closed = True
        super().close()


@pytest.mark.parametrize("poll", [None, 19])
def test_finish_keeps_authority_until_descendant_handle_signals(tmp_path, poll):
    events, worker = [], {"session_id": "v7-fence", "cwd": str(tmp_path)}
    job = ExitingJob(events)
    controller = tree.OwnedTree(
        worker,
        tmp_path / "owners",
        tmp_path / "python.exe",
        tmp_path / "wrapper.py",
        lambda *a: True,
        platform="win32",
        job_factory=lambda: job,
    )
    controller.proc = Process(events)
    job.assign(controller.proc)
    controller.group, controller.assigned = job, True
    worker["_owned_process_exit"] = False
    try:
        with pytest.raises(tree.TreeError, match="unsignaled"):
            controller.finish(7, poll, False)
        assert not controller.empty and not worker["_owned_process_exit"]
        assert not job.closed and controller.receipt.is_file()
        assert tree.pending_for(tmp_path)
    finally:
        tree.PENDING.pop(str(controller.receipt), None)


def test_helper_cannot_return_or_clear_pending_for_unsignaled_member(tmp_path, monkeypatch):
    events = []
    job, proc = ExitingJob(events), Process(events)
    proc.communicate = lambda *a, **kw: (b"done", b"")
    monkeypatch.setattr(tree, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(tree, "WindowsJob", lambda: job)
    monkeypatch.setattr(tree.subprocess, "Popen", lambda *a, **kw: proc)
    before = set(tree.PENDING)
    try:
        with pytest.raises(tree.TreeError, match="unsignaled"):
            tree.run(["inert"], timeout=7, cwd=tmp_path)
        assert tree.pending_for(tmp_path) and not job.closed
    finally:
        for token in set(tree.PENDING) - before:
            tree.PENDING.pop(token)


def test_failed_exit_proof_never_gets_a_new_deadline_on_reentry(tmp_path):
    w = model(tmp_path)
    w.controller.proc, w.controller.group, w.controller.assigned = w.proc, w.group, True
    w.group.assign(w.proc)
    w.group.stuck = True
    w.worker["_owned_process_exit"] = False
    try:
        with pytest.raises(tree.TreeError):
            w.controller.finish(7, None, False)
        before = list(w.events)
        w.group.stuck = False  # Late completion cannot silently erase failed exit proof.
        with pytest.raises(tree.TreeError, match="previous owned-tree exit proof failed"):
            w.controller.finish(700, None, False)
        assert w.events == before and not w.worker["_owned_process_exit"]
        assert tree.pending_for(tmp_path) and w.controller.receipt.exists()
    finally:
        tree.PENDING.pop(str(w.controller.receipt), None)


@pytest.mark.parametrize("result", [258, 0xFFFFFFFF])
def test_zero_accounting_cannot_replace_member_signal(monkeypatch, result):
    job = tree.WindowsJob(KernelDouble([]))
    job.members[(77, 123456)] = 900
    monkeypatch.setattr(
        job, "accounting", lambda: SimpleNamespace(ActiveProcesses=0, TotalProcesses=1)
    )
    monkeypatch.setattr(job.kernel, "WaitForSingleObject", lambda *a: result)
    try:
        with pytest.raises(tree.TreeError, match="signaled exit witness"):
            job.wait_members(__import__("time").monotonic() + 7)
        assert job.members and job.handle is not None
    finally:
        job.close()  # Fake API/model only; no real process exists.


@given(st.lists(st.booleans(), max_size=7), st.integers(-2, 2), st.integers(0, 1))
def test_property_exit_authority_is_zero_active_accounting_plus_every_witness(
    signals, missing, active
):
    # TREE-FIX: unwitnessed short-lived members (missing > 0) no longer block exit;
    # fewer counted than witnessed (missing < 0) is impossible and refused.
    job = tree.WindowsJob(KernelDouble([]))
    job.members = {(index + 10, index + 1000): index + 100 for index in range(len(signals))}
    job.accounting = lambda: SimpleNamespace(
        ActiveProcesses=active, TotalProcesses=max(0, len(signals) + missing)
    )
    job.kernel.WaitForSingleObject = lambda handle, timeout: 0 if signals[handle - 100] else 258
    try:
        if active or not all(signals) or max(0, len(signals) + missing) < len(signals):
            with pytest.raises(tree.TreeError):
                job.wait_members(__import__("time").monotonic() + 7)
        else:
            job.wait_members(__import__("time").monotonic() + 7)
    finally:
        job.close()


def test_all_member_waits_share_the_configured_absolute_deadline(monkeypatch):
    job = tree.WindowsJob(KernelDouble([]))
    job.members = {(77, 1): 900, (78, 2): 901}
    waits, moments = [], iter([100.0, 100.0, 110.0])
    monkeypatch.setattr(tree, "time", SimpleNamespace(monotonic=lambda: next(moments)))
    monkeypatch.setattr(
        job, "accounting", lambda: SimpleNamespace(ActiveProcesses=0, TotalProcesses=2)
    )
    monkeypatch.setattr(
        job.kernel, "WaitForSingleObject", lambda handle, timeout: waits.append(timeout) or 0
    )
    try:
        job.wait_members(123.0)
        assert waits == [23000, 13000]
    finally:
        job.close()


@pytest.mark.parametrize(
    ("wrong", "leader"),
    # A pid or time mismatch refuses any witness; a non-member refuses only the leader
    # (a non-leader snapshot pid outside the job is skipped: v9 reused-pid test).
    [("pid", True), ("pid", False), ("times", True), ("times", False), ("membership", True)],
)
def test_unbound_member_identity_refuses_and_closes_opened_handle(monkeypatch, wrong, leader):
    kernel = KernelDouble([])
    job = tree.WindowsJob(kernel)
    monkeypatch.setattr(kernel, "OpenProcess", lambda *a: 900)
    monkeypatch.setattr(kernel, "GetProcessId", lambda h: 88 if wrong == "pid" else 77)
    monkeypatch.setattr(kernel, "GetProcessTimes", lambda *a: int(wrong != "times"))
    if wrong == "membership":
        kernel.member = False
    try:
        with pytest.raises(tree.TreeError, match="identity or membership"):
            job.retain(77, leader=leader)
        assert not job.members
        assert any(name == "CloseHandle" and args == (900,) for name, args in kernel.calls)
    finally:
        job.close()


def test_missing_notification_is_not_an_exit_witness(monkeypatch):
    job = tree.WindowsJob(KernelDouble([]))
    monkeypatch.setattr(job.kernel, "GetQueuedCompletionStatus", lambda *a: 0)
    job.collect()
    monkeypatch.setattr(
        job, "accounting", lambda: SimpleNamespace(ActiveProcesses=0, TotalProcesses=1)
    )
    try:
        with pytest.raises(tree.TreeError, match="collection failed"):
            job.wait_members(__import__("time").monotonic() + 7)
    finally:
        job.close()


def test_more_ids_than_assigned_and_buffer_overflow_never_attest_completeness(monkeypatch):
    # A short list is a valid partial snapshot (v9 counted-but-unlisted test).
    job = tree.WindowsJob(KernelDouble([]))
    monkeypatch.setattr(job, "active", lambda: 1)

    def more_ids_than_assigned(handle, kind, output, size, length):
        output._obj.assigned, output._obj.count = 1, 2
        return 1

    monkeypatch.setattr(job.kernel, "QueryInformationJobObject", more_ids_than_assigned)
    try:
        with pytest.raises(tree.TreeError, match="incomplete"):
            job.capture()
        monkeypatch.setattr(job, "active", lambda: 0xFFFFFFFF)
        with pytest.raises(tree.TreeError, match="buffer length"):
            job.capture()
    finally:
        job.close()


@pytest.mark.parametrize("joins", [True, False])
def test_collector_join_uses_same_deadline_and_never_closes_live_reader(monkeypatch, joins):
    job = tree.WindowsJob(KernelDouble([]))
    job.members[(77, 123)] = 900
    alive, waits, posts = [True], [], []

    def join(timeout):
        waits.append(timeout)
        alive[0] = not joins

    job.monitor = SimpleNamespace(is_alive=lambda: alive[0], join=join)
    monkeypatch.setattr(tree, "time", SimpleNamespace(monotonic=lambda: 100.0))
    monkeypatch.setattr(job.kernel, "PostQueuedCompletionStatus", lambda *a: posts.append(a) or 1)
    monkeypatch.setattr(
        job, "accounting", lambda: SimpleNamespace(ActiveProcesses=0, TotalProcesses=1)
    )
    monkeypatch.setattr(job.kernel, "WaitForSingleObject", lambda *a: 0)
    try:
        if joins:
            job.wait_members(109.0)
        else:
            with pytest.raises(tree.TreeError, match="collector exceeded"):
                job.wait_members(109.0)
            with pytest.raises(tree.TreeError, match="live witness collector"):
                job.close()
            assert job.handle is not None and job.members
        assert waits == [9.0] and len(posts) == 1
        assert posts[0][2] == tree.STOP_COMPLETION_KEY
    finally:
        alive[0] = False  # Synthetic reader; no thread/process was started.
        job.close()


def test_capture_failure_still_stops_the_owned_job_and_refuses_exit(monkeypatch):
    kernel, job = KernelDouble([]), None
    job = tree.WindowsJob(kernel)
    monkeypatch.setattr(
        job, "capture", lambda *args: (_ for _ in ()).throw(tree.TreeError("snapshot"))
    )
    monkeypatch.setattr(
        job, "accounting", lambda: SimpleNamespace(ActiveProcesses=0, TotalProcesses=0)
    )
    try:
        job.terminate(time.monotonic() + 7)
        assert any(name == "TerminateJobObject" for name, args in kernel.calls)
        with pytest.raises(tree.TreeError, match="collection failed"):
            job.wait_members(__import__("time").monotonic() + 7)
    finally:
        job.close()


@pytest.mark.parametrize("failure", ["popen", "assign", "record", "on_spawn", "resume"])
def test_start_direct_assigns_before_callbacks_and_reaps_its_own_failure(
    tmp_path, monkeypatch, failure
):
    w = model(tmp_path)

    def fail(*a, **kw):
        raise OSError("injected " + failure)

    if failure in {"assign", "resume"}:
        monkeypatch.setattr(w.group, failure, fail)
    if failure == "record":
        original = w.controller.record
        monkeypatch.setattr(
            w.controller, "record", lambda state: fail() if state == "assigned" else original(state)
        )

    def callback(*args):
        assert w.group.proc is w.proc, "callback ran while suspended child was unowned"
        w.events.append("callback")
        return fail() if failure == "on_spawn" else 123.0

    try:
        with pytest.raises(OSError, match="injected"):
            kwargs = {"popen": fail if failure == "popen" else w.popen}
            if "cleanup_timeout_seconds" in inspect.signature(w.controller.start_direct).parameters:
                kwargs["cleanup_timeout_seconds"] = 9
            w.controller.start_direct(["inert"], {}, callback, **kwargs)
        assert w.controller.empty and w.worker["_owned_process_exit"]
        assert str(w.controller.receipt) not in tree.PENDING
        assert w.proc.returncode is not None or failure == "popen"
        if "callback" in w.events:
            assert w.events.index("assign") < w.events.index("callback")
    finally:
        tree.PENDING.pop(str(w.controller.receipt), None)


def test_stalled_collector_cannot_hold_teardown_past_its_deadline():
    job = tree.WindowsJob(KernelDouble([]))
    job.kernel.members = 0
    entered, release = threading.Event(), threading.Event()

    def blocked_reader():
        with job.condition:
            entered.set()
            assert release.wait(30), "test-only reader release deadline"

    reader = threading.Thread(target=blocked_reader)
    reader.start()
    try:
        assert entered.wait(30)
        with pytest.raises(tree.TreeError, match="lock exceeded"):
            job.drain(time.monotonic())
    finally:
        release.set()
        reader.join(timeout=30)
        assert not reader.is_alive()
        job.close()


@pytest.mark.parametrize("timeout", [None, "9", True, 0, -1, float("nan"), float("inf")])
def test_startup_refuses_unbounded_failure_cleanup_before_spawn(tmp_path, timeout):
    w = model(tmp_path)
    with pytest.raises(ValueError, match="finite positive"):
        w.controller.start_direct(
            ["inert"],
            {},
            lambda *a: None,
            popen=lambda *a, **kw: pytest.fail("unbounded spawn"),
            cleanup_timeout_seconds=timeout,
        )


def test_native_cleanup_raced_termination_still_waits_and_closes_every_handle():
    waits, closed = iter([258, 0, 258, 0]), []
    kernel = SimpleNamespace(
        WaitForSingleObject=lambda *a: next(waits),
        TerminateProcess=lambda *a: 0,
        GetLastError=lambda: 5,
    )
    rows = reap_handles([100, 101], kernel, closer=closed.append)
    assert closed == [100, 101]
    assert all(
        row["terminate_result"] == 0
        and row["terminate_last_error"] == 5
        and row["wait_result"] == 0
        for row in rows
    )


def test_cleanup_failure_does_not_skip_other_waits_or_handle_closes():
    waits, closed = iter([258, 258, 258, 0]), []
    kernel = SimpleNamespace(
        WaitForSingleObject=lambda *a: next(waits),
        TerminateProcess=lambda *a: 0,
        GetLastError=lambda: 5,
    )

    def close(handle):
        closed.append(handle)
        if handle == 100:
            raise OSError("labelled close failure")

    rows = reap_handles([100, 101], kernel, closer=close)
    assert closed == [100, 101]
    assert rows[0]["wait_result"] == 258 and "close_exception" in rows[0]
    assert rows[1]["wait_result"] == 0


def test_native_finally_waits_after_raced_terminate_and_closes_full_set(tmp_path):
    source = ast.parse(
        Path(__file__).with_name("test_owned_process_tree_native.py").read_text("utf8")
    )
    function = next(node for node in source.body if isinstance(node, ast.FunctionDef))
    outer = next(node for node in function.body if isinstance(node, ast.Try))
    waits, closed = iter([258, 0, 258, 0]), []
    kernel = SimpleNamespace(
        WaitForSingleObject=lambda *a: next(waits),
        TerminateProcess=lambda *a: 0,
        GetLastError=lambda: 5,
    )
    namespace = {
        "controller": SimpleNamespace(group=None),
        "handles": [100, 101],
        "kernel": kernel,
        "close": closed.append,
        "sys": sys,
        "json": json,
        "tmp_path": tmp_path,
        "reap_handles": lambda handles, api: reap_handles(handles, api, closer=closed.append),
    }
    exec(
        compile(
            ast.Module(body=outer.finalbody, type_ignores=[]), "native-fixture-finally", "exec"
        ),
        namespace,
    )
    assert closed == [100, 101]


@pytest.mark.parametrize("old_backend", ["codex", "claude"])
@pytest.mark.parametrize("new_backend", ["codex", "agy"])
def test_unleased_retirement_snapshot_cannot_clean_native_replacement(
    acl_world, monkeypatch, old_backend, new_backend
):
    root, wt, policy, _calls, _run = acl_world
    old = {"backend": old_backend, "codex": {}, "cwd": str(wt), "session_id": "old"}
    replacement = {
        "backend": new_backend,
        "codex": {"acl": policy},
        "cwd": str(wt),
        "session_id": "new",
        "status": "idle",
    }
    reads, cleaned = iter([{"worker": old}, {"worker": replacement}]), []
    monkeypatch.setattr(cw, "ROOT", root)
    monkeypatch.setattr(cw, "RegistryLock", contextlib.nullcontext)
    monkeypatch.setattr(cw, "load", lambda: next(reads))
    monkeypatch.setattr(cb, "stored_codex_problem", lambda cx: "invalid" if not cx else None)
    monkeypatch.setattr(cw, "save", lambda *a: pytest.fail("replacement registry changed"))
    monkeypatch.setattr(cw, "clean_scratch", lambda *a, **kw: cleaned.append(a))
    acl = cw.sibling("worktree_acl")
    with acl.lease(root, wt, policy), pytest.raises(SystemExit, match="binding changed"):
        cw.leased_worker_command(None, SimpleNamespace(cmd="retire", name="worker"), None, None)
    assert not cleaned


@pytest.mark.parametrize("backend", ["codex", "agy"])
def test_even_matching_valid_native_retirement_requires_a_lease(tmp_path, monkeypatch, backend):
    entry = {
        "backend": backend,
        "codex": {"valid": True},
        "cwd": str(tmp_path),
        "session_id": "same",
    }
    monkeypatch.setattr(cw, "RegistryLock", contextlib.nullcontext)
    monkeypatch.setattr(cw, "load", lambda: {"worker": entry})
    monkeypatch.setattr(cb, "stored_codex_problem", lambda *a: None)
    with pytest.raises(SystemExit, match="matching worktree lease"):
        cw.worker_command(
            None, SimpleNamespace(cmd="retire", name="worker"), None, None, None, (dict(entry),)
        )
