"""Small, deterministic orchestration primitives for the Sprint 1 foundation."""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import PurePosixPath
from threading import RLock
from typing import ClassVar

_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_REASON_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
_PATH_SEGMENT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


class JobState(StrEnum):
    """States owned by the application, including every terminal outcome."""

    CREATED = "created"
    QUEUED = "queued"
    RUNNING = "running"
    NO_OP = "no_op"
    NEEDS_REVIEW = "needs_review"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in {
            JobState.NO_OP,
            JobState.NEEDS_REVIEW,
            JobState.UNSUPPORTED,
            JobState.FAILED,
            JobState.COMPLETED,
            JobState.CANCELLED,
        }


class JobTransitionError(ValueError):
    """Raised when a caller attempts a transition the lifecycle cannot represent."""


class QueueCapacityError(RuntimeError):
    """Raised before a job is created when the bounded queue has no capacity."""


class DuplicateJobError(ValueError):
    """Raised when a job identifier would overwrite existing provenance."""


class ArtifactRegistrationError(ValueError):
    """Raised when artifact ownership or project-local output identity is invalid."""


class ArtifactKind(StrEnum):
    """Bounded artifact roles emitted by correction jobs."""

    CORRECTED_IMAGE = "corrected_image"
    VALIDATION_REPORT = "validation_report"
    AUDIT_RECORD = "audit_record"
    DIAGNOSTIC = "diagnostic"


@dataclass(frozen=True, slots=True)
class JobTransition:
    """An immutable state change suitable for a job's in-memory provenance."""

    from_state: JobState
    to_state: JobState
    occurred_at: datetime
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class JobRecord:
    """Application-owned state and transition history without request payload data."""

    job_id: str
    state: JobState
    created_at: datetime
    updated_at: datetime
    transitions: tuple[JobTransition, ...] = ()


@dataclass(frozen=True, slots=True)
class ArtifactRecord:
    """Immutable ownership metadata for one project-local job artifact."""

    artifact_id: str
    owner_job_id: str
    kind: ArtifactKind
    run_directory: str
    relative_path: str
    sha256: str

    def __post_init__(self) -> None:
        if not all(
            isinstance(value, str)
            for value in (
                self.artifact_id,
                self.owner_job_id,
                self.run_directory,
                self.relative_path,
                self.sha256,
            )
        ):
            raise ArtifactRegistrationError("artifact text fields are invalid")
        if not isinstance(self.kind, ArtifactKind):
            raise ArtifactRegistrationError("artifact kind is invalid")
        if not _IDENTIFIER_PATTERN.fullmatch(self.artifact_id):
            raise ArtifactRegistrationError("artifact_id is invalid")
        if not _IDENTIFIER_PATTERN.fullmatch(self.owner_job_id):
            raise ArtifactRegistrationError("owner_job_id is invalid")
        if not _SHA256_PATTERN.fullmatch(self.sha256):
            raise ArtifactRegistrationError("artifact sha256 is invalid")
        run_directory = PurePosixPath(self.run_directory.replace("\\", "/"))
        path = PurePosixPath(self.relative_path.replace("\\", "/"))
        object.__setattr__(self, "run_directory", run_directory.as_posix())
        object.__setattr__(self, "relative_path", path.as_posix())
        if (
            run_directory.is_absolute()
            or ".." in run_directory.parts
            or run_directory.parts[:1] != ("runs",)
            or len(run_directory.parts) < 2
        ):
            raise ArtifactRegistrationError("run directory must be project-local")
        if (
            path.is_absolute()
            or ".." in path.parts
            or path.parts[: len(run_directory.parts)] != run_directory.parts
        ):
            raise ArtifactRegistrationError("artifact path must stay under its owning run")
        if len(path.parts) <= len(run_directory.parts):
            raise ArtifactRegistrationError("artifact path must identify a file")
        if any(
            not _PATH_SEGMENT_PATTERN.fullmatch(segment)
            for segment in (*run_directory.parts, *path.parts)
        ):
            raise ArtifactRegistrationError("artifact path contains an unsafe segment")
        if any(
            segment.rstrip(". ") != segment
            or segment.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES
            for segment in path.parts[1:]
        ):
            raise ArtifactRegistrationError("artifact path is unsafe on Windows")


@dataclass(frozen=True, slots=True)
class CorrectionResult:
    """Terminal job result whose artifacts are owned by exactly that job."""

    job_id: str
    state: JobState
    artifacts: tuple[ArtifactRecord, ...] = ()
    reason_code: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.state, JobState):
            raise ValueError("result state is invalid")
        if not isinstance(self.artifacts, tuple) or any(
            not isinstance(artifact, ArtifactRecord) for artifact in self.artifacts
        ):
            raise ArtifactRegistrationError("result artifacts must be immutable records")
        if not isinstance(self.job_id, str) or not _IDENTIFIER_PATTERN.fullmatch(self.job_id):
            raise ValueError("result job_id is invalid")
        if not self.state.is_terminal:
            raise ValueError("correction result requires a terminal state")
        _validate_reason_code(self.reason_code)
        if any(artifact.owner_job_id != self.job_id for artifact in self.artifacts):
            raise ArtifactRegistrationError("result contains an artifact owned by another job")


class ArtifactRegistry:
    """In-memory ownership index that refuses duplicate or cross-job artifacts."""

    def __init__(self) -> None:
        self._records: dict[str, ArtifactRecord] = {}
        self._paths: set[str] = set()
        self._lock = RLock()

    def register(self, artifact: ArtifactRecord) -> ArtifactRecord:
        with self._lock:
            if artifact.artifact_id in self._records:
                raise ArtifactRegistrationError("artifact_id is already registered")
            canonical_path = artifact.relative_path.casefold()
            if canonical_path in self._paths:
                raise ArtifactRegistrationError("artifact path is already registered")
            self._records[artifact.artifact_id] = artifact
            self._paths.add(canonical_path)
            return artifact

    def for_job(self, job_id: str) -> tuple[ArtifactRecord, ...]:
        with self._lock:
            return tuple(item for item in self._records.values() if item.owner_job_id == job_id)

    @contextmanager
    def publication(self) -> Iterator[None]:
        """Keep disk publication and registry lookups in one exclusive section."""

        with self._lock:
            yield


def _validate_reason_code(reason: str | None) -> None:
    if reason is not None and (
        not isinstance(reason, str) or not _REASON_CODE_PATTERN.fullmatch(reason)
    ):
        raise ValueError("reason must be a bounded machine-readable code")


class JobStateMachine:
    """Validate legal state changes independently of backend implementation."""

    _ALLOWED_TRANSITIONS: ClassVar[dict[JobState, frozenset[JobState]]] = {
        JobState.CREATED: frozenset(
            {
                JobState.QUEUED,
                JobState.NO_OP,
                JobState.NEEDS_REVIEW,
                JobState.UNSUPPORTED,
                JobState.FAILED,
                JobState.CANCELLED,
            }
        ),
        JobState.QUEUED: frozenset(
            {
                JobState.RUNNING,
                JobState.NEEDS_REVIEW,
                JobState.UNSUPPORTED,
                JobState.FAILED,
                JobState.CANCELLED,
            }
        ),
        JobState.RUNNING: frozenset(
            {
                JobState.NO_OP,
                JobState.NEEDS_REVIEW,
                JobState.UNSUPPORTED,
                JobState.FAILED,
                JobState.COMPLETED,
                JobState.CANCELLED,
            }
        ),
    }

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))

    def create(self, job_id: str) -> JobRecord:
        if not isinstance(job_id, str) or not _IDENTIFIER_PATTERN.fullmatch(job_id):
            raise ValueError("job_id is invalid")
        now = self._clock()
        return JobRecord(job_id=job_id, state=JobState.CREATED, created_at=now, updated_at=now)

    def transition(
        self,
        record: JobRecord,
        to_state: JobState,
        *,
        reason: str | None = None,
    ) -> JobRecord:
        _validate_reason_code(reason)
        allowed = self._ALLOWED_TRANSITIONS.get(record.state, frozenset())
        if to_state not in allowed:
            raise JobTransitionError(f"cannot transition from {record.state} to {to_state}")

        occurred_at = self._clock()
        transition = JobTransition(
            from_state=record.state,
            to_state=to_state,
            occurred_at=occurred_at,
            reason=reason,
        )
        return replace(
            record,
            state=to_state,
            updated_at=occurred_at,
            transitions=(*record.transitions, transition),
        )


class InMemoryJobQueue:
    """A bounded, one-worker queue that exposes explicit terminal job paths."""

    def __init__(
        self,
        *,
        max_pending: int,
        worker_limit: int = 1,
        state_machine: JobStateMachine | None = None,
    ) -> None:
        if type(max_pending) is not int or max_pending < 1:
            raise ValueError("max_pending must be at least one")
        if type(worker_limit) is not int or worker_limit != 1:
            raise ValueError("Sprint 1 only permits one CPU worker")
        self._max_pending = max_pending
        self._state_machine = state_machine or JobStateMachine()
        self._pending: deque[str] = deque()
        self._records: dict[str, JobRecord] = {}
        self._active_job_id: str | None = None
        self._lock = RLock()

    @property
    def queue_depth(self) -> int:
        with self._lock:
            return len(self._pending)

    @property
    def records(self) -> dict[str, JobRecord]:
        """Return a shallow copy so callers cannot replace registry entries."""

        with self._lock:
            return self._records.copy()

    def submit(self, job_id: str) -> JobRecord:
        with self._lock:
            if job_id in self._records:
                raise DuplicateJobError(f"job already exists: {job_id}")
            if len(self._pending) >= self._max_pending:
                raise QueueCapacityError("job queue is at capacity")
            record = self._state_machine.transition(
                self._state_machine.create(job_id), JobState.QUEUED
            )
            self._records[job_id] = record
            self._pending.append(job_id)
            return record

    def acquire_next(self) -> JobRecord | None:
        """Claim the next job for the single worker, or return ``None`` when idle."""

        with self._lock:
            if self._active_job_id is not None or not self._pending:
                return None
            job_id = self._pending.popleft()
            record = self._state_machine.transition(self._records[job_id], JobState.RUNNING)
            self._records[job_id] = record
            self._active_job_id = job_id
            return record

    def complete(self, job_id: str, state: JobState, *, reason: str | None = None) -> JobRecord:
        with self._lock:
            if not isinstance(state, JobState) or not state.is_terminal:
                raise JobTransitionError("completion requires a terminal state")
            if state is JobState.CANCELLED:
                raise JobTransitionError("use cancel and acknowledge physical work shutdown")
            record = self._records[job_id]
            record = self._state_machine.transition(record, state, reason=reason)
            if self._records[job_id].state is JobState.QUEUED:
                self._pending.remove(job_id)
            self._records[job_id] = record
            if self._active_job_id == job_id:
                self._active_job_id = None
            return record

    def cancel(self, job_id: str, *, reason: str | None = None) -> JobRecord:
        with self._lock:
            record = self._records[job_id]
            record = self._state_machine.transition(record, JobState.CANCELLED, reason=reason)
            if self._records[job_id].state is JobState.QUEUED:
                self._pending.remove(job_id)
            self._records[job_id] = record
            return record

    def acknowledge_cancelled_work_stopped(self, job_id: str) -> None:
        """Release the worker slot only after cancelled physical work has stopped."""

        with self._lock:
            record = self._records[job_id]
            if self._active_job_id != job_id or record.state is not JobState.CANCELLED:
                raise JobTransitionError("only the active cancelled job can be acknowledged")
            self._active_job_id = None
