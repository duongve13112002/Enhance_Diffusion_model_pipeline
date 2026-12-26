"""One immutable OpenAI grant per SQLite ledger. A send always owns its own paid row."""

from __future__ import annotations

import hashlib
import math
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

from .arm_window_store import ArmWindowStore, WindowTables
from .call_limits import CALL_LIMIT_STORAGE_BOUND
from .openai_vlm_settings import STAGE, Capability, OpenAIVlmSettings, Prices
from .paths import ProjectPaths
from .sqlite_driver import SqliteConnection, SqliteDriver, SqlitePolicy, sqlite_ledger_file_identity
from .wait_limits import bounded_wait, milliseconds_to_seconds


def quote(prices: Prices, inputs: int, outputs: int, cached: int, writes: int) -> Fraction:
    """Cache hits and writes are subsets of input. Reasoning is inside output."""
    if any(type(n) is not int or n < 0 for n in (inputs, outputs, cached, writes)):
        raise ValueError("invalid usage")
    if cached + writes > inputs:
        raise ValueError("invalid cache usage")
    amount = (inputs - cached - writes) * Fraction(str(prices.input))
    amount += cached * Fraction(str(prices.cached_input)) + writes * Fraction(
        str(prices.cache_write)
    )
    generated = outputs * Fraction(str(prices.output))
    if inputs > prices.long_context_threshold:
        amount *= Fraction(str(prices.long_input_factor))
        generated *= Fraction(str(prices.long_output_factor))
    # Protocol-bound denominator of prices per million.
    return (amount + generated) / 1_000_000


def maximum_cost(settings: OpenAIVlmSettings, output: int) -> Fraction:
    # Reserve the entire reviewed context. Message framing and schema tokenization
    # are server-owned. Every input could be a cache write.
    upper = settings.capability.max_input_tokens
    return quote(settings.prices_usd_per_mtok, upper, output, 0, upper)


def image_tokens(capability: Capability, patches: int) -> int:
    if type(patches) is not int or patches < 0:
        raise ValueError("invalid image patch count")
    return math.ceil(patches * Fraction(str(capability.image_token_multiplier)))


class LedgerError(RuntimeError):
    """Only a closed reason leaves a failed transaction."""


class CallsExhaustedError(LedgerError):
    """The finite grant cannot hold another attempt."""


class JobLimitError(CallsExhaustedError):
    """The original prompt has consumed its job or role allowance."""


class DollarsExhaustedError(LedgerError):
    """The finite grant cannot hold another reservation."""


@dataclass(frozen=True, slots=True)
class Admission:
    authorizing_decision: str
    arm_id: str
    ceiling: int
    limits_sha256: str
    manifest_sha256: str


@dataclass(frozen=True, slots=True)
class Usage:
    inputs: int
    outputs: int
    cached: int
    writes: int


@dataclass(frozen=True, slots=True)
class Capacity:
    remaining_calls: int
    remaining_usd: Fraction


class OpenAILedger:
    """Reserve the maximum before each wire attempt, including every explicit retry.

    Incomplete or lost responses and interrupted reservations keep the full amount.
    Opening this ledger with a different decision, manifest, price or grant is refused.
    """

    def __init__(self, paths: ProjectPaths, settings: OpenAIVlmSettings) -> None:
        self._paths = paths
        self.settings = settings
        self.jobs = settings.registered(paths)
        window = settings.window
        self._arm = Admission(
            window.authorizing_decision,
            window.arm_id,
            window.max_window_calls,
            settings.grant_sha256,
            window.job_manifest_sha256,
        )
        policy = settings.ledger
        self.driver = SqliteDriver(
            SqlitePolicy(
                policy.sqlite_driver, policy.sqlite_minimum_version, policy.sqlite_accepted_risk
            )
        )
        self._roots = {"runs", ".tmp"}
        path = paths.resolve(settings.ledger.path, approved_directories=self._roots)
        path.parent.mkdir(exist_ok=True, parents=True)
        self.path = paths.resolve(settings.ledger.path, approved_directories=self._roots)
        if self.path != path:
            raise LedgerError()
        self._parent = self._identity(path.parent)
        self._file: tuple[int, int] | None = None
        self._store = ArmWindowStore(
            tables=WindowTables(
                "openai_windows", "openai_calls", "openai_limits", "openai_attempts"
            ),
            ledger_path=path,
            refuse=LedgerError,
            exhausted=CallsExhaustedError,
            storage_bound=CALL_LIMIT_STORAGE_BOUND,
        )
        with self._transaction() as db:
            self._file = sqlite_ledger_file_identity(path)
            if not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                self._store.create_tables(db)
                db.execute(
                    "CREATE TABLE openai_grant (instance TEXT, grant_hash TEXT, manifest TEXT)"
                )
                db.execute(
                    "INSERT INTO openai_grant VALUES (?,?,?)",
                    (uuid4().hex, self._arm.limits_sha256, self._arm.manifest_sha256),
                )
                db.execute("""CREATE TABLE openai_attempts (
                    call_id TEXT PRIMARY KEY, job TEXT NOT NULL, original_sha256 TEXT NOT NULL,
                    logical_id TEXT NOT NULL, role TEXT NOT NULL, wire_api TEXT NOT NULL,
                    request_sha256 TEXT NOT NULL, owner TEXT NOT NULL, state TEXT NOT NULL,
                    charged TEXT NOT NULL, response_id_sha256 TEXT UNIQUE, reply_sha256 TEXT,
                    input_tokens INTEGER, output_tokens INTEGER, cached_tokens INTEGER,
                    cache_write_tokens INTEGER)""")
            rows = db.execute("SELECT instance, grant_hash, manifest FROM openai_grant").fetchall()
            if len(rows) != 1 or rows[0][1:] != (
                self._arm.limits_sha256,
                self._arm.manifest_sha256,
            ):
                raise LedgerError()
            self._instance = str(rows[0][0])
            self._check(db)

    @staticmethod
    def _identity(path: Path) -> tuple[int, int]:
        item = path.stat()
        return item.st_dev, item.st_ino

    @contextmanager
    def _transaction(self) -> Iterator[SqliteConnection]:
        try:
            resolved = self._paths.resolve(
                self.settings.ledger.path, approved_directories=self._roots
            )
            if resolved != self.path or self._identity(resolved.parent) != self._parent:
                raise LedgerError()
            try:
                identity = sqlite_ledger_file_identity(resolved)
            except FileNotFoundError:
                identity = None
            if self._file is not None and self._file != identity:
                raise LedgerError()
            with closing(
                self.driver.connect(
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
                    if self._file is not None:
                        self._check(db)
                    yield db
                    db.commit()
                except BaseException:
                    db.rollback()
                    raise
        except (OSError, self.driver.Error, ValueError, OverflowError):
            raise LedgerError() from None

    def _check(self, db: SqliteConnection) -> None:
        arm = self._arm
        if db.execute("SELECT * FROM openai_grant").fetchall() != [
            (self._instance, arm.limits_sha256, arm.manifest_sha256)
        ]:
            raise LedgerError()
        count = self._store.admitted(db, arm.authorizing_decision)
        self._store.check_witness(arm, count, self._instance)
        if (
            count != self._store.used(db, arm.authorizing_decision)
            or count != db.execute("SELECT COUNT(*) FROM openai_attempts").fetchone()[0]
        ):
            raise LedgerError()

    def _capacity(self, db: SqliteConnection) -> Capacity:
        window = self.settings.window
        used, _ = self._store.preview(db, self._arm, self._instance)
        remaining = Fraction(str(window.max_window_usd))
        for state, cost in db.execute("SELECT state, charged FROM openai_attempts").fetchall():
            if state not in {"dispatched", "settled"} or Fraction(cost) < 0:
                raise LedgerError()
            remaining -= Fraction(cost)
        return Capacity(window.max_window_calls - used, remaining)

    def capacity(self) -> Capacity:
        with self._transaction() as db:
            return self._capacity(db)

    def reservations(self, job: str) -> int:
        with self._transaction() as db:
            return int(
                db.execute("SELECT COUNT(*) FROM openai_attempts WHERE job=?", (job,)).fetchone()[0]
            )

    def dispatch(
        self,
        call_id: str,
        job: str,
        original: str,
        request_sha256: str,
        role_cap: int | None,
        output: int,
        logical_id: str | None = None,
    ) -> str:
        """Inclusive ceilings. A crash after this commit never frees a possibly billed slot."""
        if original not in self.jobs or not job or not call_id:
            raise LedgerError()
        if not 0 < output <= self.settings.max_output_tokens:
            raise LedgerError()
        quote = maximum_cost(self.settings, output)
        arm = self._arm
        owner = uuid4().hex
        with self._transaction() as db:
            if db.execute(
                "SELECT 1 FROM openai_attempts WHERE job=? AND original_sha256<>?",
                (job, original),
            ).fetchone():
                raise LedgerError()
            # Count the original prompt even when another job id names the same work.
            logical = call_id if logical_id is None else logical_id
            if not logical:
                raise LedgerError()
            attempts, picks, retry = db.execute(
                "SELECT COUNT(*), COUNT(DISTINCT logical_id), MAX(logical_id=?) "
                "FROM openai_attempts WHERE original_sha256=? AND role=?",
                (logical, original, STAGE),
            ).fetchone()
            if attempts >= self.settings.window.max_calls_per_job or (
                role_cap is not None and not retry and picks >= role_cap
            ):
                raise JobLimitError()
            if self._capacity(db).remaining_usd < quote:
                raise DollarsExhaustedError()
            self._store.admit(db, arm, time.time(), self._instance)
            db.execute(
                "INSERT INTO openai_attempts (call_id,job,original_sha256,request_sha256,"
                "logical_id,role,wire_api,owner,state,charged) "
                "VALUES (?,?,?,?,?,?,?,?,'dispatched',?)",
                (
                    call_id,
                    job,
                    original,
                    request_sha256,
                    logical,
                    STAGE,
                    self.settings.wire_api,
                    owner,
                    str(quote),
                ),
            )
            db.execute("INSERT INTO openai_calls VALUES (?,?)", (call_id, arm.authorizing_decision))
            self._store.write_witness(
                arm, self._store.admitted(db, arm.authorizing_decision), self._instance
            )
        return owner

    def settle(self, owner: str, response_id: str, digest: str, usage: Usage) -> None:
        cost = quote(
            self.settings.prices_usd_per_mtok,
            usage.inputs,
            usage.outputs,
            usage.cached,
            usage.writes,
        )
        with self._transaction() as db:
            row = db.execute(
                "SELECT charged FROM openai_attempts WHERE owner=? AND state='dispatched'", (owner,)
            ).fetchone()
            if row is None or cost < 0:
                raise LedgerError()
            db.execute(
                "UPDATE openai_attempts SET state='settled', charged=?, response_id_sha256=?, "
                "reply_sha256=?, input_tokens=?, output_tokens=?, cached_tokens=?, "
                "cache_write_tokens=? WHERE owner=?",
                (
                    str(cost),
                    hashlib.sha256(response_id.encode()).hexdigest(),
                    digest,
                    usage.inputs,
                    usage.outputs,
                    usage.cached,
                    usage.writes,
                    owner,
                ),
            )
            overrun = cost > Fraction(row[0])
        if overrun:
            raise LedgerError()
