"""One immutable OpenAI grant per SQLite ledger. A send always owns its own paid row."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import secrets
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, ExitStack, closing, contextmanager
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from .arm_window_store import ArmWindowStore, WindowTables
from .call_limits import CALL_LIMIT_STORAGE_BOUND
from .openai_vlm_media import EDIT_LEAD_LABELS
from .openai_vlm_settings import (
    COUNT_STAGE,
    IDENTITY_STAGE,
    OWNED_HANDOFF_ROLES,
    STAGE,
    AttemptIdentity,
    CallAdmission,
    Capability,
    Mode,
    OpenAIVlmSettings,
    Prices,
    RuntimeSlot,
    StageIdentity,
    registered_stage,
)
from .paths import ProjectPaths, _without_extended_drive_prefix
from .sqlite_driver import SqliteConnection, SqliteDriver, SqlitePolicy, sqlite_ledger_file_identity
from .wait_limits import bounded_wait, milliseconds_to_seconds

if TYPE_CHECKING:
    from .audit_receipt import GeneratedSourceDispatch

# Artifact-bound layout of the ledger file (``PRAGMA user_version``). Files written before
# attempts were counted per reviewed variant carry 0 and are refused, never recounted.
_LAYOUT = 2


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


def require_openai_spend_root(paths: ProjectPaths) -> None:
    # A linked worktree has its own filesystem root and would pin a second spend window.
    if (paths.root / ".git").is_file():
        raise LedgerError("OpenAI paid sends require the main checkout")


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


@dataclass(frozen=True, slots=True)
class CheckHold:
    """The one check a paid call needs after it, admitted in the same transaction as that call.

    ``logical_id`` is the check's own call id and ``output`` its output bound. ``deadline`` is
    the job's monotonic deadline, which also ends a hold that a stopped process left behind.
    """

    logical_id: str
    output: int
    deadline: float
    token: str = field(default_factory=lambda: uuid4().hex)


class OpenAILedger:
    """Reserve the maximum before each wire attempt, including every explicit retry.

    Incomplete or lost responses and interrupted reservations keep the full amount.
    Opening this ledger with a different decision, manifest, price or grant is refused.

    Calls, dollars and the decision witness are one total over every reviewed variant. The
    allowances of one prompt (attempts, picks, retries) and the resume lookup belong to the
    variant that runs it, so two variants can be compared on the same job.
    """

    def __init__(
        self,
        paths: ProjectPaths,
        settings: OpenAIVlmSettings,
        *,
        stage: StageIdentity | None = None,
    ) -> None:
        require_openai_spend_root(paths)
        self.stage = (
            registered_stage(STAGE, "generate")
            if stage is None
            else registered_stage(stage.role, stage.mode)
        )
        if self.stage.role not in settings.window.role_limits:
            raise LedgerError()
        # Safety-bound SHA-256 key width. Runtime grants never survive this provider instance.
        self._receipt_key = secrets.token_bytes(hashlib.sha256().digest_size)
        self._paths = paths
        self.settings = settings
        self.jobs, self.verify, self.variant = settings.resolve_grant(paths)
        window = settings.window
        # Pre-reviewed variants can differ in price or transport, never in the pool limits.
        shared = window.model_dump(
            mode="json", exclude={"job_manifest_path", "job_manifest_sha256"}
        )
        common = json.dumps(shared, sort_keys=True, separators=(",", ":")).encode()
        self._arm = Admission(
            window.authorizing_decision,
            window.arm_id,
            window.max_window_calls,
            hashlib.sha256(common).hexdigest(),
            window.job_manifest_sha256,
        )
        policy = settings.ledger
        self.driver = SqliteDriver(
            SqlitePolicy(
                policy.sqlite_driver, policy.sqlite_minimum_version, policy.sqlite_accepted_risk
            )
        )
        self._roots = {"runs", ".tmp"}
        self._exact(settings.ledger.path, self._roots).parent.mkdir(exist_ok=True, parents=True)
        self.path = path = self._exact(settings.ledger.path, self._roots)
        # One decision witness across all ledger directories, including variant changes.
        self._anchor_name = f"runs/openai-{window.authorizing_decision}.window"
        self._exact(self._anchor_name, {"runs"}).parent.mkdir(exist_ok=True, parents=True)
        self._anchor = self._exact(self._anchor_name, {"runs"})
        self._parent = self._identity(path.parent)
        self._file: tuple[int, int] | None = None
        self._opened = False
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
                db.execute(f"PRAGMA user_version={_LAYOUT}")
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
                    cache_write_tokens INTEGER, mode TEXT NOT NULL, parent_sha256 TEXT NOT NULL,
                    variant TEXT NOT NULL, ordinal INTEGER NOT NULL,
                    UNIQUE(variant, mode, original_sha256, role, logical_id, ordinal))""")
            if db.execute("PRAGMA user_version").fetchone()[0] != _LAYOUT:
                raise LedgerError("ledger layout predates per-variant counting")
            rows = db.execute("SELECT instance, grant_hash, manifest FROM openai_grant").fetchall()
            if len(rows) != 1 or rows[0][1:] != (
                self._arm.limits_sha256,
                self._arm.manifest_sha256,
            ):
                raise LedgerError()
            self._instance = str(rows[0][0])
            self._pin = (
                f"{self.path.as_uri()} {self._instance} {self._arm.manifest_sha256}".encode()
            )
            self._check(db, bound=self._anchor.exists())
            # Additive, so the layout number stays. A hold is no paid row: it only keeps a slot.
            db.execute("""CREATE TABLE IF NOT EXISTS openai_check_holds (
                token TEXT PRIMARY KEY, variant TEXT NOT NULL, parent_sha256 TEXT NOT NULL,
                role TEXT NOT NULL, logical_id TEXT NOT NULL, charged TEXT NOT NULL,
                expires_at REAL NOT NULL, UNIQUE(variant, logical_id))""")
        # Bind the decision only to a verified, committed ledger, so a refused open leaves
        # nothing behind that would refuse the right file later. The ledger's write lock
        # keeps a second opener from reading a half-written pin.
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

    def _exact(self, name: str, roots: set[str], *, require_exists: bool = False) -> Path:
        """Resolve ``name`` and refuse it when a link leads anywhere but its own spelling.

        Windows leaves an extended drive prefix on a path whose folder another process
        creates during the call. That is the same file, not a redirect.
        """
        expected = self._paths.root / name
        resolved = self._paths.resolve(
            name, approved_directories=roots, require_exists=require_exists
        )
        if resolved != expected:
            resolved = Path(_without_extended_drive_prefix(resolved))
        if resolved != expected:
            raise LedgerError()
        return resolved

    @staticmethod
    def _identity(path: Path) -> tuple[int, int]:
        item = path.stat()
        return item.st_dev, item.st_ino

    @contextmanager
    def _transaction(self, *, busy_deadline: float | None = None) -> Iterator[SqliteConnection]:
        try:
            resolved = self._exact(self.settings.ledger.path, self._roots)
            if resolved != self.path or self._identity(resolved.parent) != self._parent:
                raise LedgerError()
            try:
                identity = sqlite_ledger_file_identity(resolved)
            except FileNotFoundError:
                identity = None
            if self._file is not None and self._file != identity:
                raise LedgerError()
            wait = milliseconds_to_seconds(self.settings.ledger.busy_timeout_ms)
            if busy_deadline is not None:
                wait = min(wait, max(0.0, busy_deadline - time.monotonic()))
            with closing(
                self.driver.connect(
                    resolved if identity is None else f"{resolved.as_uri()}?mode=rw",
                    uri=identity is not None,
                    timeout=bounded_wait(wait),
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
        except (OSError, self.driver.Error, ValueError, OverflowError) as error:
            if self.driver.is_busy(error):
                raise LedgerError("ledger is busy, try again") from None
            raise LedgerError() from None

    def _check(self, db: SqliteConnection, *, bound: bool = True) -> None:
        arm = self._arm
        if bound:
            anchor = self._exact(self._anchor_name, {"runs"}, require_exists=True)
            if anchor != self._anchor or anchor.is_symlink() or not anchor.is_file():
                raise LedgerError()
            with anchor.open("rb") as stream:
                if stream.read(len(self._pin) + 1) != self._pin:
                    raise LedgerError()
        if db.execute("SELECT * FROM openai_grant").fetchall() != [
            (self._instance, arm.limits_sha256, arm.manifest_sha256)
        ]:
            raise LedgerError()
        count = self._store.admitted(db, arm.authorizing_decision)
        self._store.check_witness(arm, count, self._instance)
        released = db.execute(
            "SELECT a.role, COUNT(*) FROM openai_calls c "
            "JOIN openai_attempts a ON a.call_id=c.call_id "
            "WHERE c.authorizing_decision=? AND a.state='cancelled' AND a.charged='0' "
            "GROUP BY a.role",
            (arm.authorizing_decision,),
        ).fetchall()
        cancelled = sum(total for role, total in released if role in OWNED_HANDOFF_ROLES)
        if (
            count != self._store.used(db, arm.authorizing_decision) + cancelled
            or count != db.execute("SELECT COUNT(*) FROM openai_attempts").fetchone()[0]
        ):
            raise LedgerError()

    def _capacity(self, db: SqliteConnection) -> Capacity:
        window = self.settings.window
        used, _ = self._store.preview(db, self._arm, self._instance)
        remaining = Fraction(str(window.max_window_usd))
        for state, cost in db.execute("SELECT state, charged FROM openai_attempts").fetchall():
            if state not in {"dispatched", "settled", "cancelled"} or Fraction(cost) < 0:
                raise LedgerError()
            remaining -= Fraction(cost)
        holds = db.execute(
            "SELECT charged FROM openai_check_holds WHERE expires_at>?", (time.time(),)
        ).fetchall()
        for (cost,) in holds:
            remaining -= Fraction(cost)
        return Capacity(window.max_window_calls - used - len(holds), remaining)

    def _held(self, db: SqliteConnection, parent: str, role: str) -> tuple[int, int]:
        """Checks held for this prompt and not booked yet: of every role, and of ``role``."""
        total, own = db.execute(
            "SELECT COUNT(*), COALESCE(SUM(role=?),0) FROM openai_check_holds "
            "WHERE variant=? AND parent_sha256=? AND expires_at>?",
            (role, self.variant, parent, time.time()),
        ).fetchone()
        return int(total), int(own)

    def release_hold(self, hold: CheckHold) -> None:
        """Free the slot of a check that was never booked. Without a hold this does nothing."""
        with self._transaction(busy_deadline=hold.deadline) as db:
            db.execute("DELETE FROM openai_check_holds WHERE token=?", (hold.token,))

    def capacity(self) -> Capacity:
        with self._transaction() as db:
            return self._capacity(db)

    def require_batch_capacity(
        self,
        demands: Mapping[tuple[Mode, str], tuple[int, int]],
        *,
        unused_jobs: frozenset[str] = frozenset(),
        send_once: bool = False,
    ) -> None:
        """Advisory preflight for a reviewed batch; each attempt still reserves atomically."""
        attempts_per_call = 1 if send_once else self.settings.max_retries + 1
        role = self.stage.role
        parents: dict[str, int] = {}
        total_attempts = 0
        total_quote = Fraction()
        for key, (calls, output_tokens) in demands.items():
            grant = self.jobs.get(key)
            if grant is None or key[0] != self.stage.mode or role not in grant.roles:
                raise LedgerError()
            parent_key = grant.parent or grant
            digest = hashlib.sha256(
                f"{parent_key.mode}:{parent_key.original_sha256}".encode()
            ).hexdigest()
            parents[digest] = parents.get(digest, 0) + calls
            attempts = attempts_per_call * calls
            total_attempts += attempts
            total_quote += maximum_cost(self.settings, output_tokens) * attempts
        with self._transaction() as db:
            if unused_jobs:
                used_jobs = db.execute(
                    "SELECT DISTINCT job FROM openai_attempts "
                    "WHERE variant=? AND role=? AND mode=? AND state<>'cancelled'",
                    (self.variant, role, self.stage.mode),
                )
                if any(job in unused_jobs for (job,) in used_jobs):
                    raise LedgerError("an OpenAI trial was already reserved")
            capacity = self._capacity(db)
            if capacity.remaining_calls < total_attempts:
                raise CallsExhaustedError()
            if capacity.remaining_usd < total_quote:
                raise DollarsExhaustedError()
            for parent, calls in parents.items():
                attempts, logical = db.execute(
                    "SELECT COUNT(*), COUNT(DISTINCT CASE WHEN role=? THEN logical_id END) "
                    "FROM openai_attempts WHERE variant=? AND parent_sha256=? "
                    "AND state<>'cancelled'",
                    (role, self.variant, parent),
                ).fetchone()
                held, held_role = self._held(db, parent, role)
                attempts += held
                logical += held_role
                if (
                    logical + calls > self.settings.window.role_limits[role]
                    or attempts + attempts_per_call * calls > self.settings.window.max_calls_per_job
                ):
                    raise JobLimitError()

    def reservations(self, job: str) -> int:
        """Attempts this stage already holds for ``job`` in this variant.

        Another stage's or variant's calls under the job id are not a resumed run.
        """
        with self._transaction() as db:
            return int(
                db.execute(
                    "SELECT COUNT(*) FROM openai_attempts "
                    "WHERE variant=? AND job=? AND role=? AND mode=? AND state<>'cancelled'",
                    (self.variant, job, self.stage.role, self.stage.mode),
                ).fetchone()[0]
            )

    def booked_judge_calls(self, job: str) -> dict[str, tuple[str, str | None]]:
        """Read the independent wire and reply identities for this job and judge role."""
        if self.stage.role != "reference_judge":
            raise LedgerError()
        with self._transaction() as db:
            return {
                call_id: (request, reply)
                for call_id, request, reply in db.execute(
                    "SELECT call_id,request_sha256,reply_sha256 FROM openai_attempts "
                    "WHERE variant=? AND job=? AND role=? AND mode=? AND state<>'cancelled'",
                    (self.variant, job, self.stage.role, self.stage.mode),
                )
            }

    def booked_calls_under(self, job_prefix: str) -> int:
        """Non-released attempts for this stage across a qualification job family."""
        with self._transaction() as db:
            return int(
                db.execute(
                    "SELECT COUNT(*) FROM openai_attempts WHERE variant=? AND role=? AND mode=? "
                    "AND substr(job, 1, length(?))=? AND state<>'cancelled'",
                    (self.variant, self.stage.role, self.stage.mode, job_prefix, job_prefix),
                ).fetchone()[0]
            )

    def reply_held(
        self, *, job: str, original: str, logical: str, call_id: str, reply_sha256: str
    ) -> bool:
        """Check a caller-rebuilt logical identity against the settled provider reply."""
        with self._transaction() as db:
            row = db.execute(
                "SELECT 1 FROM openai_attempts WHERE variant=? AND role=? AND mode=? AND job=? "
                "AND original_sha256=? AND logical_id=? AND call_id=? AND reply_sha256=? "
                "AND state='settled'",
                (
                    self.variant,
                    self.stage.role,
                    self.stage.mode,
                    job,
                    original,
                    logical,
                    call_id,
                    reply_sha256,
                ),
            ).fetchone()
        return row is not None

    def seal(self, admission: CallAdmission) -> CallAdmission:
        """Seal ordered receipts assembled at the trusted producer boundary."""
        return admission.model_copy(update={"runtime_proof": self._proof(admission)})

    def _proof(self, admission: CallAdmission) -> str:
        grant = self.jobs[(admission.mode, admission.original_sha256)]
        scope = [
            self.variant,
            self._arm.manifest_sha256,
            grant.model_dump(mode="json"),
            admission.model_dump(mode="json", exclude={"runtime_proof"}),
        ]
        return hmac.digest(
            self._receipt_key, json.dumps(scope, sort_keys=True).encode(), "sha256"
        ).hex()

    def authorize(self, admission: CallAdmission, job: str) -> bool:
        grant = self.jobs.get((admission.mode, admission.original_sha256))
        if (
            grant is None
            or (admission.role, admission.mode) != (self.stage.role, self.stage.mode)
            or not grant.permits(admission)
        ):
            return False
        if not any(isinstance(slot, RuntimeSlot) for slot in grant.receipts(admission.role)):
            return admission.runtime_job is None and admission.runtime_proof is None
        return (
            admission.runtime_job == job
            and bool(job)
            and admission.runtime_proof is not None
            and hmac.compare_digest(self._proof(admission), admission.runtime_proof)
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
        attempt: AttemptIdentity | None = None,
        *,
        source_guard: AbstractContextManager[GeneratedSourceDispatch] | None = None,
        dispatch_current: Callable[[], bool] | None = None,
        edit_reference_guard: AbstractContextManager[GeneratedSourceDispatch] | None = None,
        check_hold: CheckHold | None = None,
    ) -> str:
        """Inclusive ceilings. A crash after this commit never frees a possibly billed slot.

        ``check_hold`` admits this call only together with the check that must follow it: every
        ceiling must hold both, and the check's slot is kept until that check is booked, the
        hold is released or the job's deadline passes.
        """
        admission = (
            CallAdmission(role=STAGE, mode="generate", original_sha256=original)
            if attempt is None
            else attempt.admission
        )
        role = admission.role
        grant = self.jobs.get((admission.mode, original))
        if (
            grant is None
            or admission.original_sha256 != original
            or role != self.stage.role
            or registered_stage(role, admission.mode) != self.stage
            or role not in self.settings.window.role_limits
            or (
                dispatch_current is not None
                and role not in {COUNT_STAGE, IDENTITY_STAGE, *OWNED_HANDOFF_ROLES}
            )
            or not self.authorize(admission, job)
            or not job
            or not call_id
        ):
            raise LedgerError()
        if not 0 < output <= self.settings.max_output_tokens:
            raise LedgerError()
        slots = grant.receipts(role)
        first = next(iter(slots), None)
        needs_source = isinstance(first, RuntimeSlot) and first.runtime == "source"
        needs_references = role == "edit_verifier" and len(slots) > len(EDIT_LEAD_LABELS)
        needs_guard = needs_source or needs_references
        if (
            needs_source != (source_guard is not None)
            or needs_references != (edit_reference_guard is not None)
            or (needs_guard and attempt is None)
        ):
            raise LedgerError()
        quote = maximum_cost(self.settings, output)
        calls, held_quote = 1, Fraction()
        if check_hold is not None:
            if not 0 < check_hold.output <= self.settings.max_output_tokens:
                raise LedgerError()
            # Protocol-bound: the call and its one check.
            calls, held_quote = 2, maximum_cost(self.settings, check_hold.output)
        key = grant.parent or grant
        parent = hashlib.sha256(f"{key.mode}:{key.original_sha256}".encode()).hexdigest()
        limit = self.settings.window.role_limits[role]
        if role_cap is not None:
            limit = min(limit, role_cap)
        arm = self._arm
        owner = uuid4().hex
        # Two variants of one job build the same wire id. Each still owns its own paid row.
        row = f"{self.variant}:{call_id}"
        # Lock order is ledger, generation, correction. The outer stack keeps the producer
        # writers until the debit commits or rolls back. Neither store calls the ledger.
        busy_deadline = attempt.deadline if needs_guard and attempt is not None else None
        with ExitStack() as source, self._transaction(busy_deadline=busy_deadline) as db:
            # A job id names one original prompt, whichever variant runs it.
            if db.execute(
                "SELECT 1 FROM openai_attempts WHERE job=? AND parent_sha256<>?",
                (job, parent),
            ).fetchone():
                raise LedgerError()
            # Within the variant, count the original prompt even when another job id names
            # the same work.
            logical = call_id if logical_id is None else logical_id
            if not logical or (
                attempt and (attempt.logical_id != logical or attempt.deadline <= time.monotonic())
            ):
                raise LedgerError()
            # A held check takes its own slot back here. A refusal below restores the hold.
            db.execute(
                "DELETE FROM openai_check_holds "
                "WHERE expires_at<=? OR (variant=? AND logical_id=?)",
                (time.time(), self.variant, logical),
            )
            held, held_role = self._held(db, parent, role)
            attempts = db.execute(
                "SELECT COUNT(*) FROM openai_attempts WHERE variant=? AND parent_sha256=? "
                "AND state<>'cancelled'",
                (self.variant, parent),
            ).fetchone()[0]
            picks, retries = db.execute(
                "SELECT COUNT(DISTINCT logical_id), COALESCE(SUM(logical_id=?),0) "
                "FROM openai_attempts WHERE variant=? AND parent_sha256=? AND role=? "
                "AND state<>'cancelled'",
                (logical, self.variant, parent, role),
            ).fetchone()
            ordinal = 0 if attempt is None else attempt.ordinal
            if ordinal != retries or ordinal > self.settings.max_retries:
                raise LedgerError()
            if attempts + held + calls > self.settings.window.max_calls_per_job or (
                not retries and picks + held_role + calls > limit
            ):
                raise JobLimitError()
            capacity = self._capacity(db)
            if capacity.remaining_usd < quote + held_quote:
                raise DollarsExhaustedError()
            dispatch = None if source_guard is None else source.enter_context(source_guard)
            if source_guard is not None and (
                dispatch is None
                or dispatch.ledger_path != self.path
                or dispatch.deadline != busy_deadline
            ):
                raise LedgerError()
            if edit_reference_guard is not None:
                edit_dispatch = source.enter_context(edit_reference_guard)
                if (
                    edit_dispatch is None
                    or edit_dispatch.ledger_path != self.path
                    or edit_dispatch.deadline != busy_deadline
                    or (dispatch is not None and dispatch is not edit_dispatch)
                ):
                    raise LedgerError()
                dispatch = edit_dispatch
            # This signal checks local ownership only. No job store access under this lock.
            if dispatch_current is not None and not dispatch_current():
                raise TimeoutError
            # The store counts paid rows only, so held checks are compared here.
            if capacity.remaining_calls < calls:
                raise CallsExhaustedError()
            self._store.admit(db, arm, time.time(), self._instance)
            db.execute(
                "INSERT INTO openai_attempts (call_id,job,original_sha256,request_sha256,"
                "logical_id,role,wire_api,owner,state,charged,mode,parent_sha256,variant,ordinal) "
                "VALUES (?,?,?,?,?,?,?,?,'dispatched',?,?,?,?,?)",
                (
                    row,
                    job,
                    original,
                    request_sha256,
                    logical,
                    role,
                    self.settings.wire_api,
                    owner,
                    str(quote),
                    admission.mode,
                    parent,
                    self.variant,
                    ordinal,
                ),
            )
            db.execute("INSERT INTO openai_calls VALUES (?,?)", (row, arm.authorizing_decision))
            if check_hold is not None:
                db.execute(
                    "INSERT INTO openai_check_holds (token,variant,parent_sha256,role,logical_id,"
                    "charged,expires_at) VALUES (?,?,?,?,?,?,?)",
                    (
                        check_hold.token,
                        self.variant,
                        parent,
                        role,
                        check_hold.logical_id,
                        str(held_quote),
                        # A passed deadline gives an expired hold, which no reader counts.
                        time.time() + check_hold.deadline - time.monotonic(),
                    ),
                )
            if dispatch is not None:
                dispatch.require_active()
            if (
                role in OWNED_HANDOFF_ROLES
                and dispatch_current is not None
                and not dispatch_current()
            ):
                raise TimeoutError
            self._store.write_witness(
                arm, self._store.admitted(db, arm.authorizing_decision), self._instance
            )
        return owner

    def cancel_unsent(self, owner: str) -> None:
        """Release capacity when its owner never handed the request to HTTP transport.

        The row and its id remain as an admission witnessed on disk.
        """

        if self.stage.role not in OWNED_HANDOFF_ROLES or not owner:
            raise LedgerError()
        with self._transaction() as db:
            updated = db.execute(
                "UPDATE openai_attempts SET state='cancelled', charged='0' "
                "WHERE owner=? AND variant=? AND role=? AND mode=? AND state='dispatched'",
                (owner, self.variant, self.stage.role, self.stage.mode),
            )
            if updated.rowcount != 1:
                raise LedgerError()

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
                "SELECT charged FROM openai_attempts WHERE owner=? "
                "AND variant=? AND state='dispatched'",
                (owner, self.variant),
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
