"""Owned-service sessions, the decision-53 step watchdog, baselines, resources and budget.

These are the bounded building blocks of the live WP8 phases (``wp8_live``). Every
external effect goes through an injected protocol (launcher, HTTP client, port probe,
resource probe, store reader, clock), so the CPU tests drive the same logic with
labelled doubles and the production adapters live in ``wp8_live_process``.

Fail-closed invariants kept here:

- the watchdog tolerates bounded pre-step lifecycle rebasing, retains observed
  generations across it, and permits only a non-success terminal job with no observed
  generation to omit completed history. Candidates and post-progress structural
  anomalies fail closed; dispatch, generation and frozen-baseline step deadlines hold;
- a service session stops every child it started on every exit path and refuses to
  report success unless each owned tree is verified gone and each port is released;
- admission waits only within the configured resource bound; release compares the
  measured host and device memory with the pre-job sample and its tolerances;
- the runtime budget charges an unmatched job begin its whole bound.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol

from image_correction.concurrency import raise_cleanup_failures
from image_correction.correction_jobs import (
    CorrectionArtifactRecord,
    CorrectionJobState,
    DurableCorrectionJob,
)
from image_correction.wait_limits import bounded_wait
from image_correction.wp8_contracts import (
    STEP_BASELINE_SCHEMA,
    ResourceSettings,
    ServeCommand,
    WatchdogEvidence,
    WatchdogTrigger,
    canonical_sha256,
)
from image_correction.wp8_evaluation import (
    BASELINES_DIRECTORY,
    PHASES_DIRECTORY,
    FrozenRun,
    StoredFile,
    WP8EvaluationError,
    debit_for_row,
    load_receipts,
    record_phase,
    utc_text,
)
from image_correction.wp8_live_io import (
    CALIBRATION_INCOMPLETE,
    DURABLE_CANDIDATE_RESUME_PENDING,
    DURABLE_JOB_RESUME_PENDING,
    FOREIGN_DURABLE_JOB,
    OWNED_CLEANUP_UNVERIFIED,
    OWNED_PORT_IN_USE,
    OWNED_SERVICE_EXITED,
    OWNED_SERVICE_NOT_READY,
    RESOURCE_ADMISSION,
    HttpClient,
    InfrastructureStopError,
    LoopbackTransportError,
    OperatorKind,
    TelemetrySnapshot,
    WorkerTelemetry,
    WP8LiveError,
    loopback_origin,
)
from image_correction.wp8_residency import (
    RESIDENCY_CAP_EXCEEDED,
    ResidencyError,
    ResidencyReservation,
    spec_key,
)

# Protocol-bound record schemas owned by this module.
BASELINE_CLAIM_SCHEMA = "r2-wp8-step-baseline-claim-v1"
BASELINE_IMPORT_SCHEMA = "r2-wp8-step-baseline-import-v2"
BASELINE_IDENTITY_SCHEMA = "r2-wp8-step-baseline-identity-v1"
_MIB = 1_048_576


@dataclass(frozen=True, slots=True)
class Clock:
    """Injected time: a monotonic reader, an aware wall clock and a sleeper."""

    monotonic: Callable[[], float]
    now: Callable[[], datetime]
    sleep: Callable[[float], None]


@dataclass(frozen=True, slots=True)
class StepBaseline:
    """A frozen single-request step-timing baseline of one route identity."""

    baseline_id: str
    sha256: str
    first_step_seconds: float
    max_step_seconds: float
    tail_seconds: float
    total_steps: int


@dataclass(frozen=True, slots=True)
class WatchdogDecision:
    action: Literal["continue", "done", "trigger"]
    trigger: WatchdogTrigger | None = None


class GenerationWatchdog:
    """Decision 53: per-generation live step observation of one dispatched row.

    Idle lifecycle snapshots rebase slots/counters until this row makes progress.
    Rebasing never erases generation changes relative to the fixed dispatch snapshot
    or the last observed worker retained for evidence.
    Startup may reload before the first step, but never resets the row's deadlines.
    After progress, the slot, generation and monotonic history are immutable.
    """

    def __init__(
        self,
        before: TelemetrySnapshot,
        *,
        generation_timeout_seconds: float,
        dispatch_deadline_seconds: float,
        slowdown_factor: float,
        baseline: StepBaseline | None,
        cancel_after_seconds: float | None,
    ) -> None:
        if not before.all_idle:
            raise WP8LiveError("the pre-dispatch telemetry is not all idle")
        for value in (generation_timeout_seconds, dispatch_deadline_seconds, slowdown_factor):
            if not math.isfinite(value) or value <= 0:
                raise WP8LiveError("watchdog bounds must be positive and finite")
        self._before = before.by_slot()
        self._dispatch_before = before.by_slot()
        self._generation_changed = False
        self._timeout = generation_timeout_seconds
        self._dispatch = dispatch_deadline_seconds
        self._factor = slowdown_factor
        self._baseline = baseline
        self._cancel_after = cancel_after_seconds
        self._watched: int | None = None
        self._progress = False
        self._generation_seen_at: float | None = None
        self._loaded_seen_at: float | None = None
        self.last: WorkerTelemetry | None = None
        self._evidence_worker: WorkerTelemetry | None = None

    def observe(
        self, snapshot: TelemetrySnapshot | None, elapsed_seconds: float
    ) -> WatchdogDecision:
        if elapsed_seconds > self._dispatch:
            return WatchdogDecision("trigger", "dispatch_deadline")
        if snapshot is None:
            return WatchdogDecision("trigger", "telemetry_unavailable")
        current = snapshot.by_slot()
        # Safety-bound: rebasing may change comparison state, never terminal eligibility.
        # A fresh slot's zero counter is the protocol's no-generation sentinel.
        for slot, worker in current.items():
            original = self._dispatch_before.get(slot)
            changed = worker.generation != (0 if original is None else original.generation)
            self._generation_changed = self._generation_changed or changed
            if (
                changed
                or worker.phase != "idle"
                or (slot == self._watched and self.last is not None)
            ):
                self._evidence_worker = worker
        advanced: list[WorkerTelemetry] = []
        for slot, worker in current.items():
            if worker.phase != "idle" and worker.generation < 1:
                return WatchdogDecision("trigger", "telemetry_unavailable")
            before = self._before.get(slot)
            delta = None if before is None else worker.generation - before.generation
            if self._progress and (before is None or (slot != self._watched and delta != 0)):
                return WatchdogDecision("trigger", "telemetry_unavailable")
            # Idle completion from an unchanged generation belongs to an earlier row.
            if worker.phase == "idle" and not (
                (delta == 1 and worker.completed) or (self._progress and slot == self._watched)
            ):
                continue
            # A reset/same counter is legitimate only in a pre-step startup.
            if (
                not self._progress
                and delta is not None
                and (delta > 1 or (delta != 1 and not self._pre_step(worker)))
                and not (
                    self.last is not None
                    and slot == self._watched
                    and worker.generation == self.last.generation
                )
            ):
                return WatchdogDecision("trigger", "telemetry_unavailable")
            advanced.append(worker)
        if len(advanced) > 1:
            return WatchdogDecision("trigger", "telemetry_unavailable")
        if self._progress and (
            set(current) != set(self._before)
            or len(advanced) != 1
            or advanced[0].slot != self._watched
            or self.last is None
            or advanced[0].generation != self.last.generation
            or any(
                worker.generation != self._before[slot].generation
                for slot, worker in current.items()
                if slot != self._watched
            )
        ):
            return WatchdogDecision("trigger", "telemetry_unavailable")
        if not advanced:
            # Lifecycle comparison may rebase; generation/evidence memory stays sticky.
            self._before = current
            self._watched = None
            self.last = None
            return self._waiting(elapsed_seconds)
        worker = advanced[0]
        previous = self.last
        if (
            self._progress
            and previous is not None
            and (
                worker.steps_completed < previous.steps_completed
                or (previous.total_steps is not None and worker.total_steps != previous.total_steps)
                or (
                    previous.seconds_since_start is not None
                    and worker.seconds_since_start is not None
                    and worker.seconds_since_start < previous.seconds_since_start
                )
            )
        ):
            return WatchdogDecision("trigger", "telemetry_unavailable")
        if worker.total_steps is not None and worker.steps_completed > worker.total_steps:
            return WatchdogDecision("trigger", "telemetry_unavailable")
        if worker.seconds_since_start is None and not self._pre_step(worker):
            return WatchdogDecision("trigger", "telemetry_unavailable")
        self._watched = worker.slot
        self.last = worker
        if not self._progress and worker.steps_completed > 0:
            self._before = current
        self._progress = self._progress or worker.steps_completed > 0
        if self._generation_seen_at is None:
            self._generation_seen_at = elapsed_seconds - (worker.seconds_since_start or 0.0)
        if worker.phase == "loaded" and self._loaded_seen_at is None:
            self._loaded_seen_at = elapsed_seconds - (worker.seconds_in_phase or 0.0)
        waiting = self._waiting(elapsed_seconds)
        if waiting.action == "trigger":
            return waiting
        if worker.seconds_since_start is not None and worker.seconds_since_start > self._timeout:
            return WatchdogDecision("trigger", "generation_deadline")
        if (
            self._cancel_after is not None
            and worker.phase == "denoising"
            and worker.seconds_since_start is not None
            and worker.seconds_since_start >= self._cancel_after
        ):
            return WatchdogDecision("trigger", "cancel_probe")
        comparison = self._compare(worker)
        if comparison.action == "trigger":
            return comparison
        if worker.phase in {"finishing", "idle"}:
            return self._final_history(worker)
        return comparison

    def finalize(
        self,
        snapshot: TelemetrySnapshot | None,
        elapsed_seconds: float,
        *,
        allow_no_generation: bool = False,
    ) -> WatchdogDecision:
        """Require completed history for candidates; permit a proven pre-editor stop."""

        decision = self.observe(snapshot, elapsed_seconds)
        if decision.action == "trigger":
            return decision
        if self.last is None:
            # Only non-success terminal jobs may stop before any editor invocation.
            # This does not certify generation or permit a candidate without history.
            if (
                allow_no_generation
                and self._generation_seen_at is None
                and not self._generation_changed
            ):
                return WatchdogDecision("done")
            return WatchdogDecision("trigger", "telemetry_unavailable")
        return self._final_history(self.last)

    @staticmethod
    def _pre_step(worker: WorkerTelemetry) -> bool:
        return worker.phase in {"starting", "loaded"} and worker.steps_completed == 0

    def _waiting(self, elapsed_seconds: float) -> WatchdogDecision:
        # Telemetry lifecycle changes never buy additional generation/first-step time.
        if (
            self._generation_seen_at is not None
            and elapsed_seconds - self._generation_seen_at > self._timeout
        ):
            return WatchdogDecision("trigger", "generation_deadline")
        if (
            not self._progress
            and self._baseline is not None
            and self._loaded_seen_at is not None
            and elapsed_seconds - self._loaded_seen_at
            > self._factor * self._baseline.first_step_seconds
        ):
            return WatchdogDecision("trigger", "first_step_stall")
        return WatchdogDecision("continue")

    def _final_history(self, worker: WorkerTelemetry) -> WatchdogDecision:
        if (
            not worker.completed
            or worker.total_steps is None
            or worker.steps_completed != worker.total_steps
            or any(
                value is None
                for value in (
                    worker.seconds_since_start,
                    worker.first_step_seconds,
                    worker.max_step_seconds,
                    worker.tail_seconds,
                )
            )
        ):
            return WatchdogDecision("trigger", "telemetry_unavailable")
        return WatchdogDecision("done")

    def _compare(self, worker: WorkerTelemetry) -> WatchdogDecision:
        baseline = self._baseline
        if baseline is None:
            return WatchdogDecision("continue")
        factor = self._factor
        in_phase = worker.seconds_in_phase or 0.0
        if worker.total_steps is not None and worker.total_steps != baseline.total_steps:
            # Another step count is another identity; its timing is not comparable.
            return WatchdogDecision("trigger", "telemetry_unavailable")
        if worker.phase == "loaded" and in_phase > factor * baseline.first_step_seconds:
            return WatchdogDecision("trigger", "first_step_stall")
        if (
            worker.first_step_seconds is not None
            and worker.first_step_seconds > factor * baseline.first_step_seconds
        ):
            return WatchdogDecision("trigger", "first_step_stall")
        if (worker.phase == "denoising" and in_phase > factor * baseline.max_step_seconds) or (
            worker.max_step_seconds is not None
            and worker.max_step_seconds > factor * baseline.max_step_seconds
        ):
            return WatchdogDecision("trigger", "step_stall")
        if (worker.phase == "decoding" and in_phase > factor * baseline.tail_seconds) or (
            worker.tail_seconds is not None and worker.tail_seconds > factor * baseline.tail_seconds
        ):
            return WatchdogDecision("trigger", "tail_stall")
        return WatchdogDecision("continue")

    def evidence(
        self,
        *,
        elapsed_seconds: float,
        trigger: WatchdogTrigger | None,
        cancel_acknowledged: bool | None,
        escalated: bool,
    ) -> dict[str, object]:
        """The row's WatchdogEvidence payload (validated by the row model)."""

        worker = self._evidence_worker
        total = None if worker is None else worker.total_steps
        steps = 0 if worker is None else worker.steps_completed
        if total is not None and steps > total:
            total = None
        return {
            "generation_deadline_seconds": self._timeout,
            "elapsed_seconds": max(0.0, elapsed_seconds),
            "generation_seconds": None if worker is None else worker.seconds_since_start,
            "triggered": trigger is not None,
            "trigger_reason": trigger,
            "baseline_status": "frozen" if self._baseline is not None else "calibrating",
            "baseline_sha256": None if self._baseline is None else self._baseline.sha256,
            "step_slowdown_factor": self._factor,
            "telemetry_generation": (
                None if worker is None or worker.generation < 1 else worker.generation
            ),
            "steps_completed": steps,
            "total_steps": total,
            "first_step_seconds": None if worker is None else worker.first_step_seconds,
            "max_step_seconds": None if worker is None else worker.max_step_seconds,
            "tail_seconds": None if worker is None else worker.tail_seconds,
            "cancel_acknowledged": cancel_acknowledged if trigger is not None else None,
            "escalated": escalated,
        }


def baseline_identity(route_id: str, components: Mapping[str, object]) -> tuple[str, str]:
    """(baseline_id, identity digest) of one route's generation-timing identity."""

    digest = canonical_sha256(
        {"schema_version": BASELINE_IDENTITY_SCHEMA, "route_id": route_id, **dict(components)}
    )
    return f"{route_id}--{digest[:16]}", digest


@dataclass(frozen=True, slots=True)
class BaselineStatus:
    state: Literal["absent", "claimed", "frozen", "unusable"]
    baseline: StepBaseline | None
    reason_code: str | None


def _baseline_paths(baseline_id: str) -> tuple[str, str]:
    return (
        f"{BASELINES_DIRECTORY}/{baseline_id}.json",
        f"{BASELINES_DIRECTORY}/{baseline_id}--claim.json",
    )


def _positive(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WP8EvaluationError("baseline timing is not a number")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise WP8EvaluationError("baseline timing must be positive and finite")
    return number


def completed_calibration(evidence: WatchdogEvidence | None) -> Mapping[str, object] | None:
    """Allow only complete, positive, deadline-bounded calibration timing.

    Candidate quality and system RAM return are separate outcomes. A completed
    generation may calibrate even when its later result gate asks for review.
    """
    if (
        evidence is None
        or evidence.baseline_status != "calibrating"
        or evidence.triggered
        or evidence.telemetry_generation is None
        or evidence.total_steps is None
        or evidence.steps_completed != evidence.total_steps
        or evidence.generation_seconds is None
        or not 0 < evidence.generation_seconds <= evidence.generation_deadline_seconds
    ):
        return None
    values: dict[str, object] = {
        "first_step_seconds": evidence.first_step_seconds,
        "max_step_seconds": evidence.max_step_seconds,
        "tail_seconds": evidence.tail_seconds,
        "total_steps": evidence.total_steps,
    }
    if any(
        value is None or value <= 0
        for value in (evidence.first_step_seconds, evidence.max_step_seconds, evidence.tail_seconds)
    ):
        return None
    return values


def load_baseline(run: FrozenRun, baseline_id: str, identity_sha256: str) -> BaselineStatus:
    result_path, claim_path = _baseline_paths(baseline_id)
    recovered_path = result_path.removesuffix(".json") + "--recovered.json"
    if run.store.exists(recovered_path):
        result_path = recovered_path
    if run.store.exists(result_path):
        value, digest = run.store.read_json(result_path)
        if (
            not isinstance(value, dict)
            or value.get("schema_version") != STEP_BASELINE_SCHEMA
            or value.get("run_id") != run.run_id
            or value.get("baseline_id") != baseline_id
            or value.get("identity_sha256") != identity_sha256
        ):
            raise WP8EvaluationError(f"step baseline {baseline_id} is invalid or rebound")
        if result_path == recovered_path:
            claim = baseline_claim(run, baseline_id)
            slug = value.get("row_slug")
            if claim is None or not isinstance(slug, str) or claim.get("row_slug") != slug:
                raise WP8EvaluationError("recovered baseline has no matching claim")
            debit = debit_for_row(run, slug)
            source = next(
                (
                    item
                    for item in load_receipts(run.store, slug)
                    if item[0] == value.get("source_report_path")
                ),
                None,
            )
            if (
                debit is None
                or source is None
                or source[1] != value.get("source_report_sha256")
                or claim.get("identity_sha256") != identity_sha256
                or claim.get("job_id") != debit.job_id
                or value.get("job_id") != debit.job_id
                or source[2].job_id != debit.job_id
                or source[2].authorization_id != debit.authorization_id
            ):
                raise WP8EvaluationError("recovered baseline source binding changed")
            profile = run.profile(debit.profile_id)
            row = source[2]
            evidence = row.watchdog
            if (
                claim.get("route_id") != value.get("route_id")
                or row.run_id != run.run_id
                or row.stage != "execute"
                or row.generation_calls != 1
                or row.profile_sha256 != profile.bytes_sha256
                or row.config_sha256 != profile.config_sha256
                or (timings := completed_calibration(evidence)) is None
                or any(value.get(key) != timing for key, timing in timings.items())
            ):
                raise WP8EvaluationError("recovered baseline timing differs from its source")
        if value.get("status") == "unusable":
            reason = value.get("reason_code")
            return BaselineStatus("unusable", None, reason if isinstance(reason, str) else None)
        if value.get("status") != "frozen":
            raise WP8EvaluationError(f"step baseline {baseline_id} has an unknown status")
        total = value.get("total_steps")
        if isinstance(total, bool) or not isinstance(total, int) or total < 1:
            raise WP8EvaluationError(f"step baseline {baseline_id} has no step count")
        return BaselineStatus(
            "frozen",
            StepBaseline(
                baseline_id,
                str(digest),
                _positive(value.get("first_step_seconds")),
                _positive(value.get("max_step_seconds")),
                _positive(value.get("tail_seconds")),
                total,
            ),
            None,
        )
    if run.store.exists(claim_path):
        return BaselineStatus("claimed", None, None)
    return BaselineStatus("absent", None, None)


def claim_baseline(
    run: FrozenRun,
    baseline_id: str,
    identity_sha256: str,
    *,
    route_id: str,
    row_slug: str,
    job_id: str,
    now: datetime,
) -> StoredFile:
    """Reserve the one calibration call of this identity before its dispatch."""

    return run.store.create_json(
        _baseline_paths(baseline_id)[1],
        {
            "schema_version": BASELINE_CLAIM_SCHEMA,
            "run_id": run.run_id,
            "baseline_id": baseline_id,
            "identity_sha256": identity_sha256,
            "route_id": route_id,
            "row_slug": row_slug,
            "job_id": job_id,
            "created_at": utc_text(now),
        },
    )


def baseline_claim(run: FrozenRun, baseline_id: str) -> Mapping[str, object] | None:
    """The stored calibration claim of one identity, or None when it was never claimed."""

    claim_path = _baseline_paths(baseline_id)[1]
    if not run.store.exists(claim_path):
        return None
    value, _ = run.store.read_json(claim_path)
    if (
        not isinstance(value, dict)
        or value.get("schema_version") != BASELINE_CLAIM_SCHEMA
        or value.get("run_id") != run.run_id
        or value.get("baseline_id") != baseline_id
    ):
        raise WP8EvaluationError(f"step baseline claim {baseline_id} is invalid")
    return value


def write_baseline_result(
    run: FrozenRun,
    baseline_id: str,
    identity_sha256: str,
    *,
    route_id: str,
    source: Literal["calibration", "imported"],
    worker: WorkerTelemetry | None,
    timings: Mapping[str, object] | None,
    reason_code: str | None,
    row_slug: str | None,
    job_id: str | None,
    import_sha256: str | None,
    now: datetime,
    source_report_path: str | None = None,
    source_report_sha256: str | None = None,
    recovered: bool = False,
) -> StoredFile:
    """Create the baseline result once: frozen only with complete positive timing.

    A calibration freezes from its watched worker's completed telemetry; an import
    freezes from verified imported values. Anything incomplete is recorded unusable.
    """

    values: dict[str, object] = {}
    status = "unusable"
    if reason_code is None:
        if source == "calibration" and worker is not None:
            values = {
                "first_step_seconds": worker.first_step_seconds,
                "max_step_seconds": worker.max_step_seconds,
                "tail_seconds": worker.tail_seconds,
                "total_steps": worker.total_steps,
            }
            complete = (
                worker.completed
                and worker.total_steps is not None
                and worker.steps_completed == worker.total_steps
            )
        elif (source == "imported" or recovered) and timings is not None:
            values = dict(timings)
            complete = True
        else:
            complete = False
        try:
            for key in ("first_step_seconds", "max_step_seconds", "tail_seconds"):
                _positive(values.get(key))
            total = values.get("total_steps")
            complete = (
                complete and isinstance(total, int) and not isinstance(total, bool) and total > 0
            )
        except WP8EvaluationError:
            complete = False
        if complete:
            status = "frozen"
        else:
            reason_code = CALIBRATION_INCOMPLETE
    return run.store.create_json(
        _baseline_paths(baseline_id)[0].removesuffix(".json") + "--recovered.json"
        if recovered
        else _baseline_paths(baseline_id)[0],
        {
            "schema_version": STEP_BASELINE_SCHEMA,
            "run_id": run.run_id,
            "baseline_id": baseline_id,
            "identity_sha256": identity_sha256,
            "route_id": route_id,
            "status": status,
            "source": source,
            "reason_code": None if status == "frozen" else reason_code,
            "first_step_seconds": values.get("first_step_seconds") if status == "frozen" else None,
            "max_step_seconds": values.get("max_step_seconds") if status == "frozen" else None,
            "tail_seconds": values.get("tail_seconds") if status == "frozen" else None,
            "total_steps": values.get("total_steps") if status == "frozen" else None,
            "row_slug": row_slug,
            "job_id": job_id,
            "telemetry_generation": None if worker is None else worker.generation,
            "import_sha256": import_sha256,
            "source_report_path": source_report_path,
            "source_report_sha256": source_report_sha256,
            "created_at": utc_text(now),
        },
    )


@dataclass(frozen=True, slots=True)
class ResourceSample:
    host_available_bytes: int
    # (device ID, used bytes) of every visible device, sorted by ID.
    devices: tuple[tuple[int, int], ...]


class ResourceProbe(Protocol):
    def sample(self) -> ResourceSample: ...


def _sample(probe: ResourceProbe) -> ResourceSample:
    try:
        return probe.sample()
    except Exception as error:  # every probe failure is an unknown resource state
        raise InfrastructureStopError(RESOURCE_ADMISSION, "resource probe failed") from error


def admit_resources(
    probe: ResourceProbe, settings: ResourceSettings, clock: Clock
) -> ResourceSample:
    """Wait (bounded) until the configured host RAM is free; refuse otherwise."""

    deadline = clock.monotonic() + settings.resource_wait_timeout_seconds
    while True:
        sample = _sample(probe)
        if sample.host_available_bytes >= settings.minimum_free_host_ram_bytes:
            return sample
        if clock.monotonic() + settings.resource_poll_interval_seconds > deadline:
            raise InfrastructureStopError(
                RESOURCE_ADMISSION, "host RAM stayed below the admission minimum"
            )
        clock.sleep(bounded_wait(settings.resource_poll_interval_seconds))


@dataclass(frozen=True, slots=True)
class ReleaseCheck:
    returned: bool
    host_available_delta_bytes: int | None
    gpu_used_delta_mib: int | None
    devices: tuple[int, ...]
    waited_seconds: float


def _returned(
    before: ResourceSample, after: ResourceSample, settings: ResourceSettings
) -> tuple[bool, int | None]:
    host_ok = (
        after.host_available_bytes
        >= before.host_available_bytes - settings.host_ram_return_tolerance_bytes
    )
    before_devices = dict(before.devices)
    after_devices = dict(after.devices)
    # A repeated id collapses in ``dict`` and would keep only its last reading, hiding a device
    # that kept memory; such a sample is invalid, so the release is not proven.
    if len(before_devices) != len(before.devices) or len(after_devices) != len(after.devices):
        return False, None
    if set(before_devices) != set(after_devices):
        return False, None
    if not before_devices:
        return host_ok, None
    deltas = [
        math.ceil((after_devices[key] - before_devices[key]) / _MIB) for key in before_devices
    ]
    worst = max(deltas)
    return host_ok and worst <= settings.gpu_return_tolerance_mib, worst


def verify_release(
    probe: ResourceProbe, before: ResourceSample, settings: ResourceSettings, clock: Clock
) -> ReleaseCheck:
    """Poll bounded host variability and every GPU after verified owned-tree teardown.

    Available RAM is system-wide on both supported platforms, not owned-process RSS.
    Callers must independently prove the owned trees/ports gone before this check.
    """

    started = clock.monotonic()
    deadline = started + settings.cancel_release_timeout_seconds
    while True:
        after = _sample(probe)
        returned, worst = _returned(before, after, settings)
        if returned or clock.monotonic() + settings.release_poll_interval_seconds > deadline:
            return ReleaseCheck(
                returned,
                after.host_available_bytes - before.host_available_bytes,
                worst,
                tuple(sorted(dict(after.devices))) if worst is not None else (),
                clock.monotonic() - started,
            )
        clock.sleep(bounded_wait(settings.release_poll_interval_seconds))


@dataclass(frozen=True, slots=True)
class BudgetState:
    active_seconds: float
    wall_seconds: float


class BudgetRefusedError(WP8LiveError):
    """Starting this job could exceed the frozen active or wall runtime bound."""


def _freeze_created(run: FrozenRun) -> datetime:
    created = run.freeze.get("created_at")
    if not isinstance(created, str):
        raise WP8EvaluationError("freeze has no creation time")
    return datetime.fromisoformat(created)


def budget_state(run: FrozenRun, now: datetime) -> BudgetState:
    """Charged active time (unmatched begins charge their bound) and elapsed wall time."""

    begins: dict[str, float] = {}
    ended: dict[str, float] = {}
    for name in run.store.list(PHASES_DIRECTORY):
        relative = f"{PHASES_DIRECTORY}/{name}"
        value, _ = run.store.read_json(relative)
        if not isinstance(value, dict):
            raise WP8EvaluationError("phase record is invalid")
        if value.get("phase") == "job-begin":
            begins[relative] = _positive(value.get("bound_seconds"))
        elif value.get("phase") == "job-end":
            begin = value.get("begin_receipt")
            active = value.get("active_seconds")
            if (
                not isinstance(begin, str)
                or begin not in begins
                or begin in ended
                or isinstance(active, bool)
                or not isinstance(active, (int, float))
                or not math.isfinite(active)
                or active < 0
            ):
                raise WP8EvaluationError("job-end record does not close one open begin")
            ended[begin] = float(active)
    active = sum(ended.get(path, bound) for path, bound in begins.items())
    wall = max(0.0, (now - _freeze_created(run)).total_seconds())
    return BudgetState(active, wall)


def require_budget(run: FrozenRun, bound_seconds: float, now: datetime) -> BudgetState:
    state = budget_state(run, now)
    budget = run.settings.budget
    if (
        state.active_seconds + bound_seconds > budget.total_active_runtime_seconds
        or state.wall_seconds + bound_seconds > budget.total_wall_runtime_seconds
    ):
        raise BudgetRefusedError("the frozen runtime budget cannot cover this job's bound")
    return state


def begin_job(
    run: FrozenRun, *, label: str, heavy: bool, bound_seconds: float, now: datetime
) -> str:
    stored = record_phase(
        run,
        "job-begin",
        {
            "label": label,
            "heavy": heavy,
            "started_at": utc_text(now),
            "bound_seconds": bound_seconds,
        },
    )
    return stored.relative_path


def end_job(run: FrozenRun, begin: str, *, active_seconds: float, now: datetime) -> None:
    record_phase(
        run,
        "job-end",
        {
            "begin_receipt": begin,
            "active_seconds": max(0.0, active_seconds),
            "ended_at": utc_text(now),
        },
    )


class StoreReader(Protocol):
    """Read-only view of the run-local durable correction store."""

    def get_job(self, job_id: str) -> DurableCorrectionJob | None: ...

    def runnable_jobs(self) -> tuple[DurableCorrectionJob, ...]: ...

    def artifacts(self, job_id: str) -> tuple[CorrectionArtifactRecord, ...]: ...

    def read_artifact(self, artifact_id: str) -> bytes: ...


def scan_store(
    reader: StoreReader | None, *, known_job_ids: set[str], allowed_queued: set[str]
) -> None:
    """Refuse to start correction-serve when its recovery would run unplanned work.

    Startup recovery resumes queued planning and queued candidates; a queued candidate
    would generate without a debit or watchdog, a foreign job is not this run's, and a
    queued plan outside the current group would call Qwen outside its phase.
    """

    if reader is None:
        return
    for job in reader.runnable_jobs():
        if job.job_id not in known_job_ids:
            raise InfrastructureStopError(FOREIGN_DURABLE_JOB, "the run store holds a foreign job")
        if job.state is CorrectionJobState.CANDIDATE_QUEUED:
            raise InfrastructureStopError(
                DURABLE_CANDIDATE_RESUME_PENDING, "a queued candidate would resume on start"
            )
        if job.job_id not in allowed_queued:
            raise InfrastructureStopError(
                DURABLE_JOB_RESUME_PENDING, "a queued job would resume outside its phase"
            )
    for job_id in sorted(known_job_ids - allowed_queued):
        known = reader.get_job(job_id)
        if known is not None and known.state is CorrectionJobState.SUBMITTED:
            raise InfrastructureStopError(
                DURABLE_JOB_RESUME_PENDING, "a submitted job would resume outside its phase"
            )


@dataclass(frozen=True, slots=True)
class ServiceSpec:
    command: ServeCommand
    service_id: str | None
    profile_path: str
    readiness_base_url: str
    log_name: str


class OwnedChild(Protocol):
    def poll(self) -> int | None: ...

    def process_ids(self) -> tuple[int, ...]: ...

    def stop(self, timeout_seconds: float) -> bool: ...


class ServiceLauncher(Protocol):
    def launch(self, spec: ServiceSpec) -> OwnedChild: ...

    def verify_owned(self, spec: ServiceSpec, child: OwnedChild) -> None: ...


class PortProbe(Protocol):
    def free(self, origin: str) -> bool: ...

    def released(self, origin: str, timeout_seconds: float, poll_seconds: float) -> bool: ...


@dataclass(frozen=True, slots=True)
class OperatorResult:
    exit_code: int
    stdout: bytes


class OperatorRunner(Protocol):
    def run(
        self, kind: OperatorKind, *, profile_path: str, input_path: str, timeout_seconds: float
    ) -> OperatorResult: ...


def _ready(http: HttpClient, spec: ServiceSpec, timeout: float) -> bool:
    url = f"{loopback_origin(spec.readiness_base_url)}{spec.command.readiness_path}"
    try:
        response = http.request(
            "GET", url, headers={}, body=None, timeout_seconds=timeout, max_response_bytes=4_096
        )
    except (LoopbackTransportError, WP8LiveError):
        return False
    return response.status == 200


# Unknown teardown must not drop the last reference to a native ownership handle.
_UNVERIFIED_SERVICE_SESSIONS: list[ServiceSession] = []


class ServiceSession:
    """Started owned services; ``alive`` checks them, ``stop`` proves their teardown."""

    def __init__(
        self,
        launcher: ServiceLauncher,
        ports: PortProbe,
        settings: ResourceSettings,
        clock: Clock,
        reservation: ResidencyReservation,
    ) -> None:
        self._launcher = launcher
        self._ports = ports
        self._settings = settings
        self._clock = clock
        # Decision 636: every spec launches under its residency reservation, which only a
        # verified stop releases (an unverified tree keeps its units counted).
        self._reservation = reservation
        self._started: list[tuple[ServiceSpec, OwnedChild]] = []

    def start(self, specs: Sequence[ServiceSpec], http: HttpClient) -> None:
        settings = self._settings
        for spec in specs:
            try:
                self._reservation.require(spec_key(spec.command, spec.service_id))
            except ResidencyError as error:
                raise InfrastructureStopError(RESIDENCY_CAP_EXCEEDED, str(error)) from error
        for spec in specs:
            if not self._ports.free(spec.readiness_base_url):
                raise InfrastructureStopError(
                    OWNED_PORT_IN_USE, f"{spec.command.value} port is in use"
                )
        for spec in specs:
            child = self._launcher.launch(spec)
            self._started.append((spec, child))
            self._reservation.mark_launched(spec_key(spec.command, spec.service_id))
            deadline = self._clock.monotonic() + settings.service_readiness_timeout_seconds
            while True:
                if child.poll() is not None:
                    raise InfrastructureStopError(
                        OWNED_SERVICE_EXITED, f"{spec.command.value} exited before readiness"
                    )
                if _ready(http, spec, settings.local_http_timeout_seconds):
                    break
                if self._clock.monotonic() + settings.progress_poll_interval_seconds > deadline:
                    raise InfrastructureStopError(
                        OWNED_SERVICE_NOT_READY, f"{spec.command.value} readiness expired"
                    )
                self._clock.sleep(bounded_wait(settings.progress_poll_interval_seconds))
            self._launcher.verify_owned(spec, child)

    def alive(self) -> bool:
        return all(child.poll() is None for _, child in self._started)

    def stop(self) -> None:
        """Attempt every tree and port; retain unknown owners before raising failure."""

        settings = self._settings
        remaining: list[tuple[ServiceSpec, OwnedChild]] = []
        errors: list[BaseException] = []
        deadline = self._clock.monotonic() + settings.service_stop_timeout_seconds
        for spec, child in reversed(self._started):
            try:
                stopped = child.stop(max(0.0, deadline - self._clock.monotonic()))
                if not stopped:
                    errors.append(RuntimeError("owned service tree cleanup is unverified"))
            except BaseException as error:
                errors.append(error)
                stopped = False
            try:
                remaining_timeout = max(0.0, deadline - self._clock.monotonic())
                released = self._ports.released(
                    spec.readiness_base_url,
                    remaining_timeout,
                    # The native probe uses its poll interval as a wait floor.
                    min(settings.release_poll_interval_seconds, remaining_timeout),
                )
                if not released:
                    errors.append(RuntimeError("owned service port cleanup is unverified"))
            except BaseException as error:
                errors.append(error)
                released = False
            if not stopped or not released:
                remaining.append((spec, child))
            else:
                self._reservation.release_verified(spec_key(spec.command, spec.service_id))
        self._started = list(reversed(remaining))
        if remaining:
            if self not in _UNVERIFIED_SERVICE_SESSIONS:
                _UNVERIFIED_SERVICE_SESSIONS.append(self)
            raise_cleanup_failures(
                errors or [RuntimeError("an owned service tree or port was not released")],
                InfrastructureStopError(
                    OWNED_CLEANUP_UNVERIFIED, "an owned service tree or port was not released"
                ),
            )
        if self in _UNVERIFIED_SERVICE_SESSIONS:
            _UNVERIFIED_SERVICE_SESSIONS.remove(self)


@contextmanager
def owned_services(
    launcher: ServiceLauncher,
    ports: PortProbe,
    settings: ResourceSettings,
    clock: Clock,
    specs: Sequence[ServiceSpec],
    http: HttpClient,
    *,
    reservation: ResidencyReservation,
) -> Iterator[ServiceSession]:
    """Start ``specs`` in order and stop every started child on every exit path."""

    session = ServiceSession(launcher, ports, settings, clock, reservation)
    try:
        session.start(specs, http)
        yield session
    finally:
        session.stop()


def service_specs(
    commands: Sequence[Any], *, profile_path: str, include_editor: bool, label: str
) -> tuple[ServiceSpec, ...]:
    """Owned service specs of one route in its configured order (editor optional)."""

    specs: list[ServiceSpec] = []
    for item in commands:
        if item.command is ServeCommand.EDITOR and not include_editor:
            continue
        specs.append(
            ServiceSpec(
                command=item.command,
                service_id=item.service_id,
                profile_path=profile_path,
                readiness_base_url=item.readiness_base_url,
                log_name=f"{label}--{item.command.value}",
            )
        )
    return tuple(specs)


__all__ = [
    "BASELINE_CLAIM_SCHEMA",
    "BASELINE_IMPORT_SCHEMA",
    "BaselineStatus",
    "BudgetRefusedError",
    "BudgetState",
    "Clock",
    "GenerationWatchdog",
    "OperatorResult",
    "OperatorRunner",
    "OwnedChild",
    "PortProbe",
    "ReleaseCheck",
    "ResourceProbe",
    "ResourceSample",
    "ServiceLauncher",
    "ServiceSession",
    "ServiceSpec",
    "StepBaseline",
    "StoreReader",
    "WatchdogDecision",
    "admit_resources",
    "baseline_claim",
    "baseline_identity",
    "begin_job",
    "budget_state",
    "claim_baseline",
    "end_job",
    "load_baseline",
    "owned_services",
    "require_budget",
    "scan_store",
    "service_specs",
    "verify_release",
    "write_baseline_result",
]
