"""The bounded-read helper returns, propagates and fails within its deadline (R3-CI-FIX6)."""

from __future__ import annotations

import io
import subprocess
import sys
import threading

import pytest
from _pytest.outcomes import Failed

from tests.support.bounded_io import bounded, bounded_read, bounded_readline

# Test-only: a deadline short enough to keep the suite fast, long enough to avoid a flaky pass.
SHORT_DEADLINE_SECONDS = 0.3


def test_a_line_that_arrives_is_returned() -> None:
    stream = io.BytesIO(b"held\nrest")
    assert bounded_readline(stream, what="the line") == b"held\n"
    assert bounded_read(stream, 4, what="the rest") == b"rest"


def test_a_read_error_reaches_the_caller_unchanged() -> None:
    def broken() -> bytes:
        raise OSError("pipe closed")

    with pytest.raises(OSError, match="pipe closed"):
        bounded(broken, what="the broken read")


def test_a_read_that_never_returns_fails_the_test_with_a_clear_message() -> None:
    never = threading.Event()
    try:
        with pytest.raises(Failed, match=r"the silent child did not arrive within 0\.3 s"):
            bounded(never.wait, what="the silent child", seconds=SHORT_DEADLINE_SECONDS)
    finally:
        never.set()


def test_a_real_silent_child_pipe_fails_within_the_deadline() -> None:
    child = subprocess.Popen(
        [sys.executable, "-I", "-c", "import time; time.sleep(30)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
    )
    try:
        assert child.stdout is not None
        with pytest.raises(Failed, match="did not arrive"):
            bounded_readline(child.stdout, what="a silent child", seconds=SHORT_DEADLINE_SECONDS)
    finally:
        child.kill()
        child.wait(timeout=10)
        if child.stdout is not None:
            child.stdout.close()
