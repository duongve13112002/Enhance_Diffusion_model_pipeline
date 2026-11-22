"""Reap checks read an exited process as gone, even while its process object is still held.

R-261. Real short-lived children cover both platforms; labelled doubles (fake Windows API,
fake ``/proc`` text) cover the cases a real process cannot be made to produce on demand.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

import image_correction.qwen_smoke as smoke_module
from tests.support.bounded_io import bounded_readline

_NEVER_EXISTED_PID = 4_000_001
_WAIT_TIMEOUT = 0x00000102
_WAIT_FAILED = 0xFFFFFFFF


@contextmanager
def _child() -> Iterator[subprocess.Popen[str]]:
    code = "import sys; print('ready', flush=True); sys.stdin.readline()"
    child = subprocess.Popen(
        (getattr(sys, "_base_executable", sys.executable), "-c", code),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert bounded_readline(child.stdout, what="the child's ready line").strip() == "ready"
        yield child
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=10)
        for stream in (child.stdin, child.stdout):
            if stream is not None:
                stream.close()


def test_running_child_reads_a_positive_rss() -> None:
    with _child() as child:
        rss = smoke_module._process_rss_bytes(child.pid)
        assert isinstance(rss, int) and rss > 0


def test_exited_child_reads_none_while_its_popen_object_is_alive() -> None:
    with _child() as child:
        child.kill()
        assert child.wait(timeout=10) != 0
        # The Popen object (and its handle on Windows; the zombie slot on POSIX) is still here.
        assert smoke_module._process_rss_bytes(child.pid) is None


def test_child_that_exited_by_itself_reads_none_before_it_is_waited_on() -> None:
    with _child() as child:
        assert child.stdin is not None
        child.stdin.write("\n")
        child.stdin.flush()
        # Never poll(): on POSIX that would reap the child and hide the zombie case.
        deadline = time.monotonic() + 10
        while smoke_module._process_rss_bytes(child.pid) is not None:
            assert time.monotonic() < deadline, "the exited child still reads as running"
            time.sleep(0.05)
        assert smoke_module._process_rss_bytes(child.pid) is None


def test_pid_that_never_existed_and_invalid_pids_read_none() -> None:
    assert smoke_module._process_rss_bytes(_NEVER_EXISTED_PID) is None
    assert smoke_module._process_rss_bytes(None) is None
    assert smoke_module._process_rss_bytes(0) is None
    assert smoke_module._process_rss_bytes(-1) is None


def test_posix_zombie_reads_none_before_it_is_reaped() -> None:
    if sys.platform == "win32":
        pytest.skip("zombie state exists on POSIX only")
    with _child() as child:
        assert child.stdin is not None
        child.stdin.write("\n")
        child.stdin.flush()
        # Wait for the exit without reaping: the child stays a zombie until wait()/poll().
        os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
        status = Path(f"/proc/{child.pid}/status").read_text(encoding="utf-8")
        assert "State:\tZ" in status
        assert smoke_module._process_rss_bytes(child.pid) is None


@pytest.mark.parametrize(
    ("status_text", "expected"),
    [
        ("Name:\tx\nState:\tS (sleeping)\nVmRSS:\t   512 kB\n", 512 * 1024),
        ("Name:\tx\nState:\tR (running)\nVmRSS:\t4 kB\n", 4096),
        # Labelled double: a zombie, with a stale VmRSS line in case a kernel keeps one.
        ("Name:\tx\nState:\tZ (zombie)\nVmRSS:\t   512 kB\n", None),
        ("Name:\tx\nState:\tX (dead)\nVmRSS:\t   512 kB\n", None),
        ("Name:\tx\nState:\tZ (zombie)\n", None),
        # A kernel thread has no VmRSS line.
        ("Name:\tkthreadd\nState:\tS (sleeping)\n", None),
    ],
)
def test_proc_status_text_reads_none_for_ended_processes(
    status_text: str, expected: int | None
) -> None:
    assert smoke_module._rss_from_proc_status(status_text) == expected


def _fake_windows_api(
    monkeypatch: pytest.MonkeyPatch,
    *,
    wait_result: int,
    open_succeeds: bool = True,
    working_set: int = 32_768,
) -> list[str]:
    """Labelled double of the Windows process API; records the calls made."""
    calls: list[str] = []

    def open_process(access: int, _inherit: bool, _pid: int) -> int:
        calls.append(f"open:{access:#x}")
        return 1234 if open_succeeds else 0

    def wait_for_single_object(_handle: int, milliseconds: int) -> int:
        calls.append(f"wait:{milliseconds}")
        return wait_result

    def get_process_memory_info(_handle: int, reference: object, _size: int) -> int:
        calls.append("memory")
        reference._obj.WorkingSetSize = working_set  # type: ignore[attr-defined]
        return 1

    def close_handle(_handle: int) -> int:
        calls.append("close")
        return 1

    fake = SimpleNamespace(
        kernel32=SimpleNamespace(
            OpenProcess=open_process,
            WaitForSingleObject=wait_for_single_object,
            CloseHandle=close_handle,
        ),
        psapi=SimpleNamespace(GetProcessMemoryInfo=get_process_memory_info),
    )
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(ctypes, "windll", fake, raising=False)
    return calls


def test_signalled_process_object_reads_none_without_reading_memory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _fake_windows_api(monkeypatch, wait_result=smoke_module._WAIT_OBJECT_0)

    assert smoke_module._process_rss_bytes(4242) is None
    assert "memory" not in calls
    assert calls[-1] == "close"
    # The access mask the reap check needs: query, memory read and the wait (SYNCHRONIZE).
    assert calls[0] == f"open:{0x0400 | 0x0010 | 0x00100000:#x}"
    assert "wait:0" in calls


def test_unsignalled_process_object_reads_its_working_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _fake_windows_api(monkeypatch, wait_result=_WAIT_TIMEOUT, working_set=7_000_000)

    assert smoke_module._process_rss_bytes(4242) == 7_000_000
    assert calls[-1] == "close"


@pytest.mark.parametrize("wait_result", [_WAIT_FAILED, 0x00000080])
def test_failed_or_unknown_wait_never_reports_the_process_as_gone(
    monkeypatch: pytest.MonkeyPatch, wait_result: int
) -> None:
    calls = _fake_windows_api(monkeypatch, wait_result=wait_result, working_set=9_000_000)

    # WAIT_FAILED and WAIT_ABANDONED_0 are not "signalled": keep the previous behaviour
    # (read the memory) so an unknown state is never taken for an exited process.
    assert smoke_module._process_rss_bytes(4242) == 9_000_000
    assert "memory" in calls


def test_refused_open_still_reads_none(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _fake_windows_api(monkeypatch, wait_result=_WAIT_TIMEOUT, open_succeeds=False)

    assert smoke_module._process_rss_bytes(4242) is None
    assert calls == [f"open:{0x0400 | 0x0010 | 0x00100000:#x}"]
