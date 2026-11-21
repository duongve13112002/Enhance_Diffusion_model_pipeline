"""TREE-FIX: exit authority reachable with short-lived children; snapshot races; recover-tree."""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from test_owned_process_tree import tree
from test_owned_process_tree_host import KernelDouble, cw


def test_unwitnessed_short_lived_members_do_not_block_zero_active_exit(monkeypatch):
    job = tree.WindowsJob(KernelDouble([]))
    job.members[(77, 1)] = 900
    monkeypatch.setattr(
        job, "accounting", lambda: SimpleNamespace(ActiveProcesses=0, TotalProcesses=41)
    )
    monkeypatch.setattr(job.kernel, "WaitForSingleObject", lambda *a: 0)
    try:
        job.wait_members(time.monotonic() + 7)
    finally:
        job.close()


@pytest.mark.parametrize("active,total", [(1, 41), (0, 0)])
def test_live_member_or_impossible_count_still_refuses_exit(monkeypatch, active, total):
    job = tree.WindowsJob(KernelDouble([]))
    job.members[(77, 1)] = 900
    monkeypatch.setattr(
        job, "accounting", lambda: SimpleNamespace(ActiveProcesses=active, TotalProcesses=total)
    )
    monkeypatch.setattr(job.kernel, "WaitForSingleObject", lambda *a: 0)
    try:
        with pytest.raises(tree.TreeError, match="cannot attest"):
            job.wait_members(time.monotonic() + 7)
    finally:
        job.close()


def test_member_added_during_witness_wait_refuses_exit(monkeypatch):
    job = tree.WindowsJob(KernelDouble([]))
    job.members[(77, 1)] = 900
    totals = iter([5, 6])
    monkeypatch.setattr(
        job, "accounting", lambda: SimpleNamespace(ActiveProcesses=0, TotalProcesses=next(totals))
    )
    monkeypatch.setattr(job.kernel, "WaitForSingleObject", lambda *a: 0)
    try:
        with pytest.raises(tree.TreeError, match="changed after"):
            job.wait_members(time.monotonic() + 7)
    finally:
        job.close()


def snapshot_kernel(monkeypatch, job, replies):
    """Labelled double: each reply is (ok, error, assigned, pids) for one list query."""
    calls = []

    def query(handle, kind, output, size, length):
        if kind != tree.JOB_PROCESS_LIST:
            output._obj.ActiveProcesses = 1
            return 1
        ok, error, assigned, pids = replies[len(calls)]
        capacity = len(output._obj.pids)
        calls.append(capacity)
        written = pids[:capacity]
        output._obj.assigned, output._obj.count = assigned, len(written)
        for index, pid in enumerate(written):
            output._obj.pids[index] = pid
        job.kernel.error = error
        return ok

    monkeypatch.setattr(job.kernel, "QueryInformationJobObject", query)
    retained = []
    monkeypatch.setattr(job, "retain", lambda pid, **kw: retained.append(pid))
    return calls, retained


def test_buffer_too_small_regrows_from_kernel_evidence_and_retains_all(monkeypatch):
    job = tree.WindowsJob(KernelDouble([]))
    calls, retained = snapshot_kernel(
        monkeypatch, job, [(0, tree.ERROR_MORE_DATA, 3, [5, 6, 7]), (1, 0, 3, [5, 6, 7])]
    )
    try:
        job.capture()
        assert calls == [1, 3] and retained == [5, 6, 7]
    finally:
        job.close()


def test_truncated_success_regrows_geometrically(monkeypatch):
    job = tree.WindowsJob(KernelDouble([]))
    calls, retained = snapshot_kernel(monkeypatch, job, [(1, 0, 2, [5, 6]), (1, 0, 2, [5, 6])])
    try:
        job.capture()
        assert calls == [1, 2] and retained == [5, 6]
    finally:
        job.close()


def test_counted_but_unlisted_member_is_a_valid_partial_snapshot(monkeypatch):
    # Host experiment (TREE-FIX task): success with count < assigned although the buffer fit.
    job = tree.WindowsJob(KernelDouble([]))
    calls, retained = snapshot_kernel(monkeypatch, job, [(1, 0, 1, [])])
    try:
        job.capture()
        assert calls == [1] and retained == []
    finally:
        job.close()


@pytest.mark.parametrize("reply", [(0, 5, 0, []), (0, 233, 9, [])])  # 233: not ERROR_MORE_DATA
def test_other_list_query_failures_stay_fatal(monkeypatch, reply):
    job = tree.WindowsJob(KernelDouble([]))
    calls, retained = snapshot_kernel(monkeypatch, job, [reply])
    try:
        with pytest.raises(tree.TreeError, match="incomplete"):
            job.capture()
        assert calls == [1] and not retained
    finally:
        job.close()


def test_reaped_snapshot_pid_is_skipped_but_the_leader_stays_strict(monkeypatch):
    kernel = KernelDouble([])
    job = tree.WindowsJob(kernel)
    monkeypatch.setattr(kernel, "OpenProcess", lambda *a: 0)
    kernel.error = tree.ERROR_INVALID_PARAMETER
    try:
        job.retain(77)
        assert not job.members
        with pytest.raises(tree.TreeError, match="cannot retain"):
            job.retain(77, leader=True)
        kernel.error = 5  # Access denied is not a documented reap race.
        with pytest.raises(tree.TreeError, match="cannot retain"):
            job.retain(78)
    finally:
        job.close()


def test_reused_pid_outside_the_job_is_skipped_and_closed_but_refused_for_the_leader(monkeypatch):
    kernel = KernelDouble([])
    job = tree.WindowsJob(kernel)
    monkeypatch.setattr(kernel, "OpenProcess", lambda *a: 900)
    monkeypatch.setattr(kernel, "GetProcessId", lambda h: 77)
    kernel.member = False
    try:
        job.retain(77)
        assert not job.members
        assert any(name == "CloseHandle" and args == (900,) for name, args in kernel.calls)
        with pytest.raises(tree.TreeError, match="identity or membership"):
            job.retain(77, leader=True)
    finally:
        job.close()


@pytest.mark.skipif(sys.platform != "win32", reason="real Win32 job object")
def test_real_job_with_a_burst_of_short_lived_children_attests_exit():
    job = tree.WindowsJob()
    # Concurrent short-lived children (start /b does not wait), as a worker turn's tool calls are.
    command = ["cmd.exe", "/d", "/c", "for /l %i in (1,1,40) do @start /b cmd.exe /d /c exit 0"]
    options = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    proc = subprocess.Popen(command, **tree.suspended_options(options))
    try:
        job.assign(proc)
        job.resume(proc)
        proc.wait(timeout=120)
        job.drain(time.monotonic() + 60)
        info = job.accounting()
        assert info.ActiveProcesses == 0 and info.TotalProcesses >= 41
        assert info.TotalProcesses >= len(job.members)
    finally:
        with contextlib.suppress(tree.TreeError):
            job.stop_monitor(time.monotonic() + 10)
        if proc.poll() is None:
            job.terminate(time.monotonic() + 10)
            proc.wait(timeout=10)
        job.close()


def recovery_world(tmp_path, monkeypatch, *, launcher="gone", worker="gone", **receipt_change):
    jobs = tmp_path / "cli-jobs"
    (jobs / "w").mkdir(parents=True)
    receipt = jobs / "w" / "abc.tree-owner.json"
    body = {
        "schema": "agy-tree-owner/1",
        "host_pid": 25656,
        "worker": "sess",
        "pid": 13156,
        "created": 2.0,
        "platform": sys.platform,
        "state": "exit-unverified",
    }
    body.update(receipt_change)
    receipt.write_text(json.dumps(body), encoding="utf8")
    entry = {
        "backend": "claude",
        "session_id": "sess",
        "status": "error TreeError",
        "launcher_pid": 25656,
        "launcher_created": 1.0,
        "worker_pid": 13156,
        "worker_created": 2.0,
        "tree_owner": str(receipt),
        "tree_unverified": True,
        "tree_stop_error": "TreeError",
    }
    data, saved = {"w": entry}, []
    states = {"launcher": launcher, "worker": worker}
    monkeypatch.setattr(cw, "JOBS", jobs)
    monkeypatch.setattr(cw, "RegistryLock", contextlib.nullcontext)
    monkeypatch.setattr(cw, "load", lambda: data)
    monkeypatch.setattr(cw, "save", lambda d: saved.append(json.loads(json.dumps(d))))
    monkeypatch.setattr(
        cw, "entry_process_state", lambda e, role: (e.get(f"{role}_pid"), states[role])
    )
    return entry, receipt, saved


def test_recover_tree_releases_the_slot_only_on_gone_identities_and_a_bound_receipt(
    tmp_path, monkeypatch
):
    _entry, receipt, saved = recovery_world(tmp_path, monkeypatch)
    assert cw.recover_tree("w") == 0
    row = saved[-1]["w"]
    assert "tree_unverified" not in row and "tree_owner" not in row
    assert not any(key in row for key in cw.PROCESS_KEYS)
    assert row["status"] == "error TreeError" and row["tree_recovered"]["receipt_state"]
    assert not receipt.exists()


@pytest.mark.parametrize(
    "change",
    [
        {"launcher": "alive"},
        {"launcher": "unknown"},
        {"worker": "alive"},
        {"worker": "unknown"},
        {"worker_session": "other"},
        {"host_pid": 1},
        {"pid": 1},
        {"state": "closed"},
        {"schema": "other/1"},
        {"platform": "other-os"},
        {"created": 3.0},
        {"created": None},
        {"backend": "codex"},
        {"backend": "agy"},
        {"legacy": True},
        {"no_receipt": True},
    ],
)
def test_recover_tree_refuses_without_mechanical_evidence(tmp_path, monkeypatch, change):
    states = {key: change[key] for key in ("launcher", "worker") if key in change}
    receipt_change = {
        k: v
        for k, v in change.items()
        if k in {"host_pid", "pid", "created", "state", "schema", "platform"}
    }
    if "worker_session" in change:
        receipt_change["worker"] = change["worker_session"]
    entry, receipt, saved = recovery_world(tmp_path, monkeypatch, **states, **receipt_change)
    if "backend" in change:
        entry["backend"] = change["backend"]
    if "legacy" in change:
        entry.pop("launcher_created")
    if "no_receipt" in change:
        receipt.unlink()
    with pytest.raises(SystemExit, match="refused"):
        cw.recover_tree("w")
    assert not saved and entry["tree_unverified"] is True
    assert receipt.exists() or "no_receipt" in change


def test_recover_tree_refuses_a_receipt_outside_the_job_directory(tmp_path, monkeypatch):
    entry, receipt, saved = recovery_world(tmp_path, monkeypatch)
    outside = tmp_path / "elsewhere.tree-owner.json"
    outside.write_text(receipt.read_text(encoding="utf8"), encoding="utf8")
    entry["tree_owner"] = str(outside)
    with pytest.raises(SystemExit, match="outside the job directory"):
        cw.recover_tree("w")
    assert not saved and outside.exists()


def test_recover_tree_releases_the_row_even_when_the_receipt_cannot_be_removed(
    tmp_path, monkeypatch, capsys
):
    _entry, receipt, saved = recovery_world(tmp_path, monkeypatch)

    def refuse(self, *a, **k):
        raise PermissionError("held open")

    monkeypatch.setattr(type(receipt), "unlink", refuse)
    assert cw.recover_tree("w") == 0
    assert "tree_unverified" not in saved[-1]["w"] and receipt.exists()
    assert "could not remove" in capsys.readouterr().err


@pytest.mark.parametrize("backend", ["codex", "agy", None])
def test_recover_tree_refuses_rows_whose_turn_path_left_more_than_the_tree(
    tmp_path, monkeypatch, backend
):
    # Only the Claude turn path leaves the owned tree as its sole unfinished obligation.
    entry, receipt, saved = recovery_world(tmp_path, monkeypatch)
    if backend is None:
        entry.pop("backend")
    else:
        entry["backend"] = backend
    with pytest.raises(SystemExit, match="ACL check and scratch cleanup"):
        cw.recover_tree("w")
    assert not saved and receipt.exists()


@pytest.mark.parametrize(("receipt_pid", "recovers"), [(None, True), (13156, False)])
def test_recover_tree_accepts_an_unrecorded_worker_only_when_no_process_was_spawned(
    tmp_path, monkeypatch, receipt_pid, recovers
):
    # finish() failing before on_spawn leaves no worker_pid; the receipt pid is then
    # proc.pid, so only a never-spawned tree (null receipt pid) has nothing to prove.
    entry, receipt, saved = recovery_world(
        tmp_path, monkeypatch, worker=cw.NO_PID, pid=receipt_pid, created=None
    )
    entry.pop("worker_pid")
    entry.pop("worker_created")
    if recovers:
        assert cw.recover_tree("w") == 0
        assert "tree_unverified" not in saved[-1]["w"] and not receipt.exists()
    else:
        with pytest.raises(SystemExit, match="does not bind"):
            cw.recover_tree("w")
        assert not saved and receipt.exists()


def test_recoverable_receipt_states_are_unverified_states_the_owner_writes():
    import ast
    from pathlib import Path

    # Every OwnedTree.record(...) state literal, in the owner and in the Agy launcher.
    written = {
        arg.value
        for module in (tree, cw)
        for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding="utf8")))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "record"
        for arg in ast.walk(node)
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
    }
    assert written >= cw.RECOVERABLE_RECEIPT_STATES
    # `closed` is proven exit (then unlinked); `gated` is the Agy wrapper gate.
    assert written - cw.RECOVERABLE_RECEIPT_STATES == {"closed", "gated"}


def test_recover_tree_on_a_verified_row_changes_nothing(tmp_path, monkeypatch):
    entry, receipt, saved = recovery_world(tmp_path, monkeypatch)
    entry.pop("tree_unverified")
    with pytest.raises(SystemExit, match="no unverified owned tree"):
        cw.recover_tree("w")
    assert not saved and receipt.exists()
