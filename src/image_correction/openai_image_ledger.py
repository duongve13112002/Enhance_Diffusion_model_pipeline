"""The paid window of the OpenAI Images backend: one committed row per image on the wire.

The window has its own SQLite file, tables and decision pin, so no image call touches the VLM
window of the same provider. The first open fixes the decision, caps and job manifest. A row is
committed before its request is sent and is never returned, whatever happens afterwards.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final
from uuid import uuid4

from .arm_window_store import ArmWindowStore, WindowTables
from .call_limits import CALL_LIMIT_STORAGE_BOUND
from .openai_image_settings import ImageGrant, OpenAIImageSettings
from .openai_vlm_ledger import LedgerError, require_openai_spend_root
from .paths import ProjectPaths, _without_extended_drive_prefix
from .sqlite_driver import SqliteConnection, SqliteDriver, sqlite_ledger_file_identity
from .wait_limits import bounded_wait, milliseconds_to_seconds

# Artifact-bound layout of the ledger file (``PRAGMA user_version``).
_LAYOUT: Final = 1
_ROOTS: Final = frozenset({"runs", ".tmp"})


class WindowExhaustedError(LedgerError):
    """The window holds no further image call."""


class JobCapError(LedgerError):
    """The parent job has used its image calls."""


class DuplicateAttemptError(LedgerError):
    """The job already owns this attempt, so sending it again could pay twice."""


class DispatchDeadlineError(LedgerError):
    """The deadline passed while the ledger lock was awaited. Nothing was debited."""


@dataclass(frozen=True, slots=True)
class _Admission:
    authorizing_decision: str
    arm_id: str
    ceiling: int
    limits_sha256: str
    manifest_sha256: str


class OpenAIImageLedger:
    """Debits of one immutable image window.

    Opening the file with another decision, cap or manifest is refused. The per-job cap counts
    every attempt of the parent job: each leg, each retry and each selected model.
    """

    def __init__(self, paths: ProjectPaths, settings: OpenAIImageSettings) -> None:
        require_openai_spend_root(paths)
        self.settings = settings
        self.jobs: Mapping[tuple[str, str], ImageGrant] = settings.resolve_grants(paths)
        self._paths = paths
        window = settings.window
        caps = window.model_dump(mode="json", exclude={"job_manifest_path", "job_manifest_sha256"})
        self._arm = _Admission(
            window.authorizing_decision,
            window.arm_id,
            window.max_calls,
            hashlib.sha256(json.dumps(caps, sort_keys=True).encode()).hexdigest(),
            window.job_manifest_sha256,
        )
        self._driver = SqliteDriver(settings.ledger.sqlite_policy())
        self._exact(settings.ledger.path, _ROOTS).parent.mkdir(exist_ok=True, parents=True)
        self.path = self._exact(settings.ledger.path, _ROOTS)
        # One pin per decision, whatever ledger path a later profile names.
        self._anchor_name = f"runs/openai-image-{window.authorizing_decision}.window"
        self._exact(self._anchor_name, {"runs"}).parent.mkdir(exist_ok=True, parents=True)
        self._anchor = self._exact(self._anchor_name, {"runs"})
        self._parent = self._identity(self.path.parent)
        self._file: tuple[int, int] | None = None
        self._opened = False
        self._store = ArmWindowStore(
            tables=WindowTables(
                "openai_image_windows",
                "openai_image_calls",
                "openai_image_limits",
                "openai_image_attempts",
            ),
            ledger_path=self.path,
            refuse=LedgerError,
            exhausted=WindowExhaustedError,
            storage_bound=CALL_LIMIT_STORAGE_BOUND,
        )
        with self._transaction() as db:
            self._file = sqlite_ledger_file_identity(self.path)
            if not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                self._create(db)
            if db.execute("PRAGMA user_version").fetchone()[0] != _LAYOUT:
                raise LedgerError("the OpenAI image ledger has another layout")
            rows = db.execute("SELECT instance FROM openai_image_grant").fetchall()
            if len(rows) != 1:
                raise LedgerError()
            self._instance = str(rows[0][0])
            self._pin = (
                f"{self.path.as_uri()} {self._instance} {self._arm.manifest_sha256}".encode()
            )
            self._check(db, bound=self._anchor.exists())
        # Pin the decision only after the ledger is verified and committed, so a refused open
        # leaves nothing behind that would refuse the right file later.
        with self._transaction() as db:
            self._check(db, bound=False)
            try:
                with self._anchor.open("xb") as stream:
                    stream.write(self._pin)
                    stream.flush()
            except FileExistsError:
                pass
            self._check(db)
        self._opened = True

    def _create(self, db: SqliteConnection) -> None:
        db.execute(f"PRAGMA user_version={_LAYOUT}")
        self._store.create_tables(db)
        db.execute(
            "CREATE TABLE openai_image_grant (instance TEXT, grant_hash TEXT, manifest TEXT)"
        )
        db.execute(
            "INSERT INTO openai_image_grant VALUES (?,?,?)",
            (uuid4().hex, self._arm.limits_sha256, self._arm.manifest_sha256),
        )
        db.execute("""CREATE TABLE openai_image_attempts (
            call_id TEXT PRIMARY KEY, job TEXT NOT NULL, parent TEXT NOT NULL,
            ordinal INTEGER NOT NULL, operation TEXT NOT NULL, model TEXT NOT NULL,
            profile_sha256 TEXT NOT NULL, request_sha256 TEXT NOT NULL, state TEXT NOT NULL,
            outcome TEXT, response_sha256 TEXT, candidate_sha256 TEXT,
            UNIQUE(job, ordinal))""")

    def _exact(self, name: str, roots: frozenset[str] | set[str]) -> Path:
        """Resolve ``name`` and refuse it when a link leads anywhere but its own spelling."""
        expected = self._paths.root / name
        resolved = self._paths.resolve(name, approved_directories=set(roots))
        if resolved != expected:
            # Windows can leave an extended drive prefix on a folder created meanwhile.
            resolved = Path(_without_extended_drive_prefix(resolved))
        if resolved != expected:
            raise LedgerError()
        return resolved

    @staticmethod
    def _identity(path: Path) -> tuple[int, int]:
        item = path.stat()
        return item.st_dev, item.st_ino

    @contextmanager
    def _transaction(self) -> Iterator[SqliteConnection]:
        try:
            resolved = self._exact(self.settings.ledger.path, _ROOTS)
            if resolved != self.path or self._identity(resolved.parent) != self._parent:
                raise LedgerError()
            try:
                identity = sqlite_ledger_file_identity(resolved)
            except FileNotFoundError:
                identity = None
            if self._file is not None and self._file != identity:
                raise LedgerError()
            with closing(
                self._driver.connect(
                    resolved if identity is None else f"{resolved.as_uri()}?mode=rw",
                    uri=identity is not None,
                    timeout=bounded_wait(
                        milliseconds_to_seconds(self.settings.ledger.busy_timeout_ms)
                    ),
                    isolation_level=None,
                )
            ) as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    if identity is not None and sqlite_ledger_file_identity(resolved) != identity:
                        raise LedgerError()
                    if self._opened:
                        self._check(db)
                    yield db
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
        except (OSError, self._driver.Error, ValueError, OverflowError) as error:
            if self._driver.is_busy(error):
                raise LedgerError("the OpenAI image ledger is busy, try again") from None
            raise LedgerError() from None

    def _check(self, db: SqliteConnection, *, bound: bool = True) -> None:
        arm = self._arm
        if db.execute("SELECT * FROM openai_image_grant").fetchall() != [
            (self._instance, arm.limits_sha256, arm.manifest_sha256)
        ]:
            raise LedgerError("the OpenAI image window was opened with other terms")
        if bound:
            anchor = self._exact(self._anchor_name, {"runs"})
            if anchor.is_symlink() or not anchor.is_file():
                raise LedgerError()
            with anchor.open("rb") as stream:
                if stream.read(len(self._pin) + 1) != self._pin:
                    raise LedgerError()
        count = self._store.admitted(db, arm.authorizing_decision)
        self._store.check_witness(arm, count, self._instance)
        attempts = db.execute("SELECT COUNT(*) FROM openai_image_attempts").fetchone()[0]
        if not count == attempts == self._store.used(db, arm.authorizing_decision):
            raise LedgerError()

    def remaining(self) -> int:
        with self._transaction() as db:
            used, _ = self._store.preview(db, self._arm, self._instance)
            return self._arm.ceiling - used

    def attempts(self, job_id: str) -> int:
        """Calls already debited for the job, including those of an earlier process."""
        with self._transaction() as db:
            return self._count(db, "job", job_id)

    def made(self, job_id: str, candidate_sha256: str) -> bool:
        """Whether this window holds a completed call of the job that returned this picture."""
        with self._transaction() as db:
            row = db.execute(
                "SELECT 1 FROM openai_image_attempts WHERE job=? AND candidate_sha256=? "
                "AND state='closed' AND outcome='completed'",
                (job_id, candidate_sha256),
            ).fetchone()
            return row is not None

    @staticmethod
    def _count(db: SqliteConnection, column: str, value: str) -> int:
        # ``column`` is one of two code constants.
        return int(
            db.execute(
                f"SELECT COUNT(*) FROM openai_image_attempts WHERE {column}=?", (value,)
            ).fetchone()[0]
        )

    def debit(
        self,
        call_id: str,
        grant: ImageGrant,
        *,
        ordinal: int,
        request_sha256: str,
        deadline: float,
    ) -> None:
        """Commit one image call. ``deadline`` is a ``time.monotonic`` value.

        ``ordinal`` is the number of attempts this run believes the job has made. Any other
        stored count means the job was sent before, so the call is refused, not repeated.
        """
        if self.jobs.get((grant.mode, grant.original_sha256)) != grant or not call_id:
            raise LedgerError("the OpenAI image job is not registered")
        arm = self._arm
        with self._transaction() as db:
            if time.monotonic() >= deadline:
                raise DispatchDeadlineError()
            if self._count(db, "job", grant.job_id) != ordinal:
                raise DuplicateAttemptError()
            if self._count(db, "parent", grant.parent_id) >= self.settings.window.max_calls_per_job:
                raise JobCapError()
            self._store.admit(db, arm, time.time(), self._instance)
            db.execute(
                "INSERT INTO openai_image_attempts (call_id,job,parent,ordinal,operation,model,"
                "profile_sha256,request_sha256,state) VALUES (?,?,?,?,?,?,?,?,'dispatched')",
                (
                    call_id,
                    grant.job_id,
                    grant.parent_id,
                    ordinal,
                    grant.operation,
                    self.settings.model_id,
                    self.settings.profile_sha256,
                    request_sha256,
                ),
            )
            db.execute(
                "INSERT INTO openai_image_calls VALUES (?,?)", (call_id, arm.authorizing_decision)
            )
            self._store.write_witness(
                arm, self._store.admitted(db, arm.authorizing_decision), self._instance
            )

    def close_attempt(
        self,
        call_id: str,
        outcome: str,
        *,
        response_sha256: str | None = None,
        candidate_sha256: str | None = None,
    ) -> None:
        """Record how a debited call ended. The debit itself stays."""
        with self._transaction() as db:
            changed = db.execute(
                "UPDATE openai_image_attempts SET state='closed', outcome=?, response_sha256=?, "
                "candidate_sha256=? WHERE call_id=? AND state='dispatched'",
                (outcome, response_sha256, candidate_sha256, call_id),
            ).rowcount
            if changed != 1:
                raise LedgerError()


__all__ = [
    "DispatchDeadlineError",
    "DuplicateAttemptError",
    "JobCapError",
    "LedgerError",
    "OpenAIImageLedger",
    "WindowExhaustedError",
]
