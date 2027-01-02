"""The paid window of the OpenAI Images backend: one committed row per image on the wire.

The window has its own SQLite file, tables and decision pin, so no image call touches the VLM
window of the same provider. The first open fixes the decision, caps and job manifest. A row is
committed before its request is sent and is never returned, whatever happens afterwards.

The candidates of one job are reserved together. A reserved row already counts against every cap.
It becomes a debit right before its send, and only a row that never became one can be released, by
the batch that reserved it.

A ledger of an earlier release is taken over when its approval is the pinned one apart from profile
keys that release did not know. Its rows and window stay as they are. The way back is closed:
earlier releases refuse the new layout number before they read a row.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Final
from uuid import uuid4

from .arm_window_store import ArmWindowStore, WindowTables
from .call_limits import CALL_LIMIT_STORAGE_BOUND
from .openai_image_settings import REFERENCE_GENERATION, ImageGrant, OpenAIImageSettings
from .openai_vlm_ledger import LedgerError, require_openai_spend_root
from .paths import ProjectPaths, _without_extended_drive_prefix
from .sqlite_driver import SqliteConnection, SqliteDriver, sqlite_ledger_file_identity
from .wait_limits import bounded_wait, milliseconds_to_seconds

# Artifact-bound layouts of the ledger file (``PRAGMA user_version``). The first one has no
# ``owner`` column and knows only sent calls: ``dispatched`` and ``closed``.
_FIRST_LAYOUT: Final = 1
_LAYOUT: Final = 2
_ROOTS: Final = frozenset({"runs", ".tmp"})


class WindowExhaustedError(LedgerError):
    """The window holds no further image call."""


class JobCapError(LedgerError):
    """The parent job has used its image calls."""


class DuplicateAttemptError(LedgerError):
    """The job already owns this attempt, so sending it again could pay twice."""


class DispatchDeadlineError(LedgerError):
    """The deadline passed while the ledger lock was awaited. Nothing was debited."""


@dataclass(slots=True)
class ImageReservation:
    """The place of one candidate in its batch. ``call_id`` names its latest ledger row."""

    call_id: str
    owner_sha256: str
    sent: bool = False


# The reservation that the debits of the running candidate spend. A debit thread inherits it.
_RESERVATION: ContextVar[ImageReservation | None] = ContextVar("image_reservation", default=None)


@dataclass(frozen=True, slots=True)
class _Admission:
    authorizing_decision: str
    arm_id: str
    ceiling: int
    limits_sha256: str
    manifest_sha256: str


class OpenAIImageLedger:
    """Debits of one immutable image window.

    Opening the file with another decision, cap or manifest is refused, except for the verified
    upgrade of ``_adopt``. The per-job cap counts every attempt of the parent job: each leg, each
    retry and each selected model.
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
            layout = self._layout(db)
            if layout not in {_FIRST_LAYOUT, _LAYOUT}:
                raise LedgerError("the OpenAI image ledger has another layout")
            rows = db.execute("SELECT instance, manifest FROM openai_image_grant").fetchall()
            if len(rows) != 1:
                raise LedgerError()
            self._instance, approved = str(rows[0][0]), str(rows[0][1])
            self._pin = self._pin_of(self._arm.manifest_sha256)
            if (layout, approved) != (_LAYOUT, self._arm.manifest_sha256):
                self._adopt(db, layout, approved)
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
            outcome TEXT, response_sha256 TEXT, candidate_sha256 TEXT, owner TEXT,
            UNIQUE(job, ordinal))""")

    @staticmethod
    def _layout(db: SqliteConnection) -> int:
        return int(db.execute("PRAGMA user_version").fetchone()[0])

    def _pin_of(self, manifest_sha256: str) -> bytes:
        return f"{self.path.as_uri()} {self._instance} {manifest_sha256}".encode()

    def _adopt(self, db: SqliteConnection, layout: int, approved: str) -> None:
        """Bind a ledger opened under the manifest ``approved`` to the pinned one, or refuse it.

        Only the layout number, the manifest digest and the pin file change. A refusal rolls back
        and leaves every file as it was.
        """
        if approved != self._arm.manifest_sha256 and (
            approved not in self.settings.earlier_manifest_sha256s(self._paths)
        ):
            raise LedgerError("the OpenAI image window was opened with other terms")
        # An upgrade that stopped before its commit has already replaced the pin file.
        pinned = self._anchor.exists()
        if pinned and self._read_pin() not in {self._pin_of(approved), self._pin}:
            raise LedgerError()
        if layout == _FIRST_LAYOUT:
            if db.execute(
                "SELECT 1 FROM openai_image_attempts WHERE state NOT IN ('dispatched','closed')"
            ).fetchone():
                raise LedgerError()
            db.execute("ALTER TABLE openai_image_attempts ADD COLUMN owner TEXT")
            db.execute(f"PRAGMA user_version={_LAYOUT}")
        db.execute("UPDATE openai_image_grant SET manifest=?", (self._arm.manifest_sha256,))
        # The caps, the row counts and the witness must hold before the pin file is touched.
        self._check(db, bound=False)
        if pinned:
            self._replace_pin()

    def _replace_pin(self) -> None:
        scratch = self._anchor.with_name(f"{self._anchor.name}.{uuid4().hex}.tmp")
        try:
            with scratch.open("xb") as stream:
                stream.write(self._pin)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(scratch, self._anchor)
        finally:
            scratch.unlink(missing_ok=True)

    def _read_pin(self) -> bytes:
        anchor = self._exact(self._anchor_name, {"runs"})
        if anchor.is_symlink() or not anchor.is_file():
            raise LedgerError()
        with anchor.open("rb") as stream:
            return stream.read(len(self._pin) + 1)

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
        if self._layout(db) != _LAYOUT:
            raise LedgerError("the OpenAI image ledger has another layout")
        if db.execute("SELECT * FROM openai_image_grant").fetchall() != [
            (self._instance, arm.limits_sha256, arm.manifest_sha256)
        ]:
            raise LedgerError("the OpenAI image window was opened with other terms")
        if bound and self._read_pin() != self._pin:
            raise LedgerError()
        count = self._store.admitted(db, arm.authorizing_decision)
        self._store.check_witness(arm, count, self._instance)
        attempts, released = db.execute(
            "SELECT COUNT(*), COUNT(CASE WHEN state='cancelled' THEN 1 END) "
            "FROM openai_image_attempts"
        ).fetchone()
        used = self._store.used(db, arm.authorizing_decision)
        if count != attempts or used != attempts - released:
            raise LedgerError()

    def remaining(self) -> int:
        with self._transaction() as db:
            used, _ = self._store.preview(db, self._arm, self._instance)
            return self._arm.ceiling - used

    def attempts(self, job_id: str) -> int:
        """Calls charged to the job, reserved ones and those of an earlier process included."""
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
                f"SELECT COUNT(*) FROM openai_image_attempts WHERE {column}=? "
                "AND state!='cancelled'",
                (value,),
            ).fetchone()[0]
        )

    def _require_registered(self, grant: ImageGrant, call_ids: Sequence[str]) -> None:
        if (
            self.jobs.get((grant.mode, grant.original_sha256)) != grant
            or not call_ids
            or not all(call_ids)
        ):
            raise LedgerError("the OpenAI image job is not registered")

    def _admit(
        self,
        db: SqliteConnection,
        call_id: str,
        grant: ImageGrant,
        state: str,
        request_sha256: str,
        owner_sha256: str | None = None,
    ) -> None:
        """Insert one charged row under the per-job cap and the window, or raise."""
        arm = self._arm
        if self._full(db, grant):
            raise JobCapError()
        self._store.admit(db, arm, time.time(), self._instance)
        # A released row keeps its place, so the next one follows every row of the job.
        db.execute(
            "INSERT INTO openai_image_attempts (call_id,job,parent,ordinal,operation,model,"
            "profile_sha256,request_sha256,state,owner) VALUES (?,?,?,"
            "(SELECT COUNT(*) FROM openai_image_attempts WHERE job=?),?,?,?,?,?,?)",
            (
                call_id,
                grant.job_id,
                grant.parent_id,
                grant.job_id,
                grant.operation,
                self.settings.model_id,
                self.settings.profile_sha256,
                request_sha256,
                state,
                owner_sha256,
            ),
        )
        db.execute(
            "INSERT INTO openai_image_calls VALUES (?,?)", (call_id, arm.authorizing_decision)
        )

    def _witness(self, db: SqliteConnection) -> None:
        arm = self._arm
        self._store.write_witness(
            arm, self._store.admitted(db, arm.authorizing_decision), self._instance
        )

    @staticmethod
    def _owner_sha256(owner: str) -> str:
        # The file holds only the digest, so reading the file does not make a peer the owner.
        return hashlib.sha256(owner.encode()).hexdigest()

    def reserve(
        self,
        call_ids: Sequence[str],
        grant: ImageGrant,
        *,
        owner: str,
        prior: int,
        deadline: float,
    ) -> tuple[ImageReservation, ...]:
        """Charge one row per candidate, or none when the whole batch does not fit every cap.

        ``owner`` is a fresh secret of the caller. Without it nobody can return these rows.
        ``prior`` is the number of charged calls this run knows of. Any other stored count means
        the job was started before, so nothing is reserved.
        """
        self._require_registered(grant, call_ids)
        if not owner:
            raise LedgerError("the OpenAI image batch has no owner")
        owner_sha256 = self._owner_sha256(owner)
        with self._transaction() as db:
            if time.monotonic() >= deadline:
                raise DispatchDeadlineError()
            if self._count(db, "job", grant.job_id) != prior:
                raise DuplicateAttemptError()
            for call_id in call_ids:
                # The digest of the request is known, and written, only when it is sent.
                self._admit(db, call_id, grant, "reserved", "", owner_sha256)
            self._witness(db)
        return tuple(ImageReservation(call_id, owner_sha256) for call_id in call_ids)

    @contextmanager
    def spending(self, reservation: ImageReservation) -> Iterator[None]:
        """Let the debits of this context use ``reservation`` instead of a new place."""
        token = _RESERVATION.set(reservation)
        try:
            yield
        finally:
            _RESERVATION.reset(token)

    def release(self, call_ids: Sequence[str], grant: ImageGrant, *, owner: str) -> int:
        """Return the rows of this batch that never became a debit, and say how many.

        A debit always stays, and so does every row of another job or batch.
        """
        owner_sha256 = self._owner_sha256(owner)
        with self._transaction() as db:
            return sum(
                db.execute(
                    "UPDATE openai_image_attempts SET state='cancelled' "
                    "WHERE call_id=? AND job=? AND owner=? AND state='reserved'",
                    (call_id, grant.job_id, owner_sha256),
                ).rowcount
                for call_id in call_ids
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

        Inside ``spending`` the siblings of the batch change that count, so the reservation is the
        proof instead: its own row becomes this call. A further call of the same candidate is a
        retry. It needs a free place under the same caps or, when there is none, takes the place
        of the last candidate that is still unsent.
        """
        self._require_registered(grant, (call_id,))
        reservation = _RESERVATION.get()
        if grant.operation == REFERENCE_GENERATION and reservation is None:
            raise LedgerError("reference generation needs a batch reservation")
        with self._transaction() as db:
            if time.monotonic() >= deadline:
                raise DispatchDeadlineError()
            if reservation is None:
                if self._count(db, "job", grant.job_id) != ordinal:
                    raise DuplicateAttemptError()
                self._admit(db, call_id, grant, "dispatched", request_sha256)
            elif reservation.sent:
                self._retry(db, reservation, call_id, grant, request_sha256)
            elif not self._use(
                db, reservation, reservation.call_id, call_id, grant, request_sha256
            ):
                if self._state(db, reservation.call_id, grant) is not None:
                    raise DuplicateAttemptError()
                # A retry of a sibling took this place, because one of the two caps was full.
                raise JobCapError() if self._full(db, grant) else WindowExhaustedError()
            self._witness(db)
        if reservation is not None:
            reservation.call_id, reservation.sent = call_id, True

    def _full(self, db: SqliteConnection, grant: ImageGrant) -> bool:
        used = self._count(db, "parent", grant.parent_id)
        return used >= self.settings.window.max_calls_per_job

    @staticmethod
    def _state(db: SqliteConnection, call_id: str, grant: ImageGrant) -> str | None:
        row = db.execute(
            "SELECT state FROM openai_image_attempts WHERE call_id=? AND job=?",
            (call_id, grant.job_id),
        ).fetchone()
        return None if row is None else str(row[0])

    @staticmethod
    def _use(
        db: SqliteConnection,
        reservation: ImageReservation,
        reserved: str,
        call_id: str,
        grant: ImageGrant,
        request_sha256: str,
    ) -> bool:
        """Turn one reserved row of the batch into the debit ``call_id``. False when it is none."""
        changed = db.execute(
            "UPDATE openai_image_attempts SET call_id=?, request_sha256=?, state='dispatched' "
            "WHERE call_id=? AND job=? AND owner=? AND state='reserved'",
            (call_id, request_sha256, reserved, grant.job_id, reservation.owner_sha256),
        ).rowcount
        if changed != 1:
            return False
        db.execute("UPDATE openai_image_calls SET call_id=? WHERE call_id=?", (call_id, reserved))
        return True

    def _retry(
        self,
        db: SqliteConnection,
        reservation: ImageReservation,
        call_id: str,
        grant: ImageGrant,
        request_sha256: str,
    ) -> None:
        if self._state(db, reservation.call_id, grant) not in {"dispatched", "closed"}:
            raise DuplicateAttemptError()
        try:
            self._admit(db, call_id, grant, "dispatched", request_sha256, reservation.owner_sha256)
        except (JobCapError, WindowExhaustedError):
            unsent = db.execute(
                "SELECT call_id FROM openai_image_attempts WHERE job=? AND owner=? "
                "AND state='reserved' ORDER BY ordinal DESC LIMIT 1",
                (grant.job_id, reservation.owner_sha256),
            ).fetchone()
            if unsent is None or not self._use(
                db, reservation, unsent[0], call_id, grant, request_sha256
            ):
                raise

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
