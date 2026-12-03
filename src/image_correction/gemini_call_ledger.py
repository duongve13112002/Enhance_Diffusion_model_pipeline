"""Durable, redacted accounting for bounded Gemini logical calls."""

from __future__ import annotations

import asyncio
import hashlib
import math
import os
import stat
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from uuid import uuid4

from image_correction.commit_identity import (
    CommitCheck,
    CommitHighWater,
    CommitMark,
    commit_token_table_statements,
    is_commit_token,
    new_commit_token,
)
from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root
from image_correction.resources import run_non_abandonable_thread, wait_non_abandonable_task
from image_correction.sqlite_driver import (
    SqliteConnection,
    SqliteDriver,
    SqliteIdentity,
    SqlitePolicy,
)
from image_correction.wait_limits import bounded_int32, bounded_wait, milliseconds_to_seconds

# Storage-bound: a role limit is bound as an SQLite parameter, so it must fit the signed 64-bit
# integer. Every role's ceiling is the user's configured value (image edit ``max_calls_per_run``,
# planner and reference-evidence logical call limits, diagnostic ``max_paid_calls``, generator
# ``max_calls_total``; decisions 314(1), 315; R-254, R-223), never a source constant.
GEMINI_CALL_LIMIT_STORAGE_BOUND = 2**63 - 1


class GeminiCallRole(StrEnum):
    """The independently capped Gemini operations sharing one project ledger."""

    IMAGE_EDIT = "image_edit"
    PLANNER = "planner"
    # Evaluation-only VLM diagnostic (R2 WP9); usable only when a limit is configured.
    DIAGNOSTIC = "diagnostic"
    REFERENCE_EVIDENCE = "reference_evidence"
    # Optional cloud text-to-image generator (R3 GEN-GEMINI); refused without a limit.
    GENERATION = "generation"


class GeminiCallLedgerError(RuntimeError):
    """Raised when durable Gemini accounting cannot safely proceed."""


def _missing_commit_token(generation: int) -> GeminiCallLedgerError:
    # A build without commit tokens (schema 3) still writing after an upgrade advances
    # the generation without a token row; the error names that generation.
    return GeminiCallLedgerError(
        f"Gemini call ledger commit token is missing at generation {generation}; "
        "a process from an older build may still be writing to this ledger. Stop "
        "every older process before upgrading, then restore or re-create the ledger"
    )


class GeminiBudgetExhaustedError(GeminiCallLedgerError):
    """Raised before network work when a role has reached its hard ceiling."""


class GeminiCallAlreadyReservedError(GeminiCallLedgerError):
    """Raised when a batch names a logical call that already has a reservation."""


@dataclass(frozen=True, slots=True)
class GeminiCallReservation:
    """A redacted durable reservation for exactly one logical provider call."""

    role: GeminiCallRole
    logical_call_sha256: str
    sequence_number: int
    state: str
    created: bool


class GeminiCallLedger:
    """SQLite-backed Gemini call ledger with per-role hard ceilings.

    The database stores only a role, a SHA-256 digest of the application-owned
    logical-call identifier, sequence state, and bounded outcome category. It
    intentionally never stores request content, URLs, provider bodies, images,
    credentials, or exception text.
    """

    # Version 4 adds the immutable per-commit token table (R2 WP12-A0 P3-1).
    _SCHEMA_VERSION = 4
    _PRE_TOKEN_SCHEMA_VERSION = 3
    _COMMIT_TOKEN_TABLE = "gemini_call_ledger_commit_tokens"
    _TERMINAL_STATES = frozenset({"completed", "failed", "timed_out", "cancelled"})
    _RETRYABLE_OUTCOMES = frozenset({"rate_limited"})

    def __init__(
        self,
        project_root: str | Path,
        path: str | Path,
        *,
        sqlite_policy: SqlitePolicy,
        image_edit_limit: int | None,
        planner_limit: int | None,
        allow_inactive_planner_history: bool = False,
        busy_timeout_ms: int,
        diagnostic_limit: int | None = None,
        reference_evidence_limit: int | None = None,
        generation_limit: int | None = None,
        require_existing: bool = False,
        expected_instance_id: str | None = None,
    ) -> None:
        self._sqlite = SqliteDriver(sqlite_policy)
        if type(require_existing) is not bool:
            raise ValueError("Existing-ledger mode must be a boolean")
        self._require_existing = require_existing
        self._expected_instance_id = expected_instance_id
        self._project_root = resolve_project_root(project_root)
        try:
            self._path = resolve_project_path(
                self._project_root,
                path,
                approved_directories={".tmp", "runs"},
            )
        except ProjectPathError as error:
            raise GeminiCallLedgerError(
                "Gemini call ledger path is outside project storage"
            ) from error
        # A role without a configured limit is refused outright (``_validate_role``).
        self._limits: dict[GeminiCallRole, int] = {}
        for role, configured, label in (
            (GeminiCallRole.IMAGE_EDIT, image_edit_limit, "image-edit"),
            (GeminiCallRole.PLANNER, planner_limit, "planner"),
            (GeminiCallRole.DIAGNOSTIC, diagnostic_limit, "diagnostic"),
            (GeminiCallRole.REFERENCE_EVIDENCE, reference_evidence_limit, "reference-evidence"),
            (GeminiCallRole.GENERATION, generation_limit, "generation"),
        ):
            if configured is not None:
                self._limits[role] = self._validate_limit(configured, label)
        if type(allow_inactive_planner_history) is not bool:
            raise ValueError("Inactive planner history mode must be a boolean")
        self._allow_inactive_planner_history = allow_inactive_planner_history
        if type(busy_timeout_ms) is not int or busy_timeout_ms < 1:
            raise ValueError("Gemini ledger busy timeout must be a positive number of ms")
        self._busy_timeout_ms = busy_timeout_ms
        if not require_existing:
            self._path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._path = resolve_project_path(
                self._project_root,
                self._path,
                approved_directories={".tmp", "runs"},
            )
        except ProjectPathError as error:
            raise GeminiCallLedgerError(
                "Gemini call ledger path changed outside project storage"
            ) from error
        parent_stat = self._path.parent.stat()
        self._parent_identity = (parent_stat.st_dev, parent_stat.st_ino)
        self._database_identity: tuple[int, int] | None = None
        self._store_instance_id: str | None = None
        self._commit_marks = CommitHighWater()
        self._store_instance_id = self._initialize()
        if expected_instance_id is not None and self._store_instance_id != expected_instance_id:
            raise GeminiCallLedgerError(
                "Gemini call ledger instance differs from provisioned identity"
            )
        database_stat = self._path.lstat()
        if not stat.S_ISREG(database_stat.st_mode):
            raise GeminiCallLedgerError("Gemini call ledger must be a regular file")
        self._database_identity = (database_stat.st_dev, database_stat.st_ino)

    @property
    def sqlite_identity(self) -> SqliteIdentity:
        with self._connection() as connection:
            return self._sqlite.connection_identity(connection)

    @property
    def sqlite_policy(self) -> SqlitePolicy:
        """Return the validated policy of this ledger's selected engine."""

        return self._sqlite.policy

    async def read_sqlite_identity(self) -> SqliteIdentity:
        """Measure ledger provenance off-loop, retaining ownership on cancellation."""

        return await run_non_abandonable_thread(lambda: self.sqlite_identity)

    @property
    def instance_id(self) -> str:
        """Return the immutable database instance identifier without changing it."""

        assert self._store_instance_id is not None
        return self._store_instance_id

    @property
    def path(self) -> Path:
        """Return the absolute project-owned ledger path."""

        return self._path

    def limit_for(self, role: GeminiCallRole) -> int:
        """Return one role's validated hard ceiling."""

        return self._limits[self._validate_role(role)]

    async def used(self, role: GeminiCallRole) -> int:
        """Return durable paid-dispatch units: reservations plus claimed retries."""

        return await run_non_abandonable_thread(
            self._used_sync,
            self._validate_role(role),
        )

    async def require_transport_retry_budget(self, role: GeminiCallRole) -> None:
        """Skip a retry wait if no paid unit remains. The claim rechecks atomically."""

        if await self.used(role) >= self.limit_for(role):
            raise GeminiBudgetExhaustedError(f"Gemini {role.value} call budget is exhausted")

    async def reserve(
        self,
        role: GeminiCallRole,
        logical_call_id: str,
        *,
        expected_sequence: int | None = None,
    ) -> GeminiCallReservation:
        """Atomically reserve a role slot or return its prior idempotent record."""

        validated_role = self._validate_role(role)
        if expected_sequence is not None and (
            type(expected_sequence) is not int
            or not 1 <= expected_sequence <= self.limit_for(validated_role)
        ):
            raise ValueError("Expected Gemini call sequence is invalid")
        logical_call_sha256 = _logical_call_sha256(logical_call_id)
        return await run_non_abandonable_thread(
            self._reserve_sync,
            validated_role,
            logical_call_sha256,
            expected_sequence,
        )

    async def reserve_batch(
        self,
        role: GeminiCallRole,
        logical_call_ids: Sequence[str],
    ) -> tuple[GeminiCallReservation, ...]:
        """Atomically reserve every slot of a batch, or none of them.

        The whole batch must fit under the role ceiling and none of its logical calls may have
        a reservation yet; otherwise nothing is written and ``GeminiBudgetExhaustedError`` or
        ``GeminiCallAlreadyReservedError`` is raised. Reserved slots stay counted even when a
        call is never dispatched (fail closed).
        """

        validated_role = self._validate_role(role)
        digests = tuple(_logical_call_sha256(item) for item in logical_call_ids)
        if not digests or len(set(digests)) != len(digests):
            raise ValueError("Gemini batch needs distinct logical call identifiers")
        return await run_non_abandonable_thread(self._reserve_batch_sync, validated_role, digests)

    async def claim_transport_attempt(
        self,
        reservation: GeminiCallReservation,
        *,
        max_attempts: int = 1,
    ) -> bool:
        """Atomically claim one configured transport attempt for a reservation.

        Only a durably recorded explicit retry-safe provider response can make
        another attempt claimable. A crash, timeout or disconnect after this
        transition remains ``dispatch_started`` and is deliberately not
        retryable because provider receipt is ambiguous.
        """

        if not isinstance(reservation, GeminiCallReservation):
            raise TypeError("reservation must be a GeminiCallReservation")
        # The attempt count is the role's configured 1 + transport_retries (a profile value);
        # the role ceiling, not a source constant, bounds the paid dispatches.
        if (
            type(max_attempts) is not int
            or not 1 <= max_attempts <= GEMINI_CALL_LIMIT_STORAGE_BOUND
        ):
            raise ValueError("Gemini transport attempt limit must be at least one")
        claim = asyncio.create_task(
            asyncio.to_thread(self._claim_transport_attempt_sync, reservation, max_attempts)
        )
        try:
            return await wait_non_abandonable_task(claim)
        except asyncio.CancelledError:
            # The worker may have committed before its caller received ownership.
            if not claim.cancelled() and claim.exception() is None and claim.result():
                await self.settle(reservation, "cancelled")
            raise

    async def mark_retryable_failure(
        self,
        reservation: GeminiCallReservation,
        outcome: str,
    ) -> bool:
        """Record an explicit provider response that is safe to retry."""

        if not isinstance(reservation, GeminiCallReservation):
            raise TypeError("reservation must be a GeminiCallReservation")
        if outcome not in self._RETRYABLE_OUTCOMES:
            raise ValueError("Gemini retryable outcome is invalid")
        return await run_non_abandonable_thread(
            self._mark_retryable_failure_sync,
            reservation,
            outcome,
        )

    async def attempts_used(self, reservation: GeminiCallReservation) -> int:
        """Return the durable number of outbound attempts for one logical call."""

        if not isinstance(reservation, GeminiCallReservation):
            raise TypeError("reservation must be a GeminiCallReservation")
        return await run_non_abandonable_thread(self._attempts_used_sync, reservation)

    async def settle(
        self,
        reservation: GeminiCallReservation,
        outcome: str,
    ) -> None:
        """Persist only a bounded terminal outcome after the single dispatch."""

        if not isinstance(reservation, GeminiCallReservation):
            raise TypeError("reservation must be a GeminiCallReservation")
        if outcome not in self._TERMINAL_STATES:
            raise ValueError("Gemini ledger outcome is invalid")
        await run_non_abandonable_thread(self._settle_sync, reservation, outcome)

    @staticmethod
    def _validate_limit(value: int, label: str) -> int:
        if type(value) is not int or not 1 <= value <= GEMINI_CALL_LIMIT_STORAGE_BOUND:
            raise ValueError(
                f"Gemini {label} limit must be between one and {GEMINI_CALL_LIMIT_STORAGE_BOUND}"
            )
        return value

    def _validate_role(self, role: GeminiCallRole) -> GeminiCallRole:
        if not isinstance(role, GeminiCallRole):
            raise TypeError("role must be a GeminiCallRole")
        if role not in self._limits:
            raise GeminiCallLedgerError(f"Gemini {role.value} role has no configured limit")
        return role

    def _connect(self) -> SqliteConnection:
        try:
            current = resolve_project_path(
                self._project_root,
                self._path,
                approved_directories={".tmp", "runs"},
            )
            parent_stat = current.parent.stat()
        except (OSError, ProjectPathError) as error:
            raise GeminiCallLedgerError(
                "Gemini call ledger path changed outside project storage"
            ) from error
        if current != self._path or (parent_stat.st_dev, parent_stat.st_ino) != (
            self._parent_identity
        ):
            raise GeminiCallLedgerError("Gemini call ledger parent changed after startup")
        is_junction = getattr(current, "is_junction", lambda: False)
        if current.is_symlink() or is_junction():
            raise GeminiCallLedgerError("Gemini call ledger path cannot be a link")
        try:
            pre_connect = current.lstat()
        except FileNotFoundError as error:
            if self._database_identity is not None or self._require_existing:
                raise GeminiCallLedgerError("Gemini call ledger changed after startup") from error
            pre_connect = None
        except OSError as error:
            raise GeminiCallLedgerError("Gemini call ledger identity is unavailable") from error
        else:
            assert pre_connect is not None
            if not stat.S_ISREG(pre_connect.st_mode):
                raise GeminiCallLedgerError("Gemini call ledger must be a regular file")
        try:
            connection = self._sqlite.connect(
                current.as_uri() + "?mode=rw" if self._require_existing else current,
                uri=self._require_existing,
                timeout=bounded_wait(milliseconds_to_seconds(self._busy_timeout_ms)),
                isolation_level=None,
            )
        except (OSError, self._sqlite.Error) as error:
            if self._sqlite.is_busy(error):
                raise GeminiCallLedgerError(
                    "Gemini call ledger connection or WAL bootstrap is busy"
                ) from error
            raise GeminiCallLedgerError("Gemini call ledger could not be opened safely") from error
        try:
            if self._expected_instance_id is not None:
                row = connection.execute(
                    "SELECT schema_version, store_instance_id FROM gemini_call_ledger_meta"
                ).fetchall()
                if row != [(self._SCHEMA_VERSION, self._expected_instance_id)]:
                    raise GeminiCallLedgerError("Gemini call ledger provisioned identity changed")
            self._validate_open_database(connection, pre_connect=pre_connect)
            connection.execute(f"PRAGMA busy_timeout = {bounded_int32(self._busy_timeout_ms)}")
            return connection
        except BaseException:
            connection.close()
            raise

    @contextmanager
    def _connection(self) -> Iterator[SqliteConnection]:
        connection = self._connect()
        try:
            yield connection
            self._validate_open_database(connection, pre_connect=None)
        finally:
            connection.close()

    def _validate_open_database(
        self,
        connection: SqliteConnection,
        *,
        pre_connect: os.stat_result | None,
    ) -> None:
        try:
            current = self._path.lstat()
        except OSError as error:
            raise GeminiCallLedgerError("Gemini call ledger identity is unavailable") from error
        if not stat.S_ISREG(current.st_mode):
            raise GeminiCallLedgerError("Gemini call ledger must be a regular file")
        if pre_connect is not None and not os.path.samestat(pre_connect, current):
            raise GeminiCallLedgerError("Gemini call ledger changed while opening")
        if self._database_identity is None or self._store_instance_id is None:
            return
        if (current.st_dev, current.st_ino) != self._database_identity:
            raise GeminiCallLedgerError("Gemini call ledger changed after startup")
        # Capture the floor before the read starts. A generation that another thread
        # commits and records after this point may be newer than this statement's
        # snapshot, so it must not count as a rollback. A false rollback here would
        # also fail a transport claim that is already durably ``dispatch_started``.
        floor = self._generation_floor()
        try:
            # One statement, so the generation and both tokens come from one snapshot.
            row = connection.execute(
                "SELECT meta.schema_version, meta.store_instance_id, meta.commit_generation, "
                f"(SELECT token FROM {self._COMMIT_TOKEN_TABLE} "
                "WHERE generation = meta.commit_generation), "
                f"(SELECT token FROM {self._COMMIT_TOKEN_TABLE} WHERE generation = ?) "
                "FROM gemini_call_ledger_meta AS meta",
                (-1 if floor is None else floor.generation,),
            ).fetchone()
        except self._sqlite.Error as error:
            raise GeminiCallLedgerError("Gemini call ledger identity is invalid") from error
        if (
            row is None
            or row[0] != self._SCHEMA_VERSION
            or row[1] != self._store_instance_id
            or type(row[2]) is not int
            or row[2] < 0
        ):
            raise GeminiCallLedgerError("Gemini call ledger instance changed after startup")
        self._observe_generation(int(row[2]), floor=floor, token=row[3], token_at_floor=row[4])

    @property
    def _max_seen_generation(self) -> int:
        generation = self._commit_marks.generation
        return 0 if generation is None else generation

    def _generation_floor(self) -> CommitMark | None:
        return self._commit_marks.floor()

    def _observe_generation(
        self,
        generation: int,
        *,
        floor: CommitMark | None,
        token: object,
        token_at_floor: object,
    ) -> None:
        """Reject a rolled-back snapshot or a reused generation.

        A commit is recorded only after SQLite reports it durable, so any generation
        at or below the floor is visible to a statement that starts afterwards. A lower
        value therefore proves a rollback, not a concurrent commit. Each commit also
        stores a random token (``commit_identity``): a different or missing token at the
        floor generation proves that the file was restored and a later write reached a
        generation this process had already seen, so the lost commit is detected.
        """

        check = self._commit_marks.observe(
            floor=floor,
            generation=generation,
            token=token,
            token_at_floor=token_at_floor,
        )
        self._raise_for_commit_check(check, generation)

    def _record_committed_generation(self, generation: int, *, token: str) -> None:
        self._raise_for_commit_check(
            self._commit_marks.record_committed(generation, token),
            generation,
        )

    @staticmethod
    def _raise_for_commit_check(check: CommitCheck, generation: int) -> None:
        if check is CommitCheck.ROLLED_BACK:
            raise GeminiCallLedgerError("Gemini call ledger generation moved backwards")
        if check is CommitCheck.REUSED:
            raise GeminiCallLedgerError(
                f"Gemini call ledger commit generation was reused (generation {generation})"
            )
        if check is CommitCheck.TOKEN_INVALID:
            raise _missing_commit_token(generation)

    def _commit_write(self, connection: SqliteConnection) -> None:
        generation_row = connection.execute(
            "UPDATE gemini_call_ledger_meta "
            "SET commit_generation = commit_generation + 1 "
            "RETURNING commit_generation"
        ).fetchone()
        if generation_row is None or type(generation_row[0]) is not int:
            raise GeminiCallLedgerError("Gemini call ledger generation is unavailable")
        generation = int(generation_row[0])
        token = new_commit_token()
        try:
            connection.execute(
                f"INSERT INTO {self._COMMIT_TOKEN_TABLE} (generation, token) VALUES (?, ?)",
                (generation, token),
            )
        except self._sqlite.IntegrityError as error:
            # Token rows are immutable, so an existing row means the counter went back.
            raise GeminiCallLedgerError(
                f"Gemini call ledger commit generation was reused (generation {generation})"
            ) from error
        connection.execute("COMMIT")
        self._record_committed_generation(generation, token=token)

    def _initialize(self) -> str:
        deadline = time.monotonic() + milliseconds_to_seconds(self._busy_timeout_ms)
        with self._connection() as connection:
            self._enable_wal_before_deadline(connection, deadline)
            remaining_ms = math.ceil((deadline - time.monotonic()) * 1_000)
            if remaining_ms <= 0:
                raise GeminiCallLedgerError(
                    "Gemini call ledger bootstrap exceeded its busy deadline"
                )
            connection.execute(
                f"PRAGMA busy_timeout = {bounded_int32(min(remaining_ms, self._busy_timeout_ms))}"
            )
            try:
                connection.execute("BEGIN IMMEDIATE")
            except self._sqlite.OperationalError as error:
                if self._is_sqlite_busy(error):
                    raise GeminiCallLedgerError("Gemini call ledger bootstrap is busy") from error
                raise
            try:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS gemini_call_reservations (
                        role TEXT NOT NULL,
                        logical_call_sha256 TEXT NOT NULL,
                        sequence_number INTEGER NOT NULL,
                        state TEXT NOT NULL,
                        attempt_count INTEGER NOT NULL DEFAULT 0,
                        PRIMARY KEY (role, logical_call_sha256),
                        UNIQUE (role, sequence_number)
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS gemini_call_ledger_meta (
                        schema_version INTEGER PRIMARY KEY,
                        store_instance_id TEXT,
                        commit_generation INTEGER
                    )
                    """
                )
                for statement in commit_token_table_statements(self._COMMIT_TOKEN_TABLE):
                    connection.execute(statement)
                meta_columns = {
                    str(row[1])
                    for row in connection.execute(
                        "PRAGMA table_info(gemini_call_ledger_meta)"
                    ).fetchall()
                }
                if "store_instance_id" not in meta_columns:
                    connection.execute(
                        "ALTER TABLE gemini_call_ledger_meta ADD COLUMN store_instance_id TEXT"
                    )
                if "commit_generation" not in meta_columns:
                    connection.execute(
                        "ALTER TABLE gemini_call_ledger_meta ADD COLUMN commit_generation INTEGER"
                    )
                rows = connection.execute(
                    "SELECT schema_version, store_instance_id, commit_generation "
                    "FROM gemini_call_ledger_meta"
                ).fetchall()
                if not rows:
                    instance_id = uuid4().hex
                    connection.execute(
                        "INSERT INTO gemini_call_ledger_meta "
                        "(schema_version, store_instance_id, commit_generation) "
                        "VALUES (?, ?, 0)",
                        (self._SCHEMA_VERSION, instance_id),
                    )
                elif (
                    len(rows) == 1 and rows[0][0] == 1 and rows[0][1] is None and rows[0][2] is None
                ):
                    instance_id = uuid4().hex
                    columns = {
                        str(row[1])
                        for row in connection.execute(
                            "PRAGMA table_info(gemini_call_reservations)"
                        ).fetchall()
                    }
                    if "attempt_count" not in columns:
                        connection.execute(
                            "ALTER TABLE gemini_call_reservations "
                            "ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0"
                        )
                    connection.execute(
                        """
                        UPDATE gemini_call_reservations
                        SET attempt_count = CASE WHEN state = 'reserved' THEN 0 ELSE 1 END
                        """
                    )
                    connection.execute(
                        "UPDATE gemini_call_ledger_meta "
                        "SET schema_version = ?, store_instance_id = ?, "
                        "commit_generation = 0",
                        (self._SCHEMA_VERSION, instance_id),
                    )
                elif (
                    len(rows) == 1 and rows[0][0] == 2 and rows[0][1] is None and rows[0][2] is None
                ):
                    instance_id = uuid4().hex
                    connection.execute(
                        "UPDATE gemini_call_ledger_meta "
                        "SET schema_version = ?, store_instance_id = ?, "
                        "commit_generation = 0",
                        (self._SCHEMA_VERSION, instance_id),
                    )
                elif (
                    len(rows) == 1
                    and rows[0][0] == self._PRE_TOKEN_SCHEMA_VERSION
                    and isinstance(rows[0][1], str)
                    and len(rows[0][1]) == 32
                    and all(character in "0123456789abcdef" for character in rows[0][1])
                    and rows[0][2] is None
                ):
                    instance_id = str(rows[0][1])
                    connection.execute(
                        "UPDATE gemini_call_ledger_meta "
                        "SET schema_version = ?, commit_generation = 0",
                        (self._SCHEMA_VERSION,),
                    )
                elif (
                    len(rows) == 1
                    and rows[0][0] == self._PRE_TOKEN_SCHEMA_VERSION
                    and isinstance(rows[0][1], str)
                    and len(rows[0][1]) == 32
                    and all(character in "0123456789abcdef" for character in rows[0][1])
                    and type(rows[0][2]) is int
                    and rows[0][2] >= 0
                ):
                    # Additive migration: existing rows are untouched; the token of the
                    # next commit becomes the first one a reader can compare.
                    instance_id = str(rows[0][1])
                    connection.execute(
                        "UPDATE gemini_call_ledger_meta SET schema_version = ?",
                        (self._SCHEMA_VERSION,),
                    )
                elif (
                    len(rows) == 1
                    and rows[0][0] == self._SCHEMA_VERSION
                    and isinstance(rows[0][1], str)
                    and len(rows[0][1]) == 32
                    and all(character in "0123456789abcdef" for character in rows[0][1])
                    and type(rows[0][2]) is int
                    and rows[0][2] >= 0
                ):
                    instance_id = str(rows[0][1])
                    current_token = connection.execute(
                        f"SELECT token FROM {self._COMMIT_TOKEN_TABLE} WHERE generation = ?",
                        (rows[0][2],),
                    ).fetchone()
                    if current_token is None or not is_commit_token(current_token[0]):
                        raise _missing_commit_token(rows[0][2])
                else:
                    raise GeminiCallLedgerError("Gemini call ledger schema is incompatible")
                for role, limit in self._limits.items():
                    used = connection.execute(
                        "SELECT COUNT(*) FROM gemini_call_reservations WHERE role = ?",
                        (role.value,),
                    ).fetchone()
                    observed = int(used[0]) if used is not None else -1
                    permitted_inactive_history = (
                        role is GeminiCallRole.PLANNER and self._allow_inactive_planner_history
                    )
                    if observed < 0:
                        raise GeminiCallLedgerError(
                            f"Gemini {role.value} durable usage exceeds configured limit"
                        )
                    if observed > limit and not permitted_inactive_history:
                        # A lowered configured ceiling is a budget fact, not a ledger fault.
                        raise GeminiBudgetExhaustedError(
                            f"Gemini {role.value} durable usage exceeds configured limit"
                        )
                self._commit_write(connection)
            except BaseException:
                connection.execute("ROLLBACK")
                raise
        return instance_id

    def _is_sqlite_busy(self, error: BaseException) -> bool:
        return self._sqlite.is_busy(error)

    def _enable_wal_before_deadline(
        self,
        connection: SqliteConnection,
        deadline: float,
    ) -> None:
        while True:
            try:
                row = connection.execute("PRAGMA journal_mode = WAL").fetchone()
            except self._sqlite.OperationalError as error:
                if not self._is_sqlite_busy(error):
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise GeminiCallLedgerError(
                        "Gemini call ledger WAL bootstrap is busy"
                    ) from error
                # Yield to the scheduler; SQLite and the configured absolute deadline own
                # the wait budget. No second source-selected polling duration is imposed.
                time.sleep(0)
            else:
                if row is None or str(row[0]).lower() != "wal":
                    raise GeminiCallLedgerError("Gemini call ledger WAL bootstrap failed")
                return

    @staticmethod
    def _units_used(connection: SqliteConnection, role: GeminiCallRole) -> int:
        """Count paid-dispatch units: a reservation is one, each extra claimed attempt another.

        A retry is a second paid dispatch, so it consumes the role's call limit exactly like a
        reservation does (decision 319(7): every retry is counted in the budget).
        """

        row = connection.execute(
            "SELECT COALESCE(SUM(CASE WHEN attempt_count > 1 THEN attempt_count ELSE 1 END), 0) "
            "FROM gemini_call_reservations WHERE role = ?",
            (role.value,),
        ).fetchone()
        if row is None:
            raise GeminiCallLedgerError("Gemini call ledger count is unavailable")
        return int(row[0])

    def _used_sync(self, role: GeminiCallRole) -> int:
        with self._connection() as connection:
            return self._units_used(connection, role)

    def _reserve_sync(
        self,
        role: GeminiCallRole,
        logical_call_sha256: str,
        expected_sequence: int | None = None,
    ) -> GeminiCallReservation:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                existing = connection.execute(
                    """
                    SELECT sequence_number, state
                    FROM gemini_call_reservations
                    WHERE role = ? AND logical_call_sha256 = ?
                    """,
                    (role.value, logical_call_sha256),
                ).fetchone()
                if existing is not None:
                    if expected_sequence is not None and int(existing[0]) != expected_sequence:
                        raise GeminiCallLedgerError(
                            "Gemini call sequence does not match the expected slot"
                        )
                    self._commit_write(connection)
                    return GeminiCallReservation(
                        role=role,
                        logical_call_sha256=logical_call_sha256,
                        sequence_number=int(existing[0]),
                        state=str(existing[1]),
                        created=False,
                    )
                used = connection.execute(
                    "SELECT COUNT(*) FROM gemini_call_reservations WHERE role = ?",
                    (role.value,),
                ).fetchone()
                if used is None:
                    raise GeminiCallLedgerError("Gemini call ledger count is unavailable")
                sequence_number = int(used[0]) + 1
                if expected_sequence is not None and sequence_number != expected_sequence:
                    raise GeminiCallLedgerError(
                        "Gemini call sequence does not match the expected slot"
                    )
                if self._units_used(connection, role) + 1 > self.limit_for(role):
                    raise GeminiBudgetExhaustedError(
                        f"Gemini {role.value} call budget is exhausted"
                    )
                connection.execute(
                    """
                    INSERT INTO gemini_call_reservations
                        (role, logical_call_sha256, sequence_number, state)
                    VALUES (?, ?, ?, 'reserved')
                    """,
                    (role.value, logical_call_sha256, sequence_number),
                )
                self._commit_write(connection)
                return GeminiCallReservation(
                    role=role,
                    logical_call_sha256=logical_call_sha256,
                    sequence_number=sequence_number,
                    state="reserved",
                    created=True,
                )
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def _reserve_batch_sync(
        self,
        role: GeminiCallRole,
        logical_call_digests: tuple[str, ...],
    ) -> tuple[GeminiCallReservation, ...]:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                for digest in logical_call_digests:
                    existing = connection.execute(
                        """
                        SELECT 1 FROM gemini_call_reservations
                        WHERE role = ? AND logical_call_sha256 = ?
                        """,
                        (role.value, digest),
                    ).fetchone()
                    if existing is not None:
                        raise GeminiCallAlreadyReservedError(
                            "Gemini logical call already has a reservation"
                        )
                used = connection.execute(
                    "SELECT COUNT(*) FROM gemini_call_reservations WHERE role = ?",
                    (role.value,),
                ).fetchone()
                if used is None:
                    raise GeminiCallLedgerError("Gemini call ledger count is unavailable")
                first = int(used[0]) + 1
                if self._units_used(connection, role) + len(logical_call_digests) > self.limit_for(
                    role
                ):
                    raise GeminiBudgetExhaustedError(
                        f"Gemini {role.value} call budget is exhausted"
                    )
                reservations: list[GeminiCallReservation] = []
                for offset, digest in enumerate(logical_call_digests):
                    connection.execute(
                        """
                        INSERT INTO gemini_call_reservations
                            (role, logical_call_sha256, sequence_number, state)
                        VALUES (?, ?, ?, 'reserved')
                        """,
                        (role.value, digest, first + offset),
                    )
                    reservations.append(
                        GeminiCallReservation(
                            role=role,
                            logical_call_sha256=digest,
                            sequence_number=first + offset,
                            state="reserved",
                            created=True,
                        )
                    )
                self._commit_write(connection)
                return tuple(reservations)
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def _claim_transport_attempt_sync(
        self,
        reservation: GeminiCallReservation,
        max_attempts: int,
    ) -> bool:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                prior = connection.execute(
                    """
                    SELECT attempt_count FROM gemini_call_reservations
                    WHERE role = ? AND logical_call_sha256 = ?
                      AND state IN ('reserved', 'retryable') AND attempt_count < ?
                    """,
                    (reservation.role.value, reservation.logical_call_sha256, max_attempts),
                ).fetchone()
                # The reservation's own unit covers the first dispatch; every retry is one more
                # paid dispatch and must still fit the role ceiling before it is claimed.
                if (
                    prior is not None
                    and int(prior[0]) >= 1
                    and self._units_used(connection, reservation.role) + 1
                    > self.limit_for(reservation.role)
                ):
                    raise GeminiBudgetExhaustedError(
                        f"Gemini {reservation.role.value} call budget is exhausted"
                    )
                changed = connection.execute(
                    """
                    UPDATE gemini_call_reservations
                    SET state = 'dispatch_started', attempt_count = attempt_count + 1
                    WHERE role = ? AND logical_call_sha256 = ?
                      AND state IN ('reserved', 'retryable')
                      AND attempt_count < ?
                      AND sequence_number <= ?
                    """,
                    (
                        reservation.role.value,
                        reservation.logical_call_sha256,
                        max_attempts,
                        self.limit_for(reservation.role),
                    ),
                ).rowcount
                self._commit_write(connection)
                return bool(changed == 1)
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def _mark_retryable_failure_sync(
        self,
        reservation: GeminiCallReservation,
        outcome: str,
    ) -> bool:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                changed = connection.execute(
                    """
                    UPDATE gemini_call_reservations
                    SET state = 'retryable'
                    WHERE role = ? AND logical_call_sha256 = ? AND state = 'dispatch_started'
                    """,
                    (reservation.role.value, reservation.logical_call_sha256),
                ).rowcount
                self._commit_write(connection)
                return bool(changed == 1)
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def _attempts_used_sync(self, reservation: GeminiCallReservation) -> int:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT attempt_count
                FROM gemini_call_reservations
                WHERE role = ? AND logical_call_sha256 = ?
                """,
                (reservation.role.value, reservation.logical_call_sha256),
            ).fetchone()
        if row is None:
            raise GeminiCallLedgerError("Gemini call reservation is unavailable")
        return int(row[0])

    def _settle_sync(self, reservation: GeminiCallReservation, outcome: str) -> None:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    """
                    UPDATE gemini_call_reservations
                    SET state = ?
                    WHERE role = ? AND logical_call_sha256 = ?
                      AND state IN ('dispatch_started', 'retryable')
                    """,
                    (outcome, reservation.role.value, reservation.logical_call_sha256),
                )
                self._commit_write(connection)
            except BaseException:
                connection.execute("ROLLBACK")
                raise


def _logical_call_sha256(logical_call_id: str) -> str:
    if not isinstance(logical_call_id, str) or not logical_call_id or len(logical_call_id) > 512:
        raise ValueError("Gemini logical call identifier is invalid")
    return hashlib.sha256(logical_call_id.encode("utf-8")).hexdigest()
