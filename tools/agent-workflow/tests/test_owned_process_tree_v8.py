"""Post-proof cleanup failures are labelled models, never native fault injection."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import owned_sleeper
import pytest
from test_cli_worker_agy import agy_world as agy_world
from test_cli_worker_agy import launcher as launcher
from test_owned_process_tree import Group, Process, tree
from test_owned_process_tree_host import cb, cw, model


def fail_close():
    raise tree.TreeError("labelled first close failure")


@pytest.mark.parametrize("stage", ["handles", "receipt-write", "receipt-unlink", "pending"])
def test_close_failure_is_not_a_successful_finish_on_reentry(tmp_path, monkeypatch, stage):
    w = model(tmp_path)
    w.controller.proc, w.controller.group, w.controller.assigned = w.proc, w.group, True
    w.group.assign(w.proc)
    original_record = w.controller.record
    if stage == "handles":
        monkeypatch.setattr(w.group, "close", fail_close)
    elif stage == "receipt-write":

        def record(state):
            if state == "closed":
                raise OSError("labelled first receipt failure")
            original_record(state)

        monkeypatch.setattr(w.controller, "record", record)
    elif stage == "receipt-unlink":
        original_unlink = Path.unlink

        def unlink(path, *args, **kwargs):
            if path == w.controller.receipt:
                raise OSError("labelled first unlink failure")
            return original_unlink(path, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", unlink)
    else:

        class BrokenPending(dict):
            def pop(self, key, *args):
                raise OSError("labelled first pending failure")

        monkeypatch.setattr(tree, "PENDING", BrokenPending())
    try:
        with pytest.raises((tree.TreeError, OSError), match="labelled first") as first:
            w.controller.finish(7, None, False)
        before = list(w.events)
        monkeypatch.setattr(
            tree, "time", SimpleNamespace(monotonic=lambda: pytest.fail("cleanup deadline renewed"))
        )
        with pytest.raises(tree.TreeError, match="previous owned-tree") as second:
            w.controller.finish(700, None, False)
        assert second.value.__cause__ is first.value
        assert w.events == before, "failed cleanup replayed proof, handles or deadline"
        assert not w.controller.empty and w.controller.exit_verified
        assert w.worker["_owned_process_exit"] is False
        assert w.worker["tree_unverified"] is True
        assert tree.pending_for(tmp_path)
        assert tree.PENDING[str(w.controller.receipt)] is w.controller
        if w.controller.receipt.exists():
            body = json.loads(w.controller.receipt.read_text(encoding="utf-8"))
            assert body["state"] == "close-failed" and body["process_exit_verified"] is True
    finally:
        dict.pop(tree.PENDING, str(w.controller.receipt), None)


def test_receipt_and_monitor_errors_cannot_replace_first_cleanup_error(tmp_path, monkeypatch):
    w = model(tmp_path)
    w.controller.group, w.controller.assigned = w.group, True
    monkeypatch.setattr(w.group, "close", fail_close)

    def secondary(*args):
        raise OSError("labelled secondary failure")

    monkeypatch.setattr(w.group, "stop_monitor", secondary)
    monkeypatch.setattr(w.controller, "record", secondary)
    try:
        with pytest.raises(tree.TreeError, match="labelled first close") as failure:
            w.controller.finish(7, None, False)
        assert w.controller.exit_error is failure.value
        assert len(failure.value.__notes__) == 2
        assert tree.pending_for(tmp_path)
    finally:
        tree.PENDING.pop(str(w.controller.receipt), None)


@pytest.mark.parametrize("raises", [False, True])
def test_all_native_closes_are_attempted_and_first_error_kept(raises):
    job = object.__new__(tree.WindowsJob)
    job.members, job.handle, job.port, job.monitor = {(11, 1): 101, (12, 2): 102}, 201, 202, None
    calls = []
    first = OSError("first native close exception")

    def close(handle):
        calls.append(handle)
        if handle == 101:
            if raises:
                raise first
            return 0
        if handle == 201:
            raise RuntimeError("later close exception")
        return 1

    job.kernel = SimpleNamespace(CloseHandle=close)
    with pytest.raises((tree.TreeError, OSError)) as failure:
        job.close()
    assert calls == [101, 102, 201, 202]
    assert job.members == {(11, 1): 101} and job.handle == 201 and job.port is None
    if raises:
        assert failure.value is first


@pytest.mark.parametrize("backend", ["codex", "claude", "agy"])
def test_launch_registry_retains_failed_cleanup_after_verified_exit(tmp_path, monkeypatch, backend):
    w = model(tmp_path)
    settle = {"owned_exit_settle_milliseconds": 5}
    w.worker.update(
        backend=backend, codex={"check_timeout_seconds": 17, **settle}, cli=dict(settle)
    )
    registry = dict(w.worker)

    def update(name, session, fields, drop=()):
        registry.update(fields)
        for key in drop:
            registry.pop(key, None)
        return True

    monkeypatch.setattr(cw, "update_entry", update)
    monkeypatch.setattr(cw, "own_start", lambda pid: 123.0)
    monkeypatch.setattr(cw.subprocess, "Popen", w.popen)
    monkeypatch.setattr(tree, "factory", lambda *args, **kw: w.controller)
    monkeypatch.setattr(w.group, "close", fail_close)
    if backend == "agy":
        runtime = {
            "venv_dir": "venv",
            "hooks": {"policy_dir": "owners"},
            "acl": {},
            "agy_command": "inert",
            "shutdown_timeout_seconds": 17,
            "tree_poll_milliseconds": 5,
            **settle,
        }
        ax = {"root": str(tmp_path), "config": {"runtime": runtime}}
        fake = SimpleNamespace(
            require_worker=lambda worker: ax,
            contained=lambda root, value: root / value,
            qualification=lambda value: None,
            # launch_agy_process preflights the command line before any spawn
            check_launch_limits=lambda *args: None,
        )
        original = cw.sibling
        monkeypatch.setattr(
            cw, "sibling", lambda name: fake if name == "agy_backend" else original(name)
        )
        monkeypatch.setattr(cb, "venv_layout", lambda *args: (tmp_path, tmp_path / "python.exe"))
        monkeypatch.setattr(
            cw.sibling("native_authority"), "bootstrap_identity", lambda *a, **kw: None
        )
    try:
        with pytest.raises(tree.TreeError, match="labelled first close"):
            if backend == "agy":
                cw.launch_agy_process(
                    "worker", w.worker, ["inert"], {}, tmp_path / "turn.log", 1, tmp_path / "stderr"
                )
            else:
                cw.launch_windows_process(
                    "worker", w.worker, ["inert"], {}, tmp_path / "turn.log", 1, None, None, 17
                )
        assert registry["tree_unverified"] is True
        assert registry["tree_owner"] == str(w.controller.receipt)
        assert registry["tree_stop_error"] == "TreeError"
        assert registry["worker_pid"] == w.proc.pid
        assert not w.controller.empty and w.controller.exit_verified
        assert tree.pending_for(tmp_path) and not w.worker["_owned_process_exit"]
    finally:
        tree.PENDING.pop(str(w.controller.receipt), None)


def test_agy_close_failure_retains_real_registry_lease_and_scratch(launcher, monkeypatch):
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
        return controller

    monkeypatch.setattr(tree, "factory", factory)
    monkeypatch.setattr(group, "close", fail_close)
    monkeypatch.setattr(w.cw, "launch_turn", w.real_launch)
    monkeypatch.setattr(w.cw.subprocess, "Popen", lambda *a, **kw: proc)
    monkeypatch.setattr(w.cw, "own_start", lambda pid: 123.0)
    try:
        assert w.invoke(*w.start) == 1
        entry = w.cw.load()["worker"]
        assert controllers[0].exit_verified and entry["tree_unverified"] is True
        assert entry["worker_pid"] == proc.pid and Path(entry["tree_owner"]).is_file()
        assert "acl-after" not in w.events and Path(entry["agy"]["scratch"]).exists()
        assert list((w.root / w.cfg["runtime"]["acl"]["lease_dir"]).glob("*.lock"))
        with pytest.raises(SystemExit, match="PM must inspect"):
            w.invoke("retire", "--name", "worker", "--force")
    finally:
        for controller in controllers:
            tree.PENDING.pop(str(controller.receipt), None)


@pytest.mark.parametrize("stream_failure", [False, True])
def test_helper_partial_cleanup_retains_exit_fact_pending_and_first_error(
    tmp_path, monkeypatch, stream_failure
):
    events = []
    proc, group = Process(events), Group(events)
    proc.communicate = lambda *args, **kwargs: (b"done", b"")

    def close():
        events.append("helper-group-close")
        fail_close()

    monkeypatch.setattr(group, "close", close)
    if stream_failure:

        def failed_stream():
            events.append("stream-close-failed")
            raise OSError("first stream cleanup failure")

        proc.stdin.close = failed_stream
    monkeypatch.setattr(tree, "NATIVE_WINDOWS", True)
    monkeypatch.setattr(tree, "WindowsJob", lambda: group)
    monkeypatch.setattr(tree.subprocess, "Popen", lambda *args, **kw: proc)
    before = set(tree.PENDING)
    try:
        with pytest.raises((tree.TreeError, OSError), match="first") as failure:
            tree.run(["inert"], cwd=tmp_path, timeout=17)
        owner = tree.PENDING[next(iter(set(tree.PENDING) - before))]
        assert owner.exit_verified and not owner.empty and owner.exit_error is failure.value
        assert tree.pending_for(tmp_path)
        assert "helper-group-close" in events
        if stream_failure:
            assert isinstance(failure.value, OSError)
    finally:
        for token in set(tree.PENDING) - before:
            tree.PENDING.pop(token)


def test_sleeper_partial_close_never_skips_cleanup_error_on_reentry(tmp_path, monkeypatch):
    events = []
    proc, group = Process(events), Group(events)
    group.handle = 201

    def partial_close():
        events.append("partial-close")
        group.handle = None  # Another retained member failed to close.
        raise tree.TreeError("labelled first close failure")

    monkeypatch.setattr(group, "close", partial_close)
    monkeypatch.setattr(tree, "WindowsJob", lambda: group)
    monkeypatch.setattr(owned_sleeper, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(owned_sleeper.subprocess, "Popen", lambda *args, **kw: proc)
    before = set(tree.PENDING)
    try:
        owned_sleeper.spawn(cw, ["inert"], cwd=tmp_path)
        with pytest.raises(tree.TreeError, match="labelled first close") as first:
            proc._owned_stop()
        calls = list(events)
        with pytest.raises(tree.TreeError, match="previous sleeper cleanup") as second:
            proc._owned_stop()
        assert second.value.__cause__ is first.value and events == calls
        owner = tree.PENDING[next(iter(set(tree.PENDING) - before))]
        assert owner.exit_verified and not owner.empty and tree.pending_for(tmp_path)
    finally:
        for token in set(tree.PENDING) - before:
            tree.PENDING.pop(token)
