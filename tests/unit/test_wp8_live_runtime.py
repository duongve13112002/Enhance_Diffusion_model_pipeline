"""WP8 live runtime tests: watchdog, baselines, resources, budget, store scan, services.

CPU only. Clocks, resource probes, durable-store readers, service launchers, port probes
and HTTP clients are labelled test doubles; no process, listener, GPU or model runs.
The baseline and budget records go through a real frozen run in a project-local copy.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from test_wp8_evaluation import (  # noqa: F401  (fixture import)
    NOW,
    prepare,
    wp8_root,
    write_settings,
)

import image_correction
from image_correction.correction_jobs import CorrectionJobState
from image_correction.wp8_contracts import (
    ResourceSettings,
    ServeCommand,
    WatchdogEvidence,
    parse_wp8_settings,
)
from image_correction.wp8_evaluation import WP8EvaluationError, record_phase
from image_correction.wp8_live_io import (
    CALIBRATION_INCOMPLETE,
    CALIBRATION_INTERRUPTED,
    DURABLE_CANDIDATE_RESUME_PENDING,
    DURABLE_JOB_RESUME_PENDING,
    FOREIGN_DURABLE_JOB,
    OWNED_CLEANUP_UNVERIFIED,
    OWNED_PORT_IN_USE,
    OWNED_SERVICE_EXITED,
    OWNED_SERVICE_NOT_READY,
    RESOURCE_ADMISSION,
    HttpResponse,
    InfrastructureStopError,
    LoopbackTransportError,
    TelemetrySnapshot,
    WorkerTelemetry,
    WP8LiveError,
)
from image_correction.wp8_live_runtime import (
    BudgetRefusedError,
    BudgetState,
    Clock,
    GenerationWatchdog,
    ResourceSample,
    ServiceSpec,
    StepBaseline,
    admit_resources,
    baseline_identity,
    begin_job,
    budget_state,
    claim_baseline,
    end_job,
    load_baseline,
    owned_services,
    require_budget,
    scan_store,
    service_specs,
    verify_release,
    write_baseline_result,
)
from tests.support.residency import unit_free_reservation

WORKTREE = Path(__file__).resolve().parents[2]
PROPERTY = settings(database=None, derandomize=True, deadline=None, max_examples=200)
GIB = 1 << 30
MIB = 1 << 20


def test_suite_imports_this_worktree_source() -> None:
    assert Path(image_correction.__file__).resolve().is_relative_to(WORKTREE / "src")


def example_resources(**changes: object) -> ResourceSettings:
    raw = yaml.safe_load(
        (WORKTREE / "configs/evaluation/wp8.example.yaml").read_text(encoding="utf-8")
    )
    return ResourceSettings.model_validate({**raw["resources"], **changes})


class FakeClock:
    """Labelled test double: a manual monotonic clock whose sleep advances it."""

    def __init__(self) -> None:
        self.value = 100.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.value += seconds

    @property
    def clock(self) -> Clock:
        return Clock(monotonic=lambda: self.value, now=lambda: NOW, sleep=self.sleep)


def tw(
    *,
    slot: int = 0,
    generation: int = 1,
    phase: str = "denoising",
    steps: int = 1,
    call: int | None = 1,
    total: int | None = 4,
    since: float | None = 10.0,
    in_phase: float | None = 0.5,
    first: float | None = 1.0,
    max_step: float | None = 0.5,
    tail: float | None = None,
    completed: bool = False,
) -> WorkerTelemetry:
    return WorkerTelemetry(
        slot=slot,
        generation=generation,
        phase=phase,
        steps_completed=steps,
        call_step=call,
        total_steps=total,
        seconds_since_start=since,
        seconds_in_phase=in_phase,
        startup_seconds=None,
        first_step_seconds=first,
        max_step_seconds=max_step,
        mean_step_seconds=None,
        tail_seconds=tail,
        completed=completed,
    )


def idle(slot: int = 0, generation: int = 0) -> WorkerTelemetry:
    return tw(
        slot=slot,
        generation=generation,
        phase="idle",
        steps=0,
        call=None,
        total=None,
        since=None,
        in_phase=None,
        first=None,
        max_step=None,
    )


def snap(*workers: WorkerTelemetry) -> TelemetrySnapshot:
    return TelemetrySnapshot(tuple(sorted(workers, key=lambda item: item.slot)))


BASELINE = StepBaseline("sdxl--0123456789abcdef", "f" * 64, 2.0, 1.0, 1.5, 4)
BEFORE = snap(idle(0), idle(1))


def watchdog(
    *,
    baseline: StepBaseline | None = BASELINE,
    cancel_after: float | None = None,
    before: TelemetrySnapshot = BEFORE,
) -> GenerationWatchdog:
    return GenerationWatchdog(
        before,
        generation_timeout_seconds=900.0,
        dispatch_deadline_seconds=1_800.0,
        slowdown_factor=3.0,
        baseline=baseline,
        cancel_after_seconds=cancel_after,
    )


def test_watchdog_requires_an_idle_start_and_valid_bounds() -> None:
    with pytest.raises(WP8LiveError, match="not all idle"):
        watchdog(before=snap(idle(0), tw(slot=1)))
    with pytest.raises(WP8LiveError, match="not all idle"):
        watchdog(before=snap())
    with pytest.raises(WP8LiveError, match="positive and finite"):
        GenerationWatchdog(
            BEFORE,
            generation_timeout_seconds=float("inf"),
            dispatch_deadline_seconds=1.0,
            slowdown_factor=3.0,
            baseline=None,
            cancel_after_seconds=None,
        )


@pytest.mark.parametrize(
    ("observed", "trigger"),
    [
        (None, "telemetry_unavailable"),
        (snap(tw(generation=2), idle(1)), "telemetry_unavailable"),
        (snap(tw(), tw(slot=1)), "telemetry_unavailable"),
        (snap(tw(steps=5), idle(1)), "telemetry_unavailable"),
        (snap(tw(since=None), idle(1)), "telemetry_unavailable"),
        (snap(tw(phase="starting", steps=1, since=None), idle(1)), "telemetry_unavailable"),
        (snap(tw(since=900.5), idle(1)), "generation_deadline"),
        (snap(tw(total=8, steps=1), idle(1)), "telemetry_unavailable"),
        (snap(tw(phase="loaded", steps=0, in_phase=6.5, first=None), idle(1)), "first_step_stall"),
        (snap(tw(first=6.5), idle(1)), "first_step_stall"),
        (snap(tw(in_phase=3.5), idle(1)), "step_stall"),
        (snap(tw(max_step=3.5), idle(1)), "step_stall"),
        (snap(tw(phase="decoding", steps=4, call=4, in_phase=4.6), idle(1)), "tail_stall"),
    ],
    ids=[
        "unavailable",
        "generation-jump",
        "two-advanced",
        "steps-over-total",
        "running-without-clock",
        "starting-without-clock",
        "absolute-deadline",
        "other-step-count",
        "loaded-stall",
        "first-step-stall",
        "in-phase-step-stall",
        "max-step-stall",
        "tail-stall",
    ],
)
def test_watchdog_triggers_on_each_rule(observed: TelemetrySnapshot | None, trigger: str) -> None:
    decision = watchdog().observe(observed, 30.0)
    assert decision.action == "trigger" and decision.trigger == trigger


def test_watchdog_continues_within_bounds_and_finishes_once() -> None:
    dog = watchdog()
    assert dog.observe(BEFORE, 1.0).action == "continue"  # planning still runs
    assert dog.observe(snap(tw(phase="starting", steps=0, call=None), idle(1)), 2.0).action == (
        "continue"
    )
    assert dog.observe(snap(tw(phase="loaded", steps=0, in_phase=5.9), idle(1)), 3.0).action == (
        "continue"
    )
    assert dog.observe(snap(tw(steps=2, in_phase=2.9, max_step=2.9), idle(1)), 4.0).action == (
        "continue"
    )
    decoding = tw(phase="decoding", steps=4, call=4, in_phase=4.4)
    assert dog.observe(snap(decoding, idle(1)), 5.0).action == "continue"
    done = tw(phase="finishing", steps=4, call=4, since=10.0, tail=1.4, completed=True)
    assert dog.observe(snap(done, idle(1)), 6.0).action == "done"
    assert dog.last == done
    stopped = dataclasses.replace(done, phase="idle")
    assert watchdog().observe(snap(stopped, idle(1)), 6.0).action == "done"


def test_watchdog_refuses_a_switched_or_regressing_worker() -> None:
    dog = watchdog()
    assert dog.observe(snap(tw(steps=2), idle(1)), 1.0).action == "continue"
    switched = dog.observe(snap(idle(0), tw(slot=1)), 2.0)
    assert switched.trigger == "telemetry_unavailable"
    dog = watchdog()
    assert dog.observe(snap(tw(steps=3), idle(1)), 1.0).action == "continue"
    assert dog.observe(snap(tw(steps=2), idle(1)), 2.0).trigger == "telemetry_unavailable"
    dog = watchdog()
    assert dog.observe(snap(tw(steps=1), idle(1)), 1.0).action == "continue"
    assert dog.observe(BEFORE, 2.0).trigger == "telemetry_unavailable"


def test_watchdog_dispatch_deadline_wins_over_everything() -> None:
    dog = watchdog()
    assert dog.observe(None, 1_800.5).trigger == "dispatch_deadline"
    assert dog.observe(BEFORE, 1_800.5).trigger == "dispatch_deadline"


def test_calibration_generation_is_deadline_bounded_only() -> None:
    dog = watchdog(baseline=None)
    slow = tw(steps=2, in_phase=50.0, first=40.0, max_step=60.0, total=30)
    assert dog.observe(snap(slow, idle(1)), 100.0).action == "continue"
    late = dog.observe(snap(dataclasses.replace(slow, seconds_since_start=901.0), idle(1)), 1.0)
    assert late.trigger == "generation_deadline"


def test_cancel_probe_triggers_only_while_denoising() -> None:
    dog = watchdog(cancel_after=5.0)
    loaded = tw(phase="loaded", steps=0, since=6.0, in_phase=1.0)
    assert dog.observe(snap(loaded, idle(1)), 1.0).action == "continue"
    early = tw(since=4.9)
    assert dog.observe(snap(early, idle(1)), 1.0).action == "continue"
    assert dog.observe(snap(tw(since=5.0), idle(1)), 1.0).trigger == "cancel_probe"


@pytest.mark.parametrize(
    ("trigger", "acknowledged", "escalated"),
    [
        (None, None, False),
        ("step_stall", True, False),
        ("generation_deadline", False, True),
        ("cancel_probe", True, False),
    ],
)
def test_watchdog_evidence_validates_as_the_row_model(
    trigger: Any, acknowledged: bool | None, escalated: bool
) -> None:
    dog = watchdog()
    dog.observe(snap(tw(steps=3, first=1.1, max_step=0.9), idle(1)), 12.0)
    evidence = WatchdogEvidence.model_validate(
        dog.evidence(
            elapsed_seconds=12.0,
            trigger=trigger,
            cancel_acknowledged=acknowledged,
            escalated=escalated,
        )
    )
    assert evidence.baseline_status == "frozen" and evidence.baseline_sha256 == "f" * 64
    assert evidence.steps_completed == 3 and evidence.total_steps == 4
    assert evidence.telemetry_generation == 1
    assert evidence.trigger_reason == trigger
    blank = WatchdogEvidence.model_validate(
        watchdog(baseline=None).evidence(
            elapsed_seconds=-1.0, trigger=None, cancel_acknowledged=True, escalated=False
        )
    )
    assert blank.baseline_status == "calibrating" and blank.telemetry_generation is None
    assert blank.cancel_acknowledged is None and blank.elapsed_seconds == 0.0


_PHASES = ("idle", "starting", "loaded", "denoising", "decoding", "finishing")


@st.composite
def observations(draw: st.DrawFn) -> list[tuple[TelemetrySnapshot | None, float]]:
    result: list[tuple[TelemetrySnapshot | None, float]] = []
    for _ in range(draw(st.integers(min_value=1, max_value=6))):
        if draw(st.integers(min_value=0, max_value=9)) == 0:
            result.append((None, draw(st.floats(min_value=0, max_value=2_000))))
            continue
        workers = []
        for slot in draw(st.sampled_from([(0,), (0, 1), (0, 1, 2)])):
            total = draw(st.one_of(st.none(), st.integers(min_value=1, max_value=8)))
            workers.append(
                tw(
                    slot=slot,
                    generation=draw(st.integers(min_value=0, max_value=3)),
                    phase=draw(st.sampled_from(_PHASES)),
                    steps=draw(st.integers(min_value=0, max_value=9)),
                    total=total,
                    since=draw(st.one_of(st.none(), st.floats(min_value=0, max_value=1_000))),
                    in_phase=draw(st.one_of(st.none(), st.floats(min_value=0, max_value=20))),
                    first=draw(st.one_of(st.none(), st.floats(min_value=0, max_value=20))),
                    max_step=draw(st.one_of(st.none(), st.floats(min_value=0, max_value=20))),
                    tail=draw(st.one_of(st.none(), st.floats(min_value=0, max_value=20))),
                )
            )
        result.append((snap(*workers), draw(st.floats(min_value=0, max_value=2_000))))
    return result


@PROPERTY
@given(sequence=observations(), with_baseline=st.booleans())
def test_watchdog_continuing_progress_has_one_bound_monotonic_worker(
    sequence: list[tuple[TelemetrySnapshot | None, float]], with_baseline: bool
) -> None:
    """Generated adversarial snapshots cannot relax post-step identity/history."""
    dog = watchdog(baseline=BASELINE if with_baseline else None)
    previous: WorkerTelemetry | None = None
    bound_slots: set[int] | None = None
    for observed, elapsed in sequence:
        decision = dog.observe(observed, elapsed)
        if decision.action == "trigger":
            break
        assert observed is not None and elapsed <= 1_800.0
        worker = dog.last
        if previous is not None:
            assert worker is not None and worker.slot == previous.slot
            assert worker.generation == previous.generation
            assert worker.steps_completed >= previous.steps_completed
            assert {item.slot for item in observed.workers} == bound_slots
            if previous.total_steps is not None:
                assert worker.total_steps == previous.total_steps
        if worker is not None and worker.steps_completed > 0:
            assert worker.seconds_since_start is not None
            assert worker.seconds_since_start <= 900.0
            assert worker.total_steps is None or worker.steps_completed <= worker.total_steps
            if previous is not None and previous.seconds_since_start is not None:
                assert worker.seconds_since_start >= previous.seconds_since_start
            previous = worker
            bound_slots = {item.slot for item in observed.workers}
        if decision.action == "done":
            assert worker is not None and worker.completed
            assert worker.steps_completed == worker.total_steps
            break
    WatchdogEvidence.model_validate(
        dog.evidence(
            elapsed_seconds=sequence[-1][1],
            trigger=None,
            cancel_acknowledged=None,
            escalated=False,
        )
    )


@given(
    old_generation=st.integers(1, 100),
    new_slot=st.integers(2, 100),
    idle_generations=st.lists(st.integers(0, 100), min_size=1, max_size=10),
    missing_clock=st.booleans(),
    with_baseline=st.booleans(),
)
def test_legitimate_lifecycle_sequences_never_trigger(
    old_generation: int,
    new_slot: int,
    idle_generations: list[int],
    missing_clock: bool,
    with_baseline: bool,
) -> None:
    """ci profile: unload/reload/reset and pre-step windows are monitor-only doubles."""
    dog = watchdog(
        before=snap(idle(0, old_generation)), baseline=BASELINE if with_baseline else None
    )
    elapsed = 0.0
    for generation in idle_generations:
        elapsed += 0.1
        assert dog.observe(snap(), elapsed).action == "continue"
        assert dog.observe(snap(idle(new_slot, generation)), elapsed).action == "continue"
    start = tw(
        slot=new_slot,
        generation=1,
        phase="starting",
        steps=0,
        call=None,
        total=None,
        first=None,
        max_step=None,
        since=None if missing_clock else 0.0,
        in_phase=0.0,
    )
    elapsed += 0.1
    assert dog.observe(snap(start), elapsed).action == "continue"
    loaded = dataclasses.replace(
        start, phase="loaded", seconds_in_phase=0.0, seconds_since_start=0.1
    )
    assert dog.observe(snap(loaded), elapsed + 0.1).action == "continue"
    progress = tw(slot=new_slot, generation=1, since=1.0)
    assert dog.observe(snap(progress), elapsed + 1.0).action == "continue"
    done = tw(
        slot=new_slot,
        generation=1,
        phase="idle",
        steps=4,
        call=4,
        since=3.0,
        tail=0.8,
        completed=True,
    )
    assert dog.finalize(snap(done), elapsed + 3.0).action == "done"


@given(
    limit=st.floats(min_value=0.5, max_value=20, allow_nan=False),
    kind=st.sampled_from(["dispatch", "generation", "first", "step", "tail"]),
    lifecycle_slots=st.lists(st.integers(2, 20), min_size=1, max_size=5),
)
def test_each_stall_class_triggers_at_its_configured_deadline(
    limit: float, kind: str, lifecycle_slots: list[int]
) -> None:
    baseline = StepBaseline("test", "f" * 64, limit, limit, limit, 4)
    dog = GenerationWatchdog(
        snap(idle()),
        generation_timeout_seconds=limit,
        dispatch_deadline_seconds=limit * 10,
        slowdown_factor=2.0,
        baseline=baseline,
        cancel_after_seconds=None,
    )
    # Noise before dispatch work never buys more time or changes the deadline.
    for slot in lifecycle_slots:
        assert dog.observe(snap(), 0.0).action == "continue"
        assert dog.observe(snap(idle(slot)), 0.0).action == "continue"
    if kind == "dispatch":
        assert dog.observe(snap(), limit * 10).action == "continue"
        assert dog.observe(snap(), limit * 10 + 0.1).trigger == "dispatch_deadline"
    elif kind == "generation":
        start = tw(phase="starting", steps=0, since=None, first=None, max_step=None)
        assert dog.observe(snap(start), 0.0).action == "continue"
        # Reloads cannot reset the first observed startup clock.
        assert dog.observe(snap(idle(2)), limit).action == "continue"
        assert dog.observe(snap(idle(3)), limit + 0.1).trigger == "generation_deadline"
    else:
        dog = GenerationWatchdog(
            snap(idle()),
            generation_timeout_seconds=limit * 10,
            dispatch_deadline_seconds=limit * 20,
            slowdown_factor=2.0,
            baseline=baseline,
            cancel_after_seconds=None,
        )
        for slot in lifecycle_slots:
            assert dog.observe(snap(), 0.0).action == "continue"
            assert dog.observe(snap(idle(slot)), 0.0).action == "continue"
        phase = {"first": "loaded", "step": "denoising", "tail": "decoding"}[kind]
        steps = {"first": 0, "step": 1, "tail": 4}[kind]
        worker = tw(
            phase=phase,
            steps=steps,
            since=0.0,
            in_phase=limit * 2,
            first=None,
            max_step=None,
            call=None if steps == 0 else steps,
        )
        assert dog.observe(snap(worker), 0.0).action == "continue"
        worker = dataclasses.replace(
            worker, seconds_in_phase=limit * 2 + 0.1, seconds_since_start=0.1
        )
        expected = {"first": "first_step_stall", "step": "step_stall", "tail": "tail_stall"}
        assert dog.observe(snap(worker), 0.1).trigger == expected[kind]


@pytest.mark.parametrize("baseline", [None, BASELINE])
def test_support_failure_idle_reconstruction_is_not_completed_generation(
    baseline: StepBaseline | None,
) -> None:
    """Evidence-compatible reconstruction, not a recovered live telemetry snapshot.

    vi-mug final report: needs_review/sam_execution_failed/support, no candidate.
    All-idle slot 0/generation 0 is consistent with the fresh editor listener log.
    Old finalize triggered at its last-is-None branch (runtime.py:196).
    """
    before = snap(idle(0, 0))
    dog = watchdog(before=before, baseline=baseline)
    assert dog.observe(before, 1.0).action == "continue"
    assert dog.finalize(before, 2.984, allow_no_generation=True).action == "done"
    assert dog.last is None
    assert watchdog(before=before).finalize(before, 2.984).trigger == "telemetry_unavailable"


@pytest.mark.parametrize("kind", ["generation", "first"])
def test_repeated_pre_step_reloads_cannot_extend_deadlines(kind: str) -> None:
    dog = watchdog()
    phase = "starting" if kind == "generation" else "loaded"
    limit = 900.0 if kind == "generation" else 6.0
    trigger = "generation_deadline" if kind == "generation" else "first_step_stall"
    worker = tw(
        phase=phase, steps=0, call=None, since=None, in_phase=0.0, first=None, max_step=None
    )
    assert dog.observe(snap(worker), 0.0).action == "continue"
    reloaded = dataclasses.replace(worker, slot=4)
    assert dog.observe(snap(reloaded), limit).action == "continue"
    assert dog.observe(snap(reloaded), limit + 0.1).trigger == trigger


@pytest.mark.parametrize("observed", [None, snap(), snap(idle(2))])
def test_terminal_shortcut_never_hides_previously_observed_generation(
    observed: TelemetrySnapshot | None,
) -> None:
    dog = watchdog()
    assert dog.observe(snap(tw(), idle(1)), 1.0).action == "continue"
    assert dog.finalize(observed, 2.0, allow_no_generation=True).trigger == "telemetry_unavailable"


@pytest.mark.parametrize("baseline", [None, BASELINE])
@pytest.mark.parametrize(
    ("old_generation", "slot", "generation", "completed"),
    [
        (0, 0, 1, False),  # a generation can start and crash between two polls
        (0, 0, 2, False),  # multiple unobserved generations
        (3, 0, 0, False),  # reset to zero
        (3, 0, 2, False),  # rollback while still nonzero
        (0, 7, 1, False),  # a replaced slot with compute history
        (0, 7, 9, True),  # completed flag alone is not completed history
    ],
)
def test_pre_step_idle_generation_changes_survive_rebase_and_terminal(
    baseline: StepBaseline | None,
    old_generation: int,
    slot: int,
    generation: int,
    completed: bool,
) -> None:
    dog = watchdog(before=snap(idle(0, old_generation)), baseline=baseline)
    changed = dataclasses.replace(
        idle(slot, generation), seconds_since_start=0.4, completed=completed
    )
    assert dog.observe(snap(changed), 1.0).action == "continue"
    # Removal, re-addition and a return to the original counter cannot erase history.
    assert dog.observe(snap(), 1.1).action == "continue"
    assert dog.observe(snap(idle(0, old_generation)), 1.2).action == "continue"
    assert dog.finalize(snap(), 2.0, allow_no_generation=True).trigger == "telemetry_unavailable"
    evidence = WatchdogEvidence.model_validate(
        dog.evidence(
            elapsed_seconds=2.0,
            trigger="telemetry_unavailable",
            cancel_acknowledged=None,
            escalated=False,
        )
    )
    assert evidence.telemetry_generation == (generation or None)
    assert evidence.generation_seconds == 0.4 and evidence.steps_completed == 0


@pytest.mark.parametrize("old_generation", [0, 1])
@pytest.mark.parametrize("final", [snap(), snap(idle(7)), snap(idle(0, 1))])
def test_pre_step_observed_start_cannot_use_terminal_shortcut(
    old_generation: int, final: TelemetrySnapshot
) -> None:
    dog = watchdog(before=snap(idle(0, old_generation)))
    starting = tw(phase="starting", steps=0, total=None, since=0.1, first=None, max_step=None)
    assert dog.observe(snap(starting), 1.0).action == "continue"
    assert dog.observe(snap(idle(0, 1)), 1.1).action == "continue"
    assert dog.finalize(final, 2.0, allow_no_generation=True).trigger == "telemetry_unavailable"
    assert (
        dog.evidence(
            elapsed_seconds=2.0,
            trigger="telemetry_unavailable",
            cancel_acknowledged=None,
            escalated=False,
        )["telemetry_generation"]
        == 1
    )


def test_pre_step_generation_jump_of_two_triggers_before_progress() -> None:
    dog = watchdog(before=snap(idle(0, 4)))
    starting = tw(
        generation=6, phase="starting", steps=0, total=None, since=0.4, first=None, max_step=None
    )
    assert dog.observe(snap(starting), 1.0).trigger == "telemetry_unavailable"
    assert (
        dog.evidence(
            elapsed_seconds=1.0,
            trigger="telemetry_unavailable",
            cancel_acknowledged=None,
            escalated=False,
        )["telemetry_generation"]
        == 6
    )


def test_pre_step_worker_switch_keeps_last_observed_generation_after_unload() -> None:
    dog = watchdog(before=snap(idle()))
    first = tw(phase="starting", steps=0, total=None, since=0.1, first=None, max_step=None)
    second = dataclasses.replace(first, slot=7, generation=2, seconds_since_start=0.2)
    assert dog.observe(snap(first), 1.0).action == "continue"
    assert dog.observe(snap(idle(0, 1), second), 1.1).action == "continue"
    assert dog.observe(snap(), 1.2).action == "continue"
    assert dog.finalize(snap(), 2.0, allow_no_generation=True).trigger == "telemetry_unavailable"
    evidence = dog.evidence(
        elapsed_seconds=2.0,
        trigger="telemetry_unavailable",
        cancel_acknowledged=None,
        escalated=False,
    )
    assert evidence["telemetry_generation"] == 2 and evidence["generation_seconds"] == 0.2


def test_unchanged_pre_dispatch_generation_after_readd_can_finish_without_compute() -> None:
    stale = tw(phase="idle", generation=3, steps=4, call=4, tail=0.8, completed=True)
    dog = watchdog(before=snap(stale))
    assert dog.observe(snap(), 0.1).action == "continue"
    assert dog.observe(snap(stale), 0.2).action == "continue"
    assert dog.observe(snap(idle(7)), 0.3).action == "continue"
    assert dog.finalize(snap(stale), 0.4, allow_no_generation=True).action == "done"
    assert dog.last is None
    assert (
        dog.evidence(elapsed_seconds=0.4, trigger=None, cancel_acknowledged=None, escalated=False)[
            "telemetry_generation"
        ]
        is None
    )


@st.composite
def pre_step_window(
    draw: st.DrawFn,
) -> tuple[TelemetrySnapshot, list[TelemetrySnapshot]]:
    """Bounded pre-step snapshots, including stale/partial completed=True history."""
    before = snap(idle(0, draw(st.integers(0, 3))), idle(1, draw(st.integers(0, 3))))
    sequence = []
    for _ in range(draw(st.integers(1, 8))):
        workers = []
        for slot in draw(st.sampled_from([(), (0,), (1,), (0, 1), (7,)])):
            workers.append(
                dataclasses.replace(
                    idle(slot, draw(st.integers(0, 4))),
                    phase=draw(st.sampled_from(["idle", "starting", "loaded"])),
                    seconds_since_start=0.4,
                    seconds_in_phase=0.0,
                    completed=draw(st.booleans()),
                )
            )
        sequence.append(snap(*workers))
    return before, sequence


@given(window=pre_step_window(), with_baseline=st.booleans())
def test_pre_step_finalize_shortcut_requires_no_observed_generation(
    window: tuple[TelemetrySnapshot, list[TelemetrySnapshot]], with_baseline: bool
) -> None:
    before, sequence = window
    original = before.by_slot()
    dog = watchdog(before=before, baseline=BASELINE if with_baseline else None)
    no_generation = True
    for index, observed in enumerate(sequence):
        # Zero on a fresh slot is the protocol's no-generation sentinel.
        for worker in observed.workers:
            initial = original.get(worker.slot)
            same_counter = worker.generation == (0 if initial is None else initial.generation)
            no_generation = no_generation and same_counter and worker.phase == "idle"
        elapsed = (index + 1) * 0.1
        if index == len(sequence) - 1:
            decision = dog.finalize(observed, elapsed, allow_no_generation=True)
            assert (decision.action == "done") == no_generation
        else:
            decision = dog.observe(observed, elapsed)
        if decision.action == "trigger":
            assert not no_generation
            break


@pytest.mark.parametrize("change", ["slot", "generation", "steps", "total", "clock", "multiple"])
def test_post_progress_sibling_anomalies_remain_fail_closed(change: str) -> None:
    dog = watchdog(baseline=None)
    original = tw(steps=2)
    assert dog.observe(snap(original, idle(1)), 1.0).action == "continue"
    changes: dict[str, Any] = {
        "slot": 2,
        "generation": 0,
        "steps_completed": 1,
        "total_steps": 5,
        "seconds_since_start": 9.0,
    }
    field = {
        "slot": "slot",
        "generation": "generation",
        "steps": "steps_completed",
        "total": "total_steps",
        "clock": "seconds_since_start",
    }
    if change == "multiple":
        observed = snap(original, tw(slot=1))
    else:
        key = field[change]
        observed = snap(dataclasses.replace(original, **{key: changes[key]}), idle(1))
    assert dog.observe(observed, 2.0).trigger == "telemetry_unavailable"


@pytest.mark.parametrize(
    "field",
    [
        "completed",
        "total_steps",
        "first_step_seconds",
        "max_step_seconds",
        "tail_seconds",
        "seconds_since_start",
    ],
)
def test_final_history_siblings_never_certify_incomplete_candidates(field: str) -> None:
    done = tw(phase="finishing", steps=4, call=4, completed=True, tail=0.8)
    missing: dict[str, Any] = {field: False if field == "completed" else None}
    incomplete = dataclasses.replace(done, **missing)
    assert watchdog().finalize(snap(incomplete, idle(1)), 2.0).trigger == "telemetry_unavailable"


def test_baseline_identity_is_bound_to_route_and_components() -> None:
    first = baseline_identity("sdxl-images-edit", {"listener": {"steps": 30}})
    again = baseline_identity("sdxl-images-edit", {"listener": {"steps": 30}})
    other = baseline_identity("sdxl-images-edit", {"listener": {"steps": 31}})
    route = baseline_identity("flux2-klein-images-edit", {"listener": {"steps": 30}})
    assert first == again
    assert len({first[1], other[1], route[1]}) == 3
    assert first[0] == f"sdxl-images-edit--{first[1][:16]}"


def test_calibration_freezes_once_from_a_completed_generation(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    baseline_id, identity = baseline_identity("sdxl-images-edit", {"steps": 4})
    assert load_baseline(run, baseline_id, identity).state == "absent"
    claim_baseline(
        run,
        baseline_id,
        identity,
        route_id="sdxl-images-edit",
        row_slug="row",
        job_id="wp8-t1-job",
        now=NOW,
    )
    assert load_baseline(run, baseline_id, identity).state == "claimed"
    with pytest.raises(WP8EvaluationError):
        claim_baseline(
            run,
            baseline_id,
            identity,
            route_id="sdxl-images-edit",
            row_slug="row",
            job_id="wp8-t1-job",
            now=NOW,
        )
    worker = tw(phase="finishing", steps=4, call=4, first=2.0, max_step=1.0, tail=1.5)
    worker = dataclasses.replace(worker, completed=True)
    stored = write_baseline_result(
        run,
        baseline_id,
        identity,
        route_id="sdxl-images-edit",
        source="calibration",
        worker=worker,
        timings=None,
        reason_code=None,
        row_slug="row",
        job_id="wp8-t1-job",
        import_sha256=None,
        now=NOW,
    )
    status = load_baseline(run, baseline_id, identity)
    assert status.state == "frozen" and status.baseline is not None
    assert status.baseline.sha256 == stored.sha256
    assert (status.baseline.first_step_seconds, status.baseline.total_steps) == (2.0, 4)
    with pytest.raises(WP8EvaluationError, match="rebound"):
        load_baseline(run, baseline_id, "0" * 64)
    with pytest.raises(WP8EvaluationError):
        write_baseline_result(
            run,
            baseline_id,
            identity,
            route_id="sdxl-images-edit",
            source="calibration",
            worker=worker,
            timings=None,
            reason_code=None,
            row_slug="row",
            job_id="wp8-t1-job",
            import_sha256=None,
            now=NOW,
        )


@pytest.mark.parametrize(
    ("worker", "timings", "reason", "source", "expected"),
    [
        (tw(phase="finishing", steps=4, call=4, tail=1.0), None, None, "calibration", "unusable"),
        (
            dataclasses.replace(tw(phase="finishing", steps=3, call=3, tail=1.0), completed=True),
            None,
            None,
            "calibration",
            "unusable",
        ),
        (
            dataclasses.replace(tw(phase="finishing", steps=4, call=4, tail=None), completed=True),
            None,
            None,
            "calibration",
            "unusable",
        ),
        (
            dataclasses.replace(tw(phase="finishing", steps=4, call=4, tail=1.0), completed=True),
            None,
            CALIBRATION_INTERRUPTED,
            "calibration",
            "unusable",
        ),
        (
            None,
            {
                "first_step_seconds": 2.0,
                "max_step_seconds": 1.0,
                "tail_seconds": 1.5,
                "total_steps": 30,
            },
            None,
            "imported",
            "frozen",
        ),
        (
            None,
            {
                "first_step_seconds": 0.0,
                "max_step_seconds": 1.0,
                "tail_seconds": 1.5,
                "total_steps": 30,
            },
            None,
            "imported",
            "unusable",
        ),
        (
            None,
            {
                "first_step_seconds": 2.0,
                "max_step_seconds": 1.0,
                "tail_seconds": 1.5,
                "total_steps": True,
            },
            None,
            "imported",
            "unusable",
        ),
        (None, None, None, "imported", "unusable"),
    ],
    ids=[
        "not-completed",
        "steps-short",
        "no-tail",
        "interrupted",
        "imported",
        "imported-zero",
        "imported-bool-steps",
        "imported-missing",
    ],
)
def test_baseline_result_freezes_only_complete_positive_timing(
    wp8_root: Path,  # noqa: F811
    worker: WorkerTelemetry | None,
    timings: Mapping[str, object] | None,
    reason: str | None,
    source: Literal["calibration", "imported"],
    expected: str,
) -> None:
    run = prepare(wp8_root)
    baseline_id, identity = baseline_identity("sdxl-images-edit", {"steps": 4})
    write_baseline_result(
        run,
        baseline_id,
        identity,
        route_id="sdxl-images-edit",
        source=source,
        worker=worker,
        timings=timings,
        reason_code=reason,
        row_slug=None,
        job_id=None,
        import_sha256="b" * 64 if source == "imported" else None,
        now=NOW,
    )
    status = load_baseline(run, baseline_id, identity)
    assert status.state == expected
    if expected == "unusable":
        assert status.reason_code == (reason or CALIBRATION_INCOMPLETE)


class SampleProbe:
    """Labelled test double: scripted host/device samples (or failures)."""

    def __init__(self, *samples: ResourceSample | Exception) -> None:
        self.samples = list(samples)

    def sample(self) -> ResourceSample:
        item = self.samples.pop(0) if len(self.samples) > 1 else self.samples[0]
        if isinstance(item, Exception):
            raise item
        return item


def sample(host_gib: float, *devices: tuple[int, int]) -> ResourceSample:
    return ResourceSample(int(host_gib * GIB), tuple(devices))


def test_admission_waits_within_its_bound_then_refuses() -> None:
    settings_ = example_resources(minimum_free_host_ram_bytes=16 * GIB)
    fake = FakeClock()
    admitted = admit_resources(
        SampleProbe(sample(8), sample(12), sample(20)), settings_, fake.clock
    )
    assert admitted.host_available_bytes == 20 * GIB and fake.sleeps == [5.0, 5.0]
    fake = FakeClock()
    with pytest.raises(InfrastructureStopError) as refused:
        admit_resources(SampleProbe(sample(8)), settings_, fake.clock)
    assert refused.value.reason_code == RESOURCE_ADMISSION
    assert sum(fake.sleeps) <= settings_.resource_wait_timeout_seconds
    with pytest.raises(InfrastructureStopError) as failed:
        admit_resources(SampleProbe(OSError("probe")), settings_, FakeClock().clock)
    assert failed.value.reason_code == RESOURCE_ADMISSION


def test_release_compares_host_and_device_memory_with_tolerances() -> None:
    settings_ = example_resources(host_ram_return_tolerance_bytes=512 * MIB)
    before = sample(40, (0, 1_000 * MIB), (1, 500 * MIB))
    fake = FakeClock()
    check = verify_release(
        SampleProbe(
            sample(30, (0, 9_000 * MIB), (1, 500 * MIB)),
            sample(39.6, (0, 1_064 * MIB), (1, 400 * MIB)),
        ),
        before,
        settings_,
        fake.clock,
    )
    assert check.returned and check.gpu_used_delta_mib == 64 and check.devices == (0, 1)
    assert check.waited_seconds == 1.0
    stuck = verify_release(
        SampleProbe(sample(40, (0, 1_065 * MIB), (1, 500 * MIB))),
        before,
        settings_,
        FakeClock().clock,
    )
    assert not stuck.returned and stuck.gpu_used_delta_mib == 65
    assert stuck.waited_seconds <= settings_.cancel_release_timeout_seconds
    ram = verify_release(
        SampleProbe(sample(39.4, (0, 1_000 * MIB), (1, 500 * MIB))),
        before,
        settings_,
        FakeClock().clock,
    )
    assert not ram.returned and ram.host_available_delta_bytes == int(39.4 * GIB) - 40 * GIB
    changed = verify_release(SampleProbe(sample(40, (0, 0))), before, settings_, FakeClock().clock)
    assert not changed.returned and changed.gpu_used_delta_mib is None and changed.devices == ()
    host_only = verify_release(SampleProbe(sample(40)), sample(40), settings_, FakeClock().clock)
    assert host_only.returned and host_only.gpu_used_delta_mib is None


@pytest.mark.parametrize(
    "after_devices",
    [
        ((0, 1_000 * MIB), (1, 500 * MIB), (2, 0)),
        ((0, 1_000 * MIB), (7, 500 * MIB)),
        ((0, 1_000 * MIB),),
        ((1_024, 1_000 * MIB), (1, 500 * MIB)),
    ],
    ids=["extra-device", "other-device", "missing-device", "index-outside-the-probed-set"],
)
def test_a_released_device_outside_the_probed_set_is_never_returned(
    after_devices: tuple[tuple[int, int], ...],
) -> None:
    # The real integrity check of ``ReleaseEvidence.devices`` (no index ceiling on the record):
    # the device set after the job must equal the set probed before it.
    settings_ = example_resources()
    before = sample(40, (0, 1_000 * MIB), (1, 500 * MIB))
    check = verify_release(
        SampleProbe(sample(40, *after_devices)), before, settings_, FakeClock().clock
    )
    assert not check.returned
    assert check.gpu_used_delta_mib is None and check.devices == ()


@pytest.mark.parametrize(
    ("before_devices", "after_devices"),
    [
        (((0, 5 * MIB),), ((0, 900 * MIB), (0, 5 * MIB))),
        (((0, 5 * MIB), (0, 900 * MIB)), ((0, 5 * MIB),)),
        (((0, 5 * MIB), (0, 5 * MIB)), ((0, 5 * MIB), (0, 5 * MIB))),
    ],
    ids=["duplicate-after", "duplicate-before", "duplicate-in-both"],
)
def test_a_sample_that_lists_one_device_twice_is_never_returned(
    before_devices: tuple[tuple[int, int], ...], after_devices: tuple[tuple[int, int], ...]
) -> None:
    # A2 review B finding 2: ``dict(devices)`` would keep the last reading of a repeated id and
    # hide a device that kept memory; a repeated id is an invalid sample, refused.
    check = verify_release(
        SampleProbe(sample(40, *after_devices)),
        sample(40, *before_devices),
        example_resources(),
        FakeClock().clock,
    )
    assert not check.returned
    assert check.gpu_used_delta_mib is None and check.devices == ()


def test_non_default_resource_polls_and_release_tolerances_apply() -> None:
    settings_ = example_resources(
        minimum_free_host_ram_bytes=16 * GIB,
        resource_wait_timeout_seconds=5.0,
        resource_poll_interval_seconds=2.0,
        release_poll_interval_seconds=0.5,
        cancel_release_timeout_seconds=2.0,
        gpu_return_tolerance_mib=128,
        host_ram_return_tolerance_bytes=GIB,
    )
    fake = FakeClock()
    with pytest.raises(InfrastructureStopError):
        admit_resources(SampleProbe(sample(8)), settings_, fake.clock)
    assert fake.sleeps == [2.0, 2.0]
    before = sample(40, (0, 1_000 * MIB))
    fake = FakeClock()
    # 128 MiB more device memory and 0.9 GiB less host RAM are inside these tolerances
    # (the example's 64 MiB would refuse the GPU delta).
    check = verify_release(
        SampleProbe(sample(30, (0, 9_000 * MIB)), sample(39.1, (0, 1_128 * MIB))),
        before,
        settings_,
        fake.clock,
    )
    assert check.returned and check.gpu_used_delta_mib == 128
    assert fake.sleeps == [0.5] and check.waited_seconds == 0.5
    for after in (sample(38.9, (0, 1_000 * MIB)), sample(40, (0, 1_129 * MIB))):
        fake = FakeClock()
        stuck = verify_release(SampleProbe(after), before, settings_, fake.clock)
        # The 2 s release deadline (the example's is 60 s) bounds the polling.
        assert not stuck.returned and fake.sleeps == [0.5] * 4 and stuck.waited_seconds == 2.0


def test_c01_host_drift_uses_explicit_example_tolerance_without_waiving_gpu() -> None:
    before = ResourceSample(40 * GIB, ((0, 1000 * MIB),))
    after = ResourceSample(before.host_available_bytes - 1_131_249_664, before.devices)
    resources = example_resources()
    assert verify_release(SampleProbe(after), before, resources, FakeClock().clock).returned
    leaked = dataclasses.replace(after, devices=((0, 1065 * MIB),))
    assert not verify_release(SampleProbe(leaked), before, resources, FakeClock().clock).returned
    strict = example_resources(host_ram_return_tolerance_bytes=0)
    assert not verify_release(SampleProbe(after), before, strict, FakeClock().clock).returned


@given(
    host_tolerance=st.integers(0, 5 * GIB),
    host_loss=st.integers(-GIB, 6 * GIB),
    gpu_tolerance=st.integers(0, 1024),
    gpu_delta=st.integers(-MIB, 1025 * MIB),
    topology_same=st.booleans(),
)
def test_release_tolerance_property_requires_host_and_every_device(
    host_tolerance: int,
    host_loss: int,
    gpu_tolerance: int,
    gpu_delta: int,
    topology_same: bool,
) -> None:
    resources = example_resources(
        host_ram_return_tolerance_bytes=host_tolerance,
        gpu_return_tolerance_mib=gpu_tolerance,
        cancel_release_timeout_seconds=1.0,
    )
    before = ResourceSample(40 * GIB, ((0, 1000 * MIB), (1, 2000 * MIB)))
    devices = ((0, 1000 * MIB), (1 if topology_same else 2, 2000 * MIB + gpu_delta))
    after = ResourceSample(before.host_available_bytes - host_loss, devices)
    actual = verify_release(SampleProbe(after), before, resources, FakeClock().clock)
    assert actual.returned == (
        topology_same and host_loss <= host_tolerance and gpu_delta <= gpu_tolerance * MIB
    )


def test_budget_charges_open_jobs_their_bound_and_refuses_overruns(
    wp8_root: Path,  # noqa: F811
) -> None:
    run = prepare(wp8_root)
    later = NOW + timedelta(seconds=100)
    assert budget_state(run, later) == BudgetState(0.0, 100.0)
    first = begin_job(run, label="plan", heavy=True, bound_seconds=1_000.0, now=NOW)
    assert budget_state(run, later).active_seconds == 1_000.0
    end_job(run, first, active_seconds=250.0, now=later)
    assert budget_state(run, later).active_seconds == 250.0
    begin_job(run, label="row", heavy=True, bound_seconds=900.0, now=later)
    assert budget_state(run, later).active_seconds == 1_150.0
    limit = run.settings.budget.total_active_runtime_seconds
    assert require_budget(run, limit - 1_150.0, later).active_seconds == 1_150.0
    with pytest.raises(BudgetRefusedError):
        require_budget(run, limit - 1_149.0, later)
    wall = run.settings.budget.total_wall_runtime_seconds
    with pytest.raises(BudgetRefusedError):
        require_budget(run, 10.0, NOW + timedelta(seconds=wall - 5.0))
    end_job(run, first, active_seconds=1.0, now=later)  # a second end of one begin
    with pytest.raises(WP8EvaluationError, match="open begin"):
        budget_state(run, later)


def test_non_default_runtime_budgets_apply(wp8_root: Path) -> None:  # noqa: F811
    def tight(raw: dict[str, Any]) -> None:
        raw["budget"]["total_active_runtime_seconds"] = 1_000.0
        raw["budget"]["total_wall_runtime_seconds"] = 2_000.0

    write_settings(wp8_root, tight)
    run = prepare(wp8_root)
    later = NOW + timedelta(seconds=100)
    begin_job(run, label="row", heavy=True, bound_seconds=900.0, now=NOW)
    assert require_budget(run, 100.0, later).active_seconds == 900.0
    with pytest.raises(BudgetRefusedError):
        require_budget(run, 101.0, later)
    with pytest.raises(BudgetRefusedError):
        require_budget(run, 1.0, NOW + timedelta(seconds=1_999.5))


def test_budget_refuses_an_end_without_its_begin(wp8_root: Path) -> None:  # noqa: F811
    run = prepare(wp8_root)
    record_phase(
        run, "job-end", {"begin_receipt": "phases/009-job-begin.json", "active_seconds": 1.0}
    )
    with pytest.raises(WP8EvaluationError, match="open begin"):
        budget_state(run, NOW)


class StoreDouble:
    """Labelled test double of the read-only durable store view."""

    def __init__(self, runnable: list[tuple[str, CorrectionJobState]], others: Mapping[str, Any]):
        self.runnable = [SimpleNamespace(job_id=job, state=state) for job, state in runnable]
        self.others = {
            job: SimpleNamespace(job_id=job, state=state) for job, state in others.items()
        }

    def get_job(self, job_id: str) -> Any:
        return self.others.get(job_id)

    def runnable_jobs(self) -> tuple[Any, ...]:
        return tuple(self.runnable)

    def artifacts(self, job_id: str) -> tuple[Any, ...]:
        return ()

    def read_artifact(self, artifact_id: str) -> bytes:
        raise AssertionError("scan never reads artifacts")


@pytest.mark.parametrize(
    ("runnable", "others", "allowed", "reason"),
    [
        ([("foreign", CorrectionJobState.QUEUED)], {}, {"a"}, FOREIGN_DURABLE_JOB),
        ([("a", CorrectionJobState.CANDIDATE_QUEUED)], {}, {"a"}, DURABLE_CANDIDATE_RESUME_PENDING),
        ([("b", CorrectionJobState.QUEUED)], {}, {"a"}, DURABLE_JOB_RESUME_PENDING),
        ([], {"b": CorrectionJobState.SUBMITTED}, {"a"}, DURABLE_JOB_RESUME_PENDING),
        ([("a", CorrectionJobState.QUEUED)], {"b": CorrectionJobState.COMPLETED}, {"a"}, None),
        ([], {"a": CorrectionJobState.SUBMITTED}, {"a"}, None),
    ],
    ids=["foreign", "queued-candidate", "queued-outside", "submitted-outside", "ok", "own"],
)
def test_store_scan_refuses_every_unplanned_resume(
    runnable: list[tuple[str, CorrectionJobState]],
    others: Mapping[str, CorrectionJobState],
    allowed: set[str],
    reason: str | None,
) -> None:
    reader = StoreDouble(runnable, others)
    if reason is None:
        scan_store(reader, known_job_ids={"a", "b"}, allowed_queued=allowed)
        return
    with pytest.raises(InfrastructureStopError) as stopped:
        scan_store(reader, known_job_ids={"a", "b"}, allowed_queued=allowed)
    assert stopped.value.reason_code == reason
    scan_store(None, known_job_ids={"a"}, allowed_queued=set())


class Child:
    """Labelled test double of one owned service tree."""

    def __init__(self, name: str, log: list[str], *, exit_after: int | None = None) -> None:
        self.name = name
        self.log = log
        self.exit_after = exit_after
        self.polls = 0
        self.stop_result: bool | Exception = True

    def poll(self) -> int | None:
        self.polls += 1
        if self.exit_after is not None and self.polls > self.exit_after:
            return 1
        return None

    def process_ids(self) -> tuple[int, ...]:
        return (4242,)

    def stop(self, timeout_seconds: float) -> bool:
        self.log.append(f"stop:{self.name}:{timeout_seconds}")
        if isinstance(self.stop_result, Exception):
            raise self.stop_result
        return self.stop_result


class Launcher:
    """Labelled test double: records launches and ownership checks."""

    def __init__(self, log: list[str], **children: Child) -> None:
        self.log = log
        self.children = children
        self.verify_error: Exception | None = None

    def launch(self, spec: ServiceSpec) -> Child:
        self.log.append(f"launch:{spec.command.value}")
        return self.children.get(spec.command.value) or Child(spec.command.value, self.log)

    def verify_owned(self, spec: ServiceSpec, child: Any) -> None:
        self.log.append(f"verify:{spec.command.value}")
        if self.verify_error is not None:
            raise self.verify_error


class Ports:
    """Labelled test double of the port probe."""

    def __init__(self, *, busy: set[str] | None = None, stuck: set[str] | None = None) -> None:
        self.busy = busy or set()
        self.stuck = stuck or set()

    def free(self, origin: str) -> bool:
        return origin not in self.busy

    def released(self, origin: str, timeout_seconds: float, poll_seconds: float) -> bool:
        return origin not in self.stuck


class Readiness:
    """Labelled test double of the readiness HTTP client."""

    def __init__(self, script: Mapping[str, list[int | Exception]]) -> None:
        self.script = {key: list(value) for key, value in script.items()}
        self.urls: list[str] = []

    def request(self, method: str, url: str, **_: Any) -> HttpResponse:
        self.urls.append(url)
        queue = self.script[url]
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return HttpResponse(item, b"{}", "application/json")


EDITOR_URL = "http://127.0.0.1:8100"
CORRECTION_URL = "http://127.0.0.1:8070"


def specs() -> tuple[ServiceSpec, ...]:
    return (
        ServiceSpec(ServeCommand.EDITOR, "sdxl-editor", "configs/p.yaml", EDITOR_URL, "x--editor"),
        ServiceSpec(ServeCommand.CORRECTION, None, "configs/p.yaml", CORRECTION_URL, "x--corr"),
    )


def run_session(
    launcher: Launcher,
    ports: Ports,
    http: Readiness,
    *,
    body: Callable[[Any], None] = lambda _session: None,
    settings_: ResourceSettings | None = None,
) -> FakeClock:
    fake = FakeClock()
    with owned_services(
        launcher,
        ports,
        settings_ or example_resources(),
        fake.clock,
        specs(),
        http,
        reservation=unit_free_reservation(specs()),
    ) as session:
        body(session)
    return fake


def test_service_session_starts_in_order_and_stops_in_reverse() -> None:
    log: list[str] = []
    http = Readiness(
        {
            f"{EDITOR_URL}/health": [LoopbackTransportError("ConnectError"), 503, 200],
            f"{CORRECTION_URL}/health/live": [200],
        }
    )

    def body(session: Any) -> None:
        assert session.alive()
        log.append("body")

    fake = run_session(Launcher(log), Ports(), http, body=body)
    assert log == [
        "launch:editor-serve",
        "verify:editor-serve",
        "launch:correction-serve",
        "verify:correction-serve",
        "body",
        "stop:correction-serve:60.0",
        "stop:editor-serve:60.0",
    ]
    assert fake.sleeps == [1.0, 1.0]


def test_service_session_refuses_a_busy_port_before_launching() -> None:
    log: list[str] = []
    with pytest.raises(InfrastructureStopError) as busy:
        run_session(Launcher(log), Ports(busy={CORRECTION_URL}), Readiness({}))
    assert busy.value.reason_code == OWNED_PORT_IN_USE and log == []


def test_service_session_stops_started_children_when_startup_fails() -> None:
    log: list[str] = []
    exiting = Child("editor-serve", log, exit_after=0)
    with pytest.raises(InfrastructureStopError) as exited:
        run_session(Launcher(log, **{"editor-serve": exiting}), Ports(), Readiness({}))
    assert exited.value.reason_code == OWNED_SERVICE_EXITED
    assert log == ["launch:editor-serve", "stop:editor-serve:60.0"]
    log.clear()
    never = Readiness({f"{EDITOR_URL}/health": [503]})
    quick = example_resources(service_readiness_timeout_seconds=3.0)
    with pytest.raises(InfrastructureStopError) as late:
        run_session(Launcher(log), Ports(), never, settings_=quick)
    assert late.value.reason_code == OWNED_SERVICE_NOT_READY
    assert log == ["launch:editor-serve", "stop:editor-serve:60.0"]
    log.clear()
    launcher = Launcher(log)
    launcher.verify_error = WP8LiveError("listener is not the owned process")
    ready = Readiness({f"{EDITOR_URL}/health": [200]})
    with pytest.raises(WP8LiveError, match="owned process"):
        run_session(launcher, Ports(), ready)
    assert log[-1] == "stop:editor-serve:60.0"


@pytest.mark.parametrize("failure", ["stop-false", "stop-raises", "port-stuck"])
def test_unverified_teardown_raises_after_stopping_every_child(failure: str) -> None:
    log: list[str] = []
    editor = Child("editor-serve", log)
    if failure == "stop-false":
        editor.stop_result = False
    elif failure == "stop-raises":
        editor.stop_result = OSError("terminate failed")
    ports = Ports(stuck={EDITOR_URL} if failure == "port-stuck" else None)
    ready = Readiness({f"{EDITOR_URL}/health": [200], f"{CORRECTION_URL}/health/live": [200]})

    def body(_session: Any) -> None:
        raise RuntimeError("phase failure")

    with pytest.raises(InfrastructureStopError) as cleanup:
        run_session(Launcher(log, **{"editor-serve": editor}), ports, ready, body=body)
    assert cleanup.value.reason_code == OWNED_CLEANUP_UNVERIFIED
    assert isinstance(cleanup.value.__context__, RuntimeError)
    assert log[-2:] == ["stop:correction-serve:60.0", "stop:editor-serve:60.0"]


def test_service_specs_follow_the_route_order_and_skip_the_editor_on_request(
    wp8_root: Path,  # noqa: F811
) -> None:
    settings_ = parse_wp8_settings((wp8_root / "configs/evaluation/wp8.test.yaml").read_bytes())
    route = settings_.route("sdxl-images-edit")
    full = service_specs(
        route.owned_services, profile_path="p.yaml", include_editor=True, label="u"
    )
    assert [item.command for item in full] == [
        ServeCommand.EDITOR,
        ServeCommand.SAM3,
        ServeCommand.CORRECTION,
    ]
    assert full[0].log_name == "u--editor-serve" and full[0].service_id == "sdxl-editor"
    light = service_specs(
        route.owned_services, profile_path="p.yaml", include_editor=False, label="u"
    )
    assert [item.command for item in light] == [ServeCommand.SAM3, ServeCommand.CORRECTION]
    assert {item.profile_path for item in full} == {"p.yaml"}
