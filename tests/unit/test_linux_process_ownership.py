"""Mock contracts on both OSes; real tiny process trees only on Linux CPU CI."""

from __future__ import annotations

import array
import ast
import contextlib
import errno
import json
import os
import signal
import socket
import subprocess
import sys
import sysconfig
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

import image_correction.linux_process_ownership as ownership
from image_correction.sam3_process_ownership import ProcessOwnershipError
from tests.config_factories import make_editor_service_config
from tests.support.module_view import ModuleView


@pytest.fixture(autouse=True)
def mock_linux_kill_constant_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    if sys.platform != "linux":
        monkeypatch.setattr(ownership, "sys", SimpleNamespace(platform="linux"))
        monkeypatch.setattr(ownership.signal, "SIGKILL", 9, raising=False)
        monkeypatch.setattr(ownership.socket, "AF_UNIX", 1, raising=False)
        monkeypatch.setattr(ownership.socket, "SOCK_SEQPACKET", 5, raising=False)


@pytest.mark.parametrize("set_result,get_result,flag", [(1, 0, 1), (0, 1, 1), (0, 0, 0)])
def test_subreaper_setup_fails_closed_with_mock_kernel(
    monkeypatch: pytest.MonkeyPatch, set_result: int, get_result: int, flag: int
) -> None:
    def prctl(option: int, argument: object, *_: object) -> int:
        if option == ownership.PR_SET_CHILD_SUBREAPER:
            return set_result
        argument._obj.value = flag
        return get_result

    monkeypatch.setattr(ownership.sys, "platform", "linux")
    monkeypatch.setattr(ownership.ctypes, "CDLL", lambda *a, **k: SimpleNamespace(prctl=prctl))
    monkeypatch.setattr(ownership, "_direct_children", lambda: ())
    with pytest.raises(ProcessOwnershipError, match="PR_SET/GET_CHILD_SUBREAPER"):
        ownership.establish_linux_subreaper()


def test_subreaper_selection_verifies_flag_and_procfs_with_mock_kernel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []

    def prctl(option: int, argument: object, *_: object) -> int:
        calls.append(option)
        if option == ownership.PR_GET_CHILD_SUBREAPER:
            argument._obj.value = 1
        return 0

    monkeypatch.setattr(ownership.sys, "platform", "linux")
    monkeypatch.setattr(ownership.ctypes, "CDLL", lambda *a, **k: SimpleNamespace(prctl=prctl))
    monkeypatch.setattr(ownership, "_direct_children", lambda: ())
    ownership.establish_linux_subreaper()
    assert calls == [ownership.PR_SET_CHILD_SUBREAPER, ownership.PR_GET_CHILD_SUBREAPER]
    monkeypatch.setattr(ownership, "_direct_children", lambda: (_ for _ in ()).throw(OSError()))
    with pytest.raises(ProcessOwnershipError, match="readable procfs"):
        ownership.establish_linux_subreaper()


def test_non_linux_launch_refuses_without_popen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ownership.sys, "platform", "win32")
    monkeypatch.setattr(ownership.subprocess, "Popen", lambda *a, **k: pytest.fail("fallback"))
    with pytest.raises(ownership.LinuxLaunchError, match="unavailable on this platform") as failure:
        ownership.LinuxOwnedProcess.spawn(
            argv=[sys.executable],
            cwd=Path.cwd(),
            env={},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            startup_timeout_seconds=2.3,
            shutdown_seconds=0.17,
            kill_seconds=0.29,
        )
    assert failure.value.owner is None and failure.value.cleanup_verified


@pytest.mark.parametrize("value", [True, 0.0, -1.0, float("nan"), float("inf")])
def test_linux_ownership_rejects_invalid_deadlines(value: float) -> None:
    with pytest.raises(ValueError, match="finite positive"):
        ownership.validate_linux_ownership_bounds(value)


@pytest.mark.parametrize(
    "proof",
    [
        {},
        {"kind": "done", "reaped": False, "code": 0},
        {"kind": "done", "reaped": True, "code": True},
    ],
)
def test_missing_or_invalid_reaping_proof_never_marks_cleanup(proof: dict[str, object]) -> None:
    parent, child = socket.socketpair()
    try:
        process = ownership.LinuxOwnedProcess(
            SimpleNamespace(pid=12, stdin=None, stdout=None), parent, 0.17, 0.29
        )
        with pytest.raises(ProcessOwnershipError, match="unverified"):
            process._accept_done(proof)
        assert not process.cleanup_verified
        with pytest.raises(ProcessOwnershipError, match="before verified"):
            process.close()
    finally:
        parent.close()
        child.close()


def test_cleanup_uses_nondefault_grace_kill_and_adoption_with_mock_kernel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [0.0]
    stages = [False, False, False, False, True]
    signals: list[int] = []
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, monotonic=lambda: clock[0]))
    monkeypatch.setattr(
        ownership.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    )
    monkeypatch.setattr(ownership, "_reap", lambda pid, code, *a: (stages.pop(0), -9))
    monkeypatch.setattr(ownership, "_signal_direct", lambda sig, *a: signals.append(sig))
    assert ownership._cleanup(101, None, 0.017, 0.029) == -9
    assert signals == [signal.SIGTERM, signal.SIGTERM, signal.SIGTERM, signal.SIGKILL]
    assert clock[0] == pytest.approx(0.027)


def test_cleanup_deadline_failure_cannot_certify_reaping(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [0.0]
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, monotonic=lambda: clock[0]))
    monkeypatch.setattr(
        ownership.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    )
    monkeypatch.setattr(ownership, "_reap", lambda pid, code, *a: (False, code))
    monkeypatch.setattr(ownership, "_signal_direct", lambda sig, *a: None)
    with pytest.raises(ProcessOwnershipError, match="configured deadline"):
        ownership._cleanup(101, None, 0.017, 0.029)
    assert clock[0] == pytest.approx(0.046)


def test_reaping_requires_kernel_echild_and_retains_worker_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = iter([(101, 7 << 8), (102, 0), ChildProcessError(errno.ECHILD, "no children")])

    def waitpid(pid: int, flags: int) -> tuple[int, int]:
        assert pid == -1 and flags == 1  # POSIX WNOHANG ABI in this test double.
        event = next(events)
        if isinstance(event, Exception):
            raise event
        return event

    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, WNOHANG=1))
    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, waitpid=waitpid))
    monkeypatch.setattr(
        ownership.os, "waitstatus_to_exitcode", lambda status: status >> 8, raising=False
    )
    assert ownership._reap(101, None) == (True, 7)


def test_linux_editor_callsite_uses_configured_bounds_and_reaping_proof_mock(
    project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from test_editor_process import FixtureProcess

    import image_correction.editor_process as module

    observed: dict[str, object] = {}

    class Process:
        stdin = None
        stdout = None
        code = None

        @classmethod
        def spawn(cls, **kwargs: object) -> Process:
            observed.update(kwargs)
            return cls()

        def poll(self) -> int | None:
            return self.code

        def process_ids(self) -> tuple[int, ...]:
            return (101, 102)

        def stop(self) -> None:
            self.code = 0

        def wait(self, *, timeout: float) -> int:
            assert self.code == 0
            return self.code

        def close(self) -> None:
            assert self.code == 0

    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(module, "LinuxOwnedProcess", Process)
    monkeypatch.setattr(module, "project_editor_environment", lambda _config: {})
    adapter = FixtureProcess(project_root)
    adapter.config = replace(
        adapter.config, startup_timeout_seconds=8.2, shutdown_seconds=0.31, kill_seconds=0.73
    )
    adapter._start()
    assert observed["startup_timeout_seconds"] == 8.2
    assert observed["shutdown_seconds"] == 0.31
    assert observed["kill_seconds"] == 0.73
    assert adapter._owned_process_ids() == (101, 102)
    adapter._stop("closed", graceful=False)
    assert adapter.snapshot().cleanup_verified
    assert adapter.snapshot().ownership == "linux_subreaper_guardian"


def test_linux_http_preflight_uses_configured_startup_and_total_teardown_mock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, object] = {}
    stopped: list[bool] = []

    def spawn(**kwargs: object) -> object:
        observed.update(kwargs)
        return SimpleNamespace(stop=lambda: stopped.append(True))

    monkeypatch.setattr(ownership.LinuxOwnedProcess, "spawn", spawn)
    ownership.check_linux_ownership_setup(Path(sys.executable), Path.cwd(), 3.7, 0.82)
    assert observed["startup_timeout_seconds"] == 3.7
    assert observed["shutdown_seconds"] == pytest.approx(0.41)
    assert observed["kill_seconds"] == pytest.approx(0.41)
    assert stopped == [True]


def test_supervisor_refuses_before_spawning_when_subreaper_setup_fails_mock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        ownership,
        "establish_linux_subreaper",
        lambda: (_ for _ in ()).throw(ProcessOwnershipError("subreaper refused")),
    )
    monkeypatch.setattr(ownership.subprocess, "Popen", lambda *a, **k: pytest.fail("worker ran"))
    with pytest.raises(ProcessOwnershipError, match="subreaper refused"):
        ownership._supervise(
            SimpleNamespace(set_inheritable=lambda _v: None), [sys.executable], 0.17, 0.29
        )


@pytest.mark.parametrize("command", [b"", b'{"kind":"stop"}\n', b'{"kind":"kill"}\n'])
def test_supervisor_owner_eof_or_stop_always_reaps_before_proof_mock(
    monkeypatch: pytest.MonkeyPatch,
    command: bytes,
) -> None:
    events: list[object] = []
    worker = SimpleNamespace(pid=101, returncode=None)
    monkeypatch.setattr(ownership, "establish_linux_subreaper", lambda: events.append("subreaper"))
    monkeypatch.setattr(ownership.signal, "signal", lambda *a: None)
    monkeypatch.setattr(ownership.subprocess, "Popen", lambda *a, **k: worker)
    monkeypatch.setattr(ownership, "_reap", lambda *a: (False, None))
    selects = iter([([], [], []), (["ready"], [], [])])
    monkeypatch.setattr(ownership.select, "select", lambda *a: next(selects))
    monkeypatch.setattr(ownership, "_signal_direct", lambda sig, *a: events.append(sig))
    monkeypatch.setattr(ownership, "_cleanup", lambda *a: events.append("ECHILD") or -9)
    monkeypatch.setattr(ownership, "_send", lambda control, payload: events.append(payload))
    monkeypatch.setattr(ownership, "_detach_worker_pipes", lambda: None)
    control = SimpleNamespace(recv=lambda bound, *a: command, set_inheritable=lambda value: None)
    assert ownership._supervise(control, [sys.executable, "--parent-pid", "12"], 0.17, 0.29) == 0
    assert events[0] == "subreaper"
    assert not any(isinstance(event, dict) and event.get("kind") == "error" for event in events)
    assert events[-2:] == ["ECHILD", {"kind": "done", "reaped": True, "code": -9}]
    assert worker.returncode == -9


def test_guardian_thread_process_and_reap_bounds_fail_closed_mock(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = project_tmp / "101" / "task" / "101"
    task.mkdir(parents=True)
    (task / "children").write_text("102 103 104", encoding="utf-8")
    monkeypatch.setattr(ownership, "Path", lambda path: project_tmp)
    monkeypatch.setattr(ownership, "MAX_OWNED_PROCESSES", 2)
    with pytest.raises(ProcessOwnershipError, match="exceeded its bound"):
        ownership._children(101)
    (task / "children").write_text("", encoding="utf-8")
    for name in ("102", "103"):
        other = task.parent / name
        other.mkdir()
        (other / "children").write_text("", encoding="utf-8")
    with pytest.raises(ProcessOwnershipError, match="thread enumeration"):
        ownership._children(101)
    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, WNOHANG=1))
    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, waitpid=lambda *a: (102, 0)))
    assert ownership._reap(101, 0) == (False, 0)  # Batch limit is never ECHILD proof.


@pytest.mark.parametrize("raw", [b"", b"[]\n", b"invalid\n", b"x" * 65])
def test_control_eof_malformed_and_oversized_frames_fail_closed(
    raw: bytes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ownership, "MAX_CONTROL_BYTES", 64)
    parent, child = socket.socketpair()
    try:
        process = ownership.LinuxOwnedProcess(
            SimpleNamespace(pid=12, stdin=None, stdout=None), parent, 0.17, 0.29
        )
        if raw:
            child.sendall(raw)
        child.close()
        expected = "bounded frame size" if len(raw) > 64 else "absent" if not raw else "malformed"
        with pytest.raises(ProcessOwnershipError, match=expected):
            process._receive()
        assert not process.cleanup_verified
        with pytest.raises(ProcessOwnershipError, match="frame exceeded"):
            ownership._send(parent, {"padding": "x" * 65})
    finally:
        parent.close()
        child.close()


@pytest.mark.parametrize(
    "error", [OSError(errno.EIO, "I/O"), ChildProcessError(errno.EINVAL, "invalid")]
)
def test_non_echild_errno_never_proves_completeness_mock(monkeypatch, error) -> None:
    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, WNOHANG=1))
    monkeypatch.setattr(
        ownership, "os", ModuleView(ownership.os, waitpid=lambda *_a: (_ for _ in ()).throw(error))
    )
    with pytest.raises(OSError):
        ownership._reap(101, 0)


@pytest.mark.parametrize("code", [None, 0])
def test_live_child_is_not_completeness_even_after_worker_exit_mock(monkeypatch, code) -> None:
    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, WNOHANG=1))
    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, waitpid=lambda *_a: (0, 0)))
    assert ownership._reap(101, code) == (False, code)


def test_signals_target_only_unreaped_direct_children_mock(monkeypatch) -> None:
    known = {101}
    sent = []
    monkeypatch.setattr(ownership, "_direct_children", lambda: (102, 103))
    monkeypatch.setattr(
        ownership, "os", ModuleView(ownership.os, kill=lambda pid, sig: sent.append((pid, sig)))
    )
    ownership._signal_direct(signal.SIGKILL, known)
    assert sent == [(101, signal.SIGKILL), (102, signal.SIGKILL), (103, signal.SIGKILL)]
    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, WNOHANG=1))
    monkeypatch.setattr(
        ownership, "os", ModuleView(ownership.os, waitstatus_to_exitcode=lambda _s: 7)
    )
    states = iter([(101, 0), (0, 0)])
    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, waitpid=lambda *_a: next(states)))
    statuses = {}
    assert ownership._reap(101, None, known, statuses) == (False, 7)
    assert known == {102, 103} and statuses == {101: 7}
    sent.clear()
    monkeypatch.setattr(ownership, "_direct_children", lambda: ())
    ownership._signal_direct(signal.SIGTERM, known)
    assert sent == [(102, signal.SIGTERM), (103, signal.SIGTERM)]


def test_missing_procfs_children_file_is_not_empty_mock(project_tmp, monkeypatch) -> None:
    task = project_tmp / "101/task/101"
    task.mkdir(parents=True)
    monkeypatch.setattr(ownership, "Path", lambda _path: project_tmp)
    with pytest.raises(OSError, match="procfs children interface"):
        ownership._children(101)


def test_empty_tree_without_worker_status_cannot_be_proven_mock(monkeypatch) -> None:
    monkeypatch.setattr(ownership, "_reap", lambda *_a: (True, None))
    with pytest.raises(ProcessOwnershipError, match="worker exit status is absent"):
        ownership._cleanup(101, None, 0.17, 0.29)


@pytest.mark.parametrize("value", [True, 0.0, -0.1, float("nan"), float("inf")])
def test_spawn_validates_bounds_before_any_os_side_effect_mock(monkeypatch, value) -> None:
    monkeypatch.setattr(
        ownership.socket, "socketpair", lambda *_a: pytest.fail("invalid bound reached socketpair")
    )
    with pytest.raises(ownership.LinuxLaunchError, match="finite positive") as failure:
        ownership.LinuxOwnedProcess.spawn(
            argv=[sys.executable],
            cwd=Path.cwd(),
            env={},
            stdin=-3,
            stdout=-3,
            stderr=-3,
            startup_timeout_seconds=value,
            shutdown_seconds=0.17,
            kill_seconds=0.29,
        )
    assert failure.value.owner is None and isinstance(failure.value.__cause__, ValueError)


DONE_FRAME = b'{"kind":"done","reaped":true,"code":0}\n'
READY_FRAME = b'{"kind":"ready"}\n'
CLEANUP_UNVERIFIED_FRAME = b'{"kind":"error","reaped":false,"reason":"cleanup_unverified"}\n'
LATCHING_FRAMES = [
    pytest.param(b'{"kind":"error"}\n', id="error_without_reason"),
    pytest.param(CLEANUP_UNVERIFIED_FRAME, id="cleanup_unverified"),
    pytest.param(b'{"kind":"error","reaped":false,"reason":"guardian_error"}\n', id="guardian"),
    pytest.param(b'{"kind":"ids","ids":[101]}\n', id="stale_ids"),
    pytest.param(b'{"kind":"stopping"}\n', id="stale_stopping"),
    pytest.param(b'{"kind":"ready"}\n{"kind":"ready"}\n', id="duplicate_ready"),
    pytest.param(b"invalid\n", id="malformed_json"),
    pytest.param(b"[]\n", id="not_an_object"),
    pytest.param(b'{"kind":"unknown"}\n', id="unknown_kind"),
    pytest.param(b'{"kind":"done","reaped":false,"code":0}\n', id="done_not_reaped"),
    pytest.param(b"", id="eof"),
    # A4-N2: unhashable or non-string field types latch instead of escaping as TypeError.
    pytest.param(b'{"kind":[]}\n', id="list_kind"),
    pytest.param(b'{"kind":{}}\n', id="object_kind"),
    pytest.param(b'{"kind":["done"]}\n', id="list_done_kind"),
    pytest.param(b'{"kind":7}\n', id="number_kind"),
    pytest.param(b"{}\n", id="missing_kind"),
    pytest.param(b'{"kind":"error","reaped":false,"reason":[]}\n', id="list_reason"),
    pytest.param(b'{"kind":"error","reaped":false,"reason":{}}\n', id="object_reason"),
    pytest.param(
        b'{"kind":"error","reaped":true,"reason":"prctl_unavailable"}\n',
        id="prelaunch_claims_reaped",
    ),
    pytest.param(
        b'{"kind":"error","reaped":false,"reason":"prctl_unavailable","x":1}\n',
        id="prelaunch_extra_field",
    ),
    pytest.param(b'{"kind":"done","reaped":true,"code":0,"x":1}\n', id="done_extra_field"),
    pytest.param(b'{"kind":"done","reaped":true,"code":[]}\n', id="done_list_code"),
    pytest.param(b'{"kind":"ids","ids":{}}\n', id="object_ids"),
]


def exited_guardian(exit_code: int = 0) -> SimpleNamespace:
    return SimpleNamespace(
        pid=12,
        stdin=None,
        stdout=None,
        returncode=exit_code,
        poll=lambda: exit_code,
        wait=lambda timeout=None: exit_code,
    )


def call_proof_method(process: ownership.LinuxOwnedProcess, method: str) -> object:
    if method == "stop":
        return process.stop(timeout=0.05)
    if method == "process_ids":
        return process.process_ids()
    return getattr(process, method)()


PROOF_METHODS = ["poll", "wait", "stop", "process_ids", "terminate", "kill"]
# A reply that is valid for the request the method itself sends is not a violation.
VALID_REPLY = {
    "process_ids": b'{"kind":"ids","ids":[101]}\n',
    "terminate": b'{"kind":"stopping"}\n',
    "kill": b'{"kind":"stopping"}\n',
}
LATCH_CASES = [
    pytest.param(frame.values[0], method, id=f"{frame.id}-{method}")
    for frame in LATCHING_FRAMES
    for method in PROOF_METHODS
    if VALID_REPLY.get(method) != frame.values[0]
]


@pytest.mark.parametrize("frame,method", LATCH_CASES)
def test_unverified_frame_latches_owner_and_later_done_never_certifies_mock(
    frame: bytes, method: str
) -> None:
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.017, 0.029)
    try:
        if frame:
            child.sendall(frame)
        child.shutdown(socket.SHUT_WR)
        with pytest.raises(ProcessOwnershipError):
            call_proof_method(process, method)
        assert not process.cleanup_verified
        # A terminal proof that arrives afterwards must never recertify this owner.
        # The peer is already half-closed, so queue it through a fresh socket pair.
        process._control.close()
        replacement_parent, replacement_child = socket.socketpair()
        process._control = replacement_parent
        try:
            replacement_child.sendall(DONE_FRAME)
            for later in ("poll", "wait", "stop", "process_ids", "terminate", "kill"):
                for _ in range(2):
                    with pytest.raises(ProcessOwnershipError, match="unverified"):
                        call_proof_method(process, later)
            assert not process.cleanup_verified and process.returncode is None
            with pytest.raises(ProcessOwnershipError, match="before verified"):
                process.close()
        finally:
            replacement_parent.close()
            replacement_child.close()
    finally:
        parent.close()
        child.close()


QUEUED_BEFORE_DONE = [
    pytest.param(CLEANUP_UNVERIFIED_FRAME, id="cleanup_unverified"),
    pytest.param(b'{"kind":"unknown"}\n', id="unknown_kind"),
    pytest.param(b'{"kind":"ids","ids":[101]}\n', id="unsolicited_ids"),
    pytest.param(b'{"kind":"stopping"}\n', id="unsolicited_stopping"),
    pytest.param(b"invalid\n", id="malformed_json"),
    pytest.param(b"[]\n", id="not_an_object"),
    pytest.param(READY_FRAME + READY_FRAME, id="duplicate_ready"),
]


@pytest.mark.parametrize("queued", QUEUED_BEFORE_DONE)
def test_done_queued_behind_an_unexplained_frame_never_certifies_mock(queued: bytes) -> None:
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.017, 0.029)
    try:
        child.sendall(queued + DONE_FRAME)
        for _ in range(3):
            with pytest.raises(ProcessOwnershipError):
                process.poll()
        with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
            process.wait()
        assert not process.cleanup_verified and process.returncode is None
        with pytest.raises(ProcessOwnershipError, match="before verified"):
            process.close()
    finally:
        parent.close()
        child.close()


def test_latch_wins_even_when_a_terminal_proof_was_already_accepted_mock() -> None:
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.017, 0.029)
    try:
        process._done_received = True
        process.returncode = 0
        process._latch("test-owned earlier violation")
        with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
            process._finish(time.monotonic() + 1.0)
        assert not process.cleanup_verified
    finally:
        parent.close()
        child.close()


def test_unverified_owner_reports_alive_to_editor_snapshot_mock() -> None:
    import image_correction.editor_process as module

    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.017, 0.029)
    try:
        child.sendall(CLEANUP_UNVERIFIED_FRAME)
        with pytest.raises(ProcessOwnershipError):
            process.poll()
        assert module._owner_alive(process) is True  # Never reported dead without proof.
    finally:
        parent.close()
        child.close()


def test_late_ready_and_stale_replies_are_valid_precursors_of_done_mock() -> None:
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.17, 0.29)
    process._pending_replies = ["ids"]  # An earlier ids request timed out unanswered.
    try:
        child.sendall(b'{"kind":"ready"}\n{"kind":"ids","ids":[101]}\n' + DONE_FRAME)
        assert process.poll() == 0 and process.cleanup_verified
    finally:
        parent.close()
        child.close()


def test_stale_reply_to_an_earlier_request_is_skipped_not_taken_as_acknowledgement_mock() -> None:
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.17, 0.29)
    process._pending_replies = ["ids"]  # The earlier ids request was never answered in time.
    try:
        child.sendall(b'{"kind":"ids","ids":[101]}\n{"kind":"stopping"}\n')
        process.terminate()  # The stale ids reply must not acknowledge the stop request.
        assert process._pending_replies == []
        child.sendall(b'{"kind":"stopping"}\n')  # Unsolicited now: nothing is outstanding.
        with pytest.raises(ProcessOwnershipError, match="unsolicited"):
            process.poll()
    finally:
        parent.close()
        child.close()


def test_oversize_frame_wording_depends_on_handshake_state_mock(monkeypatch) -> None:
    monkeypatch.setattr(ownership, "MAX_CONTROL_BYTES", 64)
    for ready_seen, expected in ((False, "handshake exceeded"), (True, "teardown frame exceeded")):
        parent, child = socket.socketpair()
        process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.17, 0.29)
        process._ready_seen = ready_seen
        try:
            child.sendall(b"x" * 65)
            with pytest.raises(ProcessOwnershipError, match=expected):
                process._receive()
            with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
                process.poll()
        finally:
            parent.close()
            child.close()


def test_done_proof_requires_guardian_exit_zero_mock() -> None:
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(
        SimpleNamespace(
            pid=12,
            stdin=None,
            stdout=None,
            returncode=1,
            poll=lambda: 1,
            wait=lambda timeout=None: 1,
        ),
        parent,
        0.017,
        0.029,
    )
    try:
        child.sendall(b'{"kind":"done","reaped":true,"code":0}\n')
        with pytest.raises(ProcessOwnershipError, match="without successful"):
            process.poll()
        assert not process.cleanup_verified
    finally:
        parent.close()
        child.close()


@pytest.mark.parametrize(
    "reason",
    ["prctl_unavailable", "subreaper_not_set", "procfs_unavailable", "worker_spawn_failed"],
)
def test_real_setup_reason_survives_main_and_spawn_handshake_mock(
    linux_guardian_setup_failure, reason
) -> None:
    linux_guardian_setup_failure(reason)
    with pytest.raises(ownership.LinuxLaunchError) as failure:
        ownership.LinuxOwnedProcess.spawn(
            argv=[sys.executable],
            cwd=Path.cwd(),
            env={},
            stdin=-3,
            stdout=-3,
            stderr=-3,
            startup_timeout_seconds=0.3,
            shutdown_seconds=0.17,
            kill_seconds=0.29,
        )
    assert str(failure.value) == ownership.SETUP_REASONS[reason]
    assert failure.value.cleanup_verified


def test_failed_launch_never_recertifies_or_allows_reuse_mock(project_root, monkeypatch) -> None:
    from test_editor_process import FixtureProcess

    import image_correction.editor_process as module

    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(module, "project_editor_environment", lambda _c: {})
    owner = ownership.LinuxOwnedProcess(
        SimpleNamespace(pid=12, stdin=None, stdout=None, poll=lambda: None),
        SimpleNamespace(),
        0.17,
        0.29,
    )
    monkeypatch.setattr(
        ownership.LinuxOwnedProcess,
        "spawn",
        lambda **_kw: (_ for _ in ()).throw(ownership.LinuxLaunchError("unverified", owner)),
    )
    adapter = FixtureProcess(project_root)
    with pytest.raises(ProcessOwnershipError, match="unverified"):
        adapter._start()
    assert adapter._process is owner
    assert not adapter.snapshot().cleanup_verified and not adapter.snapshot().healthy
    with pytest.raises(module.LocalEditorError, match="unhealthy"):
        adapter._start()
    adapter._log.close()  # No real child exists in this explicit test double.


def test_spawn_half_closes_and_keeps_failed_owner_mock(monkeypatch) -> None:
    class Control:
        def settimeout(self, _bound):
            pass

        def recv(self, _bound):
            raise TimeoutError("test-owned startup/cleanup timeout")

        def shutdown(self, how):
            assert how == socket.SHUT_WR
            events.append("half_closed")

        def close(self):
            events.append("closed")

        def fileno(self):
            return 12

    events = []
    parent = Control()
    child = SimpleNamespace(close=lambda: None, fileno=lambda: 13)
    monkeypatch.setattr(ownership.socket, "socketpair", lambda *_a: (parent, child))
    monkeypatch.setattr(
        ownership.subprocess,
        "Popen",
        lambda *_a, **_kw: SimpleNamespace(pid=123, stdin=None, stdout=None),
    )
    with pytest.raises(ownership.LinuxLaunchError, match="cleanup is unverified") as failure:
        ownership.LinuxOwnedProcess.spawn(
            argv=[sys.executable],
            cwd=Path.cwd(),
            env={},
            stdin=-3,
            stdout=-3,
            stderr=-3,
            startup_timeout_seconds=0.3,
            shutdown_seconds=0.17,
            kill_seconds=0.29,
        )
    assert events == ["half_closed"]
    assert failure.value.owner is not None and not failure.value.cleanup_verified


def eof_before_launch(monkeypatch, reaps, expected: int = 0) -> tuple[list[object], list[object]]:
    """Run the guardian on a caller EOF; ``reaps`` scripts waitpid-level results."""

    events: list[object] = []
    calls: list[object] = []
    control = SimpleNamespace(set_inheritable=lambda _v: None, recv=lambda *a: b"")
    script = iter(reaps)

    def reap(*args):
        calls.append(args)
        outcome = next(script)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(ownership, "establish_linux_subreaper", lambda: None)
    monkeypatch.setattr(ownership.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(ownership.select, "select", lambda *_a: ([control], [], []))
    monkeypatch.setattr(
        ownership.subprocess,
        "Popen",
        lambda *_a, **_kw: pytest.fail("worker launched after owner EOF"),
    )
    monkeypatch.setattr(ownership, "_reap", reap)
    monkeypatch.setattr(ownership, "_signal_direct", lambda sig, *a: events.append(sig))
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, sleep=lambda _s: None))
    monkeypatch.setattr(ownership, "_send", lambda _c, payload: events.append(payload))
    assert ownership._supervise(control, [sys.executable], 0.17, 0.29) == expected
    return events, calls


def test_supervisor_checks_eof_before_launch_and_requires_echild_mock(monkeypatch) -> None:
    events, calls = eof_before_launch(monkeypatch, [(True, 0)])
    assert len(calls) == 1  # The proof is a real waitpid ECHILD check, not an assumption.
    assert events == [{"kind": "done", "reaped": True, "code": 0}]


@pytest.mark.parametrize(
    "script",
    [
        [(False, 0), (False, 0), (True, 0)],
        [OSError(errno.EIO, "I/O"), (False, 0), (True, 0)],
        [ChildProcessError(errno.EINVAL, "invalid"), (False, 0), (True, 0)],
    ],
)
def test_supervisor_eof_with_a_live_child_or_wait_error_is_unverified_mock(
    monkeypatch, script
) -> None:
    # A4-N3: the unexpected child is a failure even after it is reaped; the guardian
    # exits non-zero and never follows the refusal with a clean terminal proof.
    events, calls = eof_before_launch(monkeypatch, script, expected=1)
    assert len(calls) == len(script)
    error = {"kind": "error", "reaped": False, "reason": "cleanup_unverified"}
    assert events[0] == error and all(
        event != {"kind": "done", "reaped": True, "code": 0} for event in events
    )
    assert ownership.signal.SIGKILL in events  # The unexpected child is killed until ECHILD.


def test_supervisor_rewrites_parent_and_excludes_control_fd_mock(monkeypatch) -> None:
    captured = []
    detached = []
    control = SimpleNamespace(
        set_inheritable=lambda value: captured.append(value), recv=lambda *a: b""
    )
    monkeypatch.setattr(ownership, "establish_linux_subreaper", lambda: None)
    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, getpid=lambda: 222))
    monkeypatch.setattr(ownership.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(ownership.select, "select", lambda *_a: ([], [], []))

    def popen(argv, **kwargs):
        assert argv == [sys.executable, "--parent-pid", "222"]
        assert kwargs == {"close_fds": True, "start_new_session": True}
        return SimpleNamespace(pid=101, returncode=None)

    monkeypatch.setattr(ownership.subprocess, "Popen", popen)
    monkeypatch.setattr(ownership, "_reap", lambda *_a: (True, 0))
    monkeypatch.setattr(ownership, "_cleanup", lambda *_a: 0)
    monkeypatch.setattr(ownership, "_detach_worker_pipes", lambda: detached.append(True))
    monkeypatch.setattr(ownership, "_send", lambda *_a: None)
    assert ownership._supervise(control, [sys.executable, "--parent-pid", "12"], 0.17, 0.29) == 0
    assert captured == [False] and detached == [True]


class StopHarness:
    """Scripted lock, control socket and guardian under one controllable clock."""

    def __init__(self, monkeypatch, replies: list[bytes | BaseException]) -> None:
        self.clock = [0.0]
        self.bounds: list[tuple[str, float]] = []
        self.replies = iter(replies)
        harness = self

        class Lock:
            def acquire(self, *, timeout):
                harness.bounds.append(("lock", timeout))
                harness.clock[0] += 0.01
                return True

            def release(self):
                pass

        class Control:
            def settimeout(self, bound):
                harness.bounds.append(("socket", bound))

            def sendall(self, _data):
                harness.clock[0] += 0.02

            def recv(self, _bound):
                harness.clock[0] += 0.02
                reply = next(harness.replies)
                if isinstance(reply, BaseException):
                    raise reply  # A scripted socket error at this point of the stream.
                return reply

            def close(self):
                pass

        def guardian_wait(timeout=None):
            harness.bounds.append(("guardian", timeout))
            harness.clock[0] += 0.01
            return 0

        self.process = ownership.LinuxOwnedProcess(
            SimpleNamespace(
                pid=12, stdin=None, stdout=None, wait=guardian_wait, poll=lambda: 0, returncode=0
            ),
            Control(),
            0.17,
            0.29,
        )
        self.process._lock = Lock()
        monkeypatch.setattr(
            ownership, "time", ModuleView(ownership.time, monotonic=lambda: self.clock[0])
        )


def test_stop_uses_single_absolute_lock_send_receive_wait_deadline_mock(monkeypatch) -> None:
    harness = StopHarness(monkeypatch, [b'{"kind":"stopping"}\n', DONE_FRAME])
    harness.process.stop(timeout=0.1)  # The real stop, request, wait and finish run.
    # Every blocking boundary is the one absolute deadline (0.1) minus the clock reading
    # at that moment; a rebuilt deadline would instead show the full remaining bound.
    assert harness.bounds == [
        ("lock", pytest.approx(0.1)),
        ("socket", pytest.approx(0.09)),
        ("socket", pytest.approx(0.07)),
        ("lock", pytest.approx(0.05)),
        ("guardian", pytest.approx(0.04)),
        ("socket", pytest.approx(0.03)),
        ("guardian", pytest.approx(0.01)),
    ]
    assert harness.process.cleanup_verified and harness.clock[0] == pytest.approx(0.1)


def test_stop_refuses_to_wait_past_its_deadline_after_a_scheduling_pause_mock(monkeypatch) -> None:
    harness = StopHarness(monkeypatch, [b'{"kind":"stopping"}\n', DONE_FRAME])
    real_wait_until = harness.process._wait_until

    def paused(deadline: float) -> int:
        harness.clock[0] += 0.2  # Descheduled between the request and the final wait.
        return real_wait_until(deadline)

    harness.process._wait_until = paused
    with pytest.raises(ProcessOwnershipError, match="total deadline expired"):
        harness.process.stop(timeout=0.1)
    assert not harness.process.cleanup_verified
    assert all(bound > 0 for _kind, bound in harness.bounds)


def test_public_wait_uses_one_deadline_for_lock_guardian_exit_and_proof_mock(monkeypatch) -> None:
    harness = StopHarness(monkeypatch, [DONE_FRAME])
    assert harness.process.wait(timeout=0.1) == 0
    assert harness.bounds == [
        ("lock", pytest.approx(0.1)),
        ("guardian", pytest.approx(0.09)),
        ("socket", pytest.approx(0.08)),
        ("guardian", pytest.approx(0.06)),
    ]


def _guardian_exits_after(harness: StopHarness, seconds: float) -> None:
    delays = iter([seconds])  # Only the first wait is slow; later ones find it already gone.

    def guardian_wait(timeout=None):
        harness.bounds.append(("guardian", timeout))
        harness.clock[0] += next(delays, 0.01)
        return 0

    harness.process._process.wait = guardian_wait


def test_public_wait_whose_own_timeout_ends_at_guardian_exit_is_a_timeout_expired_mock(
    monkeypatch,
) -> None:
    # R3-CI-FIX8: the guardian exits just as the caller's 0.1 s passes, so the queued terminal
    # proof has no time left to read. Popen.wait(timeout) must say "not yet" (TimeoutExpired),
    # which the adapters' graceful phase handles by escalating to stop(); a ProcessOwnershipError
    # there marked a healthy cleanup "unverified" on a loaded CI runner.
    harness = StopHarness(monkeypatch, [DONE_FRAME])
    _guardian_exits_after(harness, 0.2)
    with pytest.raises(subprocess.TimeoutExpired):
        harness.process.wait(timeout=0.1)
    assert not harness.process.cleanup_verified  # Nothing was certified by the timeout.
    harness.process.stop(timeout=0.4)  # The escalation reads the queued proof and certifies.
    assert harness.process.cleanup_verified and harness.process.returncode == 0


def _deadline_passes_after_done_frame(harness: StopHarness, *, guardian_alive: bool) -> None:
    """The deadline expires between reading ``done`` and the final guardian wait; then EOF."""

    frames = iter([DONE_FRAME])

    def recv(_bound):
        frame = next(frames, b"")  # The real guardian has exited: its socket end is closed.
        if frame:
            harness.clock[0] += 0.2
        return frame

    harness.process._control.recv = recv
    if guardian_alive:

        def never_exits(timeout=None):
            raise subprocess.TimeoutExpired("guardian", timeout)

        harness.process._process.wait = never_exits
        harness.process._process.poll = lambda: None


def test_a_received_done_proof_is_never_reported_absent_after_a_late_deadline_mock(
    monkeypatch,
) -> None:
    # R3-CI-FIX8 F1: the deadline passed after the done frame was read and before the guardian's
    # final wait. wait() says "not yet"; the escalation must certify from the received proof, not
    # find the emptied socket and latch "proof is absent" on a healthy cleanup.
    harness = StopHarness(monkeypatch, [])
    _deadline_passes_after_done_frame(harness, guardian_alive=False)
    with pytest.raises(subprocess.TimeoutExpired):
        harness.process.wait(timeout=0.1)
    assert harness.process._done_received and not harness.process.cleanup_verified
    harness.process.stop(timeout=0.4)
    assert harness.process.cleanup_verified and harness.process.returncode == 0
    assert harness.process._unverified_reason is None


@pytest.mark.parametrize("method", ["stop", "terminate", "kill", "process_ids", "poll", "wait"])
def test_every_proof_reader_honours_a_received_done_proof_mock(monkeypatch, method) -> None:
    harness = StopHarness(monkeypatch, [])
    _deadline_passes_after_done_frame(harness, guardian_alive=False)
    with pytest.raises(subprocess.TimeoutExpired):
        harness.process.wait(timeout=0.1)
    call_proof_method(harness.process, method)
    assert harness.process._unverified_reason is None
    assert harness.process.cleanup_verified


def test_a_received_done_proof_with_a_guardian_that_never_exits_still_refuses_mock(
    monkeypatch,
) -> None:
    harness = StopHarness(monkeypatch, [])
    _deadline_passes_after_done_frame(harness, guardian_alive=True)
    with pytest.raises(subprocess.TimeoutExpired):
        harness.process.wait(timeout=0.1)
    for _ in range(2):  # The first call consumes the proof, the second finds it already in hand.
        with pytest.raises(subprocess.TimeoutExpired):
            harness.process.stop(timeout=0.4)
        assert harness.process._unverified_reason is None and not harness.process.cleanup_verified
    assert harness.process._done_received
    with pytest.raises(ProcessOwnershipError, match="before verified"):
        harness.process.close()


def test_a_missing_done_proof_still_latches_as_absent_mock(monkeypatch) -> None:
    harness = StopHarness(monkeypatch, [b""])
    with pytest.raises(ProcessOwnershipError, match="proof is absent"):
        harness.process.stop(timeout=0.4)
    assert harness.process._unverified_reason is not None
    assert not harness.process.cleanup_verified


def peer_reset() -> ConnectionResetError:
    return ConnectionResetError(errno.ECONNRESET, "Connection reset by peer")


def call_with_deadline_room(process: ownership.LinuxOwnedProcess, method: str) -> object:
    if method == "stop":
        return process.stop(timeout=0.4)
    return call_proof_method(process, method)


# R3-CI-FIX14: the stream a healthy guardian leaves queued for each proof reader.
CERTIFYING_STREAMS = {
    "poll": [DONE_FRAME],
    "wait": [DONE_FRAME],
    "stop": [b'{"kind":"stopping"}\n', DONE_FRAME],
}


@pytest.mark.parametrize(
    "method,position",
    [
        pytest.param(method, position, id=f"{method}-reset_before_frame_{position}")
        for method, frames in CERTIFYING_STREAMS.items()
        for position in range(len(frames))
    ],
)
def test_a_peer_reset_before_a_queued_proof_still_certifies_mock(
    monkeypatch, method: str, position: int
) -> None:
    # Linux reports ECONNRESET once on the next recv when the guardian closed its end with a
    # command (stop, ids) still unread in its queue, ahead of the frames it had already sent.
    # The reset says nothing about those frames: the queued terminal proof must still certify.
    frames: list[bytes | BaseException] = list(CERTIFYING_STREAMS[method])
    frames.insert(position, peer_reset())
    harness = StopHarness(monkeypatch, frames)
    call_with_deadline_room(harness.process, method)
    assert harness.process.cleanup_verified and harness.process._unverified_reason is None
    assert harness.process.returncode == 0


@pytest.mark.parametrize(
    "method,reply",
    [
        ("process_ids", b'{"kind":"ids","ids":[101]}\n'),
        ("terminate", b'{"kind":"stopping"}\n'),
        ("kill", b'{"kind":"stopping"}\n'),
    ],
)
def test_a_peer_reset_before_a_reply_is_not_a_latch_mock(monkeypatch, method, reply) -> None:
    harness = StopHarness(monkeypatch, [peer_reset(), reply])
    call_with_deadline_room(harness.process, method)
    assert harness.process._unverified_reason is None


@pytest.mark.parametrize("method", PROOF_METHODS)
def test_a_peer_reset_followed_by_no_proof_still_latches_as_absent_mock(
    monkeypatch, method
) -> None:
    # Fail closed: the reset is tolerated only so queued frames can be read. Without a done
    # frame behind it the proof is absent, exactly as for a plain EOF.
    harness = StopHarness(monkeypatch, [peer_reset(), b""])
    with pytest.raises(ProcessOwnershipError, match="proof is absent"):
        call_with_deadline_room(harness.process, method)
    assert harness.process._unverified_reason is not None
    assert not harness.process.cleanup_verified


@pytest.mark.parametrize("method", PROOF_METHODS)
def test_a_second_peer_reset_latches_the_owner_mock(monkeypatch, method) -> None:
    harness = StopHarness(monkeypatch, [peer_reset(), peer_reset(), DONE_FRAME])
    with pytest.raises(ProcessOwnershipError, match="reset"):
        call_with_deadline_room(harness.process, method)
    assert harness.process._unverified_reason is not None
    assert not harness.process.cleanup_verified
    with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
        call_with_deadline_room(harness.process, method)


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(BrokenPipeError(errno.EPIPE, "Broken pipe"), id="broken_pipe"),
        pytest.param(ConnectionAbortedError(errno.ECONNABORTED, "aborted"), id="aborted"),
        pytest.param(ConnectionRefusedError(errno.ECONNREFUSED, "refused"), id="refused"),
        pytest.param(ConnectionError("test-owned generic connection error"), id="generic"),
        pytest.param(OSError(errno.EIO, "I/O error"), id="oserror"),
    ],
)
@pytest.mark.parametrize("method", PROOF_METHODS)
def test_only_a_connection_reset_is_tolerated_on_the_control_read_mock(
    monkeypatch, method, failure
) -> None:
    # R3-CI-FIX14 P3-2: the tolerance is exactly ECONNRESET (ConnectionResetError). Every other
    # socket error escapes as before, unswallowed, and the queued proof behind it stays unread.
    harness = StopHarness(monkeypatch, [failure, DONE_FRAME])
    with pytest.raises(type(failure)) as raised:
        call_with_deadline_room(harness.process, method)
    assert raised.value is failure
    assert not harness.process._reset_seen
    assert not harness.process.cleanup_verified and not harness.process._done_received
    assert next(harness.replies) == DONE_FRAME  # The error ended the read; nothing was skipped.


def _wrong_stage_frame(method: str) -> bytes:
    # A well-formed frame this protocol state cannot explain: a reply nobody is waiting for.
    return b'{"kind":"stopping"}\n' if method == "process_ids" else b'{"kind":"ids","ids":[101]}\n'


@pytest.mark.parametrize("method", PROOF_METHODS)
def test_a_peer_reset_followed_by_a_wrong_stage_frame_does_not_certify_mock(
    monkeypatch, method
) -> None:
    harness = StopHarness(monkeypatch, [peer_reset(), _wrong_stage_frame(method), DONE_FRAME])
    with pytest.raises(ProcessOwnershipError, match=r"where|unsolicited"):
        call_with_deadline_room(harness.process, method)
    assert harness.process._unverified_reason is not None
    assert not harness.process.cleanup_verified and not harness.process._done_received


@pytest.mark.parametrize(
    "frame,reason",
    [
        pytest.param(
            b'{"kind":"done","reaped":false,"code":0}\n', "reaping is unverified", id="not_reaped"
        ),
        pytest.param(b"invalid\n", "malformed", id="malformed"),
        pytest.param(b'{"kind":"unknown"}\n', "unknown control frame", id="unknown_kind"),
    ],
)
@pytest.mark.parametrize("method", PROOF_METHODS)
def test_a_peer_reset_followed_by_an_invalid_frame_does_not_certify_mock(
    monkeypatch, method, frame, reason
) -> None:
    harness = StopHarness(monkeypatch, [peer_reset(), frame, DONE_FRAME])
    with pytest.raises(ProcessOwnershipError, match=reason):
        call_with_deadline_room(harness.process, method)
    assert harness.process._unverified_reason is not None
    assert not harness.process.cleanup_verified and not harness.process._done_received


@pytest.mark.parametrize("method", ["poll", "wait", "stop"])
def test_a_peer_reset_before_a_valid_proof_with_a_failed_guardian_exit_latches_mock(
    monkeypatch, method
) -> None:
    frames = [peer_reset()] + CERTIFYING_STREAMS[method]
    harness = StopHarness(monkeypatch, frames)
    harness.process._process.wait = lambda timeout=None: 1  # The guardian exited non-zero.
    with pytest.raises(ProcessOwnershipError, match="without successful reaping proof"):
        call_with_deadline_room(harness.process, method)
    assert harness.process._unverified_reason is not None
    assert not harness.process.cleanup_verified


def test_a_peer_reset_during_the_launch_handshake_before_ready_still_launches_mock(
    monkeypatch,
) -> None:
    control = ScriptedControl([peer_reset(), READY_FRAME])
    owner = spawn_with(monkeypatch, control)
    assert owner._ready_seen and owner._reset_seen and owner._unverified_reason is None
    assert control.events == []  # Launched: neither half-closed nor closed.


@pytest.mark.parametrize(
    "script,reason",
    [
        pytest.param([peer_reset(), b""], "proof is absent", id="reset_then_eof"),
        pytest.param([peer_reset(), peer_reset(), READY_FRAME], "reset twice", id="reset_twice"),
        pytest.param([peer_reset(), DONE_FRAME], "failed before worker launch", id="stale_done"),
        pytest.param(
            [peer_reset(), b'{"kind":"ids","ids":[101]}\n', READY_FRAME],
            "unsolicited ids",
            id="stale_ids",
        ),
        pytest.param([peer_reset(), b"invalid\n"], "malformed", id="malformed"),
    ],
)
def test_a_peer_reset_during_the_launch_handshake_never_certifies_a_failed_launch_mock(
    monkeypatch, script, reason
) -> None:
    control = ScriptedControl(script)
    with pytest.raises(ownership.LinuxLaunchError) as failure:
        spawn_with(monkeypatch, control)
    owner = failure.value.owner
    assert owner is not None and not failure.value.cleanup_verified
    assert owner._unverified_reason is not None and reason in owner._unverified_reason
    assert not owner._done_received


# R3-CI-FIX14 P3-1: the kernel ordering that `_receive` relies on, on real AF_UNIX
# SOCK_SEQPACKET sockets. Expected on Linux (net/unix/af_unix.c unix_release_sock sets the
# peer's sk_err when the closing end still has unread data; net/core/datagram.c
# __skb_try_recv_datagram reports sock_error before it looks at the queue): the first recv
# raises ECONNRESET, the next returns the frame the peer had already queued, then EOF.
# Locally not_run (no Linux); Ubuntu CI is the canonical run.
LINUX_ONLY = pytest.mark.skipif(
    sys.platform != "linux", reason="Linux AF_UNIX SOCK_SEQPACKET kernel behaviour; locally not_run"
)


def _seqpacket_pair() -> tuple[socket.socket, socket.socket]:
    owner_end, guardian_end = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    owner_end.settimeout(5.0)
    return owner_end, guardian_end


@LINUX_ONLY
def test_linux_seqpacket_close_with_an_unread_command_resets_once_before_the_queued_frame() -> None:
    owner_end, guardian_end = _seqpacket_pair()
    try:
        owner_end.sendall(b'{"kind":"stop"}\n')  # Never read by the guardian side.
        guardian_end.sendall(DONE_FRAME)
        guardian_end.close()
        with pytest.raises(ConnectionResetError):
            owner_end.recv(4096)
        assert owner_end.recv(4096) == DONE_FRAME
        assert owner_end.recv(4096) == b""  # Drained: the missing-proof case is plain EOF.
    finally:
        owner_end.close()
        guardian_end.close()


@LINUX_ONLY
def test_linux_seqpacket_close_without_an_unread_command_reports_no_reset() -> None:
    owner_end, guardian_end = _seqpacket_pair()
    try:
        guardian_end.sendall(DONE_FRAME)
        guardian_end.close()
        assert owner_end.recv(4096) == DONE_FRAME
        assert owner_end.recv(4096) == b""
    finally:
        owner_end.close()
        guardian_end.close()


class ClosingPeerControl:
    """Real owner-side socket; the guardian side closes right after our first command is queued."""

    def __init__(self, control: socket.socket, peer: socket.socket | None) -> None:
        self._control = control
        self._peer = peer

    def settimeout(self, bound: float | None) -> None:
        self._control.settimeout(bound)

    def sendall(self, data: bytes) -> None:
        self._control.sendall(data)
        if self._peer is not None:
            self._peer.close()  # Closes with our command unread: the kernel resets the owner.
            self._peer = None

    def recv(self, bound: int) -> bytes:
        return self._control.recv(bound)

    def close(self) -> None:
        self._control.close()


@LINUX_ONLY
@pytest.mark.parametrize("method", PROOF_METHODS)
def test_linux_owner_reads_a_proof_queued_behind_a_real_kernel_reset(method: str) -> None:
    # Expected: the proof certifies (reset, then the queued done). If a kernel ordered it
    # differently the only acceptable outcome is the fail-closed latch, never a raw reset and
    # never a certificate without a done frame.
    owner_end, guardian_end = _seqpacket_pair()
    guardian_end.sendall(DONE_FRAME)  # A guardian that already finished and answered done.
    if method in {"poll", "wait"}:
        owner_end.sendall(b'{"kind":"stop"}\n')  # A command it never read.
        guardian_end.close()
        control = ClosingPeerControl(owner_end, None)
    else:
        control = ClosingPeerControl(owner_end, guardian_end)  # Closes after the request.
    process = ownership.LinuxOwnedProcess(exited_guardian(0), control, 0.17, 0.29)
    try:
        try:
            call_with_deadline_room(process, method)
        except ProcessOwnershipError:
            assert process._unverified_reason is not None and not process.cleanup_verified
        else:
            assert process.cleanup_verified and process._done_received
            assert process.returncode == 0 and process._unverified_reason is None
            assert process._reset_seen  # The reset was really reported and tolerated.
    finally:
        owner_end.close()
        guardian_end.close()


def test_public_wait_without_a_shorter_caller_timeout_keeps_the_ownership_error_mock(
    monkeypatch,
) -> None:
    harness = StopHarness(monkeypatch, [DONE_FRAME])
    _guardian_exits_after(harness, 1.0)  # Past the configured 0.17 + 0.29 total bound.
    with pytest.raises(ProcessOwnershipError, match="total deadline expired"):
        harness.process.wait()
    assert not harness.process.cleanup_verified


def test_public_wait_on_a_latched_owner_never_becomes_a_timeout_mock(monkeypatch) -> None:
    harness = StopHarness(monkeypatch, [DONE_FRAME])
    harness.process._latch("Linux ownership proof is absent")
    with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
        harness.process.wait(timeout=0.1)


def test_stop_refuses_lock_timeout_without_sending_mock() -> None:
    process = ownership.LinuxOwnedProcess(
        SimpleNamespace(pid=12, stdin=None, stdout=None), SimpleNamespace(), 0.17, 0.29
    )
    process._lock = SimpleNamespace(acquire=lambda **_kw: False)
    # The caller bound must outlast one coarse clock tick (about 15.6 ms on Windows); a 10 ms
    # bound can expire before the lock attempt and raise the total-deadline error instead.
    with pytest.raises(ProcessOwnershipError, match="lock exceeded"):
        process.stop(timeout=0.3)


@pytest.mark.parametrize(
    "failure",
    [
        PermissionError("procfs"),
        OSError("signal"),
        ProcessOwnershipError("deadline"),
        RuntimeError("test-owned unexpected cleanup defect"),  # A5-N2: any type retains.
    ],
)
def test_guardian_keeps_ownership_after_unverified_cleanup_mock(monkeypatch, failure) -> None:
    events = []
    clock = [0.0]
    control = SimpleNamespace(set_inheritable=lambda _v: None)
    monkeypatch.setattr(ownership, "establish_linux_subreaper", lambda: None)
    monkeypatch.setattr(ownership.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(ownership.select, "select", lambda *_a: ([], [], []))
    monkeypatch.setattr(
        ownership.subprocess, "Popen", lambda *_a, **_kw: SimpleNamespace(pid=101, returncode=None)
    )
    monkeypatch.setattr(ownership, "_detach_worker_pipes", lambda: None)
    stages = iter([(False, 0), (False, 0), (True, 0)])

    def reap(*_a):
        event = next(stages)
        events.append("ECHILD" if event[0] else "live")
        return event

    monkeypatch.setattr(ownership, "_reap", reap)
    monkeypatch.setattr(ownership, "_cleanup", lambda *_a: (_ for _ in ()).throw(failure))
    monkeypatch.setattr(ownership, "_signal_direct", lambda sig, *a: events.append(sig))
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, monotonic=lambda: clock[0]))
    monkeypatch.setattr(
        ownership.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    )
    monkeypatch.setattr(ownership, "_send", lambda _c, payload: events.append(payload))
    # A4-N3: retained ownership still ends in ECHILD, but the exit status records failure.
    assert ownership._supervise(control, [sys.executable], 0.017, 0.029) == 1
    assert {"kind": "error", "reaped": False, "reason": "cleanup_unverified"} in events
    assert signal.SIGKILL in events
    assert events[-2:] == ["ECHILD", {"kind": "done", "reaped": True, "code": 0}]


def test_cleanup_errors_still_kill_known_child_and_use_absolute_window_mock(monkeypatch) -> None:
    clock = [0.0]
    sent = []
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, monotonic=lambda: clock[0]))
    monkeypatch.setattr(
        ownership.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    )
    monkeypatch.setattr(ownership, "_reap", lambda *_a: (False, None))
    monkeypatch.setattr(
        ownership, "_direct_children", lambda: (_ for _ in ()).throw(PermissionError("denied"))
    )
    monkeypatch.setattr(
        ownership, "os", ModuleView(ownership.os, kill=lambda pid, sig: sent.append((pid, sig)))
    )
    with pytest.raises(ProcessOwnershipError, match="configured deadline"):
        ownership._cleanup(101, None, 0.017, 0.029)
    assert (101, signal.SIGTERM) in sent and (101, signal.SIGKILL) in sent
    assert clock[0] == pytest.approx(0.046)


def test_worker_status_survives_expired_cleanup_without_resignalling_reaped_pid_mock(
    monkeypatch,
) -> None:
    clock = [0.0]
    reaped = [False]
    recovery = [False]
    sent = []
    known = {101}
    statuses = {}

    def waitpid(*_a):
        if not reaped[0]:
            reaped[0] = True
            return (101, 7 << 8)
        if recovery[0]:
            raise ChildProcessError(errno.ECHILD, "no children")
        return (0, 0)

    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, WNOHANG=1))
    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, waitpid=waitpid))
    monkeypatch.setattr(
        ownership.os, "waitstatus_to_exitcode", lambda status: status >> 8, raising=False
    )
    monkeypatch.setattr(ownership, "_direct_children", lambda: (102,))
    monkeypatch.setattr(
        ownership, "os", ModuleView(ownership.os, kill=lambda pid, sig: sent.append((pid, sig)))
    )
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, monotonic=lambda: clock[0]))
    monkeypatch.setattr(
        ownership.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    )
    with pytest.raises(ProcessOwnershipError, match="configured deadline"):
        ownership._cleanup(101, None, 0.017, 0.029, known, statuses)
    assert statuses == {101: 7} and all(pid != 101 for pid, _sig in sent)
    recovery[0] = True
    assert ownership._retain_ownership(101, None, known, statuses) == 7


@pytest.mark.parametrize(
    "proof,exitcode,verified",
    [
        (b'{"kind":"done","reaped":true,"code":0}\n', 0, True),
        (b'{"kind":"done","reaped":true,"code":0}\n', 1, False),
        (b'{"kind":"done","reaped":false,"code":0}\n', 0, False),
        (b"", 0, False),
    ],
)
def test_failed_handshake_requires_done_reaped_and_zero_guardian_exit_mock(
    monkeypatch, proof, exitcode, verified
) -> None:
    parent, child = socket.socketpair()
    monkeypatch.setattr(ownership.socket, "socketpair", lambda *_a: (parent, child))

    def popen(*_a, **_kw):
        # The never-launched refusal is the one error frame that a done frame may follow.
        child.sendall(b'{"kind":"error","reaped":false,"reason":"prctl_unavailable"}\n' + proof)
        child.shutdown(socket.SHUT_WR)
        return SimpleNamespace(
            pid=123,
            stdin=None,
            stdout=None,
            returncode=exitcode,
            wait=lambda timeout=None: exitcode,
            poll=lambda: exitcode,
        )

    monkeypatch.setattr(ownership.subprocess, "Popen", popen)
    try:
        with pytest.raises(ownership.LinuxLaunchError) as failure:
            ownership.LinuxOwnedProcess.spawn(
                argv=[sys.executable],
                cwd=Path.cwd(),
                env={},
                stdin=-3,
                stdout=-3,
                stderr=-3,
                startup_timeout_seconds=0.3,
                shutdown_seconds=0.17,
                kill_seconds=0.29,
            )
        assert failure.value.owner is not None
        assert failure.value.cleanup_verified is verified
    finally:
        parent.close()
        child.close()


class ScriptedControl:
    """Control-socket double: each recv yields one scripted frame, EOF or exception."""

    def __init__(self, script: list[bytes | BaseException]) -> None:
        self.script = list(script)
        self.events: list[str] = []

    def settimeout(self, _bound: float) -> None:
        pass

    def sendall(self, _data: bytes) -> None:
        pass

    def recv(self, _bound: int) -> bytes:
        item = self.script.pop(0) if self.script else b""
        if isinstance(item, BaseException):
            raise item
        return item

    def shutdown(self, how: int) -> None:
        assert how == socket.SHUT_WR
        self.events.append("half_closed")

    def close(self) -> None:
        self.events.append("closed")

    def fileno(self) -> int:
        return 12


def spawn_with(monkeypatch, control, *, exit_code: int = 0):
    """Run the real spawn against a scripted control socket and an exited guardian."""

    child = SimpleNamespace(close=lambda: None, fileno=lambda: 13)
    monkeypatch.setattr(ownership.socket, "socketpair", lambda *_a: (control, child))
    monkeypatch.setattr(
        ownership.subprocess,
        "Popen",
        lambda *_a, **_kw: SimpleNamespace(
            pid=123,
            stdin=None,
            stdout=None,
            returncode=exit_code,
            wait=lambda timeout=None: exit_code,
            poll=lambda: exit_code,
        ),
    )
    return ownership.LinuxOwnedProcess.spawn(
        argv=[sys.executable],
        cwd=Path.cwd(),
        env={},
        stdin=-3,
        stdout=-3,
        stderr=-3,
        startup_timeout_seconds=0.3,
        shutdown_seconds=0.17,
        kill_seconds=0.29,
    )


def test_late_ready_after_a_handshake_timeout_drains_to_a_verified_failure_mock(
    monkeypatch,
) -> None:
    control = ScriptedControl(
        [TimeoutError("test-owned handshake timeout"), READY_FRAME, DONE_FRAME]
    )
    with pytest.raises(ownership.LinuxLaunchError) as failure:
        spawn_with(monkeypatch, control)
    assert failure.value.owner is not None and failure.value.cleanup_verified
    assert control.events == ["half_closed", "closed"]


@pytest.mark.parametrize(
    "script",
    [
        [TimeoutError("t"), CLEANUP_UNVERIFIED_FRAME, DONE_FRAME],
        [TimeoutError("t"), b'{"kind":"ids","ids":[1]}\n', DONE_FRAME],
        [TimeoutError("t"), b"invalid\n", DONE_FRAME],
        [TimeoutError("t"), READY_FRAME, READY_FRAME, DONE_FRAME],
        [CLEANUP_UNVERIFIED_FRAME, DONE_FRAME],
        [b'{"kind":"done","reaped":true,"code":0}\n'],
    ],
    ids=[
        "error_then_done",
        "ids_then_done",
        "malformed_then_done",
        "ready_twice",
        "error_first",
        "done_first",
    ],
)
def test_failed_launch_error_stream_is_never_drained_into_a_verified_launch_mock(
    monkeypatch, script
) -> None:
    control = ScriptedControl(script)
    with pytest.raises(ownership.LinuxLaunchError) as failure:
        spawn_with(monkeypatch, control)
    owner = failure.value.owner
    assert owner is not None and not failure.value.cleanup_verified
    assert not owner.cleanup_verified
    for method in ("poll", "wait", "stop", "terminate"):
        with pytest.raises(ProcessOwnershipError, match="unverified"):
            call_proof_method(owner, method)
    with pytest.raises(ProcessOwnershipError, match="before verified"):
        owner.close()


def test_a_second_never_launched_refusal_or_one_after_ready_latches_mock(monkeypatch) -> None:
    refusal = b'{"kind":"error","reaped":false,"reason":"prctl_unavailable"}\n'
    for frames in ([refusal, refusal, DONE_FRAME], [READY_FRAME, refusal, DONE_FRAME]):
        parent, child = socket.socketpair()
        process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.17, 0.29)
        try:
            child.sendall(b"".join(frames))
            with pytest.raises(ProcessOwnershipError):
                process.poll()
            assert not process.cleanup_verified
            with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
                process.poll()
        finally:
            parent.close()
            child.close()


@pytest.mark.parametrize("interrupt", [KeyboardInterrupt, SystemExit])
def test_interrupt_is_reraised_unchanged_after_verified_launch_cleanup_mock(
    monkeypatch, interrupt
) -> None:
    control = ScriptedControl([interrupt(), DONE_FRAME])
    with pytest.raises(interrupt):
        spawn_with(monkeypatch, control)
    assert control.events == ["half_closed", "closed"]


@pytest.mark.parametrize("interrupt", [KeyboardInterrupt, SystemExit])
@pytest.mark.parametrize(
    "script",
    [[CLEANUP_UNVERIFIED_FRAME], [TimeoutError("late"), TimeoutError("late")]],
    ids=["unverified_error", "no_proof"],
)
def test_interrupt_never_drops_an_owner_whose_cleanup_is_unverified_mock(
    monkeypatch, interrupt, script
) -> None:
    control = ScriptedControl([interrupt(), *script])
    with pytest.raises(ownership.LinuxLaunchError) as failure:
        spawn_with(monkeypatch, control)
    assert failure.value.owner is not None and not failure.value.cleanup_verified


def test_interrupt_during_cleanup_hands_the_owner_over_mock(monkeypatch) -> None:
    control = ScriptedControl([TimeoutError("handshake"), KeyboardInterrupt()])
    with pytest.raises(ownership.LinuxLaunchError) as failure:
        spawn_with(monkeypatch, control)
    assert failure.value.owner is not None and not failure.value.cleanup_verified


@pytest.mark.parametrize("script", [[DONE_FRAME], []], ids=["verified", "unverified"])
def test_a_started_guardian_is_wrapped_even_if_wrapping_is_interrupted_mock(
    monkeypatch, script
) -> None:
    real_init = ownership.LinuxOwnedProcess.__init__
    calls: list[int] = []

    def interrupted_once(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise KeyboardInterrupt
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(ownership.LinuxOwnedProcess, "__init__", interrupted_once)
    control = ScriptedControl(script)
    if script:
        with pytest.raises(KeyboardInterrupt):
            spawn_with(monkeypatch, control)
    else:
        with pytest.raises(ownership.LinuxLaunchError) as failure:
            spawn_with(monkeypatch, control)
        assert failure.value.owner is not None and not failure.value.cleanup_verified
    assert len(calls) == 2  # The created guardian was wrapped by the handler, never lost.


def test_missing_seqpacket_support_is_a_precise_launch_error_without_a_guardian_mock(
    monkeypatch,
) -> None:
    def unsupported(*_a):
        raise OSError(errno.EAFNOSUPPORT, "test-owned unsupported socket type")

    monkeypatch.setattr(ownership.socket, "socketpair", unsupported)
    monkeypatch.setattr(ownership.subprocess, "Popen", lambda *a, **k: pytest.fail("guardian"))
    with pytest.raises(ownership.LinuxLaunchError, match="AF_UNIX SOCK_SEQPACKET") as failure:
        ownership.LinuxOwnedProcess.spawn(
            argv=[sys.executable],
            cwd=Path.cwd(),
            env={},
            stdin=-3,
            stdout=-3,
            stderr=-3,
            startup_timeout_seconds=0.3,
            shutdown_seconds=0.17,
            kill_seconds=0.29,
        )
    assert failure.value.owner is None and failure.value.cleanup_verified


def test_guardian_worker_spawn_failure_keeps_its_precise_reason_mock(monkeypatch) -> None:
    monkeypatch.setattr(ownership, "establish_linux_subreaper", lambda: None)
    monkeypatch.setattr(ownership.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(ownership.select, "select", lambda *_a: ([], [], []))

    def refused(*_a, **_kw):
        raise OSError(errno.ENOEXEC, "test-owned exec format error")

    monkeypatch.setattr(ownership.subprocess, "Popen", refused)
    with pytest.raises(ownership.LinuxSetupError) as failure:
        ownership._supervise(
            SimpleNamespace(set_inheritable=lambda _v: None), [sys.executable], 0.17, 0.29
        )
    assert failure.value.reason == "worker_spawn_failed"
    assert str(failure.value) == ownership.SETUP_REASONS["worker_spawn_failed"]


def test_retained_ownership_paces_each_unsuccessful_iteration_mock(monkeypatch) -> None:
    script = iter([(False, 0), (False, 0), (True, 7)])
    sleeps: list[float] = []
    signals: list[int] = []
    monkeypatch.setattr(ownership, "_reap", lambda *_a: next(script))
    monkeypatch.setattr(ownership, "_signal_direct", lambda sig, *a: signals.append(sig))
    monkeypatch.setattr(
        ownership, "time", ModuleView(ownership.time, sleep=lambda seconds: sleeps.append(seconds))
    )
    assert ownership._retain_ownership(101, 0, {101}) == 7
    assert sleeps == [ownership.REAPER_POLL_SECONDS] * 2  # Never a busy loop.
    assert signals == [signal.SIGKILL] * 2


@pytest.mark.parametrize(
    "failure_point",
    ["signal", "wait", "procfs"],
)
def test_transient_cleanup_error_before_echild_is_reported_unverified_mock(
    monkeypatch, failure_point
) -> None:
    clock = [0.0]
    calls = {"reap": 0, "signal": 0}

    def reap(*_a):
        calls["reap"] += 1
        if failure_point == "wait" and calls["reap"] == 1:
            raise OSError(errno.EIO, "test-owned transient wait failure")
        return (calls["reap"] >= 3, 0)

    def signal_direct(_sig, *_a):
        calls["signal"] += 1
        if failure_point == "signal" and calls["signal"] == 1:
            raise PermissionError("test-owned signal denied")
        if failure_point == "procfs" and calls["signal"] == 1:
            raise OSError("test-owned procfs enumeration failure")

    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, monotonic=lambda: clock[0]))
    monkeypatch.setattr(
        ownership.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    )
    monkeypatch.setattr(ownership, "_reap", reap)
    monkeypatch.setattr(ownership, "_signal_direct", signal_direct)
    # The tree still reaches ECHILD inside the window, yet the attempt is not clean.
    with pytest.raises(ProcessOwnershipError, match="reported an error before reaping"):
        ownership._cleanup(101, None, 0.05, 0.05)
    assert calls["reap"] == 3


def test_guardian_reports_a_transient_cleanup_error_before_its_done_proof_mock(
    monkeypatch,
) -> None:
    events: list[object] = []
    control = SimpleNamespace(
        set_inheritable=lambda _v: None, recv=lambda *_a: b'{"kind":"stop"}\n'
    )
    stages = iter([(False, None), (False, None), (True, 0), (True, 0)])
    selects = iter([([], [], []), ([control], [], [])])
    signalled: list[int] = []

    def signal_direct(sig, *_a):
        signalled.append(sig)
        if len(signalled) == 1:
            raise PermissionError("test-owned signal denied")

    monkeypatch.setattr(ownership, "establish_linux_subreaper", lambda: None)
    monkeypatch.setattr(ownership.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(
        ownership.subprocess, "Popen", lambda *_a, **_kw: SimpleNamespace(pid=101, returncode=None)
    )
    monkeypatch.setattr(ownership, "_detach_worker_pipes", lambda: None)
    monkeypatch.setattr(ownership.select, "select", lambda *_a: next(selects))
    monkeypatch.setattr(ownership, "_reap", lambda *_a: next(stages))
    monkeypatch.setattr(ownership, "_signal_direct", signal_direct)
    monkeypatch.setattr(ownership, "_send", lambda _c, payload: events.append(payload))
    # A4-N3: a transient cleanup error is a failure even when ECHILD is reached later.
    assert ownership._supervise(control, [sys.executable], 0.5, 0.5) == 1
    assert [event["kind"] for event in events] == ["ready", "stopping", "error", "done"]
    assert events[2]["reason"] == "cleanup_unverified" and events[3]["reaped"] is True


def test_error_then_done_from_a_real_cleanup_error_never_certifies_the_owner_mock() -> None:
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.17, 0.29)
    try:
        child.sendall(CLEANUP_UNVERIFIED_FRAME + DONE_FRAME)
        process._ready_seen = True  # A handshake that completed before the error.
        for _ in range(2):
            with pytest.raises(ProcessOwnershipError):
                process.stop(timeout=0.05)
        assert not process.cleanup_verified
    finally:
        parent.close()
        child.close()


def build_linux_adapter(project_root, monkeypatch):
    """A real adapter on a mocked Linux platform with a recording spawn double."""

    from test_editor_process import FixtureProcess

    import image_correction.editor_process as module

    spawns: list[dict[str, object]] = []

    class Process:
        stdin = None
        stdout = None
        code: int | None = None

        @classmethod
        def spawn(cls, **kwargs: object) -> Process:
            spawns.append(kwargs)
            return cls()

        def poll(self) -> int | None:
            return self.code

        def process_ids(self) -> tuple[int, ...]:
            return (101,)

        def stop(self, **_kw: object) -> None:
            self.code = 0

        def wait(self, **_kw: object) -> int:
            return 0

        def close(self) -> None:
            pass

    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(module, "LinuxOwnedProcess", Process)
    monkeypatch.setattr(module, "project_editor_environment", lambda _config: {})
    return FixtureProcess(project_root), spawns, module


def assert_recovered_and_reusable(adapter, spawns, module) -> None:
    snapshot = adapter.snapshot()
    assert snapshot.healthy and snapshot.cleanup_verified and not snapshot.compute_child_alive
    assert adapter._process is None and adapter._log is None  # The log handle was closed.
    adapter.unload()  # Nothing to stop: succeeds repeatedly.
    adapter.unload()
    before = len(spawns)
    adapter._start()  # The next launch is admitted.
    assert len(spawns) == before + 1
    adapter._stop("closed", graceful=False)
    adapter.close()
    assert adapter.snapshot().cleanup_verified and adapter._log is None


def test_expired_deadline_before_spawn_recovers_like_windows_mock(
    project_root, monkeypatch
) -> None:
    from image_correction.concurrency import ServiceDeadlineError

    adapter, spawns, module = build_linux_adapter(project_root, monkeypatch)
    with pytest.raises(ServiceDeadlineError, match="expired before Linux launch"):
        adapter._start(deadline=time.monotonic() - 0.001)
    assert spawns == []
    assert_recovered_and_reusable(adapter, spawns, module)


def test_missing_project_interpreter_before_spawn_recovers_mock(project_root, monkeypatch) -> None:
    from image_correction.paths import ProjectPathError

    adapter, spawns, module = build_linux_adapter(project_root, monkeypatch)
    real_command = adapter._command
    broken = [True]

    def command(generation: int) -> list[str]:
        if broken[0]:
            raise ProjectPathError("test-owned missing project interpreter")
        return real_command(generation)

    monkeypatch.setattr(adapter, "_command", command)
    with pytest.raises(ProjectPathError, match="missing project interpreter"):
        adapter._start()
    assert spawns == []
    broken[0] = False  # The operator fixes the environment: no restart is needed.
    assert_recovered_and_reusable(adapter, spawns, module)


def test_log_open_failure_before_spawn_recovers_mock(project_root, monkeypatch) -> None:
    adapter, spawns, module = build_linux_adapter(project_root, monkeypatch)
    fixed = SimpleNamespace(hex="a3-test-owned-log-collision")
    monkeypatch.setattr(module, "uuid4", lambda: fixed)
    log = project_root / "runs" / "editor-worker-logs" / f"worker-{fixed.hex}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_bytes(b"")
    try:
        with pytest.raises(FileExistsError):
            adapter._start()
        assert spawns == []
        log.unlink()
        assert_recovered_and_reusable(adapter, spawns, module)
    finally:
        log.unlink(missing_ok=True)


@pytest.mark.parametrize("owner_state", ["none", "verified"])
def test_launch_error_without_an_unverified_guardian_recovers_mock(
    project_root, monkeypatch, owner_state
) -> None:
    adapter, spawns, module = build_linux_adapter(project_root, monkeypatch)
    verified = SimpleNamespace(cleanup_verified=True)
    error = ownership.LinuxLaunchError("test-owned refusal", None)
    if owner_state == "verified":
        error = ownership.LinuxLaunchError("test-owned refusal", verified)  # type: ignore[arg-type]

    def refuse(**kwargs: object) -> None:
        spawns.append(kwargs)
        raise error

    monkeypatch.setattr(module.LinuxOwnedProcess, "spawn", refuse)
    with pytest.raises(ownership.LinuxLaunchError, match="refusal"):
        adapter._start()
    assert len(spawns) == 1 and adapter._process is None and adapter._log is None
    assert adapter.snapshot().healthy and adapter.snapshot().cleanup_verified
    adapter.unload()
    adapter.close()


@pytest.mark.parametrize(
    "unexpected",
    [RuntimeError("test-owned unexpected"), ProcessOwnershipError("test-owned plain")],
    ids=["runtime_error", "plain_ownership_error"],
)
def test_unexpected_exception_escaping_spawn_keeps_launch_unverified_mock(
    project_root, monkeypatch, unexpected
) -> None:
    adapter, spawns, module = build_linux_adapter(project_root, monkeypatch)

    def escape(**kwargs: object) -> None:
        spawns.append(kwargs)
        raise unexpected

    monkeypatch.setattr(module.LinuxOwnedProcess, "spawn", escape)
    with pytest.raises(type(unexpected)):
        adapter._start()
    try:
        snapshot = adapter.snapshot()
        assert not snapshot.healthy and not snapshot.cleanup_verified
        with pytest.raises(module.LocalEditorError, match="unhealthy"):
            adapter._start()
        for _ in range(2):
            with pytest.raises(module.LocalEditorError, match="no verified cleanup proof"):
                adapter.unload()
        with pytest.raises(module.LocalEditorError, match="no verified cleanup proof"):
            adapter.close()
    finally:
        adapter._log.close()


@pytest.mark.parametrize(
    "frames",
    [
        CLEANUP_UNVERIFIED_FRAME + DONE_FRAME,
        b'{"kind":"ids","ids":[101]}\n' + DONE_FRAME,
        b'{"kind":[]}\n' + DONE_FRAME,
        b'{"kind":{}}\n' + DONE_FRAME,
        b'{"kind":"error","reaped":false,"reason":[]}\n' + DONE_FRAME,
    ],
    ids=[
        "cleanup_error_then_done",
        "stale_ids_then_done",
        "list_kind_then_done",
        "object_kind_then_done",
        "list_reason_then_done",
    ],
)
def test_failed_launch_error_stream_never_restores_adapter_health_mock(
    project_root, monkeypatch, frames
) -> None:
    from test_editor_process import FixtureProcess

    import image_correction.editor_process as module

    parent, child = socket.socketpair()
    monkeypatch.setattr(ownership.socket, "socketpair", lambda *_a: (parent, child))

    def popen(*_a, **_kw):
        child.sendall(frames)
        child.shutdown(socket.SHUT_WR)
        return exited_guardian()

    monkeypatch.setattr(ownership.subprocess, "Popen", popen)
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(module, "project_editor_environment", lambda _c: {})
    adapter = FixtureProcess(project_root)
    try:
        with pytest.raises(ownership.LinuxLaunchError) as failure:
            adapter._start()
        assert failure.value.owner is adapter._process is not None
        assert not failure.value.cleanup_verified
        for _ in range(2):
            snapshot = adapter.snapshot()
            assert not snapshot.healthy and not snapshot.cleanup_verified
            assert snapshot.compute_child_alive  # Never reported dead without proof.
            with pytest.raises(module.LocalEditorError, match="unhealthy"):
                adapter._start()
            with pytest.raises(module.LocalEditorError, match="cleanup is unverified"):
                adapter.unload()
        with pytest.raises(module.LocalEditorError, match="cleanup is unverified"):
            adapter.close()
        assert adapter._process is failure.value.owner and adapter._log is not None
    finally:
        if adapter._log is not None:
            adapter._log.close()
        parent.close()
        child.close()


def test_prelaunch_failure_reaches_the_service_caller_and_keeps_service_healthy_mock(
    project_root, monkeypatch
) -> None:
    from test_local_editor import capabilities, make_request

    from image_correction.editor_service import EditorManagedService
    from image_correction.local_editor import EditorBackendRegistry
    from image_correction.paths import ProjectPathError

    adapter, spawns, _module = build_linux_adapter(project_root, monkeypatch)
    real_command = adapter._command
    broken = [True]

    def command(generation: int) -> list[str]:
        if broken[0]:
            raise ProjectPathError("test-owned missing project interpreter")
        return real_command(generation)

    monkeypatch.setattr(adapter, "_command", command)

    def factory(_slot: int) -> EditorBackendRegistry:
        registry = EditorBackendRegistry()
        registry.register(adapter)
        return registry

    service = EditorManagedService(
        make_editor_service_config(
            max_image_bytes=1_000_000,
            max_image_pixels=1_000_000,
            max_request_body_bytes=2_000_000,
            max_output_bytes=100_000,
            max_queue_size=4,
            max_batch_size=2,
            max_concurrent_requests=2,
            batch_window_seconds=0.01,
            request_deadline_seconds=2,
            worker_startup_timeout_seconds=2.0,
            worker_count=1,
        ),
        capabilities(max_concurrent_requests=2),
        factory,
    )
    try:
        for attempt in (1, 2):  # The failure is repeatable, not a one-time wedge.
            with pytest.raises(ProjectPathError, match="missing project interpreter"):
                service.edit(make_request(f"request-{attempt}"))
            assert service.lifecycle_snapshot()["healthy"] is True
        assert spawns == []
    finally:
        service.close()


TREE_PROGRAM = r"""
import json, os, pathlib, signal, sys, time
import image_correction
assert pathlib.Path(image_correction.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[3]))
marker = pathlib.Path(sys.argv[1])
mode = sys.argv[2]
leader = os.getpid()
first = os.fork()
if first == 0:
    os.setsid()
    intermediate = os.getpid()
    if mode == 'double_fork':
        if os.fork() != 0:
            os._exit(0)
    if mode in {'ignore_term', 'double_fork'}:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    marker.write_text(json.dumps([leader, intermediate, os.getpid()]))
while True:
    time.sleep(1)
"""


def test_guardian_detaches_its_pipe_ends_mock(monkeypatch) -> None:
    targets = []
    monkeypatch.setattr(ownership.os, "dup2", lambda source, target: targets.append(target))
    ownership._detach_worker_pipes()
    assert targets == [0, 1]


def test_tree_telemetry_excludes_outer_and_nested_guardians_mock(project_tmp, monkeypatch) -> None:
    for pid, command in (
        (102, b"python\0-m\0image_correction.linux_process_ownership\0"),
        (103, b"python\0-m\0image_correction.editor_worker\0"),
    ):
        folder = project_tmp / str(pid)
        folder.mkdir()
        (folder / "cmdline").write_bytes(command)
    monkeypatch.setattr(ownership, "Path", lambda _path: project_tmp)
    monkeypatch.setattr(ownership, "os", ModuleView(ownership.os, getpid=lambda: 101))
    monkeypatch.setattr(
        ownership, "_children", lambda pid: (102,) if pid == 101 else (103,) if pid == 102 else ()
    )
    assert ownership._tree_ids() == (103,)


def test_editor_handshake_uses_remaining_batch_startup_budget_mock(
    project_root, monkeypatch
) -> None:
    from test_editor_process import FixtureProcess

    import image_correction.editor_process as module

    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(module, "project_editor_environment", lambda _c: {})
    monkeypatch.setattr(module, "time", ModuleView(module.time, monotonic=lambda: 10.0))
    captured = {}

    def spawn(**kwargs):
        captured.update(kwargs)
        raise ownership.LinuxLaunchError("test-owned stop before compute", None)

    monkeypatch.setattr(module.LinuxOwnedProcess, "spawn", spawn)
    adapter = FixtureProcess(project_root)
    with pytest.raises(ownership.LinuxLaunchError):
        adapter._start(deadline=10.41)
    assert captured["startup_timeout_seconds"] == pytest.approx(0.41)
    assert adapter._log is None  # No guardian existed, so the launch recovered and closed it.


def _wait_marker(path: Path) -> list[int]:
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                pass
        time.sleep(0.01)
    pytest.fail("test-owned child did not establish its readiness marker")


@pytest.mark.skipif(
    sys.platform != "linux", reason="Linux nested real-process CPU CI; locally not_run"
)
def test_linux_nested_guardian_tree_is_reaped(project_tmp: Path) -> None:
    source = Path(ownership.__file__).resolve().parents[1]
    marker = project_tmp / "tree.json"
    nested_marker = project_tmp / "nested.json"
    program = r"""
import json, os, pathlib, subprocess, sys, time
from image_correction.linux_process_ownership import LinuxOwnedProcess
p = LinuxOwnedProcess.spawn(argv=[sys.executable, '-c', sys.argv[1], sys.argv[2],
    'double_fork', sys.argv[3]], cwd=pathlib.Path.cwd(), env=dict(os.environ),
    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    startup_timeout_seconds=8., shutdown_seconds=.17, kill_seconds=2.)
pathlib.Path(sys.argv[4]).write_text(json.dumps([os.getpid(), p.pid]))
time.sleep(30)
"""
    process = ownership.LinuxOwnedProcess.spawn(
        argv=[
            sys.executable,
            "-c",
            program,
            TREE_PROGRAM,
            str(marker),
            str(source),
            str(nested_marker),
        ],
        cwd=project_tmp,
        env=dict(os.environ),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        startup_timeout_seconds=8.0,
        shutdown_seconds=0.17,
        kill_seconds=3.0,
    )
    try:
        ids = _wait_marker(marker)
        nested = _wait_marker(nested_marker)
        telemetry = process.process_ids()
        assert process.pid not in telemetry and nested[1] not in telemetry
        assert ids[-1] in telemetry
    finally:
        process.stop()
    assert process.cleanup_verified
    assert all(not (Path("/proc") / str(pid)).exists() for pid in {*ids, *nested, process.pid})


@pytest.mark.skipif(sys.platform != "linux", reason="Linux real-process CPU CI; locally not_run")
@pytest.mark.parametrize("mode", ["setsid", "double_fork", "ignore_term"])
def test_linux_real_tree_is_terminated_and_reaped(project_tmp: Path, mode: str) -> None:
    source = Path(ownership.__file__).resolve().parents[1]
    marker = project_tmp / "tree.json"
    process = ownership.LinuxOwnedProcess.spawn(
        argv=[sys.executable, "-c", TREE_PROGRAM, str(marker), mode, str(source)],
        cwd=project_tmp,
        env=dict(os.environ),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        startup_timeout_seconds=8.0,
        shutdown_seconds=0.17,
        kill_seconds=2.0,
    )
    try:
        ids = _wait_marker(marker)
        assert ids[-1] in process.process_ids()
    finally:
        process.stop()
    assert process.cleanup_verified and process.process_ids() == ()
    assert process._process.poll() is not None
    assert all(not (Path("/proc") / str(pid)).exists() for pid in {*ids, process.pid})


PARENT_PROGRAM = r"""
import json, os, pathlib, sys, time
import image_correction
assert pathlib.Path(image_correction.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[2]))
given = int(sys.argv[sys.argv.index('--parent-pid') + 1])
pathlib.Path(sys.argv[1]).write_text(json.dumps([given, os.getppid(), os.getpid()]))
while True:
    time.sleep(1)
"""


@pytest.mark.skipif(sys.platform != "linux", reason="Linux real-process CPU CI; locally not_run")
def test_linux_worker_parent_pid_argument_is_its_immediate_guardian(project_tmp: Path) -> None:
    source = Path(ownership.__file__).resolve().parents[1]
    marker = project_tmp / "parent.json"
    caller_claim = os.getpid()
    process = ownership.LinuxOwnedProcess.spawn(
        argv=[
            sys.executable,
            "-c",
            PARENT_PROGRAM,
            str(marker),
            str(source),
            "--parent-pid",
            str(caller_claim),
        ],
        cwd=project_tmp,
        env=dict(os.environ),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        startup_timeout_seconds=8.0,
        shutdown_seconds=0.17,
        kill_seconds=2.0,
    )
    try:
        given, parent, worker = _wait_marker(marker)
        # The worker's PDEATHSIG-style check binds its immediate parent, the guardian,
        # never the caller whose PID the launch command carried.
        assert given == parent == process.pid
        assert given != caller_claim and worker != parent
    finally:
        process.stop()
    assert process.cleanup_verified


@pytest.mark.skipif(sys.platform != "linux", reason="Linux real-process CPU CI; locally not_run")
def test_linux_caller_death_guardian_reaps_double_fork(project_tmp: Path) -> None:
    # This isolated harness becomes the nearest subreaper outside the guardian,
    # so CI does not rely on PID 1 promptly reaping the orphaned guardian itself.
    source = Path(ownership.__file__).resolve().parents[1]
    harness = r"""
import json, os, pathlib, subprocess, sys, time
from image_correction.linux_process_ownership import establish_linux_subreaper, _cleanup
establish_linux_subreaper()
owner_program = '''
import os, pathlib, subprocess, sys, time
from image_correction.linux_process_ownership import LinuxOwnedProcess
p = LinuxOwnedProcess.spawn(argv=[sys.executable, '-c', sys.argv[1], sys.argv[2],
    'double_fork', sys.argv[3]], cwd=pathlib.Path.cwd(), env=dict(os.environ),
    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    startup_timeout_seconds=8., shutdown_seconds=.17, kill_seconds=2.)
pathlib.Path(sys.argv[4]).write_text(str(p.pid))
time.sleep(30)
'''
root = pathlib.Path.cwd()
marker = root / 'tree.json'
guardian = root / 'guardian.txt'
owner = subprocess.Popen([sys.executable, '-c', owner_program, sys.argv[1],
    str(marker), sys.argv[2], str(guardian)])
try:
    # A child's write_text creates each file before writing it, so retry the
    # parse until both texts are complete, as _wait_marker does.
    deadline = time.monotonic() + 8
    while True:
        assert time.monotonic() < deadline
        try:
            ids = json.loads(marker.read_text())
            guardian_pid = int(guardian.read_text())
            break
        except (OSError, ValueError):
            time.sleep(.01)
    owner.kill()
    owner.wait(timeout=3)
    deadline = time.monotonic() + 5
    while True:
        pid, status = os.waitpid(guardian_pid, os.WNOHANG)
        if pid:
            assert os.waitstatus_to_exitcode(status) == 0
            break
        assert time.monotonic() < deadline
        time.sleep(.01)
    assert all(not (pathlib.Path('/proc') / str(pid)).exists() for pid in ids)
finally:
    if owner.poll() is None:
        owner.kill()
    owner.wait(timeout=3)
    _cleanup(owner.pid, owner.returncode, .17, 2.)
"""
    result = subprocess.run(
        [sys.executable, "-c", harness, TREE_PROGRAM, str(source)],
        cwd=project_tmp,
        timeout=20,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode()


def open_peer_owner() -> tuple[ownership.LinuxOwnedProcess, socket.socket, socket.socket]:
    """An exited-guardian owner whose peer stays open so EOF can never latch it."""

    parent, child = socket.socketpair()
    return ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.17, 0.29), parent, child


def assert_permanently_unverified(process: ownership.LinuxOwnedProcess) -> None:
    assert not process.cleanup_verified and process.returncode is None
    assert process._unverified_reason is not None
    for later in ("poll", "wait", "process_ids", "terminate", "kill"):
        with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
            getattr(process, later)()
    with pytest.raises(ProcessOwnershipError, match="before verified"):
        process.close()


@pytest.mark.parametrize(
    "request_kind,reply,expected_message",
    [
        ("stop", b'{"kind":"ids","ids":[101]}\n', "ids frame where stopping was expected"),
        ("kill", b'{"kind":"ids","ids":[101]}\n', "ids frame where stopping was expected"),
        ("ids", b'{"kind":"stopping"}\n', "stopping frame where ids was expected"),
    ],
)
def test_reply_of_the_wrong_kind_then_done_latches_with_the_peer_open_mock(
    request_kind: str, reply: bytes, expected_message: str
) -> None:
    process, parent, child = open_peer_owner()
    try:
        child.sendall(reply + DONE_FRAME)
        with pytest.raises(ProcessOwnershipError, match=expected_message):
            if request_kind == "stop":
                process.stop(timeout=0.1)
            elif request_kind == "kill":
                process.kill()
            else:
                process.process_ids()
        assert_permanently_unverified(process)
    finally:
        parent.close()
        child.close()


INVALID_IDS_FRAMES = [
    pytest.param(b'{"kind":"ids","ids":[-1]}\n', id="negative"),
    pytest.param(b'{"kind":"ids","ids":[0]}\n', id="zero"),
    pytest.param(b'{"kind":"ids","ids":[1,1]}\n', id="duplicate"),
    pytest.param(b'{"kind":"ids","ids":[true]}\n', id="boolean"),
    pytest.param(b'{"kind":"ids","ids":[1.5]}\n', id="float"),
    pytest.param(b'{"kind":"ids","ids":"101"}\n', id="not_a_list"),
    pytest.param(b'{"kind":"ids"}\n', id="missing_ids"),
    pytest.param(b'{"kind":"ids","ids":[101],"extra":1}\n', id="extra_key"),
    pytest.param(
        b'{"kind":"ids","ids":' + json.dumps(list(range(1, 4099))).encode() + b"}\n",
        id="above_the_census_cap",
    ),
]


@pytest.mark.parametrize("frame", INVALID_IDS_FRAMES)
def test_rejected_identity_frames_latch_permanently_even_before_done_mock(frame: bytes) -> None:
    process, parent, child = open_peer_owner()
    try:
        child.sendall(frame + DONE_FRAME)
        with pytest.raises(ProcessOwnershipError, match="identities are invalid"):
            process.process_ids()
        assert_permanently_unverified(process)
    finally:
        parent.close()
        child.close()


@pytest.mark.parametrize(
    "frame",
    [b'{"kind":"stopping","extra":1}\n', b'{"kind":"stopping","ids":[1]}\n'],
)
def test_stopping_reply_with_extra_keys_latches_mock(frame: bytes) -> None:
    process, parent, child = open_peer_owner()
    try:
        child.sendall(frame + DONE_FRAME)
        with pytest.raises(ProcessOwnershipError, match="stopping frame is malformed"):
            process.terminate()
        assert_permanently_unverified(process)
    finally:
        parent.close()
        child.close()


def test_ready_frame_with_extra_keys_latches_mock() -> None:
    process, parent, child = open_peer_owner()
    try:
        child.sendall(b'{"kind":"ready","extra":1}\n' + DONE_FRAME)
        with pytest.raises(ProcessOwnershipError, match="unexpected ready"):
            process.poll()
        assert_permanently_unverified(process)
    finally:
        parent.close()
        child.close()


def test_invalid_stale_identity_frame_latches_while_draining_mock() -> None:
    process, parent, child = open_peer_owner()
    process._pending_replies = ["ids"]  # An earlier ids request timed out unanswered.
    try:
        # The stale reply is skipped only when its own schema is valid.
        child.sendall(b'{"kind":"ids","ids":[-1]}\n{"kind":"stopping"}\n' + DONE_FRAME)
        with pytest.raises(ProcessOwnershipError, match="identities are invalid"):
            process.terminate()
        assert_permanently_unverified(process)
    finally:
        parent.close()
        child.close()


def test_replies_are_matched_in_request_order_without_latching_mock() -> None:
    process, parent, child = open_peer_owner()
    process._pending_replies = ["ids", "stopping"]  # Two earlier requests timed out.
    try:
        child.sendall(
            b'{"kind":"ids","ids":[101]}\n{"kind":"stopping"}\n{"kind":"ids","ids":[102]}\n'
        )
        assert process.process_ids() == (102,)
        assert process._pending_replies == [] and process._unverified_reason is None
    finally:
        parent.close()
        child.close()


def test_windows_owner_poll_failure_propagates_through_the_editor_snapshot_mock(
    project_root,
) -> None:
    from test_editor_process import FixtureProcess

    from image_correction.sam3_process_ownership import WindowsOwnedProcess

    # The production Windows wrapper over a kernel double that reports WAIT_FAILED.
    kernel = SimpleNamespace(WaitForSingleObject=lambda *_a: 0xFFFFFFFF)
    windows = WindowsOwnedProcess(SimpleNamespace(_kernel=kernel), 123, 456, None, None, 0.29)
    adapter = FixtureProcess(project_root)
    adapter._process = windows
    adapter._cleanup_verified = False
    try:
        with pytest.raises(ProcessOwnershipError, match="Windows owned process wait failed"):
            windows.poll()
        with pytest.raises(ProcessOwnershipError, match="Windows owned process wait failed"):
            adapter.snapshot()
        with pytest.raises(ProcessOwnershipError, match="Windows owned process wait failed"):
            _ = adapter.loaded
    finally:
        adapter._process = None  # The double never created an OS handle to close.


def test_alive_on_latch_handling_is_limited_to_the_linux_owner_mock() -> None:
    import image_correction.editor_process as module

    class Failing:
        def poll(self) -> int | None:
            raise ProcessOwnershipError("test-owned non-Linux ownership failure")

    with pytest.raises(ProcessOwnershipError, match="non-Linux ownership failure"):
        module._owner_alive(Failing())  # type: ignore[arg-type]
    assert module._owner_alive(SimpleNamespace(poll=lambda: None)) is True  # type: ignore[arg-type]
    assert module._owner_alive(SimpleNamespace(poll=lambda: 0)) is False  # type: ignore[arg-type]


def spawn_with_fake_popen(monkeypatch, inherit) -> dict[str, object]:
    """Run spawn up to a failing Popen and return the arguments Popen received."""

    captured: dict[str, object] = {}
    parent = SimpleNamespace(close=lambda: None, fileno=lambda: 12)
    child = SimpleNamespace(close=lambda: None, fileno=lambda: 13)
    monkeypatch.setattr(ownership.socket, "socketpair", lambda *_a: (parent, child))

    def popen(*_a, **kwargs):
        captured.update(kwargs)
        raise OSError("test-owned guardian exec failure")

    monkeypatch.setattr(ownership.subprocess, "Popen", popen)
    with pytest.raises(ownership.LinuxLaunchError) as failure:
        ownership.LinuxOwnedProcess.spawn(
            argv=[sys.executable],
            cwd=Path.cwd(),
            env={},
            stdin=-3,
            stdout=-3,
            stderr=-3,
            startup_timeout_seconds=0.3,
            shutdown_seconds=0.17,
            kill_seconds=0.29,
            inherit_fds=inherit,
        )
    assert failure.value.owner is None
    return captured


def test_spawn_passes_only_the_control_endpoint_and_requested_descriptors_mock(
    monkeypatch,
) -> None:
    first, second = os.pipe()
    try:
        captured = spawn_with_fake_popen(monkeypatch, (first, second))
        assert captured["pass_fds"] == (13, first, second)
        assert captured["close_fds"] is True
        captured = spawn_with_fake_popen(monkeypatch, ())
        assert captured["pass_fds"] == (13,)  # The conservative default inherits nothing.
    finally:
        os.close(first)
        os.close(second)


def closed_descriptor() -> int:
    descriptor = os.open(os.devnull, os.O_RDONLY)
    os.close(descriptor)
    return descriptor


@pytest.mark.parametrize(
    "inherit",
    [
        (True,),
        (-1,),
        # A4-N4: a lease opened while a standard stream was closed is refused.
        (0,),
        (1,),
        (2,),
        (3, 3),
        (1.5,),
        "12",
        tuple(range(ownership.MAX_INHERITED_DESCRIPTORS + 1)),
        pytest.param("closed", id="closed_descriptor"),
    ],
)
def test_spawn_rejects_invalid_inherited_descriptors_before_any_os_effect_mock(
    monkeypatch, inherit
) -> None:
    if inherit == "closed":
        inherit = (closed_descriptor(),)
    monkeypatch.setattr(
        ownership.socket, "socketpair", lambda *_a: pytest.fail("invalid descriptor reached socket")
    )
    monkeypatch.setattr(
        ownership.subprocess, "Popen", lambda *_a, **_kw: pytest.fail("Popen was reached")
    )
    with pytest.raises(ownership.LinuxLaunchError, match="inherited descriptor") as failure:
        ownership.LinuxOwnedProcess.spawn(
            argv=[sys.executable],
            cwd=Path.cwd(),
            env={},
            stdin=-3,
            stdout=-3,
            stderr=-3,
            startup_timeout_seconds=0.3,
            shutdown_seconds=0.17,
            kill_seconds=0.29,
            inherit_fds=inherit,
        )
    assert failure.value.owner is None


def test_editor_adapter_hands_bound_lease_descriptors_to_each_guardian_mock(
    project_root, monkeypatch
) -> None:
    adapter, spawns, _module = build_linux_adapter(project_root, monkeypatch)
    adapter._start()
    assert spawns[-1]["inherit_fds"] == ()  # Nothing is inherited until a lease is bound.
    adapter._stop("closed", graceful=False)
    adapter.bind_gpu_lease_descriptors([7, 9])
    adapter._start()
    assert spawns[-1]["inherit_fds"] == (7, 9)
    adapter._stop("closed", graceful=False)
    for invalid in ([True], [-1], ["7"], [0], [1], [2], [7, 2]):
        with pytest.raises(ValueError, match="lease descriptors"):
            adapter.bind_gpu_lease_descriptors(invalid)
    adapter.bind_gpu_lease_descriptors(())
    adapter._start()
    assert spawns[-1]["inherit_fds"] == ()
    adapter._stop("closed", graceful=False)
    adapter.close()


LEASE_WORKER_PROGRAM = r"""
import json, os, pathlib, sys, time
import image_correction
assert pathlib.Path(image_correction.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[2]))
links = []
for name in os.listdir('/proc/self/fd'):
    try:
        links.append(os.readlink('/proc/self/fd/' + name))
    except OSError:
        pass
pathlib.Path(sys.argv[1]).write_text(json.dumps([link.endswith('gpu-0.lock') for link in links]))
while True:
    time.sleep(1)
"""


@pytest.mark.skipif(sys.platform != "linux", reason="Linux real-process CPU CI; locally not_run")
def test_linux_guardian_keeps_the_gpu_lease_after_the_service_side_releases_it(
    project_tmp: Path,
) -> None:
    from image_correction.gpu_lease import GpuLeaseConflictError, GpuLeaseManager, GpuLeasePolicy

    source = Path(ownership.__file__).resolve().parents[1]
    marker = project_tmp / "lease-worker.json"
    policy = GpuLeasePolicy("dedicated", project_tmp / "leases", None)
    lease = GpuLeaseManager(policy).acquire([0])
    successor = GpuLeaseManager(policy)
    process = ownership.LinuxOwnedProcess.spawn(
        argv=[sys.executable, "-c", LEASE_WORKER_PROGRAM, str(marker), str(source)],
        cwd=project_tmp,
        env=dict(os.environ),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        startup_timeout_seconds=8.0,
        shutdown_seconds=0.17,
        kill_seconds=2.0,
        inherit_fds=lease.inheritable_descriptors(),
    )
    try:
        # The workload itself never inherits the lock descriptor; only the guardian does.
        assert not any(_wait_marker(marker))
        lease.release()  # The service side exits or restarts: its copies close.
        with pytest.raises(GpuLeaseConflictError):
            successor.acquire([0])  # The guardian still holds the exclusion.
    finally:
        process.stop()
    assert process.cleanup_verified
    successor.acquire([0]).release()  # Released only after the tree was proven reaped.


# Attempt 5 (tier 3): lease custody (A4-N1), parser latching (A4-N2), failure exit
# status (A4-N3), standard-stream descriptors (A4-N4).


class CustodySocket:
    """Socket double for the custody seams; identity is its only equality."""

    def __init__(self, fileno: int, replies: list[bytes | BaseException] | None = None) -> None:
        self._fileno = fileno
        self.replies = list(replies or [])
        self.sent: list[bytes] = []
        self.timeouts: list[float] = []
        self.closed = False

    def fileno(self) -> int:
        return self._fileno

    def sendall(self, data: bytes) -> None:
        if self.closed:
            raise OSError(errno.EBADF, "test-owned closed socket")
        self.sent.append(data)

    def recv(self, _bound: int) -> bytes:
        item = self.replies.pop(0) if self.replies else b""
        if isinstance(item, BaseException):
            raise item
        return item

    def settimeout(self, value: float) -> None:
        self.timeouts.append(value)

    def setblocking(self, _flag: bool) -> None:
        pass

    def set_inheritable(self, _flag: bool) -> None:
        pass

    def close(self) -> None:
        self.closed = True


def is_open(descriptor: int) -> bool:
    try:
        os.fstat(descriptor)
    except OSError:
        return False
    return True


def lease_file_descriptors(project_tmp: Path, count: int) -> list[int]:
    """Real regular-file descriptors standing in for received lease duplicates."""

    path = project_tmp / "custody-lease.lock"
    path.touch()
    return [os.open(path, os.O_RDWR) for _ in range(count)]


def deposit_frame(leases: int) -> bytes:
    return b'{"kind":"deposit","leases":%d}\n' % leases


def root_with_deposit(monkeypatch, project_tmp, session, leases=2, frame=None):
    """A custody root that has received one deposit through the patched seams."""

    endpoint, worker_end = CustodySocket(40), CustodySocket(41)
    received = [os.open(os.devnull, os.O_RDONLY), *lease_file_descriptors(project_tmp, leases)]
    monkeypatch.setattr(ownership, "_seqpacket_pair", lambda: (endpoint, worker_end))
    monkeypatch.setattr(
        ownership,
        "_recv_fds",
        lambda _sock: (deposit_frame(leases) if frame is None else frame, list(received), 0),
    )
    # The production seam wraps the received session descriptor; this double owns it.
    monkeypatch.setattr(ownership, "_adopt_session", lambda fd: (os.close(fd), session)[1])
    root = ownership._LeaseCustody(offer=True)
    assert root.worker_endpoint() is worker_end and root.endpoint is endpoint
    assert root.service([endpoint]) is True
    return root, endpoint, received


def test_custody_root_holds_a_killed_depositor_lease_until_its_own_echild_mock(
    project_tmp, monkeypatch
) -> None:
    import image_correction.gpu_lease as lease_module
    from image_correction.gpu_lease import GpuLeaseConflictError, GpuLeaseManager, GpuLeasePolicy

    policy = GpuLeasePolicy("dedicated", project_tmp / "leases", None)
    lease = GpuLeaseManager(policy).acquire([0])
    with monkeypatch.context() as linux:
        linux.setattr(lease_module, "sys", SimpleNamespace(platform="linux"))
        shared = lease.inheritable_descriptors()  # The service hands its lock to a guardian.
    nested_copies = [os.dup(value) for value in shared]  # The nested guardian's inheritance.
    deposited = [os.dup(value) for value in nested_copies]  # SCM_RIGHTS copies in the root.
    session = CustodySocket(42, [b""])  # The depositor dies without withdrawing.
    endpoint, worker_end = CustodySocket(40), CustodySocket(41)
    session_descriptor = os.open(os.devnull, os.O_RDONLY)
    monkeypatch.setattr(ownership, "_seqpacket_pair", lambda: (endpoint, worker_end))
    monkeypatch.setattr(
        ownership, "_recv_fds", lambda _s: (deposit_frame(1), [session_descriptor, *deposited], 0)
    )
    monkeypatch.setattr(ownership, "_adopt_session", lambda fd: (os.close(fd), session)[1])
    root = ownership._LeaseCustody(offer=True)
    try:
        assert root.worker_endpoint() is worker_end
        assert root.service([endpoint]) is True and session.sent == [ownership.HELD_FRAME]
        for value in nested_copies:
            os.close(value)  # SIGKILL of the nested guardian closes its inherited copy.
        lease.release()  # The service side exits or restarts as well.
        assert root.service([session]) is True and session.closed
        assert root.orphaned == deposited and all(is_open(value) for value in deposited)
        with pytest.raises(GpuLeaseConflictError):
            GpuLeaseManager(policy).acquire([0])  # The root still excludes while it reaps.
    finally:
        root.release_after_echild(0.29)  # Only the root's own ECHILD ends the exclusion.
    assert not any(is_open(value) for value in deposited) and endpoint.closed
    GpuLeaseManager(policy).acquire([0]).release()


def test_custody_withdrawal_after_the_depositor_echild_releases_only_the_root_copy_mock(
    project_tmp, monkeypatch
) -> None:
    session = CustodySocket(42, [ownership.WITHDRAW_FRAME])
    root, endpoint, received = root_with_deposit(monkeypatch, project_tmp, session)
    assert all(is_open(value) for value in received[1:])
    assert root.service([session]) is True
    assert session.sent == [ownership.HELD_FRAME, ownership.RELEASED_FRAME] and session.closed
    assert not any(is_open(value) for value in received[1:]) and root.held_count() == 0
    root.release_after_echild(0.29)
    assert endpoint.closed


@pytest.mark.parametrize(
    "reply", [b'{"kind":"withdraw","x":1}\n', b"garbage\n", OSError("test-owned reset")]
)
def test_custody_keeps_a_deposit_on_any_session_event_but_a_withdrawal_mock(
    project_tmp, monkeypatch, reply
) -> None:
    session = CustodySocket(42, [reply])
    root, _endpoint, received = root_with_deposit(monkeypatch, project_tmp, session)
    root.service([session])
    assert session.closed and root.orphaned == received[1:]
    assert all(is_open(value) for value in received[1:])
    root.release_after_echild(0.29)
    assert not any(is_open(value) for value in received[1:])


@pytest.mark.parametrize(
    "case", ["json", "count", "truncated", "pipe", "bound", "adopt", "held_send", "zero"]
)
def test_custody_refuses_a_bad_deposit_and_closes_every_received_descriptor_mock(
    project_tmp, monkeypatch, case
) -> None:
    session = CustodySocket(42)
    if case == "held_send":
        session.closed = True  # The HELD acknowledgement cannot be delivered.
    endpoint, worker_end = CustodySocket(40), CustodySocket(41)
    leases = lease_file_descriptors(project_tmp, 1)
    flags = 0
    frame = deposit_frame(1)
    if case == "json":
        frame = b"not json\n"
    elif case == "count":
        frame = deposit_frame(2)
    elif case == "zero":
        frame = deposit_frame(0)
    elif case == "truncated":
        monkeypatch.setattr(ownership.socket, "MSG_CTRUNC", 8, raising=False)
        flags = 8
    elif case == "pipe":
        read_end, write_end = os.pipe()
        os.close(write_end)
        os.close(leases[0])
        leases = [read_end]  # Not a regular lease file.
    elif case == "bound":
        monkeypatch.setattr(ownership, "MAX_INHERITED_DESCRIPTORS", 1)
    received = [os.open(os.devnull, os.O_RDONLY), *leases]
    monkeypatch.setattr(ownership, "_seqpacket_pair", lambda: (endpoint, worker_end))
    monkeypatch.setattr(ownership, "_recv_fds", lambda _s: (frame, list(received), flags))

    def adopt(descriptor: int) -> CustodySocket:
        if case == "adopt":
            raise ValueError("test-owned non-SEQPACKET session")
        os.close(descriptor)
        return session

    monkeypatch.setattr(ownership, "_adopt_session", adopt)
    root = ownership._LeaseCustody(offer=True)
    root.worker_endpoint()
    if case == "bound":
        root.orphaned = [-1]  # One lease is already held: the bound is reached.
    assert root.service([endpoint]) is True
    root.orphaned = []
    assert root.held == {}
    # Every received descriptor, the session included, is closed by the refusal.
    assert not any(is_open(value) for value in received)
    assert root.endpoint is endpoint  # A refusal never stops custody for later depositors.


@pytest.mark.parametrize("failure", [None, OSError("test-owned endpoint failure")])
def test_custody_endpoint_eof_stops_accepting_but_keeps_held_deposits_mock(
    project_tmp, monkeypatch, failure
) -> None:
    session = CustodySocket(42)
    root, endpoint, received = root_with_deposit(monkeypatch, project_tmp, session)

    def receive(_sock):
        if failure is not None:
            raise failure
        return b"", [], 0

    monkeypatch.setattr(ownership, "_recv_fds", receive)
    assert root.service([endpoint]) is True
    assert root.endpoint is None and endpoint.closed and root.held_count() == 2
    assert all(is_open(value) for value in received[1:])
    root.release_after_echild(0.29)
    assert not any(is_open(value) for value in received[1:])


def test_depositor_sends_its_leases_with_a_session_and_waits_for_held_mock(monkeypatch) -> None:
    upward = CustodySocket(30)
    local = CustodySocket(31, [ownership.HELD_FRAME, ownership.RELEASED_FRAME])
    remote = CustodySocket(32)
    sent: list[tuple[object, bytes, tuple[int, ...]]] = []
    monkeypatch.setattr(ownership, "_seqpacket_pair", lambda: (local, remote))
    monkeypatch.setattr(
        ownership, "_send_fds", lambda sock, data, fds: sent.append((sock, data, tuple(fds)))
    )
    custody = ownership._LeaseCustody(upward=upward, leases=(7, 9))
    custody.deposit(0.29)
    assert sent == [(upward, deposit_frame(2), (32, 7, 9))]
    assert remote.closed and custody.session is local
    assert local.timeouts == [pytest.approx(0.29, abs=0.01)]  # What remains of one deadline.
    assert custody.withdraw(0.31) is True
    assert local.sent == [ownership.WITHDRAW_FRAME] and local.closed and custody.session is None
    assert custody.withdraw(0.31) is True  # Nothing left to withdraw.


@pytest.mark.parametrize(
    "failure", ["send", "eof", "wrong_reply", "timeout"], ids=lambda value: value
)
def test_depositor_refuses_to_launch_without_a_held_acknowledgement_mock(
    monkeypatch, failure
) -> None:
    replies: list[bytes | BaseException] = {
        "send": [ownership.HELD_FRAME],
        "eof": [b""],
        "wrong_reply": [b'{"kind":"released"}\n'],
        "timeout": [TimeoutError("test-owned silent root")],
    }[failure]
    local, remote = CustodySocket(31, replies), CustodySocket(32)
    monkeypatch.setattr(ownership, "_seqpacket_pair", lambda: (local, remote))

    def send_fds(*_a):
        if failure == "send":
            raise OSError("test-owned SCM_RIGHTS failure")

    monkeypatch.setattr(ownership, "_send_fds", send_fds)
    custody = ownership._LeaseCustody(upward=CustodySocket(30), leases=(7,))
    with pytest.raises(ownership.LinuxSetupError) as error:
        custody.deposit(0.29)
    assert error.value.reason == "lease_custody_failed"
    assert error.value.reason in ownership.PRELAUNCH_REASONS
    assert local.closed and remote.closed and custody.session is None


def test_depositor_without_root_or_leases_deposits_nothing_mock(monkeypatch) -> None:
    monkeypatch.setattr(
        ownership, "_seqpacket_pair", lambda: pytest.fail("custody socket without a deposit")
    )
    ownership._LeaseCustody(leases=(7,)).deposit(0.29)
    ownership._LeaseCustody(upward=CustodySocket(30)).deposit(0.29)


@pytest.mark.parametrize("reply", [b"", OSError("test-owned reset")])
def test_unacknowledged_withdrawal_keeps_the_root_copy_and_still_releases_locally_mock(
    project_tmp, monkeypatch, reply
) -> None:
    held = lease_file_descriptors(project_tmp, 1)
    session = CustodySocket(31, [reply])
    custody = ownership._LeaseCustody(upward=CustodySocket(30), leases=(7,))
    custody.session = session  # type: ignore[assignment]
    custody.orphaned = list(held)
    assert custody.withdraw(0.29) is False
    custody.session = CustodySocket(33, [reply])  # type: ignore[assignment]
    custody.release_after_echild(0.29)  # Over-extends the root's exclusion; never shortens it.
    assert not any(is_open(value) for value in held) and custody.session is None


class RecordingCustody:
    """Custody double that records its calls into the supervisor event stream."""

    def __init__(self, events, *, endpoint=None, upward=None, sockets=(), deposit_error=None):
        self.events = events
        self.endpoint = endpoint
        self.upward = upward
        self._sockets = list(sockets)
        self.deposit_error = deposit_error

    def deposit(self, seconds):
        self.events.append(("deposit", seconds))
        if self.deposit_error is not None:
            raise self.deposit_error

    def worker_endpoint(self):
        self.events.append("offer")
        if isinstance(self.endpoint, BaseException):
            raise self.endpoint
        return self.endpoint

    def sockets(self):
        return list(self._sockets)

    def service(self, readable):
        self.events.append(("service", tuple(readable)))
        return any(item is socket_ for item in readable for socket_ in self._sockets)

    def pause(self, seconds):
        self.events.append(("pause", seconds))

    def release_after_echild(self, seconds):
        self.events.append(("release", seconds))


def supervise_with_custody(monkeypatch, custody, *, selects=None, reaps=None, cleanup=None):
    """``selects`` scripts only the supervision loop's watched-set waits.

    A select on the control socket alone (the two pre-launch EOF probes and the
    caller-only rest of a custody tick) finds nothing readable.
    """

    events = custody.events
    control = SimpleNamespace(
        set_inheritable=lambda _v: None,
        recv=lambda *_a: pytest.fail("custody traffic was read as a caller command"),
    )
    selects = iter(selects or [])
    reaps = iter(reaps or [(True, 0)])
    popen_kwargs: dict[str, object] = {}

    def popen(_argv, **kwargs):
        events.append("popen")
        popen_kwargs.update(kwargs)
        return SimpleNamespace(pid=101, returncode=None)

    def select_(watched, *_a):
        if len(watched) == 1 and watched[0] is control:
            events.append("caller_probe")
            return ([], [], [])
        return next(selects)

    monkeypatch.setattr(ownership, "establish_linux_subreaper", lambda: None)
    monkeypatch.setattr(ownership.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(ownership.select, "select", select_)
    monkeypatch.setattr(ownership.subprocess, "Popen", popen)
    monkeypatch.setattr(ownership, "_detach_worker_pipes", lambda: None)
    monkeypatch.setattr(ownership, "_reap", lambda *_a: next(reaps))

    def default_cleanup(*args):
        events.append(("cleanup", args[-1] is custody))
        return 0

    monkeypatch.setattr(ownership, "_cleanup", cleanup or default_cleanup)
    monkeypatch.setattr(ownership, "_send", lambda _c, payload: events.append(payload))
    code = ownership._supervise(control, [sys.executable], 0.17, 0.29, custody)
    return code, popen_kwargs


def test_nested_guardian_deposits_before_compute_and_withdraws_only_after_echild_mock(
    monkeypatch,
) -> None:
    events: list[object] = []
    custody = RecordingCustody(events)
    code, popen_kwargs = supervise_with_custody(monkeypatch, custody)
    assert code == 0
    assert popen_kwargs == {"close_fds": True, "start_new_session": True}
    assert events == [
        "caller_probe",
        ("deposit", 0.29),
        "offer",
        "caller_probe",  # A5-N3: rechecked after custody setup, before compute exists.
        "popen",
        {"kind": "ready"},
        ("cleanup", True),
        ("release", 0.29),
        {"kind": "done", "reaped": True, "code": 0},
    ]


def test_custody_root_offers_its_deposit_endpoint_only_to_the_worker_tree_mock(
    monkeypatch,
) -> None:
    events: list[object] = []
    offered = CustodySocket(41)
    code, popen_kwargs = supervise_with_custody(
        monkeypatch, RecordingCustody(events, endpoint=offered)
    )
    assert code == 0 and popen_kwargs["pass_fds"] == (41,)
    assert popen_kwargs["close_fds"] is True and popen_kwargs["start_new_session"] is True
    environment = popen_kwargs["env"]
    assert isinstance(environment, dict) and environment[ownership.LEASE_DEPOSIT_ENV] == "41"
    assert offered.closed  # The root keeps only its receiving end.


def test_pass_through_guardian_hands_its_upward_endpoint_on_unclosed_mock(monkeypatch) -> None:
    events: list[object] = []
    upward = CustodySocket(30)
    code, popen_kwargs = supervise_with_custody(
        monkeypatch, RecordingCustody(events, endpoint=upward, upward=upward)
    )
    assert code == 0 and popen_kwargs["pass_fds"] == (30,) and not upward.closed


@pytest.mark.parametrize(
    "custody_failure",
    ["deposit", "offer"],
)
def test_custody_failure_refuses_before_any_worker_exists_mock(
    monkeypatch, custody_failure
) -> None:
    events: list[object] = []
    if custody_failure == "deposit":
        custody = RecordingCustody(
            events, deposit_error=ownership.LinuxSetupError("lease_custody_failed")
        )
    else:
        custody = RecordingCustody(events, endpoint=OSError("test-owned socketpair failure"))
    with pytest.raises(ownership.LinuxSetupError) as error:
        supervise_with_custody(monkeypatch, custody)
    assert error.value.reason == "lease_custody_failed" and "popen" not in events


def test_supervisor_services_custody_traffic_without_reading_it_as_a_command_mock(
    monkeypatch,
) -> None:
    events: list[object] = []
    deposit_socket = CustodySocket(40)
    custody = RecordingCustody(events, sockets=[deposit_socket])
    code, _ = supervise_with_custody(
        monkeypatch,
        custody,
        selects=[([deposit_socket], [], [])],
        reaps=[(False, None), (True, 0)],
    )
    assert code == 0
    serviced = events.index(("service", (deposit_socket,)))
    assert events[serviced + 1] == "caller_probe"  # The rest of the tick waits for the caller.


def test_cleanup_failure_keeps_custody_until_retained_ownership_reaches_echild_mock(
    monkeypatch,
) -> None:
    events: list[object] = []
    custody = RecordingCustody(events)

    def failing_cleanup(*_a):
        events.append("cleanup_failed")
        raise ProcessOwnershipError("test-owned cleanup deadline")

    def retain(*args, **kwargs):
        events.append(("retain", args[-1] is custody or kwargs.get("custody") is custody))
        return 0

    monkeypatch.setattr(ownership, "_retain_ownership", retain)
    code, _ = supervise_with_custody(monkeypatch, custody, cleanup=failing_cleanup)
    assert code == 1  # A4-N3: the retained, eventually empty tree is still a failure.
    assert events.index(("retain", True)) < events.index(("release", 0.29))
    assert events[-1] == {"kind": "done", "reaped": True, "code": 0}


def test_retained_ownership_answers_custody_while_it_waits_for_echild_mock(monkeypatch) -> None:
    events: list[object] = []
    custody = RecordingCustody(events, sockets=[CustodySocket(40)])
    stages = iter([(False, 0), (False, 0), (True, 0)])
    monkeypatch.setattr(ownership, "_reap", lambda *_a: next(stages))
    monkeypatch.setattr(ownership, "_signal_direct", lambda *_a: None)
    monkeypatch.setattr(
        ownership,
        "time",
        ModuleView(ownership.time, sleep=lambda _s: pytest.fail("custody not serviced")),
    )
    assert ownership._retain_ownership(101, 0, {101}, custody=custody) == 0
    assert events == [("pause", ownership.REAPER_POLL_SECONDS)] * 2


def test_pause_sleeps_without_custody_sockets_and_services_them_otherwise_mock(
    monkeypatch,
) -> None:
    slept: list[float] = []
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, sleep=slept.append))
    events: list[object] = []
    ownership._pause(0.01, None)
    ownership._pause(0.02, RecordingCustody(events))
    ownership._pause(0.03, RecordingCustody(events, sockets=[CustodySocket(40)]))
    assert slept == [0.01, 0.02] and events == [("pause", 0.03)]


def test_custody_pause_services_readable_sockets_and_survives_select_errors_mock(
    project_tmp, monkeypatch
) -> None:
    session = CustodySocket(42, [ownership.WITHDRAW_FRAME])
    root, _endpoint, received = root_with_deposit(monkeypatch, project_tmp, session)
    monkeypatch.setattr(ownership.select, "select", lambda *_a: ([session], [], []))
    root.pause(0.01)
    assert root.held_count() == 0 and not any(is_open(value) for value in received[1:])
    slept: list[float] = []
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, sleep=slept.append))
    monkeypatch.setattr(
        ownership.select, "select", lambda *_a: (_ for _ in ()).throw(OSError("test-owned"))
    )
    root.pause(0.02)  # Never raises inside cleanup; it degrades to a bounded sleep.
    assert slept == [pytest.approx(0.02, abs=0.005)]
    root.release_after_echild(0.29)


def test_report_error_says_whether_the_refusal_was_delivered_mock(monkeypatch) -> None:
    monkeypatch.setattr(ownership, "_send", lambda *_a: None)
    assert ownership._report_error(SimpleNamespace(), RuntimeError("x")) is True
    monkeypatch.setattr(
        ownership, "_send", lambda *_a: (_ for _ in ()).throw(BrokenPipeError("test-owned"))
    )
    assert ownership._report_error(SimpleNamespace(), RuntimeError("x")) is False


@pytest.mark.parametrize("cleanup_fails", [False, True])
def test_undelivered_supervision_failure_still_exits_non_zero_after_reaping_mock(
    monkeypatch, cleanup_fails
) -> None:
    events: list[object] = []
    control = SimpleNamespace(set_inheritable=lambda _v: None, recv=lambda *_a: b"not json\n")
    selects = iter([([], [], []), ([control], [], [])])
    monkeypatch.setattr(ownership, "establish_linux_subreaper", lambda: None)
    monkeypatch.setattr(ownership.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(ownership.select, "select", lambda *_a: next(selects))
    monkeypatch.setattr(
        ownership.subprocess, "Popen", lambda *_a, **_kw: SimpleNamespace(pid=101, returncode=None)
    )
    monkeypatch.setattr(ownership, "_detach_worker_pipes", lambda: None)
    monkeypatch.setattr(ownership, "_reap", lambda *_a: (False, None))

    def cleanup(*_a):
        events.append("cleanup")
        if cleanup_fails:
            raise ProcessOwnershipError("test-owned cleanup failure")
        return 0

    def send(_control, payload):
        if payload["kind"] == "error":
            raise BrokenPipeError("test-owned caller gone")  # The refusal never arrives.
        events.append(payload)

    monkeypatch.setattr(ownership, "_cleanup", cleanup)
    monkeypatch.setattr(ownership, "_retain_ownership", lambda *_a, **_kw: 0)
    monkeypatch.setattr(ownership, "_send", send)
    # The supervision error (a malformed command) is never delivered, yet the guardian's
    # own exit status records it after the tree has been reaped.
    assert ownership._supervise(control, [sys.executable], 0.17, 0.29) == 1
    assert "cleanup" in events and all(event != {"kind": "error"} for event in events)


def run_guardian_main(monkeypatch, failure, *, deliver=True, **arguments):
    sent: list[object] = []
    control = SimpleNamespace(
        set_inheritable=lambda _v: None, settimeout=lambda _v: None, close=lambda: None
    )
    namespace = SimpleNamespace(
        control_fd=12,
        shutdown_seconds=0.17,
        kill_seconds=0.29,
        argv=json.dumps([sys.executable]),
        lease_fds="[]",
        deposit_fd=None,
        lease_custody=False,
    )
    for key, value in arguments.items():
        setattr(namespace, key, value)
    monkeypatch.setattr(ownership.socket, "socket", lambda **_kw: control)
    monkeypatch.setattr(ownership.argparse.ArgumentParser, "parse_args", lambda _self: namespace)

    def send(_control, payload):
        if payload["kind"] == "error" and not deliver:
            raise BrokenPipeError("test-owned caller gone")
        sent.append(payload)

    supervised: list[object] = []

    def supervise(*args):
        supervised.append(args[-1])
        if failure is not None:
            raise failure
        return 0

    monkeypatch.setattr(ownership, "_send", send)
    monkeypatch.setattr(ownership, "_retain_ownership", lambda *_a, **_kw: 0)
    monkeypatch.setattr(ownership, "_supervise", supervise)
    # Argument checks must refuse before any descriptor is probed as an endpoint.
    monkeypatch.setattr(
        ownership,
        "_require_seqpacket_endpoint",
        lambda _descriptor: pytest.fail("endpoint probed before argument checks"),
    )
    return ownership.main(), sent, supervised


def test_guardian_main_exits_non_zero_when_a_prelaunch_refusal_is_undelivered_mock(
    monkeypatch,
) -> None:
    refusal = ownership.LinuxSetupError("prctl_unavailable")
    code, sent, _ = run_guardian_main(monkeypatch, refusal)
    assert code == 0 and [payload["kind"] for payload in sent] == ["error", "done"]
    code, sent, _ = run_guardian_main(monkeypatch, refusal, deliver=False)
    assert code == 1 and sent == []  # No clean terminal proof without the refusal.
    code, sent, _ = run_guardian_main(monkeypatch, RuntimeError("post-launch"))
    assert code == 1 and [payload["kind"] for payload in sent] == ["error"]


@pytest.mark.parametrize(
    "arguments",
    [
        {"lease_fds": "[1]"},
        {"lease_fds": "[3,3]"},
        {"lease_fds": '"7"'},
        {"lease_fds": "7"},
        {"lease_fds": "[12]"},
        {"lease_fds": "[7]", "deposit_fd": 2},
        {"lease_fds": "[7]", "deposit_fd": 7},
        {"lease_fds": "[7]", "deposit_fd": 12},
    ],
)
def test_guardian_main_refuses_invalid_custody_arguments_before_supervision_mock(
    monkeypatch, arguments
) -> None:
    code, sent, supervised = run_guardian_main(monkeypatch, None, **arguments)
    assert supervised == [] and code == 0
    assert sent[0] == {"kind": "error", "reaped": False, "reason": "lease_custody_failed"}
    assert sent[-1] == {"kind": "done", "reaped": True, "code": 0}


def test_guardian_main_builds_custody_and_drops_the_inherited_endpoint_name_mock(
    monkeypatch,
) -> None:
    monkeypatch.setenv(ownership.LEASE_DEPOSIT_ENV, "41")
    code, _sent, supervised = run_guardian_main(
        monkeypatch, None, lease_fds="[7, 9]", lease_custody=True
    )
    custody = supervised[0]
    assert code == 0 and isinstance(custody, ownership._LeaseCustody)
    assert custody.leases == (7, 9) and custody.offer and custody.upward is None
    assert ownership.LEASE_DEPOSIT_ENV not in os.environ


def test_custody_arguments_adopt_a_validated_upward_endpoint_mock(monkeypatch) -> None:
    checked: list[int] = []
    monkeypatch.setattr(ownership, "_require_seqpacket_endpoint", checked.append)
    monkeypatch.setattr(ownership.socket, "socket", lambda **kw: CustodySocket(kw["fileno"]))
    custody = ownership._custody_from_arguments("[7, 9]", 30, True, 12)
    assert checked == [30] and custody.upward is not None and custody.upward.fileno() == 30
    assert custody.leases == (7, 9) and custody.offer
    assert custody.worker_endpoint() is custody.upward  # A deeper chain reaches the root.

    def not_seqpacket(_descriptor: int) -> None:
        raise OSError("test-owned stream socket")

    monkeypatch.setattr(ownership, "_require_seqpacket_endpoint", not_seqpacket)
    with pytest.raises(OSError):
        ownership._custody_from_arguments("[7]", 30, False, 12)


@pytest.mark.parametrize(
    "frame,received",
    [
        (b"[]\n", 2),
        (b'{"kind":"deposit"}\n', 2),
        (b'{"kind":"deposit","leases":true}\n', 2),
        (b'{"kind":"deposit","leases":1.0}\n', 2),
        (b'{"kind":"deposit","leases":1,"x":1}\n', 2),
        (b'{"kind":"held","leases":1}\n', 2),
        (b'{"kind":"deposit","leases":101}\n', 102),
        (b'{"kind":"deposit","leases":1}\n', 1),
        (b'{"kind":"deposit","leases":1}', 2),
        # Attempt 6: exact wire bytes only, so no decoder ever sees depositor input.
        (b'{"kind":"deposit","leases":1}\n{"kind":"deposit","leases":1}\n', 2),
        (b'{"leases":1,"kind":"deposit"}\n', 2),
        (b'{"kind": "deposit", "leases": 1}\n', 2),
        (b'{"kind":"deposit","leases":01}\n', 2),
        pytest.param(b"[" * 20_000 + b"0" + b"]" * 20_000 + b"\n", 2, id="deep_nesting"),
    ],
)
def test_deposit_frames_are_strictly_validated_mock(frame, received) -> None:
    with pytest.raises(ValueError):
        ownership._deposit_count(frame, 0, received)


def test_poll_takes_its_lock_within_the_configured_kill_bound_mock() -> None:
    bounds: list[float] = []
    process = ownership.LinuxOwnedProcess(exited_guardian(), SimpleNamespace(), 0.17, 0.29)
    process._lock = SimpleNamespace(
        acquire=lambda *, timeout: bounds.append(timeout) or False,
        release=lambda: pytest.fail("released a lock that was never taken"),
    )
    with pytest.raises(ProcessOwnershipError, match="lock exceeded"):
        process.poll()
    assert bounds == [pytest.approx(0.29, abs=0.01)]  # The configured kill bound.


def test_any_classification_exception_latches_the_owner_permanently_mock(monkeypatch) -> None:
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.017, 0.029)

    def defective(_ids: object) -> bool:
        raise RuntimeError("test-owned parser defect")

    monkeypatch.setattr(ownership, "_valid_ids", defective)
    try:
        child.sendall(b'{"kind":"ids","ids":[101]}\n' + DONE_FRAME)
        with pytest.raises(ProcessOwnershipError, match="malformed"):
            process.process_ids()
        for method in ("poll", "wait", "stop", "process_ids", "terminate", "kill"):
            with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
                call_proof_method(process, method)
        assert not process.cleanup_verified
        with pytest.raises(ProcessOwnershipError):
            process.close()
    finally:
        parent.close()
        child.close()


@pytest.mark.parametrize("reason", [[], {}, 7, None, "not-a-reason"])
def test_setup_error_accepts_any_reason_type_without_raising_mock(reason) -> None:
    assert ownership.LinuxSetupError(reason).reason == "guardian_error"


def spawn_capturing_command(monkeypatch, **options) -> dict[str, object]:
    captured: dict[str, object] = {}
    parent = SimpleNamespace(close=lambda: None, fileno=lambda: 12)
    child = SimpleNamespace(close=lambda: None, fileno=lambda: 13)
    monkeypatch.setattr(ownership.socket, "socketpair", lambda *_a: (parent, child))

    def popen(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        raise OSError("test-owned guardian exec failure")

    monkeypatch.setattr(ownership.subprocess, "Popen", popen)
    with pytest.raises(ownership.LinuxLaunchError) as failure:
        ownership.LinuxOwnedProcess.spawn(
            argv=[sys.executable],
            cwd=Path.cwd(),
            stdin=-3,
            stdout=-3,
            stderr=-3,
            startup_timeout_seconds=0.3,
            shutdown_seconds=0.17,
            kill_seconds=0.29,
            **{"env": {}, **options},
        )
    assert failure.value.owner is None
    return captured


def test_spawn_passes_the_inherited_deposit_endpoint_and_custody_flag_mock(monkeypatch) -> None:
    first, second = os.pipe()
    checked: list[int] = []
    monkeypatch.setattr(ownership, "_require_seqpacket_endpoint", checked.append)
    try:
        monkeypatch.setenv(ownership.LEASE_DEPOSIT_ENV, "41")
        captured = spawn_capturing_command(
            monkeypatch,
            inherit_fds=(first,),
            lease_custody=True,
            env={ownership.LEASE_DEPOSIT_ENV: "99", "KEEP": "1"},
        )
        command = captured["command"]
        assert isinstance(command, list) and checked == [41]
        assert command[command.index("--lease-fds") + 1] == json.dumps([first])
        assert command[command.index("--deposit-fd") + 1] == "41"
        assert "--lease-custody" in command
        assert captured["pass_fds"] == (13, first, 41)
        environment = captured["env"]
        assert isinstance(environment, dict) and environment["KEEP"] == "1"
        assert ownership.LEASE_DEPOSIT_ENV not in environment
        monkeypatch.delenv(ownership.LEASE_DEPOSIT_ENV)
        captured = spawn_capturing_command(monkeypatch)
        command = captured["command"]
        assert isinstance(command, list) and captured["pass_fds"] == (13,)
        assert not {"--lease-fds", "--deposit-fd", "--lease-custody"} & set(command)
    finally:
        os.close(first)
        os.close(second)


@pytest.mark.parametrize("value", ["", "x", "-5", "2", "1234567890", "٣٤", "duplicate"])
def test_spawn_refuses_an_invalid_deposit_endpoint_before_any_os_effect_mock(
    monkeypatch, value
) -> None:
    first, second = os.pipe()
    try:
        monkeypatch.setenv(
            ownership.LEASE_DEPOSIT_ENV, str(first) if value == "duplicate" else value
        )
        monkeypatch.setattr(
            ownership.socket, "socketpair", lambda *_a: pytest.fail("invalid endpoint reached")
        )
        with pytest.raises(ownership.LinuxLaunchError, match="deposit endpoint") as failure:
            ownership.LinuxOwnedProcess.spawn(
                argv=[sys.executable],
                cwd=Path.cwd(),
                env={},
                stdin=-3,
                stdout=-3,
                stderr=-3,
                startup_timeout_seconds=0.3,
                shutdown_seconds=0.17,
                kill_seconds=0.29,
                inherit_fds=(first,),
            )
        assert failure.value.owner is None
    finally:
        os.close(first)
        os.close(second)


def test_spawn_refuses_a_deposit_endpoint_that_is_not_seqpacket_mock(monkeypatch) -> None:
    def not_seqpacket(_descriptor: int) -> None:
        raise OSError("test-owned stream socket")

    monkeypatch.setenv(ownership.LEASE_DEPOSIT_ENV, "41")
    monkeypatch.setattr(ownership, "_require_seqpacket_endpoint", not_seqpacket)
    monkeypatch.setattr(
        ownership.socket, "socketpair", lambda *_a: pytest.fail("invalid endpoint reached")
    )
    with pytest.raises(ownership.LinuxLaunchError, match="deposit endpoint is invalid") as failure:
        ownership.LinuxOwnedProcess.spawn(
            argv=[sys.executable],
            cwd=Path.cwd(),
            env={},
            stdin=-3,
            stdout=-3,
            stderr=-3,
            startup_timeout_seconds=0.3,
            shutdown_seconds=0.17,
            kill_seconds=0.29,
        )
    assert failure.value.owner is None


CLOSED_STDIN_PROGRAM = r"""
import fcntl, os, pathlib, subprocess, sys
from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy
from image_correction.linux_process_ownership import LinuxLaunchError, LinuxOwnedProcess
os.close(0)  # The service started with a closed standard input.
lease = GpuLeaseManager(GpuLeasePolicy('dedicated', pathlib.Path(sys.argv[1]), None)).acquire([0])
descriptors = lease.inheritable_descriptors()
assert descriptors == (0,), descriptors
try:
    LinuxOwnedProcess.spawn(argv=[sys.executable, '-c', 'pass'], cwd=pathlib.Path.cwd(),
        env=dict(os.environ), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, startup_timeout_seconds=8., shutdown_seconds=.17,
        kill_seconds=2., inherit_fds=descriptors)
except LinuxLaunchError as error:
    assert error.owner is None and 'standard streams' in str(error), error
    print('refused')
else:
    raise SystemExit('a standard-stream lease reached a guardian')
"""


@pytest.mark.skipif(sys.platform != "linux", reason="Linux real-process CPU CI; locally not_run")
def test_linux_lease_opened_on_a_closed_standard_stream_is_refused(project_tmp: Path) -> None:
    source = Path(ownership.__file__).resolve().parents[1]
    environment = {**os.environ, "PYTHONPATH": str(source), "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run(
        [sys.executable, "-c", CLOSED_STDIN_PROGRAM, str(project_tmp / "leases")],
        cwd=project_tmp,
        env=environment,
        stdin=subprocess.DEVNULL,
        timeout=20,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert result.stdout.decode().strip() == "refused"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux real-process CPU CI; locally not_run")
def test_linux_custody_seams_hold_a_real_deposit_until_the_root_echild(project_tmp: Path) -> None:
    import threading

    from image_correction.gpu_lease import GpuLeaseConflictError, GpuLeaseManager, GpuLeasePolicy

    policy = GpuLeasePolicy("dedicated", project_tmp / "leases", None)
    lease = GpuLeaseManager(policy).acquire([0])
    nested_copies = [os.dup(value) for value in lease.inheritable_descriptors()]
    root = ownership._LeaseCustody(offer=True)
    offered = root.worker_endpoint()
    assert offered is not None
    depositor = ownership._LeaseCustody(upward=offered, leases=tuple(nested_copies))
    done = threading.Event()

    def serve() -> None:
        while not done.is_set():
            root.pause(0.01)

    server = threading.Thread(target=serve)
    server.start()
    try:
        depositor.deposit(2.0)  # Real SCM_RIGHTS transfer and HELD acknowledgement.
    finally:
        done.set()
        server.join(timeout=5)
    try:
        assert root.held_count() == 1
        for value in nested_copies:
            os.close(value)
        assert depositor.session is not None
        depositor.session.close()  # The nested guardian dies without withdrawing.
        lease.release()
        root.pause(0.5)
        assert len(root.orphaned) == 1
        with pytest.raises(GpuLeaseConflictError):
            GpuLeaseManager(policy).acquire([0])
    finally:
        root.release_after_echild(0.5)
        offered.close()
    GpuLeaseManager(policy).acquire([0]).release()


NESTED_LEASE_SERVICE = r"""
import json, os, pathlib, subprocess, sys, time
from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy
from image_correction.linux_process_ownership import LinuxOwnedProcess
lease = GpuLeaseManager(GpuLeasePolicy('dedicated', pathlib.Path(sys.argv[2]), None)).acquire([0])
sleeper = 'import time\nwhile True: time.sleep(1)'
inner = LinuxOwnedProcess.spawn(argv=[sys.executable, '-c', sleeper],
    cwd=pathlib.Path.cwd(), env=dict(os.environ), stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, startup_timeout_seconds=8.,
    shutdown_seconds=.17, kill_seconds=2., inherit_fds=lease.inheritable_descriptors())
workers = list(inner.process_ids())
lease.release()  # The service side releases; the inner guardian and the root still hold.
pathlib.Path(sys.argv[1]).write_text(json.dumps([inner.pid, *workers]))
while True:
    time.sleep(1)
"""


def _wait_exited(pid: int) -> None:
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        try:
            state = (
                (Path("/proc") / str(pid) / "stat")
                .read_text(encoding="utf-8")
                .rsplit(")", 1)[1]
                .split()[0]
            )
        except OSError:
            return
        if state in {"Z", "X"}:
            return
        time.sleep(0.01)
    pytest.fail("test-owned nested guardian did not exit after SIGKILL")


@pytest.mark.skipif(
    sys.platform != "linux", reason="Linux nested real-process CPU CI; locally not_run"
)
def test_linux_custody_root_keeps_exclusion_after_a_nested_guardian_is_killed(
    project_tmp: Path,
) -> None:
    from image_correction.gpu_lease import GpuLeaseConflictError, GpuLeaseManager, GpuLeasePolicy

    marker = project_tmp / "nested-lease.json"
    leases = project_tmp / "leases"
    policy = GpuLeasePolicy("dedicated", leases, None)
    root = ownership.LinuxOwnedProcess.spawn(
        argv=[sys.executable, "-c", NESTED_LEASE_SERVICE, str(marker), str(leases)],
        cwd=project_tmp,
        env=dict(os.environ),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        startup_timeout_seconds=8.0,
        shutdown_seconds=0.17,
        kill_seconds=3.0,
        lease_custody=True,
    )
    try:
        inner_guardian, *workers = _wait_marker(marker)
        assert workers
        os.kill(inner_guardian, signal.SIGKILL)  # The nested cleanup owner dies first.
        _wait_exited(inner_guardian)
        # Its compute tree is orphaned to the root guardian and still running, while the
        # service and the inner guardian no longer hold any lease descriptor.
        assert all((Path("/proc") / str(pid)).exists() for pid in workers)
        with pytest.raises(GpuLeaseConflictError):
            GpuLeaseManager(policy).acquire([0])
    finally:
        root.stop()
    assert root.cleanup_verified
    assert all(not (Path("/proc") / str(pid)).exists() for pid in workers)
    GpuLeaseManager(policy).acquire([0]).release()  # Free only after the root's ECHILD.


NESTED_RESTART_SERVICE = r"""
import os, pathlib, subprocess, sys
from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy
from image_correction.linux_process_ownership import LinuxOwnedProcess
manager = GpuLeaseManager(GpuLeasePolicy('dedicated', pathlib.Path(sys.argv[2]), None))
for generation in range(2):
    # A dedicated lease conflicts at once if the root kept a withdrawn deposit.
    lease = manager.acquire([0])
    inner = LinuxOwnedProcess.spawn(argv=[sys.executable, '-c', 'pass'], cwd=pathlib.Path.cwd(),
        env=dict(os.environ), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, startup_timeout_seconds=8., shutdown_seconds=.17,
        kill_seconds=2., inherit_fds=lease.inheritable_descriptors())
    inner.stop()
    assert inner.cleanup_verified
    lease.release()
pathlib.Path(sys.argv[1]).write_text('[2]')
import time
while True:
    time.sleep(1)
"""


@pytest.mark.skipif(
    sys.platform != "linux", reason="Linux nested real-process CPU CI; locally not_run"
)
def test_linux_custody_withdrawal_lets_the_service_restart_its_next_generation(
    project_tmp: Path,
) -> None:
    from image_correction.gpu_lease import GpuLeaseManager, GpuLeasePolicy

    marker = project_tmp / "restarted.json"
    leases = project_tmp / "leases"
    root = ownership.LinuxOwnedProcess.spawn(
        argv=[sys.executable, "-c", NESTED_RESTART_SERVICE, str(marker), str(leases)],
        cwd=project_tmp,
        env=dict(os.environ),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        startup_timeout_seconds=8.0,
        shutdown_seconds=0.17,
        kill_seconds=3.0,
        lease_custody=True,
    )
    try:
        # Two verified generations: each inner guardian withdrew after its own ECHILD.
        assert _wait_marker(marker) == [2]
    finally:
        root.stop()
    assert root.cleanup_verified
    GpuLeaseManager(GpuLeasePolicy("dedicated", leases, None)).acquire([0]).release()


@pytest.mark.parametrize("kind", [b"[]", b"{}", b"7", b"null", b'["done"]'])
def test_non_string_kind_is_diagnosed_and_latched_before_a_queued_done_mock(kind) -> None:
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.017, 0.029)
    try:
        child.sendall(b'{"kind":' + kind + b"}\n" + DONE_FRAME)
        with pytest.raises(ProcessOwnershipError, match="kind is malformed"):
            process.wait()
        for method in ("poll", "wait", "stop"):
            with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
                call_proof_method(process, method)
        assert not process.cleanup_verified
    finally:
        parent.close()
        child.close()


@pytest.mark.parametrize(
    "refusal",
    [
        b'{"kind":"error","reaped":true,"reason":"prctl_unavailable"}\n',
        b'{"kind":"error","reaped":0,"reason":"prctl_unavailable"}\n',
        b'{"kind":"error","reaped":false,"reason":"prctl_unavailable","x":1}\n',
        b'{"kind":"error","reason":"prctl_unavailable"}\n',
    ],
)
def test_prelaunch_refusal_with_a_wrong_or_extra_field_never_certifies_mock(refusal) -> None:
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.017, 0.029)
    try:
        child.sendall(refusal + DONE_FRAME)  # No EOF: only the frame check can latch.
        for _ in range(2):
            with pytest.raises(ProcessOwnershipError):
                process.wait()
        assert not process.cleanup_verified
    finally:
        parent.close()
        child.close()


def test_exact_prelaunch_refusal_followed_by_done_is_a_verified_empty_tree_mock() -> None:
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.017, 0.029)
    try:
        child.sendall(
            b'{"kind":"error","reaped":false,"reason":"prctl_unavailable"}\n' + DONE_FRAME
        )
        assert process.wait() == 0 and process.cleanup_verified
    finally:
        parent.close()
        child.close()


# Attempt 6 (tier 3): GPT-6.1 Sol's Attempt 5 review findings A5-N1 to A5-N5. Each
# reviewer reproduction is ported here as a tracked regression test.

# 40 KB, below the frame byte cap; json.loads would raise RecursionError on it.
DEEP_FRAME = b'{"kind":' + b"[" * 20_000 + b"0" + b"]" * 20_000 + b"}\n"
DEEP_DEPOSIT = b"[" * 20_000 + b"0" + b"]" * 20_000 + b"\n"


@pytest.mark.parametrize("method", PROOF_METHODS)
def test_deep_frame_before_a_queued_done_latches_with_the_peer_open_mock(method) -> None:
    # A5-N1: the peer stays open, so only the frame check can refuse; the queued done
    # must never certify afterwards, however often the owner is asked.
    assert len(DEEP_FRAME) < ownership.MAX_CONTROL_BYTES
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.017, 0.029)
    try:
        child.sendall(DEEP_FRAME + DONE_FRAME)
        with pytest.raises(ProcessOwnershipError, match="malformed"):
            call_proof_method(process, method)
        for later in PROOF_METHODS:
            for _ in range(2):
                with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
                    call_proof_method(process, later)
        assert not process.cleanup_verified and process.returncode is None
        with pytest.raises(ProcessOwnershipError, match="before verified"):
            process.close()
    finally:
        parent.close()
        child.close()


@pytest.mark.parametrize(
    "failure",
    [RecursionError("test-owned deep input"), MemoryError(), RuntimeError("test-owned")],
    ids=["recursion", "memory", "runtime"],
)
def test_any_decoder_failure_latches_the_owner_permanently_mock(monkeypatch, failure) -> None:
    real_decoder = ownership._decode_frame
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.017, 0.029)

    def failing_decoder(_raw: object) -> object:
        raise failure

    monkeypatch.setattr(ownership, "_decode_frame", failing_decoder)
    try:
        child.sendall(READY_FRAME + DONE_FRAME)
        with pytest.raises(ProcessOwnershipError, match="malformed"):
            process.wait()
        monkeypatch.setattr(ownership, "_decode_frame", real_decoder)
        for method in ("poll", "wait", "stop"):
            with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
                call_proof_method(process, method)
        assert not process.cleanup_verified
    finally:
        parent.close()
        child.close()


def test_frame_nesting_is_refused_before_the_decoder_runs_mock(monkeypatch) -> None:
    real_loads = json.loads
    decoded: list[object] = []

    def loads(data, *args, **kwargs):
        decoded.append(data)
        return real_loads(data, *args, **kwargs)

    monkeypatch.setattr(ownership.json, "loads", loads)
    refused_frames = (
        DEEP_FRAME,
        DEEP_DEPOSIT,
        b'{"a":{"b":[1]}}\n',
        b"[[[]]]",
        '{"a":[[1]]}',
        b'["\\\\", [[0]]]',  # An escaped backslash ends its escape; nesting still counts.
        b'["x", [[0]]]',  # A closed string ends; later brackets still count.
    )
    for refused in refused_frames:
        with pytest.raises(ValueError, match="nesting"):
            ownership._decode_frame(refused)
    assert decoded == []  # Over-nested input never reaches the recursive decoder.
    accepted = [
        (b'{"kind":"ids","ids":[101,102]}\n', {"kind": "ids", "ids": [101, 102]}),
        # Sibling containers close before the next opens: the depth stays within bound.
        (b'[[0], [1], {"a": 2}]', [[0], [1], {"a": 2}]),
        # Brackets inside strings, including after an escaped quote, are not nesting.
        (b'["a[{[{", "]}\\"[[[", "x"]', ["a[{[{", ']}"[[[', "x"]),
        ('["python", "-c", "x = [[[1]]]"]', ["python", "-c", "x = [[[1]]]"]),
        (b'{"kind":"stop"}\n', {"kind": "stop"}),
    ]
    for raw, expected in accepted:
        assert ownership._decode_frame(raw) == expected
    assert len(decoded) == len(accepted)


def test_interrupt_while_classifying_latches_before_it_propagates_mock(monkeypatch) -> None:
    real_classify = ownership.LinuxOwnedProcess._classify
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.017, 0.029)

    def interrupted(self, payload):
        raise KeyboardInterrupt

    monkeypatch.setattr(ownership.LinuxOwnedProcess, "_classify", interrupted)
    try:
        child.sendall(READY_FRAME + DONE_FRAME)
        with pytest.raises(KeyboardInterrupt):
            process.poll()
        monkeypatch.setattr(ownership.LinuxOwnedProcess, "_classify", real_classify)
        with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
            process.wait()  # The consumed ready frame was never explained.
        assert not process.cleanup_verified
    finally:
        parent.close()
        child.close()


def test_a_protocol_error_from_classification_always_latches_mock(monkeypatch) -> None:
    real_classify = ownership.LinuxOwnedProcess._classify
    parent, child = socket.socketpair()
    process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.017, 0.029)

    def unlatched(self, payload):
        raise ProcessOwnershipError("test-owned unlatched protocol error")

    monkeypatch.setattr(ownership.LinuxOwnedProcess, "_classify", unlatched)
    try:
        child.sendall(READY_FRAME + DONE_FRAME)
        with pytest.raises(ProcessOwnershipError, match="unlatched protocol error"):
            process.poll()
        monkeypatch.setattr(ownership.LinuxOwnedProcess, "_classify", real_classify)
        with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
            process.wait()
    finally:
        parent.close()
        child.close()


def test_deep_handshake_frame_through_spawn_keeps_the_adapter_unhealthy_mock(
    project_root, monkeypatch
) -> None:
    # A5-N1 at the spawn-to-adapter boundary (reviewer probe
    # sol61-a5-parent-recursion-probe.py), with the guardian's end left open.
    from test_editor_process import FixtureProcess

    import image_correction.editor_process as module

    parent, child = socket.socketpair()
    # spawn closes its copy of the guardian end; this proxy keeps the real peer open.
    proxy = SimpleNamespace(fileno=child.fileno, close=lambda: None)
    monkeypatch.setattr(ownership.socket, "socketpair", lambda *_a: (parent, proxy))

    def popen(*_a, **_kw):
        child.sendall(DEEP_FRAME + DONE_FRAME)
        return exited_guardian()

    monkeypatch.setattr(ownership.subprocess, "Popen", popen)
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(module, "project_editor_environment", lambda _c: {})
    adapter = FixtureProcess(project_root)
    try:
        with pytest.raises(ownership.LinuxLaunchError) as failure:
            adapter._start()
        owner = failure.value.owner
        assert owner is adapter._process is not None and not failure.value.cleanup_verified
        assert owner._unverified_reason == "Linux ownership control frame is malformed"
        for _ in range(2):
            snapshot = adapter.snapshot()
            assert not snapshot.healthy and not snapshot.cleanup_verified
            assert snapshot.compute_child_alive  # Never reported dead without proof.
            with pytest.raises(module.LocalEditorError, match="unhealthy"):
                adapter._start()
            with pytest.raises(module.LocalEditorError, match="cleanup is unverified"):
                adapter.unload()
        for method in PROOF_METHODS:
            with pytest.raises(ProcessOwnershipError, match="permanently unverified"):
                call_proof_method(owner, method)
        with pytest.raises(module.LocalEditorError, match="cleanup is unverified"):
            adapter.close()
        assert adapter._process is owner and adapter._log is not None
    finally:
        if adapter._log is not None:
            adapter._log.close()
        parent.close()
        child.close()


def test_deep_guardian_command_is_refused_without_reaching_the_decoder_mock(monkeypatch) -> None:
    events: list[object] = []
    control = SimpleNamespace(set_inheritable=lambda _v: None, recv=lambda *_a: DEEP_FRAME)
    selects = iter([([], [], []), ([control], [], [])])
    monkeypatch.setattr(ownership, "establish_linux_subreaper", lambda: None)
    monkeypatch.setattr(ownership.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(ownership.select, "select", lambda *_a: next(selects))
    monkeypatch.setattr(
        ownership.subprocess, "Popen", lambda *_a, **_kw: SimpleNamespace(pid=101, returncode=None)
    )
    monkeypatch.setattr(ownership, "_detach_worker_pipes", lambda: None)
    monkeypatch.setattr(ownership, "_reap", lambda *_a: (False, None))
    monkeypatch.setattr(ownership, "_cleanup", lambda *_a: events.append("cleanup") or 0)
    monkeypatch.setattr(ownership, "_send", lambda _c, payload: events.append(payload))
    monkeypatch.setattr(
        ownership.json, "loads", lambda *_a, **_kw: pytest.fail("deep command was decoded")
    )
    assert ownership._supervise(control, [sys.executable], 0.17, 0.29) == 1
    assert {"kind": "error", "reaped": False, "reason": "guardian_error"} in events
    assert "cleanup" in events and events[-1] == {"kind": "done", "reaped": True, "code": 0}


@pytest.mark.parametrize("field", ["argv", "lease_fds"])
def test_guardian_main_refuses_deep_or_non_list_arguments_without_decoding_mock(
    monkeypatch, field
) -> None:
    real_loads = json.loads

    def loads(data, *args, **kwargs):
        if len(data) > 8:  # The only short inputs here are the default "[]" leases.
            pytest.fail("deep argument was decoded")
        return real_loads(data, *args, **kwargs)

    monkeypatch.setattr(ownership.json, "loads", loads)
    deep = "[" * 50 + "]" * 50
    code, sent, supervised = run_guardian_main(monkeypatch, None, **{field: deep})
    assert supervised == [] and sent[0]["kind"] == "error"
    expected = "lease_custody_failed" if field == "lease_fds" else "guardian_error"
    assert sent[0]["reason"] == expected and code == (0 if field == "lease_fds" else 1)
    monkeypatch.undo()
    if field == "argv":
        code, sent, supervised = run_guardian_main(monkeypatch, None, argv='"python"')
        assert supervised == [] and code == 1 and sent[0]["reason"] == "guardian_error"


def test_repeated_malformed_deposits_are_refused_without_leaks_or_dropped_custody_mock(
    project_tmp, monkeypatch
) -> None:
    # A5-N2 (reviewer probe deep_deposit_breaks_retention): the root keeps serving after
    # each refusal, every received descriptor is closed, and the held deposit stays held.
    session = CustodySocket(42)
    root, endpoint, held = root_with_deposit(monkeypatch, project_tmp, session, leases=1)
    frames = iter([DEEP_DEPOSIT, b"not json\n", DEEP_FRAME, deposit_frame(3)])
    batches: list[list[int]] = []

    def receive(_sock):
        batch = [os.open(os.devnull, os.O_RDONLY), *lease_file_descriptors(project_tmp, 1)]
        batches.append(batch)
        return next(frames), list(batch), 0

    monkeypatch.setattr(ownership, "_recv_fds", receive)
    for _ in range(4):
        assert root.service([endpoint]) is True  # Refused, never raised.
        assert not any(is_open(value) for value in batches[-1])  # Nothing received leaks.
    assert root.endpoint is endpoint and not endpoint.closed  # Still accepting deposits.
    assert root.held == {session: tuple(held[1:])} and all(is_open(v) for v in held[1:])
    root.release_after_echild(0.29)
    assert not any(is_open(value) for value in held[1:])


@pytest.mark.parametrize(
    "failure_point", ["recv", "count", "adopt", "lease_check", "held_send", "session"]
)
def test_custody_contains_an_exception_of_any_type_mock(
    project_tmp, monkeypatch, failure_point
) -> None:
    replies: list[bytes | BaseException] = []
    if failure_point == "session":
        replies = [RuntimeError("test-owned session defect")]
    session = CustodySocket(42, replies)
    root, endpoint, held = root_with_deposit(monkeypatch, project_tmp, session, leases=1)
    batch = [os.open(os.devnull, os.O_RDONLY), *lease_file_descriptors(project_tmp, 1)]
    fresh = CustodySocket(43)

    def defect(*_a):
        raise RecursionError("test-owned defect of an unlisted type")

    monkeypatch.setattr(ownership, "_recv_fds", lambda _s: (deposit_frame(1), list(batch), 0))
    monkeypatch.setattr(ownership, "_adopt_session", lambda fd: (os.close(fd), fresh)[1])
    if failure_point == "recv":
        monkeypatch.setattr(ownership, "_recv_fds", defect)
    elif failure_point == "count":
        monkeypatch.setattr(ownership, "_deposit_count", defect)
    elif failure_point == "adopt":
        monkeypatch.setattr(ownership, "_adopt_session", defect)
    elif failure_point == "lease_check":
        monkeypatch.setattr(ownership, "_is_lease_file", defect)
    elif failure_point == "held_send":
        fresh.closed = True  # The depositor's session fails as the root acknowledges.
    try:
        if failure_point == "session":
            assert root.service([session]) is True
            assert root.orphaned == list(held[1:]) and session.closed  # Kept, not released.
        else:
            assert root.service([endpoint]) is True
            if failure_point == "recv":
                assert root.endpoint is None and endpoint.closed  # Stops accepting only.
            else:
                assert root.endpoint is endpoint
                assert not any(is_open(value) for value in batch)  # The refusal closed all.
                assert fresh.closed is (failure_point in {"lease_check", "held_send"})
        # An unacknowledged deposit is never left held with descriptors already closed.
        assert fresh not in root.held
        assert root.held_count() == 1 and all(is_open(value) for value in held[1:])
    finally:
        root.release_after_echild(0.29)
        for value in batch:
            with contextlib.suppress(OSError):
                os.close(value)
    assert not any(is_open(value) for value in held[1:])


def test_malformed_custody_input_never_unwinds_main_before_echild_mock(
    project_tmp, monkeypatch
) -> None:
    # A5-N2 (reviewer probe sol61-a5-main-recursion-probe.py) through the production
    # main -> supervision -> cleanup -> retention path with explicit kernel doubles.
    clock = [0.0]
    events: list[object] = []
    phase = ["supervise"]
    reaps = {"supervise": 0, "retain": 0}
    control, endpoint, offered = CustodySocket(30), CustodySocket(31), CustodySocket(32)
    held_session = CustodySocket(42)
    held_lease = lease_file_descriptors(project_tmp, 1)
    malformed: list[list[int]] = []
    at_echild: dict[str, bool] = {}

    def receive(_sock):
        if not events.count("held"):
            events.append("held")
            return deposit_frame(1), [os.open(os.devnull, os.O_RDONLY), *held_lease], 0
        batch = [os.open(os.devnull, os.O_RDONLY), *lease_file_descriptors(project_tmp, 1)]
        malformed.append(batch)
        events.append("malformed")
        return DEEP_DEPOSIT, list(batch), 0

    def select_(watched, _w, _x, timeout):
        if len(watched) == 1 and watched[0] is control:
            clock[0] += timeout  # The caller stays quiet for the rest of the tick.
            return ([], [], [])
        return ([endpoint], [], [])  # The deposit endpoint is continuously readable.

    def reap(*_a):
        reaps[phase[0]] += 1
        if phase[0] == "retain" and reaps["retain"] > 3:
            events.append("ECHILD")
            at_echild["held_lease_open"] = is_open(held_lease[0])
            at_echild["malformed_closed"] = not any(
                is_open(value) for batch in malformed for value in batch
            )
            return True, 0
        return False, (0 if reaps["supervise"] > 3 else None)

    real_retain = ownership._retain_ownership

    def retain(*args, **kwargs):
        phase[0] = "retain"
        events.append("retain")
        return real_retain(*args, **kwargs)

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    namespace = SimpleNamespace(
        control_fd=30,
        shutdown_seconds=0.01,
        kill_seconds=0.01,
        argv=json.dumps([sys.executable]),
        lease_fds="[]",
        deposit_fd=None,
        lease_custody=True,
    )
    monkeypatch.setattr(ownership.argparse.ArgumentParser, "parse_args", lambda _self: namespace)
    monkeypatch.setattr(ownership.socket, "socket", lambda **_kw: control)
    monkeypatch.setattr(ownership, "_seqpacket_pair", lambda: (endpoint, offered))
    monkeypatch.setattr(ownership, "_recv_fds", receive)
    monkeypatch.setattr(ownership, "_adopt_session", lambda fd: (os.close(fd), held_session)[1])
    monkeypatch.setattr(ownership, "establish_linux_subreaper", lambda: None)
    monkeypatch.setattr(ownership.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(
        ownership.subprocess, "Popen", lambda *_a, **_kw: SimpleNamespace(pid=101, returncode=None)
    )
    monkeypatch.setattr(ownership, "_detach_worker_pipes", lambda: None)
    monkeypatch.setattr(ownership, "_reap", reap)
    monkeypatch.setattr(ownership, "_signal_direct", lambda *_a: events.append("SIGKILL"))
    monkeypatch.setattr(ownership, "_retain_ownership", retain)
    monkeypatch.setattr(ownership, "_send", lambda _c, payload: events.append(payload["kind"]))
    monkeypatch.setattr(ownership.select, "select", select_)
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, monotonic=lambda: clock[0]))
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, sleep=sleep))
    assert ownership.main() == 1  # Cleanup expired: a failure, recorded after ECHILD.
    assert events.count("malformed") >= 5  # Repeated in supervision, cleanup and retention.
    assert events.index("ready") < events.index("error") < events.index("retain")
    assert events.index("retain") < events.index("ECHILD") < events.index("done")
    assert at_echild == {"held_lease_open": True, "malformed_closed": True}
    assert not is_open(held_lease[0]) and held_session.closed  # Released after ECHILD only.
    assert endpoint.closed and offered.closed and control.closed


def test_pause_contains_a_failing_custody_and_still_keeps_its_quantum_mock(monkeypatch) -> None:
    clock = [0.0]
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock[0] += seconds

    class FailingCustody(RecordingCustody):
        def pause(self, seconds):
            clock[0] += 0.004
            raise RecursionError("test-owned custody defect")

    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, monotonic=lambda: clock[0]))
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, sleep=sleep))
    ownership._pause(0.01, FailingCustody([], sockets=[CustodySocket(40)]))
    assert slept == [pytest.approx(0.006)] and clock[0] == pytest.approx(0.01)


class AbandoningCustody(RecordingCustody):
    """Custody double whose deposit wait outlives the caller or receives SIGTERM."""

    def __init__(self, events, caller, handlers, abandon, endpoint=None):
        super().__init__(events, endpoint=endpoint)
        self.caller = caller
        self.handlers = handlers
        self.abandon = abandon

    def deposit(self, seconds):
        super().deposit(seconds)
        if self.abandon == "caller_eof":
            self.caller.shutdown(socket.SHUT_WR)  # The caller's startup deadline expired.
        else:
            self.handlers[ownership.signal.SIGTERM](ownership.signal.SIGTERM, None)


@pytest.mark.parametrize("abandon", ["caller_eof", "sigterm"])
def test_abandoned_startup_during_the_deposit_wait_never_launches_compute_mock(
    monkeypatch, abandon
) -> None:
    # A5-N3 (reviewer probe caller_eof_during_deposit) through main and the real
    # supervisor, plus the caller's own reading of the refusal.
    parent, child = socket.socketpair()
    events: list[object] = []
    handlers: dict[int, object] = {}
    offered = CustodySocket(41)
    custody = AbandoningCustody(events, parent, handlers, abandon, endpoint=offered)
    namespace = SimpleNamespace(
        control_fd=child.fileno(),
        shutdown_seconds=0.17,
        kill_seconds=0.29,
        argv=json.dumps([sys.executable]),
        lease_fds="[]",
        deposit_fd=None,
        lease_custody=True,
    )

    def retain(*_a, **kwargs):
        events.append(("retain", kwargs.get("custody") is custody))
        return 0

    monkeypatch.setattr(ownership.argparse.ArgumentParser, "parse_args", lambda _self: namespace)
    monkeypatch.setattr(ownership.socket, "socket", lambda **_kw: child)
    monkeypatch.setattr(ownership, "_custody_from_arguments", lambda *_a: custody)
    monkeypatch.setattr(ownership, "establish_linux_subreaper", lambda: None)
    monkeypatch.setattr(ownership.signal, "signal", handlers.__setitem__)
    monkeypatch.setattr(
        ownership.subprocess,
        "Popen",
        lambda *_a, **_kw: pytest.fail("compute launched after the caller abandoned startup"),
    )
    monkeypatch.setattr(ownership, "_retain_ownership", retain)
    try:
        assert ownership.main() == 0
        # ECHILD of the never-launched tree comes before any custody is released.
        assert events == [("deposit", 0.29), "offer", ("retain", True), ("release", 0.29)]
        assert offered.closed  # The root's offered end never reached a worker.
        process = ownership.LinuxOwnedProcess(exited_guardian(), parent, 0.17, 0.29)
        assert process.wait() == 0 and process.cleanup_verified  # Refusal, then done.
    finally:
        parent.close()
        child.close()


def test_caller_probe_counts_eof_and_probe_failures_as_abandonment_mock() -> None:
    import select as select_module

    parent, child = socket.socketpair()
    try:
        assert ownership._caller_closed(child) is False  # Open and quiet.
        parent.sendall(b"x")
        select_module.select([child], [], [], 2.0)
        assert ownership._caller_closed(child) is False and child.recv(1) == b"x"
        parent.shutdown(socket.SHUT_WR)
        select_module.select([child], [], [], 2.0)
        assert ownership._caller_closed(child) is True
    finally:
        parent.close()
        child.close()
    assert ownership._caller_closed(child) is True  # A closed socket never permits launch.


def test_continuously_readable_custody_never_shortens_retention_ticks_mock(monkeypatch) -> None:
    # A5-N4 (reviewer probe ready_custody_removes_pacing) through the real custody pause.
    clock = [0.0]
    slept: list[float] = []
    received: list[float] = []
    endpoint, worker_end = CustodySocket(40), CustodySocket(41)

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock[0] += seconds

    ticks = iter([(False, 0)] * 50 + [(True, 0)])
    monkeypatch.setattr(ownership, "_seqpacket_pair", lambda: (endpoint, worker_end))
    monkeypatch.setattr(
        ownership, "_recv_fds", lambda _s: (received.append(clock[0]), (b"flood\n", [], 0))[1]
    )
    monkeypatch.setattr(ownership.select, "select", lambda *_a: ([endpoint], [], []))
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, monotonic=lambda: clock[0]))
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, sleep=sleep))
    monkeypatch.setattr(ownership, "_reap", lambda *_a: next(ticks))
    monkeypatch.setattr(ownership, "_signal_direct", lambda *_a: None)
    root = ownership._LeaseCustody(offer=True)
    root.worker_endpoint()
    assert ownership._retain_ownership(101, 0, {101}, custody=root) == 0
    assert len(received) == 50  # One custody message per tick, never a drained backlog.
    assert slept == [pytest.approx(ownership.REAPER_POLL_SECONDS)] * 50
    assert clock[0] == pytest.approx(50 * ownership.REAPER_POLL_SECONDS)
    assert root.endpoint is endpoint  # The flood is refused; custody stays open.


def test_custody_traffic_never_shortens_a_supervision_tick_mock(monkeypatch) -> None:
    clock = [0.0]
    waits: list[float] = []
    events: list[object] = []
    deposit_socket = CustodySocket(40)
    custody = RecordingCustody(events, sockets=[deposit_socket])
    control = SimpleNamespace(
        set_inheritable=lambda _v: None,
        recv=lambda *_a: pytest.fail("custody traffic was read as a caller command"),
    )

    def select_(watched, _w, _x, timeout):
        if len(watched) == 1 and watched[0] is control:
            waits.append(timeout)
            clock[0] += timeout
            return ([], [], [])
        clock[0] += 0.004  # Servicing takes time; the tick is absolute, not restarted.
        return ([deposit_socket], [], [])  # Readable at once, every time.

    ticks = iter([(False, None)] * 3 + [(True, 0)])
    monkeypatch.setattr(ownership, "establish_linux_subreaper", lambda: None)
    monkeypatch.setattr(ownership.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(ownership.select, "select", select_)
    monkeypatch.setattr(
        ownership.subprocess, "Popen", lambda *_a, **_kw: SimpleNamespace(pid=101, returncode=None)
    )
    monkeypatch.setattr(ownership, "_detach_worker_pipes", lambda: None)
    monkeypatch.setattr(ownership, "_reap", lambda *_a: next(ticks))
    monkeypatch.setattr(ownership, "_cleanup", lambda *_a: 0)
    monkeypatch.setattr(ownership, "_send", lambda *_a: None)
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, monotonic=lambda: clock[0]))
    assert ownership._supervise(control, [sys.executable], 0.17, 0.29, custody) == 0
    # Two pre-launch caller probes, then the rest of each tick waits for the caller only.
    assert waits == [0, 0, *[pytest.approx(ownership.REAPER_POLL_SECONDS - 0.004)] * 3]
    assert events.count(("service", (deposit_socket,))) == 3


def fake_clock(monkeypatch) -> tuple[list[float], list[float]]:
    clock = [0.0]
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, monotonic=lambda: clock[0]))
    monkeypatch.setattr(ownership, "time", ModuleView(ownership.time, sleep=sleep))
    return clock, slept


def test_deposit_retries_a_full_queue_only_until_its_one_deadline_mock(monkeypatch) -> None:
    # A5-N5 full-queue case: the shared upward endpoint is never made blocking-with-timeout.
    clock, slept = fake_clock(monkeypatch)
    attempts: list[float] = []
    local, remote = CustodySocket(31, [ownership.HELD_FRAME]), CustodySocket(32)
    upward = CustodySocket(30)

    def full_queue(*_a):
        attempts.append(clock[0])
        if len(attempts) > 1000:
            raise AssertionError("test-owned: unbounded deposit retries")
        raise BlockingIOError(errno.EAGAIN, "test-owned full deposit queue")

    monkeypatch.setattr(ownership, "_seqpacket_pair", lambda: (local, remote))
    monkeypatch.setattr(ownership, "_send_fds", full_queue)
    custody = ownership._LeaseCustody(upward=upward, leases=(7,))
    with pytest.raises(ownership.LinuxSetupError) as error:
        custody.deposit(0.05)
    assert error.value.reason == "lease_custody_failed"
    assert 1 < len(attempts) <= 6 and clock[0] == pytest.approx(0.05)
    assert slept and all(value <= ownership.REAPER_POLL_SECONDS for value in slept)
    assert local.timeouts == [] and local.replies == [ownership.HELD_FRAME]  # No ack wait.
    assert local.closed and remote.closed and custody.session is None
    assert upward.timeouts == []


@pytest.mark.parametrize("send_seconds", [0.06, 0.2, 0.3])
def test_deposit_send_delay_consumes_the_acknowledgement_budget_mock(
    monkeypatch, send_seconds
) -> None:
    # A5-N5 (reviewer probe deposit_send_unbounded): one deadline spans send and ack.
    clock, _slept = fake_clock(monkeypatch)
    local, remote = CustodySocket(31, [ownership.HELD_FRAME]), CustodySocket(32)
    upward = CustodySocket(30)

    def slow_send(*_a):
        clock[0] += send_seconds

    monkeypatch.setattr(ownership, "_seqpacket_pair", lambda: (local, remote))
    monkeypatch.setattr(ownership, "_send_fds", slow_send)
    custody = ownership._LeaseCustody(upward=upward, leases=(7,))
    bound = 0.01 if send_seconds == 0.06 else 0.29  # 0.06 is the reviewer's 0.01 case.
    if send_seconds < bound:
        custody.deposit(bound)
        assert local.timeouts == [pytest.approx(bound - send_seconds)]
        assert custody.session is local
    else:
        with pytest.raises(ownership.LinuxSetupError) as error:
            custody.deposit(bound)
        assert error.value.reason == "lease_custody_failed"
        assert local.timeouts == [] and local.closed and custody.session is None
    assert remote.closed and upward.timeouts == []


class SendmsgSpy(CustodySocket):
    """Socket-object double recording exactly what reaches ``sendmsg`` (A6-N1).

    A full queue raises ``BlockingIOError`` only when ``MSG_DONTWAIT`` arrived; without
    it a real blocking endpoint would hang, which this double reports as a test failure.
    """

    def __init__(self, fileno: int, results: list[int | BaseException], flag: int) -> None:
        super().__init__(fileno)
        self.results = results
        self.flag = flag
        self.calls: list[tuple[list[bytes], list[object], int, object]] = []

    def sendmsg(self, buffers, ancdata=(), flags=0, address=None):
        self.calls.append((list(buffers), list(ancdata), flags, address))
        if len(self.calls) > 1000:
            raise AssertionError("test-owned: unbounded deposit retries")
        result = self.results[0] if len(self.results) == 1 else self.results.pop(0)
        if isinstance(result, BlockingIOError) and not flags & self.flag:
            raise AssertionError("test-owned: a blocking sendmsg would hang on a full queue")
        if isinstance(result, BaseException):
            raise result
        return result


def installed_send_fds(rights: int):
    """The interpreter's own ``socket.send_fds``, compiled verbatim from its stdlib source.

    Windows has no ``send_fds``; compiling the installed source lets both platforms
    check what that wrapper really forwards to ``sendmsg``.
    """

    source_path = Path(sysconfig.get_path("stdlib")) / "socket.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    node = next(
        item
        for item in ast.walk(tree)
        if isinstance(item, ast.FunctionDef) and item.name == "send_fds"
    )
    namespace = {
        "_socket": SimpleNamespace(SOL_SOCKET=socket.SOL_SOCKET, SCM_RIGHTS=rights),
        "array": array,
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(source_path), "exec"), namespace)
    return namespace["send_fds"]


def linux_send_constants(monkeypatch) -> tuple[int, int]:
    """Real Linux values where present; the wrapper is the installed stdlib one."""

    flag = getattr(socket, "MSG_DONTWAIT", 64)
    rights = getattr(socket, "SCM_RIGHTS", 1)
    monkeypatch.setattr(ownership.socket, "MSG_DONTWAIT", flag, raising=False)
    monkeypatch.setattr(ownership.socket, "SCM_RIGHTS", rights, raising=False)
    monkeypatch.setattr(ownership.socket, "send_fds", installed_send_fds(rights), raising=False)
    return flag, rights


def test_installed_send_fds_wrapper_drops_its_flags_argument_mock(monkeypatch) -> None:
    # Why production calls sendmsg itself: the stdlib wrapper accepts flags and drops them.
    flag, _rights = linux_send_constants(monkeypatch)
    spy = SendmsgSpy(30, [6], flag)
    assert ownership.socket.send_fds(spy, [b"frame\n"], [31], flag) == 6
    assert spy.calls[0][2] == 0


def test_custody_send_passes_msg_dontwait_to_sendmsg_itself_mock(monkeypatch) -> None:
    flag, rights = linux_send_constants(monkeypatch)
    frame = deposit_frame(1)
    upward = SendmsgSpy(30, [len(frame), 3], flag)
    ownership._send_fds(upward, frame, (31, 7))
    # Exactly the bytes, SCM_RIGHTS ancillary data and per-call flag the kernel needs;
    # the shared endpoint gets no timeout and keeps its blocking mode.
    expected = (31, 7)
    assert upward.calls == [
        ([frame], [(socket.SOL_SOCKET, rights, array.array("i", expected))], flag, None)
    ]
    assert upward.timeouts == []
    with pytest.raises(OSError, match="incompletely"):
        ownership._send_fds(upward, frame, (31, 7))


def test_full_queue_through_the_real_send_path_refuses_within_one_deadline_mock(
    monkeypatch,
) -> None:
    # A6-N1: deposit -> _send_fds_until -> _send_fds -> the socket's own sendmsg, with no
    # project helper replaced. Without MSG_DONTWAIT the double fails instead of hanging.
    flag, _rights = linux_send_constants(monkeypatch)
    clock, slept = fake_clock(monkeypatch)
    local, remote = CustodySocket(31, [ownership.HELD_FRAME]), CustodySocket(32)
    full = BlockingIOError(errno.EAGAIN, "test-owned full deposit queue")
    upward = SendmsgSpy(30, [full], flag)
    monkeypatch.setattr(ownership, "_seqpacket_pair", lambda: (local, remote))
    custody = ownership._LeaseCustody(upward=upward, leases=(7,))
    with pytest.raises(ownership.LinuxSetupError) as error:
        custody.deposit(0.05)
    assert error.value.reason == "lease_custody_failed"
    assert 1 < len(upward.calls) <= 6 and all(call[2] == flag for call in upward.calls)
    assert clock[0] == pytest.approx(0.05) and all(
        v <= ownership.REAPER_POLL_SECONDS for v in slept
    )
    assert local.timeouts == [] and local.replies == [ownership.HELD_FRAME]  # No ack wait.
    assert upward.timeouts == [] and local.closed and remote.closed


@pytest.mark.parametrize("send_seconds", [0.2, 0.3])
def test_withdrawal_send_and_reply_share_one_deadline_mock(monkeypatch, send_seconds) -> None:
    clock, _slept = fake_clock(monkeypatch)

    class SlowSession(CustodySocket):
        def sendall(self, data: bytes) -> None:
            clock[0] += send_seconds
            super().sendall(data)

    session = SlowSession(31, [ownership.RELEASED_FRAME])
    custody = ownership._LeaseCustody(upward=CustodySocket(30), leases=(7,))
    custody.session = session  # type: ignore[assignment]
    if send_seconds < 0.29:
        assert custody.withdraw(0.29) is True
        assert session.timeouts == [pytest.approx(0.29), pytest.approx(0.29 - send_seconds)]
    else:
        assert custody.withdraw(0.29) is False  # Over-extends the root copy; never shortens.
        assert session.timeouts == [pytest.approx(0.29)]
        assert session.replies == [ownership.RELEASED_FRAME]  # The reply was never awaited.
    assert session.closed and custody.session is None


def test_abandoned_launch_is_a_bounded_prelaunch_refusal_mock() -> None:
    assert "launch_abandoned" in ownership.PRELAUNCH_REASONS
    error = ownership.LinuxSetupError("launch_abandoned")
    assert error.reason == "launch_abandoned"
    assert str(error) == ownership.SETUP_REASONS["launch_abandoned"]


def open_descriptor_count() -> int:
    return len(os.listdir("/proc/self/fd"))


@pytest.mark.skipif(sys.platform != "linux", reason="Linux real-process CPU CI; locally not_run")
def test_linux_custody_root_refuses_malformed_deposits_without_leaking_descriptors(
    project_tmp: Path,
) -> None:
    root = ownership._LeaseCustody(offer=True)
    offered = root.worker_endpoint()
    assert offered is not None
    lease_path = project_tmp / "custody-lease.lock"
    lease_path.touch()
    try:
        baseline = open_descriptor_count()
        for frame in (DEEP_DEPOSIT, b"not json\n", ownership.HELD_FRAME, deposit_frame(2)):
            local, remote = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            lease = os.open(lease_path, os.O_RDWR)
            try:
                socket.send_fds(offered, [frame], [remote.fileno(), lease])
            finally:
                remote.close()
                os.close(lease)
            root.pause(0.05)  # Real SCM_RIGHTS receive and refusal.
            local.close()
            assert open_descriptor_count() == baseline  # Every received duplicate closed.
            assert root.endpoint is not None and root.held_count() == 0
    finally:
        root.release_after_echild(0.5)
        offered.close()


FULL_QUEUE_GUARDIAN = r"""
import json, os, pathlib, socket, subprocess, sys, time
import image_correction.linux_process_ownership as ownership
assert pathlib.Path(ownership.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[2]))
tmp = pathlib.Path(sys.argv[1])
receive, send = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
for _ in range(100_000):  # Nobody ever reads this custody root endpoint.
    try:
        send.send(b"x", socket.MSG_DONTWAIT)
    except BlockingIOError:
        break
else:
    raise SystemExit("test-owned deposit queue never filled")
lease_path = tmp / "custody-lease.lock"
lease_path.touch()
lease = os.open(lease_path, os.O_RDWR)
marker = tmp / "launched"
os.environ[ownership.LEASE_DEPOSIT_ENV] = str(send.fileno())
program = "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text('x')"
began = time.monotonic()
result = {}
try:
    ownership.LinuxOwnedProcess.spawn(
        argv=[sys.executable, "-c", program, str(marker)], cwd=tmp, env=dict(os.environ),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        startup_timeout_seconds=10.0, shutdown_seconds=0.17, kill_seconds=0.3,
        inherit_fds=(lease,))
    result["outcome"] = "launched"
except ownership.LinuxLaunchError as error:
    result.update(outcome="refused", message=str(error), verified=error.cleanup_verified)
result.update(elapsed=time.monotonic() - began, marker=marker.exists(),
              timeout=send.gettimeout(), blocking=send.getblocking())
print(json.dumps(result), flush=True)
"""


@pytest.mark.skipif(sys.platform != "linux", reason="Linux real-process CPU CI; locally not_run")
def test_linux_full_deposit_queue_refuses_within_the_kill_bound(project_tmp: Path) -> None:
    # A6-N1 on a real kernel queue, through spawn and the real guardian. It runs in an
    # owned child with a hard timeout, so a blocking send fails this test instead of
    # hanging the suite.
    source = Path(ownership.__file__).resolve().parents[1]
    environment = dict(os.environ, PYTHONPATH=str(source))
    try:
        done = subprocess.run(
            [sys.executable, "-c", FULL_QUEUE_GUARDIAN, str(project_tmp), str(source)],
            cwd=project_tmp,
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("the custody send blocked on a full queue past the hard timeout")
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["outcome"] == "refused" and result["verified"] is True
    assert result["message"] == ownership.SETUP_REASONS["lease_custody_failed"]
    # Guardian start, the 0.3 s deposit deadline and the never-launched ECHILD proof.
    assert result["elapsed"] < 5.0
    assert result["marker"] is False  # No compute was launched.
    assert result["timeout"] is None and result["blocking"] is True  # Shared mode kept.


@pytest.mark.skipif(sys.platform != "linux", reason="Linux real-process CPU CI; locally not_run")
def test_linux_abandoned_startup_during_the_deposit_wait_never_launches_compute(
    project_tmp: Path, monkeypatch
) -> None:
    import threading

    receive, send = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    lease_path = project_tmp / "custody-lease.lock"
    lease_path.touch()
    lease = os.open(lease_path, os.O_RDWR)
    marker = project_tmp / "launched"
    observed: list[bytes] = []

    def slow_root() -> None:
        receive.settimeout(30)
        message, descriptors, _flags, _address = socket.recv_fds(receive, 1024, 4)
        observed.append(message)
        session = socket.socket(fileno=descriptors[0])
        for value in descriptors[1:]:
            os.close(value)
        try:
            time.sleep(5.0)  # Acknowledge only after the caller has abandoned startup.
            session.sendall(ownership.HELD_FRAME)
            session.settimeout(30)
            observed.append(session.recv(1024))  # Withdrawn only after the guardian's ECHILD.
            session.sendall(ownership.RELEASED_FRAME)
        finally:
            session.close()

    server = threading.Thread(target=slow_root)
    server.start()
    monkeypatch.setenv(ownership.LEASE_DEPOSIT_ENV, str(send.fileno()))
    program = "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text('x')"
    try:
        with pytest.raises(ownership.LinuxLaunchError) as failure:
            ownership.LinuxOwnedProcess.spawn(
                argv=[sys.executable, "-c", program, str(marker)],
                cwd=project_tmp,
                env=dict(os.environ),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                startup_timeout_seconds=3.0,
                shutdown_seconds=0.17,
                kill_seconds=10.0,
                inherit_fds=(lease,),
            )
        assert failure.value.cleanup_verified  # Refused before launch, proven by ECHILD.
    finally:
        server.join(timeout=40)
        os.close(lease)
        receive.close()
        send.close()
    assert not marker.exists()
    assert observed == [deposit_frame(1), ownership.WITHDRAW_FRAME]
