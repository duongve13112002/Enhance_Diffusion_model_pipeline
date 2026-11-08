"""Cold-start harness: fail-closed cycle rules on labelled doubles (no process, no GPU)."""

from __future__ import annotations

import contextlib
import gzip
import json
import math
import os
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import httpx2
import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import cold_start_harness as harness
from image_correction.cold_start_harness import (
    HarnessError,
    Listener,
    OwnedBounds,
    RunSettings,
    SystemRuntime,
    authorization,
    is_request_timeout,
    listener_of,
    load_profile,
    owned_bounds,
    report_path,
    run_cycle,
    run_harness,
    serve_command,
    write_report,
)
from image_correction.cold_start_probe import Probe
from image_correction.images_edit_endpoint import IMAGES_EDIT_PATH
from image_correction.service_cold_start import COLD_START_BASIS, profile_identity_sha256
from image_correction.service_drain import DRAIN_STOPPED_RESIDENT_EXIT_STATUS
from image_correction.wait_limits import WAIT_PLATFORM_MAX_SECONDS

ROOT = Path(__file__).resolve().parents[2]
SHA = "a" * 64
OTHER_SHA = "b" * 64
KEY = "unit-test-key"
PROBE = Probe(
    "first-request", "POST", "/v1/embeddings", "application/json", b'{"input":["x"]}', "c" * 64
)


def make_settings(**override: Any) -> RunSettings:
    values: dict[str, Any] = {
        "cycles": 1,
        "pause_seconds": 7.0,
        "startup_timeout_seconds": 30.0,
        "request_timeout_seconds": 5.0,
        "drain_timeout_seconds": 20.0,
        "kill_timeout_seconds": 10.0,
        "gpu_tolerance_mib": 64,
        "clock_slack_seconds": 0.1,
        "after_reboot": False,
    }
    values.update(override)
    return RunSettings(**values)


@dataclass
class FakeChild:
    """Labelled test double: exits with ``exit_code`` once the drain was requested."""

    runtime: FakeRuntime
    pid: int = 4242
    killed: bool = False
    drained: bool = False
    code: int | None = None
    reaped: bool = True
    closed: int = 0

    def close(self) -> None:
        self.closed += 1
        if self.runtime.close_error:
            raise RuntimeError("owner refuses to close")

    def poll(self) -> int | None:
        if self.killed:
            return -9
        if self.runtime.dies_at is not None and self.runtime.now >= self.runtime.dies_at:
            return 1
        if self.drained and not self.runtime.drain_never_exits:
            return self.runtime.exit_code
        return None

    def wait(self, timeout: float | None = None) -> int:
        return self.poll() or 0

    def kill(self) -> None:
        self.killed = True

    def tree_reaped(self) -> bool:
        return self.reaped


@dataclass
class FakeRuntime:
    """Labelled test double of the whole side-effect surface."""

    now: float = 100.0
    listening_after: float = 1.0
    ready_after: float = 3.0
    request_seconds: float = 2.5
    service_seconds: float | None = 2.0
    published_sha: str = SHA
    replica_ids: tuple[str, str] = ("replica-1", "replica-1")
    total_before: int = 0
    total_after: int = 1
    last_before: float | None = None
    probe_status: int = 200
    probe_error: type[BaseException] | None = None
    # The probe error applies from this spawn onwards (1 = every cycle).
    probe_error_from_spawn: int = 1
    drain_error: type[BaseException] | None = None
    close_error: bool = False
    gpu_error: type[BaseException] | None = None
    gpu_error_after_reads: int = 0
    drain_status: int = 202
    exit_code: int = 0
    drain_never_exits: bool = False
    dies_at: float | None = None
    spawn_error: bool = False
    info_status: int = 200
    info_body_override: Any = None
    gpu: tuple[dict[int, int] | None, dict[int, int] | None] = ({0: 500}, {0: 520})
    reaped: bool = True
    spawned: int = 0
    children: list[FakeChild] = field(default_factory=list)
    sleeps: list[float] = field(default_factory=list)
    posts: list[str] = field(default_factory=list)
    headers_seen: list[dict[str, str]] = field(default_factory=list)
    _started: float | None = None
    _info_reads: int = 0
    _gpu_reads: int = 0
    _posted: bool = False

    def monotonic(self) -> float:
        self.now += 0.01
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def spawn(self, argv: Sequence[str]) -> FakeChild:
        if self.spawn_error:
            raise OSError("spawn")
        self.spawned += 1
        self._started = self.now
        self._info_reads = 0
        self._posted = False
        child = FakeChild(self, reaped=self.reaped)
        self.children.append(child)
        return child

    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> tuple[int, Any]:
        self.headers_seen.append(dict(headers))
        assert self._started is not None
        elapsed = self.now - self._started
        if url.endswith("/health"):
            return (200, {"status": "ok"}) if elapsed >= self.listening_after else (0, None)
        if url.endswith("/ready"):
            return (200, {}) if elapsed >= self.ready_after else (503, None)
        assert url.endswith("/v1/service-info")
        if self.info_status != 200:
            return self.info_status, None
        if self.info_body_override is not None:
            return 200, self.info_body_override
        index = min(self._info_reads, 1)
        self._info_reads += 1
        after = self._posted
        total = self.total_after if after else self.total_before
        seconds = self.service_seconds if after else self.last_before
        return 200, {
            "signals": {
                "cold_start": {
                    "basis": COLD_START_BASIS,
                    "profile_sha256": self.published_sha,
                    "replica_id": self.replica_ids[index],
                    "cold_starts_total": total,
                    "seconds_last": seconds if total else None,
                    "load_seconds_last": 1.5 if total else None,
                    "load_scope": "backend_load" if total else None,
                }
            }
        }

    def post(
        self, url: str, headers: Mapping[str, str], body: bytes, content_type: str, timeout: float
    ) -> int:
        self.posts.append(url)
        self.headers_seen.append(dict(headers))
        if url.endswith("/v1/drain"):
            if self.drain_error is not None:
                raise self.drain_error("drain")
            for child in self.children:
                child.drained = True
            return self.drain_status
        if self.probe_error is not None and self.spawned >= self.probe_error_from_spawn:
            raise self.probe_error("probe")
        self.now += self.request_seconds
        self._posted = True
        return self.probe_status

    def gpu_used_mib(self) -> dict[int, int] | None:
        if self.gpu_error is not None and self._gpu_reads >= self.gpu_error_after_reads:
            raise self.gpu_error("gpu")
        value = self.gpu[min(self._gpu_reads, 1)]
        self._gpu_reads += 1
        return value

    def hardware(self) -> dict[str, Any]:
        return {"gpus": [], "os": "test", "python": "0", "recorded_at": "1970-01-01T00:00:00+00:00"}


LISTENER = Listener("https", "127.0.0.1", 9443, ".secrets/x.api-key")


def cycle(runtime: FakeRuntime, **override: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "kind": "embedding",
        "argv": ["python", "-m", "x"],
        "listener": LISTENER,
        "key": KEY,
        "probe": PROBE,
        "expected_profile_sha256": SHA,
        "settings": make_settings(),
        "cycle": 1,
    }
    values.update(override)
    return run_cycle(runtime, **values)


def test_a_clean_cycle_records_each_phase_and_binds_the_published_identity() -> None:
    runtime = FakeRuntime()
    record = cycle(runtime)
    assert record["status"] == "measured"
    assert record["reason"] is None
    assert record["profile_sha256"] == SHA
    assert record["replica_id"] == "replica-1"
    assert record["first_request_service_seconds"] == 2.0
    assert record["first_request_client_seconds"] == pytest.approx(2.51, abs=0.05)
    assert record["total_seconds"] >= record["first_request_client_seconds"]
    assert record["process_to_listening_seconds"] >= 1.0
    assert record["listening_to_ready_seconds"] >= 1.9
    assert record["load_seconds"] == 1.5
    assert record["load_scope"] == "backend_load"
    assert record["exit_code"] == 0
    assert record["gpu_returned"] is True
    assert record["cache_state"] == "unknown"
    assert not runtime.children[0].killed
    assert runtime.posts[-1].endswith("/v1/drain")


def test_the_cache_label_needs_the_operator_flag_and_only_the_first_cycle() -> None:
    first = cycle(FakeRuntime(), settings=make_settings(after_reboot=True))
    second = cycle(FakeRuntime(), settings=make_settings(after_reboot=True), cycle=2)
    assert first["cache_state"] == "operator_asserted_after_reboot"
    assert second["cache_state"] == "unknown"


def test_the_receiver_key_form_follows_the_service_and_the_route() -> None:
    assert authorization("embedding", KEY, "/v1/embeddings") == f"Bearer {KEY}"
    assert authorization("vlm", KEY, "/v1/chat/completions") == f"Bearer {KEY}"
    assert authorization("sam3", KEY, "/v1/segment") == KEY
    assert authorization("editor", KEY, "/v1/edit") == KEY
    assert authorization("editor", KEY, IMAGES_EDIT_PATH) == f"Bearer {KEY}"


def test_every_keyed_request_carries_the_key_and_the_public_health_none() -> None:
    runtime = FakeRuntime()
    cycle(runtime, kind="sam3")
    assert {"Authorization": KEY} in runtime.headers_seen
    assert {} in runtime.headers_seen
    assert all(item in ({}, {"Authorization": KEY}) for item in runtime.headers_seen)


REFUSALS: list[tuple[str, dict[str, Any], str]] = [
    ("spawn", {"spawn_error": True}, "child_start_failed"),
    ("dies", {"dies_at": 101.0}, "child_exited_before_ready"),
    ("never_ready", {"ready_after": 10_000.0}, "startup_timeout"),
    ("info_status", {"info_status": 500}, "info_invalid"),
    ("info_shape", {"info_body_override": {"signals": {}}}, "info_invalid"),
    ("profile", {"published_sha": OTHER_SHA}, "profile_mismatch"),
    ("warm", {"total_before": 1, "last_before": 0.5}, "already_cold_measured"),
    ("probe_500", {"probe_status": 500}, "first_request_failed"),
    ("probe_302", {"probe_status": 302}, "first_request_failed"),
    ("probe_error", {"probe_error": ConnectionError}, "first_request_failed"),
    ("probe_timeout", {"probe_error": TimeoutError}, "request_timeout"),
    ("no_count", {"total_after": 0}, "measurement_missing"),
    ("two_counts", {"total_after": 2}, "measurement_missing"),
    ("no_seconds", {"service_seconds": None}, "info_invalid"),
    ("longer_than_request", {"service_seconds": 9.0}, "measurement_inconsistent"),
    ("replica", {"replica_ids": ("replica-1", "replica-2")}, "replica_changed"),
    ("drain_refused", {"drain_status": 401}, "drain_refused"),
    ("drain_hangs", {"drain_never_exits": True}, "drain_timeout"),
    ("exit_4", {"exit_code": 4}, "exit_status_nonzero"),
    ("not_reaped", {"reaped": False}, "child_not_reaped"),
    ("gpu_kept", {"gpu": ({0: 500}, {0: 4096})}, "gpu_not_returned"),
]


@pytest.mark.parametrize(("case", "knobs", "reason"), REFUSALS, ids=[r[0] for r in REFUSALS])
def test_a_cycle_that_cannot_prove_each_step_fails_with_a_fixed_reason(
    case: str, knobs: dict[str, Any], reason: str
) -> None:
    runtime = FakeRuntime(**knobs)
    with pytest.raises(HarnessError) as caught:
        cycle(runtime)
    assert caught.value.reason == reason
    # A failed cycle never leaves a child it started running.
    assert all(child.killed or child.poll() is not None for child in runtime.children)


@pytest.mark.parametrize(
    "knobs", [{"published_sha": OTHER_SHA}, {"total_before": 1, "last_before": 0.5}]
)
def test_a_service_of_another_profile_or_already_cold_measured_gets_no_first_request(
    knobs: dict[str, Any],
) -> None:
    runtime = FakeRuntime(**knobs)
    with pytest.raises(HarnessError):
        cycle(runtime)
    assert runtime.posts == []
    assert [child.killed for child in runtime.children] == [True]


def test_a_failed_cycle_before_the_drain_kills_only_the_recorded_child() -> None:
    runtime = FakeRuntime(probe_status=500)
    with pytest.raises(HarnessError):
        cycle(runtime)
    assert [child.killed for child in runtime.children] == [True]
    assert not any(url.endswith("/v1/drain") for url in runtime.posts)


def test_a_successful_cycle_is_not_killed() -> None:
    runtime = FakeRuntime()
    cycle(runtime)
    assert [child.killed for child in runtime.children] == [False]


def test_an_unobservable_gpu_is_recorded_as_unproven_not_returned() -> None:
    record = cycle(FakeRuntime(gpu=(None, None)))
    assert record["gpu_returned"] is None
    assert record["gpu_used_before_mib"] is None


def test_the_gpu_tolerance_is_the_operators_value() -> None:
    runtime = FakeRuntime(gpu=({0: 500}, {0: 700}))
    with pytest.raises(HarnessError):
        cycle(runtime, settings=make_settings(gpu_tolerance_mib=64))
    assert (
        cycle(FakeRuntime(gpu=({0: 500}, {0: 700})), settings=make_settings(gpu_tolerance_mib=200))[
            "gpu_returned"
        ]
        is True
    )


def test_the_runs_report_each_cycle_and_never_a_summary_statistic() -> None:
    runtime = FakeRuntime()
    report = run_harness(
        runtime,
        kind="embedding",
        argv=["x"],
        listener=LISTENER,
        key=KEY,
        probe=PROBE,
        expected_profile_sha256=SHA,
        settings=make_settings(cycles=3),
    )
    assert report["complete"] is True
    assert [item["cycle"] for item in report["cycles"]] == [1, 2, 3]
    assert report["pause_seconds"] == 7.0
    assert runtime.sleeps.count(7.0) == 2
    forbidden = {"mean", "median", "min", "max", "average", "p50", "p95"}
    assert not forbidden & set(report)
    assert all(not forbidden & set(item) for item in report["cycles"])
    assert report["probe"] == {
        "label": PROBE.label,
        "path": PROBE.path,
        "file_sha256": "c" * 64,
        "body_sha256": PROBE.body_sha256,
    }
    assert "body" not in json.dumps(report).replace("body_sha256", "")
    assert KEY not in json.dumps(report)


def test_the_first_failed_cycle_stops_the_run_and_marks_it_incomplete() -> None:
    runtime = FakeRuntime(service_seconds=9.0)
    report = run_harness(
        runtime,
        kind="embedding",
        argv=["x"],
        listener=LISTENER,
        key=KEY,
        probe=PROBE,
        expected_profile_sha256=SHA,
        settings=make_settings(cycles=3),
    )
    assert report["complete"] is False
    assert report["cycles"] == [
        {"cycle": 1, "status": "failed", "reason": "measurement_inconsistent"}
    ]
    assert runtime.spawned == 1


# What an attached gateway really publishes: it passes ``load=None``, so its recorder never opens
# a cold period and the keyed service-info reads zero counted cold starts and a null figure.
ATTACHED = {"total_after": 0, "service_seconds": None}


def test_an_attached_gateways_stopped_resident_exit_is_no_release_and_no_sample() -> None:
    """S5/S6: exit 5 is the gateway fronting a resident backend; only exit 0 is a release."""
    runtime = FakeRuntime(exit_code=DRAIN_STOPPED_RESIDENT_EXIT_STATUS, **ATTACHED)
    with pytest.raises(HarnessError) as caught:
        cycle(runtime)
    assert caught.value.reason == "stopped_resident"
    # The gateway was drained through the keyed route and exited on its own: nothing was killed,
    # and no GPU claim is made.
    assert [child.killed for child in runtime.children] == [False]
    assert runtime.posts[-1].endswith("/v1/drain")


def test_a_service_that_counted_no_cold_start_is_drained_and_never_killed() -> None:
    """Zero counted cold starts ends through the drain, so the exit status can say why."""
    runtime = FakeRuntime(**ATTACHED)
    with pytest.raises(HarnessError) as caught:
        cycle(runtime)
    assert caught.value.reason == "measurement_missing"
    assert [child.killed for child in runtime.children] == [False]
    assert runtime.posts[-1].endswith("/v1/drain")
    assert runtime.children[0].poll() == 0


def test_a_service_that_counted_no_cold_start_and_failed_its_drain_reports_the_exit() -> None:
    runtime = FakeRuntime(exit_code=4, **ATTACHED)
    with pytest.raises(HarnessError) as caught:
        cycle(runtime)
    assert caught.value.reason == "exit_status_nonzero"


def test_a_service_that_counted_no_cold_start_and_left_a_tree_reports_the_tree() -> None:
    runtime = FakeRuntime(reaped=False, **ATTACHED)
    with pytest.raises(HarnessError) as caught:
        cycle(runtime)
    assert caught.value.reason == "child_not_reaped"


def test_more_than_one_counted_cold_start_is_still_refused_before_the_drain() -> None:
    runtime = FakeRuntime(total_after=2)
    with pytest.raises(HarnessError) as caught:
        cycle(runtime)
    assert caught.value.reason == "measurement_missing"
    assert [child.killed for child in runtime.children] == [True]
    assert not any(url.endswith("/v1/drain") for url in runtime.posts)


def test_the_report_names_stopped_resident_and_never_a_measured_cold_start() -> None:
    runtime = FakeRuntime(exit_code=DRAIN_STOPPED_RESIDENT_EXIT_STATUS, **ATTACHED)
    report = run_harness(
        runtime,
        kind="vlm",
        argv=["x"],
        listener=LISTENER,
        key=KEY,
        probe=PROBE,
        expected_profile_sha256=SHA,
        settings=make_settings(cycles=3),
    )
    assert report["cycles"] == [
        {"cycle": 1, "status": "stopped_resident", "reason": "stopped_resident"}
    ]
    assert report["complete"] is False
    assert runtime.spawned == 1
    assert not any("seconds" in key for key in report["cycles"][0])


@pytest.mark.parametrize("code", [1, 2, 3, 4, 6, 255])
def test_every_other_nonzero_exit_stays_a_plain_failure(code: int) -> None:
    runtime = FakeRuntime(exit_code=code)
    with pytest.raises(HarnessError) as caught:
        cycle(runtime)
    assert caught.value.reason == "exit_status_nonzero"


@pytest.mark.parametrize(
    "override",
    [
        {"cycles": 0},
        {"cycles": True},
        {"cycles": 1.0},
        {"pause_seconds": -1.0},
        {"pause_seconds": math.nan},
        {"pause_seconds": math.inf},
        {"pause_seconds": True},
        {"startup_timeout_seconds": 0},
        {"request_timeout_seconds": -1},
        {"drain_timeout_seconds": math.nan},
        {"kill_timeout_seconds": 0},
        {"kill_timeout_seconds": -1.0},
        {"kill_timeout_seconds": math.inf},
        {"kill_timeout_seconds": True},
        {"gpu_tolerance_mib": -1},
        {"gpu_tolerance_mib": 1.5},
        {"after_reboot": 1},
    ],
)
def test_an_invalid_operator_value_is_refused(override: dict[str, Any]) -> None:
    with pytest.raises(HarnessError) as caught:
        make_settings(**override)
    assert caught.value.reason == "setup_refused"


def test_a_zero_pause_is_a_valid_operator_choice() -> None:
    assert make_settings(pause_seconds=0).pause_seconds == 0


ALL_FLAGS = {
    "--project-root": str(ROOT),
    "--config": "c.yaml",
    "--service": "dino",
    "--probe": "p.json",
    "--cycles": "3",
    "--pause-seconds": "60",
    "--startup-timeout-seconds": "300",
    "--request-timeout-seconds": "60",
    "--drain-timeout-seconds": "60",
    "--kill-timeout-seconds": "10",
    "--gpu-tolerance-mib": "64",
    "--clock-slack-seconds": "0.1",
    "--output": "runs/r.json",
}


@pytest.mark.parametrize(
    "flag",
    [
        "--pause-seconds",
        "--cycles",
        "--gpu-tolerance-mib",
        "--clock-slack-seconds",
        "--startup-timeout-seconds",
        "--request-timeout-seconds",
        "--drain-timeout-seconds",
        "--kill-timeout-seconds",
    ],
)
def test_every_measurement_value_is_a_required_flag_without_a_default(flag: str) -> None:
    full = dict(ALL_FLAGS)
    del full[flag]
    argv = [item for pair in full.items() for item in pair] + ["--confirm-live"]
    with pytest.raises(SystemExit) as caught:
        harness.main(argv)
    assert caught.value.code == 2


def test_nothing_starts_without_the_live_confirmation() -> None:
    assert harness.main([item for pair in ALL_FLAGS.items() for item in pair]) == 2


@pytest.mark.parametrize("name", ["dino", "ocr", "sam3", "vlm", "embedding", "editor"])
def test_the_serve_command_is_the_operators_entry_point(name: str) -> None:
    python = Path("/p/.venv/bin/python")
    command = serve_command(name, python, Path("/p"), Path("/p/c.yaml"), "sdxl")
    assert command[0] == str(python)
    assert "--config" in command
    assert command[command.index("--config") + 1] == str(Path("/p/c.yaml"))
    assert ("--service-id" in command) is (name == "editor")


def test_an_editor_without_a_service_id_and_an_unknown_kind_are_refused() -> None:
    for kind, service_id in (("editor", None), ("knowledge", None)):
        with pytest.raises(HarnessError):
            serve_command(kind, Path("p"), Path("r"), Path("c"), service_id)


PROFILES = [
    ("dino", "configs/services/dino.example.yaml", None),
    ("ocr", "configs/services/ocr.example.yaml", None),
    ("sam3", "configs/services/sam3.example.yaml", None),
    ("vlm", "configs/services/vlm.example.yaml", None),
    ("embedding", "configs/services/embedding.example.yaml", None),
    ("editor", "configs/services/editor-sdxl.example.yaml", "sdxl-editor"),
]


@pytest.mark.parametrize(("kind", "path", "service_id"), PROFILES, ids=[p[0] for p in PROFILES])
def test_every_committed_example_profile_yields_its_own_loopback_listener(
    kind: str, path: str, service_id: str | None
) -> None:
    resolved = load_profile(kind, Path(path), ROOT)
    try:
        listener = listener_of(kind, resolved, service_id)
    except HarnessError:
        pytest.fail(f"{path} has no listener the harness can reach")
    assert listener.host in {"127.0.0.1", "::1"}
    assert 1 <= listener.port <= 65_535
    assert listener.scheme in {"http", "https"}
    assert profile_identity_sha256(resolved.settings) == profile_identity_sha256(
        load_profile(kind, Path(path), ROOT).settings
    )


def test_the_origin_brackets_an_ipv6_host() -> None:
    assert Listener("http", "::1", 8000, None).origin == "http://[::1]:8000"
    assert Listener("https", "127.0.0.1", 8000, None).origin == "https://127.0.0.1:8000"


def test_an_unknown_editor_service_id_is_refused() -> None:
    resolved = load_profile("editor", Path("configs/services/editor-sdxl.example.yaml"), ROOT)
    for service_id in (None, "nope"):
        with pytest.raises(HarnessError):
            listener_of("editor", resolved, service_id)


def test_a_kind_without_a_listener_here_is_refused() -> None:
    resolved = load_profile("dino", Path("configs/services/dino.example.yaml"), ROOT)
    with pytest.raises(HarnessError):
        listener_of("knowledge", resolved, None)


def test_the_report_is_created_exclusively_under_runs(tmp_path: Path) -> None:
    (tmp_path / "runs").mkdir()
    report = {"schema": "x", "cycles": []}
    written = write_report(tmp_path, Path("runs/out.json"), report)
    assert json.loads(written.read_text(encoding="utf-8")) == report
    with pytest.raises(FileExistsError):
        write_report(tmp_path, Path("runs/out.json"), report)
    for outside in (Path("models/out.json"), Path("../out.json")):
        with pytest.raises(HarnessError) as caught:
            write_report(tmp_path, outside, report)
        assert caught.value.reason == "setup_refused"
    with pytest.raises(ValueError):
        write_report(tmp_path, Path("runs/nan.json"), {"x": math.nan})
    # A refused payload leaves no half-written file behind.
    assert not (tmp_path / "runs" / "nan.json").exists()


def test_the_report_path_is_validated_before_any_service_starts(tmp_path: Path) -> None:
    assert report_path(tmp_path, Path("runs/a/b.json")).is_relative_to(tmp_path.resolve())
    with pytest.raises(HarnessError):
        report_path(tmp_path, Path("elsewhere/b.json"))


def test_the_report_never_contains_the_receiver_key_even_on_disk(tmp_path: Path) -> None:
    (tmp_path / "runs").mkdir()
    report = run_harness(
        FakeRuntime(),
        kind="embedding",
        argv=["x"],
        listener=LISTENER,
        key=KEY,
        probe=PROBE,
        expected_profile_sha256=SHA,
        settings=make_settings(),
    )
    written = write_report(tmp_path, Path("runs/key.json"), report)
    assert KEY not in written.read_text(encoding="utf-8")


def graceful_seconds(block: Any) -> int:
    """The listener's graceful-shutdown seconds under either of its two profile spellings."""
    for name in ("graceful_shutdown_seconds", "server_graceful_shutdown_seconds"):
        if hasattr(block, name):
            return int(getattr(block, name))
    raise AssertionError("listener block has no graceful-shutdown value")


@pytest.mark.parametrize(("kind", "path", "service_id"), PROFILES, ids=[p[0] for p in PROFILES])
def test_the_shutdown_deadline_is_the_profiles_own_drain_plus_graceful_budget(
    kind: str, path: str, service_id: str | None
) -> None:
    resolved = load_profile(kind, Path(path), ROOT)
    bounds = owned_bounds(kind, resolved, service_id, make_settings())
    drain = resolved.settings.scaling.drain_deadline_seconds
    graceful = graceful_seconds(harness._listener_block(kind, resolved.settings, service_id))
    assert drain is not None
    assert drain >= 1
    assert graceful >= 1
    assert bounds.shutdown_seconds == drain + graceful
    assert bounds.startup_seconds == 30.0
    assert bounds.kill_seconds == 10.0


def test_the_startup_and_kill_deadlines_follow_the_operators_flags() -> None:
    resolved = load_profile("dino", Path("configs/services/dino.example.yaml"), ROOT)
    bounds = owned_bounds(
        "dino",
        resolved,
        None,
        make_settings(startup_timeout_seconds=111.0, kill_timeout_seconds=7.0),
    )
    assert (bounds.startup_seconds, bounds.kill_seconds) == (111.0, 7.0)


@pytest.mark.parametrize("drain", [None, 0])
def test_a_profile_without_a_stop_budget_is_refused(drain: int | None) -> None:
    resolved = load_profile("dino", Path("configs/services/dino.example.yaml"), ROOT)
    scaling = resolved.settings.scaling.model_copy(update={"drain_deadline_seconds": drain})
    changed = replace(resolved, settings=resolved.settings.model_copy(update={"scaling": scaling}))
    with pytest.raises(HarnessError) as caught:
        owned_bounds("dino", changed, None, make_settings())
    assert caught.value.reason == "setup_refused"


@pytest.mark.parametrize("drain", [10**9, 10**400])
def test_a_drain_deadline_beyond_the_platform_wait_limit_reaches_the_harness_capped(
    drain: int,
) -> None:
    """The drain deadline has no source ceiling; ``float(10**400)`` would overflow."""

    resolved = load_profile("dino", Path("configs/services/dino.example.yaml"), ROOT)
    scaling = resolved.settings.scaling.model_copy(update={"drain_deadline_seconds": drain})
    changed = replace(resolved, settings=resolved.settings.model_copy(update={"scaling": scaling}))
    bounds = owned_bounds("dino", changed, None, make_settings())
    assert bounds.shutdown_seconds == WAIT_PLATFORM_MAX_SECONDS


def test_a_profile_without_a_graceful_shutdown_value_is_refused() -> None:
    resolved = load_profile("dino", Path("configs/services/dino.example.yaml"), ROOT)
    api = resolved.settings.dino.api.model_copy(update={"server_graceful_shutdown_seconds": 0})
    dino = resolved.settings.dino.model_copy(update={"api": api})
    changed = replace(resolved, settings=resolved.settings.model_copy(update={"dino": dino}))
    with pytest.raises(HarnessError):
        owned_bounds("dino", changed, None, make_settings())


@pytest.mark.parametrize(
    "values", [(0, 1, 1), (1, 0, 1), (1, 1, 0), (-1, 1, 1), (math.nan, 1, 1), (1, math.inf, 1)]
)
def test_invalid_owned_deadlines_are_refused(values: tuple[float, float, float]) -> None:
    with pytest.raises(HarnessError):
        OwnedBounds(*values)


class Recorder:
    """Labelled test double for the owned-process helpers; records the deadlines it receives."""

    calls: list[dict[str, Any]]

    def __init__(self) -> None:
        self.calls = []


def test_the_windows_launch_receives_the_derived_cleanup_deadline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recorder = Recorder()

    class Process:
        pid = 1

    class Job:
        def spawn_project_python(self, **kwargs: Any) -> Process:
            recorder.calls.append(kwargs)
            return Process()

        def close(self) -> None: ...

        def process_ids(self) -> tuple[int, ...]:
            return ()

    monkeypatch.setattr("image_correction.sam3_process_ownership.WindowsJob", Job)
    runtime = SystemRuntime(tmp_path, True, OwnedBounds(11.0, 22.0, 3.0), 4.0)
    child = runtime._spawn_windows(["python"], {})
    assert recorder.calls[0]["cleanup_timeout_seconds"] == 25.0
    assert child.pid == 1
    assert child.tree_reaped() is True


def test_the_linux_launch_receives_each_derived_deadline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recorder = Recorder()

    class Owned:
        pid = 2
        cleanup_verified = True

    class Spawner:
        @classmethod
        def spawn(cls, **kwargs: Any) -> Owned:
            recorder.calls.append(kwargs)
            return Owned()

    monkeypatch.setattr("image_correction.linux_process_ownership.LinuxOwnedProcess", Spawner)
    runtime = SystemRuntime(tmp_path, True, OwnedBounds(11.0, 22.0, 3.0), 4.0)
    child = runtime._spawn_linux(["python"], {})
    call = recorder.calls[0]
    assert (call["startup_timeout_seconds"], call["shutdown_seconds"], call["kill_seconds"]) == (
        11.0,
        22.0,
        3.0,
    )
    assert child.tree_reaped() is True


def test_no_deadline_is_hard_coded_in_the_live_runtime() -> None:
    source = Path(harness.__file__).read_text(encoding="utf-8")
    for literal in ("30.0", "timeout=30", "child.wait(5", "kill_seconds=10", "shutdown_seconds=30"):
        assert literal not in source


MUTATIONS: list[tuple[str, Any]] = [
    ("published_sha", {"published_sha": OTHER_SHA}),
    ("replica", {"replica_ids": ("r-a", "r-b")}),
    ("total_after", {"total_after": 2}),
    ("total_after_zero", {"total_after": 0}),
    ("total_before", {"total_before": 1, "last_before": 0.1}),
    ("seconds_over_client", {"service_seconds": 60.0}),
    ("probe_status", {"probe_status": 503}),
    ("drain_status", {"drain_status": 500}),
    ("exit_code", {"exit_code": 3}),
    ("reaped", {"reaped": False}),
]


@given(
    index=st.integers(min_value=0, max_value=len(MUTATIONS) - 1),
    request_seconds=st.floats(min_value=0.5, max_value=50.0),
)
def test_property_a_record_is_accepted_only_when_every_bound_field_matches(
    index: int, request_seconds: float
) -> None:
    clean = FakeRuntime(request_seconds=request_seconds, service_seconds=0.25)
    record = cycle(clean)
    assert record["profile_sha256"] == SHA
    assert record["first_request_service_seconds"] == 0.25
    assert record["first_request_client_seconds"] >= record["first_request_service_seconds"]
    knobs = {"request_seconds": request_seconds, "service_seconds": 0.25, **MUTATIONS[index][1]}
    with pytest.raises(HarnessError):
        cycle(FakeRuntime(**knobs))


# --- S6 fix round 1 ----------------------------------------------------------------------------
# Bug classes: transport timeouts are not ``TimeoutError`` (any HTTP family), a cycle that does not
# finish discards the finished ones, ownership handles outlive their cycle, tool output parsed
# outside its guard, a size bound that only applies after buffering.

TRANSPORT_TIMEOUTS: list[type[BaseException]] = [
    TimeoutError,
    httpx.ReadTimeout,
    httpx.ConnectTimeout,
    httpx.WriteTimeout,
    httpx.PoolTimeout,
    httpx2.ReadTimeout,
    httpx2.ConnectTimeout,
    httpx2.WriteTimeout,
    httpx2.PoolTimeout,
]


@pytest.mark.parametrize("error", TRANSPORT_TIMEOUTS, ids=lambda e: f"{e.__module__}.{e.__name__}")
def test_a_transport_timeout_of_any_http_family_is_a_request_timeout(
    error: type[BaseException],
) -> None:
    assert is_request_timeout(error("slow"))
    with pytest.raises(HarnessError) as caught:
        cycle(FakeRuntime(probe_error=error))
    assert caught.value.reason == "request_timeout"
    with pytest.raises(HarnessError) as drain:
        cycle(FakeRuntime(drain_error=error))
    assert drain.value.reason == "drain_timeout"


@pytest.mark.parametrize(
    "error", [ConnectionError, httpx.ConnectError, httpx.ReadError, httpx2.ConnectError, ValueError]
)
def test_a_transport_failure_that_is_no_timeout_stays_a_plain_failure(
    error: type[BaseException],
) -> None:
    assert not is_request_timeout(error("down"))
    with pytest.raises(HarnessError) as caught:
        cycle(FakeRuntime(probe_error=error))
    assert caught.value.reason == "first_request_failed"
    with pytest.raises(HarnessError) as drain:
        cycle(FakeRuntime(drain_error=error))
    assert drain.value.reason == "drain_refused"


def test_the_live_post_lets_the_real_transport_timeout_reach_the_classification(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("no answer", request=request)

    runtime = live_runtime(monkeypatch, tmp_path, handler)
    with pytest.raises(httpx.TimeoutException) as caught:
        runtime.post("http://127.0.0.1:9/x", {}, b"{}", "application/json", 1.0)
    assert is_request_timeout(caught.value)


def test_no_except_clause_in_the_harness_names_only_the_builtin_timeout() -> None:
    """A handler for the builtin alone would pass an ``httpx`` timeout on as a generic failure."""
    source = Path(harness.__file__).read_text(encoding="utf-8")
    assert "except TimeoutError" not in source


def test_an_unexpected_exception_ends_the_run_with_the_finished_cycles_kept() -> None:
    runtime = FakeRuntime(gpu_error=RuntimeError, gpu_error_after_reads=2)
    report = run_harness(
        runtime,
        kind="embedding",
        argv=["x"],
        listener=LISTENER,
        key=KEY,
        probe=PROBE,
        expected_profile_sha256=SHA,
        settings=make_settings(cycles=3),
    )
    assert [item["status"] for item in report["cycles"]] == ["measured", "failed"]
    assert report["cycles"][1] == {"cycle": 2, "status": "failed", "reason": "unexpected_error"}
    assert report["complete"] is False and report["interrupted"] is False
    assert runtime.spawned == 1


def test_an_interrupt_keeps_the_finished_cycles_kills_the_running_child_and_marks_the_report() -> (
    None
):
    runtime = FakeRuntime(probe_error=KeyboardInterrupt, probe_error_from_spawn=2)
    report = run_harness(
        runtime,
        kind="embedding",
        argv=["x"],
        listener=LISTENER,
        key=KEY,
        probe=PROBE,
        expected_profile_sha256=SHA,
        settings=make_settings(cycles=3),
    )
    assert [item["status"] for item in report["cycles"]] == ["measured", "failed"]
    assert report["cycles"][1]["reason"] == "interrupted"
    assert report["interrupted"] is True and report["complete"] is False
    assert [child.killed for child in runtime.children] == [False, True]
    assert all(child.closed == 1 for child in runtime.children)


def test_an_interrupt_during_the_pause_between_cycles_marks_the_report_without_a_failed_cycle() -> (
    None
):
    class Interrupted(FakeRuntime):
        def sleep(self, seconds: float) -> None:
            if seconds == 7.0:
                raise KeyboardInterrupt
            super().sleep(seconds)

    report = run_harness(
        Interrupted(),
        kind="embedding",
        argv=["x"],
        listener=LISTENER,
        key=KEY,
        probe=PROBE,
        expected_profile_sha256=SHA,
        settings=make_settings(cycles=3),
    )
    assert [item["status"] for item in report["cycles"]] == ["measured"]
    assert report["interrupted"] is True and report["complete"] is False


def test_a_clean_run_is_not_marked_interrupted() -> None:
    report = run_harness(
        FakeRuntime(),
        kind="embedding",
        argv=["x"],
        listener=LISTENER,
        key=KEY,
        probe=PROBE,
        expected_profile_sha256=SHA,
        settings=make_settings(cycles=1),
    )
    assert report["interrupted"] is False and report["complete"] is True


class HardwareInterrupted(FakeRuntime):
    def hardware(self) -> dict[str, Any]:
        raise KeyboardInterrupt


def test_an_interrupt_during_the_hardware_query_still_returns_every_finished_cycle() -> None:
    report = run_harness(
        HardwareInterrupted(),
        kind="embedding",
        argv=["x"],
        listener=LISTENER,
        key=KEY,
        probe=PROBE,
        expected_profile_sha256=SHA,
        settings=make_settings(cycles=2),
    )
    assert [item["status"] for item in report["cycles"]] == ["measured", "measured"]
    assert report["interrupted"] is True
    assert report["hardware"] == {}


def run_main_with(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, runtime: FakeRuntime
) -> tuple[int, Path]:
    """``main`` end to end with the profile, probe and runtime replaced by labelled doubles."""
    venv = tmp_path / ".venv"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    (tmp_path / "c.yaml").write_text("x: 1\n", encoding="utf-8")
    monkeypatch.setattr(sys, "prefix", str(venv))
    monkeypatch.setattr(harness, "load_profile", lambda *args: SimpleNamespace(settings={}))
    monkeypatch.setattr(
        harness, "listener_of", lambda *args: Listener("http", "127.0.0.1", 9, None)
    )
    monkeypatch.setattr(harness, "read_probe", lambda *args: PROBE)
    monkeypatch.setattr(harness, "owned_bounds", lambda *args: OwnedBounds(1.0, 1.0, 1.0))
    monkeypatch.setattr(harness, "serve_command", lambda *args: ["x"])
    monkeypatch.setattr(harness, "profile_identity_sha256", lambda settings: SHA)
    monkeypatch.setattr(harness, "SystemRuntime", lambda *args: runtime)
    flags = {**ALL_FLAGS, "--project-root": str(tmp_path), "--config": str(tmp_path / "c.yaml")}
    argv = [item for pair in flags.items() for item in pair] + ["--confirm-live"]
    return harness.main(argv), tmp_path / "runs" / "r.json"


@pytest.mark.parametrize(
    ("runtime", "statuses"),
    [
        (
            FakeRuntime(probe_error=KeyboardInterrupt, probe_error_from_spawn=2),
            ["measured", "failed"],
        ),
        (HardwareInterrupted(), ["measured", "measured", "measured"]),
    ],
    ids=["during_a_cycle", "during_the_hardware_query"],
)
def test_an_interrupted_run_writes_the_partial_report_and_exits_130(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, runtime: FakeRuntime, statuses: list[str]
) -> None:
    status, report_file = run_main_with(monkeypatch, tmp_path, runtime)
    assert status == 130
    report = json.loads(report_file.read_text(encoding="utf-8"))
    assert report["interrupted"] is True
    assert [item["status"] for item in report["cycles"]] == statuses


def test_a_clean_run_through_main_exits_zero_and_writes_the_report(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    status, report_file = run_main_with(monkeypatch, tmp_path, FakeRuntime())
    assert status == 0
    assert json.loads(report_file.read_text(encoding="utf-8"))["interrupted"] is False


def test_a_refusing_owner_cannot_replace_the_reason_of_a_failed_cycle() -> None:
    class Latched(FakeChild):
        def kill(self) -> None:
            raise RuntimeError("owner latched")

    class Runtime(FakeRuntime):
        def spawn(self, argv: Sequence[str]) -> FakeChild:
            self.spawned += 1
            child = Latched(self)
            self.children.append(child)
            self._started = self.now
            return child

    with pytest.raises(HarnessError) as caught:
        cycle(Runtime(probe_status=500))
    assert caught.value.reason == "first_request_failed"


@pytest.mark.parametrize(
    "knobs",
    [
        {},
        {"probe_status": 500},
        {"exit_code": 4},
        {"exit_code": DRAIN_STOPPED_RESIDENT_EXIT_STATUS, **ATTACHED},
        {"reaped": False},
        {"dies_at": 101.0},
        {"ready_after": 10_000.0},
        {"drain_never_exits": True},
    ],
    ids=["measured", "probe_500", "exit_4", "exit_5", "not_reaped", "dies", "never_ready", "hangs"],
)
def test_every_cycle_exit_path_closes_the_ownership_handles_of_its_child(
    knobs: dict[str, Any],
) -> None:
    runtime = FakeRuntime(**knobs)
    with contextlib.suppress(HarnessError):
        cycle(runtime)
    assert [child.closed for child in runtime.children] == [1]


def test_a_multi_cycle_run_closes_each_childs_handles_once_and_holds_none_afterwards() -> None:
    runtime = FakeRuntime()
    run_harness(
        runtime,
        kind="embedding",
        argv=["x"],
        listener=LISTENER,
        key=KEY,
        probe=PROBE,
        expected_profile_sha256=SHA,
        settings=make_settings(cycles=3),
    )
    assert [child.closed for child in runtime.children] == [1, 1, 1]


def test_a_handle_that_refuses_to_close_refuses_the_cycle() -> None:
    runtime = FakeRuntime(close_error=True)
    with pytest.raises(HarnessError, match="child_cleanup_failed"):
        cycle(runtime)
    assert runtime.children[0].closed == 1


def test_the_job_child_closes_the_process_and_the_job_even_when_the_first_fails() -> None:
    closed: list[str] = []

    class Process:
        pid = 7

        def close(self) -> None:
            closed.append("process")
            raise RuntimeError("process cleanup")

    class Job:
        def close(self) -> None:
            closed.append("job")

    child = harness._JobChild(Job(), Process())
    with pytest.raises(RuntimeError):
        child.close()
    assert closed == ["process", "job"]


def test_the_linux_child_closes_its_owner() -> None:
    closed: list[str] = []

    class Owned:
        pid = 8

        def close(self) -> None:
            closed.append("owner")

    harness._LinuxChild(Owned()).close()
    assert closed == ["owner"]


def completed(stdout: bytes) -> Any:
    return subprocess.CompletedProcess(args=["nvidia-smi"], returncode=0, stdout=stdout, stderr=b"")


def smi_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, outcome: Any) -> SystemRuntime:
    def run(*args: Any, **kwargs: Any) -> Any:
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(harness.subprocess, "run", run)
    return SystemRuntime(tmp_path, True, OwnedBounds(1.0, 1.0, 1.0), 4.0)


def test_the_gpu_query_reads_each_device_and_skips_blank_lines(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = smi_runtime(monkeypatch, tmp_path, completed(b"0, 512\n\n1, 7\n  \n"))
    assert runtime.gpu_used_mib() == {0: 512, 1: 7}


@pytest.mark.parametrize(
    "text",
    [
        b"0, [N/A]\n",
        b"WARNING: infoROM is corrupted\n",
        b"0\n",
        b"a, b\n",
        b"0, 1, 2\n",
        b"\xff\xfe\n",
    ],
)
def test_unparseable_gpu_output_is_a_typed_refusal_not_a_crash(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: bytes
) -> None:
    runtime = smi_runtime(monkeypatch, tmp_path, completed(text))
    with pytest.raises(HarnessError) as caught:
        runtime.gpu_used_mib()
    assert caught.value.reason == "gpu_unreadable"


@pytest.mark.parametrize(
    "failure", [FileNotFoundError("nvidia-smi"), subprocess.TimeoutExpired("nvidia-smi", 4.0)]
)
def test_a_missing_or_stuck_nvidia_smi_is_an_unobservable_gpu_not_a_refusal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: BaseException
) -> None:
    assert smi_runtime(monkeypatch, tmp_path, failure).gpu_used_mib() is None


def test_an_unreadable_gpu_ends_the_run_with_the_fixed_reason_and_keeps_finished_cycles() -> None:
    class Unreadable(FakeRuntime):
        def gpu_used_mib(self) -> dict[int, int] | None:
            if self.spawned >= 1 and self._gpu_reads >= 2:
                raise HarnessError("gpu_unreadable")
            return super().gpu_used_mib()

    report = run_harness(
        Unreadable(),
        kind="embedding",
        argv=["x"],
        listener=LISTENER,
        key=KEY,
        probe=PROBE,
        expected_profile_sha256=SHA,
        settings=make_settings(cycles=3),
    )
    assert [item["status"] for item in report["cycles"]] == ["measured", "failed"]
    assert report["cycles"][1]["reason"] == "gpu_unreadable"


def live_runtime(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    handler: Callable[[httpx.Request], httpx.Response],
) -> SystemRuntime:
    runtime = SystemRuntime(tmp_path, True, OwnedBounds(1.0, 1.0, 1.0), 4.0)
    monkeypatch.setattr(
        runtime, "_client", lambda timeout: httpx.Client(transport=httpx.MockTransport(handler))
    )
    return runtime


def test_the_service_info_read_stops_at_the_byte_bound_without_buffering_the_rest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pulled: list[int] = []
    chunk = b"x" * 65_536

    def body() -> Any:
        for index in range(1_000):
            pulled.append(index)
            yield chunk

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body())

    runtime = live_runtime(monkeypatch, tmp_path, handler)
    status, document = runtime.get("http://127.0.0.1:9/v1/service-info", {}, 1.0)
    assert (status, document) == (200, None)
    # 262,144 bytes is four chunks; the fifth crosses the bound and the read stops there.
    assert len(pulled) <= 6


@pytest.mark.parametrize("coding", ["gzip", "deflate", "br", "gzip, identity", "GZIP"])
def test_a_compressed_service_info_answer_is_refused_before_one_body_byte_is_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, coding: str
) -> None:
    # A real gzip bomb: 8 MiB of zeros in a few KiB on the wire. Decoding it is what the bound
    # must prevent, so the body must never be pulled at all.
    bomb = gzip.compress(b"\0" * (8 * 1024 * 1024))
    assert len(bomb) < 16_384
    pulled: list[int] = []
    requested: list[str | None] = []

    def body() -> Any:
        for start in range(0, len(bomb), 1_024):
            pulled.append(start)
            yield bomb[start : start + 1_024]

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.headers.get("accept-encoding"))
        return httpx.Response(200, headers={"Content-Encoding": coding}, content=body())

    runtime = live_runtime(monkeypatch, tmp_path, handler)
    status, document = runtime.get(
        "http://127.0.0.1:9/v1/service-info", {"accept-encoding": "gzip", "X-Api-Key": "k"}, 1.0
    )
    assert (status, document) == (200, None)
    assert pulled == []
    # The caller's own coding header is replaced, never sent next to ``identity``.
    assert requested == ["identity"]


def test_an_identity_coded_service_info_answer_is_read_as_before(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = live_runtime(
        monkeypatch,
        tmp_path,
        lambda request: httpx.Response(
            200, headers={"Content-Encoding": "Identity"}, json={"signals": {}}
        ),
    )
    assert runtime.get("http://127.0.0.1:9/v1/service-info", {}, 1.0) == (200, {"signals": {}})


def test_the_service_info_read_returns_a_bounded_document_and_refuses_a_malformed_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    good = live_runtime(
        monkeypatch, tmp_path, lambda request: httpx.Response(200, json={"signals": {}})
    )
    assert good.get("http://127.0.0.1:9/v1/service-info", {}, 1.0) == (200, {"signals": {}})
    for content in (b"not json", b"\xff\xfe", b"[" * 10_000):
        bad = live_runtime(
            monkeypatch, tmp_path, lambda request, c=content: httpx.Response(200, content=c)
        )
        assert bad.get("http://127.0.0.1:9/v1/service-info", {}, 1.0) == (200, None)
