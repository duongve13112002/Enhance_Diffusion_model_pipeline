"""Durable call ledger of the Gemini VLM provider (decisions 450, 456, 457, 475).

One SQLite file holds every call the provider may make. A reservation is admitted in a single
``BEGIN IMMEDIATE`` transaction that checks, from the rows alone: the pre-registered job list, the
authorized window (``arm_window_store``), the per-job, rolling-day, per-key-day and per-stage
call caps, the API-error stop and the monthly USD guard (``claude_usd_budget.evaluate_usd``, the
arithmetic Claude shares). Two processes serialized by the lock can never jointly exceed a cap; a
locked or unreadable ledger refuses, it never admits.

Every cap is the profile's value (decisions 315, 457): an integer or an explicit ``null``. A call
is counted whatever the limit, and the limits in force are stored with it. An in-flight or
ambiguous row counts toward the call caps and is priced at its worst case; only a settled call
with consistent usage is charged what the usage costs. Re-reserving a ``call_id`` names the
stored row (``created`` false), counts nothing twice and grants nothing: only the caller that
created a row can send, settle or release it. The ledger holds no prompt, image, answer or
credential: only identifiers, digests, token counts and states.
"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, tzinfo
from fractions import Fraction
from pathlib import Path
from typing import Final, Literal
from uuid import uuid4

from image_correction import claude_usd_budget as usd_budget
from image_correction.arm_window_store import ArmWindowStore, WindowTables
from image_correction.call_limits import (
    CALL_LIMIT_STORAGE_BOUND,
    admits,
    limit_label,
)
from image_correction.claude_usd_budget import UsdRefusal, UsdSpend, UsdStatus
from image_correction.gemini_vlm_manifest import GeminiJobManifest
from image_correction.gemini_vlm_settings import (
    GEMINI_VLM_STAGES,
    GeminiVlmError,
    GeminiVlmSettings,
)
from image_correction.gemini_vlm_usd import (
    GeminiUsage,
    GeminiUsdCall,
    price_for,
    resolve_time_zone,
    settled_cost,
    worst_case_cost,
)
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.paths import ProjectPaths
from image_correction.sqlite_driver import (
    SqliteConnection,
    SqliteDriver,
    sqlite_ledger_file_identity,
)
from image_correction.wait_limits import bounded_wait, milliseconds_to_seconds

GeminiVlmCallState = Literal[
    "reserved",
    "dispatch_started",
    "succeeded",
    "api_error",
    "ambiguous",
    "cancelled",
    "no_response",
]
# Protocol-bound states: what counts toward the call caps, the API-error stop and the terminal set.
_SPEND_STATES: Final = ("reserved", "dispatch_started", "succeeded", "ambiguous")
_ERROR_HELD_STATES: Final = ("reserved", "dispatch_started", "api_error")
_TERMINAL_STATES: Final = frozenset(
    {"succeeded", "api_error", "ambiguous", "cancelled", "no_response"}
)
_ALL_STATES: Final = frozenset({*_SPEND_STATES, "api_error", "cancelled", "no_response"})
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}\Z")
# Protocol-bound ledger schema revision written by this module's own creation.
_SCHEMA_VERSION: Final = "1"
# Fixed metadata a receipt may carry: no request, answer, error body or credential content.
_RECEIPT_KEYS: Final = frozenset(
    {
        "provider_id",
        "model_id",
        "model_version",
        "identity_verified",
        "runtime_revision",
        "response_sha256",
        "schema_sha256",
        "prompt_sha256",
        "images",
        # Digest of the call's ordered original and sent picture hashes (never picture content).
        "image_transfers_sha256",
        "input_tokens_upper_bound",
        "prompt_tokens",
        "cached_tokens",
        "candidate_tokens",
        "thought_tokens",
        "tool_use_tokens",
        "total_tokens",
        "finish_reason",
        "failure_code",
        # Why a rate-limited call was not sent again (a closed reason of the provider).
        "retry_stop",
    }
)
_USAGE_FIELDS: Final = (
    "prompt_tokens",
    "cached_tokens",
    "candidate_tokens",
    "thought_tokens",
    "tool_use_tokens",
    "total_tokens",
)


def _holds_retries(connection: SqliteConnection) -> bool:
    """Whether a call ever reserved retries in this ledger (the first one creates the table)."""

    return (
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='gemini_vlm_attempts'"
        ).fetchone()
        is not None
    )


def _attempt_rows(connection: SqliteConnection, *, retries_only: bool = False) -> str:
    """The subquery of the rows whose call reserved retries; ``retries_only`` keeps the rows that
    are a retry of another row, not a call of their own. A ledger without retries has none."""

    if not _holds_retries(connection):
        return "SELECT NULL WHERE 0"
    return "SELECT call_id FROM gemini_vlm_attempts" + (" WHERE ordinal > 0" * retries_only)


def _charged_rows(connection: SqliteConnection) -> str:
    """The SQL condition of a row that holds a place in the job, role, day and stage caps (its
    parameters are ``_SPEND_STATES``). A rejected attempt holds one only when its call reserved
    retries, as ``_usd_spends`` charges it."""

    spend = ",".join("?" for _ in _SPEND_STATES)
    return (
        f"(state IN ({spend}) OR (state='api_error' AND call_id IN ({_attempt_rows(connection)})))"
    )


class GeminiVlmLedgerError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Gemini VLM call ledger refused the operation")


class GeminiVlmDispatchExpiredError(GeminiVlmLedgerError):
    """The caller's deadline passed before the dispatch mark; the row is still only reserved."""


class GeminiVlmPeriodEndedError(GeminiVlmLedgerError):
    """No spend period can be proven for the call: its hold belongs to one that is over (the rolling
    day; for a retry also the month or a paced day), the current one has no credit for it, or the
    clock is behind a date the ledger already holds. Nothing was reserved or marked."""


class GeminiVlmBudgetExhaustedError(GeminiVlmLedgerError):
    """A job, day, key, stage or API-error ceiling cannot admit another dispatch."""


class GeminiVlmWindowExhaustedError(GeminiVlmBudgetExhaustedError):
    """The authorized window has no call left; nothing was reserved."""


class GeminiVlmUnregisteredJobError(GeminiVlmLedgerError):
    """The job is not on the pre-registered list; nothing was reserved."""


class GeminiVlmUsdExhaustedError(GeminiVlmBudgetExhaustedError):
    """The monthly USD credit or today's pacing allowance cannot admit the call.

    ``reason`` is a closed label; the amounts stay in the ledger, never in the message.
    """

    def __init__(self, reason: UsdRefusal) -> None:
        super().__init__()
        self.reason: UsdRefusal = reason


@dataclass(frozen=True, slots=True)
class GeminiWindowAdmission:
    """The window every call is admitted under (the ``WindowAdmission`` the store reads)."""

    authorizing_decision: str
    arm_id: str
    ceiling: int | None
    limits_sha256: str
    manifest_sha256: str


@dataclass(frozen=True, slots=True)
class GeminiVlmReservation:
    call_id: str
    request_sha256: str
    stage: str
    # The key that marks, settles and releases the row: handed to its creator only, once.
    commit_token: str
    # False when the call id was already reserved: the stored row, nothing counted again. It
    # carries no token, because the row belongs to the caller that created it.
    created: bool = True
    # The call id of the attempt this row may retry (``None``: the first attempt of the call).
    follows: str | None = None
    # The number of the grant record the row was reserved under (``_record_grant``); 0 in a ledger
    # that never held retries, which records none.
    grant: int = 0
    # The rows reserved with this one for a possible retry, in order (on a first attempt only).
    retries: tuple[GeminiVlmReservation, ...] = ()


@dataclass(frozen=True, slots=True)
class GeminiVlmWindowStatus:
    authorizing_decision: str
    arm_id: str
    ceiling: int | None
    used: int

    @property
    def limit_label(self) -> str:
        return limit_label(self.ceiling)


@dataclass(frozen=True, slots=True)
class GeminiBatchCapacity:
    """What ``batch_capacity`` found: the planned batch, what the ledger already counts and the
    first limit the batch would pass (``refusal`` is ``None`` when it fits). Advisory only."""

    calls: int
    attempts: int
    window_used: int
    day_attempts_used: int
    stage_attempts_used: int
    errors_held: int
    usd_worst_case: float
    refusal: str | None

    def as_record(self) -> dict[str, object]:
        return {
            "calls": self.calls,
            "attempts": self.attempts,
            "window_used": self.window_used,
            "day_attempts_used": self.day_attempts_used,
            "stage_attempts_used": self.stage_attempts_used,
            "errors_held": self.errors_held,
            "usd_worst_case": self.usd_worst_case,
            "refusal": self.refusal,
        }


def _admission(settings: GeminiVlmSettings, manifest: GeminiJobManifest) -> GeminiWindowAdmission:
    window = settings.window
    limits = settings.arm_limits()
    if manifest.sha256 != window.job_manifest_sha256 or manifest.limits != limits:
        raise GeminiVlmLedgerError()
    return GeminiWindowAdmission(
        authorizing_decision=window.authorizing_decision,
        arm_id=window.arm_id,
        ceiling=window.max_window_calls,
        limits_sha256=limits.sha256(),
        manifest_sha256=manifest.sha256,
    )


class GeminiVlmCallLedger:
    """SQLite ACID reservations, with one connection per owned operation."""

    def __init__(
        self,
        paths: ProjectPaths,
        settings: GeminiVlmSettings,
        manifest: GeminiJobManifest,
        *,
        clock: Callable[[], float] = time.time,
        reload_manifest: Callable[[], GeminiJobManifest] | None = None,
    ) -> None:
        """``reload_manifest`` reads the pinned job list again before a send (``_require_grant``;
        ``None``: the given ``manifest`` has no file)."""

        self._paths = paths
        self._clock = clock
        self._reload_manifest = reload_manifest
        # The tokens this object marked as sent: the proof a release after the mark needs.
        self._marks: set[str] = set()
        self._settings = GeminiVlmSettings.model_validate(settings.model_dump())
        self._admission = _admission(self._settings, manifest)
        self._manifest = manifest
        self._sqlite = SqliteDriver(self._settings.ledger.sqlite_policy())
        approved = {"runs", ".tmp"}
        self._path = paths.resolve(
            self._settings.ledger.path.replace("\\", "/"), approved_directories=approved
        )
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path = paths.resolve(self._path, approved_directories=approved)
        self._approved = approved
        self._parent_identity = self._identity(self._path.parent)
        self._file_identity: tuple[int, int] | None = None
        self._instance_id: str | None = None
        self._windows = ArmWindowStore(
            tables=WindowTables(
                windows="gemini_vlm_windows",
                calls="gemini_vlm_window_calls",
                limits="gemini_vlm_window_limits",
                reservations="gemini_vlm_reservations",
            ),
            ledger_path=self._path,
            refuse=GeminiVlmLedgerError,
            exhausted=GeminiVlmWindowExhaustedError,
            storage_bound=CALL_LIMIT_STORAGE_BOUND,
        )
        with self._transaction() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS gemini_vlm_meta (key TEXT PRIMARY KEY, value TEXT "
                "NOT NULL)"
            )
            row = connection.execute(
                "SELECT value FROM gemini_vlm_meta WHERE key='instance_id'"
            ).fetchone()
            if row is None:
                self._instance_id = uuid4().hex
                connection.execute(
                    "INSERT INTO gemini_vlm_meta VALUES ('instance_id', ?)", (self._instance_id,)
                )
                connection.execute(
                    "INSERT INTO gemini_vlm_meta VALUES ('schema_version', ?)", (_SCHEMA_VERSION,)
                )
                connection.execute(
                    "INSERT INTO gemini_vlm_meta VALUES ('ledger_path', ?)", (self._pinned_path(),)
                )
                connection.execute(
                    "INSERT INTO gemini_vlm_meta VALUES ('data_boundary', ?)",
                    (self._settings.data_boundary,),
                )
            else:
                self._instance_id = str(row[0])
                self._check_meta(connection)
            connection.execute("""CREATE TABLE IF NOT EXISTS gemini_vlm_reservations (
                call_id TEXT PRIMARY KEY, request_sha256 TEXT NOT NULL, stage TEXT NOT NULL,
                job_id TEXT NOT NULL, job_mode TEXT NOT NULL, original_sha256 TEXT NOT NULL,
                commit_token TEXT NOT NULL UNIQUE, state TEXT NOT NULL,
                receipt_json TEXT NOT NULL DEFAULT '{}', reserved_at REAL NOT NULL,
                settled_at REAL, model_id TEXT NOT NULL, input_tokens_upper INTEGER NOT NULL,
                max_output_tokens INTEGER NOT NULL, thinking_tokens_upper INTEGER NOT NULL,
                attempts INTEGER NOT NULL)""")
            self._windows.create_tables(connection)
            # The limits in force when each call was admitted, as decimal text or ``unlimited``.
            connection.execute("""CREATE TABLE IF NOT EXISTS gemini_vlm_call_limits (
                call_id TEXT PRIMARY KEY, window_limit TEXT NOT NULL, job_limit TEXT NOT NULL,
                day_limit TEXT NOT NULL, key_day_limit TEXT NOT NULL, stage_limit TEXT NOT NULL,
                role_limit TEXT NOT NULL, usd_credit TEXT NOT NULL, limits_sha256 TEXT NOT NULL,
                manifest_sha256 TEXT NOT NULL)""")
            if _holds_retries(connection):
                # A call may be waiting for its retry under the grant this one replaces.
                self._record_grant(connection, self._now())
        try:
            self._file_identity = sqlite_ledger_file_identity(self._path)
        except OSError:
            raise GeminiVlmLedgerError() from None

    def _pinned_path(self) -> str:
        return self._settings.arm_limits().ledger_path

    def _check_meta(self, connection: SqliteConnection) -> None:
        """Refuse a ledger of another schema revision, opened under another profile path or
        recording another data boundary (every call it counts left the host for a third party)."""

        meta = dict(connection.execute("SELECT key, value FROM gemini_vlm_meta").fetchall())
        if (
            meta.get("schema_version") != _SCHEMA_VERSION
            or meta.get("ledger_path") != self._pinned_path()
            or meta.get("data_boundary") != self._settings.data_boundary
        ):
            raise GeminiVlmLedgerError()

    def __repr__(self) -> str:
        return "GeminiVlmCallLedger(path=<project-local>, credentials=<none>)"

    @staticmethod
    def _identity(path: Path) -> tuple[int, int]:
        info = path.stat()
        return info.st_dev, info.st_ino

    def _now(self) -> float:
        now = self._clock()
        if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
            raise GeminiVlmLedgerError()
        return float(now)

    def _spend_time(self, connection: SqliteConnection) -> float:
        """The time a reservation or a mark is dated with, read under the lock the caller holds.

        A clock behind a date the ledger holds is refused. Dates therefore never decrease from one
        transaction to the next, and with ``_require_open_period`` no rolling window ever holds
        more charged sends than its cap, whatever the clock does.
        """

        now = self._now()
        latest = connection.execute(
            "SELECT MAX(reserved_at) FROM gemini_vlm_reservations"
        ).fetchone()[0]
        if latest is not None and now < latest:
            raise GeminiVlmPeriodEndedError()
        return now

    @contextmanager
    def _transaction(self) -> Iterator[SqliteConnection]:
        try:
            resolved = self._paths.resolve(self._path, approved_directories=self._approved)
            if resolved != self._path or self._identity(self._path.parent) != self._parent_identity:
                raise GeminiVlmLedgerError()
            try:
                file_identity = sqlite_ledger_file_identity(self._path)
            except FileNotFoundError:
                file_identity = None
            if self._file_identity is not None and file_identity != self._file_identity:
                raise GeminiVlmLedgerError()
            existing = file_identity is not None
            with closing(
                self._sqlite.connect(
                    f"{self._path.as_uri()}?mode=rw" if existing else self._path,
                    uri=existing,
                    timeout=bounded_wait(
                        milliseconds_to_seconds(self._settings.ledger.busy_timeout_ms)
                    ),
                    isolation_level=None,
                )
            ) as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    opened = sqlite_ledger_file_identity(self._path)
                    if file_identity is not None and opened != file_identity:
                        raise GeminiVlmLedgerError()
                    if self._instance_id is not None:
                        row = connection.execute(
                            "SELECT value FROM gemini_vlm_meta WHERE key='instance_id'"
                        ).fetchone()
                        if row is None or row[0] != self._instance_id:
                            raise GeminiVlmLedgerError()
                    yield connection
                    connection.commit()
                except BaseException:
                    connection.rollback()
                    raise
        except (OSError, self._sqlite.Error):
            raise GeminiVlmLedgerError() from None

    @staticmethod
    def _check_rows(connection: SqliteConnection) -> None:
        """Refuse any row outside the known vocabulary, or a window row without its reservation."""

        for stage, state, job_id in connection.execute(
            "SELECT stage, state, job_id FROM gemini_vlm_reservations"
        ).fetchall():
            if (
                state not in _ALL_STATES
                or stage not in GEMINI_VLM_STAGES
                or not isinstance(job_id, str)
                or _IDENTIFIER.fullmatch(job_id) is None
            ):
                raise GeminiVlmLedgerError()
        mismatched = connection.execute(
            "SELECT 1 FROM gemini_vlm_reservations WHERE call_id NOT IN "
            "(SELECT call_id FROM gemini_vlm_window_calls) UNION ALL "
            "SELECT 1 FROM gemini_vlm_window_calls WHERE call_id NOT IN "
            "(SELECT call_id FROM gemini_vlm_reservations) LIMIT 1"
        ).fetchone()
        if mismatched is not None:
            raise GeminiVlmLedgerError()

    def reserve(
        self,
        call_id: str,
        request_sha256: str,
        stage: str,
        job_id: str,
        *,
        job_mode: str,
        original_sha256: str,
        usd_call: GeminiUsdCall,
        role_cap: int | None,
    ) -> GeminiVlmReservation:
        """Reserve one call against the registered list, the window, every cap and the USD guard.

        The call gets one row per attempt the profile allows (``transport.max_retries``): every
        check and every insert run in one transaction, each row against the rows before it, so
        either the whole worst case fits or nothing is reserved. Each row weighs its own
        ``usd_call.attempts`` (decision 321(2)) in every call cap. ``role_cap`` is the calling
        stage's own limit on one job's attempts (an integer, ``0`` refusing every call, or
        ``None`` for no limit); it is stored with the row like the profile's limits.
        """

        if (
            not isinstance(call_id, str)
            or not _IDENTIFIER.fullmatch(call_id)
            or not isinstance(request_sha256, str)
            or not _DIGEST.fullmatch(request_sha256)
            or stage not in GEMINI_VLM_STAGES
            or stage not in self._settings.stages
            or not isinstance(job_id, str)
            or not _IDENTIFIER.fullmatch(job_id)
            or not isinstance(original_sha256, str)
            or not _DIGEST.fullmatch(original_sha256)
            or not isinstance(usd_call, GeminiUsdCall)
            or usd_call.model_id != self._settings.model
            or not (role_cap is None or (type(role_cap) is int and role_cap >= 0))
        ):
            raise GeminiVlmLedgerError()
        if not self._manifest.admits(mode=job_mode, original_sha256=original_sha256):
            raise GeminiVlmUnregisteredJobError()
        attempts = self._settings.attempts_per_call
        attempt_ids = (call_id, *(f"{call_id}:retry-{n}" for n in range(1, attempts)))
        if not _IDENTIFIER.fullmatch(attempt_ids[-1]):
            raise GeminiVlmLedgerError()
        try:
            zone = resolve_time_zone(self._settings.usd.time_zone)
            price = price_for(self._settings.usd, usd_call.model_id)
            worst_case = worst_case_cost(price, usd_call)
        except GeminiVlmError:
            raise GeminiVlmLedgerError() from None
        with self._transaction() as connection:
            self._check_rows(connection)
            existing = connection.execute(
                "SELECT request_sha256, stage, job_id, job_mode, original_sha256, model_id, "
                "input_tokens_upper, max_output_tokens, thinking_tokens_upper, attempts "
                "FROM gemini_vlm_reservations WHERE call_id=?",
                (call_id,),
            ).fetchone()
            if existing is not None:
                # A resumed or repeated reservation of the very same call: the stored row, never
                # counted twice. Any difference in what it reserved is a refusal.
                same_request = (request_sha256, stage, job_id, job_mode, original_sha256)
                if tuple(existing[:5]) != same_request:
                    raise GeminiVlmLedgerError()
                # A retry row belongs to its call: only that call's own run may send it.
                if connection.execute(
                    f"SELECT 1 WHERE ? IN ({_attempt_rows(connection, retries_only=True)})",
                    (call_id,),
                ).fetchone():
                    raise GeminiVlmLedgerError()
                if tuple(existing[5:]) != (
                    usd_call.model_id,
                    usd_call.input_tokens_upper,
                    usd_call.max_output_tokens,
                    usd_call.thinking_tokens_upper,
                    usd_call.attempts,
                ):
                    raise GeminiVlmLedgerError()
                return GeminiVlmReservation(call_id, request_sha256, stage, "", created=False)
            # A job id names one registered job, so it cannot be reused to dodge its per-job cap.
            clash = connection.execute(
                "SELECT 1 FROM gemini_vlm_reservations WHERE job_id=? "
                "AND (job_mode != ? OR original_sha256 != ?) LIMIT 1",
                (job_id, job_mode, original_sha256),
            ).fetchone()
            if clash is not None:
                # The id belongs to another registered job: this job is not admitted under it.
                raise GeminiVlmUnregisteredJobError()
            now = self._spend_time(connection)
            tokens = [
                self._admit_attempt(
                    connection,
                    attempt_id,
                    (request_sha256, stage, job_id, job_mode, original_sha256),
                    usd_call,
                    role_cap,
                    zone,
                    now,
                    worst_case,
                )
                for attempt_id in attempt_ids
            ]
            grant = 0
            if len(attempt_ids) > 1:
                # Every row of a call that reserved retries, with the call it belongs to. Created
                # by the first such call, so a ledger without retries keeps its schema.
                connection.execute("""CREATE TABLE IF NOT EXISTS gemini_vlm_attempts (
                    call_id TEXT PRIMARY KEY, logical_call_id TEXT NOT NULL,
                    ordinal INTEGER NOT NULL)""")
                connection.executemany(
                    "INSERT INTO gemini_vlm_attempts VALUES (?, ?, ?)",
                    [(name, call_id, ordinal) for ordinal, name in enumerate(attempt_ids)],
                )
            if _holds_retries(connection):
                grant = self._record_grant(connection, now)
            # Inside the transaction, so the witness is serialized by the same lock. A write that
            # fails rolls the reservation back; a commit that fails after it leaves the witness
            # ahead, which refuses the next call (fail closed). It is written once, after the last
            # attempt was admitted: a refused attempt rolls back rows the witness never saw.
            self._windows.write_witness(
                self._admission,
                self._windows.admitted(connection, self._admission.authorizing_decision),
                self._instance_id,
            )
            retries = tuple(
                GeminiVlmReservation(
                    name, request_sha256, stage, token, follows=before, grant=grant
                )
                for before, name, token in zip(
                    attempt_ids, attempt_ids[1:], tokens[1:], strict=False
                )
            )
            return GeminiVlmReservation(
                call_id, request_sha256, stage, tokens[0], grant=grant, retries=retries
            )

    def _admit_attempt(
        self,
        connection: SqliteConnection,
        call_id: str,
        request: tuple[str, str, str, str, str],
        usd_call: GeminiUsdCall,
        role_cap: int | None,
        zone: tzinfo,
        now: float,
        worst_case: Fraction,
    ) -> str:
        """Admit and insert one attempt row against every cap; returns its commit token."""

        settings = self._settings
        _, stage, job_id, job_mode, original_sha256 = request
        since = now - settings.day_window_seconds
        stage_limit = settings.stage_limit(stage)
        window_limit = self._windows.admit(connection, self._admission, now, self._instance_id)
        charged = _charged_rows(connection)
        held = ",".join("?" for _ in _ERROR_HELD_STATES)
        job_spent = int(
            connection.execute(
                "SELECT COALESCE(SUM(attempts), 0) FROM gemini_vlm_reservations "
                "WHERE (job_id=? OR (job_mode=? AND original_sha256=?)) "
                f"AND {charged}",
                (job_id, job_mode, original_sha256, *_SPEND_STATES),
            ).fetchone()[0]
        )
        role_spent = int(
            connection.execute(
                "SELECT COALESCE(SUM(attempts), 0) FROM gemini_vlm_reservations "
                "WHERE (job_id=? OR (job_mode=? AND original_sha256=?)) AND stage=? "
                f"AND {charged}",
                (job_id, job_mode, original_sha256, stage, *_SPEND_STATES),
            ).fetchone()[0]
        )
        day_spent = int(
            connection.execute(
                "SELECT COALESCE(SUM(attempts), 0) FROM gemini_vlm_reservations "
                f"WHERE reserved_at > ? AND {charged}",
                (since, *_SPEND_STATES),
            ).fetchone()[0]
        )
        stage_spent = int(
            connection.execute(
                "SELECT COALESCE(SUM(attempts), 0) FROM gemini_vlm_reservations "
                f"WHERE reserved_at > ? AND stage=? AND {charged}",
                (since, stage, *_SPEND_STATES),
            ).fetchone()[0]
        )
        errors_held = int(
            connection.execute(
                "SELECT COUNT(*) FROM gemini_vlm_reservations "
                f"WHERE reserved_at > ? AND state IN ({held})",
                (since, *_ERROR_HELD_STATES),
            ).fetchone()[0]
        )
        weight = usd_call.attempts
        if (
            not admits(job_spent + weight, settings.max_calls_per_job)
            or not admits(role_spent + weight, role_cap)
            or not admits(day_spent + weight, settings.max_calls_per_day)
            # This host's own rolling-day rows can never exceed the key's cap; other hosts'
            # shares of the key are the profiles' planning (decision 296a), not the ledger's.
            or not admits(day_spent + weight, settings.max_calls_per_key_per_day)
            or not admits(stage_spent + weight, stage_limit)
            or errors_held >= settings.max_api_errors
        ):
            raise GeminiVlmBudgetExhaustedError()
        status = self._admit_usd(connection, zone, now, worst_case)
        commit_token = uuid4().hex
        connection.execute(
            "INSERT INTO gemini_vlm_reservations (call_id, request_sha256, stage, job_id, "
            "job_mode, original_sha256, commit_token, state, reserved_at, model_id, "
            "input_tokens_upper, max_output_tokens, thinking_tokens_upper, attempts) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'reserved', ?, ?, ?, ?, ?, ?)",
            (
                call_id,
                *request,
                commit_token,
                now,
                usd_call.model_id,
                usd_call.input_tokens_upper,
                usd_call.max_output_tokens,
                usd_call.thinking_tokens_upper,
                usd_call.attempts,
            ),
        )
        connection.execute(
            "INSERT INTO gemini_vlm_call_limits (call_id, window_limit, job_limit, "
            "day_limit, key_day_limit, stage_limit, role_limit, usd_credit, limits_sha256, "
            "manifest_sha256) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                call_id,
                limit_label(window_limit),
                limit_label(settings.max_calls_per_job),
                limit_label(settings.max_calls_per_day),
                limit_label(settings.max_calls_per_key_per_day),
                limit_label(stage_limit),
                limit_label(role_cap),
                status.credit_label,
                self._admission.limits_sha256,
                self._admission.manifest_sha256,
            ),
        )
        connection.execute(
            "INSERT INTO gemini_vlm_window_calls (call_id, authorizing_decision) VALUES (?, ?)",
            (call_id, self._admission.authorizing_decision),
        )
        return commit_token

    def _admit_usd(
        self, connection: SqliteConnection, zone: tzinfo, now: float, worst_case: Fraction
    ) -> UsdStatus:
        """Refuse the reservation when the credit or the day's allowance cannot cover it."""

        status = usd_budget.evaluate_usd(
            self._settings.usd, zone, now, self._usd_spends(connection), worst_case
        )
        if status.refusal is not None:
            raise GeminiVlmUsdExhaustedError(status.refusal)
        return status

    def _usd_spends(self, connection: SqliteConnection) -> list[UsdSpend]:
        """Price every row from the ledger alone.

        ``cancelled`` (never sent) costs nothing, and neither does ``api_error`` of a call of one
        attempt. A rejected attempt of a call with retries keeps its worst case: no provider
        document on record says that a 429 is free, and a retry multiplies what an error costs. A
        succeeded call with consistent usage costs its usage; every other admitted row (in flight,
        ambiguous, no response, success without usable usage) costs the worst case it was
        admitted under.
        """

        rows = connection.execute(
            "SELECT state, receipt_json, reserved_at, model_id, input_tokens_upper, "
            "max_output_tokens, thinking_tokens_upper, attempts, "
            f"call_id IN ({_attempt_rows(connection)}) FROM gemini_vlm_reservations"
        ).fetchall()
        spends: list[UsdSpend] = []
        for state, receipt_json, reserved_at, model_id, upper, max_out, thinking, n, tried in rows:
            if state == "cancelled" or (state == "api_error" and not tried):
                continue
            try:
                price = price_for(self._settings.usd, str(model_id))
                admitted = GeminiUsdCall(
                    str(model_id), int(upper), int(max_out), int(thinking), int(n)
                )
            except GeminiVlmError:
                # A stored row the profile cannot price is never read as free.
                raise GeminiVlmLedgerError() from None
            usage = _usage_of(receipt_json) if state == "succeeded" else None
            cost = (
                worst_case_cost(price, admitted)
                if usage is None
                else settled_cost(price, admitted, usage)
            )
            spends.append(UsdSpend(float(reserved_at), cost))
        return spends

    def usd_status(self) -> UsdStatus:
        """Month-to-date spend, today's allowance and the remaining credit (read-only)."""

        zone = resolve_time_zone(self._settings.usd.time_zone)
        now = self._now()
        with self._transaction() as connection:
            spends = self._usd_spends(connection)
        return usd_budget.evaluate_usd(self._settings.usd, zone, now, spends, Fraction(0))

    def window_status(self) -> GeminiVlmWindowStatus | None:
        """Read-only: the window and the calls it counts, ``None`` before first use."""

        decision = self._admission.authorizing_decision
        with self._transaction() as connection:
            self._check_rows(connection)
            state = self._windows.status(connection, decision)
        return None if state is None else GeminiVlmWindowStatus(decision, *state)

    def batch_capacity(
        self,
        stage: str,
        calls: Sequence[GeminiUsdCall],
        *,
        job: tuple[str, str, str] | None = None,
        followups: Mapping[str, tuple[GeminiUsdCall, int]] | None = None,
    ) -> GeminiBatchCapacity:
        """Read-only advisory: whether ``calls`` of ``stage`` would fit the window, the day caps,
        the stage limit, the API-error stop and the USD guard if they were reserved now.

        Nothing is reserved or written. The reservation of each call stays authoritative (it checks
        again inside its own transaction, and another runner can take the room in between), so a
        batch that fits here can still be refused later and a refusal here is never a pass.
        Every planned call weighs all its attempts, as its reservation will.
        A job-bound preview also covers the job cap and its remaining follow-up stages: each maps
        to one request and the ATTEMPTS the stage may hold in the job, the unit of a role's cap (a
        stage that makes ``n`` calls states ``n`` times ``attempts_per_call``).
        """

        if (
            stage not in GEMINI_VLM_STAGES
            or stage not in self._settings.stages
            or not calls
            or any(
                not isinstance(item, GeminiUsdCall) or item.model_id != self._settings.model
                for item in calls
            )
        ):
            raise GeminiVlmLedgerError()
        settings = self._settings
        now = self._now()
        since = now - settings.day_window_seconds
        try:
            zone = resolve_time_zone(settings.usd.time_zone)
            price = price_for(settings.usd, settings.model)
        except GeminiVlmError:
            raise GeminiVlmLedgerError() from None
        held = ",".join("?" for _ in _ERROR_HELD_STATES)
        per_call = settings.attempts_per_call
        with self._transaction() as connection:
            self._check_rows(connection)
            charged = _charged_rows(connection)
            pending_calls = len(calls)
            pending_rows = per_call * len(calls)
            required_weights: dict[str, int] = {
                stage: per_call * sum(item.attempts for item in calls)
            }
            worst_case = per_call * sum(
                (worst_case_cost(price, item) for item in calls), Fraction(0)
            )
            job_spent = 0
            if job is not None:
                job_stages = connection.execute(
                    "SELECT stage, COUNT(*), SUM(attempts) FROM gemini_vlm_reservations "
                    "WHERE (job_id=? OR (job_mode=? AND original_sha256=?)) "
                    f"AND {charged} GROUP BY stage",
                    (*job, *_SPEND_STATES),
                ).fetchall()
                # One row is one attempt of a call.
                job_calls = {name: count for name, count, _ in job_stages}
                job_spent = sum(attempts for _, _, attempts in job_stages)
                for followup, (request, count) in (followups or {}).items():
                    outstanding = max(0, count - job_calls.get(followup, 0))
                    if outstanding < per_call:
                        # A call reserves all its attempts at once: this rest admits no other call.
                        continue
                    pending_calls += outstanding // per_call
                    pending_rows += outstanding
                    required_weights[followup] = (
                        required_weights.get(followup, 0) + outstanding * request.attempts
                    )
                    worst_case += outstanding * worst_case_cost(price, request)
            window = self._windows.status(connection, self._admission.authorizing_decision)
            day_spent = int(
                connection.execute(
                    "SELECT COALESCE(SUM(attempts), 0) FROM gemini_vlm_reservations "
                    f"WHERE reserved_at > ? AND {charged}",
                    (since, *_SPEND_STATES),
                ).fetchone()[0]
            )
            stage_spends = dict(
                connection.execute(
                    "SELECT stage, COALESCE(SUM(attempts), 0) FROM gemini_vlm_reservations "
                    f"WHERE reserved_at > ? AND {charged} GROUP BY stage",
                    (since, *_SPEND_STATES),
                ).fetchall()
            )
            errors_held = int(
                connection.execute(
                    "SELECT COUNT(*) FROM gemini_vlm_reservations "
                    f"WHERE reserved_at > ? AND state IN ({held})",
                    (since, *_ERROR_HELD_STATES),
                ).fetchone()[0]
            )
            status = usd_budget.evaluate_usd(
                settings.usd, zone, now, self._usd_spends(connection), worst_case
            )
        weight = sum(required_weights.values())
        ceiling = self._admission.ceiling if window is None else window[1]
        window_used = 0 if window is None else window[2]
        refusal: str | None = None
        if not admits(window_used + pending_rows, ceiling):
            refusal = "window_short"
        elif job is not None and not admits(job_spent + weight, settings.max_calls_per_job):
            refusal = "job_calls_short"
        elif not admits(day_spent + weight, settings.max_calls_per_day) or not admits(
            day_spent + weight, settings.max_calls_per_key_per_day
        ):
            refusal = "day_calls_short"
        elif any(
            not admits(
                stage_spends.get(name, 0) + attempts,
                settings.stage_limit(name),
            )
            for name, attempts in required_weights.items()
            if attempts
        ):
            refusal = "stage_calls_short"
        elif not admits(errors_held + per_call, settings.max_api_errors):
            # The attempts of one call are held together when it is reserved.
            refusal = "api_error_stop"
        elif status.refusal is not None:
            refusal = str(status.refusal)
        return GeminiBatchCapacity(
            calls=pending_calls,
            attempts=weight,
            window_used=window_used,
            day_attempts_used=day_spent,
            stage_attempts_used=stage_spends.get(stage, 0),
            errors_held=errors_held,
            usd_worst_case=float(worst_case),
            refusal=refusal,
        )

    def limit_history(self) -> list[dict[str, object]]:
        """Read-only: every limit the window was opened or changed to, oldest first."""

        with self._transaction() as connection:
            return self._windows.history(connection, self._admission.authorizing_decision)

    def call_limits(self, call_id: str) -> dict[str, str] | None:
        """Read-only: the limits in force when ``call_id`` was admitted (``None`` if unknown)."""

        if not isinstance(call_id, str) or not _IDENTIFIER.fullmatch(call_id):
            raise GeminiVlmLedgerError()
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT window_limit, job_limit, day_limit, key_day_limit, stage_limit, "
                "role_limit, usd_credit, limits_sha256, manifest_sha256 "
                "FROM gemini_vlm_call_limits WHERE call_id=?",
                (call_id,),
            ).fetchone()
        if row is None:
            return None
        names = (
            "window",
            "job",
            "day",
            "key_day",
            "stage",
            "role",
            "usd_credit",
            "limits_sha256",
            "manifest_sha256",
        )
        return {name: str(value) for name, value in zip(names, row, strict=True)}

    def counts(self) -> dict[str, int]:
        """Rows per state; a state with no row is absent."""

        with self._transaction() as connection:
            self._check_rows(connection)
            rows = connection.execute(
                "SELECT state, COUNT(*) FROM gemini_vlm_reservations GROUP BY state"
            ).fetchall()
        return {str(state): int(count) for state, count in rows}

    def job_calls(self, job_id: str, *, stage: str | None = None) -> int:
        """Read-only: every call the job holds, whatever its state (a stage treats a job that holds
        calls as a resumed run and never spends them twice). The attempts of one call count once.

        ``stage`` restricts the count to that stage's rows: a stage's resumed-run test must not
        be moved by the rows another stage booked under the same job id."""

        if (
            not isinstance(job_id, str)
            or not _IDENTIFIER.fullmatch(job_id)
            or not (stage is None or stage in GEMINI_VLM_STAGES)
        ):
            raise GeminiVlmLedgerError()
        with self._transaction() as connection:
            self._check_rows(connection)
            row = connection.execute(
                "SELECT COUNT(*) FROM gemini_vlm_reservations WHERE job_id=? "
                "AND (? IS NULL OR stage=?) AND call_id NOT IN "
                f"({_attempt_rows(connection, retries_only=True)})",
                (job_id, stage, stage),
            ).fetchone()
        return int(row[0])

    def stage_calls_under(self, job_prefix: str, *, stage: str) -> int:
        """Read-only: the rows of ``stage`` whose job id starts with ``job_prefix`` that were not
        cancelled (never sent): the calls a family of jobs (a qualification smoke and its run)
        has booked."""

        if (
            not isinstance(job_prefix, str)
            or not _IDENTIFIER.fullmatch(job_prefix)
            or stage not in GEMINI_VLM_STAGES
        ):
            raise GeminiVlmLedgerError()
        with self._transaction() as connection:
            self._check_rows(connection)
            row = connection.execute(
                "SELECT COUNT(*) FROM gemini_vlm_reservations "
                "WHERE substr(job_id, 1, ?) = ? AND stage=? AND state != 'cancelled'",
                (len(job_prefix), job_prefix, stage),
            ).fetchone()
        return int(row[0])

    def job_call_ids(self, job_id: str, *, stage: str) -> tuple[str, ...]:
        """Read-only: the id of every call ``stage`` booked under ``job_id``, in any state (the
        retry rows of a call are part of it and are not listed).

        A receipt that names a call must name one of these rows (decision 555, 1A): a call id of
        another job, another stage or no row at all is not evidence of a ledger-counted call."""

        if (
            not isinstance(job_id, str)
            or not _IDENTIFIER.fullmatch(job_id)
            or stage not in GEMINI_VLM_STAGES
        ):
            raise GeminiVlmLedgerError()
        with self._transaction() as connection:
            self._check_rows(connection)
            rows = connection.execute(
                "SELECT call_id FROM gemini_vlm_reservations WHERE job_id=? AND stage=? "
                f"AND call_id NOT IN ({_attempt_rows(connection, retries_only=True)})",
                (job_id, stage),
            ).fetchall()
        return tuple(str(row[0]) for row in rows)

    def pictures_held(
        self, job_id: str, *, stage: str, response_sha256: str, image_transfers_sha256: str
    ) -> bool:
        """Read-only: whether a succeeded row of ``stage`` under ``job_id`` holds this reply and
        these pictures. A row settled before the picture digest existed never does."""

        if (
            not isinstance(job_id, str)
            or not _IDENTIFIER.fullmatch(job_id)
            or stage not in GEMINI_VLM_STAGES
        ):
            raise GeminiVlmLedgerError()
        with self._transaction() as connection:
            self._check_rows(connection)
            rows = connection.execute(
                "SELECT receipt_json FROM gemini_vlm_reservations "
                "WHERE job_id=? AND stage=? AND state='succeeded'",
                (job_id, stage),
            ).fetchall()
        for (receipt_json,) in rows:
            try:
                record = loads_bounded(str(receipt_json), max_depth=MAX_STORED_JSON_DEPTH)
            except ValueError:
                continue
            if (
                isinstance(record, dict)
                and record.get("response_sha256") == response_sha256
                and record.get("image_transfers_sha256") == image_transfers_sha256
            ):
                return True
        return False

    def dispatch(
        self, reservation: GeminiVlmReservation, is_active: Callable[[], bool] | None = None
    ) -> None:
        """Mark the attempt as sent. ``is_active`` is asked under the lock, after any wait for it.

        Only the creator of the row holds its token, so only the creator can mark it. The mark dates
        the row, so the rolling counts hold the send for a whole window after it. What the
        reservation was admitted on is proven again here: the period of every hold
        (``_require_open_period``) and, for a retry, its grant (``_require_grant``).
        """

        if not reservation.created:
            raise GeminiVlmLedgerError()
        with self._transaction() as connection:
            if is_active is not None and not is_active():
                raise GeminiVlmDispatchExpiredError()
            held = connection.execute(
                "SELECT reserved_at FROM gemini_vlm_reservations WHERE call_id=? "
                "AND request_sha256=? AND stage=? AND commit_token=? AND state='reserved'",
                (
                    reservation.call_id,
                    reservation.request_sha256,
                    reservation.stage,
                    reservation.commit_token,
                ),
            ).fetchone()
            if held is None:
                # A second use of one token: neither user can prove that its request never left.
                self._marks.discard(reservation.commit_token)
                raise GeminiVlmLedgerError()
            if reservation.follows is not None:
                self._require_grant(connection, reservation)
            now = self._spend_time(connection)
            # A refusal below rolls this back.
            connection.execute(
                "UPDATE gemini_vlm_reservations SET state='dispatch_started', reserved_at=? "
                "WHERE call_id=?",
                (now, reservation.call_id),
            )
            self._require_open_period(
                connection, float(held[0]), now, retry=reservation.follows is not None
            )
            if is_active is not None and not is_active():
                raise GeminiVlmDispatchExpiredError()
            self._marks.add(reservation.commit_token)

    def hand_off(self, reservation: GeminiVlmReservation) -> None:
        """Let a marked attempt go to the transport: the caller's last ledger step before it.

        The mark and the send are not one moment, so another handle may replace the grant between
        them. A new grant takes the same write lock: it is either seen here and refuses the send, or
        it comes after this check, when the send is final. A refusal changes nothing; the row stays
        marked and its owner can release it (``settle`` with ``unsent_after_mark``).
        """

        with self._transaction() as connection:
            marked = connection.execute(
                "SELECT 1 FROM gemini_vlm_reservations WHERE call_id=? AND commit_token=? "
                "AND state='dispatch_started'",
                (reservation.call_id, reservation.commit_token),
            ).fetchone()
            if marked is None or reservation.commit_token not in self._marks:
                raise GeminiVlmLedgerError()
            self._require_grant(connection, reservation)

    def _require_grant(
        self, connection: SqliteConnection, reservation: GeminiVlmReservation
    ) -> None:
        """Refuse an attempt unless the window (id, limit, witness), the job list and the limit
        table are the ones it was reserved under and, for a retry, the attempt before it is recorded
        as rejected."""

        used, ceiling = self._windows.preview(connection, self._admission, self._instance_id)
        if reservation.follows is not None:
            before = connection.execute(
                "SELECT state FROM gemini_vlm_reservations WHERE call_id=?", (reservation.follows,)
            ).fetchone()
            if before is None or before[0] != "api_error":
                raise GeminiVlmLedgerError()
        if (
            not admits(used, ceiling)
            or self._regranted_since(connection, reservation.grant)
            or not self._manifest_is_current()
        ):
            raise GeminiVlmLedgerError()

    def _require_open_period(
        self, connection: SqliteConnection, held_at: float, now: float, *, retry: bool
    ) -> None:
        """Refuse a send dated ``now`` whose hold of ``held_at`` no longer counts in its periods.

        A hold older than the rolling day is in no day, stage or error count any more. A retry
        waited, so a hold of a past month or a past paced day ends it: it was never weighed against
        the current credit. A first attempt leaves at once; if the day changed in between, its cost
        is weighed in the new one.
        """

        usd = self._settings.usd
        try:
            zone = resolve_time_zone(usd.time_zone)
        except GeminiVlmError:
            raise GeminiVlmLedgerError() from None
        then, today = (datetime.fromtimestamp(at, zone).date() for at in (held_at, now))
        new_month = (then.year, then.month) != (today.year, today.month)
        new_paced_day = usd.pacing == "even_daily" and then != today
        if held_at <= now - self._settings.day_window_seconds or (
            retry and (new_month or new_paced_day)
        ):
            raise GeminiVlmPeriodEndedError()
        if retry or then != today:
            spends = self._usd_spends(connection)
            if usd_budget.evaluate_usd(usd, zone, now, spends, Fraction(0)).refusal is not None:
                raise GeminiVlmPeriodEndedError()

    def _record_grant(self, connection: SqliteConnection, now: float) -> int:
        """Record this ledger's job list and limit table as the grant in force; its record number.

        The window store leaves a record only when the limit changes, so another job list or limit
        table under the same limit would be invisible to a call that waits for its retry. A window
        that is not open yet (0), or is open under another id, is left as it is.
        """

        arm = self._admission
        decision = arm.authorizing_decision
        latest = (
            "SELECT seq, profile_limits_sha256, manifest_sha256 FROM gemini_vlm_window_limits "
            "WHERE authorizing_decision=? ORDER BY seq DESC LIMIT 1"
        )
        window = connection.execute(
            "SELECT arm_id, ceiling FROM gemini_vlm_windows WHERE authorizing_decision=?",
            (decision,),
        ).fetchone()
        last = connection.execute(latest, (decision,)).fetchone()
        if (
            window is not None
            and window[0] == arm.arm_id
            and (last is None or tuple(last[1:]) != (arm.limits_sha256, arm.manifest_sha256))
        ):
            self._windows.append_limit(
                connection,
                arm,
                event="granted",
                previous=self._windows.current_limit(connection, decision, window[1]),
                used=self._windows.used(connection, decision),
                now=now,
            )
            last = connection.execute(latest, (decision,)).fetchone()
        return 0 if last is None else int(last[0])

    def _regranted_since(self, connection: SqliteConnection, record: int) -> bool:
        """Whether another job list or limit table came into force after ``record``, even if this
        ledger's own was recorded again since."""

        arm = self._admission
        return (
            connection.execute(
                "SELECT 1 FROM gemini_vlm_window_limits WHERE authorizing_decision=? AND seq > ? "
                "AND (profile_limits_sha256 != ? OR manifest_sha256 != ?) LIMIT 1",
                (arm.authorizing_decision, record, arm.limits_sha256, arm.manifest_sha256),
            ).fetchone()
            is not None
        )

    def _manifest_is_current(self) -> bool:
        """Whether the pinned job list still reads as the one this ledger admits jobs from."""

        if self._reload_manifest is None:
            return True
        try:
            return self._reload_manifest() == self._manifest
        except (ValueError, OSError):
            return False

    def settle(
        self,
        reservation: GeminiVlmReservation,
        state: GeminiVlmCallState,
        receipt: dict[str, object] | None = None,
        *,
        unsent_after_mark: bool = False,
    ) -> None:
        """Record how the creator's attempt ended. ``cancelled`` releases a row that was never sent;
        after the mark that takes ``unsent_after_mark`` and the mark this object made itself."""

        if state not in _TERMINAL_STATES or not reservation.created:
            raise GeminiVlmLedgerError()
        record = receipt or {}
        if set(record).difference(_RECEIPT_KEYS) or any(
            not (value is None or type(value) in {int, str, bool}) for value in record.values()
        ):
            raise GeminiVlmLedgerError()
        if any(field in record and not _count(record[field]) for field in _USAGE_FIELDS):
            raise GeminiVlmLedgerError()
        raw = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
        now = self._now()
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT state, receipt_json FROM gemini_vlm_reservations WHERE call_id=? "
                "AND request_sha256=? AND stage=? AND commit_token=?",
                (
                    reservation.call_id,
                    reservation.request_sha256,
                    reservation.stage,
                    reservation.commit_token,
                ),
            ).fetchone()
            if row is None:
                raise GeminiVlmLedgerError()
            if row[0] in _TERMINAL_STATES:
                if row[0] != state or row[1] != raw:
                    raise GeminiVlmLedgerError()
                return
            release_mark = unsent_after_mark and reservation.commit_token in self._marks
            if (
                row[0] not in {"reserved", "dispatch_started"}
                or (row[0] == "dispatch_started" and state == "cancelled" and not release_mark)
                or (state == "no_response" and row[0] != "dispatch_started")
            ):
                raise GeminiVlmLedgerError()
            connection.execute(
                "UPDATE gemini_vlm_reservations SET state=?, receipt_json=?, settled_at=? "
                "WHERE call_id=?",
                (state, raw, now, reservation.call_id),
            )
        self._marks.discard(reservation.commit_token)


def _count(value: object) -> bool:
    """A token count: a plain non-negative integer (a bool is not one)."""

    return type(value) is int and value >= 0


def _usage_of(receipt_json: object) -> GeminiUsage | None:
    """The usage a settled receipt recorded, or ``None`` when it holds none (worst case)."""

    try:
        record = loads_bounded(str(receipt_json), max_depth=MAX_STORED_JSON_DEPTH)
    except ValueError:
        return None
    if not isinstance(record, dict):
        return None
    usage = GeminiUsage(*(record.get(field) for field in _USAGE_FIELDS))
    return usage if usage.settled() is not None else None


__all__ = [
    "GeminiBatchCapacity",
    "GeminiVlmBudgetExhaustedError",
    "GeminiVlmCallLedger",
    "GeminiVlmCallState",
    "GeminiVlmLedgerError",
    "GeminiVlmPeriodEndedError",
    "GeminiVlmReservation",
    "GeminiVlmUnregisteredJobError",
    "GeminiVlmUsdExhaustedError",
    "GeminiVlmWindowExhaustedError",
    "GeminiVlmWindowStatus",
    "GeminiWindowAdmission",
]
