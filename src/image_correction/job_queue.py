"""Transactional waiting metadata and a project-local, claim-only input spool."""

from __future__ import annotations

import asyncio
import errno
import hashlib
import logging
import os
import re
import shutil
import stat
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Iterator
from contextlib import (
    AbstractContextManager,
    ExitStack,
    asynccontextmanager,
    closing,
    contextmanager,
    nullcontext,
    suppress,
)
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from struct import Struct
from threading import Lock
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol
from uuid import uuid4

from image_correction.safe_artifact_io import (
    read_bounded_project_file,
    require_safe_project_artifact_path,
)
from image_correction.sqlite_driver import SqliteConnection
from image_correction.wait_limits import utc_deadline

if TYPE_CHECKING:
    from image_correction.config import QueueSettings


class QueueError(RuntimeError):
    """A stable reason for an admission, ownership, or storage refusal."""

    def __init__(self, code: str, *, details: dict[str, str | int | None] | None = None) -> None:
        self.code = code
        self.details = {} if details is None else details
        super().__init__(code)


@dataclass(frozen=True)
class QueueStates:
    waiting: StrEnum
    started: StrEnum
    cancelled: StrEnum
    timed_out: StrEnum
    failed: StrEnum
    terminal: frozenset[StrEnum]


@dataclass(frozen=True)
class QueueReceipt:
    job_id: str
    actor_id: str
    request_sha256: str
    state: str
    accepted_at: datetime
    expires_at: datetime | None
    started_at: datetime | None
    deadline_at: datetime | None
    finished_at: datetime | None
    reason: str | None
    # The runtime profile the request was admitted under. None only for an earlier build's row.
    config_sha256: str | None

    def waiting_seconds(self, now: datetime) -> float:
        return ((self.started_at or self.finished_at or now) - self.accepted_at).total_seconds()

    def working_seconds(self, now: datetime) -> float:
        if self.started_at is None:
            return 0.0
        return ((self.finished_at or now) - self.started_at).total_seconds()


@dataclass(frozen=True)
class QueuePosition:
    receipt: QueueReceipt
    position: int | None
    snapshot_version: int


@dataclass(frozen=True)
class QueueRefusal:
    """The HTTP reply of a refused admission. ``fields`` names the setting behind it."""

    status: int
    code: str
    detail: str
    fields: dict[str, str | int | None]


def queue_document(place: QueuePosition, now: datetime) -> dict[str, str | int | float | None]:
    """The receipt block both services publish. ``expires_at`` is the wait or paid expiry only.

    While an input is unreadable ``reason`` says so and ``expires_at`` still shows that expiry:
    the earlier read deadline is an internal retry bound, not a promise about the job.
    """
    receipt = place.receipt
    started, finished = receipt.started_at, receipt.finished_at
    phase = "waiting" if started is None else "working"
    if finished is not None:
        phase = "finished"

    def text(value: datetime | None) -> str | None:
        return None if value is None else value.isoformat()

    return {
        "contract": QUEUE_CONTRACT,
        "phase": phase,
        "position": place.position,
        "snapshot_version": place.snapshot_version,
        "accepted_at": text(receipt.accepted_at),
        "expires_at": text(receipt.expires_at),
        "started_at": text(started),
        "finished_at": text(finished),
        "waiting_seconds": max(0.0, receipt.waiting_seconds(now)),
        "working_seconds": max(0.0, receipt.working_seconds(now)),
        "reason": receipt.reason,
    }


def place_of_row(place: QueuePosition, *, ended: bool) -> QueuePosition:
    """The place of a job that has a store row, which alone decides whether the job is over.

    The queue may record an end just before the row does. Until then the job is still working.
    """
    if ended or place.receipt.finished_at is None:
        return place
    return replace(place, receipt=replace(place.receipt, finished_at=None, reason=None))


def receipt_agrees(
    block: object, *, version: int, waiting: bool, unstarted_end: bool, terminal: bool
) -> bool:
    """Whether a received queue block, the job state and the job version can be true together.

    The flags describe the state: the one a waiting job has, one a job can end in without a
    start, and a terminal one. Version 0 belongs to a waiting job and to no other.
    """
    if (
        not isinstance(block, dict)
        or block.get("contract") != QUEUE_CONTRACT
        or not {"phase", "started_at", "finished_at"} <= block.keys()
    ):
        return False
    started, finished = block["started_at"] is not None, block["finished_at"] is not None
    phase = "finished" if finished else "working" if started else "waiting"
    if block["phase"] != phase or (version == 0) != (phase == "waiting"):
        return False
    if finished:
        return terminal if started else unstarted_end
    # A started job may already have ended: its end reaches the queue block a moment later.
    return started or waiting


def is_store_busy(error: BaseException) -> bool:
    """Whether SQLite refused only because another writer held the store."""
    code = getattr(error, "sqlite_errorcode", None)
    return type(code) is int and code & _SQLITE_PRIMARY_MASK in _SQLITE_LOCK_ERRORS


def queue_refusal(
    error: BaseException,
    *,
    queue_block: str,
    busy_setting: str,
    busy_timeout_ms: int,
    waited_ms: int,
) -> QueueRefusal | None:
    """Name the setting, its limit and the measured usage, or None for an unrelated error."""
    if is_store_busy(error):
        return QueueRefusal(
            503,
            "queue_store_busy",
            f"The job store stayed locked for {waited_ms} ms; {busy_setting} allows "
            f"{busy_timeout_ms} ms. No job was accepted. Send the request again.",
            {"setting": busy_setting, "limit": busy_timeout_ms, "usage": waited_ms},
        )
    if not isinstance(error, QueueError):
        return None
    limit, usage = error.details.get("limit"), error.details.get("usage")
    requested = error.details.get("requested")
    setting = f"{queue_block}.{error.details.get('setting')}"
    fields = {"setting": setting, "limit": limit, "usage": usage, "requested": requested}
    if error.code == "queue_storage_budget":
        if isinstance(limit, int) and isinstance(requested, int) and requested > limit:
            return QueueRefusal(
                413,
                "queue_request_exceeds_budget",
                f"This request needs {requested} bytes and {setting} allows {limit} bytes for all "
                "waiting jobs, so it can never be accepted. Send smaller images or raise the "
                "setting.",
                fields,
            )
        return QueueRefusal(
            429,
            error.code,
            f"Waiting jobs use {usage} of the {limit} bytes {setting} allows and this request "
            f"needs {requested} bytes. Retry after waiting jobs have started, or raise the "
            "setting.",
            fields,
        )
    if error.code == "queue_disk_reserve":
        return QueueRefusal(
            507,
            error.code,
            f"The disk has {usage} bytes free, {setting} keeps {limit} bytes free and this "
            f"request needs {requested} bytes. Free disk space, then retry.",
            fields,
        )
    return QueueRefusal(409, error.code, "", {})


@dataclass(frozen=True)
class QueueClaim:
    receipt: QueueReceipt
    token: str = field(repr=False)
    # The first part is opaque request metadata. The rest are ordered request images.
    parts: tuple[bytes, ...] = field(repr=False)
    # A deadline on the owning process's clock, never persisted or reused across a restart.
    deadline_monotonic: float | None = None


@dataclass(frozen=True)
class QueueRecovery:
    orphans_removed: int
    missing_settled: int
    retired_removed: int


@dataclass(frozen=True)
class _WaitingTurn:
    ticket: int
    head: int
    count: int


class _Entry(NamedTuple):
    job_id: str
    actor: str
    request_hash: str
    state: str
    accepted: str
    expires: str | None
    started: str | None
    deadline: str | None
    finished: str | None
    reason: str | None
    seq: int
    expiry_reason: str | None
    token: str | None
    spool_id: str | None
    spool_hash: str
    spool_size: int
    retired: int
    read_expires: str | None
    config_hash: str | None

    @property
    def waiting(self) -> bool:
        return self.started is None and self.finished is None


# Protocol-bound: the versioned queue block of a job receipt.
QUEUE_CONTRACT = "job-queue/1"
# Protocol-bound: unsigned 64-bit length per frame and integer keys derived from SQLite row IDs.
_WORD = Struct(">Q")
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_DIGEST = re.compile(r"[a-f0-9]{64}")
_SPOOL_NAME = re.compile(r"([a-f0-9]{32})\.input")
_GLOBAL_RANK = 0  # Positive SQLite row IDs identify tenant rank scopes.
_ONE_ROW = 1
_DISK_FULL = frozenset((errno.ENOSPC, errno.EDQUOT))
_SQLITE_FULL = 13  # SQLite primary result code, shared by the two store drivers.
_SQLITE_PRIMARY_MASK = 0xFF
# Protocol-bound: SQLITE_BUSY (5) and SQLITE_LOCKED (6), primary result codes shared by both
# drivers. Named here because only `sqlite_driver` may import a driver module.
_SQLITE_LOCK_ERRORS = frozenset((5, 6))
_INPUT_UNREADABLE = "queue_input_unreadable"
_INPUT_READ_EXPIRED = "queue_input_read_expired"

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS job_queue_meta (
        id INTEGER PRIMARY KEY CHECK(id = 1),
        spool_bytes INTEGER NOT NULL DEFAULT 0 CHECK(spool_bytes >= 0),
        last_round INTEGER NOT NULL DEFAULT 0,
        snapshot INTEGER NOT NULL DEFAULT 0
    )""",
    "INSERT OR IGNORE INTO job_queue_meta (id) VALUES (1)",
    """CREATE TABLE IF NOT EXISTS job_queue_entries (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id TEXT NOT NULL UNIQUE,
        actor TEXT NOT NULL,
        key_hash TEXT NOT NULL,
        request_hash TEXT NOT NULL,
        state TEXT NOT NULL,
        accepted TEXT NOT NULL,
        expires TEXT,
        expiry_reason TEXT,
        started TEXT,
        deadline TEXT,
        finished TEXT,
        reason TEXT,
        token TEXT,
        spool_id TEXT UNIQUE,
        spool_hash TEXT NOT NULL,
        spool_size INTEGER NOT NULL CHECK(spool_size > 0),
        retired INTEGER NOT NULL DEFAULT 0 CHECK(retired IN (0, 1)),
        read_expires TEXT,
        config_hash TEXT,
        UNIQUE (actor, key_hash)
    )""",
    """CREATE INDEX IF NOT EXISTS job_queue_waiting_actor ON job_queue_entries (actor, seq)
        WHERE started IS NULL AND finished IS NULL""",
    """CREATE INDEX IF NOT EXISTS job_queue_expiry ON job_queue_entries (expires, seq)
        WHERE started IS NULL AND finished IS NULL AND expires IS NOT NULL""",
    """CREATE INDEX IF NOT EXISTS job_queue_owned_files ON job_queue_entries (seq)
        WHERE spool_id IS NOT NULL""",
    """CREATE INDEX IF NOT EXISTS job_queue_open_claims ON job_queue_entries (seq)
        WHERE started IS NOT NULL AND finished IS NULL""",
    """CREATE TABLE IF NOT EXISTS job_queue_tenants (
        actor TEXT PRIMARY KEY,
        ticket INTEGER NOT NULL UNIQUE,
        head INTEGER NOT NULL,
        count INTEGER NOT NULL CHECK(count > 0)
    ) WITHOUT ROWID""",
    "CREATE INDEX IF NOT EXISTS job_queue_turn ON job_queue_tenants (head, ticket)",
    """CREATE TABLE IF NOT EXISTS job_queue_rank (
        scope INTEGER NOT NULL,
        depth INTEGER NOT NULL,
        prefix BLOB NOT NULL,
        count INTEGER NOT NULL CHECK(count >= 0),
        PRIMARY KEY (scope, depth, prefix)
    ) WITHOUT ROWID""",
)

_READ_EXPIRY_INDEX = """CREATE INDEX IF NOT EXISTS job_queue_read_expiry
    ON job_queue_entries (read_expires, seq)
    WHERE started IS NULL AND finished IS NULL AND read_expires IS NOT NULL"""

_ENTRY = ", ".join(_Entry._fields)
_WAITING = "started IS NULL AND finished IS NULL"


def initialize_queue(connection: SqliteConnection) -> None:
    """Run additive DDL inside the owning store's schema transaction."""
    for statement in _SCHEMA:
        connection.execute(statement)
    # A store opened by an earlier build has the table without these columns.
    columns = {column[1] for column in connection.execute("PRAGMA table_info(job_queue_entries)")}
    for name in ("read_expires", "config_hash"):
        if name not in columns:
            connection.execute(f"ALTER TABLE job_queue_entries ADD COLUMN {name} TEXT")
    connection.execute(_READ_EXPIRY_INDEX)


def _stamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("queue timestamps must be timezone aware")
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def _time(value: object) -> datetime | None:
    return None if value is None else datetime.fromisoformat(str(value))


def _wait_until(now: datetime, seconds: float) -> str:
    return _stamp(utc_deadline(now, seconds, saturate=True))


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _receipt(row: _Entry) -> QueueReceipt:
    return QueueReceipt(
        row.job_id,
        row.actor,
        row.request_hash,
        row.state,
        datetime.fromisoformat(row.accepted),
        _time(row.expires),
        _time(row.started),
        _time(row.deadline),
        _time(row.finished),
        row.reason,
        row.config_hash,
    )


def _ident(value: str) -> str:
    if not isinstance(value, str) or _IDENTIFIER.fullmatch(value) is None:
        raise ValueError("invalid queue identifier")
    return value


def _key_hash(key: str) -> str:
    return hashlib.sha256(_ident(key).encode()).hexdigest()


def _retired_key(key_hash: str, seq: int) -> str:
    # Protocol-bound: the separator cannot occur in a live hex digest.
    return f"{key_hash}:{seq}"


def require_legacy_submission_available(
    connection: SqliteConnection,
    *,
    job_id: str,
    actor_id: str,
    idempotency_key: str,
    now: datetime,
    key_lifetime: timedelta | None = None,
) -> None:
    """Keep the legacy creation path from bypassing ownership of a queued receipt."""
    for existing_id, accepted in connection.execute(
        "SELECT job_id,accepted FROM job_queue_entries WHERE job_id=? OR (actor=? AND key_hash=?)",
        (job_id, actor_id, _key_hash(idempotency_key)),
    ):
        if (
            existing_id == job_id
            or key_lifetime is None
            or now - datetime.fromisoformat(accepted) < key_lifetime
        ):
            raise QueueError("queue_use_receipt")


def _measure(parts: tuple[bytes, ...]) -> int:
    if not parts or any(type(part) is not bytes or not part for part in parts):
        raise ValueError("queue parts must contain metadata and zero or more nonempty byte images")
    return sum(_WORD.size + len(part) for part in parts)


def _frames(parts: tuple[bytes, ...]) -> Iterator[bytes]:
    for part in parts:
        yield _WORD.pack(len(part))
        yield part


def _payload_hash(parts: tuple[bytes, ...]) -> str:
    digest = hashlib.sha256()
    for frame in _frames(parts):
        digest.update(frame)
    return digest.hexdigest()


def _parts(data: bytes) -> tuple[bytes, ...]:
    parts: list[bytes] = []
    offset = 0
    while offset < len(data):
        if len(data) - offset < _WORD.size:
            raise ValueError("truncated queue frame")
        (size,) = _WORD.unpack_from(data, offset)
        offset += _WORD.size
        end = offset + size
        if not size or end > len(data):
            raise ValueError("invalid queue frame size")
        parts.append(data[offset:end])
        offset = end
    if not parts:
        raise ValueError("missing queue metadata")
    return tuple(parts)


def _rank_add(connection: SqliteConnection, scope: int, key: bytes, delta: int) -> None:
    cells = [(scope, depth, key[:depth]) for depth in range(1, len(key) + 1)]
    if delta > 0:
        connection.executemany(
            "INSERT INTO job_queue_rank VALUES (?, ?, ?, 1) "
            "ON CONFLICT DO UPDATE SET count=count+1",
            cells,
        )
        return
    connection.executemany(
        "UPDATE job_queue_rank SET count=count-1 WHERE scope=? AND depth=? AND prefix=?", cells
    )
    connection.executemany(
        "DELETE FROM job_queue_rank WHERE scope=? AND depth=? AND prefix=? AND count=0", cells
    )


def _rank_before(connection: SqliteConnection, scope: int, key: bytes) -> int:
    """Sum preceding sibling subtrees. Each index range contains at most a byte of siblings."""
    count = 0
    for index, byte in enumerate(key):
        if byte:
            (subtotal,) = connection.execute(
                "SELECT COALESCE(SUM(count), 0) FROM job_queue_rank "
                "WHERE scope=? AND depth=? AND prefix>=? AND prefix<?",
                (scope, index + 1, key[:index] + b"\0", key[: index + 1]),
            ).fetchone()
            count += int(subtotal)
    return count


def _turn_key(round_number: int, ticket: int) -> bytes:
    return _WORD.pack(round_number) + _WORD.pack(ticket)


def _tenant(connection: SqliteConnection, actor: str) -> _WaitingTurn:
    row = connection.execute(
        "SELECT ticket, head, count FROM job_queue_tenants WHERE actor=?", (actor,)
    ).fetchone()
    if row is None:
        raise QueueError("queue_rank_invalid")
    return _WaitingTurn(*row)


def _append_turn(connection: SqliteConnection, actor: str, seq: int) -> None:
    (last_round,) = connection.execute(
        "SELECT last_round FROM job_queue_meta WHERE id=1"
    ).fetchone()
    ticket, head, count = connection.execute(
        "INSERT INTO job_queue_tenants (actor,ticket,head,count) VALUES (?,?,?,1) "
        "ON CONFLICT(actor) DO UPDATE SET count=count+1 RETURNING ticket,head,count",
        (actor, seq, last_round + 1),
    ).fetchone()
    _rank_add(connection, ticket, _WORD.pack(seq), 1)
    _rank_add(connection, _GLOBAL_RANK, _turn_key(head + count - 1, ticket), 1)


def _remove_turn(connection: SqliteConnection, actor: str, seq: int, *, claimed: bool) -> None:
    turn = _tenant(connection, actor)
    # Cancelled/expired jobs surrender their tenant's last turn. FIFO fills the gap, so even
    # cancelling a large prefix cannot leave a tenant's next live job hundreds of rounds out.
    removed = turn.head if claimed else turn.head + turn.count - 1
    _rank_add(connection, turn.ticket, _WORD.pack(seq), -1)
    _rank_add(connection, _GLOBAL_RANK, _turn_key(removed, turn.ticket), -1)
    if turn.count == _ONE_ROW:
        connection.execute("DELETE FROM job_queue_tenants WHERE actor=?", (actor,))
    else:
        connection.execute(
            "UPDATE job_queue_tenants SET head=head+?, count=count-1 WHERE actor=?",
            (int(claimed), actor),
        )
    if claimed:
        connection.execute(
            "UPDATE job_queue_meta SET last_round=MAX(last_round,?) WHERE id=1", (removed,)
        )
    connection.execute("UPDATE job_queue_meta SET snapshot=snapshot+1 WHERE id=1")


@contextmanager
def _snapshot(connection: SqliteConnection) -> Iterator[None]:
    """One read snapshot, ended before the store's closing check of this connection.

    That check compares the newest commit this process saw with what the connection reads. A
    snapshot still open when another thread commits would look like a rolled-back database.
    """
    connection.execute("BEGIN")
    try:
        yield
    finally:
        connection.execute("ROLLBACK")


def can_finish(task: asyncio.Task[Any]) -> bool:
    """Whether waiting for ``task`` makes sense. A task of a closed event loop never ends."""
    return not task.done() and not task.get_loop().is_closed()


def forget_abandoned(tasks: set[asyncio.Task[Any]]) -> None:
    """Drop the unfinished tasks of closed event loops: nobody can finish or cancel them."""
    tasks.difference_update([task for task in tasks if not task.done() and not can_finish(task)])


class UploadTurn:
    """A turn in the upload lane. It lasts until everything that holds the request body ended."""

    def __init__(self, give_back: Callable[[], None]) -> None:
        self._give_back = give_back
        self._holders = 1

    def carry(self, work: asyncio.Future[Any]) -> None:
        """``work`` holds the body too and may outlive its request (timeout, client abort).

        Carry the actual owner. A task joins its non-abandonable threads before it ends, and
        any shielded task that can outlive it carries the turn separately.
        """
        self._holders += 1
        work.add_done_callback(lambda _: self.leave())

    def leave(self) -> None:
        self._holders -= 1
        if not self._holders:
            self._give_back()


class UploadLane:
    """At most ``limit`` request bodies in memory. A later upload waits before it is read."""

    def __init__(self, limit: int) -> None:
        self._turns = asyncio.Semaphore(limit)

    @asynccontextmanager
    async def turn(self) -> AsyncIterator[UploadTurn]:
        await self._turns.acquire()
        turn = UploadTurn(self._turns.release)
        try:
            yield turn
        finally:
            turn.leave()


class DispatchDrain(Protocol):
    @property
    def requested(self) -> bool: ...

    def dispatch_fence(self) -> AbstractContextManager[None]: ...


class QueuePump:
    """Start waiting jobs as soon as something changed; a timer only settles leftovers.

    A kick runs one pass and never blocks its caller. A kick during a pass makes that pass look
    once more, so no wake-up is lost. ``own`` starts the pass as an operation its service waits
    for before it closes. The timer pass first runs ``settle_due`` (expiry, failed writes).
    """

    def __init__(
        self,
        *,
        start_next: Callable[[], Awaitable[bool]],
        settle_due: Callable[[], Awaitable[None]],
        own: Callable[[Coroutine[Any, Any, None]], asyncio.Task[None]],
        scan_interval_seconds: float,
        logger: logging.Logger,
    ) -> None:
        self._start_next = start_next
        self._settle_due = settle_due
        self._own = own
        # An asyncio timer takes any finite value, so the profile's own is used unchanged.
        self._interval = scan_interval_seconds
        self._logger = logger
        self._again = False
        self._scan_due = False
        self._pass: asyncio.Task[None] | None = None
        self._timer: asyncio.Task[None] | None = None
        self._stopped = False
        self._stop_lock = Lock()
        self.drain: DispatchDrain | None = None
        self.held: Callable[[], bool] = lambda: False

    def may_start(self) -> bool:
        """Read the current dispatch gate. Writes must also hold the fence through commit."""
        return (
            not self._stopped
            and (self.drain is None or not self.drain.requested)
            and not self.held()
        )

    @contextmanager
    def start_fence(self) -> Iterator[None]:
        """Serialize a worker's final queue write with close and listener drain."""
        with self._stop_lock, self.drain.dispatch_fence() if self.drain else nullcontext():
            yield

    def kick(self) -> None:
        if self._stopped:
            return
        self._again = True
        if self._pass is None or not can_finish(self._pass):
            self._pass = self._own(self._run())
        if self._timer is None or self._timer.get_loop().is_closed():
            self._timer = asyncio.create_task(self._scan(), name="job-queue-scan")

    def stop(self) -> None:
        """Begin no further pass. The caller waits for the running one through ``own``."""
        with self._stop_lock:
            self._stopped = True
        if self._timer is not None and can_finish(self._timer):
            self._timer.cancel()

    async def _scan(self) -> None:
        while True:
            await asyncio.sleep(self._interval)
            if self.may_start():
                self._scan_due = True
                self.kick()

    async def _run(self) -> None:
        while self._again and not self._stopped:
            self._again = False
            scan, self._scan_due = self._scan_due, False
            try:
                if scan and self.may_start():
                    await self._settle_due()
                while self.may_start() and await self._start_next():
                    pass
            except Exception as error:
                # The jobs stay in the queue; the next kick or scan looks again.
                self._logger.error("job queue pass failed: %s", type(error).__name__)


class DurableJobQueue:
    """A store-owned intake queue. Call blocking methods on a worker thread from async code."""

    def __init__(
        self,
        *,
        project_root: Path,
        database: Path,
        connection: Callable[[], AbstractContextManager[SqliteConnection]],
        write: Callable[[], AbstractContextManager[SqliteConnection]],
        states: QueueStates,
        settings: QueueSettings,
        clock: Callable[[], datetime],
        legacy_conflict: Callable[[SqliteConnection, str, str, str, datetime], bool],
        job_registered: Callable[[SqliteConnection, str], bool],
        key_lifetime: timedelta | None = None,
    ) -> None:
        self._root = project_root
        self.database_path = database
        self._spool = database.with_name(database.name + ".queue")
        self._connect = connection
        self._write = write
        self._states = states
        self._settings = settings
        self._clock = clock
        self._legacy_conflict = legacy_conflict
        self._job_registered = job_registered
        self._key_lifetime = key_lifetime
        if settings.fairness.value != "tenant_fifo":
            raise ValueError("unsupported queue fairness")
        spool = self._safe_spool(must_exist=False)
        try:
            spool.mkdir()
        except FileExistsError:
            if not self._safe_spool().is_dir():
                raise
        else:
            if os.name == "posix":
                _fsync_directory(spool.parent)
        self._safe_spool()

    @property
    def spool_path(self) -> Path:
        return self._spool

    def _safe_spool(self, *, must_exist: bool = True) -> Path:
        return require_safe_project_artifact_path(
            self._spool, project_root=self._root, must_exist=must_exist, require_file=False
        )

    def _path(self, spool_id: str, *, must_exist: bool) -> Path:
        name = spool_id + ".input"
        if _SPOOL_NAME.fullmatch(name) is None:
            raise QueueError("queue_input_invalid")
        return require_safe_project_artifact_path(
            self._spool / name, project_root=self._root, must_exist=must_exist
        )

    def _store_parts(self, spool_id: str, parts: tuple[bytes, ...]) -> str:
        self._safe_spool()
        digest = hashlib.sha256()
        with self._path(spool_id, must_exist=False).open("xb") as stream:
            for frame in _frames(parts):
                stream.write(frame)
                digest.update(frame)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "posix":
            _fsync_directory(self._safe_spool())
        return digest.hexdigest()

    def _read_parts(self, row: _Entry) -> tuple[bytes, ...]:
        if row.spool_id is None:
            raise ValueError("queue job has no spool file")
        return _parts(
            read_bounded_project_file(
                self._path(row.spool_id, must_exist=True),
                project_root=self._root,
                max_bytes=row.spool_size,
                expected_bytes=row.spool_size,
                expected_sha256=row.spool_hash,
                require_single_link=True,
            )
        )

    def _entry(self, connection: SqliteConnection, job_id: str) -> _Entry | None:
        row = connection.execute(
            f"SELECT {_ENTRY} FROM job_queue_entries WHERE job_id=?", (job_id,)
        ).fetchone()
        return None if row is None else _Entry(*row)

    def _require_entry(self, connection: SqliteConnection, job_id: str) -> _Entry:
        row = self._entry(connection, job_id)
        if row is None:
            raise QueueError("queue_job_unknown")
        return row

    def _expiry(self, now: datetime, paid_until: datetime | None) -> tuple[str | None, str | None]:
        limit = self._settings.max_wait_seconds
        wait_until = None if limit is None else _wait_until(now, limit)
        paid_expiry = None if paid_until is None else _stamp(paid_until)
        if paid_expiry is not None:
            if paid_expiry <= _stamp(now):
                raise QueueError("queue_paid_permission_expired")
            if wait_until is None or paid_expiry <= wait_until:
                return paid_expiry, "queue_paid_permission_expired"
        if wait_until is None:
            return None, None
        return wait_until, "queue_wait_expired"

    def accept(
        self,
        *,
        job_id: str,
        actor_id: str,
        idempotency_key: str,
        request_sha256: str,
        config_sha256: str,
        parts: tuple[bytes, ...],
        paid_until: datetime | None = None,
    ) -> tuple[QueueReceipt, bool]:
        """Commit an attested request digest and its immutable ordered input together."""
        _ident(job_id)
        _ident(actor_id)
        key_hash = _key_hash(idempotency_key)
        if _DIGEST.fullmatch(request_sha256) is None:
            raise ValueError("invalid queue request digest")
        if _DIGEST.fullmatch(config_sha256) is None:
            raise ValueError("invalid queue profile digest")
        size = _measure(parts)
        spool_id: str | None = None
        free: int | None = None
        try:
            with self._write() as connection:
                now = self._clock()
                prior = connection.execute(
                    f"SELECT {_ENTRY} FROM job_queue_entries WHERE actor=? AND key_hash=?",
                    (actor_id, key_hash),
                ).fetchone()
                if prior is not None:
                    existing = _Entry(*prior)
                    if (
                        self._key_lifetime is None
                        or now - datetime.fromisoformat(existing.accepted) < self._key_lifetime
                    ):
                        if (
                            request_sha256 != existing.request_hash
                            or _payload_hash(parts) != existing.spool_hash
                        ):
                            raise QueueError("queue_idempotency_conflict")
                        return _receipt(existing), False
                    connection.execute(
                        "UPDATE job_queue_entries SET key_hash=? WHERE seq=?",
                        (_retired_key(key_hash, existing.seq), existing.seq),
                    )
                if self._entry(connection, job_id) is not None:
                    raise QueueError("queue_job_id_conflict")
                if self._legacy_conflict(connection, job_id, actor_id, idempotency_key, now):
                    raise QueueError("queue_legacy_job_exists")
                self._expiry(now, paid_until)
                (used,) = connection.execute(
                    "SELECT spool_bytes FROM job_queue_meta WHERE id=1"
                ).fetchone()
                budget = self._settings.disk_budget_bytes
                if size > budget - used:
                    raise QueueError(
                        "queue_storage_budget",
                        details={
                            "setting": "disk_budget_bytes",
                            "limit": budget,
                            "usage": used,
                            "requested": size,
                        },
                    )
                free = shutil.disk_usage(self._safe_spool()).free
                if size > free - self._settings.min_free_bytes:
                    raise self._disk_reserve_error(free, size)
                spool_id = uuid4().hex
                digest_hex = self._store_parts(spool_id, parts)
                free = shutil.disk_usage(self._safe_spool()).free
                if free < self._settings.min_free_bytes:
                    raise self._disk_reserve_error(free, size)
                now = self._clock()
                expires, reason = self._expiry(now, paid_until)
                (seq,) = connection.execute(
                    "INSERT INTO job_queue_entries "
                    "(job_id,actor,key_hash,request_hash,state,accepted,expires,expiry_reason,"
                    "spool_id,spool_hash,spool_size,config_hash) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) RETURNING seq",
                    (
                        job_id,
                        actor_id,
                        key_hash,
                        request_sha256,
                        self._states.waiting.value,
                        _stamp(now),
                        expires,
                        reason,
                        spool_id,
                        digest_hex,
                        size,
                        config_sha256,
                    ),
                ).fetchone()
                _append_turn(connection, actor_id, seq)
                connection.execute(
                    "UPDATE job_queue_meta SET spool_bytes=spool_bytes+?, snapshot=snapshot+1 "
                    "WHERE id=1",
                    (size,),
                )
                return _receipt(self._require_entry(connection, job_id)), True
        except BaseException as error:
            if spool_id is not None:
                # Even an ambiguous commit may have published a live row. Check ownership first.
                with suppress(Exception):
                    self._remove_orphan(spool_id)
            sqlite_code = getattr(error, "sqlite_errorcode", 0)
            if (isinstance(error, OSError) and error.errno in _DISK_FULL) or (
                type(sqlite_code) is int and sqlite_code & _SQLITE_PRIMARY_MASK == _SQLITE_FULL
            ):
                raise self._disk_reserve_error(free, size) from error
            raise

    def _disk_reserve_error(self, free: int | None, requested: int) -> QueueError:
        return QueueError(
            "queue_disk_reserve",
            details={
                "setting": "min_free_bytes",
                "limit": self._settings.min_free_bytes,
                "usage": free,
                "requested": requested,
            },
        )

    def bytes_used(self) -> int:
        """Committed bytes, including retired files pending safe unlink."""
        with self._connect() as connection:
            (used,) = connection.execute(
                "SELECT spool_bytes FROM job_queue_meta WHERE id=1"
            ).fetchone()
            return int(used)

    def waiting_count(self) -> int:
        """Jobs still in line. A reading for operators, never an admission limit."""
        with self._connect() as connection:
            (count,) = connection.execute(
                "SELECT COALESCE(SUM(count),0) FROM job_queue_tenants"
            ).fetchone()
            return int(count)

    def receipt(self, job_id: str) -> QueueReceipt | None:
        """The receipt whoever owns it. The caller checks the actor before showing it."""
        with self._connect() as connection:
            row = self._entry(connection, _ident(job_id))
            return None if row is None else _receipt(row)

    def find(self, *, actor_id: str, idempotency_key: str) -> QueueReceipt | None:
        """The receipt this actor's live key names, read before any new-admission check."""
        with self._connect() as connection:
            row = connection.execute(
                f"SELECT {_ENTRY} FROM job_queue_entries WHERE actor=? AND key_hash=?",
                (_ident(actor_id), _key_hash(idempotency_key)),
            ).fetchone()
        if row is None:
            return None
        receipt = _receipt(_Entry(*row))
        lifetime = self._key_lifetime
        expired = lifetime is not None and self._clock() - receipt.accepted_at >= lifetime
        return None if expired else receipt

    def position(self, job_id: str, *, actor_id: str) -> QueuePosition | None:
        """One owner-scoped WAL snapshot, indexed rank and receipt as seen together."""
        with self._connect() as connection, _snapshot(connection):
            row = self._entry(connection, _ident(job_id))
            if row is None or row.actor != _ident(actor_id):
                return None
            (version,) = connection.execute(
                "SELECT snapshot FROM job_queue_meta WHERE id=1"
            ).fetchone()
            rank = None
            if row.waiting:
                turn = _tenant(connection, row.actor)
                local_rank = _rank_before(connection, turn.ticket, _WORD.pack(row.seq))
                rank = 1 + _rank_before(
                    connection, _GLOBAL_RANK, _turn_key(turn.head + local_rank, turn.ticket)
                )
            return QueuePosition(_receipt(row), rank, version)

    def _settle_waiting(
        self, connection: SqliteConnection, row: _Entry, state: StrEnum, reason: str, now: str
    ) -> QueueReceipt:
        _remove_turn(connection, row.actor, row.seq, claimed=False)
        connection.execute(
            "UPDATE job_queue_entries SET state=?, finished=?, reason=?, retired=1 WHERE seq=?",
            (state.value, now, reason, row.seq),
        )
        return _receipt(self._require_entry(connection, row.job_id))

    def _expire(self, connection: SqliteConnection, row: _Entry, now: str) -> QueueReceipt:
        if row.expiry_reason == "queue_paid_permission_expired":
            state = self._states.failed
        elif row.expiry_reason == "queue_wait_expired":
            state = self._states.timed_out
        else:
            raise QueueError("queue_expiry_invalid")
        return self._settle_waiting(connection, row, state, row.expiry_reason, now)

    def expire_next(self) -> QueueReceipt | None:
        """Settle one indexed due job, or return None once no due job is left.

        A job whose read deadline passed is read again first. A readable one returns to normal
        waiting, which removes it from the due set, so the loop ends.
        """
        while True:
            with self._write() as connection:
                now = _stamp(self._clock())
                row = self._first_due(connection, "expires", now)
                if row is not None:
                    receipt = self._expire(connection, row, now)
                else:
                    row = self._first_due(connection, "read_expires", now)
                    if row is None:
                        return None
                    outcome = self._read_waiting(connection, row, now)
                    if not isinstance(outcome, QueueReceipt):
                        connection.execute(
                            "UPDATE job_queue_entries SET reason=NULL,read_expires=NULL "
                            "WHERE seq=?",
                            (row.seq,),
                        )
                        connection.execute(
                            "UPDATE job_queue_meta SET snapshot=snapshot+1 WHERE id=1"
                        )
                        continue
                    receipt = outcome
            self._try_reap(receipt.job_id)
            return receipt

    @staticmethod
    def _first_due(connection: SqliteConnection, column: str, now: str) -> _Entry | None:
        row = connection.execute(
            f"SELECT {_ENTRY} FROM job_queue_entries WHERE {_WAITING} AND {column}<=? "
            f"ORDER BY {column},seq LIMIT 1",
            (now,),
        ).fetchone()
        return None if row is None else _Entry(*row)

    def cancel_waiting(self, job_id: str, *, actor_id: str) -> QueueReceipt | None:
        """Cancel only while waiting. A claim winner remains the runner's responsibility."""
        with self._write() as connection:
            row = self._entry(connection, _ident(job_id))
            if row is None or row.actor != _ident(actor_id):
                return None
            if not row.waiting:
                return _receipt(row)
            receipt = self._settle_waiting(
                connection, row, self._states.cancelled, "queue_cancelled", _stamp(self._clock())
            )
        self._try_reap(job_id)
        return receipt

    def claim_next(
        self,
        *,
        execution_seconds: float,
        may_start: Callable[[], bool] = lambda: True,
        start_fence: Callable[[], AbstractContextManager[None]] = nullcontext,
        monotonic: Callable[[], float] | None = None,
    ) -> QueueClaim | QueueReceipt | None:
        """Start one eligible job, settle a refused head, or return None if no head can run.

        Read inputs before taking the fence. The final gate, write and commit share that fence.
        """
        if type(execution_seconds) not in (int, float) or not 0 < execution_seconds < float("inf"):
            raise ValueError("queue execution budget must be finite and positive")
        if execution_seconds <= timedelta.resolution.total_seconds() / 2:
            raise ValueError("queue execution budget is below clock resolution")
        result: QueueClaim | QueueReceipt | None
        with (
            ExitStack() as fence,
            self._write() as connection,
            closing(
                connection.execute("SELECT actor FROM job_queue_tenants ORDER BY head,ticket")
            ) as tenants,
        ):
            for (actor,) in tenants:
                if not may_start():
                    return None
                raw = connection.execute(
                    f"SELECT {_ENTRY} FROM job_queue_entries WHERE actor=? AND {_WAITING} "
                    "ORDER BY seq LIMIT 1",
                    (actor,),
                ).fetchone()
                if raw is None:
                    raise QueueError("queue_rank_invalid")
                row = _Entry(*raw)
                now = _stamp(self._clock())
                if row.expires is not None and row.expires <= now:
                    result = self._expire(connection, row, now)
                    break
                parts = self._read_waiting(connection, row, now)
                if isinstance(parts, QueueReceipt):
                    result = parts
                    break
                if parts is not None:
                    fence.enter_context(start_fence())
                    if not may_start():
                        return None
                    result = self._start(connection, row, parts, execution_seconds, monotonic)
                    break
            else:
                return None
        if isinstance(result, QueueReceipt):
            self._try_reap(result.job_id)
        return result

    def _start(
        self,
        connection: SqliteConnection,
        row: _Entry,
        parts: tuple[bytes, ...],
        execution_seconds: float,
        monotonic: Callable[[], float] | None,
    ) -> QueueClaim | QueueReceipt:
        claimed_at = monotonic() if monotonic is not None else None
        now = self._clock()
        stamp = _stamp(now)
        if row.expires is not None and row.expires <= stamp:
            return self._expire(connection, row, stamp)
        deadline = utc_deadline(now, execution_seconds, saturate=True)
        local_deadline = (
            None if claimed_at is None else claimed_at + (deadline - now).total_seconds()
        )
        token = uuid4().hex
        _remove_turn(connection, row.actor, row.seq, claimed=True)
        connection.execute(
            "UPDATE job_queue_entries SET state=?, started=?, deadline=?, token=?, reason=NULL, "
            "read_expires=NULL WHERE seq=?",
            (self._states.started.value, stamp, _stamp(deadline), token, row.seq),
        )
        return QueueClaim(
            _receipt(self._require_entry(connection, row.job_id)), token, parts, local_deadline
        )

    def _read_waiting(
        self, connection: SqliteConnection, row: _Entry, read_at: str
    ) -> tuple[bytes, ...] | QueueReceipt | None:
        """Return the input, settle the job, or return None to retry the read later."""
        try:
            return self._read_parts(row)
        except (FileNotFoundError, ValueError):
            return self._settle_waiting(
                connection, row, self._states.failed, "queue_input_invalid", _stamp(self._clock())
            )
        except OSError:
            return self._defer_unreadable(connection, row, read_at)

    def _defer_unreadable(
        self, connection: SqliteConnection, row: _Entry, read_at: str
    ) -> QueueReceipt | None:
        now = self._clock()
        stamp = _stamp(now)
        if row.expires is not None and row.expires <= stamp:
            return self._expire(connection, row, stamp)
        if row.read_expires is None:
            # Kept apart from the wait and paid expiry, which still apply after a good read.
            connection.execute(
                "UPDATE job_queue_entries SET reason=?,read_expires=? WHERE seq=?",
                (
                    _INPUT_UNREADABLE,
                    _wait_until(now, self._settings.input_read_retry_seconds),
                    row.seq,
                ),
            )
            connection.execute("UPDATE job_queue_meta SET snapshot=snapshot+1 WHERE id=1")
        elif row.read_expires <= read_at:
            # Only a read begun at or after the deadline proves the input is still unreadable.
            return self._settle_waiting(
                connection, row, self._states.failed, _INPUT_READ_EXPIRED, stamp
            )
        return None

    def _owned_claim(self, connection: SqliteConnection, job_id: str, token: str) -> _Entry:
        row = self._require_entry(connection, _ident(job_id))
        if not token or row.token != token or row.started is None or row.finished is not None:
            raise QueueError("queue_claim_stale")
        if row.deadline is None:
            raise QueueError("queue_clock_invalid")
        return row

    def restore_claim(
        self,
        job_id: str,
        *,
        token: str,
        deadline_expired: Callable[[], bool] | None = None,
    ) -> QueueClaim | QueueReceipt | None:
        """Rotate a stopped owner's claim, or defer an unreadable input until its deadline."""
        with self._write() as connection:
            row = self._owned_claim(connection, job_id, token)
            if row.retired:
                # The existing job store owns resumed execution once its inputs are durable.
                return self._rotate_claim(connection, row, ())
            deadline = row.deadline

            def expired() -> bool:
                if deadline is None:
                    return True
                if deadline_expired is not None:
                    return deadline_expired()
                return deadline <= _stamp(self._clock())

            if expired():
                result = self._finish(connection, row, self._states.timed_out, "deadline_exceeded")
            else:
                try:
                    parts = self._read_parts(row)
                except (FileNotFoundError, ValueError):
                    result = self._finish(
                        connection, row, self._states.failed, "queue_input_invalid"
                    )
                except OSError:
                    if not expired():
                        connection.execute(
                            "UPDATE job_queue_entries SET reason=? WHERE seq=?",
                            (_INPUT_UNREADABLE, row.seq),
                        )
                        return None
                    result = self._finish(
                        connection, row, self._states.timed_out, "deadline_exceeded"
                    )
                else:
                    if not expired():
                        return self._rotate_claim(connection, row, parts)
                    result = self._finish(
                        connection, row, self._states.timed_out, "deadline_exceeded"
                    )
        self._try_reap(job_id)
        return result

    def adopt_claim(self, job_id: str, *, token: str) -> QueueClaim:
        """Take over a stopped owner's claim on a job its store already registered.

        The store is the authority on such a job, so neither the inputs nor the deadline are
        judged here: a job that ended in time is not recorded as timed out because the restart
        came later.
        """
        with self._write() as connection:
            row = self._owned_claim(connection, job_id, token)
            if not self._job_registered(connection, row.job_id):
                raise QueueError("queue_inputs_unregistered")
            return self._rotate_claim(connection, row, ())

    def inputs_released(self, job_id: str) -> bool:
        """Whether the store took the inputs over. Until then no work of the job has begun."""
        with self._connect() as connection:
            return bool(self._require_entry(connection, _ident(job_id)).retired)

    @staticmethod
    def _rotate_claim(
        connection: SqliteConnection, row: _Entry, parts: tuple[bytes, ...]
    ) -> QueueClaim:
        successor = uuid4().hex
        connection.execute(
            "UPDATE job_queue_entries SET token=?,reason=NULL WHERE seq=?", (successor, row.seq)
        )
        return QueueClaim(_receipt(row._replace(reason=None)), successor, parts)

    def pending_claim(self, *, after: int = 0) -> tuple[int, str, str] | None:
        """Page open claims at startup. An entry alone proves no owner stopped."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT seq,job_id,token FROM job_queue_entries WHERE seq>? "
                "AND started IS NOT NULL AND finished IS NULL ORDER BY seq LIMIT 1",
                (after,),
            ).fetchone()
            return None if row is None else (int(row[0]), str(row[1]), str(row[2]))

    @contextmanager
    def register_inputs(
        self, claim: QueueClaim, *, actor_id: str, idempotency_key: str, request_sha256: str
    ) -> Iterator[SqliteConnection]:
        """Fence a same-database job registration. Release only after inputs are durable there."""
        key_hash = _key_hash(idempotency_key)
        with self._write() as connection:
            row = self._owned_claim(connection, claim.receipt.job_id, claim.token)
            if row.retired:
                raise QueueError("queue_inputs_already_handed_off")
            if (
                _receipt(row) != claim.receipt
                or row.actor != actor_id
                or row.request_hash != request_sha256
                or _payload_hash(claim.parts) != row.spool_hash
                or connection.execute(
                    "SELECT 1 FROM job_queue_entries WHERE seq=? AND key_hash IN (?,?)",
                    (row.seq, key_hash, _retired_key(key_hash, row.seq)),
                ).fetchone()
                is None
            ):
                raise QueueError("queue_claim_mismatch")
            if row.deadline is None or row.deadline <= _stamp(self._clock()):
                raise QueueError("deadline_exceeded")
            yield connection

    def release_inputs(
        self,
        claim: QueueClaim,
        *,
        may_start: Callable[[], bool] = lambda: True,
        start_fence: Callable[[], AbstractContextManager[None]] = nullcontext,
    ) -> bool:
        """Retire the spool after the caller has durably registered all execution inputs.

        This commit is the start of the job's work. With ``may_start`` false at that point the
        queue keeps the inputs, the reply is False and the next start of the service runs the job.
        """
        with ExitStack() as fence, self._write() as connection:
            row = self._owned_claim(connection, claim.receipt.job_id, claim.token)
            if not self._job_registered(connection, row.job_id):
                raise QueueError("queue_inputs_unregistered")
            fence.enter_context(start_fence())
            if not may_start():
                return False
            connection.execute("UPDATE job_queue_entries SET retired=1 WHERE seq=?", (row.seq,))
        self._try_reap(claim.receipt.job_id)
        return True

    def finish(self, claim: QueueClaim, *, state: StrEnum, reason: str) -> QueueReceipt:
        """Record the runner's terminal result and freeze the working clock under its fence."""
        if state not in self._states.terminal:
            raise ValueError("invalid queue terminal state")
        _ident(reason)
        with self._write() as connection:
            row = self._owned_claim(connection, claim.receipt.job_id, claim.token)
            receipt = self._finish(connection, row, state, reason)
        self._try_reap(receipt.job_id)
        return receipt

    def _finish(
        self, connection: SqliteConnection, row: _Entry, state: StrEnum, reason: str
    ) -> QueueReceipt:
        connection.execute(
            "UPDATE job_queue_entries SET state=?, finished=?, reason=?, retired=1 WHERE seq=?",
            (state.value, _stamp(self._clock()), reason, row.seq),
        )
        return _receipt(self._require_entry(connection, row.job_id))

    def _unlink(self, spool_id: str) -> None:
        self._path(spool_id, must_exist=False).unlink(missing_ok=True)

    def _remove_orphan(self, spool_id: str) -> bool:
        with self._write() as connection:
            if (
                connection.execute(
                    "SELECT 1 FROM job_queue_entries WHERE spool_id=?", (spool_id,)
                ).fetchone()
                is not None
            ):
                return False
            self._unlink(spool_id)
            return True

    def _try_reap(self, job_id: str) -> bool:
        # The result is already committed. Keep the bytes charged when cleanup has to retry.
        try:
            return self._reap(job_id)
        except (OSError, ValueError):
            return False
        except Exception as error:
            if is_store_busy(error):
                return False
            raise

    def _reap(self, job_id: str) -> bool:
        with self._write() as connection:
            row = self._require_entry(connection, job_id)
            if row.spool_id is None or not row.retired:
                return False
            self._unlink(row.spool_id)
            connection.execute("UPDATE job_queue_entries SET spool_id=NULL WHERE seq=?", (row.seq,))
            connection.execute(
                "UPDATE job_queue_meta SET spool_bytes=spool_bytes-? WHERE id=1", (row.spool_size,)
            )
            return True

    def recover(self) -> QueueRecovery:
        """Reconcile owned filenames and rows on startup without reading waiting payload bytes."""
        orphans = missing = retired = 0
        with self._connect() as connection, os.scandir(self._safe_spool()) as files:
            for file in files:
                match = _SPOOL_NAME.fullmatch(file.name)
                if (
                    match
                    and file.is_file(follow_symlinks=False)
                    and connection.execute(
                        "SELECT 1 FROM job_queue_entries WHERE spool_id=?", (match[1],)
                    ).fetchone()
                    is None
                ):
                    orphans += self._remove_orphan(match[1])
        after = 0
        with self._connect() as connection:
            (through,) = connection.execute(
                "SELECT COALESCE(MAX(seq),0) FROM job_queue_entries"
            ).fetchone()
            while after < through:
                row = connection.execute(
                    "SELECT seq, job_id, spool_id, retired, spool_size FROM job_queue_entries "
                    "WHERE spool_id IS NOT NULL AND seq>? AND seq<=? ORDER BY seq LIMIT 1",
                    (after, through),
                ).fetchone()
                if row is None:
                    break
                after, job_id, spool_id, is_retired, size = row
                if is_retired:
                    retired += self._try_reap(job_id)
                elif not self._file_has_size(spool_id, size):
                    missing += self._settle_bad_file(job_id)
        return QueueRecovery(orphans, missing, retired)

    def _file_has_size(self, spool_id: str, size: int) -> bool:
        try:
            info = self._path(spool_id, must_exist=True).lstat()
        except (FileNotFoundError, ValueError):
            return False
        except OSError:
            # A metadata read failure is inconclusive. Dispatch owns the bounded retry.
            return True
        return stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size == size

    def _settle_bad_file(self, job_id: str) -> bool:
        with self._write() as connection:
            row = self._require_entry(connection, job_id)
            if (
                row.retired
                or row.spool_id is None
                or self._file_has_size(row.spool_id, row.spool_size)
            ):
                return False
            reason = "queue_input_invalid"
            if row.waiting:
                self._settle_waiting(
                    connection, row, self._states.failed, reason, _stamp(self._clock())
                )
            else:
                self._finish(connection, row, self._states.failed, reason)
        self._try_reap(job_id)
        return True
