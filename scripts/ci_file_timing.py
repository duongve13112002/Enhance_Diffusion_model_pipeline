"""Opt-in pytest diagnostics for future per-platform shard weight measurements.

File rows sum pytest's worker-reported elapsed durations. Collection milestones and
the elapsed-to-summary value are controller wall-clock measurements.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from pathlib import PurePosixPath
from time import perf_counter
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from _pytest.terminal import TerminalReporter


def _relative_test_path(nodeid: str) -> str | None:
    raw = nodeid.partition("::")[0]
    path = PurePosixPath(raw)
    if (
        path.parts[:1] != ("tests",)
        or raw != path.as_posix()
        or ".." in path.parts
        or "\\" in raw
        or ":" in raw
        or not raw.isprintable()
        or path.suffix != ".py"
    ):
        return None
    return path.relative_to("tests").as_posix()


def _write_row(terminalreporter: TerminalReporter, payload: dict[str, object]) -> None:
    terminalreporter.write_line(
        "CI_FILE_TIMING_V1 " + json.dumps(payload, sort_keys=True, separators=(",", ":"))
    )


class _FileTiming:
    def __init__(self, phase: str) -> None:
        self.phase = phase
        self._phases = ("setup", "call", "teardown")
        self.started = perf_counter()
        self.local_collection: tuple[int, float] | None = None
        self.worker_collections: list[tuple[int, float]] = []
        self.files: dict[str, dict[str, tuple[int, float]]] = {}
        self.omitted_reports = 0

    def pytest_sessionstart(self) -> None:
        self.started = perf_counter()

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        self.local_collection = (len(session.items), perf_counter() - self.started)

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, ids: Sequence[str]) -> None:
        # Controller elapsed time includes worker startup and communication before collection.
        self.worker_collections.append((len(ids), perf_counter() - self.started))

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        file = _relative_test_path(report.nodeid)
        if (
            file is None
            or report.when not in self._phases
            or not math.isfinite(report.duration)
            or report.duration < 0
        ):
            self.omitted_reports += 1
            return
        phases = self.files.setdefault(file, {})
        count, seconds = phases.get(report.when, (0, 0.0))
        total = seconds + report.duration
        if not math.isfinite(total):
            self.omitted_reports += 1
            return
        phases[report.when] = (count + 1, total)

    def pytest_terminal_summary(
        self, terminalreporter: TerminalReporter, exitstatus: pytest.ExitCode
    ) -> None:
        elapsed = round(perf_counter() - self.started, 6)
        for file, phases in sorted(self.files.items()):
            timings = {}
            for phase in self._phases:
                count, seconds = phases.get(phase, (0, 0.0))
                timings[phase] = {"count": count, "seconds": round(seconds, 6)}
            _write_row(
                terminalreporter,
                {"kind": "file", "phase": self.phase, "file": file, "timings": timings},
            )

        if self.worker_collections:
            mode = "xdist_controller"
            collections = self.worker_collections
        elif self.local_collection is not None:
            mode = "local"
            collections = [self.local_collection]
        else:
            mode = "unavailable"
            collections = []
        _write_row(
            terminalreporter,
            {
                "kind": "summary",
                "phase": self.phase,
                "exit_status": int(exitstatus),
                "file_count": len(self.files),
                "omitted_reports": self.omitted_reports,
                "elapsed_to_summary_seconds": elapsed,
                "collection_mode": mode,
                "collections": [
                    {"selected": count, "controller_elapsed_seconds": round(seconds, 6)}
                    for count, seconds in collections
                ],
            },
        )


def pytest_configure(config: pytest.Config) -> None:
    # xdist already relays each report to the controller. Never emit a worker's copy.
    if hasattr(config, "workerinput"):
        return
    phases = {"serial_lifecycle": "serial", "not serial_lifecycle": "parallel"}
    phase = phases.get(config.getoption("markexpr"), "unspecified")
    config.pluginmanager.register(_FileTiming(phase), "ci-file-timing-controller")
