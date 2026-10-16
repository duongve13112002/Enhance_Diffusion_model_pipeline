"""Periodic liveness lines for CI runs (R3-CI-FIX7).

A shard that stalls for an hour prints nothing, so the log cannot say whether a test, the
xdist controller or the whole runner stopped. When ``CI_HEARTBEAT_SECONDS`` is set (the
Ubuntu leg of ``.github/workflows/cpu-ci.yml`` sets it), every pytest process (controller and
each xdist worker) writes one line per interval to the stderr descriptor it started with:
the running test, how long it has run, and the process and host memory and load. A line that
stops coming from a process means that process is frozen. Without the variable nothing runs.
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

INTERVAL_VARIABLE = "CI_HEARTBEAT_SECONDS"
UNKNOWN = "n/a"


def parse_interval(raw: str | None) -> float:
    """Return the interval in seconds; ``None`` or an empty string disables the heartbeat (0.0).

    Any other value must be a finite number greater than zero; a bad value is refused so a typo
    in the workflow cannot silently turn the diagnostics off.
    """

    if raw is None or not raw.strip():
        return 0.0
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{INTERVAL_VARIABLE} must be a number of seconds, got {raw!r}") from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{INTERVAL_VARIABLE} must be a finite number greater than 0, got {raw!r}")
    return value


def _kib_field(text: str, name: str) -> str:
    """The value of ``name:`` from a /proc key-value text, in whole MiB."""

    for line in text.splitlines():
        key, _, rest = line.partition(":")
        if key == name:
            parts = rest.split()
            if parts and parts[0].isdigit():
                return str(int(parts[0]) // 1024)
    return UNKNOWN


def host_figures(proc: Path = Path("/proc")) -> dict[str, str]:
    """Process and host memory and load from procfs; ``n/a`` where procfs does not provide it."""

    figures = {"rss_mb": UNKNOWN, "mem_available_mb": UNKNOWN, "swap_free_mb": UNKNOWN}
    figures["load1"] = UNKNOWN
    try:
        status = (proc / "self" / "status").read_text(encoding="utf-8")
        figures["rss_mb"] = _kib_field(status, "VmRSS")
        meminfo = (proc / "meminfo").read_text(encoding="utf-8")
        figures["mem_available_mb"] = _kib_field(meminfo, "MemAvailable")
        figures["swap_free_mb"] = _kib_field(meminfo, "SwapFree")
        figures["load1"] = (proc / "loadavg").read_text(encoding="utf-8").split()[0]
    except (OSError, IndexError, UnicodeDecodeError):
        pass
    return figures


def format_line(
    worker: str,
    pid: int,
    test: str | None,
    seconds_in_test: float,
    figures: dict[str, str],
) -> str:
    """One heartbeat line; the time counts from the test start, or from the last test's end."""

    running = test if test is not None else "(between tests)"
    fields = " ".join(f"{name}={value}" for name, value in figures.items())
    return (
        f"[heartbeat] {worker} pid={pid} in_test_s={seconds_in_test:.0f} {fields} test={running}\n"
    )


class Heartbeat:
    """A daemon thread that writes a liveness line to a file descriptor every ``interval``."""

    def __init__(
        self,
        interval: float,
        worker: str,
        descriptor: int,
        clock: Callable[[], float] = time.monotonic,
        figures: Callable[[], dict[str, str]] = host_figures,
    ) -> None:
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError("interval must be a finite number greater than 0")
        self._interval = interval
        self._worker = worker
        self._descriptor = descriptor
        self._clock = clock
        self._figures = figures
        self._lock = threading.Lock()
        self._test: str | None = None
        self._test_started = clock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="ci-heartbeat", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        """Stop the thread and close the duplicated descriptor."""

        self._stop.set()
        self._thread.join(timeout=self._interval + 5)
        os.close(self._descriptor)

    def test_started(self, nodeid: str) -> None:
        with self._lock:
            self._test = nodeid
            self._test_started = self._clock()

    def test_finished(self) -> None:
        with self._lock:
            self._test = None
            self._test_started = self._clock()

    def line(self) -> str:
        with self._lock:
            test, started = self._test, self._test_started
        return format_line(
            self._worker, os.getpid(), test, self._clock() - started, self._figures()
        )

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                os.write(self._descriptor, self.line().encode("utf-8", "replace"))
            except OSError:
                return
