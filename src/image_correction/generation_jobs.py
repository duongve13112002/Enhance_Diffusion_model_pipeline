"""Durable generation job store (GEN-PIPELINE, R-165, R-219).

One SQLite file holds the job heads and the artifact index; the bytes (candidates,
reference images, frozen bundle documents) live below the artifact root, one file per
content digest. Every state change is one compare-and-set on the stored state and version,
and a terminal job is immutable in the database itself (a trigger refuses the update), so a
second writer, a late completion after a cancel or a corrupt caller cannot reopen a result.

Fail-closed rules (an allowlist, not a denylist):

* the state column accepts only :class:`GenerationJobState` values and a new row only
  ``accepted``; any other stored value is an integrity error and is never served;
* the terminal set is closed (:data:`TERMINAL_STATES`); only forward edges or an edge to a
  terminal state are legal;
* an artifact is served only after its bytes are re-read and re-hashed against the digest
  committed with its row, and a purged, missing or altered artifact is an error;
* interruption policy (decisions 245, 246): under ``fail``,
  :meth:`GenerationJobStore.recover_interrupted` turns every job a previous process left
  running into a terminal non-pass and never re-runs a stage; under ``resume`` it still ends
  a job in ``correcting`` (``correction_interrupted``), past its deadline or written under
  another configuration, and leaves the rest open for :meth:`GenerationJobStore.claim_resume`,
  one compare-and-set claim per restart that counts against ``max_resumes_per_job``; a job
  that only waited for a manual selection stays open and the service restores its wait
  (decisions 245 and 247);
* every path stays inside the project (resolved links and junctions included), and
  nothing is written to the OS temporary directory.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import stat
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NamedTuple
from uuid import uuid4

from image_correction.deliverable_label import SHA256_HEX, failed_generation_record
from image_correction.image_generation import CANDIDATE_INDEX_DIGITS, MAX_CANDIDATES_PER_JOB
from image_correction.job_queue import (
    DurableJobQueue,
    QueueClaim,
    QueuePosition,
    QueueStates,
    initialize_queue,
    require_legacy_submission_available,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.model_memory_pass import LABEL as MODEL_MEMORY_LABEL
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.safe_artifact_io import (
    NoClobberPublishUnsupportedError,
    publish_no_clobber,
    read_at_most,
    read_bounded_project_file,
    require_safe_project_artifact_path,
)
from image_correction.sqlite_driver import SqliteConnection, SqliteDriver, SqlitePolicy
from image_correction.wait_limits import (
    SQLITE_COUNT_LIMIT_MAX,
    bounded_int32,
    bounded_offset,
    bounded_wait,
    milliseconds_to_seconds,
)

if TYPE_CHECKING:
    from image_correction.audit_receipt import GeneratedSourceDispatch
    from image_correction.config import GenerationAdmissionSettings
    from image_correction.generation_references import GenerationReferenceBundle

# Protocol-bound: schema version of the store file; a different version is refused.
SCHEMA_VERSION: Final = 2
_PRE_QUEUE_SCHEMA_VERSION: Final = 1
# Protocol-bound: record bytes reserved per candidate. Measured with labelled doubles at about
# 550 B (``interruption_policy: fail``) and 650 B (``resume``) per seed; the reserve keeps room
# for an escalation block, generator retry codes and failed seeds
# (``test_generation_n_bound.test_record_bytes_per_candidate_stay_within_the_reserve``).
RECORD_BYTES_PER_CANDIDATE: Final = 4_096
# Protocol-bound: bound of the structured job record (stage evidence documents): 1 MiB of
# job-level evidence plus the per-candidate reserve for the most candidates a job can hold.
MAX_RECORD_BYTES: Final = 1_048_576 + MAX_CANDIDATES_PER_JOB * RECORD_BYTES_PER_CANDIDATE
# Protocol-bound: the stored timestamp format (fixed width, so text order is time order).
_TIME_FORMAT: Final = "%Y-%m-%dT%H:%M:%S.%fZ"
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_JOB_ID = re.compile(r"^gen-[0-9a-f]{24}$")
_REASON = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
# SQLite VM polling interval for deadline and cancellation checks during a SOURCE lookup.
_SQLITE_PROGRESS_OPCODES: Final = 1_000
logger = logging.getLogger(__name__)


class GenerationJobState(StrEnum):
    ACCEPTED = "accepted"
    PLANNING = "planning"
    RETRIEVING = "retrieving"
    ENHANCING = "enhancing"
    GENERATING = "generating"
    VERIFYING = "verifying"
    AWAITING_SELECTION = "awaiting_selection"
    CORRECTING = "correcting"
    COMPLETED = "completed"
    COMPLETED_UNVERIFIED = "completed_unverified"
    NEEDS_REVIEW = "needs_review"
    NOT_COMPLETED = "not_completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"

    @property
    def is_review_pause(self) -> bool:
        return self is GenerationJobState.AWAITING_SELECTION


# Non-terminal states in their only legal order (forward edges only).
NON_TERMINAL_ORDER: Final[tuple[GenerationJobState, ...]] = (
    GenerationJobState.ACCEPTED,
    GenerationJobState.PLANNING,
    GenerationJobState.RETRIEVING,
    GenerationJobState.ENHANCING,
    GenerationJobState.GENERATING,
    GenerationJobState.VERIFYING,
    GenerationJobState.AWAITING_SELECTION,
    GenerationJobState.CORRECTING,
)
# The closed terminal set. ``not_completed`` is a known failure of the best candidate
# (design 3.5); every other value here is on the pre-mortem allowlist. ``correcting`` is not
# terminal: the selected candidate's verdict is already decided and only the optional
# correction (GEN-CORRECT) is outstanding. A job there ends in the generation verdict's own
# terminal state, or ``failed`` / ``correction_interrupted`` when the stage is interrupted
# (a crash or a graceful stop alike); a corrected pass completes it through the same single
# writer.
TERMINAL_STATES: Final[frozenset[GenerationJobState]] = frozenset(
    {
        GenerationJobState.COMPLETED,
        GenerationJobState.COMPLETED_UNVERIFIED,
        GenerationJobState.NEEDS_REVIEW,
        GenerationJobState.NOT_COMPLETED,
        GenerationJobState.FAILED,
        GenerationJobState.CANCELLED,
        GenerationJobState.TIMED_OUT,
    }
)
_ORDER: Final = {state: index for index, state in enumerate(NON_TERMINAL_ORDER)}
# Protocol-bound: the interruption policies of decision 245.
INTERRUPTION_POLICIES: Final = frozenset({"fail", "resume"})
# Safety-bound allowlist (decision 253): the only stages a restart may continue. ``correcting``
# is never in it (a correction is never continued) and ``awaiting_selection`` holds no work.
RESUMABLE_STATES: Final[frozenset[GenerationJobState]] = frozenset(
    {
        GenerationJobState.ACCEPTED,
        GenerationJobState.PLANNING,
        GenerationJobState.RETRIEVING,
        GenerationJobState.ENHANCING,
        GenerationJobState.GENERATING,
        GenerationJobState.VERIFYING,
    }
)
# Q2 (decisions 375, 378): the terminal states a store-written ending (crash recovery, refused
# resume) may deliver an intact stored candidate for, unverified. ``cancelled`` never does.
NO_VERDICT_STATES: Final[frozenset[GenerationJobState]] = frozenset(
    {GenerationJobState.FAILED, GenerationJobState.TIMED_OUT}
)
CANCELLED_BY_CALLER: Final = "cancelled_by_caller"
# ``request``, ``request_image``, ``plan`` and ``prompt`` are the inputs a resume re-reads; they
# hold prompt text or caller images, so retention purges them with the image bytes.
ARTIFACT_KINDS: Final = frozenset(
    {
        "candidate",
        "reference",
        "bundle",
        "service_bundle",
        "verdicts",
        "request",
        "request_image",
        "request_mask",
        "plan",
        "prompt",
        "merged_reply",
    }
)
# Kinds that hold image bytes or prompt text and are purged by retention; the evidence
# documents stay. ``merged_reply`` is the received text of a merged VLM call (it carries the
# model-written prompt); its digests stay in the job record.
PURGED_KINDS: Final = frozenset(
    {
        "candidate",
        "reference",
        "request",
        "request_image",
        "request_mask",
        "plan",
        "prompt",
        "merged_reply",
    }
)
_MEDIA_TYPES: Final = frozenset(
    {"image/png", "image/jpeg", "image/webp", "application/json", "application/octet-stream"}
)


class GenerationJobStoreError(RuntimeError):
    """The store refused an operation (fixed ``code``, never caller text)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class GenerationJobConflictError(GenerationJobStoreError):
    """A compare-and-set lost, or an idempotency key was reused for another request."""


class GenerationArtifactError(GenerationJobStoreError):
    """An artifact is missing, purged or does not match its committed digest."""


@dataclass(frozen=True, slots=True)
class GenerationStoreLimits:
    """The validated store policy (``generation_pipeline.store``)."""

    busy_timeout_ms: int
    idempotency_ttl_seconds: int
    retention_seconds: int
    max_recovery_jobs: int
    interruption_policy: str
    # How many restarts one job may be resumed by (decision 246 d); the next one ends it
    # ``failed`` with ``max_resumes_exceeded``. 0 is valid: every interruption then fails.
    max_resumes_per_job: int
    max_resumes_bound: int

    def __post_init__(self) -> None:
        if (
            type(self.busy_timeout_ms) is not int
            or self.busy_timeout_ms <= 0
            or type(self.idempotency_ttl_seconds) is not int
            or self.idempotency_ttl_seconds < 1
            or type(self.retention_seconds) is not int
            or self.retention_seconds < 1
            or type(self.max_recovery_jobs) is not int
            or not 0 < self.max_recovery_jobs <= SQLITE_COUNT_LIMIT_MAX
            or self.interruption_policy not in INTERRUPTION_POLICIES
            or type(self.max_resumes_per_job) is not int
            or self.max_resumes_per_job < 0
            or type(self.max_resumes_bound) is not int
            or self.max_resumes_bound < 0
            or self.max_resumes_per_job > self.max_resumes_bound
        ):
            raise ValueError("generation store limits are invalid")


@dataclass(frozen=True, slots=True)
class ResumeClaim:
    """The outcome of :meth:`GenerationJobStore.claim_resume`: the claimed job (its record now
    counts this resume), or the terminal state the claim itself had to write."""

    job: GenerationJob
    terminal: tuple[GenerationJobState, str] | None


@dataclass(frozen=True, slots=True)
class TerminalProposal:
    """A bound generation result to keep if the caller cancelled its optional correction."""

    state: GenerationJobState
    reason: str
    update: Mapping[str, Any]
    replace_record: bool


@dataclass(frozen=True, slots=True)
class GenerationJob:
    """One job head as stored; ``record`` holds the stage evidence documents."""

    job_id: str
    actor_id: str
    state: GenerationJobState
    version: int
    request_sha256: str
    config_sha256: str
    created_at: datetime
    updated_at: datetime
    # None only for the view of a job that still waits in the queue: its working time, and so its
    # deadline, starts at the claim. Every stored row has one.
    deadline_at: datetime | None
    terminal_at: datetime | None
    cancel_requested: bool
    reason_code: str | None
    record: Mapping[str, Any]
    # The job's place in the waiting queue as read with it. None for a job of an earlier build.
    queue: QueuePosition | None = None

    @property
    def stored_deadline(self) -> datetime:
        """The deadline of a stored row; the view of a waiting job has none to compare with."""
        if self.deadline_at is None:
            raise GenerationJobStoreError("job_not_started")
        return self.deadline_at

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL_STATES


@dataclass(frozen=True, slots=True)
class GenerationArtifact:
    job_id: str
    kind: str
    ordinal: int
    sha256: str
    byte_size: int
    media_type: str
    relative_path: str
    purge_at: datetime | None
    purged_at: datetime | None


def _resume_count(record: Mapping[str, Any]) -> int | None:
    """The resumes a record already counts; ``None`` for a malformed value (exhausted)."""

    value = record.get("resumes", 0)
    return value if type(value) is int and value >= 0 else None


def _cancelled_record(
    current: Mapping[str, Any], update: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Keep diagnostics, dropping a result or proof proposed for a different state."""

    record = {**current, **(update or {}), "failure": CANCELLED_BY_CALLER}
    for key in ("result", "deliverable", "pass_proof", "measurement"):
        record.pop(key, None)
    labels = record.get("labels")
    if isinstance(labels, list) and MODEL_MEMORY_LABEL in labels:
        remaining = [label for label in labels if label != MODEL_MEMORY_LABEL]
        if remaining:
            record["labels"] = remaining
        else:
            del record["labels"]
    return record


def _candidate_entries(section: object) -> tuple[tuple[int, str], ...]:
    """``(index, sha256)`` of the candidates a record section (``generation`` or ``progress``)
    lists, in index order; a malformed entry is skipped, never repaired."""

    items = section.get("candidates") if isinstance(section, Mapping) else None
    if not isinstance(items, list):
        return ()
    found: dict[int, str] = {}
    for item in items:
        if not isinstance(item, Mapping):
            continue
        index, digest = item.get("index"), item.get("sha256")
        if type(index) is int and index >= 0 and isinstance(digest, str):
            found.setdefault(index, digest)
    return tuple(sorted(found.items()))


class GeneratedPicture(NamedTuple):
    """The job that generated a stored picture, its original prompt's digest and the digest of
    the bytes the store verified. Derived bytes have another digest, so they are another picture.
    """

    job_id: str
    prompt_sha256: str
    sha256: str


def generated_candidate_index(record: Mapping[str, Any], sha256: str) -> int | None:
    """The index of the candidate with this digest that the job's generator made, or None."""

    section = record.get("generation")
    if not isinstance(section, Mapping) or "source" in section:
        return None
    match section.get("seed_kind"):
        # Protocol-bound: the kinds a generator's pictures have. An adopted edit source or canvas
        # has the kind ``none`` and names its origin under ``source``.
        case "seed" | "slot_index":
            entries = _candidate_entries(section)
            return next((index for index, item in entries if item == sha256), None)
        case _:
            return None


def new_job_id() -> str:
    """A server-generated identifier: lowercase hex only, so it is a safe file name on
    every platform and cannot collide case-insensitively or name a reserved device."""

    return "gen-" + uuid4().hex[:24]


def legal_transition(old: GenerationJobState, new: GenerationJobState) -> bool:
    """Forward edges between non-terminal states, or any edge to a terminal state."""

    if old in TERMINAL_STATES or old == new:
        return False
    if new in TERMINAL_STATES:
        return True
    if new is GenerationJobState.AWAITING_SELECTION:
        return old is GenerationJobState.VERIFYING
    if new is GenerationJobState.CORRECTING:
        return old in {GenerationJobState.VERIFYING, GenerationJobState.AWAITING_SELECTION}
    return _ORDER[new] > _ORDER[old]


def _stamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise ValueError("generation store times must be UTC")
    return value.astimezone(UTC).strftime(_TIME_FORMAT)


def _parse(value: str) -> datetime:
    return datetime.strptime(value, _TIME_FORMAT).replace(tzinfo=UTC)


def _identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or _IDENTIFIER.fullmatch(value) is None:
        raise ValueError(f"{label} is invalid")
    return value


def _digest(value: object, label: str) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ValueError(f"{label} is invalid")
    return value


def _record_json(record: Mapping[str, Any]) -> str:
    def encode(value: Mapping[str, Any]) -> str:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

    if "requirement_verdicts" in record:
        record = dict(record)
        block = record.pop("requirement_verdicts")
        binding = requirement_verdict_candidate(record)
        if binding is not None and isinstance(block, Mapping):
            bound = (
                type(block.get("candidate_index")) is int
                and (block["candidate_index"], block.get("candidate_sha256")) == binding
            )
            if bound:
                text = encode({**record, "requirement_verdicts": block})
                if len(text) <= MAX_RECORD_BYTES:
                    return text
            # Drop mismatched evidence and reserve the full store budget for the base record.
            marker = {
                "candidate_index": binding[0],
                "candidate_sha256": binding[1],
                "available": False,
            }
            if bound:
                marker["omitted"] = "record_limit"
            if len(encode(marker)) <= len(encode(block)):
                text = encode({**record, "requirement_verdicts": marker})
                if len(text) <= MAX_RECORD_BYTES:
                    return text

    text = encode(record)
    if len(text) > MAX_RECORD_BYTES:
        raise GenerationJobStoreError("record_too_large")
    return text


def requirement_verdict_candidate(record: Mapping[str, Any]) -> tuple[int, str] | None:
    """Identify the raw selected candidate, or the top-ranked candidate before selection."""

    ranking = record.get("ranking")
    if not ranking or not isinstance(ranking, list):
        return None
    result, deliverable = record.get("result"), record.get("deliverable")
    if isinstance(result, Mapping) and "selected_candidate" in result:
        index = result["selected_candidate"]
    elif isinstance(deliverable, Mapping):
        index = deliverable.get("candidate_index")
    else:
        top = ranking[0]
        index = top.get("candidate_index") if isinstance(top, Mapping) else None
    if type(index) is not int or index < 0:
        return None
    matches = [
        row.get("candidate_sha256")
        for row in ranking
        if isinstance(row, Mapping)
        and type(row.get("candidate_index")) is int
        and row["candidate_index"] == index
    ]
    if len(matches) != 1:
        return None
    digest = matches[0]
    if not isinstance(digest, str) or SHA256_HEX.fullmatch(digest) is None:
        return None
    generation = record.get("generation")
    if (
        isinstance(generation, Mapping)
        and "candidates" in generation
        and (index, digest) not in _candidate_entries(generation)
    ):
        return None
    if isinstance(deliverable, Mapping) and (
        type(deliverable.get("candidate_index")) is not int
        or deliverable["candidate_index"] != index
        or deliverable.get("generation_candidate_sha256") != digest
    ):
        return None
    return index, digest


_TABLES = (
    """
CREATE TABLE IF NOT EXISTS generation_store_meta (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    schema_version INTEGER NOT NULL,
    store_instance_id TEXT NOT NULL
)""",
    """
CREATE TABLE IF NOT EXISTS generation_jobs (
    job_id TEXT PRIMARY KEY,
    actor_id TEXT NOT NULL,
    state TEXT NOT NULL,
    version INTEGER NOT NULL,
    request_sha256 TEXT NOT NULL,
    config_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deadline_at TEXT NOT NULL,
    terminal_at TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    reason_code TEXT,
    record_json TEXT NOT NULL
)""",
    """
CREATE TABLE IF NOT EXISTS generation_idempotency (
    key_sha256 TEXT PRIMARY KEY,
    actor_id TEXT NOT NULL,
    request_sha256 TEXT NOT NULL,
    job_id TEXT NOT NULL REFERENCES generation_jobs(job_id),
    created_at TEXT NOT NULL
)""",
    """
CREATE TABLE IF NOT EXISTS generation_artifacts (
    job_id TEXT NOT NULL REFERENCES generation_jobs(job_id),
    kind TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    media_type TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    purge_at TEXT,
    purged_at TEXT,
    deletion_completed_at TEXT,
    PRIMARY KEY (job_id, kind, ordinal)
)""",
)


def _trigger_statements() -> tuple[str, ...]:
    """The database-side guards: an allowlisted state, an immutable terminal row."""

    states = ",".join(f"'{state.value}'" for state in GenerationJobState)
    terminal = ",".join(f"'{state.value}'" for state in sorted(TERMINAL_STATES))
    return (
        "CREATE TRIGGER IF NOT EXISTS generation_jobs_insert_accepted "
        "BEFORE INSERT ON generation_jobs WHEN NEW.state != 'accepted' OR NEW.version != 1 "
        "BEGIN SELECT RAISE(ABORT, 'a new generation job starts accepted at version 1'); END",
        "CREATE TRIGGER IF NOT EXISTS generation_jobs_state_allowlist "
        "BEFORE UPDATE OF state ON generation_jobs "
        f"WHEN NEW.state NOT IN ({states}) "
        "BEGIN SELECT RAISE(ABORT, 'unknown generation job state'); END",
        "CREATE TRIGGER IF NOT EXISTS generation_jobs_terminal_immutable "
        "BEFORE UPDATE ON generation_jobs "
        f"WHEN OLD.state IN ({terminal}) "
        "BEGIN SELECT RAISE(ABORT, 'a terminal generation job is immutable'); END",
        "CREATE TRIGGER IF NOT EXISTS generation_jobs_no_delete "
        "BEFORE DELETE ON generation_jobs "
        "BEGIN SELECT RAISE(ABORT, 'generation jobs are never deleted'); END",
    )


class GenerationJobStore:
    """SQLite WAL job heads plus content-addressed artifact files, all project-contained."""

    def __init__(
        self,
        project_root: str | Path,
        database_path: str | Path,
        artifact_root: str | Path,
        limits: GenerationStoreLimits,
        sqlite_policy: SqlitePolicy,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        *,
        vlm_backend_sharing: tuple[dict[str, Any], ...] | None = None,
    ) -> None:
        if not isinstance(limits, GenerationStoreLimits):
            raise TypeError("limits must be GenerationStoreLimits")
        # Only runtime composition has a validated profile. Freeze its diagnostic at admission,
        # even if the job fails before any stage has written progress.
        self._initial_record = _record_json(
            {} if vlm_backend_sharing is None else {"vlm_backend_sharing": vlm_backend_sharing}
        )
        self._limits = limits
        self._clock = clock
        self._project_root = resolve_project_root(project_root)
        self._sqlite = SqliteDriver(sqlite_policy)
        try:
            self._database_path = resolve_project_path(
                self._project_root, database_path, approved_directories=None
            )
            self._artifact_root = resolve_project_path(
                self._project_root, artifact_root, approved_directories=None
            )
        except ProjectPathError as error:
            raise GenerationJobStoreError("store_path_outside_project") from error
        if self._database_path == self._artifact_root:
            raise GenerationJobStoreError("store_paths_must_differ")
        self._database_path.parent.mkdir(parents=True, exist_ok=True)
        self._artifact_root.mkdir(parents=True, exist_ok=True)
        # Re-resolve after creation: a link made in between must still stay inside.
        try:
            self._database_path = resolve_project_path(
                self._project_root, self._database_path, approved_directories=None
            )
            self._artifact_root = resolve_project_path(
                self._project_root,
                self._artifact_root,
                approved_directories=None,
                require_exists=True,
            )
        except ProjectPathError as error:
            raise GenerationJobStoreError("store_path_outside_project") from error
        if not self._artifact_root.is_dir():
            raise GenerationJobStoreError("artifact_root_not_a_directory")
        self._initialize()

    @property
    def database_path(self) -> Path:
        return self._database_path

    @property
    def artifact_root(self) -> Path:
        return self._artifact_root

    @property
    def limits(self) -> GenerationStoreLimits:
        return self._limits

    def waiting_queue(
        self,
        settings: GenerationAdmissionSettings,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> DurableJobQueue:
        return DurableJobQueue(
            project_root=self._project_root,
            database=self._database_path,
            connection=self._connection,
            write=self._write,
            states=QueueStates(
                GenerationJobState.ACCEPTED,
                GenerationJobState.ACCEPTED,
                GenerationJobState.CANCELLED,
                GenerationJobState.TIMED_OUT,
                GenerationJobState.FAILED,
                frozenset(TERMINAL_STATES),
            ),
            settings=settings.queue,
            clock=self._clock if clock is None else clock,
            legacy_conflict=self._queue_legacy_conflict,
            job_registered=self._queue_job_registered,
            key_lifetime=self._idempotency_lifetime(),
        )

    def _idempotency_lifetime(self) -> timedelta:
        return timedelta(seconds=bounded_offset(self._limits.idempotency_ttl_seconds))

    @staticmethod
    def _legacy_idempotency(connection: SqliteConnection, key_hash: str) -> Any:
        # Queue receipts own queued keys, including jobs registered by an earlier version.
        return connection.execute(
            "SELECT request_sha256, job_id, created_at FROM generation_idempotency "
            "WHERE key_sha256=? AND job_id NOT IN (SELECT job_id FROM job_queue_entries)",
            (key_hash,),
        ).fetchone()

    @staticmethod
    def _queue_job_registered(connection: SqliteConnection, job_id: str) -> bool:
        return (
            connection.execute("SELECT 1 FROM generation_jobs WHERE job_id=?", (job_id,)).fetchone()
            is not None
        )

    def _queue_legacy_conflict(
        self, connection: SqliteConnection, job_id: str, actor: str, key: str, now: datetime
    ) -> bool:
        if _JOB_ID.fullmatch(job_id) is None:
            raise ValueError("job_id is invalid")
        if self._queue_job_registered(connection, job_id):
            return True
        key_hash = hashlib.sha256(f"{actor}\0{key}".encode()).hexdigest()
        prior = self._legacy_idempotency(connection, key_hash)
        return prior is not None and now - _parse(str(prior[2])) < self._idempotency_lifetime()

    # --- connections -----------------------------------------------------------------

    @contextmanager
    def _connection(self, *, busy_timeout_ms: int | None = None) -> Iterator[SqliteConnection]:
        try:
            path = resolve_project_path(
                self._project_root, self._database_path, approved_directories=None
            )
        except ProjectPathError as error:
            raise GenerationJobStoreError("store_path_outside_project") from error
        if path != self._database_path:
            raise GenerationJobStoreError("store_path_changed")
        wait = self._limits.busy_timeout_ms if busy_timeout_ms is None else busy_timeout_ms
        connection = self._sqlite.connect(
            path,
            timeout=bounded_wait(milliseconds_to_seconds(wait)),
            isolation_level=None,
        )
        try:
            connection.execute(f"PRAGMA busy_timeout = {bounded_int32(wait)}")
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection
        finally:
            connection.close()

    @contextmanager
    def _write(self) -> Iterator[SqliteConnection]:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
            except BaseException:
                with suppress(Exception):
                    connection.execute("ROLLBACK")
                raise
            connection.execute("COMMIT")

    def _initialize(self) -> None:
        with self._connection() as connection:
            mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()
            if mode is None or str(mode[0]).lower() != "wal":
                raise GenerationJobStoreError("wal_unavailable")
        with self._write() as connection:
            row = connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
                ("generation_store_meta",),
            ).fetchone()
            if row is not None:
                versions = [
                    item[0]
                    for item in connection.execute(
                        "SELECT schema_version FROM generation_store_meta"
                    )
                ]
                if versions not in ([_PRE_QUEUE_SCHEMA_VERSION], [SCHEMA_VERSION]):
                    raise GenerationJobStoreError("store_schema_incompatible")
            # The state allowlist grew (``correcting``): a file created by an older build keeps
            # its old trigger under ``IF NOT EXISTS``, so the allowlist is always recreated.
            connection.execute("DROP TRIGGER IF EXISTS generation_jobs_state_allowlist")
            for statement in (*_TABLES, *_trigger_statements()):
                connection.execute(statement)
            columns = connection.execute("PRAGMA table_info(generation_artifacts)").fetchall()
            if not any(column[1] == "deletion_completed_at" for column in columns):
                connection.execute(
                    "ALTER TABLE generation_artifacts ADD COLUMN deletion_completed_at TEXT"
                )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS generation_artifacts_pending_purge "
                "ON generation_artifacts (job_id, kind, ordinal) "
                "WHERE purge_at IS NOT NULL AND deletion_completed_at IS NULL"
            )
            connection.execute(
                "INSERT OR IGNORE INTO generation_store_meta"
                "(id, schema_version, store_instance_id) VALUES (1, ?, ?)",
                (SCHEMA_VERSION, uuid4().hex),
            )
            initialize_queue(connection)
            connection.execute(
                "UPDATE generation_store_meta SET schema_version=? WHERE schema_version=?",
                (SCHEMA_VERSION, _PRE_QUEUE_SCHEMA_VERSION),
            )

    # --- jobs ------------------------------------------------------------------------

    def create_job(
        self,
        *,
        actor_id: str,
        idempotency_key: str,
        request_sha256: str,
        config_sha256: str,
        deadline_at: datetime,
        now: datetime,
        job_id: str | None = None,
        queue_claim: tuple[DurableJobQueue, QueueClaim] | None = None,
    ) -> tuple[GenerationJob, bool]:
        """Create a job, or return the prior job of the same actor, key and request.

        The key is scoped to the actor, so another actor's identical key makes its own job
        and learns nothing. The same key with another request digest is a conflict; a key
        older than ``idempotency_ttl_seconds`` is released and starts a new job.
        """

        actor = _identifier(actor_id, "actor_id")
        key = _identifier(idempotency_key, "idempotency_key")
        request = _digest(request_sha256, "request_sha256")
        config = _digest(config_sha256, "config_sha256")
        transaction = self._write()
        accepted = now
        if queue_claim is not None:
            queue, claim = queue_claim
            if (
                queue.database_path != self.database_path
                or claim.receipt.job_id != job_id
                or claim.receipt.deadline_at != deadline_at
                or claim.receipt.started_at is None
            ):
                raise GenerationJobConflictError("queue_claim_mismatch")
            transaction = queue.register_inputs(
                claim, actor_id=actor, idempotency_key=key, request_sha256=request
            )
            now = claim.receipt.started_at
            accepted = claim.receipt.accepted_at
        identifier = new_job_id() if job_id is None else job_id
        if _JOB_ID.fullmatch(identifier) is None:
            raise ValueError("job_id is invalid")
        key_sha256 = hashlib.sha256(f"{actor}\0{key}".encode()).hexdigest()
        with transaction as connection:
            if queue_claim is None:
                require_legacy_submission_available(
                    connection,
                    job_id=identifier,
                    actor_id=actor,
                    idempotency_key=key,
                    now=now,
                    key_lifetime=self._idempotency_lifetime(),
                )
                prior = self._legacy_idempotency(connection, key_sha256)
                if prior is not None and now - _parse(str(prior[2])) < self._idempotency_lifetime():
                    if str(prior[0]) != request:
                        raise GenerationJobConflictError("idempotency_key_reused")
                    return self._load(connection, str(prior[1])), False
                connection.execute(
                    "DELETE FROM generation_idempotency WHERE key_sha256 = ?", (key_sha256,)
                )
            elif self._queue_job_registered(connection, identifier):
                existing = self._load(connection, identifier)
                if (
                    existing.actor_id != actor
                    or existing.request_sha256 != request
                    or existing.deadline_at != deadline_at
                    or existing.config_sha256 != config
                ):
                    raise GenerationJobConflictError("queue_claim_mismatch")
                return existing, False
            stamp = _stamp(now)
            connection.execute(
                "INSERT INTO generation_jobs(job_id, actor_id, state, version, request_sha256, "
                "config_sha256, created_at, updated_at, deadline_at, record_json) "
                "VALUES (?, ?, 'accepted', 1, ?, ?, ?, ?, ?, ?)",
                (
                    identifier,
                    actor,
                    request,
                    config,
                    _stamp(accepted),
                    stamp,
                    _stamp(deadline_at),
                    self._initial_record,
                ),
            )
            if queue_claim is None:
                connection.execute(
                    "INSERT INTO generation_idempotency(key_sha256, actor_id, request_sha256, "
                    "job_id, created_at) VALUES (?, ?, ?, ?, ?)",
                    (key_sha256, actor, request, identifier, stamp),
                )
            return self._load(connection, identifier), True

    def lookup_replay(
        self, *, actor_id: str, idempotency_key: str, request_sha256: str, now: datetime
    ) -> GenerationJob | None:
        """The live job of this actor, key and request, or ``None`` (read only).

        The same key with another request digest is a conflict, exactly as in
        :meth:`create_job`; an expired key replays nothing.
        """

        actor = _identifier(actor_id, "actor_id")
        key = _identifier(idempotency_key, "idempotency_key")
        request = _digest(request_sha256, "request_sha256")
        key_sha256 = hashlib.sha256(f"{actor}\0{key}".encode()).hexdigest()
        with self._connection() as connection:
            lifetime = self._idempotency_lifetime()
            prior = self._legacy_idempotency(connection, key_sha256)
            # An expired pre-queue row must not hide a live queued job that reused its key.
            if prior is None or now - _parse(str(prior[2])) >= lifetime:
                prior = connection.execute(
                    "SELECT q.request_hash, q.job_id, q.accepted FROM job_queue_entries AS q "
                    "JOIN generation_jobs AS j ON j.job_id=q.job_id "
                    "WHERE q.actor=? AND q.key_hash=?",
                    (actor, hashlib.sha256(key.encode()).hexdigest()),
                ).fetchone()
                if prior is None or now - datetime.fromisoformat(str(prior[2])) >= lifetime:
                    return None
            if str(prior[0]) != request:
                raise GenerationJobConflictError("idempotency_key_reused")
            return self._load(connection, str(prior[1]))

    def get_job(self, job_id: str) -> GenerationJob | None:
        _identifier(job_id, "job_id")
        with self._connection() as connection:
            try:
                return self._load(connection, job_id)
            except KeyError:
                return None

    def count_open(self) -> int:
        terminal = ",".join(f"'{state.value}'" for state in sorted(TERMINAL_STATES))
        with self._connection() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) FROM generation_jobs WHERE state NOT IN ({terminal})"
            ).fetchone()
        return int(row[0])

    def transition(
        self,
        job_id: str,
        *,
        expected_version: int,
        to_state: GenerationJobState,
        record_update: Mapping[str, Any] | None = None,
    ) -> GenerationJob:
        """Move a non-terminal job forward by one compare-and-set (terminal: use finalize)."""

        if to_state in TERMINAL_STATES:
            raise GenerationJobStoreError("use_finalize_for_terminal_states")
        with self._write() as connection:
            job = self._load(connection, job_id)
            self._require_cas(job, expected_version, to_state)
            return self._update(connection, job, to_state, None, record_update, terminal_at=None)

    def advance_run(
        self,
        job_id: str,
        *,
        expected_resumes: int,
        to_state: GenerationJobState,
        record_update: Mapping[str, Any],
    ) -> GenerationJob:
        """Advance the owning run, or merge its evidence when resuming an earlier stage."""

        if to_state in TERMINAL_STATES:
            raise GenerationJobStoreError("use_finalize_for_terminal_states")
        with self._write() as connection:
            job = self._load(connection, job_id)
            if job.terminal:
                raise GenerationJobConflictError("job_already_terminal")
            if _resume_count(job.record) != expected_resumes:
                raise GenerationJobConflictError("job_superseded")
            if legal_transition(job.state, to_state):
                state = to_state
            elif expected_resumes > 0:
                state = job.state
            else:
                raise GenerationJobConflictError("illegal_transition")
            return self._update(connection, job, state, None, record_update, terminal_at=None)

    def finalize(
        self,
        job_id: str,
        *,
        expected_version: int | None,
        terminal_state: GenerationJobState,
        reason_code: str | None,
        record_update: Mapping[str, Any] | None,
        now: datetime,
        replace_record: bool = False,
        expected_resumes: int | None = None,
        correction_cancel: TerminalProposal | None = None,
    ) -> tuple[GenerationJob, bool]:
        """Move a job to a terminal state; ``(job, applied)``.

        With ``expected_version`` the update is a strict compare-and-set (a lost race
        raises :class:`GenerationJobConflictError`). With ``None`` the job is finalized only
        if it is still open, and ``applied`` is False when another writer already won
        (cancel/completion races: exactly one terminal state is ever written).
        ``expected_resumes`` fences the writer like :meth:`merge_record`: a run or claimant
        that a later resume superseded is refused with ``job_superseded`` and can never end
        or overwrite the record of the resumed run (checked in the same transaction).
        ``replace_record`` stores ``record_update`` instead of merging it into the stored
        record: the terminal write of a job whose record outgrew its bound (a refused
        ``record_too_large`` can never keep a job open).
        On an open current row, a committed cancel wins here. A selection with an optional
        correction can supply the independently evaluated generation outcome for that case.
        """

        self._validate_terminal(terminal_state, reason_code, record_update)
        with self._write() as connection:
            job = self._load(connection, job_id)
            if job.terminal:
                if expected_version is not None:
                    raise GenerationJobConflictError("job_already_terminal")
                return job, False
            if expected_resumes is not None and _resume_count(job.record) != expected_resumes:
                raise GenerationJobConflictError("job_superseded")
            if expected_version is not None:
                self._require_cas(job, expected_version, terminal_state)
            if job.cancel_requested:
                if correction_cancel is not None:
                    terminal_state = correction_cancel.state
                    reason_code = correction_cancel.reason
                    record_update = correction_cancel.update
                    replace_record = correction_cancel.replace_record
                    self._validate_terminal(terminal_state, reason_code, record_update)
                else:
                    terminal_state = GenerationJobState.CANCELLED
                    reason_code = CANCELLED_BY_CALLER
                    record_update = _cancelled_record(
                        {} if replace_record else job.record, record_update
                    )
                    replace_record = True
            updated = self._update(
                connection,
                job,
                terminal_state,
                reason_code,
                record_update,
                terminal_at=now,
                replace_record=replace_record,
            )
            self._schedule_purge(connection, job_id, now, only_open=True)
            return updated, True

    @staticmethod
    def _validate_terminal(
        state: GenerationJobState, reason: str | None, update: Mapping[str, Any] | None
    ) -> None:
        if state not in TERMINAL_STATES:
            raise GenerationJobStoreError("not_a_terminal_state")
        if state is GenerationJobState.COMPLETED and not (
            update is not None and update.get("pass_proof")
        ):
            # Defence in depth: the only pass carries the proof its single writer built.
            raise GenerationJobStoreError("completed_requires_pass_proof")
        if reason is not None and _REASON.fullmatch(reason) is None:
            raise ValueError("reason_code is invalid")

    def request_cancel(self, job_id: str) -> GenerationJob:
        """Record a cancel request on an open job (a no-op on a terminal one)."""

        with self._write() as connection:
            job = self._load(connection, job_id)
            if job.terminal or job.cancel_requested:
                return job
            connection.execute(
                "UPDATE generation_jobs SET cancel_requested = 1, version = version + 1 "
                "WHERE job_id = ? AND version = ?",
                (job_id, job.version),
            )
            return self._load(connection, job_id)

    def recover_interrupted(
        self, *, now: datetime, config_sha256: str, not_begun: frozenset[str] = frozenset()
    ) -> tuple[tuple[str, GenerationJobState, str], ...]:
        """Apply ``interruption_policy`` to every job a previous process left running.

        Policy ``fail`` (decision 245): no stage is re-run and nothing is resumed. A job in
        ``correcting`` is ``failed`` with ``correction_interrupted`` (decision 253, under
        either policy), another open job with a committed cancel ends ``cancelled``, one
        past its deadline is ``timed_out``, one written under another
        configuration is ``failed`` with ``config_changed`` and the rest are ``failed`` with
        ``interrupted``. Policy ``resume`` ends the same first three and leaves the rest
        open: :meth:`resumable_jobs` lists them and :meth:`claim_resume` takes one. A job in
        ``awaiting_selection`` has no running work, so it is left open: the service restores
        its wait (see :meth:`waiting_selection_jobs`). Bounded pages; the backlog is never
        refused as a whole, and one unwritable record never stops the others.

        ``not_begun`` names registered jobs whose inputs the queue still holds: no stage of
        them ever ran, so nothing was interrupted and the service starts them from the queue.
        """

        _digest(config_sha256, "config_sha256")
        terminal = ",".join(f"'{state.value}'" for state in sorted(TERMINAL_STATES))
        waiting = f"'{GenerationJobState.AWAITING_SELECTION.value}'"
        recovered: list[tuple[str, GenerationJobState, str]] = []
        skipped: set[str] = set(not_begun)
        while True:
            with self._connection() as connection:
                rows = connection.execute(
                    f"SELECT job_id FROM generation_jobs WHERE state NOT IN ({terminal}, "
                    f"{waiting}) ORDER BY created_at LIMIT ?",
                    (self._limits.max_recovery_jobs + len(skipped),),
                ).fetchall()
            pending = [str(row[0]) for row in rows if str(row[0]) not in skipped]
            if not pending:
                return tuple(recovered)
            for job_id in pending[: self._limits.max_recovery_jobs]:
                try:
                    outcome = self._recover_one(job_id, now=now, config_sha256=config_sha256)
                except GenerationJobStoreError:
                    # Left open and reported by the next start; the rest still recover.
                    skipped.add(job_id)
                    continue
                if outcome is None:
                    skipped.add(job_id)  # left open for a resume claim: not listed again here
                else:
                    recovered.append(outcome)

    def _recover_one(
        self, job_id: str, *, now: datetime, config_sha256: str
    ) -> tuple[str, GenerationJobState, str] | None:
        for replace in (False, True):
            try:
                with self._write() as connection:
                    job = self._load(connection, job_id)
                    if job.terminal or job.state is GenerationJobState.AWAITING_SELECTION:
                        return None
                    update: dict[str, Any] = {"recovered": True}
                    if job.state is GenerationJobState.CORRECTING:
                        # Under either policy (decisions 245, 246, 253) the job ends ``failed``,
                        # never ``needs_review`` (the product is automatic). The selected
                        # candidate, its generation verdict and the digests stay in the record
                        # and are returned; a correction is never continued.
                        state, reason = GenerationJobState.FAILED, "correction_interrupted"
                        previous = job.record.get("correction")
                        update["correction"] = {
                            **(dict(previous) if isinstance(previous, Mapping) else {}),
                            "status": "interrupted",
                        }
                        result = job.record.get("result")
                        if isinstance(result, Mapping):
                            update["result"] = {**result, "passed": False}
                    elif job.cancel_requested:
                        state, reason = GenerationJobState.CANCELLED, CANCELLED_BY_CALLER
                    elif job.stored_deadline <= now:
                        state, reason = GenerationJobState.TIMED_OUT, "deadline_exceeded"
                    elif job.config_sha256 != config_sha256:
                        state, reason = GenerationJobState.FAILED, "config_changed"
                    elif self._limits.interruption_policy == "resume":
                        return None
                    else:
                        state, reason = GenerationJobState.FAILED, "interrupted"
                    update["failure"] = reason
                    if state in NO_VERDICT_STATES:
                        update.update(self._failed_update(connection, job, state, reason, update))
                    if state is GenerationJobState.CANCELLED:
                        update = _cancelled_record({} if replace else job.record, update)
                    self._update(
                        connection,
                        job,
                        state,
                        reason,
                        update,
                        terminal_at=now,
                        replace_record=replace or state is GenerationJobState.CANCELLED,
                    )
                    self._schedule_purge(connection, job_id, now, only_open=False)
                return job_id, state, reason
            except GenerationJobStoreError as error:
                if error.code != "record_too_large" or replace:
                    raise
        return None

    def waiting_selection_jobs(self) -> tuple[GenerationJob, ...]:
        """Jobs that only wait for a manual selection (no stage runs for them), oldest
        first and bounded by ``max_recovery_jobs``."""

        with self._connection() as connection:
            rows = connection.execute(
                "SELECT job_id FROM generation_jobs WHERE state = ? ORDER BY created_at LIMIT ?",
                (GenerationJobState.AWAITING_SELECTION.value, self._limits.max_recovery_jobs),
            ).fetchall()
            return tuple(self._load(connection, str(row[0])) for row in rows)

    def resumable_jobs(self, *, exclude: frozenset[str] = frozenset()) -> tuple[GenerationJob, ...]:
        """Open jobs in a :data:`RESUMABLE_STATES` stage, oldest first, at most
        ``max_recovery_jobs`` of them, skipping ``exclude`` (the caller's tried ids)."""

        states = ",".join(f"'{state.value}'" for state in sorted(RESUMABLE_STATES))
        with self._connection() as connection:
            rows = connection.execute(
                f"SELECT job_id FROM generation_jobs WHERE state IN ({states}) "
                "ORDER BY created_at LIMIT ?",
                (self._limits.max_recovery_jobs + len(exclude),),
            ).fetchall()
            ids = [str(row[0]) for row in rows if str(row[0]) not in exclude]
            return tuple(
                self._load(connection, item) for item in ids[: self._limits.max_recovery_jobs]
            )

    def claim_resume(
        self, job_id: str, *, expected_version: int, now: datetime, config_sha256: str
    ) -> ResumeClaim:
        """Take one open job for a resume by a single compare-and-set (decision 246).

        ``expected_version`` is the version the caller listed, so of two concurrent restarts
        exactly one wins and the other gets ``job_version_stale``. The claim itself ends the
        job when the resume must not run: a requested cancel is ``cancelled``, a passed
        deadline ``timed_out``, another configuration ``failed`` / ``config_changed`` and an
        exhausted ``max_resumes_per_job`` ``failed`` / ``max_resumes_exceeded``. Otherwise
        the record counts the resume (``resumes``, the fence of every later write of the run).
        """

        _digest(config_sha256, "config_sha256")
        for replace in (False, True):
            try:
                with self._write() as connection:
                    job = self._load(connection, job_id)
                    if job.terminal:
                        raise GenerationJobConflictError("job_already_terminal")
                    if job.version != expected_version:
                        raise GenerationJobConflictError("job_version_stale")
                    if job.state not in RESUMABLE_STATES:
                        raise GenerationJobConflictError("job_not_resumable")
                    resumes = _resume_count(job.record)
                    refusal: tuple[GenerationJobState, str] | None
                    if job.cancel_requested:
                        refusal = GenerationJobState.CANCELLED, CANCELLED_BY_CALLER
                    elif job.stored_deadline <= now:
                        refusal = GenerationJobState.TIMED_OUT, "deadline_exceeded"
                    elif job.config_sha256 != config_sha256:
                        refusal = GenerationJobState.FAILED, "config_changed"
                    elif resumes is None or resumes >= self._limits.max_resumes_per_job:
                        refusal = GenerationJobState.FAILED, "max_resumes_exceeded"
                    else:
                        refusal = None
                    if refusal is not None:
                        state, reason = refusal
                        refused: dict[str, Any] = {"failure": reason, "recovered": True}
                        if state in NO_VERDICT_STATES:
                            refused.update(
                                self._failed_update(connection, job, state, reason, refused)
                            )
                        if state is GenerationJobState.CANCELLED:
                            refused = _cancelled_record({} if replace else job.record, refused)
                        updated = self._update(
                            connection,
                            job,
                            state,
                            reason,
                            refused,
                            terminal_at=now,
                            replace_record=replace or state is GenerationJobState.CANCELLED,
                        )
                        self._schedule_purge(connection, job_id, now, only_open=False)
                        return ResumeClaim(updated, refusal)
                    if resumes is None:  # unreachable: a malformed count is refused above
                        raise GenerationJobStoreError("stored_job_record_invalid")
                    claimed = self._update(
                        connection,
                        job,
                        job.state,
                        None,
                        {"resumes": resumes + 1, "resumed_from": job.state.value},
                        terminal_at=None,
                    )
                    return ResumeClaim(claimed, None)
            except GenerationJobStoreError as error:
                if error.code != "record_too_large" or replace:
                    raise
        raise GenerationJobStoreError("record_too_large")

    def merge_record(
        self, job_id: str, *, expected_resumes: int, record_update: Mapping[str, Any]
    ) -> GenerationJob:
        """Merge evidence into an open job's record without a state change (durable progress).

        ``expected_resumes`` fences the writer: a run that a later resume superseded is
        refused with ``job_superseded`` and can never overwrite the resumed run's record.
        """

        with self._write() as connection:
            job = self._load(connection, job_id)
            if job.terminal:
                raise GenerationJobConflictError("job_already_terminal")
            if _resume_count(job.record) != expected_resumes:
                raise GenerationJobConflictError("job_superseded")
            return self._update(connection, job, job.state, None, record_update, terminal_at=None)

    def _schedule_purge(
        self, connection: SqliteConnection, job_id: str, now: datetime, *, only_open: bool
    ) -> None:
        """Set the purge time of a terminal job's image bytes and prompt text to
        ``now + retention``."""

        stamp = _stamp(now + timedelta(seconds=bounded_offset(self._limits.retention_seconds)))
        kinds = ", ".join(f"'{kind}'" for kind in sorted(PURGED_KINDS))
        connection.execute(
            "UPDATE generation_artifacts SET purge_at = ? WHERE job_id = ? AND "
            f"purged_at IS NULL AND kind IN ({kinds})"
            + (" AND (purge_at IS NULL OR purge_at > ?)" if only_open else ""),
            (stamp, job_id, stamp) if only_open else (stamp, job_id),
        )

    @staticmethod
    def _require_cas(
        job: GenerationJob, expected_version: int, to_state: GenerationJobState
    ) -> None:
        if job.version != expected_version:
            raise GenerationJobConflictError("job_version_stale")
        if not legal_transition(job.state, to_state):
            raise GenerationJobConflictError("illegal_transition")

    def _update(
        self,
        connection: SqliteConnection,
        job: GenerationJob,
        state: GenerationJobState,
        reason_code: str | None,
        record_update: Mapping[str, Any] | None,
        *,
        terminal_at: datetime | None,
        replace_record: bool = False,
    ) -> GenerationJob:
        record = {} if replace_record else dict(job.record)
        if record_update:
            record.update(record_update)
        # Even terminal record replacement must retain the original profile, never the
        # current process's profile or a value supplied by a stage.
        if "vlm_backend_sharing" in job.record:
            record["vlm_backend_sharing"] = job.record["vlm_backend_sharing"]
        else:
            record.pop("vlm_backend_sharing", None)
        changed = connection.execute(
            "UPDATE generation_jobs SET state = ?, version = version + 1, updated_at = ?, "
            "terminal_at = ?, reason_code = COALESCE(?, reason_code), record_json = ? "
            "WHERE job_id = ? AND version = ?",
            (
                state.value,
                _stamp(terminal_at or self._clock()),
                None if terminal_at is None else _stamp(terminal_at),
                reason_code,
                _record_json(record),
                job.job_id,
                job.version,
            ),
        )
        if changed.rowcount != 1:
            raise GenerationJobConflictError("job_version_stale")
        return self._load(connection, job.job_id)

    def _load(self, connection: SqliteConnection, job_id: str) -> GenerationJob:
        row = connection.execute(
            "SELECT job_id, actor_id, state, version, request_sha256, config_sha256, "
            "created_at, updated_at, deadline_at, terminal_at, cancel_requested, "
            "reason_code, record_json FROM generation_jobs WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            raise KeyError(job_id)
        try:
            state = GenerationJobState(str(row[2]))
            record = loads_bounded(str(row[12]), max_depth=MAX_STORED_JSON_DEPTH)
        except ValueError as error:
            # An unknown stored state is an integrity error and is never served.
            raise GenerationJobStoreError("stored_job_state_unknown") from error
        if not isinstance(record, dict):
            raise GenerationJobStoreError("stored_job_record_invalid")
        terminal_at = None if row[9] is None else _parse(str(row[9]))
        if (state in TERMINAL_STATES) != (terminal_at is not None):
            raise GenerationJobStoreError("stored_job_terminal_time_invalid")
        return GenerationJob(
            job_id=str(row[0]),
            actor_id=str(row[1]),
            state=state,
            version=int(row[3]),
            request_sha256=str(row[4]),
            config_sha256=str(row[5]),
            created_at=_parse(str(row[6])),
            updated_at=_parse(str(row[7])),
            deadline_at=_parse(str(row[8])),
            terminal_at=terminal_at,
            cancel_requested=bool(row[10]),
            reason_code=None if row[11] is None else str(row[11]),
            record=record,
        )

    # --- artifacts -------------------------------------------------------------------

    def add_artifact(
        self,
        job_id: str,
        kind: str,
        ordinal: int,
        data: bytes,
        *,
        media_type: str,
        purge_at: datetime | None = None,
        expected_resumes: int | None = None,
    ) -> GenerationArtifact:
        """Write the bytes first (temp file, fsync, no-clobber publish), then commit the row.

        A crash between the two leaves an unindexed file, never an indexed missing one; an
        existing name is verified byte for byte instead of being replaced.
        A terminal job takes no artifact (``job_already_terminal``: its purge time was already
        scheduled, a later row would never be purged). ``expected_resumes`` fences the writer
        like :meth:`merge_record`: a run that a later resume superseded is refused with
        ``job_superseded``. Both refusals are checked before any byte is written and again in
        the committing transaction; a refusal after this call published its file removes that
        file again unless a row uses it, so a refused write leaves nothing behind (a crash
        still can).
        """

        _identifier(job_id, "job_id")
        if (
            kind not in ARTIFACT_KINDS
            or media_type not in _MEDIA_TYPES
            or type(ordinal) is not int
            or ordinal < 0
            or not isinstance(data, bytes)
            # No store ceiling: a candidate is bounded by the generator client's profile value
            # ``max_candidate_bytes`` (R-K4); the caller already holds these bytes in memory.
            or not data
        ):
            raise ValueError("artifact arguments are invalid")
        with self._connection() as connection:
            self._refuse_stale_writer(self._load(connection, job_id), expected_resumes)
        digest = hashlib.sha256(data).hexdigest()
        directory = self._job_directory(job_id, create=True)
        target = directory / f"{kind}-{digest}.bin"
        created = self._publish_bytes(directory, target, data)
        relative = f"{job_id}/{target.name}"
        try:
            return self._commit_artifact(
                job_id,
                kind,
                ordinal,
                digest,
                data,
                media_type=media_type,
                purge_at=purge_at,
                expected_resumes=expected_resumes,
                directory=directory,
                target=target,
                relative=relative,
            )
        except GenerationJobConflictError:
            if created:
                self._discard_unindexed(target, relative)
            raise

    @staticmethod
    def _refuse_stale_writer(job: GenerationJob, expected_resumes: int | None) -> None:
        if job.terminal:
            raise GenerationJobConflictError("job_already_terminal")
        if expected_resumes is not None and _resume_count(job.record) != expected_resumes:
            raise GenerationJobConflictError("job_superseded")

    def _publish_bytes(self, directory: Path, target: Path, data: bytes) -> bool:
        """Publish ``data`` under the content-named ``target`` without replacing a name.

        Returns True when this call created the file; an existing name is verified byte for
        byte first.
        """

        staging = directory / f".{uuid4().hex}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(staging, flags, 0o600)
        try:
            with os.fdopen(descriptor, "wb", closefd=False) as handle:
                handle.write(data)
                handle.flush()
                os.fsync(descriptor)
        finally:
            os.close(descriptor)
        try:
            try:
                created = publish_no_clobber(staging, target)
            except (NoClobberPublishUnsupportedError, OSError) as error:
                raise GenerationArtifactError("artifact_publish_failed") from error
            if not created:
                try:
                    present = self._read_file(target, len(data))
                except FileNotFoundError:
                    # A refused writer of the same bytes removed the file between the publish
                    # and this read (CF-7): publish it again, this call then owns the file.
                    try:
                        created = publish_no_clobber(staging, target)
                    except (NoClobberPublishUnsupportedError, OSError) as error:
                        raise GenerationArtifactError("artifact_publish_failed") from error
                    present = data if created else self._read_file(target, len(data))
                if present != data:
                    raise GenerationArtifactError("artifact_name_holds_other_bytes")
        finally:
            with suppress(FileNotFoundError):
                staging.unlink()
        return created

    def _discard_unindexed(self, target: Path, relative: str) -> None:
        """Remove a file a refused write published, unless a row uses it.

        The check and the removal run under the store's write lock, so a concurrent valid
        writer of the same bytes either committed its row first (the file stays) or restores
        the file in its own transaction (:meth:`_commit_artifact`). A failure here leaves the
        file as a crash would; the refusal the caller raises is the one that matters.
        """

        with suppress(Exception), self._write() as connection:
            used = connection.execute(
                "SELECT 1 FROM generation_artifacts "
                "WHERE relative_path = ? AND purged_at IS NULL LIMIT 1",
                (relative,),
            ).fetchone()
            if used is None:
                with suppress(FileNotFoundError):
                    target.unlink()

    def _commit_artifact(
        self,
        job_id: str,
        kind: str,
        ordinal: int,
        digest: str,
        data: bytes,
        *,
        media_type: str,
        purge_at: datetime | None,
        expected_resumes: int | None,
        directory: Path,
        target: Path,
        relative: str,
    ) -> GenerationArtifact:
        with self._write() as connection:
            self._refuse_stale_writer(self._load(connection, job_id), expected_resumes)
            existing = connection.execute(
                "SELECT sha256, purged_at FROM generation_artifacts WHERE job_id = ? AND kind = ? "
                "AND ordinal = ?",
                (job_id, kind, ordinal),
            ).fetchone()
            if existing is not None:
                if str(existing[0]) != digest:
                    raise GenerationJobConflictError("artifact_ordinal_taken")
                if existing[1] is not None:
                    raise GenerationJobConflictError("artifact_purged")
            else:
                # A refused writer of the same bytes may have removed the file between this
                # call's publish and now; both run under the write lock, so restore it here.
                try:
                    present = self._read_file(target, len(data))
                except FileNotFoundError:
                    self._publish_bytes(directory, target, data)
                else:
                    if present != data:
                        raise GenerationArtifactError("artifact_name_holds_other_bytes")
                connection.execute(
                    "INSERT INTO generation_artifacts(job_id, kind, ordinal, sha256, byte_size, "
                    "media_type, relative_path, created_at, purge_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        job_id,
                        kind,
                        ordinal,
                        digest,
                        len(data),
                        media_type,
                        relative,
                        _stamp(self._clock()),
                        None if purge_at is None else _stamp(purge_at),
                    ),
                )
            return self._artifact(connection, job_id, kind, ordinal)

    def artifacts(self, job_id: str, kind: str | None = None) -> tuple[GenerationArtifact, ...]:
        _identifier(job_id, "job_id")
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT kind, ordinal FROM generation_artifacts WHERE job_id = ? "
                "AND (? IS NULL OR kind = ?) ORDER BY kind, ordinal",
                (job_id, kind, kind),
            ).fetchall()
            return tuple(self._artifact(connection, job_id, str(r[0]), int(r[1])) for r in rows)

    def read_artifact(
        self, job_id: str, kind: str, ordinal: int
    ) -> tuple[bytes, GenerationArtifact]:
        """Return the bytes after re-hashing them against the committed digest."""

        _identifier(job_id, "job_id")
        with self._connection() as connection:
            try:
                artifact = self._artifact(connection, job_id, kind, ordinal)
            except KeyError:
                raise GenerationArtifactError("artifact_unknown") from None
        if artifact.purged_at is not None:
            raise GenerationArtifactError("artifact_purged")
        path = self._artifact_path(artifact)
        try:
            data = self._read_file(path, artifact.byte_size)
        except FileNotFoundError:
            raise GenerationArtifactError("artifact_missing") from None
        if hashlib.sha256(data).hexdigest() != artifact.sha256:
            raise GenerationArtifactError("artifact_tampered")
        return data, artifact

    def candidate_intact(self, job_id: str, index: int, sha256: str) -> bool:
        """True when stored candidate ``index`` is committed with ``sha256`` and its bytes still
        re-hash to it (a missing, purged, resized or altered file is not intact)."""

        _identifier(job_id, "job_id")
        with self._connection() as connection:
            return self._candidate_intact(connection, job_id, index, sha256)

    def generated_picture(
        self, sha256: str, actor_id: str, *, job_id: str | None = None
    ) -> GeneratedPicture | None:
        """The job of this actor that generated the picture with these bytes, or None.

        Its record must name the candidate as generated and the stored bytes must still re-hash.
        Jobs with different original prompts that made the same bytes prove none of them, also
        after one of them was purged: the records outlive the bytes. ``job_id`` pins the answer to
        that job; the ambiguity rule still covers all of them.
        """

        with self._connection() as connection:
            return self._generated_picture(connection, sha256, actor_id, job_id=job_id)

    def _generated_picture(
        self,
        connection: SqliteConnection,
        sha256: str,
        actor_id: str,
        *,
        job_id: str | None,
        dispatch: GeneratedSourceDispatch | None = None,
    ) -> GeneratedPicture | None:
        rows = connection.execute(
            "SELECT DISTINCT a.job_id FROM generation_artifacts a "
            "JOIN generation_jobs j ON j.job_id = a.job_id "
            "WHERE a.kind = 'candidate' AND a.sha256 = ? "
            "AND j.actor_id = ? ORDER BY a.job_id",
            (sha256, actor_id),
        )
        prompts: set[str | None] = set()
        found: GeneratedPicture | None = None
        for (producer,) in rows:
            if dispatch is not None:
                dispatch.require_active()
            record = self._load(connection, producer).record
            index = generated_candidate_index(record, sha256)
            if index is None:
                continue
            request = record.get("request")
            prompt = request.get("prompt_sha256") if isinstance(request, Mapping) else None
            # A producer without a readable prompt counts as one more prompt.
            prompts.add(prompt if isinstance(prompt, str) else None)
            if len(prompts) > 1:
                return None
            if (
                found is None
                and job_id in (None, producer)
                and isinstance(prompt, str)
                and self._candidate_intact(
                    connection,
                    producer,
                    index,
                    sha256,
                    expected_size=None if dispatch is None else dispatch.byte_size,
                )
            ):
                found = GeneratedPicture(producer, prompt, sha256)
        return found

    def still_generated(self, picture: GeneratedPicture, *, for_job: str) -> bool:
        """Whether the store would prove exactly this picture to the actor of ``for_job`` now."""

        job = self.get_job(for_job)
        return job is not None and picture == self.generated_picture(
            picture.sha256, job.actor_id, job_id=picture.job_id
        )

    @contextmanager
    def guard_generated(
        self, picture: GeneratedPicture, *, for_job: str, dispatch: GeneratedSourceDispatch
    ) -> Iterator[bool]:
        """Protect a current exact proof against cooperating writers for one local decision."""

        dispatch.require_active()
        # The paid debit already owns the ledger writer when it enters here. Never wait on it.
        if self._database_path.samefile(dispatch.ledger_path):
            yield False
            return
        wait = int(
            min(
                milliseconds_to_seconds(self._limits.busy_timeout_ms),
                max(0.0, dispatch.deadline - time.monotonic()),
            )
            * 1_000
        )
        with self._connection(busy_timeout_ms=wait) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.set_progress_handler(dispatch.inactive, _SQLITE_PROGRESS_OPCODES)
                dispatch.require_active()
                try:
                    job = self._load(connection, for_job)
                except KeyError:
                    current = False
                else:
                    current = not job.cancel_requested and picture == self._generated_picture(
                        connection,
                        picture.sha256,
                        job.actor_id,
                        job_id=picture.job_id,
                        dispatch=dispatch,
                    )
                dispatch.require_active()
                yield current
            finally:
                connection.set_progress_handler(None, 0)
                connection.execute("ROLLBACK")

    def failed_deliverable_update(self, job: GenerationJob, reason: str) -> dict[str, Any]:
        """The record keys that let a job ending ``failed`` with ``reason`` deliver its candidate
        (Q2), or ``{}`` when it has no intact one. Never raises: a store that cannot be read
        simply leaves the job without an image."""

        try:
            with self._connection() as connection:
                return self._failed_update(connection, job, GenerationJobState.FAILED, reason, {})
        except (GenerationJobStoreError, OSError):
            return {}

    def _failed_update(
        self,
        connection: SqliteConnection,
        job: GenerationJob,
        state: GenerationJobState,
        reason: str,
        pending: Mapping[str, Any],
    ) -> dict[str, Any]:
        """The ``deliverable`` and ``result`` keys of a ``failed`` (or recovered ``timed_out``)
        job that still holds a candidate; ``state`` is the state the record is bound to.

        The candidate is named by the record (the verdict's selection, else the first stored
        candidate of ``generation`` or ``progress``), its digest must equal the record's and the
        committed artifact digest, and the bytes must re-hash to it. Anything else, a selected
        candidate the record does not list included, leaves the job imageless. The record
        itself is built by :func:`failed_generation_record`, so the label is the single
        writer's. A crash cannot run the pipeline, hence the store writes it.
        """

        result = pending.get("result", job.record.get("result"))
        selected = result.get("selected_candidate") if isinstance(result, Mapping) else None
        entries = _candidate_entries(job.record.get("generation")) or _candidate_entries(
            job.record.get("progress")
        )
        if selected is not None:
            entries = tuple(item for item in entries if item[0] == selected)
        caps = job.record.get("caps")
        cap_reasons = (
            tuple(item for item in caps if isinstance(item, str)) if isinstance(caps, list) else ()
        )
        for index, digest in entries:
            if not self._candidate_intact(connection, job.job_id, index, digest):
                if selected is not None:
                    return {}
                continue
            try:
                deliverable = failed_generation_record(
                    candidate_index=index,
                    sha256=digest,
                    reason=reason,
                    cap_reasons=cap_reasons,
                    job_state=state.value,
                )
            except ValueError:
                return {}
            update: dict[str, Any] = {"deliverable": deliverable}
            if isinstance(result, Mapping):
                update["result"] = {**result, "passed": False, "label": deliverable["label"]}
            return update
        return {}

    def _candidate_intact(
        self,
        connection: SqliteConnection,
        job_id: str,
        index: int,
        sha256: str,
        *,
        expected_size: int | None = None,
    ) -> bool:
        if type(index) is not int or index < 0 or SHA256_HEX.fullmatch(sha256) is None:
            return False
        try:
            artifact = self._artifact(connection, job_id, "candidate", index)
        except KeyError:
            return False
        if (
            artifact.purged_at is not None
            or artifact.sha256 != sha256
            or (expected_size is not None and artifact.byte_size != expected_size)
        ):
            return False
        try:
            data = self._read_file(self._artifact_path(artifact), artifact.byte_size)
        except (OSError, GenerationJobStoreError):
            return False
        return hashlib.sha256(data).hexdigest() == sha256

    def sweep_expired(self, now: datetime) -> int:
        """Revoke expired rows and retry unfinished physical deletion, including legacy rows."""

        stamp = _stamp(now)
        cursor: tuple[str, str, int] = ("", "", 0)
        completed = 0
        while True:
            with self._write() as connection:
                rows = connection.execute(
                    "SELECT job_id, kind, ordinal FROM generation_artifacts "
                    "WHERE deletion_completed_at IS NULL AND purge_at IS NOT NULL "
                    "AND purge_at <= ? AND (job_id, kind, ordinal) > (?, ?, ?) "
                    "ORDER BY job_id, kind, ordinal LIMIT ?",
                    (stamp, *cursor, self._limits.max_recovery_jobs),
                ).fetchall()
                targets = [(str(row[0]), str(row[1]), int(row[2])) for row in rows]
                for key in targets:
                    connection.execute(
                        "UPDATE generation_artifacts SET purged_at = ? "
                        "WHERE job_id = ? AND kind = ? AND ordinal = ? AND purged_at IS NULL",
                        (stamp, *key),
                    )
            if not targets:
                return completed
            for key in targets:
                try:
                    completed += self._finish_purge(key, stamp)
                except (OSError, ValueError, GenerationArtifactError) as error:
                    logger.warning(
                        "generation_artifact_purge_pending",
                        extra={"purge_error_type": type(error).__name__},
                    )
            cursor = targets[-1]

    def _finish_purge(self, key: tuple[str, str, int], stamp: str) -> int:
        with self._write() as connection:
            row = connection.execute(
                "SELECT deletion_completed_at FROM generation_artifacts "
                "WHERE job_id = ? AND kind = ? AND ordinal = ? AND purged_at IS NOT NULL",
                key,
            ).fetchone()
            if row is None or row[0] is not None:
                return 0
            artifact = self._artifact(connection, *key)
            shared = connection.execute(
                "SELECT 1 FROM generation_artifacts WHERE relative_path = ? "
                "AND purged_at IS NULL LIMIT 1",
                (artifact.relative_path,),
            ).fetchone()
            if shared is None:
                self._unlink_purged_bytes(artifact)
            connection.execute(
                "UPDATE generation_artifacts SET deletion_completed_at = ? "
                "WHERE job_id = ? AND kind = ? AND ordinal = ?",
                (stamp, *key),
            )
            return 1

    def _unlink_purged_bytes(self, artifact: GenerationArtifact) -> None:
        path = self._artifact_path(artifact)
        expected_name = f"{artifact.kind}-{artifact.sha256}.bin"
        if artifact.relative_path != f"{artifact.job_id}/{expected_name}":
            raise GenerationArtifactError("artifact_path_binding_invalid")
        require_safe_project_artifact_path(path, project_root=self._artifact_root, must_exist=False)
        with suppress(FileNotFoundError):
            original = path.lstat()
            read_bounded_project_file(
                path,
                max_bytes=artifact.byte_size,
                project_root=self._artifact_root,
                expected_bytes=artifact.byte_size,
                expected_sha256=artifact.sha256,
            )
            require_safe_project_artifact_path(
                path, project_root=self._artifact_root, must_exist=True
            )
            if not os.path.samestat(original, path.lstat()):
                raise GenerationArtifactError("artifact_purge_identity_changed")
            path.unlink()

    def _artifact(
        self, connection: SqliteConnection, job_id: str, kind: str, ordinal: int
    ) -> GenerationArtifact:
        row = connection.execute(
            "SELECT sha256, byte_size, media_type, relative_path, purge_at, purged_at "
            "FROM generation_artifacts WHERE job_id = ? AND kind = ? AND ordinal = ?",
            (job_id, kind, ordinal),
        ).fetchone()
        if row is None:
            raise KeyError((job_id, kind, ordinal))
        return GenerationArtifact(
            job_id=job_id,
            kind=kind,
            ordinal=ordinal,
            sha256=str(row[0]),
            byte_size=int(row[1]),
            media_type=str(row[2]),
            relative_path=str(row[3]),
            purge_at=None if row[4] is None else _parse(str(row[4])),
            purged_at=None if row[5] is None else _parse(str(row[5])),
        )

    def _job_directory(self, job_id: str, *, create: bool) -> Path:
        directory = self._artifact_root / job_id
        if create:
            directory.mkdir(parents=True, exist_ok=True)
        try:
            resolved = resolve_project_path(
                self._artifact_root, directory, approved_directories=None
            )
        except ProjectPathError as error:
            raise GenerationArtifactError("artifact_path_outside_root") from error
        if resolved != directory:
            raise GenerationArtifactError("artifact_path_outside_root")
        return directory

    def _artifact_path(self, artifact: GenerationArtifact) -> Path:
        directory = self._job_directory(artifact.job_id, create=False)
        path = directory / Path(artifact.relative_path).name
        if path.parent != directory:
            raise GenerationArtifactError("artifact_path_outside_root")
        return path

    @staticmethod
    def _read_file(path: Path, expected_size: int) -> bytes:
        status = path.lstat()
        if not stat.S_ISREG(status.st_mode) or status.st_size != expected_size:
            raise GenerationArtifactError("artifact_tampered")
        with path.open("rb") as handle:
            data = read_at_most(handle, expected_size + 1)
        if len(data) != expected_size:
            raise GenerationArtifactError("artifact_tampered")
        return data


def read_verified_bundle(store: GenerationJobStore, job_id: str) -> GenerationReferenceBundle:
    """Reload a job's frozen reference bundle and re-verify it (N2).

    The bundle digest is unkeyed, so a consistently rewritten document would parse. Three
    independent bindings must hold: the artifact bytes match the digest committed with
    their row, the parsed bundle digest equals the one recorded in the job record when the
    bundle was frozen, and a bundle that names a service reply matches the stored reply
    bytes. Anything else is an integrity error, never a served result.
    """

    from image_correction.auto_reference_client import (
        AutoReferenceClientError,
        parse_stored_bundle,
    )
    from image_correction.generation_references import (
        GenerationReferenceBundle,
        frozen_picture_evidence_matches,
        generation_bundle_sha256,
        reference_trim_of,
    )

    job = store.get_job(job_id)
    if job is None:
        raise GenerationArtifactError("job_unknown")
    data, _ = store.read_artifact(job_id, "bundle", 0)
    bundle = validate_json_bounded(GenerationReferenceBundle, data, max_depth=MAX_STORED_JSON_DEPTH)
    retrieval = job.record.get("retrieval")
    recorded = retrieval.get("bundle_sha256") if isinstance(retrieval, Mapping) else None
    if (
        recorded != bundle.sha256
        or generation_bundle_sha256(bundle) != bundle.sha256
        or bundle.job_id != job_id
    ):
        raise GenerationArtifactError("bundle_integrity_failed")
    # A record written before the trim record existed has none; one that has it must be the
    # bundle's own (an edited field no longer matches the verified bundle).
    trim = retrieval.get("reference_trim") if isinstance(retrieval, Mapping) else None
    if trim is not None and trim != reference_trim_of(bundle):
        raise GenerationArtifactError("bundle_integrity_failed")
    if bundle.service_bundle_sha256 is not None:
        reply, _ = store.read_artifact(job_id, "service_bundle", 0)
        try:
            service = parse_stored_bundle(reply)
        except AutoReferenceClientError:
            raise GenerationArtifactError("service_bundle_integrity_failed") from None
        if (
            service.bundle_sha256 != bundle.service_bundle_sha256
            or service.bundle_id != bundle.service_bundle_id
            or service.job_id != bundle.job_id
            or not frozen_picture_evidence_matches(bundle, service)
        ):
            raise GenerationArtifactError("service_bundle_integrity_failed")
    for reference in bundle.references:
        # The reference bytes were written under their blob digest; a swapped file fails.
        if reference.blob_id not in {item.sha256 for item in store.artifacts(job_id, "reference")}:
            raise GenerationArtifactError("reference_artifact_missing")
    return bundle


__all__ = [
    "ARTIFACT_KINDS",
    "CANDIDATE_INDEX_DIGITS",
    "MAX_CANDIDATES_PER_JOB",
    "MAX_RECORD_BYTES",
    "NON_TERMINAL_ORDER",
    "PURGED_KINDS",
    "RECORD_BYTES_PER_CANDIDATE",
    "RESUMABLE_STATES",
    "SCHEMA_VERSION",
    "TERMINAL_STATES",
    "GenerationArtifact",
    "GenerationArtifactError",
    "GenerationJob",
    "GenerationJobConflictError",
    "GenerationJobState",
    "GenerationJobStore",
    "GenerationJobStoreError",
    "GenerationStoreLimits",
    "ResumeClaim",
    "legal_transition",
    "new_job_id",
    "read_verified_bundle",
]
