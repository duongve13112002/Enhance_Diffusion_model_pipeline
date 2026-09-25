"""Per-commit tokens that let a SQLite store reader detect generation reuse (ABA).

The correction store, the Gemini call ledger and the knowledge store bump a durable
``commit_generation`` counter in every write transaction and reject a read whose
generation is below the floor the process knew before the read began. A counter alone
cannot tell two commits with the same number apart: if the file is restored to an
older snapshot and later writes reach a generation this process already saw, the lost
commit would go unnoticed.

Each write therefore also inserts one immutable ``(generation, token)`` row with a
fresh random token. A process remembers the token of the highest generation it has
committed or observed. Every validation read fetches, in the same SQL statement, the
current generation, its token and the stored token at the remembered generation. A
different or missing token at a generation this process has seen proves that the
generation was reused, and the store fails closed.

The token is an internal integrity invariant, not a setting.
"""

from __future__ import annotations

import re
import secrets
import threading
from dataclasses import dataclass
from enum import StrEnum

# Protocol-bound: 16 random bytes as lowercase hex, the format of every stored token.
COMMIT_TOKEN_BYTES = 16
_COMMIT_TOKEN = re.compile(rf"^[0-9a-f]{{{COMMIT_TOKEN_BYTES * 2}}}$")


def new_commit_token() -> str:
    """Return a fresh random token for one commit."""

    return secrets.token_hex(COMMIT_TOKEN_BYTES)


def is_commit_token(value: object) -> bool:
    """Return True only for a well-formed stored token."""

    return isinstance(value, str) and _COMMIT_TOKEN.fullmatch(value) is not None


def commit_token_table_statements(table: str) -> tuple[str, ...]:
    """DDL statements for one store's immutable generation-to-token table."""

    if re.fullmatch(r"[a-z][a-z0-9_]{0,62}", table) is None:
        raise ValueError("commit token table name is invalid")
    length = COMMIT_TOKEN_BYTES * 2
    return (
        f"""
        CREATE TABLE IF NOT EXISTS {table} (
            generation INTEGER PRIMARY KEY CHECK (generation >= 0),
            token TEXT NOT NULL CHECK (length(token) = {length})
        )
        """,
        f"""
        CREATE TRIGGER IF NOT EXISTS {table}_no_update
        BEFORE UPDATE ON {table} BEGIN
            SELECT RAISE(ABORT, 'commit tokens are immutable');
        END
        """,
        f"""
        CREATE TRIGGER IF NOT EXISTS {table}_no_delete
        BEFORE DELETE ON {table} BEGIN
            SELECT RAISE(ABORT, 'commit tokens are immutable');
        END
        """,
    )


def commit_token_table_sql(table: str) -> str:
    """The same DDL as one script for ``sqlite3.Connection.executescript``."""

    return "".join(f"{statement};\n" for statement in commit_token_table_statements(table))


@dataclass(frozen=True, slots=True)
class CommitMark:
    """One commit's identity: its generation number and its random token."""

    generation: int
    token: str


class CommitCheck(StrEnum):
    """Outcome of comparing one read with what this process already knows."""

    OK = "ok"
    ROLLED_BACK = "rolled_back"
    REUSED = "reused"
    TOKEN_INVALID = "token_invalid"


class CommitHighWater:
    """Thread-safe highest commit mark this process has committed or observed."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._mark: CommitMark | None = None

    @property
    def generation(self) -> int | None:
        with self._lock:
            return None if self._mark is None else self._mark.generation

    def floor(self) -> CommitMark | None:
        """Capture the reference mark before a read starts."""

        with self._lock:
            return self._mark

    def observe(
        self,
        *,
        floor: CommitMark | None,
        generation: int,
        token: object,
        token_at_floor: object,
    ) -> CommitCheck:
        """Compare one snapshot with ``floor`` and raise the high-water mark.

        ``token`` is the stored token at ``generation`` and ``token_at_floor`` the stored
        token at ``floor.generation``, both read in the statement that read
        ``generation``. A generation below the floor is a rollback. A different or
        missing token at the floor generation is a reused generation.
        """

        if not is_commit_token(token):
            return CommitCheck.TOKEN_INVALID
        assert isinstance(token, str)
        if floor is not None:
            if generation < floor.generation:
                return CommitCheck.ROLLED_BACK
            if token_at_floor != floor.token:
                return CommitCheck.REUSED
        return self._raise_to(CommitMark(generation, token))

    def record_committed(self, generation: int, token: str) -> CommitCheck:
        """Raise the mark after this process's own durable commit."""

        if not is_commit_token(token):
            return CommitCheck.TOKEN_INVALID
        return self._raise_to(CommitMark(generation, token))

    def _raise_to(self, mark: CommitMark) -> CommitCheck:
        with self._lock:
            current = self._mark
            if current is None or mark.generation > current.generation:
                self._mark = mark
            elif mark.generation == current.generation and mark.token != current.token:
                return CommitCheck.REUSED
        return CommitCheck.OK


__all__ = [
    "COMMIT_TOKEN_BYTES",
    "CommitCheck",
    "CommitHighWater",
    "CommitMark",
    "commit_token_table_sql",
    "commit_token_table_statements",
    "is_commit_token",
    "new_commit_token",
]
