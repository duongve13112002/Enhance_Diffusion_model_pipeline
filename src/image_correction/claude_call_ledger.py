"""Durable single-attempt Claude budgets; in-flight/ambiguous calls consume spend.

The ledger separates its call-count budgets by ``purpose``: the lifetime evaluation budget
(decision 189) and the escalation budget (decision 236: per job and per rolling 24 h).
Claude OCR has its own grant window. All purposes share one monthly USD credit
(decisions 297c, 301b): every reservation prices its
worst case inside the same transaction as its call caps. Schema v2 adds the escalation columns
and the failure-rate window tables; every v1 row reads as ``purpose='evaluation'`` and is never
rewritten. An evaluation row written before the USD guard has no admission record and is
priced from its receipt only when the receipt allows (``_legacy_evaluation_cost``).

A profile with ``claude.ledger.window_share`` (decision 1088) spends a named window through a
capped share: every reservation it makes, of any purpose, is tagged in ``claude_call_shares`` and
counted against the share's cap in the reservation's own transaction, beside every window limit.
A tagged row is never round evidence (``read_ledger_share_calls``).
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, tzinfo
from fractions import Fraction
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from image_correction import claude_usd_budget as usd_budget
from image_correction.arm_window_store import ArmWindowStore, WindowTables
from image_correction.call_limits import admits, fits_within, limit_label, remaining, valid_limit
from image_correction.claude_capabilities import NAMED_EDIT_SLOT_RESERVED
from image_correction.claude_settings import (
    CLAUDE_ARM_DECISION,
    CLAUDE_ARM_ID,
    CLAUDE_ARM_ROLES,
    CLAUDE_ESCALATION_CALL_ROLES,
    CLAUDE_ESCALATION_STORAGE_BOUND,
    CLAUDE_ESCALATION_TRIGGERS,
    CLAUDE_GUARDED_DISPATCH_ROLES,
    CLAUDE_NAMED_PRIMARY_ROLES,
    CLAUDE_NAMED_SAM_CONCEPT_TRIGGER,
    CLAUDE_PRIMARY_REWRITE_ROLE,
    CLAUDE_PROVIDER_ID,
    CLAUDE_REFERENCE_JUDGE_ROLE,
    CLAUDE_ROLES,
    CLAUDE_SAM_CONCEPT_ROLE,
    CLAUDE_STANDALONE_ARM_ROLES,
    LEGACY_ARM_GRANTS,
    STANDALONE_ARM_BINDINGS,
    ArmLimits,
    ClaudeCallRole,
    ClaudeEscalationBudget,
    ClaudeLedgerSettings,
    ClaudeSettings,
    ClaudeUsdBudget,
    claude_ceiling_raise_digest,
    claude_ceiling_raise_sha256,
    claude_ledger_ceilings,
    claude_window_identity_sha256,
    escalation_label_admitted,
    named_limits_dump,
    normalized_ledger_path,
)
from image_correction.claude_usd_budget import ClaudeUsdCall, UsdRefusal, UsdSpend, UsdStatus
from image_correction.job_manifest import reject_constant, reject_duplicate_keys
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.ocr_call_window import reserve_ocr_count
from image_correction.paths import ProjectPaths
from image_correction.resources import run_non_abandonable_thread
from image_correction.sqlite_driver import (
    SqliteConnection,
    SqliteDriver,
    SqliteLedgerFileError,
    SqliteSetupError,
    sqlite_ledger_file_identity,
)
from image_correction.wait_limits import bounded_wait, milliseconds_to_seconds

# Decision 755 (C1): the protocol-bound meta key of a window's append-only closure record.
_WINDOW_CLOSED = "window_closed"
# Roles a named window books only with a job-bound named admission (decisions 664, 755).
_NAMED_ADMISSION_ROLES = frozenset({CLAUDE_SAM_CONCEPT_ROLE, *CLAUDE_NAMED_PRIMARY_ROLES})

if TYPE_CHECKING:
    from image_correction.config import OcrCloudReaderSettings, ResolvedRuntimeSettings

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
# Protocol-bound domain of stable named edit evaluation reservations.
NAMED_EDIT_CALL_PREFIX = "claude-named-edit:"
# Safety bound on the replacement ids one interrupted attempt can accumulate across resumes.
_MAX_RESUME_REPLACEMENTS = 16
# Weighted call counts (decision 321(2)): a row weighs the attempts it was admitted for, a
# row from before the attempts column (or without an admission record) one.
_WEIGHT = "COALESCE(SUM(COALESCE(s.attempts, 1)), 0)"
_WEIGHTED_JOIN = (
    "FROM claude_call_reservations r LEFT JOIN claude_escalation_spend s ON s.call_id = r.call_id "
)
_WINDOW_COUNTERS = "SELECT r.purpose, r.role, r.state, COALESCE(s.attempts, 1) " + _WEIGHTED_JOIN
# Protocol-bound ledger schema revision written by this module's own migration.
_SCHEMA_VERSION = "2"
# Protocol-bound v2 metadata. An existing migrated ledger records its predecessor instead.
_BUDGET_BINDING_ORIGIN = "budget_binding_origin"
_CREATED_AT_TARGET = "created_at_target"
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


class ClaudeDispatchExpiredError(ClaudeLedgerError):
    """The caller's deadline passed before the dispatch mark; the row is still only reserved."""


class ClaudeNamedEditSlotReservedError(ClaudeLedgerError):
    """The named slot has a durable reservation and cannot authorize another send."""

    code = NAMED_EDIT_SLOT_RESERVED


class StoreTransferWindowError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class ClaudeCeilingRaisePendingError(ClaudeLedgerError):
    """The profile declares the next decision-687 raise, which the ledger has not applied."""


class ClaudeCeilingRaiseStaleError(ClaudeLedgerError):
    """A decision-687 raise does not extend the ledger's current chain head."""


@dataclass(frozen=True, slots=True)
class ClaudeCeilingRaiseResult:
    """One decision-687 raise attempt: ``applied``, ``unchanged`` (already the head) or
    ``would_apply`` (dry run); ``used`` is the weighted spend per role when it was checked."""

    outcome: Literal["applied", "unchanged", "would_apply"]
    raise_sha256: str
    ceilings: dict[str, dict[str, int]]
    used: dict[str, object]


class ClaudeBudgetExhaustedError(ClaudeLedgerError):
    """A spend, role or API-error ceiling cannot admit another dispatch."""


class ClaudeArmWindowExhaustedError(ClaudeBudgetExhaustedError):
    """The primary VLM arm's window has no call left (decision 412); nothing was reserved."""


class ClaudeWindowShareExhaustedError(ClaudeBudgetExhaustedError):
    """The profile's share of the window cannot hold the call (decision 1088); nothing was
    reserved, and the window itself may still have room for a profile outside the share."""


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

    @classmethod
    def from_settings(cls, settings: ClaudeSettings) -> ClaudeArmAdmission:
        arm = settings.escalation.primary_vlm_arm
        if (
            arm.authorizing_decision is None
            or arm.arm_id is None
            or arm.job_manifest_sha256 is None
        ):
            raise ClaudeLedgerError()
        limits = ArmLimits.of(settings)
        return cls(
            arm.authorizing_decision,
            arm.arm_id,
            limits.window_calls,
            limits.sha256(),
            arm.job_manifest_sha256,
            limits.ledger_path,
            limits.granted_roles,
        )

    @property
    def standalone(self) -> bool:
        return any(role in self.granted_roles for role in CLAUDE_STANDALONE_ARM_ROLES)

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
            or any(
                role not in (*CLAUDE_ARM_ROLES, *CLAUDE_STANDALONE_ARM_ROLES)
                for role in self.granted_roles
            )
        ):
            raise ClaudeLedgerError()
        if self.standalone:
            binding = STANDALONE_ARM_BINDINGS.get(self.authorizing_decision)
            if (
                binding is None
                or self.arm_id != binding.arm_id
                or self.manifest_sha256 != binding.manifest_sha256
                or self.limits_sha256 != binding.limits_sha256
                or set(self.granted_roles)
                != set(LEGACY_ARM_GRANTS[self.authorizing_decision]).union(
                    CLAUDE_STANDALONE_ARM_ROLES
                )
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
class ClaudeShareStatus:
    """Read-only state of the profile's window share: its cap and the attempts it counts."""

    share_id: str
    max_calls: int
    used: int

    @property
    def remaining(self) -> int:
        room = remaining(self.used, self.max_calls)
        assert room is not None  # the cap is always finite
        return room


@dataclass(frozen=True, slots=True)
class ClaudeCapacitySnapshot:
    path: Path
    used: int
    ceiling: int | None
    role_spend: dict[tuple[str, str], int]
    day_spent: int
    escalation_error_stop: bool
    evaluation_error_stop: bool
    usd: UsdStatus | None
    # ``(purpose, role) -> ceiling`` of the profile's window, and its share (``None``: no share).
    role_ceilings: dict[tuple[str, str], int | None]
    share: ClaudeShareStatus | None

    @property
    def window_remaining(self) -> int | None:
        """Calls left in the whole window, whoever spends them (``None``: no limit)."""

        return remaining(self.used, self.ceiling)

    @property
    def share_remaining(self) -> int | None:
        """Calls left in the profile's share (``None``: the profile has no share)."""

        return None if self.share is None else self.share.remaining

    @property
    def smallest_role_remaining(self) -> tuple[tuple[str, str], int] | None:
        """The role with the fewest calls left, as ``((purpose, role), calls)``.

        A ceiling of ``0`` (a role the window does not use) and an unlimited one are left out;
        ``None`` when no role is left to compare. Equal remainders name the first key in order.
        """

        rooms = [
            (room, key)
            for key, limit in self.role_ceilings.items()
            if limit and (room := remaining(self.role_spend.get(key, 0), limit)) is not None
        ]
        if not rooms:
            return None
        smallest, role = min(rooms)
        return role, smallest


def _arm_windows(path: Path) -> ArmWindowStore:
    return ArmWindowStore(
        tables=WindowTables(
            windows="claude_arm_windows",
            calls="claude_arm_calls",
            limits="claude_arm_window_limits",
            reservations="claude_call_reservations",
        ),
        ledger_path=path,
        refuse=ClaudeLedgerError,
        exhausted=ClaudeArmWindowExhaustedError,
        storage_bound=CLAUDE_ESCALATION_STORAGE_BOUND,
    )


def _ledger_file_identity(path: Path) -> tuple[int, int]:
    try:
        return sqlite_ledger_file_identity(path)
    except SqliteLedgerFileError:
        raise ClaudeLedgerError() from None


def read_capacity_snapshot(
    paths: ProjectPaths,
    settings: ClaudeLedgerSettings,
    *,
    arm: ClaudeArmAdmission | None = None,
    budget: ClaudeEscalationBudget | None = None,
    unpriced_call_cost: Fraction = Fraction(0),
    clock: Callable[[], float] = time.time,
) -> ClaudeCapacitySnapshot:
    """Read the same ledger facts a reservation uses, without initializing or migrating it."""
    path = paths.resolve(normalized_ledger_path(settings.path), approved_directories={"runs"})
    if settings.predecessor_window is not None:
        _check_predecessor_closed(paths, settings)
    if arm is not None and (
        settings.reader_window is not None
        or arm.ledger_path != normalized_ledger_path(settings.path)
    ):
        raise ClaudeLedgerError()
    now = clock()
    since = now - settings.escalation_window_seconds
    spend = ",".join("?" for _ in _SPEND_STATES)

    def read(connection: SqliteConnection | None, instance: str | None) -> ClaudeCapacitySnapshot:
        roles: dict[tuple[str, str], int]
        if connection is None:
            used, roles, errors, daily, escalation_errors = 0, {}, 0, 0, 0
        else:
            used, roles, errors = _window_spent(connection, settings)
            daily = ClaudeCallLedger._day_spent(connection, since, spend)
            escalation_errors = ClaudeCallLedger._escalation_errors(connection, since)
        ceiling = settings.max_successful_calls
        if arm is not None:
            used, ceiling = _arm_windows(path).preview(connection, arm, instance)
        usd = None
        if budget is not None:
            spans, unpriced = (
                ([], 0)
                if connection is None
                else ClaudeCallLedger._usd_spends(connection, budget.usd, unpriced_call_cost)
            )
            zone = usd_budget.resolve_time_zone(budget.usd.time_zone)
            usd = usd_budget.evaluate_usd(budget.usd, zone, now, spans, Fraction(0), unpriced)
        return ClaudeCapacitySnapshot(
            path,
            used,
            ceiling,
            roles,
            daily,
            budget is not None and escalation_errors >= budget.max_api_errors,
            errors >= settings.max_api_errors,
            usd,
            _role_ceilings(settings),
            _share_status(connection, settings),
        )

    try:
        file_identity = _ledger_file_identity(path)
    except FileNotFoundError:
        pin = _named_pin_path(paths, settings)
        if (
            settings.role_ceiling_raise is not None
            or settings.budget_binding_migration_from_sha256 is not None
            or (settings.reader_window is not None and (pin.exists() or pin.is_symlink()))
        ):
            raise ClaudeLedgerError() from None
        return read(None, None)
    except OSError:
        raise ClaudeLedgerError() from None
    driver = SqliteDriver(settings.sqlite_policy())
    try:
        with closing(
            driver.connect(
                f"{path.as_uri()}?mode=ro",
                uri=True,
                timeout=bounded_wait(milliseconds_to_seconds(settings.busy_timeout_ms)),
            )
        ) as connection:
            connection.execute("BEGIN")
            if _ledger_file_identity(path) != file_identity:
                raise ClaudeLedgerError()
            meta = dict(connection.execute("SELECT key, value FROM claude_ledger_meta"))
            instance = _named_budget_instance(meta, settings)
            _check_budget_binding(connection, meta, settings)
            _check_named_pin(paths, settings, instance)
            ClaudeCallLedger._check_rows(connection, settings)
            _refuse_closed(connection)
            return read(connection, instance)
    except (OSError, driver.Error, TypeError, KeyError, ValueError):
        raise ClaudeLedgerError() from None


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
    role: ClaudeCallRole | Literal["ocr_cloud"]
    commit_token: str


@dataclass(frozen=True, slots=True)
class ClaudeNamedSamAdmission:
    job_id: str
    window_budget_sha256: str
    manifest_sha256: str
    # Decision 1087: set when the job is not proven registered and was admitted inside the profile's
    # window share. A claim only: the ledger tags by its own settings and refuses any other id.
    share_id: str | None = None


class ClaudeCallLedger:
    """SQLite ACID reservations, with one connection per owned operation."""

    def __init__(
        self,
        paths: ProjectPaths,
        settings: ClaudeLedgerSettings,
        *,
        clock: Callable[[], float] = time.time,
        require_existing: bool = False,
    ) -> None:
        self._paths = paths
        self._clock = clock
        self._settings = ClaudeLedgerSettings.model_validate(settings.model_dump())
        self._sqlite = SqliteDriver(self._settings.sqlite_policy())
        self._path = paths.resolve(settings.path.replace("\\", "/"), approved_directories={"runs"})
        if not require_existing:
            self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path = paths.resolve(self._path, approved_directories={"runs"})
        self._parent_identity = self._identity(self._path.parent)
        self._file_identity = _ledger_file_identity(self._path) if require_existing else None
        self._instance_id: str | None = None
        self._windows = _arm_windows(self._path)
        if self._settings.role_ceiling_raise is not None and not self._path.is_file():
            # Decision 687: a raise extends an existing window; it never creates a ledger.
            raise ClaudeLedgerError()
        if self._settings.predecessor_window is not None:
            # Decision 755 (C1): the new window opens only after its predecessor is closed.
            _check_predecessor_closed(paths, self._settings)
        source = self._settings.budget_binding_migration_from_sha256
        if source is not None and not self._claim_budget_binding_path():
            self._open_budget_binding(source)
            return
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
                if require_existing:
                    raise ClaudeLedgerError()
                self._instance_id = uuid4().hex
                connection.execute(
                    "INSERT INTO claude_ledger_meta VALUES ('instance_id', ?)", (self._instance_id,)
                )
                connection.execute(
                    "INSERT INTO claude_ledger_meta VALUES ('budget_sha256', ?)",
                    (self._budget_hash(),),
                )
            else:
                if source is not None:
                    raise ClaudeLedgerError()
                self._instance_id = str(row[0])
                meta = dict(connection.execute("SELECT key, value FROM claude_ledger_meta"))
                _check_budget_binding(connection, meta, self._settings)
            if source is not None:
                connection.execute(
                    "INSERT INTO claude_ledger_meta VALUES (?, ?)",
                    (_BUDGET_BINDING_ORIGIN, _CREATED_AT_TARGET),
                )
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
            self._windows.create_tables(connection)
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
            _check_named_pin(paths, self._settings, self._instance_id, create=True)
        if self._file_identity is None:
            self._file_identity = _ledger_file_identity(self._path)

    def _claim_budget_binding_path(self) -> bool:
        """Exclusively create a missing target, or pin the file an opener must validate."""
        if self._settings.budget_binding_migration_from_sha256 != claude_window_budget_hash(
            _legacy_budget_settings(self._settings)
        ):
            raise ClaudeLedgerError()
        try:
            if not self._path.exists():
                pin = _named_pin_path(self._paths, self._settings)
                if pin.exists() or pin.is_symlink():
                    raise ClaudeLedgerError()
                try:
                    with self._path.open("xb") as handle:
                        info = os.fstat(handle.fileno())
                        self._file_identity = info.st_dev, info.st_ino
                    return True
                except FileExistsError:
                    pass  # Another opener won exclusive creation. Verify its committed binding.
            self._file_identity = _ledger_file_identity(self._path)
        except OSError:
            raise ClaudeLedgerError() from None
        return False

    def _open_budget_binding(self, source: str) -> None:
        """Open an existing v2 target or replace only the authorized legacy budget binding."""
        # The hint uses the normal busy wait. Only a candidate cutover takes a zero-wait write lock.
        try:
            with closing(
                self._sqlite.connect(
                    f"{self._path.as_uri()}?mode=ro",
                    uri=True,
                    timeout=bounded_wait(milliseconds_to_seconds(self._settings.busy_timeout_ms)),
                )
            ) as connection:
                row = connection.execute(
                    "SELECT value FROM claude_ledger_meta WHERE key='budget_sha256'"
                ).fetchone()
        except (OSError, self._sqlite.Error):
            raise ClaudeLedgerError() from None
        target = self._budget_hash()
        if row is None or row[0] not in (source, target):
            raise ClaudeLedgerError()
        cutover = row[0] == source
        with self._transaction(no_wait=cutover) as connection:
            meta = dict(connection.execute("SELECT key, value FROM claude_ledger_meta"))
            instance = _named_budget_instance(meta, self._settings)
            if meta.get("budget_sha256") == target:
                _check_budget_binding(connection, meta, self._settings)
                _check_named_pin(self._paths, self._settings, instance)
                self._check_rows(connection, self._settings)
            else:
                if (
                    not cutover
                    or meta.get("budget_sha256") != source
                    or _BUDGET_BINDING_ORIGIN in meta
                    # Decision 687: a raise extends a migrated window, never one being migrated.
                    or self._settings.role_ceiling_raise is not None
                ):
                    raise ClaudeLedgerError()
                self._check_rows(connection, _legacy_budget_settings(self._settings))
                connection.execute(
                    "UPDATE claude_ledger_meta SET value=? WHERE key='budget_sha256'", (target,)
                )
                connection.execute(
                    "INSERT INTO claude_ledger_meta VALUES (?, ?)", (_BUDGET_BINDING_ORIGIN, source)
                )
                _check_named_pin(self._paths, self._settings, instance, create=True)
            self._instance_id = instance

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
    def _check_rows(
        connection: SqliteConnection, settings: ClaudeLedgerSettings
    ) -> list[tuple[str, str, str, str | None]]:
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
                if settings.reader_window is not None:
                    valid = valid and bool(_named_role_limit(settings, role))
            elif purpose == "ocr":
                valid = (
                    role == "ocr_cloud"
                    and state in _EVALUATION_STATES
                    and isinstance(job_id, str)
                    and _IDENTIFIER.fullmatch(job_id) is not None
                )
            else:
                valid = False
            if not valid:
                raise ClaudeLedgerError()
        # Decision 412: a primary-arm reservation (either arm role) and its window row exist
        # together.
        named = settings.reader_window is not None
        expected_arm_roles = () if named else (*CLAUDE_ARM_ROLES, "reader")
        arm_roles = ",".join("?" for _ in expected_arm_roles) or "NULL"
        passthrough = () if named else tuple(STANDALONE_ARM_BINDINGS)
        decisions = ",".join("?" for _ in passthrough) or "NULL"
        mismatched = connection.execute(
            f"SELECT 1 FROM claude_call_reservations r WHERE r.role IN ({arm_roles}) "
            "AND r.purpose='escalation' "
            "AND r.call_id NOT IN (SELECT call_id FROM claude_arm_calls) UNION ALL "
            "SELECT 1 FROM claude_arm_calls c WHERE NOT EXISTS "
            "(SELECT 1 FROM claude_call_reservations r WHERE r.call_id=c.call_id "
            "AND r.purpose='escalation' AND ("
            f"(r.role IN ({arm_roles}) AND r.role!='reader') OR "
            "(r.role IN ('planner','reader') "
            f"AND c.authorizing_decision IN ({decisions})))) LIMIT 1",
            (*expected_arm_roles, *expected_arm_roles, *passthrough),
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
        return claude_window_budget_hash(self._settings)

    def require_matching_named_window(self, settings: ClaudeLedgerSettings) -> None:
        """A composed client and its ledger must bind the same expanded window."""

        if (
            settings.named_escalation_role_limits is not None
            or self._settings.named_escalation_role_limits is not None
        ) and (
            normalized_ledger_path(settings.path) != normalized_ledger_path(self._settings.path)
            or claude_window_budget_hash(settings) != self._budget_hash()
            # Decision 687: the same identity under different ceilings in force is a mismatch.
            or claude_ceiling_raise_sha256(settings) != claude_ceiling_raise_sha256(self._settings)
            # Decision 1088: outside the hash, so compared on its own; a client that declares a
            # share never books through a ledger that would not tag and cap its calls.
            or settings.window_share != self._settings.window_share
            or settings.budget_binding_migration_from_sha256
            != self._settings.budget_binding_migration_from_sha256
        ):
            raise ClaudeLedgerError()

    @contextmanager
    def _transaction(
        self, *, no_wait: bool = False, read_only: bool = False
    ) -> Iterator[SqliteConnection]:
        try:
            resolved = self._paths.resolve(self._path, approved_directories={"runs"})
            if resolved != self._path or self._identity(self._path.parent) != self._parent_identity:
                raise ClaudeLedgerError()
            try:
                file_identity = _ledger_file_identity(self._path)
            except FileNotFoundError:
                file_identity = None
            if self._file_identity is not None and file_identity != self._file_identity:
                raise ClaudeLedgerError()
            uri = self._file_identity is not None
            if read_only and not uri:
                raise ClaudeLedgerError()
            mode = "ro" if read_only else "rw"
            timeout = (
                0
                if no_wait
                else bounded_wait(milliseconds_to_seconds(self._settings.busy_timeout_ms))
            )
            with closing(
                self._sqlite.connect(
                    f"{self._path.as_uri()}?mode={mode}" if uri else self._path,
                    uri=uri,
                    timeout=timeout,
                    isolation_level=None,
                )
            ) as connection:
                connection.execute("BEGIN" if read_only else "BEGIN IMMEDIATE")
                try:
                    opened = _ledger_file_identity(self._path)
                    if file_identity is not None and opened != file_identity:
                        raise ClaudeLedgerError()
                    if self._instance_id is not None:
                        row = connection.execute(
                            "SELECT value FROM claude_ledger_meta WHERE key='instance_id'"
                        ).fetchone()
                        if row is None or row[0] != self._instance_id:
                            raise ClaudeLedgerError()
                        if self._settings.reader_window is not None:
                            meta = dict(
                                connection.execute("SELECT key, value FROM claude_ledger_meta")
                            )
                            _named_budget_instance(meta, self._settings)
                            _check_budget_binding(connection, meta, self._settings)
                        _check_named_pin(self._paths, self._settings, self._instance_id)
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
                if call_id.startswith(NAMED_EDIT_CALL_PREFIX):
                    raise ClaudeNamedEditSlotReservedError()
                raise ClaudeLedgerError()
            self._check_rows(connection, self._settings)
            _refuse_closed(connection)
            # Decision 321(2): each row weighs the attempts it was admitted for.
            total_limit = self._settings.max_successful_calls
            role_limit = getattr(self._settings.role_limits, role)
            if not _evaluation_admits(connection, self._settings, role, usd_call.attempts):
                raise ClaudeBudgetExhaustedError()
            status = self._admit_usd(connection, usd, zone, now, worst_case)
            _admit_share(connection, self._settings, call_id, usd_call.attempts, now)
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

    def reserve_ocr(
        self,
        call_id: str,
        request_sha256: str,
        grant: OcrCloudReaderSettings,
        usd: ClaudeUsdBudget,
        usd_call: ClaudeUsdCall,
    ) -> ClaudeReservation:
        """Reserve the count and priced USD hold in the owner's one transaction."""
        binding = grant.claude_usd
        if (
            not grant.authorize_ocr_verification
            or binding is None
            or binding.role != "ocr_cloud"
            or not _IDENTIFIER.fullmatch(call_id)
            or not _DIGEST.fullmatch(request_sha256)
            or usd_call.model_id != grant.expected_upstream_model
            or usd_call.max_output_tokens != grant.max_output_tokens
            or usd_call.attempts != 1
        ):
            raise ClaudeLedgerError()
        zone, worst_case = self._usd_bound(usd, usd_call)
        reservation = ClaudeReservation(call_id, request_sha256, binding.role, uuid4().hex)
        with self._transaction() as connection:
            self._check_rows(connection, self._settings)
            _refuse_closed(connection)
            now = self._now()
            reserve_ocr_count(
                connection, CLAUDE_PROVIDER_ID, grant, datetime.fromtimestamp(now, UTC)
            )
            status = self._admit_usd(connection, usd, zone, now, worst_case)
            _admit_share(connection, self._settings, call_id, usd_call.attempts, now)
            connection.execute(
                "INSERT INTO claude_call_reservations "
                "(call_id, request_sha256, role, commit_token, state, "
                "reserved_at, purpose, job_id) "
                "VALUES (?, ?, ?, ?, 'reserved', ?, 'ocr', ?)",
                (
                    call_id,
                    request_sha256,
                    binding.role,
                    reservation.commit_token,
                    now,
                    grant.window_id,
                ),
            )
            self._record_admission(connection, call_id, usd_call)
            self._record_limits(
                connection,
                call_id,
                usd_credit=status.credit_label,
                role=limit_label(grant.max_calls),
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
        named_sam: ClaudeNamedSamAdmission | None = None,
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

        named = self._settings.reader_window is not None
        if (
            not _IDENTIFIER.fullmatch(call_id)
            or not _DIGEST.fullmatch(request_sha256)
            or role not in CLAUDE_ESCALATION_CALL_ROLES
            or not isinstance(job_id, str)
            or not _IDENTIFIER.fullmatch(job_id)
            or not isinstance(budget, ClaudeEscalationBudget)
            or not isinstance(usd_call, ClaudeUsdCall)
            or not valid_limit(role_cap)
            or not (arm is None or isinstance(arm, ClaudeArmAdmission))
            or (
                not named
                and (
                    role in CLAUDE_ARM_ROLES
                    or role == "reader"
                    or (role == "planner" and arm is not None and arm.standalone)
                )
            )
            != (arm is not None)
            or (role == "reader" and arm is None)
            or (named and role in _NAMED_ADMISSION_ROLES) != (named_sam is not None)
            # Decision 755: the primary rewrite exists only inside a named window.
            or (not named and role == CLAUDE_PRIMARY_REWRITE_ROLE)
            or (
                named_sam is not None
                and (
                    not isinstance(named_sam, ClaudeNamedSamAdmission)
                    or named_sam.job_id != job_id
                    or named_sam.window_budget_sha256 != self._budget_hash()
                    or not _DIGEST.fullmatch(named_sam.manifest_sha256)
                    or role_cap is None
                    or (
                        named_sam.share_id is not None
                        and named_sam.share_id != _share_id(self._settings)
                    )
                )
            )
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
        if (
            arm is not None
            and arm.standalone
            and (
                usd_call.attempts != 1
                or usd_call.model_id != STANDALONE_ARM_BINDINGS[arm.authorizing_decision].model_id
                or ArmLimits(
                    arm.ceiling,
                    budget.max_calls_per_job,
                    budget.max_calls_per_day,
                    budget.max_calls_per_key_per_day,
                    arm.ledger_path,
                    tuple(sorted(arm.granted_roles)),
                ).sha256()
                != arm.limits_sha256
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
            self._check_rows(connection, self._settings)
            _refuse_closed(connection)
            weight = usd_call.attempts
            named_ceiling = None
            if named:
                named_ceiling = _named_role_limit(self._settings, role)
                if (
                    named_ceiling is None
                    or not budget.has_finite_call_caps()
                    or not _window_admits(connection, self._settings, "escalation", role, weight)
                ):
                    raise ClaudeBudgetExhaustedError()
            window_limit: int | None = None
            if arm is not None:
                window_limit = self._admit_arm(connection, arm, now)
            spend = ",".join("?" for _ in _SPEND_STATES)
            # A call a crash left in flight and a resumed job then exempted is not charged to
            # the per-job cap; the rolling-day count below still holds it (decision 246 (b)).
            # Decision 321(2): every call cap counts admitted attempts, not rows.
            job_spent = self._job_spent(connection, job_id, spend)
            day_spent = self._day_spent(connection, since, spend)
            errors_held = self._escalation_errors(connection, since)
            role_spent = (
                0 if role_cap is None else self._job_role_spent(connection, job_id, role, spend)
            )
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
            if named and status.credit is None:
                raise ClaudeBudgetExhaustedError()
            _admit_share(connection, self._settings, call_id, weight, now)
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
                window=(
                    limit_label(self._settings.max_successful_calls)
                    if named
                    else None
                    if arm is None
                    else limit_label(window_limit)
                ),
                job=limit_label(budget.max_calls_per_job),
                day=limit_label(budget.max_calls_per_day),
                role=limit_label(role_cap if named_ceiling is None else named_ceiling),
                total=None if not named else limit_label(self._settings.max_successful_calls),
                # Decision 687: under a raise the record binds the ceilings in force (the raise
                # digest chains to the window hash); otherwise the window hash itself.
                limits_sha256=(claude_ceiling_raise_sha256(self._settings) or self._budget_hash())
                if named
                else None
                if arm is None
                else arm.limits_sha256,
                manifest_sha256=(
                    named_sam.manifest_sha256
                    if named_sam is not None
                    else None
                    if arm is None
                    else arm.manifest_sha256
                ),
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

    def _arm_used(self, connection: SqliteConnection, authorizing_decision: str) -> int:
        """Calls charged to the decision's window (the shared store: ``arm_window_store``)."""

        return self._windows.used(connection, authorizing_decision)

    def _arm_witness_path(self, authorizing_decision: str) -> Path:
        return self._windows.witness_path(authorizing_decision)

    def _arm_admitted(self, connection: SqliteConnection, authorizing_decision: str) -> int:
        """Every admission ever made under the decision, whatever its state."""

        return self._windows.admitted(connection, authorizing_decision)

    def _write_arm_witness(self, arm: ClaudeArmAdmission, admitted: int) -> None:
        """Record the admissions made so far (called inside the reservation's transaction)."""

        self._windows.write_witness(arm, admitted, self._instance_id)

    def _admit_arm(
        self, connection: SqliteConnection, arm: ClaudeArmAdmission, now: float
    ) -> int | None:
        """Open the decision's window on first use, bind it, and refuse when it is spent.

        The window's call limit is the profile's (decisions 315, 457); the rules live in the
        shared store. Returns the limit in force (``None`` for no limit).
        """

        return self._windows.admit(connection, arm, now, self._instance_id)

    def arm_window_status(self, authorizing_decision: str) -> ArmWindowStatus | None:
        """Read-only: the decision's window and the calls it counts, ``None`` before first use."""

        if not isinstance(authorizing_decision, str) or not CLAUDE_ARM_DECISION.fullmatch(
            authorizing_decision
        ):
            raise ClaudeLedgerError()
        with self._transaction() as connection:
            self._check_rows(connection, self._settings)
            state = self._windows.status(connection, authorizing_decision)
            if state is None:
                return None
            return ArmWindowStatus(authorizing_decision, *state)

    def arm_limit_history(self, authorizing_decision: str) -> list[dict[str, object]]:
        """Read-only: every limit the window was opened or changed to, oldest first."""

        if not isinstance(authorizing_decision, str) or not CLAUDE_ARM_DECISION.fullmatch(
            authorizing_decision
        ):
            raise ClaudeLedgerError()
        with self._transaction() as connection:
            return self._windows.history(connection, authorizing_decision)

    def share_limit_history(self) -> list[dict[str, object]]:
        """Read-only: every cap this profile's share was opened with or changed to, oldest first.

        An entry is written with the first admitted call under the cap, so a cap that admitted no
        call has none.
        """

        share_id = _share_id(self._settings)
        if share_id is None:
            raise ClaudeLedgerError()
        with self._transaction(read_only=True) as connection:
            if not _has_table(connection, _SHARE_LIMITS):
                return []
            rows = connection.execute(
                f"SELECT event, max_calls, previous_calls, used_calls, changed_at "
                f"FROM {_SHARE_LIMITS} WHERE share_id=? ORDER BY seq",
                (share_id,),
            ).fetchall()
        names = ("event", "max_calls", "previous", "used_calls", "changed_at")
        return [dict(zip(names, row, strict=True)) for row in rows]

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
            self._check_rows(connection, self._settings)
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
            self._check_rows(connection, self._settings)
            return int(
                connection.execute(
                    "SELECT COUNT(*) FROM claude_call_reservations WHERE purpose='escalation' "
                    "AND job_id=? AND role=? AND state != 'cancelled'",
                    (job_id, role),
                ).fetchone()[0]
            )

    def escalation_pictures_held(
        self,
        job_id: str,
        role: ClaudeCallRole,
        *,
        response_sha256: str,
        pictures: tuple[tuple[str, str], ...],
    ) -> bool:
        """Read-only: whether a succeeded escalation row of ``role`` under ``job_id`` holds this
        reply and exactly these pictures (each original hash with the hash sent, in order)."""

        if (
            not isinstance(job_id, str)
            or not _IDENTIFIER.fullmatch(job_id)
            or role not in CLAUDE_ESCALATION_CALL_ROLES
        ):
            raise ClaudeLedgerError()
        with self._transaction() as connection:
            self._check_rows(connection, self._settings)
            rows = connection.execute(
                "SELECT receipt_json FROM claude_call_reservations WHERE purpose='escalation' "
                "AND job_id=? AND role=? AND state='succeeded'",
                (job_id, role),
            ).fetchall()
        for (receipt_json,) in rows:
            record = _receipt_record(receipt_json)
            images = None if record is None else record.get("images")
            if (
                record is not None
                and record.get("response_sha256") == response_sha256
                and isinstance(images, list)
                and all(isinstance(item, dict) for item in images)
                and tuple(
                    (item.get("original_sha256"), item.get("transfer_sha256")) for item in images
                )
                == pictures
            ):
                return True
        return False

    def edit_judge_calls(self, job_id: str) -> dict[str, tuple[str, str | None]]:
        """The wire and reply identities from this job's non-cancelled judge calls."""
        with self._transaction(read_only=True) as connection:
            self._check_rows(connection, self._settings)
            rows = connection.execute(
                "SELECT call_id, request_sha256, receipt_json FROM claude_call_reservations "
                "WHERE purpose='escalation' AND job_id=? AND role=? AND state!='cancelled'",
                (job_id, CLAUDE_REFERENCE_JUDGE_ROLE),
            )
            records: dict[str, tuple[str, str | None]] = {}
            for call_id, request, receipt in rows:
                response = (
                    None if receipt is None else _stored_mapping(receipt).get("response_sha256")
                )
                if response is not None and not isinstance(response, str):
                    raise ClaudeLedgerError()
                records[call_id] = (request, response)
            return records

    def escalation_role_reservations_under(self, job_prefix: str, role: ClaudeCallRole) -> int:
        """Read-only: the escalation reservations of ``role`` whose job id starts with
        ``job_prefix`` and that were not cancelled (as ``escalation_role_reservations``, over a
        family of jobs; a qualification smoke and its run are two jobs of one family)."""

        if (
            not isinstance(job_prefix, str)
            or not _IDENTIFIER.fullmatch(job_prefix)
            or role not in CLAUDE_ESCALATION_CALL_ROLES
        ):
            raise ClaudeLedgerError()
        with self._transaction() as connection:
            self._check_rows(connection, self._settings)
            return int(
                connection.execute(
                    "SELECT COUNT(*) FROM claude_call_reservations WHERE purpose='escalation' "
                    "AND substr(job_id, 1, ?) = ? AND role=? AND state != 'cancelled'",
                    (len(job_prefix), job_prefix, role),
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
                if purpose == "ocr":
                    raise ClaudeLedgerError()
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
        self,
        budget: ClaudeEscalationBudget,
        calls: Sequence[ClaudeUsdCall],
        *,
        repetitions: int = 1,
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
            or self._settings.reader_window is not None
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
        total = sum(costs, Fraction(0)) * repetitions
        spend = ",".join("?" for _ in _SPEND_STATES)
        held = ",".join("?" for _ in _ERROR_HELD_STATES)
        with self._transaction() as connection:
            self._check_rows(connection, self._settings)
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
            calls=sum(call.attempts for call in calls) * repetitions,
            day_calls_left=remaining(int(day_spent), budget.max_calls_per_day),
            api_error_stop=int(errors_held) >= budget.max_api_errors,
            usd_worst_case=total,
            usd_refusal=status.refusal,
        )

    def rewrite_check_fits(
        self,
        budget: ClaudeEscalationBudget,
        job_id: str,
        arm: ClaudeArmAdmission | None,
        call: ClaudeUsdCall,
        calls: int,
        *,
        count_attempts: int,
        named_followups: Mapping[ClaudeCallRole, int] | None = None,
    ) -> bool:
        """Preview the rewrite check without charging the ledger."""
        return self._rewrite_capacity(
            budget,
            job_id,
            call,
            calls * call.attempts,
            role="merged_vlm",
            count_attempts=count_attempts,
            named_followups=named_followups,
            arm=arm,
            arm_calls=calls,
        )

    def require_named_rewrite_capacity(
        self,
        budget: ClaudeEscalationBudget,
        job_id: str,
        call: ClaudeUsdCall,
        projected_attempts: int,
        role_cap: int,
    ) -> None:
        """Preview rewrite plus verdict in the named window. Each send still reserves."""
        if self._settings.reader_window is None:
            raise ClaudeLedgerError()
        if not self._rewrite_capacity(
            budget,
            job_id,
            call,
            projected_attempts,
            role=CLAUDE_PRIMARY_REWRITE_ROLE,
            role_cap=role_cap,
        ):
            raise ClaudeBudgetExhaustedError()

    def _rewrite_capacity(
        self,
        budget: ClaudeEscalationBudget,
        job_id: str,
        call: ClaudeUsdCall,
        attempts: int,
        *,
        role: ClaudeCallRole,
        role_cap: int | None = None,
        count_attempts: int = 0,
        named_followups: Mapping[ClaudeCallRole, int] | None = None,
        arm: ClaudeArmAdmission | None = None,
        arm_calls: int = 0,
    ) -> bool:
        if not _IDENTIFIER.fullmatch(job_id) or attempts < 1 or count_attempts < 0:
            raise ClaudeLedgerError()
        named = self._settings.reader_window is not None
        if named and (arm is not None or count_attempts or not budget.has_finite_call_caps()):
            return False
        now = self._now()
        since = now - self._settings.escalation_window_seconds
        zone, worst_case = self._usd_bound(budget.usd, call)
        spend = ",".join("?" for _ in _SPEND_STATES)
        with self._transaction(read_only=True) as connection:
            self._check_rows(connection, self._settings)
            _refuse_closed(connection)
            followups = {
                followup: max(
                    0,
                    calls * call.attempts
                    - self._job_role_spent(connection, job_id, followup, spend),
                )
                for followup, calls in (named_followups or {}).items()
            }
            needed = attempts + count_attempts + sum(followups.values())
            job_spent = self._job_spent(connection, job_id, spend)
            day_spent = self._day_spent(connection, since, spend)
            if (
                not admits(job_spent + needed, budget.max_calls_per_job)
                or not admits(day_spent + needed, budget.max_calls_per_day)
                or not admits(day_spent + needed, budget.max_calls_per_key_per_day)
                or self._escalation_errors(connection, since) >= budget.max_api_errors
                or (
                    role_cap is not None
                    and self._job_role_spent(connection, job_id, role, spend) + attempts > role_cap
                )
            ):
                return False
            if named:
                room = _window_capacity(connection, self._settings, "escalation", role)
                if room is None or attempts > room:
                    return False
                used, _roles, _errors = _window_spent(connection, self._settings)
                if not admits(used + needed, self._settings.max_successful_calls):
                    return False
                share = _share_status(connection, self._settings)
                if share is not None and needed > share.remaining:
                    return False
                for followup, demand in followups.items():
                    capacity = _window_capacity(connection, self._settings, "escalation", followup)
                    if demand and (capacity is None or demand > capacity):
                        return False
            if arm is not None:
                used, ceiling = self._windows.preview(connection, arm, self._instance_id)
                if not admits(used + arm_calls, ceiling):
                    return False
            spends, unpriced = self._usd_spends(connection, budget.usd, worst_case)
            cost = worst_case * needed / call.attempts
            status = usd_budget.evaluate_usd(budget.usd, zone, now, spends, cost, unpriced)
            return status.refusal is None and (not named or status.credit is not None)

    @staticmethod
    def _job_spent(connection: SqliteConnection, job_id: str, spend: str) -> int:
        return int(
            connection.execute(
                f"SELECT {_WEIGHT} " + _WEIGHTED_JOIN + "WHERE r.purpose='escalation' "
                f"AND r.job_id=? AND r.state IN ({spend}) "
                "AND r.call_id NOT IN (SELECT call_id FROM claude_escalation_resumed)",
                (job_id, *_SPEND_STATES),
            ).fetchone()[0]
        )

    @staticmethod
    def _escalation_errors(connection: SqliteConnection, since: float) -> int:
        held = ",".join("?" for _ in _ERROR_HELD_STATES)
        return int(
            connection.execute(
                "SELECT COUNT(*) FROM claude_call_reservations WHERE purpose='escalation' "
                f"AND (reserved_at IS NULL OR reserved_at > ?) AND state IN ({held})",
                (since, *_ERROR_HELD_STATES),
            ).fetchone()[0]
        )

    def named_sam_remaining(self) -> int:
        """Read the combined weighted window and SAM role room without reserving it."""

        return self.named_role_remaining(CLAUDE_SAM_CONCEPT_ROLE)

    def named_role_remaining(self, role: ClaudeCallRole) -> int:
        """Read the combined weighted window and one named role's room without reserving it.

        Only a role with a named admission (the SAM concept role, the decision-755 primary roles)
        has a named ceiling; any other role is refused. A profile with a window share never sees
        more room than its share has.
        """

        if role not in _NAMED_ADMISSION_ROLES:
            raise ClaudeLedgerError()
        with self._transaction() as connection:
            self._check_rows(connection, self._settings)
            capacity = _window_capacity(connection, self._settings, "escalation", role)
            share = _share_status(connection, self._settings)
        if capacity is None:
            raise ClaudeLedgerError()
        return capacity if share is None else min(capacity, share.remaining)

    def named_window_status(self) -> tuple[int, int]:
        """Read-only ``(used, ceiling)`` of a named window (decision 755, the test UI's gate).

        Only a named window with a finite total has one; a closed window (C1) is refused like a
        reservation on it, so a caller still naming the predecessor never sees room there.
        """

        settings = self._settings
        if (
            settings.reader_window is None
            or settings.named_escalation_role_limits is None
            or settings.max_successful_calls is None
        ):
            raise ClaudeLedgerError()
        with self._transaction() as connection:
            self._check_rows(connection, settings)
            _refuse_closed(connection)
            spent, _by_role, _errors = _window_spent(connection, settings)
        return spent, settings.max_successful_calls

    def dispatch(
        self, reservation: ClaudeReservation, is_active: Callable[[], bool] | None = None
    ) -> None:
        """Mark the call as sent. ``is_active`` is asked under the lock, after any wait for it."""

        with self._transaction() as connection:
            if is_active is not None and not is_active():
                raise ClaudeDispatchExpiredError()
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
            if is_active is not None and not is_active():
                raise ClaudeDispatchExpiredError()

    def settle(
        self,
        reservation: ClaudeReservation,
        state: ClaudeCallState,
        receipt: dict[str, object] | None = None,
        *,
        unsent_after_mark: bool = False,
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
            "named_edit",
            "request_sha256",
        }
        record = receipt or {}
        if (
            set(record).difference(allowed)
            or record.get("escalation_trigger", CLAUDE_ESCALATION_TRIGGERS[0])
            not in CLAUDE_ESCALATION_TRIGGERS
        ):
            raise ClaudeLedgerError()
        named = reservation.call_id.startswith(NAMED_EDIT_CALL_PREFIX)
        if named != ("named_edit" in record) or named != ("request_sha256" in record):
            raise ClaudeLedgerError()
        if named and not self._valid_named_edit_receipt(reservation, record):
            raise ClaudeLedgerError()
        raw = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
        now = self._now()
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT state, receipt_json, purpose, job_id FROM claude_call_reservations WHERE "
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
                or (
                    escalation
                    and reservation.role == CLAUDE_SAM_CONCEPT_ROLE
                    and (self._settings.reader_window is not None)
                    != (record["escalation_trigger"] == CLAUDE_NAMED_SAM_CONCEPT_TRIGGER)
                )
            ):
                raise ClaudeLedgerError()
            if row[0] in _TERMINAL_STATES:
                if row[0] != state or row[1] != raw:
                    raise ClaudeLedgerError()
                return
            # Only the dispatch owner can attest that it never entered the SDK.
            release_mark = (
                unsent_after_mark
                and escalation
                and reservation.role in CLAUDE_GUARDED_DISPATCH_ROLES
            )
            if (
                row[0] not in {"reserved", "dispatch_started"}
                or (row[0] == "dispatch_started" and state == "cancelled" and not release_mark)
                or (state == "no_response" and row[0] != "dispatch_started")
            ):
                raise ClaudeLedgerError()
            if row[2] == "ocr" and state == "cancelled":
                released = connection.execute(
                    "UPDATE ocr_windows SET used=used-1 "
                    "WHERE provider=? AND window_id=? AND used>0",
                    (CLAUDE_PROVIDER_ID, row[3]),
                )
                if released.rowcount != 1:
                    raise ClaudeLedgerError()
            connection.execute(
                "UPDATE claude_call_reservations SET state=?, receipt_json=?, settled_at=? "
                "WHERE call_id=?",
                (state, raw, now if escalation else None, reservation.call_id),
            )

    def _valid_named_edit_receipt(
        self, reservation: ClaudeReservation, record: Mapping[str, object]
    ) -> bool:
        binding = record["named_edit"]
        if not isinstance(binding, dict):
            return False
        digests = {"manifest_sha256", "original_prompt_sha256", "source_sha256", "approval_sha256"}
        keys = digests | {"slot_id", "window", "arm", "case_id"}
        arm = binding.get("arm")
        if reservation.role == "verification":
            digests |= {"candidate_sha256", "plan_sha256"}
            keys |= {
                "candidate_sha256",
                "plan_sha256",
                "round_index",
                "intake_sha256",
                "receipt_sha256",
            }
            if type(binding.get("round_index")) is not int or binding["round_index"] < 0:
                return False
            if arm == "codex":
                digests |= {"intake_sha256", "receipt_sha256"}
            elif (
                binding.get("intake_sha256") is not None
                or binding.get("receipt_sha256") is not None
            ):
                return False
        elif reservation.role not in {"planner", "audit", "reader"} or arm != "flux":
            return False
        return (
            set(binding) == keys
            and arm in {"flux", "codex"}
            and isinstance(binding.get("case_id"), str)
            and _IDENTIFIER.fullmatch(binding["case_id"]) is not None
            and binding["window"] == self._settings.reader_window
            and binding["slot_id"] == reservation.call_id
            and record["request_sha256"] == reservation.request_sha256
            and all(
                isinstance(binding[key], str) and _DIGEST.fullmatch(binding[key]) for key in digests
            )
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
        named_sam: ClaudeNamedSamAdmission | None = None,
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
            named_sam,
        )

    async def aarm_window_status(self, authorizing_decision: str) -> ArmWindowStatus | None:
        return await run_non_abandonable_thread(self.arm_window_status, authorizing_decision)

    async def aresumed_escalation_call_id(self, call_id: str) -> str:
        return await run_non_abandonable_thread(self.resumed_escalation_call_id, call_id)

    async def aexempt_interrupted_escalation_calls(self, job_id: str) -> int:
        return await run_non_abandonable_thread(self.exempt_interrupted_escalation_calls, job_id)

    async def adispatch(
        self, reservation: ClaudeReservation, is_active: Callable[[], bool] | None = None
    ) -> None:
        await run_non_abandonable_thread(self.dispatch, reservation, is_active)

    async def asettle(
        self,
        reservation: ClaudeReservation,
        state: ClaudeCallState,
        receipt: dict[str, object] | None = None,
        *,
        unsent_after_mark: bool = False,
    ) -> None:
        if unsent_after_mark:
            await run_non_abandonable_thread(
                self.settle, reservation, state, receipt, unsent_after_mark=True
            )
        else:
            await run_non_abandonable_thread(self.settle, reservation, state, receipt)


def claude_window_budget_hash(settings: ClaudeLedgerSettings) -> str:
    # Connection policy and the rolling period do not authorize a fresh evaluation budget. Under
    # a decision-687 raise this is the window's identity (base ceilings), never the raised values.
    return claude_window_identity_sha256(settings)


def _legacy_budget_settings(settings: ClaudeLedgerSettings) -> ClaudeLedgerSettings:
    ceiling_raise = settings.role_ceiling_raise
    return settings.model_copy(
        update={
            "named_escalation_role_limits": None,
            "budget_binding_migration_from_sha256": None,
            "role_ceiling_raise": None,
            "role_limits": (
                settings.role_limits if ceiling_raise is None else ceiling_raise.base.role_limits
            ),
        }
    )


# Protocol-bound name of the decision-687 append-only raise chain (additive, no schema change).
_CEILING_RAISES = "claude_ledger_ceiling_raises"


def _stored_mapping(text: object) -> dict[str, object]:
    if not isinstance(text, str):
        raise ClaudeLedgerError()
    try:
        value = loads_bounded(
            text,
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=reject_duplicate_keys,
            parse_constant=reject_constant,
        )
    except (ValueError, RecursionError):
        # Too deep, duplicate keys, a non-finite constant or not JSON: the row is unreadable.
        raise ClaudeLedgerError() from None
    if not isinstance(value, dict):
        raise ClaudeLedgerError()
    return value


Ceilings = dict[str, dict[str, int]]


def _finite_ceilings(value: object, shape: Ceilings) -> Ceilings:
    """Exactly ``shape``'s groups and roles, each a non-bool integer of at least zero."""

    if not isinstance(value, dict) or set(value) != set(shape):
        raise ClaudeLedgerError()
    parsed: Ceilings = {}
    for group, roles in shape.items():
        stored = value[group]
        if not isinstance(stored, dict) or set(stored) != set(roles):
            raise ClaudeLedgerError()
        if any(type(item) is not int or item < 0 for item in stored.values()):
            raise ClaudeLedgerError()
        parsed[group] = dict(stored)
    return parsed


def _base_ceilings(settings: ClaudeLedgerSettings) -> Ceilings | None:
    """The declared raise's identity ceilings; ``None`` when the profile declares no raise."""

    ceiling_raise = settings.role_ceiling_raise
    if ceiling_raise is None:
        return None
    base = {
        "role_limits": ceiling_raise.base.role_limits.model_dump(),
        # Decision 755 (C2): the same stripped form as every other hashed dump.
        "named_escalation_role_limits": named_limits_dump(
            ceiling_raise.base.named_escalation_role_limits, ceilings_only=True
        ),
    }
    return _finite_ceilings(
        base,
        {group: dict.fromkeys(roles, 0) for group, roles in base.items()},
    )


def _ceiling_chain(
    connection: SqliteConnection, settings: ClaudeLedgerSettings
) -> tuple[str | None, Ceilings | None]:
    """Validate the whole raise chain; return its head digest and the ceilings in force.

    Every row must extend the previous one (a linear chain from ``NULL``), bind this window's
    identity hash, carry a decision number, never lower a ceiling, record a spend inside its own
    ceilings and the total, and reproduce its own digest from its stored fields. An absent table
    is an empty chain: a ledger that was never raised is never rewritten. A chain under a profile
    that declares no raise is refused (it would hide the ceilings in force).
    """

    floor = _base_ceilings(settings)
    present = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (_CEILING_RAISES,)
    ).fetchone()
    if present is None:
        return None, floor
    rows = connection.execute(
        "SELECT raise_sha256, previous_sha256, window_budget_sha256, authorizing_decision, "
        f"ceilings_json, used_json FROM {_CEILING_RAISES} ORDER BY seq"
    ).fetchall()
    if not rows:
        return None, floor
    if floor is None:
        raise ClaudeLedgerError()
    identity = claude_window_identity_sha256(settings)
    head: str | None = None
    for digest, previous, window, decision, ceilings_json, used_json in rows:
        ceilings = _finite_ceilings(_stored_mapping(ceilings_json), floor)
        used = _stored_mapping(used_json)
        spent = used.pop("total", None)
        used_roles = _finite_ceilings(used, floor)
        pairs = [(group, role) for group, roles in floor.items() for role in roles]
        if (
            previous != head
            or window != identity
            or not isinstance(decision, str)
            or not CLAUDE_ARM_DECISION.fullmatch(decision)
            or type(spent) is not int
            or not fits_within(spent, settings.max_successful_calls)
            or any(ceilings[group][role] < floor[group][role] for group, role in pairs)
            or any(
                not fits_within(ceilings[group][role], settings.max_successful_calls)
                for group, role in pairs
            )
            or any(used_roles[group][role] > ceilings[group][role] for group, role in pairs)
            or digest
            != claude_ceiling_raise_digest(
                window_budget_sha256=identity,
                previous_raise_sha256=head,
                authorizing_decision=decision,
                ceilings=ceilings,
            )
        ):
            raise ClaudeLedgerError()
        head, floor = str(digest), ceilings
    return head, floor


def _check_window_identity(meta: dict[str, str], settings: ClaudeLedgerSettings) -> None:
    source = settings.budget_binding_migration_from_sha256
    origin = meta.get(_BUDGET_BINDING_ORIGIN)
    expected_origins = (None,) if source is None else (source, _CREATED_AT_TARGET)
    if (
        meta.get("budget_sha256") != claude_window_budget_hash(settings)
        or origin not in expected_origins
        or (
            source is not None
            and source != claude_window_budget_hash(_legacy_budget_settings(settings))
        )
    ):
        raise ClaudeLedgerError()


def _named_budget_instance(meta: dict[str, str], settings: ClaudeLedgerSettings) -> str:
    instance = meta.get("instance_id")
    if (
        not instance
        or meta.get("schema_version") != _SCHEMA_VERSION
        or meta.get("ledger_path") != normalized_ledger_path(settings.path)
    ):
        raise ClaudeLedgerError()
    return instance


def _check_budget_binding(
    connection: SqliteConnection, meta: dict[str, str], settings: ClaudeLedgerSettings
) -> None:
    """The window's identity, and a raise chain that ends in exactly the profile's record."""

    _check_window_identity(meta, settings)
    head, _ = _ceiling_chain(connection, settings)
    declared = claude_ceiling_raise_sha256(settings)
    if head == declared:
        return
    ceiling_raise = settings.role_ceiling_raise
    if ceiling_raise is not None and ceiling_raise.previous_raise_sha256 == head:
        raise ClaudeCeilingRaisePendingError()
    raise ClaudeLedgerError()


def _named_pin_path(paths: ProjectPaths, settings: ClaudeLedgerSettings) -> Path:
    # Protocol-bound witness name. The ledger path itself remains profile-selected.
    return paths.root / "runs" / f".claude-named-window-{settings.reader_window}.pin"


def _check_named_pin(
    paths: ProjectPaths, settings: ClaudeLedgerSettings, instance_id: str, *, create: bool = False
) -> None:
    """Bind a new window to one path and ledger instance within this project."""

    if settings.reader_window is None:
        return
    candidate = _named_pin_path(paths, settings)
    if settings.named_escalation_role_limits is None:
        if candidate.exists() or candidate.is_symlink():
            # A reader-only participant must still declare the expanded window's limits.
            raise ClaudeLedgerError()
        return
    path = paths.resolve(candidate, approved_directories={"runs"})
    if path != candidate:
        raise ClaudeLedgerError()
    expected = f"{instance_id}\n{normalized_ledger_path(settings.path)}\n".encode()
    if create:
        try:
            with path.open("xb") as handle:
                handle.write(expected)
            return
        except FileExistsError:
            pass
    with path.open("rb") as handle:
        if handle.read(len(expected) + 1) != expected:
            raise ClaudeLedgerError()


def _named_role_limit(settings: ClaudeLedgerSettings, role: str) -> int | None:
    limits = settings.named_escalation_role_limits
    return None if limits is None else limits.ceiling(role)


def _role_ceilings(settings: ClaudeLedgerSettings) -> dict[tuple[str, str], int | None]:
    limits = settings.named_escalation_role_limits
    ceilings: dict[tuple[str, str], int | None] = {
        ("evaluation", role): getattr(settings.role_limits, role) for role in CLAUDE_ROLES
    }
    if limits is not None:
        ceilings.update((("escalation", role), value) for role, value in limits.ceilings().items())
    return ceilings


# Protocol-bound names of the decision-1088 share tables (additive, no schema change): the share of
# each tagged call, and the append-only record of every cap a share was used with.
_CALL_SHARES = "claude_call_shares"
_SHARE_LIMITS = "claude_share_limits"


def _has_table(connection: SqliteConnection, name: str) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        is not None
    )


def _share_id(settings: ClaudeLedgerSettings) -> str | None:
    return None if settings.window_share is None else settings.window_share.share_id


def _share_used(connection: SqliteConnection, share_id: str) -> int:
    """Admitted attempts the share counts, in every state but ``cancelled``.

    An ambiguous or failed call may have been billed, so it stays counted. A tag whose reservation
    is gone means the file was altered: refuse instead of counting less.
    """

    if not _has_table(connection, _CALL_SHARES):
        return 0
    used = 0
    for stored, state, attempts in connection.execute(
        f"SELECT c.share_id, r.state, COALESCE(s.attempts, 1) FROM {_CALL_SHARES} c "
        "LEFT JOIN claude_call_reservations r ON r.call_id = c.call_id "
        "LEFT JOIN claude_escalation_spend s ON s.call_id = c.call_id"
    ).fetchall():
        if state is None or type(attempts) is not int or attempts < 1:
            raise ClaudeLedgerError()
        if stored == share_id and state != "cancelled":
            used += attempts
    return used


def _share_status(
    connection: SqliteConnection | None, settings: ClaudeLedgerSettings
) -> ClaudeShareStatus | None:
    share = settings.window_share
    if share is None:
        return None
    used = 0 if connection is None else _share_used(connection, share.share_id)
    return ClaudeShareStatus(share.share_id, share.max_calls, used)


def _admit_share(
    connection: SqliteConnection,
    settings: ClaudeLedgerSettings,
    call_id: str,
    weight: int,
    now: float,
) -> None:
    """Tag the call being reserved with the profile's share, or refuse it when the share is full.

    Runs inside the reservation's ``BEGIN IMMEDIATE`` transaction, after the window's own checks,
    so concurrent processes can never jointly pass the cap and a rollback leaves neither row. The
    id comes from the validated settings, never from a caller. The tables are created here: a
    ledger that no share profile spends is never altered.
    """

    share = settings.window_share
    if share is None:
        return
    connection.execute(
        f"CREATE TABLE IF NOT EXISTS {_CALL_SHARES} "
        "(call_id TEXT PRIMARY KEY, share_id TEXT NOT NULL)"
    )
    connection.execute(f"""CREATE TABLE IF NOT EXISTS {_SHARE_LIMITS} (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, share_id TEXT NOT NULL, event TEXT NOT NULL,
        max_calls INTEGER NOT NULL, previous_calls INTEGER, used_calls INTEGER NOT NULL,
        changed_at REAL NOT NULL)""")
    used = _share_used(connection, share.share_id)
    if type(weight) is not int or weight < 1:
        raise ClaudeLedgerError()
    if not admits(used + weight, share.max_calls):
        raise ClaudeWindowShareExhaustedError()
    row = connection.execute(
        f"SELECT max_calls FROM {_SHARE_LIMITS} WHERE share_id=? ORDER BY seq DESC LIMIT 1",
        (share.share_id,),
    ).fetchone()
    if row is None or row[0] != share.max_calls:
        connection.execute(
            f"INSERT INTO {_SHARE_LIMITS} (share_id, event, max_calls, previous_calls, "
            "used_calls, changed_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                share.share_id,
                "opened" if row is None else "changed",
                share.max_calls,
                None if row is None else row[0],
                used,
                now,
            ),
        )
    connection.execute(
        f"INSERT INTO {_CALL_SHARES} (call_id, share_id) VALUES (?, ?)", (call_id, share.share_id)
    )


def _refuse_closed(connection: SqliteConnection) -> None:
    """Decision 755 (C1): a window with a closure record admits no reservation."""

    row = connection.execute(
        "SELECT 1 FROM claude_ledger_meta WHERE key=?", (_WINDOW_CLOSED,)
    ).fetchone()
    if row is not None:
        raise ClaudeBudgetExhaustedError()


def _closure_record(value: object) -> dict[str, object]:
    if not isinstance(value, str):
        raise ClaudeLedgerError()
    try:
        record = loads_bounded(
            value,
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=reject_duplicate_keys,
            parse_constant=reject_constant,
        )
    except (ValueError, RecursionError):
        raise ClaudeLedgerError() from None
    if (
        not isinstance(record, dict)
        or set(record) != {"authorizing_decision", "budget_sha256", "spent", "closed_at"}
        or type(record["spent"]) is not int
        or record["spent"] < 0
        or not isinstance(record["budget_sha256"], str)
        or not _DIGEST.fullmatch(record["budget_sha256"])
        or not isinstance(record["authorizing_decision"], str)
        or not CLAUDE_ARM_DECISION.fullmatch(record["authorizing_decision"])
    ):
        raise ClaudeLedgerError()
    return record


def _check_predecessor_closed(paths: ProjectPaths, settings: ClaudeLedgerSettings) -> None:
    """The predecessor ledger is closed with the declared budget hash and spend (read-only)."""

    predecessor = settings.predecessor_window
    if predecessor is None:
        raise ClaudeLedgerError()
    try:
        path = paths.resolve(
            normalized_ledger_path(predecessor.ledger_path), approved_directories={"runs"}
        )
        file_identity = _ledger_file_identity(path)
        driver = SqliteDriver(settings.sqlite_policy())
        with closing(
            driver.connect(
                f"{path.as_uri()}?mode=ro",
                uri=True,
                timeout=bounded_wait(milliseconds_to_seconds(settings.busy_timeout_ms)),
            )
        ) as connection:
            if _ledger_file_identity(path) != file_identity:
                raise ClaudeLedgerError()
            meta = dict(connection.execute("SELECT key, value FROM claude_ledger_meta").fetchall())
    except ClaudeLedgerError:
        raise
    except Exception:
        # Fail closed: a missing table, driver error or bad path refuses the new window.
        raise ClaudeLedgerError() from None
    record = _closure_record(meta.get(_WINDOW_CLOSED))
    if (
        meta.get("budget_sha256") != predecessor.budget_sha256
        or record["budget_sha256"] != predecessor.budget_sha256
        or record["spent"] != predecessor.spent_at_close
        or meta.get("ledger_path") != normalized_ledger_path(predecessor.ledger_path)
    ):
        raise ClaudeLedgerError()


@dataclass(frozen=True, slots=True)
class ClaudeWindowCloseResult:
    outcome: Literal["closed", "would_close", "already_closed"]
    budget_sha256: str
    spent: int


def close_claude_window(
    paths: ProjectPaths,
    settings: ClaudeLedgerSettings,
    *,
    authorizing_decision: str,
    apply: bool,
    clock: Callable[[], float] = time.time,
) -> ClaudeWindowCloseResult:
    """Decision 755 (C1): append one closure record to an existing ledger, or dry-run it.

    One transaction (``mode=ro`` without ``apply``). The ledger's identity is checked as on every
    open (its stored budget hash must equal the profile's); a window with any in-flight row
    (``reserved`` or ``dispatch_started``) is refused, so no admitted call is stranded. The spend
    recorded is the weighted window spend the ledger itself counts. Only one meta row is
    inserted; no existing row changes and no ledger is ever created.
    """

    if (
        type(apply) is not bool
        or not isinstance(authorizing_decision, str)
        or not CLAUDE_ARM_DECISION.fullmatch(authorizing_decision)
    ):
        raise ClaudeLedgerError()
    try:
        path = paths.resolve(normalized_ledger_path(settings.path), approved_directories={"runs"})
        file_identity = _ledger_file_identity(path)
        driver = SqliteDriver(settings.sqlite_policy())
    except ClaudeLedgerError:
        raise
    except (OSError, ValueError, SqliteSetupError):
        raise ClaudeLedgerError() from None
    expected = claude_window_budget_hash(settings)
    try:
        with closing(
            driver.connect(
                f"{path.as_uri()}?mode={'rw' if apply else 'ro'}",
                uri=True,
                timeout=bounded_wait(milliseconds_to_seconds(settings.busy_timeout_ms)),
                isolation_level=None,
            )
        ) as connection:
            connection.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
            try:
                if _ledger_file_identity(path) != file_identity:
                    raise ClaudeLedgerError()
                meta = dict(connection.execute("SELECT key, value FROM claude_ledger_meta"))
                if meta.get("budget_sha256") != expected or meta.get(
                    "ledger_path"
                ) != normalized_ledger_path(settings.path):
                    raise ClaudeLedgerError()
                ClaudeCallLedger._check_rows(connection, settings)
                spent, _, _ = _window_spent(connection, settings)
                if _WINDOW_CLOSED in meta:
                    record = _closure_record(meta[_WINDOW_CLOSED])
                    if record["budget_sha256"] != expected:
                        raise ClaudeLedgerError()
                    connection.commit()
                    return ClaudeWindowCloseResult("already_closed", expected, int(spent))
                in_flight = connection.execute(
                    "SELECT 1 FROM claude_call_reservations "
                    "WHERE state IN ('reserved', 'dispatch_started') LIMIT 1"
                ).fetchone()
                if in_flight is not None:
                    raise ClaudeLedgerError()
                if apply:
                    now = clock()
                    if type(now) not in (int, float) or not math.isfinite(now):
                        raise ClaudeLedgerError()
                    record_json = json.dumps(
                        {
                            "authorizing_decision": authorizing_decision,
                            "budget_sha256": expected,
                            "spent": int(spent),
                            "closed_at": float(now),
                        },
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                    connection.execute(
                        "INSERT INTO claude_ledger_meta VALUES (?, ?)",
                        (_WINDOW_CLOSED, record_json),
                    )
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
    except ClaudeLedgerError:
        raise
    except (OSError, driver.Error, SqliteSetupError, ValueError, TypeError):
        raise ClaudeLedgerError() from None
    return ClaudeWindowCloseResult("closed" if apply else "would_close", expected, int(spent))


def _evaluation_admits(
    connection: SqliteConnection, settings: ClaudeLedgerSettings, role: ClaudeCallRole, weight: int
) -> bool:
    return _window_admits(connection, settings, "evaluation", role, weight)


def _window_admits(
    connection: SqliteConnection,
    settings: ClaudeLedgerSettings,
    purpose: ClaudeCallPurpose,
    role: ClaudeCallRole,
    weight: int,
) -> bool:
    return (
        type(weight) is int
        and weight > 0
        and admits(weight, _window_capacity(connection, settings, purpose, role))
    )


def _window_spent(
    connection: SqliteConnection, settings: ClaudeLedgerSettings
) -> tuple[int, dict[tuple[str, str], int], int]:
    """Weighted window spend: the total, per ``(purpose, role)``, and held evaluation errors."""

    expanded = settings.named_escalation_role_limits is not None
    purpose_filter = (
        "r.purpose IN ('evaluation', 'escalation')" if expanded else "r.purpose='evaluation'"
    )
    rows = connection.execute(_WINDOW_COUNTERS + "WHERE " + purpose_filter).fetchall()
    spent = errors_held = 0
    by_role: dict[tuple[str, str], int] = {}
    for stored_purpose, stored_role, state, attempts in rows:
        if type(attempts) is not int or attempts < 1:
            raise ClaudeLedgerError()
        if stored_purpose == "evaluation" and state in _ERROR_HELD_STATES:
            errors_held += 1
        if state in _SPEND_STATES or (
            state == "api_error"
            and settings.reader_window is not None
            and (stored_purpose == "escalation" or stored_role == "reader")
        ):
            spent += attempts
            key = (str(stored_purpose), str(stored_role))
            by_role[key] = by_role.get(key, 0) + attempts
    return spent, by_role, errors_held


def _window_capacity(
    connection: SqliteConnection,
    settings: ClaudeLedgerSettings,
    purpose: ClaudeCallPurpose,
    role: ClaudeCallRole,
) -> int | None:
    expanded = settings.named_escalation_role_limits is not None
    role_limit = (
        getattr(settings.role_limits, role)
        if purpose == "evaluation"
        else _named_role_limit(settings, role)
    )
    if (settings.reader_window is not None and role_limit is None) or (
        expanded and settings.max_successful_calls is None
    ):
        return 0
    spent, by_role, errors_held = _window_spent(connection, settings)
    role_spent = by_role.get((purpose, role), 0)
    if purpose == "evaluation" and errors_held >= settings.max_api_errors:
        return 0
    capacities = (
        remaining(spent, settings.max_successful_calls),
        remaining(role_spent, role_limit),
    )
    return min((capacity for capacity in capacities if capacity is not None), default=None)


def require_store_transfer_window(
    paths: ProjectPaths, settings: ClaudeLedgerSettings, *, attempts: int
) -> None:
    """Check the configured reader grant without creating a ledger or reserving a call."""
    if settings.reader_window is None:
        return
    try:
        path = paths.resolve(normalized_ledger_path(settings.path), approved_directories={"runs"})
        if not path.is_file():
            raise StoreTransferWindowError("store_transfer_window_missing")
        driver = SqliteDriver(settings.sqlite_policy())
    except (OSError, ValueError, SqliteSetupError) as error:
        raise StoreTransferWindowError("store_transfer_window_unreadable") from error
    try:
        file_identity = _ledger_file_identity(path)
        with closing(
            driver.connect(
                f"{path.as_uri()}?mode=ro",
                uri=True,
                timeout=bounded_wait(milliseconds_to_seconds(settings.busy_timeout_ms)),
            )
        ) as connection:
            connection.execute("BEGIN")
            if _ledger_file_identity(path) != file_identity:
                raise ClaudeLedgerError()
            meta = dict(connection.execute("SELECT key, value FROM claude_ledger_meta").fetchall())
            instance = _named_budget_instance(meta, settings)
            _check_budget_binding(connection, meta, settings)
            _check_named_pin(paths, settings, instance)
            ClaudeCallLedger._check_rows(connection, settings)
            share = _share_status(connection, settings)
            if not _evaluation_admits(connection, settings, "reader", attempts) or (
                share is not None and attempts > share.remaining
            ):
                raise StoreTransferWindowError("store_transfer_window_spent")
    except ClaudeCeilingRaisePendingError as error:
        # Decision 687: the profile declares the next raise; the operator has not applied it.
        raise StoreTransferWindowError("store_transfer_window_raise_pending") from error
    except (OSError, ClaudeLedgerError, driver.Error, ValueError, TypeError, KeyError) as error:
        # A malformed stored row (a counter or metadata value that does not parse) is as
        # unreadable as a driver error: callers catch only the named window error.
        raise StoreTransferWindowError("store_transfer_window_unreadable") from error


def raise_role_ceilings(
    paths: ProjectPaths,
    settings: ClaudeLedgerSettings,
    *,
    apply: bool,
    clock: Callable[[], float] = time.time,
) -> ClaudeCeilingRaiseResult:
    """Append the profile's decision-687 raise to an existing named window, or dry-run it.

    One ``BEGIN IMMEDIATE`` transaction (``mode=ro`` without ``apply``): the window identity,
    path pin and rows are checked as on every open; the profile's record must be the chain head
    (``unchanged``) or extend it (else ``ClaudeCeilingRaiseStaleError``), and every ceiling must
    hold its head value and its spent calls. Only the raise table is written; meta, reservations
    and call limits are never touched, and no ledger is ever created.
    """

    ceiling_raise = settings.role_ceiling_raise
    declared = claude_ceiling_raise_sha256(settings)
    if ceiling_raise is None or declared is None or type(apply) is not bool:
        raise ClaudeLedgerError()
    try:
        path = paths.resolve(normalized_ledger_path(settings.path), approved_directories={"runs"})
        file_identity = _ledger_file_identity(path)
        driver = SqliteDriver(settings.sqlite_policy())
    except (OSError, ValueError, SqliteSetupError):
        raise ClaudeLedgerError() from None
    try:
        with closing(
            driver.connect(
                f"{path.as_uri()}?mode={'rw' if apply else 'ro'}",
                uri=True,
                timeout=bounded_wait(milliseconds_to_seconds(settings.busy_timeout_ms)),
                isolation_level=None,
            )
        ) as connection:
            connection.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
            try:
                if _ledger_file_identity(path) != file_identity:
                    raise ClaudeLedgerError()
                result = _raise_in_transaction(connection, paths, settings, declared, apply, clock)
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
    except ClaudeLedgerError:
        raise
    except (OSError, driver.Error, SqliteSetupError, ValueError, TypeError, KeyError):
        # A malformed stored value (a row that does not parse) refuses like a driver error.
        raise ClaudeLedgerError() from None
    return result


def _raise_in_transaction(
    connection: SqliteConnection,
    paths: ProjectPaths,
    settings: ClaudeLedgerSettings,
    declared: str,
    apply: bool,
    clock: Callable[[], float],
) -> ClaudeCeilingRaiseResult:
    ceiling_raise = settings.role_ceiling_raise
    if ceiling_raise is None:
        raise ClaudeLedgerError()
    meta = dict(connection.execute("SELECT key, value FROM claude_ledger_meta").fetchall())
    instance = _named_budget_instance(meta, settings)
    _check_window_identity(meta, settings)
    _check_named_pin(paths, settings, instance)
    ClaudeCallLedger._check_rows(connection, settings)
    head, head_ceilings = _ceiling_chain(connection, settings)
    if head_ceilings is None:
        raise ClaudeLedgerError()
    ceilings = _finite_ceilings(claude_ledger_ceilings(settings), head_ceilings)
    spent, by_role, _ = _window_spent(connection, settings)
    purposes = {"role_limits": "evaluation", "named_escalation_role_limits": "escalation"}
    used_roles = {
        group: {role: by_role.get((purposes[group], role), 0) for role in roles}
        for group, roles in ceilings.items()
    }
    used: dict[str, object] = {"total": spent, **used_roles}
    if head == declared:
        return ClaudeCeilingRaiseResult("unchanged", declared, dict(ceilings), used)
    if ceiling_raise.previous_raise_sha256 != head:
        raise ClaudeCeilingRaiseStaleError()
    pairs = [(group, role) for group, roles in ceilings.items() for role in roles]
    if (
        not fits_within(spent, settings.max_successful_calls)
        or any(ceilings[group][role] < head_ceilings[group][role] for group, role in pairs)
        or any(ceilings[group][role] < used_roles[group][role] for group, role in pairs)
        or any(
            not fits_within(ceilings[group][role], settings.max_successful_calls)
            for group, role in pairs
        )
        or not any(ceilings[group][role] > head_ceilings[group][role] for group, role in pairs)
    ):
        raise ClaudeLedgerError()
    if not apply:
        return ClaudeCeilingRaiseResult("would_apply", declared, dict(ceilings), used)
    now = clock()
    if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
        raise ClaudeLedgerError()
    connection.execute(f"""CREATE TABLE IF NOT EXISTS {_CEILING_RAISES} (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, raise_sha256 TEXT NOT NULL UNIQUE,
        previous_sha256 TEXT, window_budget_sha256 TEXT NOT NULL,
        authorizing_decision TEXT NOT NULL, ceilings_json TEXT NOT NULL,
        used_json TEXT NOT NULL, raised_at REAL NOT NULL)""")
    connection.execute(
        f"INSERT INTO {_CEILING_RAISES} (raise_sha256, previous_sha256, window_budget_sha256, "
        "authorizing_decision, ceilings_json, used_json, raised_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            declared,
            head,
            ceiling_raise.window_budget_sha256,
            ceiling_raise.authorizing_decision,
            json.dumps(ceilings, sort_keys=True, separators=(",", ":")),
            json.dumps(used, sort_keys=True, separators=(",", ":")),
            float(now),
        ),
    )
    return ClaudeCeilingRaiseResult("applied", declared, dict(ceilings), used)


def store_transfer_window_check(resolved: ResolvedRuntimeSettings) -> Callable[[], None] | None:
    claude = getattr(resolved.settings, "claude", None)
    if (
        claude is None
        or claude.ledger.reader_window is None
        or getattr(resolved.settings, "named_edit_verification", None) is not None
    ):
        return None
    return partial(
        require_store_transfer_window,
        resolved.project_paths,
        claude.ledger,
        attempts=claude.attempts_per_call,
    )


def read_ledger_state_counts(
    path: Path, settings: ClaudeLedgerSettings, *, exclude_shares: bool = False
) -> dict[tuple[str, str], int]:
    """Read-only ``(role, state) -> rows`` of the ledger file at ``path``; empty when absent.

    ``exclude_shares`` leaves out every row a window share tagged (decision 1088): a round report
    counts its evidence with it, and the window's total spend without it.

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
        untagged = (
            f"WHERE call_id NOT IN (SELECT call_id FROM {_CALL_SHARES}) "
            if exclude_shares and _has_table(connection, _CALL_SHARES)
            else ""
        )
        rows = connection.execute(
            "SELECT role, state, COUNT(*) FROM claude_call_reservations "
            f"{untagged}GROUP BY role, state"
        ).fetchall()
    return {(str(role), str(state)): int(total) for role, state, total in rows}


def read_ledger_share_calls(path: Path, settings: ClaudeLedgerSettings) -> dict[str, str]:
    """Read-only ``call_id -> share_id`` of every tagged call; empty when there is none.

    These calls are never round evidence (decisions 1087, 1088): a report leaves out each call id
    listed here. Same driver chokepoint and ``mode=ro`` opening as ``read_ledger_state_counts``.
    """

    if not path.exists():
        return {}
    driver = SqliteDriver(settings.sqlite_policy())
    try:
        with closing(
            driver.connect(
                f"{path.as_uri()}?mode=ro",
                uri=True,
                timeout=bounded_wait(milliseconds_to_seconds(settings.busy_timeout_ms)),
            )
        ) as connection:
            if not _has_table(connection, _CALL_SHARES):
                return {}
            rows = connection.execute(f"SELECT call_id, share_id FROM {_CALL_SHARES}").fetchall()
    except driver.Error:
        raise ClaudeLedgerError() from None
    return {str(call_id): str(share_id) for call_id, share_id in rows}


def read_named_edit_counts(path: Path, settings: ClaudeLedgerSettings) -> dict[str, int]:
    """Weighted attempt states for registered edit slots, through a read-only connection."""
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
            "SELECT r.role, r.state, SUM(s.attempts) "
            + _WEIGHTED_JOIN
            + "WHERE r.purpose='evaluation' AND r.call_id LIKE ? GROUP BY r.role, r.state",
            (f"{NAMED_EDIT_CALL_PREFIX}%",),
        ).fetchall()
    return {f"{role}_{state}": int(total) for role, state, total in rows}


def read_ledger_call_ids(path: Path, settings: ClaudeLedgerSettings) -> frozenset[str]:
    """Read-only call ids the ledger file at ``path`` holds a reservation for; empty when absent.

    An operator resume uses it to tell a unit whose call the ledger already holds (a repeat of the
    id is refused before any request) from a unit that never started. Same driver chokepoint and
    ``mode=ro`` opening as ``read_ledger_state_counts``.
    """

    if not path.exists():
        return frozenset()
    driver = SqliteDriver(settings.sqlite_policy())
    try:
        with closing(
            driver.connect(
                f"{path.as_uri()}?mode=ro",
                uri=True,
                timeout=bounded_wait(milliseconds_to_seconds(settings.busy_timeout_ms)),
            )
        ) as connection:
            rows = connection.execute("SELECT call_id FROM claude_call_reservations").fetchall()
    except driver.Error:
        raise ClaudeLedgerError() from None
    return frozenset(str(call_id) for (call_id,) in rows)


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
