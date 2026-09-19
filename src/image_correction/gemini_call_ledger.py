"""Durable, redacted accounting for bounded Gemini logical calls."""

from __future__ import annotations

import asyncio
import hashlib
import sqlite3
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from image_correction.paths import ProjectPathError, resolve_project_path, resolve_project_root

GEMINI_IMAGE_EDIT_CALL_LIMIT = 5
GEMINI_PLANNER_CALL_LIMIT = 3


class GeminiCallRole(StrEnum):
    """The independently capped Gemini operations sharing one project ledger."""

    IMAGE_EDIT = "image_edit"
    PLANNER = "planner"


class GeminiCallLedgerError(RuntimeError):
    """Raised when durable Gemini accounting cannot safely proceed."""


class GeminiBudgetExhaustedError(GeminiCallLedgerError):
    """Raised before network work when a role has reached its hard ceiling."""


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

    _SCHEMA_VERSION = 1
    _TERMINAL_STATES = frozenset({"completed", "failed", "timed_out", "cancelled"})

    def __init__(
        self,
        project_root: str | Path,
        path: str | Path,
        *,
        image_edit_limit: int = GEMINI_IMAGE_EDIT_CALL_LIMIT,
        planner_limit: int = GEMINI_PLANNER_CALL_LIMIT,
    ) -> None:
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
        self._limits = {
            GeminiCallRole.IMAGE_EDIT: self._validate_limit(
                image_edit_limit,
                GEMINI_IMAGE_EDIT_CALL_LIMIT,
                "image-edit",
            ),
            GeminiCallRole.PLANNER: self._validate_limit(
                planner_limit,
                GEMINI_PLANNER_CALL_LIMIT,
                "planner",
            ),
        }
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
        self._initialize()

    @property
    def path(self) -> Path:
        """Return the absolute project-owned ledger path."""

        return self._path

    def limit_for(self, role: GeminiCallRole) -> int:
        """Return one role's validated hard ceiling."""

        return self._limits[self._validate_role(role)]

    async def used(self, role: GeminiCallRole) -> int:
        """Return durable reservations, including ambiguous dispatches."""

        return await asyncio.to_thread(self._used_sync, self._validate_role(role))

    async def reserve(
        self,
        role: GeminiCallRole,
        logical_call_id: str,
    ) -> GeminiCallReservation:
        """Atomically reserve a role slot or return its prior idempotent record."""

        validated_role = self._validate_role(role)
        logical_call_sha256 = _logical_call_sha256(logical_call_id)
        return await asyncio.to_thread(
            self._reserve_sync,
            validated_role,
            logical_call_sha256,
        )

    async def claim_transport_attempt(self, reservation: GeminiCallReservation) -> bool:
        """Atomically claim the only allowed transport attempt for a reservation.

        A crash after this transition is deliberately fail-closed: a later
        process cannot know whether the provider received the request, so it
        must not submit another billable transport attempt.
        """

        if not isinstance(reservation, GeminiCallReservation):
            raise TypeError("reservation must be a GeminiCallReservation")
        return await asyncio.to_thread(self._claim_transport_attempt_sync, reservation)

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
        await asyncio.to_thread(self._settle_sync, reservation, outcome)

    @staticmethod
    def _validate_limit(value: int, maximum: int, label: str) -> int:
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError(f"Gemini {label} limit must be between one and {maximum}")
        return value

    @staticmethod
    def _validate_role(role: GeminiCallRole) -> GeminiCallRole:
        if not isinstance(role, GeminiCallRole):
            raise TypeError("role must be a GeminiCallRole")
        return role

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._path, timeout=5.0, isolation_level=None)
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS gemini_call_reservations (
                        role TEXT NOT NULL,
                        logical_call_sha256 TEXT NOT NULL,
                        sequence_number INTEGER NOT NULL,
                        state TEXT NOT NULL,
                        PRIMARY KEY (role, logical_call_sha256),
                        UNIQUE (role, sequence_number)
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS gemini_call_ledger_meta (
                        schema_version INTEGER PRIMARY KEY
                    )
                    """
                )
                rows = connection.execute(
                    "SELECT schema_version FROM gemini_call_ledger_meta"
                ).fetchall()
                if not rows:
                    connection.execute(
                        "INSERT INTO gemini_call_ledger_meta (schema_version) VALUES (?)",
                        (self._SCHEMA_VERSION,),
                    )
                elif rows != [(self._SCHEMA_VERSION,)]:
                    raise GeminiCallLedgerError("Gemini call ledger schema is incompatible")
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def _used_sync(self, role: GeminiCallRole) -> int:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) FROM gemini_call_reservations WHERE role = ?",
                (role.value,),
            ).fetchone()
        if row is None:
            raise GeminiCallLedgerError("Gemini call ledger count is unavailable")
        return int(row[0])

    def _reserve_sync(
        self,
        role: GeminiCallRole,
        logical_call_sha256: str,
    ) -> GeminiCallReservation:
        with self._connect() as connection:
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
                    connection.execute("COMMIT")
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
                if sequence_number > self.limit_for(role):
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
                connection.execute("COMMIT")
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

    def _claim_transport_attempt_sync(self, reservation: GeminiCallReservation) -> bool:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                changed = connection.execute(
                    """
                    UPDATE gemini_call_reservations
                    SET state = 'dispatch_started'
                    WHERE role = ? AND logical_call_sha256 = ? AND state = 'reserved'
                    """,
                    (reservation.role.value, reservation.logical_call_sha256),
                ).rowcount
                connection.execute("COMMIT")
                return changed == 1
            except BaseException:
                connection.execute("ROLLBACK")
                raise

    def _settle_sync(self, reservation: GeminiCallReservation, outcome: str) -> None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    """
                    UPDATE gemini_call_reservations
                    SET state = ?
                    WHERE role = ? AND logical_call_sha256 = ? AND state = 'dispatch_started'
                    """,
                    (outcome, reservation.role.value, reservation.logical_call_sha256),
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise


def _logical_call_sha256(logical_call_id: str) -> str:
    if not isinstance(logical_call_id, str) or not logical_call_id or len(logical_call_id) > 512:
        raise ValueError("Gemini logical call identifier is invalid")
    return hashlib.sha256(logical_call_id.encode("utf-8")).hexdigest()
