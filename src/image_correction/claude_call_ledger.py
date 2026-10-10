"""Durable single-attempt Claude budgets; in-flight/ambiguous calls consume spend."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from uuid import uuid4

from image_correction.claude_settings import CLAUDE_ROLES, ClaudeLedgerSettings, ClaudeRole
from image_correction.paths import ProjectPaths
from image_correction.resources import run_non_abandonable_thread
from image_correction.sqlite_driver import SqliteConnection, SqliteDriver

ClaudeCallState = Literal[
    "reserved", "dispatch_started", "succeeded", "api_error", "ambiguous", "cancelled"
]
# Protocol-bound states count conservatively across restarts without stealing active leases.
_SPEND_STATES = ("reserved", "dispatch_started", "succeeded", "ambiguous")
_ERROR_HELD_STATES = ("reserved", "dispatch_started", "api_error")
_TERMINAL_STATES = frozenset({"succeeded", "api_error", "ambiguous", "cancelled"})
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")


class ClaudeLedgerError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Claude call ledger refused the operation")


class ClaudeBudgetExhaustedError(ClaudeLedgerError):
    """A spend, role or API-error ceiling cannot admit another dispatch."""


@dataclass(frozen=True, slots=True)
class ClaudeReservation:
    call_id: str
    request_sha256: str
    role: ClaudeRole
    commit_token: str


class ClaudeCallLedger:
    """SQLite ACID reservations, with one connection per owned operation."""

    def __init__(self, paths: ProjectPaths, settings: ClaudeLedgerSettings) -> None:
        self._paths = paths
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
        self._file_identity = self._identity(self._path)

    def __repr__(self) -> str:
        return "ClaudeCallLedger(path=<project-local>, credentials=<none>)"

    @staticmethod
    def _identity(path: Path) -> tuple[int, int]:
        info = path.stat()
        return info.st_dev, info.st_ino

    def _budget_hash(self) -> str:
        # Connection policy is operational, not a budget reset authority. Preserve
        # the pre-driver-selection hash so changing drivers cannot reset history.
        value = self._settings.model_dump(
            exclude={
                "path",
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
                    self._path, timeout=self._settings.busy_timeout_ms / 1000, isolation_level=None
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

    def reserve(self, call_id: str, request_sha256: str, role: ClaudeRole) -> ClaudeReservation:
        if (
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,255}", call_id)
            or not _DIGEST.fullmatch(request_sha256)
            or role not in CLAUDE_ROLES
        ):
            raise ClaudeLedgerError()
        with self._transaction() as connection:
            existing = connection.execute(
                "SELECT 1 FROM claude_call_reservations WHERE call_id=?", (call_id,)
            ).fetchone()
            if existing is not None:
                # No duplicate caller can reacquire an existing transport authorization.
                raise ClaudeLedgerError()
            rows = connection.execute("SELECT role, state FROM claude_call_reservations").fetchall()
            if any(
                state not in (*_SPEND_STATES, "api_error", "cancelled")
                or stored_role not in CLAUDE_ROLES
                for stored_role, state in rows
            ):
                raise ClaudeLedgerError()
            spent = sum(state in _SPEND_STATES for _, state in rows)
            errors_held = sum(state in _ERROR_HELD_STATES for _, state in rows)
            role_spent = sum(
                state in _SPEND_STATES and stored_role == role for stored_role, state in rows
            )
            if (
                spent >= self._settings.max_successful_calls
                or errors_held >= self._settings.max_api_errors
                or role_spent >= getattr(self._settings.role_limits, role)
            ):
                raise ClaudeBudgetExhaustedError()
            reservation = ClaudeReservation(call_id, request_sha256, role, uuid4().hex)
            connection.execute(
                "INSERT INTO claude_call_reservations (call_id, request_sha256, role, "
                "commit_token, state) VALUES (?, ?, ?, ?, 'reserved')",
                (call_id, request_sha256, role, reservation.commit_token),
            )
            return reservation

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
            "prompt_sha256",
            "snapshot_sha256",
        }
        record = receipt or {}
        if set(record).difference(allowed):
            raise ClaudeLedgerError()
        raw = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._transaction() as connection:
            row = connection.execute(
                "SELECT state, receipt_json FROM claude_call_reservations WHERE call_id=? AND "
                "request_sha256=? AND role=? AND commit_token=?",
                (
                    reservation.call_id,
                    reservation.request_sha256,
                    reservation.role,
                    reservation.commit_token,
                ),
            ).fetchone()
            if row is None:
                raise ClaudeLedgerError()
            if row[0] in _TERMINAL_STATES:
                if row[0] != state or row[1] != raw:
                    raise ClaudeLedgerError()
                return
            if row[0] not in {"reserved", "dispatch_started"} or (
                row[0] == "dispatch_started" and state == "cancelled"
            ):
                raise ClaudeLedgerError()
            connection.execute(
                "UPDATE claude_call_reservations SET state=?, receipt_json=? WHERE call_id=?",
                (state, raw, reservation.call_id),
            )

    def counts(self) -> dict[str, int]:
        with self._transaction() as connection:
            rows = connection.execute("SELECT state FROM claude_call_reservations").fetchall()
        return {
            "successful": sum(state == "succeeded" for (state,) in rows),
            "ambiguous": sum(state == "ambiguous" for (state,) in rows),
            "in_flight": sum(state in {"reserved", "dispatch_started"} for (state,) in rows),
            "api_errors": sum(state == "api_error" for (state,) in rows),
            "cancelled": sum(state == "cancelled" for (state,) in rows),
            "consumed_or_held": sum(state in _SPEND_STATES for (state,) in rows),
        }

    async def areserve(
        self, call_id: str, request_sha256: str, role: ClaudeRole
    ) -> ClaudeReservation:
        return await run_non_abandonable_thread(self.reserve, call_id, request_sha256, role)

    async def adispatch(self, reservation: ClaudeReservation) -> None:
        await run_non_abandonable_thread(self.dispatch, reservation)

    async def asettle(
        self,
        reservation: ClaudeReservation,
        state: ClaudeCallState,
        receipt: dict[str, object] | None = None,
    ) -> None:
        await run_non_abandonable_thread(self.settle, reservation, state, receipt)
