"""The call window of a pre-registered VLM arm, counted in a provider's own SQLite ledger.

Decision 412 gave the Haiku arm one window per authorizing decision; decision 456 gives every
paid provider the same control. The window rows, the limit history and the witness file are
provider-neutral, so the Claude ledger and the Gemini VLM ledger share this store and each names
its own tables (``WindowTables``), reservation table and error types. Nothing here knows a
provider, a role or a price. All methods run inside the caller's ``BEGIN IMMEDIATE`` transaction,
so two processes can never jointly exceed a window.

The window is keyed on ``authorizing_decision``: a new ``arm_id`` never grants calls. Its limit is
the profile's (decisions 315, 457): an integer of at least one or ``None`` for no limit; every call
is counted either way, and every change of the limit is appended to the history with the digests of
the profile's limit table and of the pinned job manifest. A witness file beside the ledger records
the window's id, the ledger's identity and the admissions made, so a deleted or older ledger copy
cannot reopen a spent window.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Protocol

from image_correction.call_limits import admits, limit_label, valid_limit
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.sqlite_driver import SqliteConnection

# Artifact-bound size of the witness (one compact object of four fields); a larger file is not
# ours and is refused before it is read.
MAX_WITNESS_BYTES: Final = 4096
_WITNESS_KEYS: Final = frozenset(
    {"authorizing_decision", "arm_id", "ledger_instance_id", "admitted"}
)


class WindowAdmission(Protocol):
    """What the store reads of a call's window (``ClaudeArmAdmission`` and the Gemini one)."""

    @property
    def authorizing_decision(self) -> str: ...

    @property
    def arm_id(self) -> str: ...

    @property
    def ceiling(self) -> int | None: ...

    @property
    def limits_sha256(self) -> str: ...

    @property
    def manifest_sha256(self) -> str: ...


@dataclass(frozen=True, slots=True)
class WindowTables:
    """The four table names of one provider's ledger (code constants, never user input)."""

    windows: str
    calls: str
    limits: str
    reservations: str


class ArmWindowStore:
    """Window state over one ledger file; ``refuse`` and ``exhausted`` build the ledger's errors."""

    def __init__(
        self,
        *,
        tables: WindowTables,
        ledger_path: Path,
        refuse: Callable[[], Exception],
        exhausted: Callable[[], Exception],
        storage_bound: int,
    ) -> None:
        self._tables = tables
        self._path = ledger_path
        self._refuse = refuse
        self._exhausted = exhausted
        self._storage_bound = storage_bound

    def used(self, connection: SqliteConnection, authorizing_decision: str) -> int:
        """Calls charged to the decision's window; no time clause, so a clock step is harmless."""

        t = self._tables
        return int(
            connection.execute(
                f"SELECT COUNT(*) FROM {t.calls} c JOIN {t.reservations} r "
                "ON r.call_id = c.call_id WHERE c.authorizing_decision=? "
                "AND r.state != 'cancelled'",
                (authorizing_decision,),
            ).fetchone()[0]
        )

    def admitted(self, connection: SqliteConnection, authorizing_decision: str) -> int:
        """Every admission ever made under the decision, whatever its state."""

        return int(
            connection.execute(
                f"SELECT COUNT(*) FROM {self._tables.calls} WHERE authorizing_decision=?",
                (authorizing_decision,),
            ).fetchone()[0]
        )

    def current_limit(
        self, connection: SqliteConnection, authorizing_decision: str, opening_ceiling: int
    ) -> int | None:
        """The window's limit in force: the latest history row, else the opening ceiling.

        A window opened before limits were profile values has no history row; its ``ceiling``
        column is the limit it was opened with. ``None`` is no limit.
        """

        row = connection.execute(
            f"SELECT limit_calls FROM {self._tables.limits} WHERE authorizing_decision=? "
            "ORDER BY seq DESC LIMIT 1",
            (authorizing_decision,),
        ).fetchone()
        stored = opening_ceiling if row is None else row[0]
        if not valid_limit(stored):
            raise self._refuse()
        return None if stored is None else int(stored)

    def append_limit(
        self,
        connection: SqliteConnection,
        arm: WindowAdmission,
        *,
        event: str,
        previous: int | None,
        used: int,
        now: float,
    ) -> None:
        connection.execute(
            f"INSERT INTO {self._tables.limits} (authorizing_decision, event, limit_calls, "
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

    def witness_path(self, authorizing_decision: str) -> Path:
        return self._path.with_name(f"{self._path.name}.arm-{authorizing_decision}.witness")

    def check_witness(self, arm: WindowAdmission, admitted: int, instance_id: str | None) -> None:
        """Refuse a ledger that is behind the witness file written after each admission.

        The witness lives beside the ledger and records the window's id, this ledger's identity
        and the admissions made. A deleted or replaced ledger (new identity, no window) or an
        older copy restored over it (fewer admissions) is then refused instead of opening a fresh
        window. A witness that is absent is accepted (the ledger is the authority); deleting
        the ledger and its witness together is not detectable here. Deleting only the witness
        reopens the window too: a second ledger file beside it then finds no witness for
        ``refuse_foreign_witness`` to see, and for a legacy decision (a manifest that binds no
        ledger file) nothing else stops it. A new window is bound to its ledger file by the
        current manifest schema. The second ledger's own rows cannot show the first window, so no
        in-ledger check closes this; it is an accepted residual (decisions 457, 461).
        """

        witness = self.witness_path(arm.authorizing_decision)
        try:
            if not witness.exists():
                return
            if witness.stat().st_size > MAX_WITNESS_BYTES:
                raise self._refuse()
            raw = witness.read_text(encoding="utf-8")
        except OSError:
            raise self._refuse() from None
        try:
            record = loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)
        except ValueError:
            raise self._refuse() from None
        if (
            not isinstance(record, dict)
            or set(record) != _WITNESS_KEYS
            or record["authorizing_decision"] != arm.authorizing_decision
            or record["arm_id"] != arm.arm_id
            or record["ledger_instance_id"] != instance_id
            or type(record["admitted"]) is not int
            or admitted < record["admitted"]
        ):
            raise self._refuse()

    def refuse_foreign_witness(self, authorizing_decision: str) -> None:
        """Refuse to open the decision's window when another ledger file already counted it.

        A window is counted in one ledger file. A witness for the same decision beside a different
        ledger name means a window was opened there, so this file would start a second, empty one
        and let the limit be spent twice. Only the ledger's own directory is searched, and only
        while the witness exists; a ledger in another directory, or beside a deleted witness, is
        caught by the path the manifest binds, not here.
        """

        own = self.witness_path(authorizing_decision)
        try:
            for other in self._path.parent.glob(f"*.arm-{authorizing_decision}.witness"):
                if other.name != own.name and not (own.exists() and os.path.samefile(other, own)):
                    raise self._refuse()
        except OSError:
            raise self._refuse() from None

    def write_witness(self, arm: WindowAdmission, admitted: int, instance_id: str | None) -> None:
        """Record the admissions made so far (called inside the reservation's transaction)."""

        witness = self.witness_path(arm.authorizing_decision)
        scratch = witness.with_name(witness.name + ".tmp")
        record = {
            "authorizing_decision": arm.authorizing_decision,
            "arm_id": arm.arm_id,
            "ledger_instance_id": instance_id,
            "admitted": admitted,
        }
        try:
            scratch.write_text(json.dumps(record, sort_keys=True), encoding="utf-8", newline="\n")
            os.replace(scratch, witness)
        except OSError:
            raise self._refuse() from None

    def admit(
        self,
        connection: SqliteConnection,
        arm: WindowAdmission,
        now: float,
        instance_id: str | None,
    ) -> int | None:
        """Open the decision's window on first use, bind it, and refuse when it is spent.

        A different limit for an open window keeps the window id and its count and is appended to
        the limit history with the profile's limit-table digest and the pinned manifest digest.
        Returns the limit in force (``None`` for no limit); the calls are counted whatever it is.
        """

        t = self._tables
        decision = arm.authorizing_decision
        self.check_witness(arm, self.admitted(connection, decision), instance_id)
        row = connection.execute(
            f"SELECT arm_id, ceiling FROM {t.windows} WHERE authorizing_decision=?",
            (decision,),
        ).fetchone()
        if row is None:
            if connection.execute(
                f"SELECT 1 FROM {t.windows} WHERE arm_id=?", (arm.arm_id,)
            ).fetchone():
                raise self._refuse()
            self.refuse_foreign_witness(decision)
            # The legacy column is NOT NULL, so "no limit" opens at the storage bound; the
            # history row below holds the real value (NULL).
            opening = self._storage_bound if arm.ceiling is None else arm.ceiling
            connection.execute(
                f"INSERT INTO {t.windows} (authorizing_decision, arm_id, ceiling, opened_at) "
                "VALUES (?, ?, ?, ?)",
                (decision, arm.arm_id, opening, now),
            )
            self.append_limit(connection, arm, event="opened", previous=None, used=0, now=now)
            current = arm.ceiling
        elif row[0] != arm.arm_id:
            # A second window under one decision grants nothing.
            raise self._refuse()
        else:
            current = self.current_limit(connection, decision, int(row[1]))
            if current != arm.ceiling:
                self.append_limit(
                    connection,
                    arm,
                    event="changed",
                    previous=current,
                    used=self.used(connection, decision),
                    now=now,
                )
                current = arm.ceiling
        if not admits(self.used(connection, decision) + 1, current):
            raise self._exhausted()
        return current

    def status(
        self, connection: SqliteConnection, authorizing_decision: str
    ) -> tuple[str, int | None, int] | None:
        """Read-only: the window's id, limit in force and counted calls (``None`` before use)."""

        row = connection.execute(
            f"SELECT arm_id, ceiling FROM {self._tables.windows} WHERE authorizing_decision=?",
            (authorizing_decision,),
        ).fetchone()
        if row is None:
            return None
        return (
            str(row[0]),
            self.current_limit(connection, authorizing_decision, int(row[1])),
            self.used(connection, authorizing_decision),
        )

    def preview(
        self, connection: SqliteConnection | None, arm: WindowAdmission, instance_id: str | None
    ) -> tuple[int, int | None]:
        """Read the granted window without opening it or recording a limit change."""
        decision = arm.authorizing_decision
        admitted = 0 if connection is None else self.admitted(connection, decision)
        self.check_witness(arm, admitted, instance_id)
        row = None if connection is None else self.status(connection, decision)
        if row is None:
            if (
                connection is not None
                and connection.execute(
                    f"SELECT 1 FROM {self._tables.windows} WHERE arm_id=?", (arm.arm_id,)
                ).fetchone()
            ):
                raise self._refuse()
            self.refuse_foreign_witness(decision)
            return 0, arm.ceiling
        arm_id, ceiling, used = row
        if arm_id != arm.arm_id or ceiling != arm.ceiling:
            raise self._refuse()
        return used, ceiling

    def history(
        self, connection: SqliteConnection, authorizing_decision: str
    ) -> list[dict[str, object]]:
        """Read-only: every limit the window was opened or changed to, oldest first."""

        rows = connection.execute(
            "SELECT event, limit_calls, previous_calls, used_calls, changed_at, "
            f"profile_limits_sha256, manifest_sha256 FROM {self._tables.limits} "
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

    def create_tables(self, connection: SqliteConnection) -> None:
        """Create the window tables (additive, idempotent); the caller owns the reservations."""

        t = self._tables
        connection.execute(f"""CREATE TABLE IF NOT EXISTS {t.windows} (
            authorizing_decision TEXT PRIMARY KEY, arm_id TEXT NOT NULL UNIQUE,
            ceiling INTEGER NOT NULL, opened_at REAL NOT NULL)""")
        connection.execute(f"""CREATE TABLE IF NOT EXISTS {t.calls} (
            call_id TEXT PRIMARY KEY, authorizing_decision TEXT NOT NULL)""")
        connection.execute(f"""CREATE TABLE IF NOT EXISTS {t.limits} (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, authorizing_decision TEXT NOT NULL,
            event TEXT NOT NULL, limit_calls INTEGER, previous_calls INTEGER,
            used_calls INTEGER NOT NULL, changed_at REAL NOT NULL,
            profile_limits_sha256 TEXT NOT NULL, manifest_sha256 TEXT NOT NULL)""")


__all__ = [
    "MAX_WITNESS_BYTES",
    "ArmWindowStore",
    "WindowAdmission",
    "WindowTables",
]
