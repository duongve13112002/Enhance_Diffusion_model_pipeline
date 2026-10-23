"""Durable single-attempt Claude budgets; in-flight/ambiguous calls consume spend.

One ledger holds two budgets, told apart by ``purpose``: the lifetime evaluation budget
(decision 189) and the escalation budget (decision 236: per job and per rolling 24 h).
Both purposes share one monthly USD credit (decisions 297c, 301b): every reservation prices its
worst case inside the same transaction as its call caps. Schema v2 adds the escalation columns
and the failure-rate window tables; every v1 row reads as ``purpose='evaluation'`` and is never
rewritten. An evaluation row written before the USD guard has no admission record and is
priced from its receipt only when the receipt allows (``_legacy_evaluation_cost``).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import tzinfo
from fractions import Fraction
from pathlib import Path
from typing import Literal
from uuid import uuid4

from image_correction import claude_usd_budget as usd_budget
from image_correction.call_limits import admits, limit_label, remaining, valid_limit
from image_correction.claude_settings import (
    CLAUDE_ARM_DECISION,
    CLAUDE_ARM_ID,
    CLAUDE_ARM_ROLES,
    CLAUDE_ESCALATION_CALL_ROLES,
    CLAUDE_ESCALATION_STORAGE_BOUND,
    CLAUDE_ESCALATION_TRIGGERS,
    CLAUDE_ROLES,
    ClaudeCallRole,
    ClaudeEscalationBudget,
    ClaudeEscalationWindow,
    ClaudeLedgerSettings,
    ClaudeUsdBudget,
    escalation_label_admitted,
    normalized_ledger_path,
)
from image_correction.claude_usd_budget import ClaudeUsdCall, UsdRefusal, UsdSpend, UsdStatus
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.paths import ProjectPaths
from image_correction.resources import run_non_abandonable_thread
from image_correction.sqlite_driver import SqliteConnection, SqliteDriver
from image_correction.wait_limits import bounded_wait, milliseconds_to_seconds

ClaudeCallState = Literal[
    "reserved",
    "dispatch_started",
    "succeeded",
    "api_error",
    "ambiguous",
    "cancelled",
    "no_response",
]
ClaudeCallPurpose = Literal["evaluation", "escalation"]
# Protocol-bound states count conservatively across restarts without stealing active leases.
_SPEND_STATES = ("reserved", "dispatch_started", "succeeded", "ambiguous")
_ERROR_HELD_STATES = ("reserved", "dispatch_started", "api_error")
_TERMINAL_STATES = frozenset({"succeeded", "api_error", "ambiguous", "cancelled", "no_response"})
# ``no_response`` (decision 236): dispatched, but no status line arrived; escalation only.
_EVALUATION_STATES = frozenset({*_SPEND_STATES, "api_error", "cancelled"})
_ESCALATION_STATES = frozenset({*_EVALUATION_STATES, "no_response"})
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}\Z")
# Safety bound on the replacement ids one interrupted attempt can accumulate across resumes.
_MAX_RESUME_REPLACEMENTS = 16
# Weighted call counts (decision 321(2)): a row weighs the attempts it was admitted for, a
# row from before the attempts column (or without an admission record) one.
_WEIGHT = "COALESCE(SUM(COALESCE(s.attempts, 1)), 0)"
_WEIGHTED_JOIN = (
    "FROM claude_call_reservations r LEFT JOIN claude_escalation_spend s ON s.call_id = r.call_id "
)
# Artifact-bound size of the arm window witness (one compact object of four fields); a
# larger file is not ours and is refused before it is read.
_MAX_WITNESS_BYTES = 4096
# Protocol-bound ledger schema revision written by this module's own migration.
_SCHEMA_VERSION = "2"
_USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)
_V2_COLUMNS = (
    ("purpose", "TEXT NOT NULL DEFAULT 'evaluation'"),
    ("job_id", "TEXT"),
    ("reserved_at", "REAL"),
    ("settled_at", "REAL"),
)


class ClaudeLedgerError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Claude call ledger refused the operation")


class ClaudeBudgetExhaustedError(ClaudeLedgerError):
    """A spend, role or API-error ceiling cannot admit another dispatch."""


class ClaudeArmWindowExhaustedError(ClaudeBudgetExhaustedError):
    """The primary VLM arm's window has no call left (decision 412); nothing was reserved."""


class ClaudeUsdBudgetExhaustedError(ClaudeBudgetExhaustedError):
    """The monthly USD credit or today's pacing allowance cannot admit the call (decision 297c).

    ``reason`` is a closed label; the amounts stay in the ledger, never in the message.
    """

    def __init__(self, reason: UsdRefusal) -> None:
        super().__init__()
        self.reason: UsdRefusal = reason


@dataclass(frozen=True, slots=True)
class ClaudeArmAdmission:
    """The window a primary-arm call is admitted under (decision 412).

    The window is keyed on ``authorizing_decision``: the ledger holds one window per decision, so
    a new ``arm_id`` never grants calls. ``ceiling`` is the profile's call limit for the window
    (decisions 315, 457): an integer of at least one or ``None`` for no limit; the ledger counts
    every call either way. ``limits_sha256`` (the profile's call-limit table, ``ArmLimits``) and
    ``manifest_sha256`` (the pinned job manifest) are stored with every call and with every
    change to an open window, so a raised or removed limit leaves a trace. ``ledger_path`` is the
    normalized path the profile counts the window in (it must be this ledger's own) and
    ``granted_roles`` the arm roles the profile lets book it; both are bound into
    ``limits_sha256`` through ``ArmLimits``, and the ledger refuses a call of any other role.
    """

    authorizing_decision: str
    arm_id: str
    ceiling: int | None
    limits_sha256: str
    manifest_sha256: str
    ledger_path: str
    granted_roles: tuple[str, ...]

    def __post_init__(self) -> None:
        if (
            not isinstance(self.authorizing_decision, str)
            or not CLAUDE_ARM_DECISION.fullmatch(self.authorizing_decision)
            or not isinstance(self.arm_id, str)
            or not CLAUDE_ARM_ID.fullmatch(self.arm_id)
            or not valid_limit(self.ceiling)
            or not isinstance(self.limits_sha256, str)
            or not _DIGEST.fullmatch(self.limits_sha256)
            or not isinstance(self.manifest_sha256, str)
            or not _DIGEST.fullmatch(self.manifest_sha256)
            or not isinstance(self.ledger_path, str)
            or not self.ledger_path
            or normalized_ledger_path(self.ledger_path) != self.ledger_path
            or not isinstance(self.granted_roles, tuple)
            or not self.granted_roles
            or len(set(self.granted_roles)) != len(self.granted_roles)
            or any(role not in CLAUDE_ARM_ROLES for role in self.granted_roles)
        ):
            raise ClaudeLedgerError()


@dataclass(frozen=True, slots=True)
class ArmWindowStatus:
    """Read-only state of one decision's window: its id, the limit in force and the calls it
    counts (``ceiling`` is ``None`` when the window has no limit)."""

    authorizing_decision: str
    arm_id: str
    ceiling: int | None
    used: int

    @property
    def remaining(self) -> int | None:
        return remaining(self.used, self.ceiling)

    @property
    def limit_label(self) -> str:
        return limit_label(self.ceiling)


@dataclass(frozen=True, slots=True)
class EscalationBatchCapacity:
    """The escalation budget against one planned batch (``escalation_batch_capacity``)."""

    calls: int
    # ``None``: the profile's per-day limit is ``null`` (no limit; the calls are still counted).
    day_calls_left: int | None
    api_error_stop: bool
    usd_worst_case: Fraction
    usd_refusal: UsdRefusal | None

    @property
    def refusal(self) -> str | None:
        """The first closed reason the batch cannot run whole, else ``None``."""

        if self.api_error_stop:
            return "api_error_stop"
        if self.day_calls_left is not None and self.day_calls_left < self.calls:
            return "day_calls_short"
        return self.usd_refusal

    def as_record(self) -> dict[str, object]:
        """Content-free read-out (the USD amount as a decimal string)."""

        return {
            "calls": self.calls,
            "day_calls_left": limit_label(self.day_calls_left)
            if self.day_calls_left is None
            else self.day_calls_left,
            "api_error_stop": self.api_error_stop,
            "usd_worst_case": f"{float(self.usd_worst_case):.6f}",
            "refusal": self.refusal,
        }


@dataclass(frozen=True, slots=True)
class ClaudeReservation:
    call_id: str
    request_sha256: str
    role: ClaudeCallRole
    commit_token: str


class ClaudeCallLedger:
    """SQLite ACID reservations, with one connection per owned operation."""

    def __init__(
        self,
        paths: ProjectPaths,
        settings: ClaudeLedgerSettings,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._paths = paths
        self._clock = clock
        self._settings = ClaudeLedgerSettings.model_validate(settings.model_dump())
        self._sqlite = SqliteDriver(self._settings.sqlite_policy())
        self._path = paths.resolve(settings.path.replace("\\", "/"), approved_directories={"runs"})
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path = paths.resolve(self._path, approved_directories={"runs"})
        self._parent_identity = self._identity(self._path.parent)
        self._file_identity: tuple[int, int] | None = None
        self._instance_id: str | None = None
        with self._transaction() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS claude_ledger_meta (key TEXT PRIMARY KEY, value TEXT "
                "NOT NULL)"
            )
            connection.execute("""CREATE TABLE IF NOT EXISTS claude_call_reservations (
                call_id TEXT PRIMARY KEY, request_sha256 TEXT NOT NULL, role TEXT NOT NULL,
                commit_token TEXT NOT NULL UNIQUE, state TEXT NOT NULL,
                receipt_json TEXT NOT NULL DEFAULT '{}')""")
            row = connection.execute(
                "SELECT value FROM claude_ledger_meta WHERE key='instance_id'"
            ).fetchone()
            if row is None:
                self._instance_id = uuid4().hex
                connection.execute(
                    "INSERT INTO claude_ledger_meta VALUES ('instance_id', ?)", (self._instance_id,)
                )
                connection.execute(
                    "INSERT INTO claude_ledger_meta VALUES ('budget_sha256', ?)",
                    (self._budget_hash(),),
                )
            else:
                self._instance_id = str(row[0])
                row = connection.execute(
                    "SELECT value FROM claude_ledger_meta WHERE key='budget_sha256'"
                ).fetchone()
                if row is None or row[0] != self._budget_hash():
                    raise ClaudeLedgerError()
            self._pin_ledger_path(connection)
            self._migrate(connection)
            # Additive, idempotent, no schema-version change: call ids of in-flight calls a
            # resumed generation job is not charged for (decision 246 (b)).
            connection.execute("""CREATE TABLE IF NOT EXISTS claude_escalation_resumed (
                call_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, exempted_at REAL NOT NULL)""")
            # Additive, idempotent, no schema-version change: the worst-case bound each call
            # (either purpose) was admitted under, so an un-settled call is priced from the
            # ledger alone (decisions 297c, 301b). The name predates evaluation pricing.
            # Additive, idempotent (decision 412): one window per authorizing decision, and the
            # calls charged to it. A call is one reservation whatever its SDK attempts.
            connection.execute("""CREATE TABLE IF NOT EXISTS claude_arm_windows (
                authorizing_decision TEXT PRIMARY KEY, arm_id TEXT NOT NULL UNIQUE,
                ceiling INTEGER NOT NULL, opened_at REAL NOT NULL)""")
            connection.execute("""CREATE TABLE IF NOT EXISTS claude_arm_calls (
                call_id TEXT PRIMARY KEY, authorizing_decision TEXT NOT NULL)""")
            # Additive, idempotent (decisions 315, 457): the window limit is a profile value, so
            # the window row keeps only the value it was opened with and every later change is
            # appended here (``limit_calls`` NULL = no limit); the used count never resets.
            connection.execute("""CREATE TABLE IF NOT EXISTS claude_arm_window_limits (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, authorizing_decision TEXT NOT NULL,
                event TEXT NOT NULL, limit_calls INTEGER, previous_calls INTEGER,
                used_calls INTEGER NOT NULL, changed_at REAL NOT NULL,
                profile_limits_sha256 TEXT NOT NULL, manifest_sha256 TEXT NOT NULL)""")
            # Additive, idempotent: the limits in force when each call was admitted, as decimal
            # text or ``unlimited``; a column is NULL where the limit does not apply to the call.
            connection.execute("""CREATE TABLE IF NOT EXISTS claude_call_limits (
                call_id TEXT PRIMARY KEY, window_limit TEXT, job_limit TEXT, day_limit TEXT,
                role_limit TEXT, total_limit TEXT, usd_credit TEXT NOT NULL,
                limits_sha256 TEXT, manifest_sha256 TEXT)""")
            connection.execute("""CREATE TABLE IF NOT EXISTS claude_escalation_spend (
                call_id TEXT PRIMARY KEY, model_id TEXT NOT NULL, input_tokens_upper INTEGER
                NOT NULL, max_output_tokens INTEGER NOT NULL, us_inference INTEGER NOT NULL)""")
            # Additive, idempotent: the attempts each call was admitted for (decision 321(2));
            # a row written before it was one attempt.
            spend_columns = {
                str(item[1])
                for item in connection.execute("PRAGMA table_info(claude_escalation_spend)")
            }
            if "attempts" not in spend_columns:
                connection.execute(
                    "ALTER TABLE claude_escalation_spend "
                    "ADD COLUMN attempts INTEGER NOT NULL DEFAULT 1"
                )
        self._file_identity = self._identity(self._path)

    def _pin_ledger_path(self, connection: SqliteConnection) -> None:
        """Bind the ledger to the profile path it was created for, beside the budget hash.

        The lifetime budget hash excludes ``path`` (a ledger written before the pin keeps opening),
        so the path is stored on its own: a ledger file opened under another profile path is
        refused, and a ledger written before the pin adopts the path it is first opened with. A
        second ledger file still starts a fresh lifetime and day count; that is per-ledger by
        design (the arm window has its own cross-file guard, ``_refuse_foreign_witness``).
        """

        pinned = normalized_ledger_path(self._settings.path)
        row = connection.execute(
            "SELECT value FROM claude_ledger_meta WHERE key='ledger_path'"
        ).fetchone()
        if row is None:
            connection.execute(
                "INSERT INTO claude_ledger_meta VALUES ('ledger_path', ?)", (pinned,)
            )
        elif row[0] != pinned:
            raise ClaudeLedgerError()

    @staticmethod
    def _migrate(connection: SqliteConnection) -> None:
        """Bring a v1 ledger to v2 inside the caller's IMMEDIATE transaction.

        Additive only: new nullable or defaulted columns and new tables. A newer or
        unknown schema revision refuses the ledger instead of guessing its meaning.
        """

        row = connection.execute(
            "SELECT value FROM claude_ledger_meta WHERE key='schema_version'"
        ).fetchone()
        if row is not None:
            if row[0] != _SCHEMA_VERSION:
                raise ClaudeLedgerError()
            return
        present = {
            str(item[1])
            for item in connection.execute("PRAGMA table_info(claude_call_reservations)")
        }
        for name, declaration in _V2_COLUMNS:
            if name not in present:
                connection.execute(
                    f"ALTER TABLE claude_call_reservations ADD COLUMN {name} {declaration}"
                )
        connection.execute("""CREATE TABLE IF NOT EXISTS claude_escalation_outcomes (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL, role TEXT NOT NULL,
            failed INTEGER NOT NULL, recorded_at REAL NOT NULL)""")
        connection.execute("""CREATE TABLE IF NOT EXISTS claude_escalation_cooldowns (
            cooldown_id INTEGER PRIMARY KEY AUTOINCREMENT, started_at REAL NOT NULL,
            outcome_floor_seq INTEGER NOT NULL, window_jobs INTEGER NOT NULL,
            failed_jobs INTEGER NOT NULL, cooldown_jobs INTEGER NOT NULL)""")
        connection.execute("""CREATE TABLE IF NOT EXISTS claude_escalation_routes (
            job_id TEXT PRIMARY KEY, cooldown_id INTEGER NOT NULL, routed_at REAL NOT NULL)""")
        connection.execute(
            "INSERT INTO claude_ledger_meta VALUES ('schema_version', ?)", (_SCHEMA_VERSION,)
        )

    def _now(self) -> float:
        now = self._clock()
        if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
            raise ClaudeLedgerError()
        return float(now)

    @staticmethod
    def _check_rows(connection: SqliteConnection) -> list[tuple[str, str, str, str | None]]:
        """Return every reservation, refusing any row outside the known vocabulary."""

        rows = connection.execute(
            "SELECT role, state, purpose, job_id FROM claude_call_reservations"
        ).fetchall()
        for role, state, purpose, job_id in rows:
            if purpose == "evaluation":
                valid = state in _EVALUATION_STATES and role in CLAUDE_ROLES
            elif purpose == "escalation":
                valid = (
                    state in _ESCALATION_STATES
                    and role in CLAUDE_ESCALATION_CALL_ROLES
                    and isinstance(job_id, str)
                    and _IDENTIFIER.fullmatch(job_id) is not None
                )
            else:
                valid = False
            if not valid:
                raise ClaudeLedgerError()
        # Decision 412: a primary-arm reservation (either arm role) and its window row exist
        # together.
        arm_roles = ",".join("?" for _ in CLAUDE_ARM_ROLES)
        mismatched = connection.execute(
            f"SELECT 1 FROM claude_call_reservations r WHERE r.role IN ({arm_roles}) "
            "AND r.call_id NOT IN (SELECT call_id FROM claude_arm_calls) UNION ALL "
            "SELECT 1 FROM claude_arm_calls c WHERE c.call_id NOT IN "
            f"(SELECT call_id FROM claude_call_reservations WHERE role IN ({arm_roles})) LIMIT 1",
            (*CLAUDE_ARM_ROLES, *CLAUDE_ARM_ROLES),
        ).fetchone()
        if mismatched is not None:
            raise ClaudeLedgerError()
        return [(str(a), str(b), str(c), None if d is None else str(d)) for a, b, c, d in rows]

    def __repr__(self) -> str:
        return "ClaudeCallLedger(path=<project-local>, credentials=<none>)"

    @staticmethod
    def _identity(path: Path) -> tuple[int, int]:
        info = path.stat()
        return info.st_dev, info.st_ino

    def _budget_hash(self) -> str:
        # Connection policy is operational, not a budget reset authority. Preserve
        # the pre-driver-selection hash so changing drivers cannot reset history. The rolling
        # window length was a source constant before it was configurable, so it stays out too.
        value = self._settings.model_dump(
            exclude={
                "path",
                "escalation_window_seconds",
                "busy_timeout_ms",
                "sqlite_driver",
                "sqlite_minimum_version",
                "sqlite_accepted_risk",
            }
        )
        return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()

    @contextmanager
    def _transaction(self) -> Iterator[SqliteConnection]:
        try:
            resolved = self._paths.resolve(self._path, approved_directories={"runs"})
            if resolved != self._path or self._identity(self._path.parent) != self._parent_identity:
                raise ClaudeLedgerError()
            if (
                self._file_identity is not None
                and self._identity(self._path) != self._file_identity
            ):
                raise ClaudeLedgerError()
            with closing(
                self._sqlite.connect(
                    self._path,
                    timeout=bounded_wait(milliseconds_to_seconds(self._settings.busy_timeout_ms)),
                    isolation_level=None,
                )
            ) as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    if self._instance_id is not None:
                        row = connection.execute(
                            "SELECT value FROM claude_ledger_meta WHERE key='instance_id'"
                        ).fetchone()
                        if row is None or row[0] != self._instance_id:
                            raise ClaudeLedgerError()
                    yield connection
                    connection.commit()
                except BaseException:
                    connection.rollback()
                    raise
        except (OSError, self._sqlite.Error):
            raise ClaudeLedgerError() from None

    def reserve(
        self,
        call_id: str,
        request_sha256: str,
        role: ClaudeCallRole,
        usd: ClaudeUsdBudget,
        usd_call: ClaudeUsdCall,
    ) -> ClaudeReservation:
        """Reserve one evaluation call against the lifetime budget (decision 189) and the
        monthly USD credit (decision 301b); there is no unpriced reservation."""

        if (
            not _IDENTIFIER.fullmatch(call_id)
            or not _DIGEST.fullmatch(request_sha256)
            or role not in CLAUDE_ROLES
            or not isinstance(usd, ClaudeUsdBudget)
            or not isinstance(usd_call, ClaudeUsdCall)
        ):
            raise ClaudeLedgerError()
        now = self._now()
        zone, worst_case = self._usd_bound(usd, usd_call)
        with self._transaction() as connection:
            existing = connection.execute(
                "SELECT 1 FROM claude_call_reservations WHERE call_id=?", (call_id,)
            ).fetchone()
            if existing is not None:
                # No duplicate caller can reacquire an existing transport authorization.
                raise ClaudeLedgerError()
            self._check_rows(connection)
            # Decision 321(2): each row weighs the attempts it was admitted for.
            rows = connection.execute(
                "SELECT r.role, r.state, COALESCE(s.attempts, 1) "
                + _WEIGHTED_JOIN
                + "WHERE r.purpose='evaluation'"
            ).fetchall()
            weight = usd_call.attempts
            spent = sum(int(n) for _, state, n in rows if state in _SPEND_STATES)
            errors_held = sum(state in _ERROR_HELD_STATES for _, state, _ in rows)
            role_spent = sum(
                int(n)
                for stored_role, state, n in rows
                if state in _SPEND_STATES and stored_role == role
            )
            total_limit = self._settings.max_successful_calls
            role_limit = getattr(self._settings.role_limits, role)
            if (
                not admits(spent + weight, total_limit)
                or errors_held >= self._settings.max_api_errors
                or not admits(role_spent + weight, role_limit)
            ):
                raise ClaudeBudgetExhaustedError()
            status = self._admit_usd(connection, usd, zone, now, worst_case)
            reservation = ClaudeReservation(call_id, request_sha256, role, uuid4().hex)
            connection.execute(
                "INSERT INTO claude_call_reservations (call_id, request_sha256, role, "
                "commit_token, state, reserved_at) VALUES (?, ?, ?, ?, 'reserved', ?)",
                (call_id, request_sha256, role, reservation.commit_token, now),
            )
            self._record_admission(connection, call_id, usd_call)
            self._record_limits(
                connection,
                call_id,
                usd_credit=status.credit_label,
                total=limit_label(total_limit),
                role=limit_label(role_limit),
            )
            return reservation

    def reserve_escalation(
        self,
        call_id: str,
        request_sha256: str,
        role: ClaudeCallRole,
        job_id: str,
        budget: ClaudeEscalationBudget,
        usd_call: ClaudeUsdCall,
        role_cap: int | None = None,
        arm: ClaudeArmAdmission | None = None,
    ) -> ClaudeReservation:
        """Reserve one escalation call against the call caps and the monthly USD guard.

        A primary-arm call (decision 412) also needs its ``arm`` window: it is checked first, in
        the same transaction as the insert, and counts calls (one reservation each, whatever its
        SDK attempts) of every state but ``cancelled``; the day, job and USD caps still weigh it.

        In-flight and ambiguous rows count toward both caps and in-flight rows toward
        the API-error stop, so concurrent processes serialized by ``BEGIN IMMEDIATE``
        can never jointly exceed a cap. ``no_response`` rows count toward none of the call
        caps. The monthly USD credit and the day's pacing allowance (decision 297c) are
        checked in the same transaction, from the same rows, before the insert.
        ``role_cap`` also caps this job's calls of ``role`` (the count route's
        ``count_verification.claude.max_calls_per_job``, decision 318(1)).
        """

        if (
            not _IDENTIFIER.fullmatch(call_id)
            or not _DIGEST.fullmatch(request_sha256)
            or role not in CLAUDE_ESCALATION_CALL_ROLES
            or not isinstance(job_id, str)
            or not _IDENTIFIER.fullmatch(job_id)
            or not isinstance(budget, ClaudeEscalationBudget)
            or not isinstance(usd_call, ClaudeUsdCall)
            or not valid_limit(role_cap)
            or (role in CLAUDE_ARM_ROLES) != (arm is not None)
            or not (arm is None or isinstance(arm, ClaudeArmAdmission))
            # The window's profile must grant this role (``primary_vlm_arm.granted_roles``), and
            # it must count the window in this ledger's file.
            or (
                arm is not None
                and (
                    role not in arm.granted_roles
                    or arm.ledger_path != normalized_ledger_path(self._settings.path)
                )
            )
        ):
            raise ClaudeLedgerError()
        now = self._now()
        since = now - self._settings.escalation_window_seconds
        zone, worst_case = self._usd_bound(budget.usd, usd_call)
        with self._transaction() as connection:
            existing = connection.execute(
                "SELECT 1 FROM claude_call_reservations WHERE call_id=?", (call_id,)
            ).fetchone()
            if existing is not None:
                raise ClaudeLedgerError()
            self._check_rows(connection)
            window_limit: int | None = None
            if arm is not None:
                window_limit = self._admit_arm(connection, arm, now)
            spend = ",".join("?" for _ in _SPEND_STATES)
            held = ",".join("?" for _ in _ERROR_HELD_STATES)
            # A call a crash left in flight and a resumed job then exempted is not charged to
            # the per-job cap; the rolling-day count below still holds it (decision 246 (b)).
            # Decision 321(2): every call cap counts admitted attempts, not rows.
            job_spent = connection.execute(
                f"SELECT {_WEIGHT} " + _WEIGHTED_JOIN + "WHERE r.purpose='escalation' "
                f"AND r.job_id=? AND r.state IN ({spend}) "
                "AND r.call_id NOT IN (SELECT call_id FROM claude_escalation_resumed)",
                (job_id, *_SPEND_STATES),
            ).fetchone()[0]
            day_spent = self._day_spent(connection, since, spend)
            errors_held = connection.execute(
                "SELECT COUNT(*) FROM claude_call_reservations WHERE purpose='escalation' "
                f"AND (reserved_at IS NULL OR reserved_at > ?) AND state IN ({held})",
                (since, *_ERROR_HELD_STATES),
            ).fetchone()[0]
            role_spent = (
                0 if role_cap is None else self._job_role_spent(connection, job_id, role, spend)
            )
            weight = usd_call.attempts
            if (
                not admits(job_spent + weight, budget.max_calls_per_job)
                or not admits(day_spent + weight, budget.max_calls_per_day)
                # Decision 296a: this host's own rolling-day rows can never exceed the key's cap.
                # Other hosts' rows are not visible to this ledger, so their share of the key is
                # kept inside it by the profiles' planning, not here.
                or not admits(day_spent + weight, budget.max_calls_per_key_per_day)
                or errors_held >= budget.max_api_errors
                or not admits(role_spent + weight, role_cap)
            ):
                raise ClaudeBudgetExhaustedError()
            status = self._admit_usd(connection, budget.usd, zone, now, worst_case)
            reservation = ClaudeReservation(call_id, request_sha256, role, uuid4().hex)
            connection.execute(
                "INSERT INTO claude_call_reservations (call_id, request_sha256, role, "
                "commit_token, state, purpose, job_id, reserved_at) "
                "VALUES (?, ?, ?, ?, 'reserved', 'escalation', ?, ?)",
                (call_id, request_sha256, role, reservation.commit_token, job_id, now),
            )
            self._record_admission(connection, call_id, usd_call)
            self._record_limits(
                connection,
                call_id,
                usd_credit=status.credit_label,
                window=None if arm is None else limit_label(window_limit),
                job=limit_label(budget.max_calls_per_job),
                day=limit_label(budget.max_calls_per_day),
                role=limit_label(role_cap),
                limits_sha256=None if arm is None else arm.limits_sha256,
                manifest_sha256=None if arm is None else arm.manifest_sha256,
            )
            if arm is not None:
                connection.execute(
                    "INSERT INTO claude_arm_calls (call_id, authorizing_decision) VALUES (?, ?)",
                    (call_id, arm.authorizing_decision),
                )
                # Inside the transaction, so every read and write of the witness is serialized by
                # the same lock. A write that fails rolls the reservation back; a commit that
                # fails after it leaves the witness one admission ahead, which refuses the next
                # call (fail closed) instead of ever lagging behind.
                self._write_arm_witness(
                    arm, self._arm_admitted(connection, arm.authorizing_decision)
                )
            return reservation

    @staticmethod
    def _arm_used(connection: SqliteConnection, authorizing_decision: str) -> int:
        """Calls charged to the decision's window; no time clause, so a clock step is harmless."""

        return int(
            connection.execute(
                "SELECT COUNT(*) FROM claude_arm_calls c JOIN claude_call_reservations r "
                "ON r.call_id = c.call_id WHERE c.authorizing_decision=? "
                "AND r.state != 'cancelled'",
                (authorizing_decision,),
            ).fetchone()[0]
        )

    def _arm_witness_path(self, authorizing_decision: str) -> Path:
        return self._path.with_name(f"{self._path.name}.arm-{authorizing_decision}.witness")

    def _check_arm_witness(
        self, connection: SqliteConnection, arm: ClaudeArmAdmission, admitted: int
    ) -> None:
        """Refuse a ledger that is behind the witness file written after each admission.

        The witness lives beside the ledger and records the window's id, this ledger's identity
        and the admissions made. A deleted or replaced ledger (new identity, no window) or an
        older copy restored over it (fewer admissions) is then refused instead of opening a fresh
        window. A witness that is absent is accepted (the ledger is the authority); deleting
        the ledger and its witness together is not detectable here. Deleting only the witness
        reopens the window too: a second ledger file beside it then finds no witness for
        ``_refuse_foreign_witness`` to see, and for the four legacy decisions (schema v1
        manifests, which bind no ledger file) nothing else stops it. A new window is bound to its
        ledger file by the schema v2 manifest. The second ledger's own rows cannot show the first
        window, so no in-ledger check closes this; it is an accepted residual (decisions 457, 461).
        """

        witness = self._arm_witness_path(arm.authorizing_decision)
        try:
            if not witness.exists():
                return
            if witness.stat().st_size > _MAX_WITNESS_BYTES:
                raise ClaudeLedgerError()
            raw = witness.read_text(encoding="utf-8")
        except OSError:
            raise ClaudeLedgerError() from None
        try:
            record = loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)
        except ValueError:
            raise ClaudeLedgerError() from None
        if (
            not isinstance(record, dict)
            or set(record) != {"authorizing_decision", "arm_id", "ledger_instance_id", "admitted"}
            or record["authorizing_decision"] != arm.authorizing_decision
            or record["arm_id"] != arm.arm_id
            or record["ledger_instance_id"] != self._instance_id
            or type(record["admitted"]) is not int
            or admitted < record["admitted"]
        ):
            raise ClaudeLedgerError()

    def _refuse_foreign_witness(self, authorizing_decision: str) -> None:
        """Refuse to open the decision's window when another ledger file already counted it.

        A window is counted in one ledger file. A witness for the same decision beside a different
        ledger name means a window was opened there, so this file would start a second, empty one
        and let the limit be spent twice. Only the ledger's own directory is searched, and only
        while the witness exists; a ledger in another directory, or beside a deleted witness, is
        caught by the path the manifest (schema v2) binds, not here.
        """

        own = self._arm_witness_path(authorizing_decision)
        try:
            for other in self._path.parent.glob(f"*.arm-{authorizing_decision}.witness"):
                if other.name != own.name and not (own.exists() and os.path.samefile(other, own)):
                    raise ClaudeLedgerError()
        except OSError:
            raise ClaudeLedgerError() from None

    def _write_arm_witness(self, arm: ClaudeArmAdmission, admitted: int) -> None:
        """Record the admissions made so far (called inside the reservation's transaction)."""

        witness = self._arm_witness_path(arm.authorizing_decision)
        scratch = witness.with_name(witness.name + ".tmp")
        record = {
            "authorizing_decision": arm.authorizing_decision,
            "arm_id": arm.arm_id,
            "ledger_instance_id": self._instance_id,
            "admitted": admitted,
        }
        try:
            scratch.write_text(json.dumps(record, sort_keys=True), encoding="utf-8", newline="\n")
            os.replace(scratch, witness)
        except OSError:
            raise ClaudeLedgerError() from None

    @staticmethod
    def _arm_admitted(connection: SqliteConnection, authorizing_decision: str) -> int:
        """Every admission ever made under the decision, whatever its state."""

        return int(
            connection.execute(
                "SELECT COUNT(*) FROM claude_arm_calls WHERE authorizing_decision=?",
                (authorizing_decision,),
            ).fetchone()[0]
        )

    @staticmethod
    def _arm_current_limit(
        connection: SqliteConnection, authorizing_decision: str, opening_ceiling: int
    ) -> int | None:
        """The window's limit in force: the latest history row, else the opening ceiling.

        A window opened before limits were profile values has no history row; its ``ceiling``
        column is the limit it was opened with. ``None`` is no limit.
        """

        row = connection.execute(
            "SELECT limit_calls FROM claude_arm_window_limits WHERE authorizing_decision=? "
            "ORDER BY seq DESC LIMIT 1",
            (authorizing_decision,),
        ).fetchone()
        stored = opening_ceiling if row is None else row[0]
        if not valid_limit(stored):
            raise ClaudeLedgerError()
        return None if stored is None else int(stored)

    @staticmethod
    def _append_window_limit(
        connection: SqliteConnection,
        arm: ClaudeArmAdmission,
        *,
        event: str,
        previous: int | None,
        used: int,
        now: float,
    ) -> None:
        connection.execute(
            "INSERT INTO claude_arm_window_limits (authorizing_decision, event, limit_calls, "
            "previous_calls, used_calls, changed_at, profile_limits_sha256, manifest_sha256) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                arm.authorizing_decision,
                event,
                arm.ceiling,
                previous,
                used,
                now,
                arm.limits_sha256,
                arm.manifest_sha256,
            ),
        )

    def _admit_arm(
        self, connection: SqliteConnection, arm: ClaudeArmAdmission, now: float
    ) -> int | None:
        """Open the decision's window on first use, bind it, and refuse when it is spent.

        The window's call limit is the profile's (decisions 315, 457). A different value for an
        open window keeps the window id and its count and is appended to the limit history with
        the profile's limit-table digest and the pinned manifest digest. Returns the limit in
        force (``None`` for no limit); the calls are counted whatever it is.
        """

        self._check_arm_witness(
            connection, arm, self._arm_admitted(connection, arm.authorizing_decision)
        )
        row = connection.execute(
            "SELECT arm_id, ceiling FROM claude_arm_windows WHERE authorizing_decision=?",
            (arm.authorizing_decision,),
        ).fetchone()
        if row is None:
            if connection.execute(
                "SELECT 1 FROM claude_arm_windows WHERE arm_id=?", (arm.arm_id,)
            ).fetchone():
                raise ClaudeLedgerError()
            self._refuse_foreign_witness(arm.authorizing_decision)
            # The legacy column is NOT NULL, so "no limit" opens at the storage bound; the
            # history row below holds the real value (NULL).
            opening = CLAUDE_ESCALATION_STORAGE_BOUND if arm.ceiling is None else arm.ceiling
            connection.execute(
                "INSERT INTO claude_arm_windows (authorizing_decision, arm_id, ceiling, opened_at) "
                "VALUES (?, ?, ?, ?)",
                (arm.authorizing_decision, arm.arm_id, opening, now),
            )
            self._append_window_limit(
                connection, arm, event="opened", previous=None, used=0, now=now
            )
            current = arm.ceiling
        elif row[0] != arm.arm_id:
            # A second window under one decision grants nothing.
            raise ClaudeLedgerError()
        else:
            current = self._arm_current_limit(connection, arm.authorizing_decision, int(row[1]))
            if current != arm.ceiling:
                self._append_window_limit(
                    connection,
                    arm,
                    event="changed",
                    previous=current,
                    used=self._arm_used(connection, arm.authorizing_decision),
                    now=now,
                )
                current = arm.ceiling
        if not admits(self._arm_used(connection, arm.authorizing_decision) + 1, current):
            raise ClaudeArmWindowExhaustedError()
        return current

    def arm_window_status(self, authorizing_decision: str) -> ArmWindowStatus | None:
        """Read-only: the decision's window and the calls it counts, ``None`` before first use."""

        if not isinstance(authorizing_decision, str) or not CLAUDE_ARM_DECISION.fullmatch(
            authorizing_decision
        ):
            raise ClaudeLedgerError()
        with self._transaction() as connection:
            self._check_rows(connection)
            row = connection.execute(
                "SELECT arm_id, ceiling FROM claude_arm_windows WHERE authorizing_decision=?",
                (authorizing_decision,),
            ).fetchone()
            if row is None:
                return None
            return ArmWindowStatus(
                authorizing_decision,
                str(row[0]),
                self._arm_current_limit(connection, authorizing_decision, int(row[1])),
                self._arm_used(connection, authorizing_decision),
            )

    def arm_limit_history(self, authorizing_decision: str) -> list[dict[str, object]]:
        """Read-only: every limit the window was opened or changed to, oldest first."""

        if not isinstance(authorizing_decision, str) or not CLAUDE_ARM_DECISION.fullmatch(
            authorizing_decision
        ):
            raise ClaudeLedgerError()
        with self._transaction() as connection:
            rows = connection.execute(
                "SELECT event, limit_calls, previous_calls, used_calls, changed_at, "
                "profile_limits_sha256, manifest_sha256 FROM claude_arm_window_limits "
                "WHERE authorizing_decision=? ORDER BY seq",
                (authorizing_decision,),
            ).fetchall()
        return [
            {
                "event": str(event),
                "limit": limit_label(None if limit is None else int(limit)),
                "previous": (
                    None
                    if event == "opened"
                    else limit_label(None if previous is None else int(previous))
                ),
                "used_calls": int(used),
                "changed_at": float(at),
                "profile_limits_sha256": str(limits_sha),
                "manifest_sha256": str(manifest_sha),
            }
            for event, limit, previous, used, at, limits_sha, manifest_sha in rows
        ]

    def call_limits(self, call_id: str) -> dict[str, str | None] | None:
        """Read-only: the limits in force when ``call_id`` was admitted (``None`` if unknown)."""

        if not isinstance(call_id, str) or not _IDENTIFIER.fullmatch(call_id):
            raise ClaudeLedgerError()
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT window_limit, job_limit, day_limit, role_limit, total_limit, usd_credit, "
                "limits_sha256, manifest_sha256 FROM claude_call_limits WHERE call_id=?",
                (call_id,),
            ).fetchone()
        if row is None:
            return None
        names = (
            "window",
            "job",
            "day",
            "role",
            "total",
            "usd_credit",
            "limits_sha256",
            "manifest_sha256",
        )
        return {
            name: None if value is None else str(value)
            for name, value in zip(names, row, strict=True)
        }

    @staticmethod
    def _record_limits(
        connection: SqliteConnection,
        call_id: str,
        *,
        usd_credit: str,
        window: str | None = None,
        job: str | None = None,
        day: str | None = None,
        role: str | None = None,
        total: str | None = None,
        limits_sha256: str | None = None,
        manifest_sha256: str | None = None,
    ) -> None:
        """Store the limits in force for the call just admitted (decision 457: every call is
        counted, and the limit it was counted under is written down, a number or ``unlimited``)."""

        connection.execute(
            "INSERT INTO claude_call_limits (call_id, window_limit, job_limit, day_limit, "
            "role_limit, total_limit, usd_credit, limits_sha256, manifest_sha256) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (call_id, window, job, day, role, total, usd_credit, limits_sha256, manifest_sha256),
        )

    @staticmethod
    def _job_role_spent(connection: SqliteConnection, job_id: str, role: str, spend: str) -> int:
        """The job's escalation calls of ``role`` that count toward a cap (as ``job_spent``)."""

        return int(
            connection.execute(
                f"SELECT {_WEIGHT} " + _WEIGHTED_JOIN + "WHERE r.purpose='escalation' "
                f"AND r.job_id=? AND r.role=? AND r.state IN ({spend}) "
                "AND r.call_id NOT IN (SELECT call_id FROM claude_escalation_resumed)",
                (job_id, role, *_SPEND_STATES),
            ).fetchone()[0]
        )

    @staticmethod
    def _day_spent(connection: SqliteConnection, since: float, spend: str) -> int:
        """Admitted escalation attempts in the rolling window (decision 321(2)).

        A row stamped in the future (clock stepped back) stays inside the window.
        """

        return int(
            connection.execute(
                f"SELECT {_WEIGHT} " + _WEIGHTED_JOIN + "WHERE r.purpose='escalation' "
                f"AND (r.reserved_at IS NULL OR r.reserved_at > ?) AND r.state IN ({spend})",
                (since, *_SPEND_STATES),
            ).fetchone()[0]
        )

    def escalation_role_calls(self, job_id: str, role: ClaudeCallRole) -> int:
        """Read-only: the job's escalation calls of ``role`` counted toward its role cap."""

        if (
            not isinstance(job_id, str)
            or not _IDENTIFIER.fullmatch(job_id)
            or role not in CLAUDE_ESCALATION_CALL_ROLES
        ):
            raise ClaudeLedgerError()
        spend = ",".join("?" for _ in _SPEND_STATES)
        with self._transaction() as connection:
            self._check_rows(connection)
            return self._job_role_spent(connection, job_id, role, spend)

    def escalation_role_reservations(self, job_id: str, role: ClaudeCallRole) -> int:
        """Read-only: the job's escalation reservations of ``role`` that were not cancelled.

        One row per admitted call whatever its state or SDK attempts (``escalation_role_calls``
        weighs attempts and leaves out error rows), so a record can compare the calls it sent
        with the rows the window counted (the route-A job record, R3-ROUTE-A-W2).
        """

        if (
            not isinstance(job_id, str)
            or not _IDENTIFIER.fullmatch(job_id)
            or role not in CLAUDE_ESCALATION_CALL_ROLES
        ):
            raise ClaudeLedgerError()
        with self._transaction() as connection:
            self._check_rows(connection)
            return int(
                connection.execute(
                    "SELECT COUNT(*) FROM claude_call_reservations WHERE purpose='escalation' "
                    "AND job_id=? AND role=? AND state != 'cancelled'",
                    (job_id, role),
                ).fetchone()[0]
            )

    @staticmethod
    def _usd_bound(usd: ClaudeUsdBudget, usd_call: ClaudeUsdCall) -> tuple[tzinfo, Fraction]:
        """The calendar zone and the worst-case cost of one call, before any database access."""

        zone = usd_budget.resolve_time_zone(usd.time_zone)
        return zone, usd_budget.worst_case_cost(
            usd_budget.price_for(usd, usd_call.model_id), usd_call
        )

    def _admit_usd(
        self,
        connection: SqliteConnection,
        usd: ClaudeUsdBudget,
        zone: tzinfo,
        now: float,
        worst_case: Fraction,
    ) -> UsdStatus:
        """Refuse the reservation when the credit or the day's allowance cannot cover it.

        Runs inside the caller's IMMEDIATE transaction over the rows of both purposes, so two
        processes can never jointly overdraw the credit.
        """

        spends, unpriced = self._usd_spends(connection, usd, worst_case)
        status = usd_budget.evaluate_usd(usd, zone, now, spends, worst_case, unpriced)
        if status.refusal is not None:
            raise ClaudeUsdBudgetExhaustedError(status.refusal)
        return status

    @staticmethod
    def _record_admission(
        connection: SqliteConnection, call_id: str, usd_call: ClaudeUsdCall
    ) -> None:
        connection.execute(
            "INSERT INTO claude_escalation_spend (call_id, model_id, input_tokens_upper, "
            "max_output_tokens, us_inference, attempts) VALUES (?, ?, ?, ?, ?, ?)",
            (
                call_id,
                usd_call.model_id,
                usd_call.input_tokens_upper,
                usd_call.max_output_tokens,
                int(usd_call.us_inference),
                usd_call.attempts,
            ),
        )

    @staticmethod
    def _usd_spends(
        connection: SqliteConnection, usd: ClaudeUsdBudget, unknown: Fraction
    ) -> tuple[list[UsdSpend], int]:
        """Price every row of both purposes from the ledger alone, plus the unpriced history.

        ``api_error`` (not billed) and ``cancelled`` (never sent) cost nothing. A settled call
        with reported usage costs its usage; every other admitted row (in flight, ambiguous, no
        response, HTTP 200 without usage) costs the worst case it was admitted under. A row
        with no admission record was written before the guard: an escalation row costs
        ``unknown``; an evaluation row costs what its receipt proves or, failing that, nothing
        and is counted in the second result (decision 301b: no cost is invented for history).
        """

        rows = connection.execute(
            "SELECT r.purpose, r.state, r.receipt_json, r.reserved_at, s.model_id, "
            "s.input_tokens_upper, s.max_output_tokens, s.us_inference, s.attempts "
            + _WEIGHTED_JOIN
        ).fetchall()
        spends: list[UsdSpend] = []
        unpriced = 0
        for purpose, state, receipt_json, reserved_at, model_id, upper, max_out, us, n in rows:
            if state in {"api_error", "cancelled"}:
                continue
            if model_id is None:
                if purpose == "escalation":
                    spends.append(UsdSpend(reserved_at, unknown))
                    continue
                legacy = _legacy_evaluation_cost(usd, state, receipt_json)
                if legacy is None:
                    unpriced += 1
                else:
                    spends.append(UsdSpend(reserved_at, legacy))
                continue
            price = usd_budget.price_for(usd, str(model_id))
            admitted = ClaudeUsdCall(str(model_id), int(upper), int(max_out), bool(us), int(n))
            usage = _settled_usage(receipt_json) if state == "succeeded" else None
            cost = (
                usd_budget.worst_case_cost(price, admitted)
                if usage is None
                else usd_budget.settled_cost(
                    price,
                    input_tokens=usage[0],
                    output_tokens=usage[1],
                    cache_write_tokens=usage[2],
                    cache_read_tokens=usage[3],
                    us_inference=admitted.us_inference,
                )
                # Decision 321(2): the usage is the last attempt's; earlier ones stay held.
                + usd_budget.retry_reserve_cost(price, admitted)
            )
            spends.append(UsdSpend(reserved_at, cost))
        return spends, unpriced

    def usd_status(self, budget: ClaudeEscalationBudget) -> UsdStatus:
        """Month-to-date spend, today's allowance and the remaining credit (read-only)."""

        if not isinstance(budget, ClaudeEscalationBudget):
            raise ClaudeLedgerError()
        zone = usd_budget.resolve_time_zone(budget.usd.time_zone)
        now = self._now()
        with self._transaction() as connection:
            spends, unpriced = self._usd_spends(connection, budget.usd, Fraction(0))
        return usd_budget.evaluate_usd(budget.usd, zone, now, spends, Fraction(0), unpriced)

    def escalation_batch_capacity(
        self, budget: ClaudeEscalationBudget, calls: Sequence[ClaudeUsdCall]
    ) -> EscalationBatchCapacity:
        """Whether the escalation budget admits every call of a planned batch (read-only).

        Pre-mortem Flaw 4: a paid batch (the Claude count qualification) is checked whole
        before its first call, from the same rows and windows each reservation checks: the
        rolling-day calls left, the API-error stop and the monthly USD guard priced at the
        sum of every call's worst case. Each reservation still checks again at dispatch.
        """

        if (
            not isinstance(budget, ClaudeEscalationBudget)
            or not calls
            or any(not isinstance(call, ClaudeUsdCall) for call in calls)
        ):
            raise ClaudeLedgerError()
        now = self._now()
        since = now - self._settings.escalation_window_seconds
        zone = usd_budget.resolve_time_zone(budget.usd.time_zone)
        costs = [
            usd_budget.worst_case_cost(usd_budget.price_for(budget.usd, call.model_id), call)
            for call in calls
        ]
        total = sum(costs, Fraction(0))
        spend = ",".join("?" for _ in _SPEND_STATES)
        held = ",".join("?" for _ in _ERROR_HELD_STATES)
        with self._transaction() as connection:
            self._check_rows(connection)
            day_spent = self._day_spent(connection, since, spend)
            errors_held = connection.execute(
                "SELECT COUNT(*) FROM claude_call_reservations WHERE purpose='escalation' "
                f"AND (reserved_at IS NULL OR reserved_at > ?) AND state IN ({held})",
                (since, *_ERROR_HELD_STATES),
            ).fetchone()[0]
            # A pre-guard escalation row is priced as one call, as a reservation prices it,
            # never as the whole batch (review N1).
            spends, unpriced = self._usd_spends(connection, budget.usd, max(costs))
        status = usd_budget.evaluate_usd(budget.usd, zone, now, spends, total, unpriced)
        return EscalationBatchCapacity(
            calls=sum(call.attempts for call in calls),
            day_calls_left=remaining(int(day_spent), budget.max_calls_per_day),
            api_error_stop=int(errors_held) >= budget.max_api_errors,
            usd_worst_case=total,
            usd_refusal=status.refusal,
        )

    def dispatch(self, reservation: ClaudeReservation) -> None:
        with self._transaction() as connection:
            updated = connection.execute(
                "UPDATE claude_call_reservations SET state='dispatch_started' WHERE call_id=? "
                "AND request_sha256=? AND role=? AND commit_token=? AND state='reserved'",
                (
                    reservation.call_id,
                    reservation.request_sha256,
                    reservation.role,
                    reservation.commit_token,
                ),
            )
            if updated.rowcount != 1:
                raise ClaudeLedgerError()

    def settle(
        self,
        reservation: ClaudeReservation,
        state: ClaudeCallState,
        receipt: dict[str, object] | None = None,
    ) -> None:
        if state not in _TERMINAL_STATES:
            raise ClaudeLedgerError()
        # Only fixed metadata keys; no request, output, error body or credential content.
        allowed = {
            "provider_id",
            "model_id",
            "runtime_revision",
            "request_id",
            "message_id",
            "stop_reason",
            "input_tokens",
            "output_tokens",
            "cache_creation_input_tokens",
            "cache_read_input_tokens",
            "response_sha256",
            "response_identity_verified",
            "schema_sha256",
            "images",
            "input_tokens_upper_bound",
            "prompt_sha256",
            "snapshot_sha256",
            "escalation_trigger",
        }
        record = receipt or {}
        if (
            set(record).difference(allowed)
            or record.get("escalation_trigger", CLAUDE_ESCALATION_TRIGGERS[0])
            not in CLAUDE_ESCALATION_TRIGGERS
        ):
            raise ClaudeLedgerError()
        raw = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
        now = self._now()
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT state, receipt_json, purpose FROM claude_call_reservations WHERE "
                "call_id=? AND request_sha256=? AND role=? AND commit_token=?",
                (
                    reservation.call_id,
                    reservation.request_sha256,
                    reservation.role,
                    reservation.commit_token,
                ),
            ).fetchone()
            if row is None:
                raise ClaudeLedgerError()
            escalation = row[2] == "escalation"
            if (
                escalation != ("escalation_trigger" in record)
                or (state == "no_response" and not escalation)
                # CR6: a count call settles only under its primary-route label and vice versa.
                or (
                    escalation
                    and not escalation_label_admitted(
                        reservation.role, str(record["escalation_trigger"])
                    )
                )
            ):
                raise ClaudeLedgerError()
            if row[0] in _TERMINAL_STATES:
                if row[0] != state or row[1] != raw:
                    raise ClaudeLedgerError()
                return
            # Only a dispatched escalation call can end without a response.
            if (
                row[0] not in {"reserved", "dispatch_started"}
                or (row[0] == "dispatch_started" and state == "cancelled")
                or (state == "no_response" and row[0] != "dispatch_started")
            ):
                raise ClaudeLedgerError()
            connection.execute(
                "UPDATE claude_call_reservations SET state=?, receipt_json=?, settled_at=? "
                "WHERE call_id=?",
                (state, raw, now if escalation else None, reservation.call_id),
            )

    def counts(self) -> dict[str, int]:
        """Evaluation-budget counts (decision 189); escalation rows are excluded."""

        with self._transaction() as connection:
            rows = connection.execute(
                "SELECT state FROM claude_call_reservations WHERE purpose='evaluation'"
            ).fetchall()
        return {
            "successful": sum(state == "succeeded" for (state,) in rows),
            "ambiguous": sum(state == "ambiguous" for (state,) in rows),
            "in_flight": sum(state in {"reserved", "dispatch_started"} for (state,) in rows),
            "api_errors": sum(state == "api_error" for (state,) in rows),
            "cancelled": sum(state == "cancelled" for (state,) in rows),
            "consumed_or_held": sum(state in _SPEND_STATES for (state,) in rows),
        }

    def escalation_counts(self, job_id: str | None = None) -> dict[str, int]:
        """Escalation counts inside the rolling 24 h window (and for one job if given)."""

        if job_id is not None and not _IDENTIFIER.fullmatch(job_id):
            raise ClaudeLedgerError()
        since = self._now() - self._settings.escalation_window_seconds
        with self._transaction() as connection:
            rows = connection.execute(
                "SELECT state, job_id, reserved_at, call_id IN "
                "(SELECT call_id FROM claude_escalation_resumed) "
                "FROM claude_call_reservations WHERE purpose='escalation'"
            ).fetchall()
        recent = [state for state, _, at, _ in rows if at is None or at > since]
        return {
            "successful_24h": sum(state == "succeeded" for state in recent),
            "consumed_or_held_24h": sum(state in _SPEND_STATES for state in recent),
            "api_errors_24h": sum(state == "api_error" for state in recent),
            "no_response_24h": sum(state == "no_response" for state in recent),
            "in_flight": sum(state in {"reserved", "dispatch_started"} for state, _, _, _ in rows),
            "job_consumed_or_held": sum(
                state in _SPEND_STATES and owner == job_id and not exempt
                for state, owner, _, exempt in rows
            ),
        }

    def exempt_interrupted_escalation_calls(self, job_id: str) -> int:
        """Exempt the calls a crash left in flight for ``job_id`` from its per-job cap.

        Only ``reserved`` and ``dispatch_started`` escalation rows are exempt: their process
        is gone, so they will never settle. The exemption is per call id and idempotent. The
        rolling-day count, the API-error hold and the row state are untouched, so the day cap
        still counts them (decision 246 (b)). Returns the number newly exempted.
        """

        if not isinstance(job_id, str) or not _IDENTIFIER.fullmatch(job_id):
            raise ClaudeLedgerError()
        now = self._now()
        with self._transaction() as connection:
            rows = connection.execute(
                "SELECT call_id FROM claude_call_reservations WHERE purpose='escalation' "
                "AND job_id=? AND state IN ('reserved','dispatch_started') "
                "AND call_id NOT IN (SELECT call_id FROM claude_escalation_resumed)",
                (job_id,),
            ).fetchall()
            for (call_id,) in rows:
                connection.execute(
                    "INSERT OR IGNORE INTO claude_escalation_resumed VALUES (?, ?, ?)",
                    (call_id, job_id, now),
                )
            return len(rows)

    def resumed_escalation_call_id(self, call_id: str) -> str:
        """The id a resumed re-plan reserves for an attempt a crash interrupted.

        ``call_id`` itself while it is unused. When its row is a call the resume exempted
        (``exempt_interrupted_escalation_calls``: the dead process never settled it, decision
        246 (b)), the first unused ``<call_id>.rN`` in order, so the replacement is
        deterministic and the day budget still counts both. A row in any other state (settled,
        live or not exempted) returns ``call_id`` unchanged: reserving it is refused, so an
        attempt that already settled is never paid twice.
        """

        if not isinstance(call_id, str) or not _IDENTIFIER.fullmatch(call_id):
            raise ClaudeLedgerError()
        with self._transaction() as connection:
            candidate = call_id
            for ordinal in range(1, _MAX_RESUME_REPLACEMENTS + 1):
                row = connection.execute(
                    "SELECT call_id IN (SELECT call_id FROM claude_escalation_resumed) "
                    "FROM claude_call_reservations WHERE call_id=?",
                    (candidate,),
                ).fetchone()
                if row is None or not row[0]:
                    return candidate
                candidate = f"{call_id}.r{ordinal}"
            raise ClaudeLedgerError()

    def route_escalation_job(self, job_id: str, window: ClaudeEscalationWindow) -> bool:
        """Return whether trigger (b) routes this job to Claude; persists the decision.

        One decision per job, so every role of a job routes the same way. A job that
        already recorded a local outcome stays local. While a cooldown has free slots,
        new jobs take them; after the cooldown, only outcomes recorded after its trip
        count, so routing returns to local until a fresh window fails again.
        """

        if not isinstance(job_id, str) or not _IDENTIFIER.fullmatch(job_id):
            raise ClaudeLedgerError()
        if not isinstance(window, ClaudeEscalationWindow) or not window.enabled:
            raise ClaudeLedgerError()
        now = self._now()
        with self._transaction() as connection:
            if connection.execute(
                "SELECT 1 FROM claude_escalation_routes WHERE job_id=?", (job_id,)
            ).fetchone():
                return True
            if connection.execute(
                "SELECT 1 FROM claude_escalation_outcomes WHERE job_id=?", (job_id,)
            ).fetchone():
                return False
            current = connection.execute(
                "SELECT cooldown_id, cooldown_jobs, outcome_floor_seq FROM "
                "claude_escalation_cooldowns ORDER BY cooldown_id DESC LIMIT 1"
            ).fetchone()
            if current is not None:
                taken = connection.execute(
                    "SELECT COUNT(*) FROM claude_escalation_routes WHERE cooldown_id=?",
                    (current[0],),
                ).fetchone()[0]
                if taken < current[1]:
                    connection.execute(
                        "INSERT INTO claude_escalation_routes VALUES (?, ?, ?)",
                        (job_id, current[0], now),
                    )
                    return True
            floor = 0 if current is None else int(current[2])
            jobs = connection.execute(
                "SELECT job_id, MAX(failed), MAX(seq) AS last FROM claude_escalation_outcomes "
                "WHERE seq > ? GROUP BY job_id ORDER BY last DESC LIMIT ?",
                (floor, window.window_jobs),
            ).fetchall()
            failed = sum(int(item[1]) for item in jobs)
            if len(jobs) < window.window_jobs or Fraction(failed, len(jobs)) < Fraction(
                window.failure_threshold
            ):
                return False
            ceiling = connection.execute(
                "SELECT COALESCE(MAX(seq), 0) FROM claude_escalation_outcomes"
            ).fetchone()[0]
            cursor = connection.execute(
                "INSERT INTO claude_escalation_cooldowns (started_at, outcome_floor_seq, "
                "window_jobs, failed_jobs, cooldown_jobs) VALUES (?, ?, ?, ?, ?)",
                (now, ceiling, window.window_jobs, failed, window.cooldown_jobs),
            )
            connection.execute(
                "INSERT INTO claude_escalation_routes VALUES (?, ?, ?)",
                (job_id, cursor.lastrowid, now),
            )
            return True

    def record_local_outcome(self, job_id: str, role: ClaudeCallRole, failed: bool) -> bool:
        """Record one bounded local VLM outcome for the window; window-routed jobs skip."""

        if (
            not isinstance(job_id, str)
            or not _IDENTIFIER.fullmatch(job_id)
            or role not in CLAUDE_ESCALATION_CALL_ROLES
            or type(failed) is not bool
        ):
            raise ClaudeLedgerError()
        now = self._now()
        with self._transaction() as connection:
            if connection.execute(
                "SELECT 1 FROM claude_escalation_routes WHERE job_id=?", (job_id,)
            ).fetchone():
                return False
            connection.execute(
                "INSERT INTO claude_escalation_outcomes (job_id, role, failed, recorded_at) "
                "VALUES (?, ?, ?, ?)",
                (job_id, role, int(failed), now),
            )
            return True

    async def areserve(
        self,
        call_id: str,
        request_sha256: str,
        role: ClaudeCallRole,
        usd: ClaudeUsdBudget,
        usd_call: ClaudeUsdCall,
    ) -> ClaudeReservation:
        return await run_non_abandonable_thread(
            self.reserve, call_id, request_sha256, role, usd, usd_call
        )

    async def areserve_escalation(
        self,
        call_id: str,
        request_sha256: str,
        role: ClaudeCallRole,
        job_id: str,
        budget: ClaudeEscalationBudget,
        usd_call: ClaudeUsdCall,
        role_cap: int | None = None,
        arm: ClaudeArmAdmission | None = None,
    ) -> ClaudeReservation:
        return await run_non_abandonable_thread(
            self.reserve_escalation,
            call_id,
            request_sha256,
            role,
            job_id,
            budget,
            usd_call,
            role_cap,
            arm,
        )

    async def aarm_window_status(self, authorizing_decision: str) -> ArmWindowStatus | None:
        return await run_non_abandonable_thread(self.arm_window_status, authorizing_decision)

    async def aresumed_escalation_call_id(self, call_id: str) -> str:
        return await run_non_abandonable_thread(self.resumed_escalation_call_id, call_id)

    async def aexempt_interrupted_escalation_calls(self, job_id: str) -> int:
        return await run_non_abandonable_thread(self.exempt_interrupted_escalation_calls, job_id)

    async def aroute_escalation_job(self, job_id: str, window: ClaudeEscalationWindow) -> bool:
        return await run_non_abandonable_thread(self.route_escalation_job, job_id, window)

    async def arecord_local_outcome(self, job_id: str, role: ClaudeCallRole, failed: bool) -> bool:
        return await run_non_abandonable_thread(self.record_local_outcome, job_id, role, failed)

    async def adispatch(self, reservation: ClaudeReservation) -> None:
        await run_non_abandonable_thread(self.dispatch, reservation)

    async def asettle(
        self,
        reservation: ClaudeReservation,
        state: ClaudeCallState,
        receipt: dict[str, object] | None = None,
    ) -> None:
        await run_non_abandonable_thread(self.settle, reservation, state, receipt)


def read_ledger_state_counts(
    path: Path, settings: ClaudeLedgerSettings
) -> dict[tuple[str, str], int]:
    """Read-only ``(role, state) -> rows`` of the ledger file at ``path``; empty when absent.

    Operator preflights and measurements use this instead of opening SQLite themselves: the
    qualified driver of the profile's policy is the only import chokepoint, and the file is
    opened with ``mode=ro`` so a read never creates or mutates a ledger. The driver policy
    and the busy timeout are the profile's own ledger settings.
    """

    if not path.exists():
        return {}
    driver = SqliteDriver(settings.sqlite_policy())
    with closing(
        driver.connect(
            f"{path.as_uri()}?mode=ro",
            uri=True,
            timeout=bounded_wait(milliseconds_to_seconds(settings.busy_timeout_ms)),
        )
    ) as connection:
        rows = connection.execute(
            "SELECT role, state, COUNT(*) FROM claude_call_reservations GROUP BY role, state"
        ).fetchall()
    return {(str(role), str(state)): int(total) for role, state, total in rows}


def _receipt_record(receipt_json: object) -> dict[str, object] | None:
    """The stored receipt as an object, or ``None`` when it is absent, malformed or too deep."""

    if not isinstance(receipt_json, str):
        return None
    try:
        record = loads_bounded(receipt_json, max_depth=MAX_STORED_JSON_DEPTH)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def _legacy_evaluation_cost(
    usd: ClaudeUsdBudget, state: str, receipt_json: object
) -> Fraction | None:
    """Cost of an evaluation call settled before the USD guard, or ``None`` when unknowable.

    Only a ``succeeded`` row whose receipt names a priced model and reports usage is priced.
    The receipt does not record the data-residency geography, so the US multiplier is applied:
    the bound can only over-count. Every other row has no proof of its cost.
    """

    record = _receipt_record(receipt_json)
    usage = _settled_usage(receipt_json)
    model_id = None if record is None else record.get("model_id")
    if state != "succeeded" or usage is None or not isinstance(model_id, str):
        return None
    price = usd.prices_usd_per_mtok.get(model_id)
    if price is None:
        return None
    return usd_budget.settled_cost(
        price,
        input_tokens=usage[0],
        output_tokens=usage[1],
        cache_write_tokens=usage[2],
        cache_read_tokens=usage[3],
        us_inference=True,
    )


def _settled_usage(receipt_json: object) -> tuple[int, int, int, int] | None:
    """Reported (input, output, cache write, cache read) tokens, or ``None`` without usage.

    The SDK leaves a cache counter unset when caching was not used, so an absent cache key is
    zero; missing input or output tokens mean no usage arrived and the call costs its worst case.
    """

    record = _receipt_record(receipt_json)
    if record is None:
        return None
    counts: list[int] = []
    for key in _USAGE_KEYS:
        value = record.get(key)
        if value is None:
            counts.append(-1)
        elif type(value) is int and value >= 0:
            counts.append(value)
        else:
            return None
    if counts[0] < 0 or counts[1] < 0:
        return None
    return counts[0], counts[1], max(counts[2], 0), max(counts[3], 0)
