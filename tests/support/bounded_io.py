"""Deadlines for the blocking reads a test makes on a child process's pipe or a socket.

R3-CI-FIX6: a ``readline()`` on a child that never writes blocks its test, its xdist worker and
at last the whole CI shard. Each read here runs on a daemon thread and fails the test with a
clear message when the deadline passes; the caller's own cleanup (a ``finally`` that kills the
child it started) ends the thread, because the read returns at end of stream.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable
from typing import IO, Any

import pytest

# Test-only bound: generous for a loaded 2-core runner, finite so a stuck child fails its test.
PIPE_DEADLINE_SECONDS = 120.0


def bounded[T](read: Callable[[], T], *, what: str, seconds: float = PIPE_DEADLINE_SECONDS) -> T:
    """Return ``read()``, or fail the test when it has not returned within ``seconds``."""

    outcome: queue.Queue[tuple[bool, Any]] = queue.Queue(maxsize=1)

    def run() -> None:
        try:
            outcome.put((True, read()))
        except BaseException as error:  # delivered to the waiting test, never lost
            outcome.put((False, error))

    threading.Thread(target=run, name=f"bounded-read-{what}"[:60], daemon=True).start()
    try:
        succeeded, value = outcome.get(timeout=seconds)
    except queue.Empty:
        pytest.fail(f"{what} did not arrive within {seconds:g} s", pytrace=False)
    if not succeeded:
        raise value
    return value  # type: ignore[no-any-return]


def bounded_readline(stream: IO[Any], *, what: str, seconds: float = PIPE_DEADLINE_SECONDS) -> Any:
    """One line from a child's pipe, or a test failure after ``seconds``."""

    return bounded(stream.readline, what=what, seconds=seconds)


def bounded_read(
    stream: IO[Any], size: int, *, what: str, seconds: float = PIPE_DEADLINE_SECONDS
) -> Any:
    """``size`` bytes (or characters) from a child's pipe, or a test failure after ``seconds``."""

    return bounded(lambda: stream.read(size), what=what, seconds=seconds)
