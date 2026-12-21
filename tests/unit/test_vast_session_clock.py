"""Offline tests of the original Vast rental epoch and its work cutoff."""

from __future__ import annotations

import json
import subprocess
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction import vast_host as host

ROOT = Path(__file__).resolve().parents[2]
L40S = ROOT / "configs/vast/l40s-host.json"
RTX5090 = ROOT / "configs/vast/rtx5090-host.json"
NOW = 1_700_000_000


def _clock(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    clock = SimpleNamespace(
        wall=float(NOW), mono=30_000.0, boot_id="00112233-4455-6677-8899-aabbccddeeff"
    )
    monkeypatch.setattr(
        host, "time", SimpleNamespace(time=lambda: clock.wall, monotonic=lambda: clock.mono)
    )
    monkeypatch.setattr(host, "_boot_seconds", lambda: clock.mono)
    monkeypatch.setattr(host, "_boot_identity", lambda: clock.boot_id)
    return clock


def _stage(root: Path, epoch: int, *extra: str) -> int:
    return host.main(
        ["session-start", "--project-root", str(root), "--rental-start-epoch", str(epoch), *extra]
    )


def _plan(root: Path, *extra: str, profile: Path = L40S) -> int:
    return host.main(
        [
            "run-plan",
            "--project-root",
            str(root),
            "--host-profile",
            str(profile),
            "--only",
            "preflight",
            *extra,
        ]
    )


@given(elapsed=st.integers(min_value=1, max_value=60_000), shift=st.integers(1, 60_000))
@settings(suppress_health_check=(HealthCheck.function_scoped_fixture,))
def test_staged_origin_only_accepts_the_exact_epoch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, elapsed: int, shift: int
) -> None:
    _clock(monkeypatch)
    marker = tmp_path / host.SESSION_START_FILE
    marker.unlink(missing_ok=True)
    origin = NOW - elapsed
    assert _stage(tmp_path, origin) == 0
    recorded = marker.read_bytes()
    assert _stage(tmp_path, origin) == 0
    assert _stage(tmp_path, origin, "--verify") == 0
    assert _stage(tmp_path, origin - shift) == 2
    assert _stage(tmp_path, origin + min(elapsed, shift)) == 2
    assert marker.read_bytes() == recorded


@pytest.mark.parametrize(
    "content",
    [None, b"1700000000\n", b"", b"vast-rental-origin-v1 1700000001\n", b"x" * 128],
)
def test_live_gate_refuses_absent_legacy_and_invalid_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: bytes | None
) -> None:
    _clock(monkeypatch)
    marker = tmp_path / host.SESSION_START_FILE
    if content is not None:
        marker.parent.mkdir(parents=True)
        marker.write_bytes(content)
    assert _plan(tmp_path) == 2
    assert not (tmp_path / "runs").exists()
    observed = marker.read_bytes() if marker.exists() else None
    assert observed == content


def test_dry_run_ignores_a_corrupt_marker_and_never_queries_a_gpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    marker = tmp_path / host.SESSION_START_FILE
    marker.parent.mkdir(parents=True)
    marker.write_bytes(b"invalid")

    def unexpected_query() -> None:
        pytest.fail("offline planning attempted a live GPU query")

    monkeypatch.setattr(host, "query_gpus", unexpected_query)
    assert _plan(tmp_path, "--dry-run") == 0
    assert "preflight: dry_run:" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()
    assert marker.read_bytes() == b"invalid"


def test_live_gate_counts_setup_and_keeps_an_expired_epoch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = _clock(monkeypatch)
    origin = NOW - 30 * 60
    assert _stage(tmp_path, origin) == 0
    clock.wall += (480 - 30) * 60
    clock.mono += (480 - 30) * 60
    assert _stage(tmp_path, int(clock.wall)) == 2
    assert _plan(tmp_path, "--physical-mib", "46068", "--run-id", "expiry") == 3
    report = json.loads((tmp_path / "runs/vast/expiry/plan-report.json").read_bytes())
    assert report["elapsed_minutes_at_end"] == 480
    assert report["results"][0]["outcome"] == "not_run"
    assert report["results"][0]["reason"].startswith("deadline:")

    (tmp_path / host.SESSION_START_FILE).unlink()
    profile = host.load_host_profile(L40S)
    with pytest.raises(host.VastHostError, match="marker is missing"):
        host._plan_deadline(profile, tmp_path, host.SESSION_START_FILE, 480.0)


def test_live_gate_refuses_an_alternate_path_or_a_mismatched_expected_origin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clock(monkeypatch)
    assert _stage(tmp_path, NOW - 60) == 0
    alternative = tmp_path / "alternative"
    alternative.write_bytes((tmp_path / host.SESSION_START_FILE).read_bytes())
    assert _plan(tmp_path, "--session-start-file", alternative.name) == 2
    assert _plan(tmp_path, "--rental-start-epoch", str(NOW)) == 2
    assert not (tmp_path / "runs").exists()


def test_live_gate_keeps_the_origin_requirement_on_a_profile_alias(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clock(monkeypatch)
    alias = tmp_path / "profile.json"
    profile = json.loads(L40S.read_bytes())
    profile["host_id"] = "local-profile-alias"
    alias.write_text(json.dumps(profile), encoding="utf-8")
    assert _plan(tmp_path, profile=alias) == 2
    assert not (tmp_path / "runs").exists()


def test_staging_refuses_to_start_inside_the_finish_reserve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _clock(monkeypatch)
    origin = NOW - (480 - 20) * 60
    assert _stage(tmp_path, origin, "--host-profile", str(L40S)) == 2
    assert not (tmp_path / host.SESSION_START_FILE).exists()


def test_matching_staging_replay_refuses_exact_cutoff_but_read_only_proof_remains(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clock = _clock(monkeypatch)
    work_seconds = (480 - 20) * 60
    origin = NOW - work_seconds + 1
    profile = ("--host-profile", str(L40S))
    assert _stage(tmp_path, origin, *profile) == 0
    marker = tmp_path / host.SESSION_START_FILE
    original = marker.read_bytes()
    assert _stage(tmp_path, origin, *profile) == 0
    capsys.readouterr()

    clock.mono += 1
    assert _stage(tmp_path, origin, *profile) == 2
    failure = capsys.readouterr()
    assert "cutoff was reached" in failure.err and not failure.out
    assert _stage(tmp_path, origin, *profile, "--verify") == 0
    assert json.loads(capsys.readouterr().out) == {
        "rental_start_epoch": origin,
        "elapsed_seconds": work_seconds,
    }
    assert marker.read_bytes() == original


def test_missing_origin_behavior_stays_compatible_for_the_secondary_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _clock(monkeypatch)
    assert (
        host.main(
            [
                "deadline-check",
                "--project-root",
                str(tmp_path),
                "--host-profile",
                str(RTX5090),
                "--step",
                "preflight",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["status"] == "ok"


def test_strict_work_budget_uses_monotonic_elapsed_after_wall_clock_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = _clock(monkeypatch)
    assert _stage(tmp_path, NOW - 120) == 0
    profile = host.load_host_profile(L40S)
    guard = host._plan_deadline(profile, tmp_path, host.SESSION_START_FILE, 45.0)
    assert guard.elapsed_minutes() == 2.0
    clock.wall -= 180
    clock.mono += 60
    assert guard.elapsed_minutes() == 3.0
    assert guard.work_remaining_seconds() == 22.0 * 60


def test_new_host_phase_cannot_reopen_an_expired_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = _clock(monkeypatch)
    profile = host.load_host_profile(L40S)
    assert _stage(tmp_path, NOW - 457 * 60) == 0
    first = host._plan_deadline(profile, tmp_path, None, 480.0)
    clock.mono += 4 * 60
    clock.wall -= 6 * 60
    reopened = host._plan_deadline(profile, tmp_path, None, 480.0)
    assert reopened.work_remaining_seconds() == first.work_remaining_seconds() == -60
    clock.boot_id = "00112233-4455-6677-8899-aabbccddee00"
    with pytest.raises(host.VastHostError, match="boot continuity"):
        host._plan_deadline(profile, tmp_path, None, 480.0)


def test_normal_scrub_preserves_original_rental_authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = _clock(monkeypatch)
    epoch = NOW - 30 * 60
    assert _stage(tmp_path, epoch) == 0
    temporary = tmp_path / ".tmp"
    temporary.mkdir()
    (temporary / "ordinary-state").touch()
    marker = tmp_path / host.SESSION_START_FILE
    original = marker.read_bytes()
    assert host.main(["scrub", "--project-root", str(tmp_path), "--path", ".tmp"]) == 0
    assert not temporary.exists()
    clock.mono += 450 * 60
    clock.wall += 450 * 60
    assert _stage(tmp_path, epoch, "--verify") == 0
    assert _stage(tmp_path, int(clock.wall), "--host-profile", str(L40S)) == 2
    assert marker.read_bytes() == original


def test_rental_marker_refuses_a_location_resolving_into_scrub_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _clock(monkeypatch)
    resolve = host.resolve_in_root

    def resolve_marker(root: Path, relative: str) -> Path:
        if relative == host.SESSION_START_FILE:
            return root / ".tmp" / "rental-origin"
        return resolve(root, relative)

    monkeypatch.setattr(host, "resolve_in_root", resolve_marker)
    assert _stage(tmp_path, NOW) == 2
    assert "outside the runtime scrub roots" in capsys.readouterr().err
    assert not (tmp_path / ".tmp").exists()


def test_stage_anchor_counts_controller_age_and_host_transit_without_synchronized_wall_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = _clock(monkeypatch)
    earlier_sample = f"{clock.boot_id}:{int((clock.mono - 8) * 1000)}"
    args = ("--minimum-rental-elapsed-seconds", "1800", "--rental-boot-sample", earlier_sample)
    assert _stage(tmp_path, NOW - 2, *args) == 0
    guard = host._plan_deadline(host.load_host_profile(L40S), tmp_path, None, 480.0)
    assert guard.elapsed_minutes() * 60 == pytest.approx(1808)
    assert _stage(tmp_path, NOW - 2, *args[:-1], "invalid") == 2
    (tmp_path / host.SESSION_START_FILE).unlink()
    assert _stage(tmp_path, NOW - 2, *args[:-1], earlier_sample.replace("ddeeff", "ddee00")) == 2
    assert not (tmp_path / host.SESSION_START_FILE).exists()


def test_holder_watch_stops_the_unready_server_at_the_absolute_cutoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = _clock(monkeypatch)
    assert _stage(tmp_path, NOW) == 0
    started_at = clock.mono
    stopped: list[int] = []
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock.mono += seconds
        clock.wall -= seconds

    def stop(pid: int, **kwargs: object) -> None:
        stopped.append(pid)

    def watcher(**kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(
            start=lambda: None,
            stop=lambda: None,
            join=lambda timeout: None,
            peak_mib=0,
            overrun_mib=None,
        )

    monkeypatch.setattr(host.time, "sleep", sleep, raising=False)
    monkeypatch.setattr(host, "stop_group_by_pid", stop)
    monkeypatch.setattr(host, "VramWatcher", watcher)
    monkeypatch.setattr(
        host, "_physical_mib", lambda *_: pytest.fail("inventory blocks the watcher")
    )
    monkeypatch.setattr(host, "_pid_alive", lambda pid: clock.mono - started_at < 10)
    assert (
        host.main(
            [
                "watch",
                "--project-root",
                str(tmp_path),
                "--host-profile",
                str(L40S),
                "--cap-bytes",
                "45000000000",
                "--pid",
                "321",
                "--hold-deadline-epoch",
                str(NOW + 1),
            ]
        )
        == 3
    )
    assert stopped == [321]
    assert sum(sleeps) == 1.0


@pytest.mark.parametrize("parallel_group", [None, "fetch"])
@pytest.mark.parametrize(
    ("step_timeout", "launch_seconds", "expected"),
    [(2.0, 2.0, 8.0), (0.12, 2.0, 5.2), (2.0, 11.0, None)],
)
def test_actual_process_wait_is_bounded_after_launch_and_preserves_stop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    parallel_group: str | None,
    step_timeout: float,
    launch_seconds: float,
    expected: float | None,
) -> None:
    clock = _clock(monkeypatch)
    profile = host.load_host_profile(L40S)
    step = replace(
        profile.steps[0],
        minutes=0.1,
        timeout_minutes=step_timeout,
        blocking=False,
        command=("synthetic-child",),
        parallel_group=parallel_group,
    )
    deadline = host.DeadlineGuard(
        clock.mono - 290.0, 7.0, lambda: clock.mono, 2.0, hard_cutoff=True
    )
    timeouts: list[float | None] = []
    stopped: list[object] = []

    class ProcessDouble:
        def wait(self, timeout: float | None = None) -> int:
            timeouts.append(timeout)
            raise subprocess.TimeoutExpired("synthetic-child", timeout or 0.0)

    process = ProcessDouble()

    def popen(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        clock.mono += launch_seconds
        return cast("subprocess.Popen[bytes]", process)

    def terminate(child: object, **kwargs: object) -> None:
        stopped.append(child)

    monkeypatch.setattr(host, "terminate_process_group", terminate)
    results = host.run_plan(
        profile,
        tmp_path,
        tmp_path,
        steps=(step,),
        context={},
        physical_mib=profile.gpu.physical_vram_mib,
        dry_run=False,
        popen=popen,
        deadline=deadline,
    )
    assert timeouts == ([] if expected is None else [pytest.approx(expected)])
    assert stopped == [process]
    assert [(result.outcome, result.reason) for result in results] == [("failed", "timeout")]
