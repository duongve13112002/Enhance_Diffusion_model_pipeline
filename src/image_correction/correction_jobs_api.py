"""Asynchronous durable correction job API around the production runtime."""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import logging
import math
import re
import time
from collections.abc import AsyncIterator, Callable, Coroutine, Mapping
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Protocol
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, ValidationError
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse, Response
from starlette.types import Scope

from image_correction.auto_reference_artifacts import (
    purge_and_report,
    sweep_auto_reference_retention,
)
from image_correction.automatic_review import (
    AUTOMATIC_DISPOSITION_SCHEMA,
    read_clarification,
    read_partial_result,
)
from image_correction.best_effort_edit import BEST_EFFORT_QUEUED
from image_correction.candidate_coordinator import (
    CandidateCoordinatorError,
    CandidateReviewDecision,
    RelationCandidateAttestation,
    read_unplanned_record,
)
from image_correction.config import QueueSettings
from image_correction.contracts import CorrectionRequest, CorrectionRequestV06, RegistryId
from image_correction.correction_api import CorrectionApiLimits, _read_multipart
from image_correction.correction_gate import (
    CorrectionGateInvocation,
    PriorGenerationMaterial,
    prior_edit_intent_matches,
)
from image_correction.correction_jobs import (
    UNPLANNED_DISPATCH_QUEUED,
    AutoReferencePurgeError,
    AutoReferencePurgeNotCommittedError,
    AutoReferencePurgeStateUnknownError,
    AutoReferenceRevokedError,
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobDriverError,
    CorrectionJobIntegrityError,
    CorrectionJobLimitError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionJobStoreError,
    DurableCorrectionJob,
)
from image_correction.correction_licence import delivered_licence
from image_correction.correction_runtime import (
    PROMPT_BUDGET_EXCEEDED_CODE,
    CorrectionPlanningAlreadyActiveError,
    CorrectionPromptBudgetError,
    CorrectionRuntimeAdmissionError,
    CorrectionRuntimeError,
    CorrectionSubmission,
    DurableCorrectionRuntime,
    PreparedCorrection,
)
from image_correction.deliverable_label import MAX_REASON_CODES, REASON_REQUEST_AMBIGUOUS
from image_correction.job_queue import (
    QUEUE_CONTRACT,
    QueueClaim,
    QueueError,
    QueuePosition,
    QueuePump,
    QueueRefusal,
    UploadLane,
    UploadTurn,
    forget_abandoned,
    place_of_row,
    queue_document,
    queue_refusal,
)
from image_correction.json_depth import (
    MAX_REQUEST_JSON_DEPTH,
    MAX_STORED_JSON_DEPTH,
    loads_bounded,
    require_json_depth,
)
from image_correction.keep_unchanged import KeepUnchangedOverrideError
from image_correction.licence_provenance import LicenceEntry, LicenceProvenanceError
from image_correction.planner_attribution import (
    MAX_EDIT_PROVIDER_FAILURES,
    EditProviderFailure,
    attribute_ledger,
)
from image_correction.planning_dispatch import (
    GENERATION_EDIT_SCOPE_KEY,
    GENERATION_SOURCE_ORIGIN_KEY,
    IN_PROCESS_JOB_ID,
    SCOPE_USER_MASK,
    generation_scope,
    is_generated_candidate,
)
from image_correction.reference_bundles import FrozenReferenceBundle
from image_correction.reference_dispatch import EDIT_REFERENCE_PLAN_SHA256
from image_correction.requirement_ledger import (
    CLARIFICATION_NONE,
    CLARIFICATION_USABLE,
    MAX_LEDGER_TEXT,
    MAX_PLANNER_ATTEMPTS,
    CoverageVerdict,
    LedgerStatus,
    PlannerAttemptEvidence,
    RequirementLedger,
)
from image_correction.resources import run_non_abandonable_thread, wait_non_abandonable_task
from image_correction.service_demand import PROCESS_DEMAND
from image_correction.service_drain import DrainController, DrainHooks
from image_correction.service_signal_front import (
    SignalContext,
    SignalCounters,
    SignalFront,
    close_service,
    with_signal_front,
)
from image_correction.store_instance import StoreInstanceHold, ensure_store_instance
from image_correction.support_preview import SupportPreviewError
from image_correction.user_mask import (
    MASK_IN_REFERENCE_SLOT,
    MASK_METADATA_MISMATCH,
    REFERENCE_PART_NOT_ACCEPTED,
    REFERENCE_SENT_AS_MASK,
    USER_MASK_MEDIA_TYPE,
    USER_MASK_ROLE,
    UserMaskError,
    user_mask_part_issue,
    validate_user_mask,
)
from image_correction.user_supplied_references import (
    UserReferenceError,
    UserSuppliedReference,
    declared_user_references,
)

_LOGGER = logging.getLogger(__name__)


class CorrectionJobsApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class CorrectionUserMaskPart(CorrectionJobsApiModel):
    """The declared identity of the optional ``mask`` part (decision 384).

    ``role`` is a free token on the wire so that a mask declared as another role is refused
    by name (``reference_sent_as_mask``) instead of as a schema error.
    """

    role: str = Field(min_length=1, max_length=32)
    media_type: str = Field(min_length=1, max_length=64)
    byte_count: StrictInt = Field(ge=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class CorrectionJobSubmissionEnvelope(CorrectionJobsApiModel):
    schema_version: Literal["correction-job-v1"] = "correction-job-v1"
    idempotency_key: RegistryId
    request: CorrectionRequest | CorrectionRequestV06 = Field(discriminator="schema_version")
    reference_bundle: FrozenReferenceBundle | None = None
    source_media_type: Literal["image/png", "image/jpeg", "image/webp"]
    source_byte_count: StrictInt = Field(ge=1)
    user_mask: CorrectionUserMaskPart | None = None


class CorrectionPlanReviewRequest(CorrectionJobsApiModel):
    authorization_id: RegistryId
    expected_etag: str = Field(pattern=r"^[0-9a-f]{64}$")


class CorrectionCandidateReviewRequest(CorrectionJobsApiModel):
    decision: CandidateReviewDecision
    expected_etag: str = Field(pattern=r"^[0-9a-f]{64}$")
    # Required only to accept a reviewed relation envelope candidate (N055).
    relation_attestation: RelationCandidateAttestation | None = None


class CorrectionCancelRequest(CorrectionJobsApiModel):
    expected_etag: str = Field(pattern=r"^[0-9a-f]{64}$")


class CorrectionPartialResult(CorrectionJobsApiModel):
    """The labelled verified part of a job that could not meet every requirement.

    Decision 321(3): present only when the profile permits it and the request asked. The
    job is delivered unverified and ``passed`` is the constant false; ``unmet_*`` list
    every applicable requirement and preservation goal the candidate did not satisfy.
    """

    label: Literal["partial", "nothing_verified"]
    passed: Literal[False]
    candidate_sha256: str | None
    verified_requirement_ids: tuple[RegistryId, ...]
    unmet_requirement_ids: tuple[RegistryId, ...]
    unmet_preservation_ids: tuple[RegistryId, ...]
    reason_codes: tuple[str, ...]


class CorrectionClarificationDocument(CorrectionJobsApiModel):
    """The planner's advisory question next to the job's result (R-260, R-070).

    ``usable``: the job continued on its best reading and the labelled image is delivered
    unverified next to this question. ``none``: no reading was usable, the job is ``failed``
    with ``request_ambiguous`` and the question is the result. It never asks a person to act
    for the job to finish: no job state waits for the answer.
    """

    schema_version: Literal["1"]
    interpretation: Literal["usable", "none"]
    question: str = Field(min_length=1, max_length=MAX_LEDGER_TEXT)


class CorrectionDeliverableDocument(CorrectionJobsApiModel):
    """The image a job delivers, its digest and its one label (R3-ALWAYS-IMAGE).

    Any label but ``passed`` is an image delivered without a verified pass; a client reads
    ``label`` and never infers a pass from the existence of a deliverable.
    """

    kind: Literal["source", "raw_candidate", "composite_candidate", "restored_candidate"]
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    label: Literal["passed", "unverified", "not_met", "not_edited", "awaiting_review"]
    reason_codes: tuple[str, ...]
    unmet_requirement_ids: tuple[RegistryId, ...]


_QueueReceiptDuration = Annotated[StrictFloat, Field(allow_inf_nan=False)]


class CorrectionJobReceipt(CorrectionJobsApiModel):
    job_id: RegistryId
    state: str
    reason_code: str | None
    candidate_index: int
    cancel_requested: bool
    etag: str
    version: int
    effective_preservation_mode: Literal["semantic", "pixel_exact"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    preservation_mode_source: Literal["request", "deployment_default"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    candidate_review_mode: Literal["automatic", "always_review", "policy_selectable"] | None = (
        Field(default=None, exclude_if=lambda value: value is None)
    )
    partial_result: CorrectionPartialResult | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    deliverable: CorrectionDeliverableDocument | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    clarification: CorrectionClarificationDocument | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R-238: the licence and attribution or ShareAlike duty of every duty-carrying reference the
    # delivered image's chain sent to the editor; absent when it sent none, and
    # ``licence_unreadable`` (never an empty list) when the stored report could not be read.
    licence: tuple[LicenceEntry, ...] = Field(default=(), exclude_if=lambda value: not value)
    licence_unreadable: bool = Field(default=False, exclude_if=lambda value: not value)
    # ``job-queue/1`` (:func:`~image_correction.job_queue.queue_document`); absent for a job that
    # never waited in the queue (a generation's own correction child, or an older job).
    queue: dict[str, str | StrictInt | _QueueReceiptDuration | None] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class CorrectionAuthorizationReceipt(CorrectionJobsApiModel):
    authorization_id: RegistryId
    created: bool


@dataclass(frozen=True, slots=True)
class CorrectionJobsApiLimits:
    """Multipart request and response bounds injected from service configuration."""

    multipart: CorrectionApiLimits
    max_response_bytes: int
    max_concurrent_jobs: int
    queue: QueueSettings
    request_timeout_seconds: float
    shutdown_timeout_seconds: float
    allowed_origins: tuple[str, ...]
    trusted_gateway_required: bool
    development_actor_id: str | None

    def __post_init__(self) -> None:
        if not isinstance(self.multipart, CorrectionApiLimits):
            raise TypeError("correction multipart limits are invalid")
        if type(self.max_response_bytes) is not int or self.max_response_bytes <= 0:
            raise ValueError("max_response_bytes must be a positive integer")
        if type(self.max_concurrent_jobs) is not int or self.max_concurrent_jobs < 2:
            raise ValueError("correction API concurrency must permit overlap")
        if not isinstance(self.queue, QueueSettings):
            raise TypeError("correction API queue settings are invalid")
        for label, value in (
            ("request_timeout_seconds", self.request_timeout_seconds),
            ("shutdown_timeout_seconds", self.shutdown_timeout_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f"{label} must be positive")
        if not isinstance(self.allowed_origins, tuple):
            raise TypeError("correction API allowed origins are invalid")
        if type(self.trusted_gateway_required) is not bool:
            raise TypeError("correction gateway mode is invalid")
        if self.trusted_gateway_required == (self.development_actor_id is not None):
            raise ValueError("correction API authentication mode is inconsistent")
        for origin in self.allowed_origins:
            parsed = urlsplit(origin)
            if (
                origin in {"*", "null"}
                or parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path
                or parsed.query
                or parsed.fragment
                or origin != f"{parsed.scheme}://{parsed.netloc}"
            ):
                raise ValueError("correction API origin is invalid")
            if self.development_actor_id is not None and parsed.hostname not in {
                "127.0.0.1",
                "::1",
                "localhost",
            }:
                raise ValueError("development correction origins must be loopback")


class PlanningInvocationFactory(Protocol):
    def __call__(
        self,
        submission: CorrectionSubmission,
        source_bytes: bytes,
        /,
        *,
        prior: PriorGenerationMaterial | None = None,
    ) -> CorrectionGateInvocation: ...


@dataclass(frozen=True, slots=True)
class PlanReviewAuthorization:
    """Trusted registry object; never reconstructed from untrusted HTTP JSON."""

    authorization_id: RegistryId

    def __post_init__(self) -> None:
        if not isinstance(self.authorization_id, str):
            raise TypeError("plan review authorization identity is invalid")


PlanReviewResolver = Callable[[str, str], PlanReviewAuthorization | None]
ReviewedManifestImporter = Callable[[bytes, str, str, str], tuple[str, bool]]
RequestAuthorizer = Callable[[Request], str]


class CorrectionAuthenticationError(RuntimeError):
    """Authentication or ownership failure safe to map at the HTTP boundary."""

    def __init__(self, status_code: Literal[401, 403], code: str) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code


class _OwnedRequestOperations:
    """Retain timed-out request work so mutations remain observed and drainable.

    Work that holds an upload's bytes carries that upload's ``turn`` until it has ended.
    """

    def __init__(self, *, shutdown_timeout_seconds: float) -> None:
        self._shutdown_timeout_seconds = shutdown_timeout_seconds
        self._tasks: set[asyncio.Task[object]] = set()
        self._closing = False
        self._close_task: asyncio.Task[None] | None = None

    async def run[T](
        self,
        awaitable: Coroutine[Any, Any, T],
        *,
        deadline_monotonic: float,
        turn: UploadTurn | None = None,
    ) -> T:
        if self._closing:
            awaitable.close()
            raise CorrectionRuntimeAdmissionError("correction request operations are closing")
        remaining = deadline_monotonic - asyncio.get_running_loop().time()
        if remaining <= 0:
            awaitable.close()
            raise TimeoutError
        task = asyncio.create_task(awaitable, name="correction-request-operation")
        self._tasks.add(task)
        task.add_done_callback(self._completed)
        if turn is not None:
            turn.carry(task)
        done, _pending = await asyncio.wait((task,), timeout=remaining)
        if not done:
            raise TimeoutError
        return task.result()

    async def close(self) -> None:
        if self._close_task is None:
            self._close_task = asyncio.create_task(
                self._close_owned(),
                name="correction-request-operations-close",
            )
        await wait_non_abandonable_task(self._close_task)

    async def _close_owned(self) -> None:
        self._closing = True
        tasks = tuple(self._tasks)
        if not tasks:
            return
        _done, pending = await asyncio.wait(
            tasks,
            timeout=self._shutdown_timeout_seconds,
        )
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    def _completed(self, task: asyncio.Task[object]) -> None:
        self._tasks.discard(task)
        if not task.cancelled():
            task.exception()

    @property
    def released(self) -> bool:
        """The close ran to its end and no request operation is left (drain proof)."""
        close = self._close_task
        return close is not None and close.done() and not close.cancelled() and not self._tasks


@dataclass(frozen=True, slots=True)
class WaitingCorrectionJob:
    """A job the queue holds without a store row: in line, being started, or ended before that.

    ``deadline_at`` is ``None``: the working time starts when the job leaves the line. The ETag
    is derived from the state, so it is stable while the job waits and a cancel keeps its guard.
    """

    place: QueuePosition
    candidate_index: int = 0
    cancel_requested: bool = False
    deadline_at: None = None
    effective_preservation_mode: None = None
    preservation_mode_source: None = None
    candidate_review_mode: None = None
    vlm_backend_sharing: None = None

    @property
    def job_id(self) -> str:
        return self.place.receipt.job_id

    @property
    def actor_id(self) -> str:
        return self.place.receipt.actor_id

    @property
    def request_sha256(self) -> str:
        return self.place.receipt.request_sha256

    @property
    def version(self) -> int:
        # 0 exactly while the job waits. A stored row starts at 1, so the number never falls.
        receipt = self.place.receipt
        return 0 if receipt.started_at is None and receipt.finished_at is None else 1

    @property
    def state(self) -> CorrectionJobState:
        # A claimed job is registered next, and a registered job is queued until planning begins.
        receipt = self.place.receipt
        if receipt.finished_at is None:
            return CorrectionJobState.QUEUED
        return CorrectionJobState(receipt.state)

    @property
    def reason_code(self) -> str | None:
        return self.place.receipt.reason

    @property
    def created_at(self) -> datetime:
        return self.place.receipt.accepted_at

    @property
    def updated_at(self) -> datetime:
        return self.place.receipt.finished_at or self.place.receipt.accepted_at

    @property
    def etag(self) -> str:
        bound = (QUEUE_CONTRACT, self.job_id, self.request_sha256, self.state.value)
        return hashlib.sha256("\0".join(bound).encode()).hexdigest()


CorrectionJobView = DurableCorrectionJob | WaitingCorrectionJob


@dataclass(frozen=True, slots=True)
class CorrectionAdmission:
    """What a public submission answers: the job as it is now and whether this call made it."""

    job: CorrectionJobView
    created: bool


class _ClaimRefusedError(RuntimeError):
    """A claimed job cannot start; it ends in ``state`` before any work."""

    def __init__(self, state: CorrectionJobState, reason: str) -> None:
        super().__init__(reason)
        self.state = state
        self.reason = reason


class CorrectionQueueRefusedError(CorrectionRuntimeError):
    """The queue could not store the request; ``refusal`` names the setting and the usage."""

    def __init__(self, refusal: QueueRefusal) -> None:
        super().__init__(refusal.code)
        self.refusal = refusal


class DurableCorrectionDispatcher:
    """Accept every request into the durable queue and own each job once it has started."""

    def __init__(
        self,
        *,
        runtime: DurableCorrectionRuntime,
        planning_factory: PlanningInvocationFactory,
        max_concurrent_jobs: int,
        queue: QueueSettings,
        shutdown_timeout_seconds: float,
    ) -> None:
        self._runtime = runtime
        self._planning_factory = planning_factory
        self._execution_slots = asyncio.Semaphore(max_concurrent_jobs)
        self._max_concurrent_jobs = max_concurrent_jobs
        self._queue = runtime.store.waiting_queue(queue)
        self._pump = QueuePump(
            start_next=self._claim_one,
            settle_due=self._settle_due,
            own=self._own_pass,
            scan_interval_seconds=queue.scan_interval_seconds,
            logger=_LOGGER,
        )
        self._passes: set[asyncio.Task[None]] = set()
        # Claims this process holds; ``_unstarted`` are those whose inputs the queue still keeps.
        self._claims: dict[str, QueueClaim] = {}
        self._unstarted: set[str] = set()
        self._waiting = 0
        self._shutdown_timeout_seconds = shutdown_timeout_seconds
        self._lock = asyncio.Lock()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._pending_starts: dict[
            str,
            tuple[Callable[[], Coroutine[Any, Any, object]], CorrectionJobState],
        ] = {}
        self._interrupts: dict[str, asyncio.Task[None]] = {}
        self._priors: dict[str, PriorGenerationMaterial] = {}
        self._closing = False
        self._close_task: asyncio.Task[None] | None = None
        self._instance: StoreInstanceHold | None = None

    async def submit(
        self,
        envelope: CorrectionJobSubmissionEnvelope,
        source: bytes,
        actor_id: str,
        user_mask: bytes | None = None,
        *,
        edit_entry: bool = False,
    ) -> CorrectionAdmission:
        # Decision 562: the edit-job marker switches the ledger fold on, so only the Images
        # Edit entry (``edit_entry=True``) may submit it and it always does; the generic
        # route (default False) refuses a marked request, and an unmarked Images Edit one.
        if (envelope.request.edit_job is not None) != edit_entry:
            raise ValueError("edit_job is set exactly by the Images Edit entry")
        if IN_PROCESS_JOB_ID.fullmatch(envelope.request.request_id) is not None:
            raise ValueError("correction job id is reserved for in-process submissions")
        if EDIT_REFERENCE_PLAN_SHA256 in (envelope.request.upstream_metadata or {}):
            raise ValueError("edit reference plans are supplied by in-process submissions")
        if GENERATION_EDIT_SCOPE_KEY in (envelope.request.upstream_metadata or {}):
            raise ValueError("a generation edit scope is supplied by in-process submissions")
        if GENERATION_SOURCE_ORIGIN_KEY in (envelope.request.upstream_metadata or {}):
            raise ValueError("a generated source is declared by in-process submissions")
        if (envelope.user_mask is None) != (user_mask is None):
            raise UserMaskError(MASK_METADATA_MISMATCH)
        if self._closing:
            raise CorrectionRuntimeAdmissionError("correction dispatcher is closing")
        # No lock: the store serializes the write, so uploads and polls never wait for a claim.
        admission = await run_non_abandonable_thread(
            self._accept, envelope, source, actor_id, user_mask
        )
        if admission is None:
            # A job older than the queue keeps its replay path, which starts it if it must.
            legacy = await self._submit(envelope, source, actor_id, None, user_mask)
            return CorrectionAdmission(legacy.job, legacy.created)
        await self._count_waiting()
        self._pump.kick()
        return admission

    def _accept(
        self,
        envelope: CorrectionJobSubmissionEnvelope,
        source: bytes,
        actor_id: str,
        user_mask: bytes | None,
    ) -> CorrectionAdmission | None:
        """Refuse, replay or store one request; None for a job that never was in the queue."""

        job_id = envelope.request.request_id
        owner = self._queue.receipt(job_id)
        job = self._runtime.store.get_job(job_id)
        held = owner.actor_id if owner is not None else None if job is None else job.actor_id
        if held is not None and held != actor_id:
            raise CorrectionAuthenticationError(403, "correction_job_forbidden")
        prepared, _references, _planning = self._runtime.prepare(
            envelope.request,
            source_bytes=source,
            source_media_type=envelope.source_media_type,
            reference_bundle=envelope.reference_bundle,
            evaluated_at=_utc_now(),
            user_mask=user_mask,
        )
        key = envelope.idempotency_key
        receipt = self._queue.find(actor_id=actor_id, idempotency_key=key)
        created = False
        if receipt is None:
            if job is not None and owner is None:
                return None
            began = time.monotonic()
            try:
                receipt, created = self._queue.accept(
                    job_id=job_id,
                    actor_id=actor_id,
                    idempotency_key=key,
                    request_sha256=prepared.request_sha256,
                    config_sha256=self._runtime.config_sha256,
                    parts=prepared.queue_parts(key),
                )
            except (OSError, QueueError, CorrectionJobDriverError) as error:
                raise self._refusal(error, began) from error
        if (receipt.job_id, receipt.request_sha256) != (job_id, prepared.request_sha256):
            raise CorrectionJobConflictError("idempotency key was used for another request")
        view = self.view(job_id, actor_id)
        if view is None:
            raise CorrectionRuntimeError("accepted correction job is unreadable")
        return CorrectionAdmission(view, created)

    def _refusal(self, error: Exception, began: float) -> Exception:
        refusal = queue_refusal(
            error,
            queue_block="correction.service.queue",
            busy_setting="correction.store.busy_timeout_ms",
            busy_timeout_ms=self._runtime.store.busy_timeout_ms,
            waited_ms=round((time.monotonic() - began) * 1000),
        )
        if refusal is None:
            return error
        if refusal.status == 409:
            # Another request holds this key or this job id.
            return CorrectionJobConflictError(refusal.code)
        return CorrectionQueueRefusedError(refusal)

    def view(
        self, job_id: str, actor_id: str, *, hide_foreign: bool = False
    ) -> CorrectionJobView | None:
        """The owner's job: its store row once it started, else its place in the queue."""

        # The queue is read first: a job claimed in between then has its row below.
        place = self.place(job_id, actor_id)
        job = self._runtime.store.get_job(job_id)
        if job is not None:
            if job.actor_id == actor_id:
                return job
            if hide_foreign:
                return None
            raise CorrectionAuthenticationError(403, "correction_job_forbidden")
        if place is not None:
            return WaitingCorrectionJob(place)
        if hide_foreign:
            return None
        try:
            receipt = self._queue.receipt(job_id)
        except ValueError:
            return None
        if receipt is not None:
            raise CorrectionAuthenticationError(403, "correction_job_forbidden")
        return None

    def stored_view(self, job_id: str) -> CorrectionJobView | None:
        """The job whoever owns it, for an in-process caller that checks the actor itself."""

        try:
            receipt = self._queue.receipt(job_id)
        except ValueError:
            receipt = None
        if receipt is None:
            return self._runtime.store.get_job(job_id)
        return self.view(job_id, receipt.actor_id)

    def place(self, job_id: str, actor_id: str) -> QueuePosition | None:
        try:
            return self._queue.position(job_id, actor_id=actor_id)
        except ValueError:
            return None  # Not a queue identifier, so no queued job of this actor.

    def place_of(self, job: CorrectionJobView, actor_id: str) -> QueuePosition | None:
        """The queue block that belongs to the job as it was just read."""

        if isinstance(job, WaitingCorrectionJob):
            return job.place
        place = self.place(job.job_id, actor_id)
        return None if place is None else place_of_row(place, ended=job.state.is_terminal)

    def not_started(self, job_id: str, actor_id: str) -> bool:
        """Whether this actor's job has no store row yet, or ended without ever having one."""

        return isinstance(self.view(job_id, actor_id, hide_foreign=True), WaitingCorrectionJob)

    async def submit_in_process(
        self,
        envelope: CorrectionJobSubmissionEnvelope,
        source: bytes,
        actor_id: str,
        *,
        prior: PriorGenerationMaterial,
        user_references: tuple[UserSuppliedReference, ...] = (),
        user_mask: bytes | None = None,
    ) -> CorrectionSubmission:
        """Submit a generate-then-correct job (GEN-CORRECT): the generation job's trusted
        ledger and frozen bundle replace the planner call and the retrieval.

        Only a job in the reserved id namespace is admitted, and never together with a curator
        bundle or explicit references (those keep the standalone path). The edit marker must
        agree with the trusted prior ledger, including a typed input-canvas E1c edit; the one
        exception is the empty ledger of a declared planner stop (``prior_edit_intent_matches``).
        ``user_references``
        (E1c, decision 497) are the user-supplied reference class: the request metadata must
        declare exactly these digests, subjects and order, so the request digest binds them; the
        bytes are stored as the job's own artifacts before planning starts.
        """

        if not isinstance(prior, PriorGenerationMaterial):
            raise TypeError("prior generation material is invalid")
        request = envelope.request
        if (
            IN_PROCESS_JOB_ID.fullmatch(request.request_id) is None
            or not prior_edit_intent_matches(request, prior.ledger)
            or envelope.reference_bundle is not None
            or request.explicit_reference_ids
        ):
            raise ValueError("in-process correction submission is not admissible")
        plan = prior.edit_reference_plan
        metadata = request.upstream_metadata or {}
        scope = generation_scope(request.request_id, metadata)
        if metadata.get(EDIT_REFERENCE_PLAN_SHA256) != (None if plan is None else plan.sha256) or (
            plan is not None and plan.source_sha256 != request.source_sha256
        ):
            raise ValueError("in-process edit reference plan does not match")
        if GENERATION_EDIT_SCOPE_KEY in metadata and (request.edit_job is None or scope is None):
            # The user's scope belongs to a typed edit of the generation job this request names.
            raise ValueError("in-process edit scope is not admissible")
        part = envelope.user_mask
        if (scope == SCOPE_USER_MASK) != (part is not None and user_mask is not None):
            raise UserMaskError(MASK_METADATA_MISMATCH)
        if part is not None and user_mask is not None:
            issue = user_mask_part_issue(
                part.role,
                part.media_type,
                part.byte_count,
                part.sha256,
                part_media_type=USER_MASK_MEDIA_TYPE,
                data=user_mask,
            )
            if issue is not None:
                raise UserMaskError(issue)
            if any(item.sha256 == part.sha256 for item in user_references):
                raise UserMaskError(REFERENCE_SENT_AS_MASK)
        if GENERATION_SOURCE_ORIGIN_KEY in metadata and (
            request.edit_job is not None
            or not is_generated_candidate(request.request_id, metadata)
            or metadata.get("candidate_sha256") != request.source_sha256
        ):
            raise ValueError("in-process source origin is not admissible")
        try:
            declared = declared_user_references(request.upstream_metadata)
        except UserReferenceError:
            raise ValueError("in-process correction submission is not admissible") from None
        if declared != tuple((item.sha256, item.subject) for item in user_references):
            # The digest-bound declaration and the bytes must be the same set, in the same order.
            raise ValueError("in-process correction submission is not admissible")
        return await self._submit(envelope, source, actor_id, prior, user_mask, user_references)

    async def _submit(
        self,
        envelope: CorrectionJobSubmissionEnvelope,
        source: bytes,
        actor_id: str,
        prior: PriorGenerationMaterial | None,
        user_mask: bytes | None = None,
        user_references: tuple[UserSuppliedReference, ...] = (),
    ) -> CorrectionSubmission:
        """Register one job at once and start it in the next free slot, ahead of the queue.

        For a child of a running generation, whose material exists only in memory and which must
        not wait behind the public line it already passed, and for a job older than the queue.
        """

        # Decision 384: a declared mask without bytes, or bytes without a declaration, would
        # otherwise run unmasked or silently ignore the mask; refuse it by name before any write.
        if (envelope.user_mask is None) != (user_mask is None):
            raise UserMaskError(MASK_METADATA_MISMATCH)
        async with self._lock:
            self._require_open_locked()
            existing = await run_non_abandonable_thread(
                self._runtime.store.get_job,
                envelope.request.request_id,
            )
            if existing is not None and existing.actor_id != actor_id:
                raise CorrectionAuthenticationError(403, "correction_job_forbidden")
            try:
                submission = await run_non_abandonable_thread(
                    self._runtime.submit,
                    envelope.request,
                    actor_id=actor_id,
                    source_bytes=source,
                    source_media_type=envelope.source_media_type,
                    reference_bundle=envelope.reference_bundle,
                    idempotency_key=envelope.idempotency_key,
                    evaluated_at=_utc_now(),
                    user_mask=user_mask,
                )
            except (CorrectionPromptBudgetError, KeepUnchangedOverrideError):
                # A refusal of the request before any write: an already-admitted job of the
                # same id must not be failed because a replay was refused.
                raise
            except Exception:
                await run_non_abandonable_thread(
                    self._runtime.record_background_failure,
                    envelope.request.request_id,
                )
                raise
            if submission.job.state is CorrectionJobState.QUEUED:
                if user_references:
                    # Before planning starts, so every route attempt finds the whole set.
                    try:
                        await run_non_abandonable_thread(
                            self._runtime.store_user_references,
                            submission.job.job_id,
                            user_references,
                        )
                    except Exception:
                        await run_non_abandonable_thread(
                            self._runtime.record_background_failure,
                            envelope.request.request_id,
                        )
                        raise
                if prior is not None:
                    self._priors[submission.job.job_id] = prior
                try:
                    await self._start_planning_locked(submission, source)
                except BaseException:
                    # The ledger and bundle of a job whose start failed are never kept.
                    self._priors.pop(submission.job.job_id, None)
                    raise
            return submission

    async def authorize_candidates(
        self,
        job_id: str,
        *,
        authorization: PlanReviewAuthorization,
        expected_etag: str,
        actor_id: str,
    ) -> DurableCorrectionJob:
        async with self._lock:
            self._require_open_locked()
            await self._require_owner_locked(job_id, actor_id)
            job = await run_non_abandonable_thread(
                self._runtime.authorize_registered_candidates,
                job_id,
                expected_etag=expected_etag,
                authorization_id=authorization.authorization_id,
            )
            self._start_candidates_locked(job)
            return job

    async def review_candidate(
        self,
        job_id: str,
        *,
        decision: CandidateReviewDecision,
        expected_etag: str,
        actor_id: str,
        relation_attestation: RelationCandidateAttestation | None = None,
    ) -> DurableCorrectionJob:
        async with self._lock:
            self._require_open_locked()
            await self._require_owner_locked(job_id, actor_id)
            job = await run_non_abandonable_thread(
                self._runtime.review_candidate,
                job_id,
                decision=decision,
                expected_etag=expected_etag,
                relation_attestation=relation_attestation,
            )
            if decision is CandidateReviewDecision.REJECT:
                self._start_candidates_locked(job)
            await self._settle_receipt_locked(job_id)
            return job

    async def cancel(
        self,
        job_id: str,
        *,
        expected_etag: str,
        actor_id: str,
    ) -> CorrectionJobView:
        async with self._lock:
            # An interrupt started now would outlive the drain and the store's lock.
            self._require_open_locked()
            view = await run_non_abandonable_thread(self.view, job_id, actor_id)
            if isinstance(view, WaitingCorrectionJob):
                return await self._cancel_waiting_locked(view, expected_etag)
            await self._require_owner_locked(job_id, actor_id)
            job = await run_non_abandonable_thread(
                self._runtime.request_cancel,
                job_id,
                expected_etag=expected_etag,
            )
            if not job.state.is_terminal and job_id in self._unstarted:
                # No work of it began, so there is nothing to interrupt.
                await self._end_unstarted_locked(
                    self._claims[job_id], CorrectionJobState.CANCELLED, "queue_cancelled"
                )
                current = await run_non_abandonable_thread(self._runtime.store.get_job, job_id)
                return job if current is None else current
            if not job.state.is_terminal and job_id not in self._interrupts:
                self._start_interrupt_locked(job_id)
            await self._settle_receipt_locked(job_id)
            return job

    async def _cancel_waiting_locked(
        self, view: WaitingCorrectionJob, expected_etag: str
    ) -> CorrectionJobView:
        """End a job without a row. Claims run under the same lock, so none can pass it."""

        if view.state.is_terminal:
            return view
        if view.etag != expected_etag:
            raise CorrectionJobConflictError("correction job ETag is stale")
        if view.job_id in self._unstarted:
            await self._end_unstarted_locked(
                self._claims[view.job_id], CorrectionJobState.CANCELLED, "queue_cancelled"
            )
        else:
            await run_non_abandonable_thread(
                functools.partial(self._queue.cancel_waiting, view.job_id, actor_id=view.actor_id)
            )
        await self._count_waiting()
        ended = await run_non_abandonable_thread(self.view, view.job_id, view.actor_id)
        if ended is None:
            raise CorrectionRuntimeError("cancelled correction job is unreadable")
        return ended

    # --- queue -----------------------------------------------------------------------

    def hold_dispatch_while(self, held: Callable[[], bool]) -> None:
        """Hold dispatch while the supplied condition is true."""

        self._pump.held = held

    def bind_dispatch_drain(self, drain: DrainController) -> None:
        self._pump.drain = drain

    def stop_dispatch(self) -> None:
        self._pump.stop()

    def _own_pass(self, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(work, name="correction-queue-pass")
        self._passes.add(task)
        task.add_done_callback(self._passes.discard)
        return task

    async def _count_waiting(self) -> None:
        self._waiting = await run_non_abandonable_thread(self._queue.waiting_count)

    async def _claim_one(self) -> bool:
        """Start or settle the next job in line; False when no waiting job can start."""

        async with self._lock:
            # A child or a follow-up already waiting for a slot counts, so it goes first.
            if (
                not self._pump.may_start()
                or len(self._tasks) + len(self._unstarted) >= self._max_concurrent_jobs
            ):
                return False
            result = await run_non_abandonable_thread(
                functools.partial(
                    self._queue.claim_next,
                    execution_seconds=self._runtime.job_seconds,
                    may_start=self._pump.may_start,
                    start_fence=self._pump.start_fence,
                )
            )
            if result is None:
                return False
            if isinstance(result, QueueClaim):
                await self._start_claim_locked(result)
            await self._count_waiting()
            return True

    async def _settle_due(self) -> None:
        """Retry what a transient failure left behind, then end what waited too long."""

        async with self._lock:
            if self._closing:
                return
            for job_id in tuple(self._claims):
                if job_id in self._unstarted:
                    await self._start_unstarted_locked(job_id)
                elif job_id not in self._tasks:
                    await self._settle_receipt_locked(job_id)
        while (
            not self._closing
            and await run_non_abandonable_thread(self._queue.expire_next) is not None
        ):
            pass
        await self._count_waiting()

    async def _start_unstarted_locked(self, job_id: str) -> None:
        """Start a claimed job from the queue's own copy of its inputs."""

        if not self._pump.may_start():
            return
        held = self._claims[job_id]
        restored = await run_non_abandonable_thread(
            functools.partial(self._queue.restore_claim, job_id, token=held.token)
        )
        if isinstance(restored, QueueClaim):
            await self._start_claim_locked(restored)
        elif restored is not None:
            # The queue ended it (deadline passed or input lost); a registered row follows.
            await run_non_abandonable_thread(
                functools.partial(
                    self._runtime.end_unstarted,
                    job_id,
                    state=CorrectionJobState(restored.state),
                    reason_code=restored.reason or restored.state,
                )
            )
            self._forget_claim(job_id)

    async def _start_claim_locked(self, claim: QueueClaim) -> None:
        """Register the job, take its inputs over and start it, in this order.

        A stop, a drain or a close before the hand-over leaves the inputs in the queue, so the
        next start runs the job from them. No work of the job runs before the hand-over, so none
        is done twice.
        """

        job_id = claim.receipt.job_id
        self._claims[job_id] = claim
        self._unstarted.add(job_id)
        if not self._pump.may_start():
            return
        try:
            source = await run_non_abandonable_thread(self._register_claim, claim)
        except _ClaimRefusedError as refusal:
            await self._end_unstarted_locked(claim, refusal.state, refusal.reason)
            return
        except Exception as error:
            # Nothing began: the job keeps its claim and the next scan starts it again.
            _LOGGER.error(
                "correction_claim_not_started",
                extra={"job_id": job_id, "error_type": type(error).__name__},
            )
            return
        if source is None:
            return
        self._unstarted.discard(job_id)
        try:
            submission = await run_non_abandonable_thread(
                functools.partial(self._runtime.recover_submission, job_id, evaluated_at=_utc_now())
            )
            await self._start_planning_locked(submission, source, from_line=True)
        except Exception as error:
            _LOGGER.error(
                "correction_claim_start_failed",
                extra={"job_id": job_id, "error_type": type(error).__name__},
            )
            await run_non_abandonable_thread(self._runtime.record_background_failure, job_id)
            await self._settle_receipt_locked(job_id)

    def _register_claim(self, claim: QueueClaim) -> bytes | None:
        """The source once the job owns its inputs, or None if a drain or a close came first."""

        receipt = claim.receipt
        if receipt.config_sha256 != self._runtime.config_sha256:
            # Admission judged the request under another profile.
            raise _ClaimRefusedError(CorrectionJobState.FAILED, "config_changed")
        if receipt.deadline_at is None:
            raise _ClaimRefusedError(CorrectionJobState.FAILED, "queue_clock_invalid")
        try:
            prepared, key = PreparedCorrection.from_queue(claim)
            self._runtime.register(
                prepared,
                actor_id=receipt.actor_id,
                idempotency_key=key,
                deadline_at=receipt.deadline_at,
                queue_claim=(self._queue, claim),
            )
            if not self._queue.release_inputs(
                claim, may_start=self._pump.may_start, start_fence=self._pump.start_fence
            ):
                return None
        except QueueError as error:
            late = error.code == "deadline_exceeded"
            raise _ClaimRefusedError(
                CorrectionJobState.TIMED_OUT if late else CorrectionJobState.FAILED, error.code
            ) from error
        except (CorrectionJobConflictError, CorrectionRuntimeError) as error:
            raise _ClaimRefusedError(CorrectionJobState.FAILED, "queued_request_refused") from error
        return prepared.source_bytes

    async def _end_unstarted_locked(
        self, claim: QueueClaim, state: CorrectionJobState, reason: str
    ) -> None:
        """End a claimed job that never started. A failed write leaves it to the next scan."""

        job_id = claim.receipt.job_id
        try:
            job = await run_non_abandonable_thread(
                functools.partial(
                    self._runtime.end_unstarted, job_id, state=state, reason_code=reason
                )
            )
            if job is None:
                await run_non_abandonable_thread(
                    functools.partial(self._queue.finish, claim, state=state, reason=reason)
                )
                self._forget_claim(job_id)
            else:
                self._unstarted.discard(job_id)
                await self._settle_receipt_locked(job_id)
        except QueueError as error:
            # The receipt no longer belongs to this claim: nothing of it is left to end here.
            _LOGGER.error("correction_claim_lost", extra={"job_id": job_id, "code": error.code})
            self._forget_claim(job_id)
        except Exception as error:
            _LOGGER.error(
                "correction_claim_not_ended",
                extra={"job_id": job_id, "error_type": type(error).__name__},
            )

    async def _settle_receipt_locked(self, job_id: str) -> None:
        """Copy the stored end of a job onto its queue receipt; the store is the authority."""

        claim = self._claims.get(job_id)
        if claim is None or job_id in self._unstarted:
            return
        try:
            job = await run_non_abandonable_thread(self._runtime.store.get_job, job_id)
            if job is None or not job.state.is_terminal:
                return
            await run_non_abandonable_thread(
                functools.partial(
                    self._queue.finish,
                    claim,
                    state=job.state,
                    reason=job.reason_code or job.state.value,
                )
            )
        except QueueError as error:
            _LOGGER.error("correction_receipt_lost", extra={"job_id": job_id, "code": error.code})
        except Exception as error:
            # The scan, or the next start, writes it again.
            _LOGGER.error(
                "correction_receipt_pending",
                extra={"job_id": job_id, "error_type": type(error).__name__},
            )
            return
        self._forget_claim(job_id)

    def _forget_claim(self, job_id: str) -> None:
        self._claims.pop(job_id, None)
        self._unstarted.discard(job_id)

    def _claims_not_begun(self) -> dict[str, QueueClaim]:
        """Claimed jobs none of whose work ever ran: the queue still holds their inputs."""

        found: dict[str, QueueClaim] = {}
        after = 0
        while (entry := self._queue.pending_claim(after=after)) is not None:
            after, job_id, token = entry
            job = self._runtime.store.get_job(job_id)
            if job is None or (
                job.state in {CorrectionJobState.SUBMITTED, CorrectionJobState.QUEUED}
                and not self._queue.inputs_released(job_id)
            ):
                receipt = self._queue.receipt(job_id)
                if receipt is not None:
                    found[job_id] = QueueClaim(receipt, token, ())
        return found

    async def _recover_claims_locked(self) -> None:
        """Take over every claim of the stopped process: keep it, settle it or start it."""

        after = 0
        while (
            entry := await run_non_abandonable_thread(
                functools.partial(self._queue.pending_claim, after=after)
            )
        ) is not None:
            after, job_id, token = entry
            if job_id in self._unstarted:
                await self._start_unstarted_locked(job_id)
                continue
            try:
                self._claims[job_id] = await run_non_abandonable_thread(
                    functools.partial(self._queue.adopt_claim, job_id, token=token)
                )
            except QueueError as error:
                _LOGGER.error(
                    "correction_claim_not_adopted", extra={"job_id": job_id, "code": error.code}
                )
                continue
            await self._settle_receipt_locked(job_id)

    async def wait_job_idle(self, job_id: str) -> bool:
        """Wait (bounded by the shutdown deadline) until neither an owner task nor an
        interrupt task of this job runs; True when it is idle."""

        tasks = [
            task
            for task in (self._tasks.get(job_id), self._interrupts.get(job_id))
            if task is not None
        ]
        if not tasks:
            return True
        _done, pending = await asyncio.wait(tasks, timeout=self._shutdown_timeout_seconds)
        return not pending

    async def recover(self) -> None:
        """Pause ambiguous work and resume only integrity-checked queued jobs."""

        async with self._lock:
            # A dispatcher is single-use (review S4 N1): once close has begun nothing is
            # recovered or started again, so close never releases the store's lock under
            # work this dispatcher started.
            self._require_open_locked()
            # S4: one process per local store; a second process is refused here, before its
            # recovery could fail the first one's live jobs (held until close).
            self._instance = ensure_store_instance(
                self._instance, self._runtime.store.database_path
            )
            # The store treats every PLANNING or CANDIDATE_RUNNING job as interrupted by a
            # restart. Once this dispatcher owns work those jobs are live, so a repeated
            # call must not run it: it would fail a running edit as
            # ``restart_after_ambiguous_work`` while its owner task is still dispatching.
            first = not (self._tasks or self._interrupts or self._claims)
            if first:
                await run_non_abandonable_thread(self._queue.recover)
                not_begun = await run_non_abandonable_thread(self._claims_not_begun)
                self._claims.update(not_begun)
                self._unstarted.update(not_begun)
                try:
                    await run_non_abandonable_thread(
                        lambda: self._runtime.store.recover_interrupted(
                            automatic_settler=self._runtime.settle_recovered_automatic,
                            not_begun=frozenset(not_begun),
                        )
                    )
                except CorrectionJobLimitError:
                    # The human-queue bound refuses startup. No work runs on a refused
                    # startup (no authorizer, SAM or grant minting, no candidates): settle
                    # only the outcomes that need none, leave the other rests logged for the
                    # next startup, then surface the same refusal (R-070).
                    await self._settle_resting_automatic_locked(allow_work=False)
                    raise
            # R3-A3 T11: purge the automatic reference images of ended jobs and of
            # expired or unverifiable bundles. Each failure was already logged per job,
            # its job stays a purge target and its material reload fails closed, so a
            # cleanup failure is reported here without blocking recovery.
            try:
                await run_non_abandonable_thread(
                    sweep_auto_reference_retention, self._runtime.store, now=_utc_now()
                )
            except CorrectionJobStoreError as error:
                _LOGGER.error(
                    "auto_reference_retention_sweep_incomplete",
                    extra={"error_type": type(error).__name__},
                )
            # R3-AUTO-MODE: an automatic job never waits for a person after a restart; it
            # proceeds (plan or route step) or ends unverified/terminal. Resting jobs are
            # settled first, in bounded batches, and never counted against the human
            # queue bound: recovery must not abort before every one is settled (R-070).
            # The runnable snapshot is taken first so jobs settled below do not inflate
            # its bound; its refusal is raised only after the resting jobs are settled.
            runnable_error: CorrectionJobLimitError | None = None
            runnable: tuple[DurableCorrectionJob, ...] = ()
            try:
                runnable = await run_non_abandonable_thread(self._runtime.store.runnable_jobs)
            except CorrectionJobLimitError as error:
                runnable_error = error
            # A refused runnable snapshot is a refused startup too: no work runs (same
            # rule as the recovery bound above), the refusal is raised after the settle.
            await self._settle_resting_automatic_locked(allow_work=runnable_error is None)
            if runnable_error is not None:
                raise runnable_error
            for job in runnable:
                if job.job_id in self._tasks or job.job_id in self._unstarted:
                    continue
                try:
                    if await self._end_if_profile_changed(job):
                        continue
                    if job.state is CorrectionJobState.QUEUED:
                        submission = await run_non_abandonable_thread(
                            self._runtime.recover_submission,
                            job.job_id,
                            evaluated_at=_utc_now(),
                        )
                        source_record = next(
                            item
                            for item in await run_non_abandonable_thread(
                                self._runtime.store.artifacts_for_job,
                                job.job_id,
                            )
                            if item.kind is CorrectionArtifactKind.SOURCE_IMAGE
                        )
                        source = await run_non_abandonable_thread(
                            self._runtime.store.read_artifact,
                            source_record.artifact_id,
                        )
                        await self._start_planning_locked(submission, source, from_line=True)
                    elif job.state is CorrectionJobState.CANDIDATE_QUEUED:
                        self._start_candidates_locked(job)
                except Exception:
                    await run_non_abandonable_thread(
                        self._runtime.record_background_failure,
                        job.job_id,
                    )
            if first:
                await self._recover_claims_locked()
            await self._count_waiting()
        self._pump.kick()

    async def _end_if_profile_changed(self, job: DurableCorrectionJob) -> bool:
        """End a job of the queue that was accepted under another profile, before more work."""

        def end() -> bool:
            try:
                receipt = self._queue.receipt(job.job_id)
            except ValueError:
                return False  # Not a queue identifier.
            if receipt is None or receipt.config_sha256 == self._runtime.config_sha256:
                return False
            self._runtime.end_profile_changed(job)
            return True

        return await run_non_abandonable_thread(end)

    def counters(self) -> SignalCounters:
        """The ``SignalSource`` reading for ``service-signals/1``: jobs at work and in line.

        ``queue_limit`` 0 means the line has no count limit. During a drain the durable line is
        not owned work: it stays on disk for the next start, so it never holds the drain open.
        Worst case the read is one job stale.
        """

        owned = len(self._tasks)
        running = min(owned, self._max_concurrent_jobs)
        waiting = self._waiting if self._pump.may_start() else 0
        return SignalCounters(
            state="draining" if self._closing else "serving",
            requests_limit=self._max_concurrent_jobs,
            requests_active=owned,
            queue_limit=0,
            queue_depth=waiting + owned - running,
            slots_total=self._max_concurrent_jobs,
            slots_busy=running,
            loaded=True,
            unit="requests",
        )

    async def close(self) -> None:
        if self._close_task is None:
            self._closing = True
            self.stop_dispatch()
            self._close_task = asyncio.create_task(
                self._close_owned(),
                name="correction-dispatcher-close",
            )
        await wait_non_abandonable_task(self._close_task)

    @property
    def released(self) -> bool:
        """The drain's release proof: the close succeeded, no job task is owned and the store's
        instance lock is no longer held. A job cancelled by the close is settled before it
        (decision 384: ``completed_unverified`` with its stored candidate, else imageless
        ``cancelled`` or a terminal failure, never ``passed``); ``recover_interrupted`` only
        handles a hard kill.
        """
        close = self._close_task
        return (
            close is not None
            and close.done()
            and not close.cancelled()
            and close.exception() is None
            and not self._tasks
            and not self._interrupts
            and not self._passes
            and (self._instance is None or not self._instance.held)
        )

    async def _settle_resting_automatic_locked(self, *, allow_work: bool = True) -> None:
        """Settle every resting automatic job, one bounded store batch at a time.

        Each job is attempted once (the cursor only moves forward). A job that cannot be
        settled normally is failed closed through the background-failure path; neither
        outcome aborts recovery or starts a job twice. ``allow_work=False`` (a refused
        startup) settles only outcomes that need no work and launches no candidates; the
        other rests stay for the next recovery.
        """

        cursor: str | None = None
        while True:
            batch = await run_non_abandonable_thread(
                functools.partial(self._runtime.store.automatic_resting_jobs, after_job_id=cursor)
            )
            if not batch:
                return
            for rested in batch:
                cursor = rested.job_id
                if rested.job_id in self._tasks:
                    continue
                try:
                    if await self._end_if_profile_changed(rested):
                        continue
                    settled = await run_non_abandonable_thread(
                        functools.partial(
                            self._runtime.settle_resting_automatic, rested, allow_work=allow_work
                        )
                    )
                    if allow_work and settled.state is CorrectionJobState.CANDIDATE_QUEUED:
                        self._start_candidates_locked(settled)
                except Exception:
                    try:
                        await run_non_abandonable_thread(
                            self._runtime.record_background_failure,
                            rested.job_id,
                        )
                    except Exception as error:
                        _LOGGER.error(
                            "automatic_recovery_settle_failed",
                            extra={"error_type": type(error).__name__},
                        )

    async def _close_owned(self) -> None:
        try:
            await self._drain_owned()
        finally:
            # Every owned task has ended here (cancelled ones were awaited).
            if self._instance is not None:
                self._instance.release()

    async def _drain_owned(self) -> None:
        # Without the lock, which a launch in progress may hold: running jobs are cancelled now,
        # and since ``close`` set the flag no launch can add a task to this snapshot.
        self._pending_starts.clear()
        forget_abandoned(self._passes)
        tasks = tuple(self._tasks.values()) + tuple(self._interrupts.values())
        for task in tasks:
            task.cancel()
        # A pass sees the closing flag and ends by itself after its current store call.
        tasks += tuple(self._passes)
        pending: set[asyncio.Task[None]] = set()
        if tasks:
            _done, pending = await asyncio.wait(
                tasks,
                timeout=self._shutdown_timeout_seconds,
            )
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        async with self._lock:
            # A launch that a request began has ended too, so nothing writes the store any more.
            self._priors.clear()
        await self._runtime.close()
        if pending:
            raise CorrectionRuntimeError(
                "correction dispatcher did not drain within its shutdown deadline"
            )

    async def _start_planning_locked(
        self,
        submission: CorrectionSubmission,
        source: bytes,
        *,
        from_line: bool = False,
    ) -> None:
        """Build the planning call of a stored job and start it.

        ``from_line``: a job of the public line, which a drain that began meanwhile leaves queued
        in the store for the next start. A child of a running generation still runs.
        """

        if submission.job.job_id in self._tasks:
            return
        prior = self._priors.get(submission.job.job_id)
        if prior is None and IN_PROCESS_JOB_ID.fullmatch(submission.job.job_id) is not None:
            # Fail closed: this job was admitted with a prior ledger and bundle that a
            # restart lost; planning or retrieving again would break the binding.
            raise CorrectionRuntimeError("in-process prior generation material is unavailable")
        try:
            if prior is None:
                invocation = await run_non_abandonable_thread(
                    self._planning_factory, submission, source
                )
            else:
                # The gate validates the edit reference plan during construction.
                invocation = await run_non_abandonable_thread(
                    self._planning_factory, submission, source, prior=prior
                )
                if invocation.prior is not prior:
                    raise CorrectionRuntimeError(
                        "planning invocation lost prior generation material"
                    )
        except Exception:
            await run_non_abandonable_thread(
                self._runtime.record_background_failure,
                submission.job.job_id,
            )
            raise
        if from_line and not self._pump.may_start():
            return
        self._start_locked(
            submission.job.job_id,
            lambda: self._plan_then_authorize(submission, invocation),
            required_state=CorrectionJobState.QUEUED,
        )

    async def _plan_then_authorize(
        self,
        submission: CorrectionSubmission,
        invocation: CorrectionGateInvocation,
    ) -> None:
        """Plan once; an automatic job then mints its authorization and runs candidates.

        The mint (including its SAM preview) runs off the event loop. A refusal ends the
        job in a terminal state before any candidate, so nothing here can double-dispatch.
        """

        try:
            job, _ = await self._runtime.execute_planning(submission, invocation)
        finally:
            # The prior material is needed only by planning (the ledger and bundle are
            # persisted with the planning evidence); never keep it longer than that.
            self._priors.pop(submission.job.job_id, None)
        if (
            job.state is CorrectionJobState.AWAITING_PLAN_REVIEW
            and job.candidate_review_mode == "automatic"
        ):
            queued = await run_non_abandonable_thread(
                self._runtime.authorize_automatically, job.job_id
            )
            if queued.state is CorrectionJobState.CANDIDATE_QUEUED:
                await self._runtime.run_candidates(queued.job_id, expected_etag=queued.etag)
        elif (
            job.state is CorrectionJobState.CANDIDATE_QUEUED
            and job.candidate_review_mode == "automatic"
            and job.reason_code in {BEST_EFFORT_QUEUED, UNPLANNED_DISPATCH_QUEUED}
        ):
            # Older versions could queue a fallback without a reviewed authorization; a path B
            # planning dispatch (decision 1050) runs on its stored record instead of one.
            await self._runtime.run_candidates(job.job_id, expected_etag=job.etag)

    def _start_candidates_locked(self, job: DurableCorrectionJob) -> None:
        self._start_locked(
            job.job_id,
            lambda: self._runtime.run_candidates(job.job_id, expected_etag=job.etag),
            required_state=CorrectionJobState.CANDIDATE_QUEUED,
        )

    def _start_locked(
        self,
        job_id: str,
        start: Callable[[], Coroutine[Any, Any, object]],
        *,
        required_state: CorrectionJobState,
    ) -> None:
        if self._closing:
            return  # The stored job stays runnable for the next start.
        if job_id in self._tasks:
            if job_id in self._pending_starts:
                raise CorrectionRuntimeError("correction job already has a pending successor")
            self._pending_starts[job_id] = (start, required_state)
            return

        async def owned() -> None:
            try:
                async with self._execution_slots:
                    await start()
            except asyncio.CancelledError:
                raise
            except CorrectionPlanningAlreadyActiveError:
                # A refused duplicate start leaves the active owner and the job intact.
                pass
            except Exception:
                await run_non_abandonable_thread(
                    self._runtime.record_background_failure,
                    job_id,
                )
            finally:
                # A close may cancel this task while it waits for the lock: it still signs off.
                await wait_non_abandonable_task(asyncio.create_task(self._sign_off(job_id, task)))
                self._pump.kick()

        task = asyncio.create_task(owned(), name=f"correction-job:{job_id}")
        self._tasks[job_id] = task

    async def _sign_off(self, job_id: str, task: asyncio.Task[None]) -> None:
        """Give up a job whose owner ``task`` ended, start its successor or settle its receipt."""

        async with self._lock:
            if self._tasks.get(job_id) is not task:
                return
            self._tasks.pop(job_id, None)
            pending = self._pending_starts.pop(job_id, None)
            if pending is not None and not self._closing:
                next_start, next_state = pending
                try:
                    current = await run_non_abandonable_thread(self._runtime.store.get_job, job_id)
                except Exception:
                    self._start_locked(job_id, next_start, required_state=next_state)
                else:
                    if current is not None and current.state is next_state:
                        self._start_locked(job_id, next_start, required_state=next_state)
            if job_id not in self._tasks:
                await self._settle_receipt_locked(job_id)

    def _start_interrupt_locked(self, job_id: str) -> None:
        if self._closing:
            return  # The close cancels the job itself; the cancel is already stored.

        async def interrupt() -> None:
            try:
                await self._runtime.interrupt_cancelled(job_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                await run_non_abandonable_thread(
                    self._runtime.record_interrupt_failure,
                    job_id,
                )
            finally:
                await wait_non_abandonable_task(asyncio.create_task(sign_off()))

        async def sign_off() -> None:
            async with self._lock:
                if self._interrupts.get(job_id) is task:
                    self._interrupts.pop(job_id, None)
                if job_id not in self._tasks:
                    await self._settle_receipt_locked(job_id)

        task = asyncio.create_task(interrupt(), name=f"correction-interrupt:{job_id}")
        self._interrupts[job_id] = task

    def _require_open_locked(self) -> None:
        # Every entry that writes the store or starts a task calls this under ``_lock``.
        if self._closing:
            raise CorrectionRuntimeAdmissionError("correction dispatcher is closing")

    async def _require_owner_locked(
        self,
        job_id: str,
        actor_id: str,
    ) -> DurableCorrectionJob:
        job = await run_non_abandonable_thread(self._runtime.store.get_job, job_id)
        if job is None:
            raise CorrectionRuntimeError("correction job does not exist")
        if job.actor_id != actor_id:
            raise CorrectionAuthenticationError(403, "correction_job_forbidden")
        return job


def create_correction_jobs_app(
    *,
    runtime: DurableCorrectionRuntime,
    limits: CorrectionJobsApiLimits,
    planning_factory: PlanningInvocationFactory,
    review_resolver: PlanReviewResolver,
    review_importer: ReviewedManifestImporter,
    authorize_request: RequestAuthorizer,
    support_preview: Callable[[bytes, str, str], dict[str, object]] | None = None,
    auto_reference_retention_interval_seconds: float | None = None,
    signals: SignalContext | None = None,
    config_sha256: str | None = None,
) -> FastAPI:
    """Create the bounded API without starting models or reading credentials.

    ``signals`` (from the loaded profile) adds the ``service-signals/1`` routes and the public
    ``/health``; the production composition always passes it. ``config_sha256`` is the served
    runtime profile's digest, reported in ``/v1/service-info`` so a client can bind a run to the
    profile it expects (R-267); ``None`` reports ``null``, which a binding client refuses.
    """

    if not isinstance(runtime, DurableCorrectionRuntime):
        raise TypeError("correction jobs API runtime is invalid")
    if not isinstance(limits, CorrectionJobsApiLimits):
        raise TypeError("correction jobs API limits are invalid")
    if auto_reference_retention_interval_seconds is not None and (
        type(auto_reference_retention_interval_seconds) is not float
        or not math.isfinite(auto_reference_retention_interval_seconds)
        or not auto_reference_retention_interval_seconds > 0
    ):
        raise ValueError("automatic reference retention interval is invalid")
    for dependency in (
        planning_factory,
        review_resolver,
        review_importer,
        authorize_request,
    ):
        if not callable(dependency):
            raise TypeError("correction jobs API dependency is invalid")

    dispatcher = DurableCorrectionDispatcher(
        runtime=runtime,
        planning_factory=planning_factory,
        max_concurrent_jobs=limits.max_concurrent_jobs,
        queue=limits.queue,
        shutdown_timeout_seconds=limits.shutdown_timeout_seconds,
    )
    if signals is not None and signals.drain is not None:
        drain = signals.drain
        dispatcher.bind_dispatch_drain(drain)
    operations = _OwnedRequestOperations(shutdown_timeout_seconds=limits.shutdown_timeout_seconds)
    # Bodies held in memory at once. Status and cancel routes never pass through this lane.
    uploads = UploadLane(limits.queue.max_concurrent_uploads)
    front: SignalFront | None = None
    stop_retention: asyncio.Event | None = None
    retention_task: asyncio.Task[None] | None = None

    async def close() -> None:
        dispatcher.stop_dispatch()
        # The retention sweep, then the request operations, then the dispatcher, whose job
        # tasks still running are cancelled and left for ``recover_interrupted``.
        if stop_retention is not None:
            stop_retention.set()
        try:
            if retention_task is not None:
                await wait_non_abandonable_task(retention_task)
        finally:
            try:
                await operations.close()
            finally:
                await dispatcher.close()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        nonlocal stop_retention, retention_task
        if auto_reference_retention_interval_seconds is None:
            # Recovery alone cannot maintain future expiry for paused jobs. Refuse
            # before starting workers if retained state has no configured cadence.
            retained = await run_non_abandonable_thread(runtime.store.auto_reference_purge_targets)
            if retained:
                raise ValueError("retained automatic references require a retention interval")
        try:
            await dispatcher.recover()
        except BaseException:
            # A refused or failed startup stops what recovery started and releases the
            # store's instance lock now, not at garbage collection (review S4 F8).
            await dispatcher.close()
            raise
        stop_retention = asyncio.Event()
        retention_task = (
            asyncio.create_task(
                _maintain_auto_reference_retention(
                    runtime, stop_retention, auto_reference_retention_interval_seconds
                ),
                name="auto-reference-retention",
            )
            if auto_reference_retention_interval_seconds is not None
            else None
        )
        try:
            yield
        finally:
            await close_service(front, close)

    # QA P3-2: no generated documentation routes on a service listener.
    app = FastAPI(
        title="Correction Jobs",
        version="correction-jobs-v1",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    # GEN-CORRECT: the in-process generate-then-correct adapter (generation_entry) submits
    # through the same dispatcher and reads the same store; nothing else uses these handles.
    app.state.correction_dispatcher = dispatcher
    app.state.correction_runtime = runtime
    # The listener's drain (S2), for the production runner; None without a served profile.
    app.state.correction_drain = None if signals is None else signals.drain

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(limits.allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "If-Match"],
        expose_headers=["ETag"],
    )

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "live"}

    if signals is not None:
        # The dispatcher is the one source of the load; the service is not replicable.
        # The correction process owns the clients of the other services, so it exports their
        # waiting demand (S6, ``service_demand_waiting``).
        front = signals.front("correction", dispatcher, demand=PROCESS_DEMAND)
        served = front
        with_signal_front(
            app,
            front,
            drain=DrainHooks(
                close=close,
                release_proof=lambda: dispatcher.released and operations.released,
                # Job and result reads stay served during a drain (PM decision on S2 Q2).
                reads_admitted=True,
                # Cancel and revoke stop or withdraw work, so they stay served while draining.
                admitted_while_draining=_stops_work,
                error_shape="string",
            ),
        )

        @app.get("/health")
        async def health() -> JSONResponse:
            reason = served.health_failure()
            if reason is not None:
                return JSONResponse({"status": "unavailable", "reason": reason}, status_code=503)
            return JSONResponse({"status": "live"})

        @app.get("/v1/service-info")
        async def service_info() -> dict[str, Any]:
            return {
                "service": "correction",
                "config_sha256": config_sha256,
                "signals": served.info_block(),
            }

    @app.post("/v1/correction/jobs")
    async def submit(request: Request) -> Response:
        return await _submit_job(request, edit_entry=False)

    @app.post("/v1/correction/edit-jobs")
    async def submit_edit(request: Request) -> Response:
        # R-267 / decision 562: the HTTP Images Edit entry of the correction service. Same
        # authorization, parts, bounds and error shapes as the generic route; the request must
        # carry the ``edit-v1`` marker and the dispatcher refuses an unmarked one (and the
        # generic route refuses a marked one), so the two entries never type a job alike.
        return await _submit_job(request, edit_entry=True)

    async def _receipt(
        job: CorrectionJobView, status_code: int, deadline: float, actor_id: str
    ) -> Response:
        """The receipt of a job and, when it came through the queue, its place there."""

        place = await operations.run(
            run_non_abandonable_thread(dispatcher.place_of, job, actor_id),
            deadline_monotonic=deadline,
        )
        return _job_response(job, status_code, limits, place=place)

    async def _not_started(job_id: str, actor_id: str, deadline: float) -> Response | None:
        """The reply of every route but status and cancel to a job without stored work."""

        waits = await operations.run(
            run_non_abandonable_thread(dispatcher.not_started, job_id, actor_id),
            deadline_monotonic=deadline,
        )
        return _error(409, "correction_job_not_started", limits) if waits else None

    def _without_row(job: WaitingCorrectionJob | None) -> Response:
        """Why a route that reads stored results has none: still in line, or no such job."""

        if job is None:
            return _error(404, "correction_job_not_found", limits)
        return _error(409, "correction_job_not_started", limits)

    async def _submit_job(request: Request, *, edit_entry: bool) -> Response:
        try:
            actor_id = await operations.run(
                run_non_abandonable_thread(_authorize, authorize_request, request),
                deadline_monotonic=_request_deadline(limits),
            )
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except TimeoutError:
            return _error(408, "correction_request_timeout", limits)
        except CorrectionRuntimeAdmissionError:
            return _error(503, "correction_service_closing", limits)
        except Exception as error:
            _LOGGER.error(
                "correction_job_request_failed", extra={"error_type": type(error).__name__}
            )
            return _error(500, "correction_internal_error", limits)
        async with uploads.turn() as turn:
            # The request timeout starts inside: a turn that comes late is never a refusal.
            return await _read_and_accept(request, actor_id, turn, edit_entry=edit_entry)

    async def _read_and_accept(
        request: Request, actor_id: str, turn: UploadTurn, *, edit_entry: bool
    ) -> Response:
        deadline = _request_deadline(limits)
        try:
            async with asyncio.timeout(_remaining_request_seconds(deadline)):
                metadata, binary, media = await _read_multipart(
                    request,
                    limits.multipart,
                    part_names=_JOBS_PART_NAME,
                    bound_reference_index=False,
                )
            envelope, source, user_mask = await operations.run(
                run_non_abandonable_thread(
                    _validate_submission_parts,
                    metadata,
                    binary,
                    media,
                    limits.multipart.max_image_pixels,
                ),
                deadline_monotonic=deadline,
                turn=turn,
            )
            submission = await operations.run(
                dispatcher.submit(envelope, source, actor_id, user_mask, edit_entry=True)
                if edit_entry
                else dispatcher.submit(envelope, source, actor_id, user_mask),
                deadline_monotonic=deadline,
                turn=turn,
            )
            return await _receipt(
                submission.job, 202 if submission.created else 200, deadline, actor_id
            )
        except CorrectionQueueRefusedError as error:
            refusal = error.refusal
            return _error(refusal.status, refusal.code, limits, refusal.detail, refusal.fields)
        except UserMaskError as error:
            return _error(422, error.code, limits)
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except TimeoutError:
            return _error(408, "correction_request_timeout", limits)
        except CorrectionRuntimeAdmissionError:
            return _error(503, "correction_service_closing", limits)
        except CorrectionJobConflictError:
            return _error(409, "correction_conflict", limits)
        except CorrectionPromptBudgetError:
            # Decision 731: the profile prompt budget is a named client refusal, not a 500.
            return _error(422, PROMPT_BUDGET_EXCEEDED_CODE, limits)
        except KeepUnchangedOverrideError as error:
            return _error(422, error.code, limits)
        except ValueError:
            return _error(422, "correction_submission_invalid", limits)
        except Exception as error:
            _LOGGER.error(
                "correction_job_request_failed", extra={"error_type": type(error).__name__}
            )
            return _error(500, "correction_internal_error", limits)

    @app.get("/v1/correction/jobs/{job_id}")
    async def status(job_id: str, request: Request) -> Response:
        deadline = _request_deadline(limits)
        try:
            actor_id = await operations.run(
                run_non_abandonable_thread(_authorize, authorize_request, request),
                deadline_monotonic=deadline,
            )
            job = await operations.run(
                run_non_abandonable_thread(dispatcher.view, job_id, actor_id),
                deadline_monotonic=deadline,
            )
            if job is None:
                return _error(404, "correction_job_not_found", limits)
            if isinstance(job, WaitingCorrectionJob):
                return await _receipt(job, 200, deadline, actor_id)
            place = await operations.run(
                run_non_abandonable_thread(dispatcher.place_of, job, actor_id),
                deadline_monotonic=deadline,
            )
            partial = await operations.run(
                run_non_abandonable_thread(_partial_result, runtime.store, job),
                deadline_monotonic=deadline,
            )
            deliverable = await operations.run(
                run_non_abandonable_thread(_deliverable_document, runtime.store, job),
                deadline_monotonic=deadline,
            )
            licence, unreadable = await operations.run(
                run_non_abandonable_thread(_licence_entries, runtime.store, job, deliverable),
                deadline_monotonic=deadline,
            )
            clarification = await operations.run(
                run_non_abandonable_thread(_clarification_document, runtime.store, job),
                deadline_monotonic=deadline,
            )
            return _job_response(
                job, 200, limits, partial, deliverable, licence, unreadable, clarification, place
            )
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except TimeoutError:
            return _error(408, "correction_request_timeout", limits)
        except CorrectionRuntimeAdmissionError:
            return _error(503, "correction_service_closing", limits)
        except ValueError:
            return _error(422, "correction_status_invalid", limits)
        except Exception as error:
            _LOGGER.error(
                "correction_job_request_failed", extra={"error_type": type(error).__name__}
            )
            return _error(500, "correction_internal_error", limits)

    @app.get("/v1/correction/jobs/{job_id}/details")
    async def job_details(job_id: str, request: Request) -> Response:
        # R-267: a read-only view of what the job already stored (the verifier verdict, the
        # per-requirement checks, the stage timings). It adds nothing to the receipt, so every
        # existing response keeps its bytes; an unreadable part is null, never invented.
        deadline = _request_deadline(limits)
        try:
            actor_id = await operations.run(
                run_non_abandonable_thread(_authorize, authorize_request, request),
                deadline_monotonic=deadline,
            )
            job = await operations.run(
                run_non_abandonable_thread(dispatcher.view, job_id, actor_id),
                deadline_monotonic=deadline,
            )
            if not isinstance(job, DurableCorrectionJob):
                return _without_row(job)
            document = await operations.run(
                run_non_abandonable_thread(
                    _job_details,
                    runtime.store,
                    job,
                    planning=request.query_params.get("version") == "2",
                    diagnostics=request.query_params.get("diagnostics") == "1",
                    include_restoration=request.query_params.get("restoration") == "1",
                ),
                deadline_monotonic=deadline,
            )
            encoded = json.dumps(document, separators=(",", ":"), allow_nan=False).encode()
            if len(encoded) > limits.max_response_bytes:
                return _error(500, "correction_response_too_large", limits)
            return Response(status_code=200, content=encoded, media_type="application/json")
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except TimeoutError:
            return _error(408, "correction_request_timeout", limits)
        except CorrectionRuntimeAdmissionError:
            return _error(503, "correction_service_closing", limits)
        except ValueError:
            return _error(422, "correction_details_invalid", limits)
        except Exception as error:
            _LOGGER.error(
                "correction_job_request_failed", extra={"error_type": type(error).__name__}
            )
            return _error(500, "correction_internal_error", limits)

    @app.get("/v1/correction/jobs/{job_id}/deliverable")
    async def serve_job_deliverable(job_id: str, request: Request) -> Response:
        return await _serve_deliverable(job_id, request, review_ordinal=None)

    @app.get("/v1/correction/jobs/{job_id}/candidates/{ordinal}")
    async def serve_review_candidate(job_id: str, ordinal: int, request: Request) -> Response:
        if ordinal < 0:
            return _error(404, "candidate_not_found", limits)
        return await _serve_deliverable(job_id, request, review_ordinal=ordinal)

    async def _serve_deliverable(
        job_id: str, request: Request, *, review_ordinal: int | None
    ) -> Response:
        deadline = _request_deadline(limits)
        try:
            actor_id = await operations.run(
                run_non_abandonable_thread(_authorize, authorize_request, request),
                deadline_monotonic=deadline,
            )

            def read_owned_image() -> Response:
                job = dispatcher.view(job_id, actor_id, hide_foreign=True)
                if not isinstance(job, DurableCorrectionJob):
                    return _without_row(job)
                return _deliverable_image_response(runtime, job, review_ordinal=review_ordinal)

            return await operations.run(
                run_non_abandonable_thread(read_owned_image),
                deadline_monotonic=deadline,
            )
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except TimeoutError:
            return _error(408, "correction_request_timeout", limits)
        except CorrectionRuntimeAdmissionError:
            return _error(503, "correction_service_closing", limits)
        except ValueError:
            return _error(422, "correction_deliverable_invalid", limits)
        except Exception as error:
            _LOGGER.error(
                "correction_job_request_failed", extra={"error_type": type(error).__name__}
            )
            return _error(500, "correction_internal_error", limits)

    @app.post("/v1/correction/jobs/{job_id}/support-preview")
    async def preview_support(job_id: str, request: Request) -> Response:
        deadline = _request_deadline(limits)
        from image_correction.correction_review_operator import OperatorReviewError

        try:
            actor_id = await operations.run(
                run_non_abandonable_thread(_authorize, authorize_request, request),
                deadline_monotonic=deadline,
            )
            if waiting := await _not_started(job_id, actor_id, deadline):
                return waiting
            if support_preview is None:
                return _error(422, "support_preview_unavailable", limits)
            body = await _timed_json_body(request, limits, deadline)
            result = await operations.run(
                run_non_abandonable_thread(support_preview, body, actor_id, job_id),
                deadline_monotonic=deadline,
            )
            data = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
            if len(data) > limits.max_response_bytes:
                return _error(413, "support_preview_response_too_large", limits)
            return Response(data, status_code=200, media_type="application/json")
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except TimeoutError:
            return _error(408, "correction_request_timeout", limits)
        except SupportPreviewError as error:
            return _error(422, error.code, limits)
        except (OperatorReviewError, ValueError):
            return _error(422, "support_preview_refused", limits)
        except Exception as error:
            _LOGGER.error(
                "correction_job_request_failed", extra={"error_type": type(error).__name__}
            )
            return _error(500, "correction_internal_error", limits)

    @app.post("/v1/correction/jobs/{job_id}/plan-review")
    async def plan_review(job_id: str, request: Request) -> Response:
        deadline = _request_deadline(limits)
        try:
            actor_id = await operations.run(
                run_non_abandonable_thread(_authorize, authorize_request, request),
                deadline_monotonic=deadline,
            )
            if waiting := await _not_started(job_id, actor_id, deadline):
                return waiting
            payload = await operations.run(
                run_non_abandonable_thread(
                    _parse_json,
                    await _timed_json_body(request, limits, deadline),
                    CorrectionPlanReviewRequest,
                ),
                deadline_monotonic=deadline,
            )
            authorization = await operations.run(
                run_non_abandonable_thread(
                    review_resolver,
                    payload.authorization_id,
                    actor_id,
                ),
                deadline_monotonic=deadline,
            )
            if authorization is None:
                return _error(404, "plan_review_authorization_not_found", limits)
            job = await operations.run(
                dispatcher.authorize_candidates(
                    job_id,
                    authorization=authorization,
                    expected_etag=payload.expected_etag,
                    actor_id=actor_id,
                ),
                deadline_monotonic=deadline,
            )
            return _job_response(job, 202, limits)
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except TimeoutError:
            return _error(408, "correction_request_timeout", limits)
        except CorrectionRuntimeAdmissionError:
            return _error(503, "correction_service_closing", limits)
        except (CorrectionRuntimeError, CorrectionJobConflictError):
            return _error(409, "plan_review_conflict", limits)
        except (ValueError, CorrectionJobIntegrityError):
            return _error(422, "plan_review_invalid", limits)
        except Exception as error:
            _LOGGER.error(
                "correction_job_request_failed", extra={"error_type": type(error).__name__}
            )
            return _error(500, "correction_internal_error", limits)

    @app.get("/v1/correction/jobs/{job_id}/plan-review-bundle")
    async def plan_review_bundle(job_id: str, request: Request) -> Response:
        deadline = _request_deadline(limits)
        try:
            actor_id = await operations.run(
                run_non_abandonable_thread(_authorize, authorize_request, request),
                deadline_monotonic=deadline,
            )
            job = await operations.run(
                run_non_abandonable_thread(dispatcher.view, job_id, actor_id),
                deadline_monotonic=deadline,
            )
            if not isinstance(job, DurableCorrectionJob):
                return _without_row(job)
            payload, bundle_etag = await operations.run(
                run_non_abandonable_thread(_read_plan_review_bundle, runtime, job_id),
                deadline_monotonic=deadline,
            )
            if len(payload) > limits.max_response_bytes:
                return _error(413, "plan_review_bundle_too_large", limits)
            return Response(
                content=payload,
                media_type="application/json",
                headers={"ETag": bundle_etag},
            )
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except TimeoutError:
            return _error(408, "correction_request_timeout", limits)
        except CorrectionRuntimeAdmissionError:
            return _error(503, "correction_service_closing", limits)
        except CorrectionJobConflictError:
            return _error(409, "plan_review_bundle_unavailable", limits)
        except ValueError:
            return _error(422, "plan_review_bundle_invalid", limits)
        except Exception as error:
            _LOGGER.error(
                "correction_job_request_failed", extra={"error_type": type(error).__name__}
            )
            return _error(500, "correction_internal_error", limits)

    @app.post("/v1/correction/jobs/{job_id}/reviewed-authorizations")
    async def import_reviewed_authorization(job_id: str, request: Request) -> Response:
        deadline = _request_deadline(limits)
        try:
            actor_id = await operations.run(
                run_non_abandonable_thread(_authorize, authorize_request, request),
                deadline_monotonic=deadline,
            )
            job = await operations.run(
                run_non_abandonable_thread(dispatcher.view, job_id, actor_id),
                deadline_monotonic=deadline,
            )
            if not isinstance(job, DurableCorrectionJob):
                return _without_row(job)
            content_type = request.headers.get("content-type", "").strip().casefold()
            if content_type not in {
                "application/vnd.image-correction.reviewed-authorization+json;version=1",
                "application/vnd.image-correction.reviewed-authorization+json;version=2",
                # N055 relation approvals; the payload's own schema version decides.
                "application/vnd.image-correction.reviewed-authorization+json;version=3",
            }:
                raise ValueError("reviewed authorization media type is invalid")
            idempotency_key = request.headers.get("idempotency-key", "")
            if not idempotency_key:
                raise ValueError("reviewed authorization idempotency key is missing")
            payload = await _timed_bounded_body(request, limits, deadline)
            authorization_id, created = await operations.run(
                run_non_abandonable_thread(
                    review_importer,
                    payload,
                    idempotency_key,
                    actor_id,
                    job_id,
                ),
                deadline_monotonic=deadline,
            )
            content = (
                CorrectionAuthorizationReceipt(
                    authorization_id=authorization_id,
                    created=created,
                )
                .model_dump_json()
                .encode()
            )
            if len(content) > limits.max_response_bytes:
                return _error(500, "correction_response_too_large", limits)
            return Response(
                status_code=201 if created else 200,
                content=content,
                media_type="application/json",
            )
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except TimeoutError:
            return _error(408, "correction_request_timeout", limits)
        except CorrectionRuntimeAdmissionError:
            return _error(503, "correction_service_closing", limits)
        except CorrectionJobConflictError:
            return _error(409, "reviewed_authorization_conflict", limits)
        except ValueError:
            return _error(422, "reviewed_authorization_invalid", limits)
        except Exception as error:
            _LOGGER.error(
                "correction_job_request_failed", extra={"error_type": type(error).__name__}
            )
            return _error(500, "correction_internal_error", limits)

    @app.post("/v1/correction/jobs/{job_id}/candidate-review")
    async def candidate_review(job_id: str, request: Request) -> Response:
        deadline = _request_deadline(limits)
        try:
            actor_id = await operations.run(
                run_non_abandonable_thread(_authorize, authorize_request, request),
                deadline_monotonic=deadline,
            )
            if waiting := await _not_started(job_id, actor_id, deadline):
                return waiting
            payload = await operations.run(
                run_non_abandonable_thread(
                    _parse_json,
                    await _timed_json_body(request, limits, deadline),
                    CorrectionCandidateReviewRequest,
                ),
                deadline_monotonic=deadline,
            )
            job = await operations.run(
                dispatcher.review_candidate(
                    job_id,
                    decision=payload.decision,
                    expected_etag=payload.expected_etag,
                    actor_id=actor_id,
                    relation_attestation=payload.relation_attestation,
                ),
                deadline_monotonic=deadline,
            )
            return _job_response(job, 202 if not job.state.is_terminal else 200, limits)
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except TimeoutError:
            return _error(408, "correction_request_timeout", limits)
        except CorrectionRuntimeAdmissionError:
            return _error(503, "correction_service_closing", limits)
        except (CorrectionRuntimeError, CorrectionJobConflictError):
            return _error(409, "candidate_review_conflict", limits)
        except (CandidateCoordinatorError, ValueError):
            return _error(422, "candidate_review_invalid", limits)
        except Exception as error:
            _LOGGER.error(
                "correction_job_request_failed", extra={"error_type": type(error).__name__}
            )
            return _error(500, "correction_internal_error", limits)

    @app.post("/v1/correction/jobs/{job_id}/cancel")
    async def cancel(job_id: str, request: Request) -> Response:
        deadline = _request_deadline(limits)
        try:
            actor_id = await operations.run(
                run_non_abandonable_thread(_authorize, authorize_request, request),
                deadline_monotonic=deadline,
            )
            payload = await operations.run(
                run_non_abandonable_thread(
                    _parse_json,
                    await _timed_json_body(request, limits, deadline),
                    CorrectionCancelRequest,
                ),
                deadline_monotonic=deadline,
            )
            job = await operations.run(
                dispatcher.cancel(
                    job_id,
                    expected_etag=payload.expected_etag,
                    actor_id=actor_id,
                ),
                deadline_monotonic=deadline,
            )
            return await _receipt(
                job, 202 if not job.state.is_terminal else 200, deadline, actor_id
            )
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except TimeoutError:
            return _error(408, "correction_request_timeout", limits)
        except CorrectionRuntimeAdmissionError:
            return _error(503, "correction_service_closing", limits)
        except (CorrectionRuntimeError, CorrectionJobConflictError):
            return _error(409, "correction_cancel_conflict", limits)
        except ValueError:
            return _error(422, "correction_cancel_invalid", limits)
        except Exception as error:
            _LOGGER.error(
                "correction_job_request_failed", extra={"error_type": type(error).__name__}
            )
            return _error(500, "correction_internal_error", limits)

    @app.post("/v1/correction/jobs/{job_id}/automatic-references/revoke")
    async def revoke_automatic_references(job_id: str, request: Request) -> Response:
        """An authenticated owner may revoke this job's automatic image rights."""
        deadline = _request_deadline(limits)
        try:
            actor_id = await operations.run(
                run_non_abandonable_thread(_authorize, authorize_request, request),
                deadline_monotonic=deadline,
            )
            if waiting := await _not_started(job_id, actor_id, deadline):
                return waiting
            payload = _parse_json(
                await _timed_json_body(request, limits, deadline), CorrectionCancelRequest
            )
            await operations.run(
                run_non_abandonable_thread(
                    _revoke_owned_auto_references,
                    runtime.store,
                    job_id,
                    actor_id,
                    payload.expected_etag,
                ),
                deadline_monotonic=deadline,
            )
            return Response(status_code=204)
        except CorrectionAuthenticationError as error:
            return _error(error.status_code, error.code, limits)
        except TimeoutError:
            return _error(408, "correction_request_timeout", limits)
        except CorrectionRuntimeAdmissionError:
            return _error(503, "correction_service_closing", limits)
        except AutoReferencePurgeNotCommittedError:
            return _error(409, "auto_reference_revocation_not_committed", limits)
        except AutoReferencePurgeError:
            return _error(409, "auto_reference_revocation_incomplete", limits)
        except AutoReferencePurgeStateUnknownError:
            return _error(503, "auto_reference_revocation_state_unknown", limits)
        except CorrectionJobStoreError:
            return _error(409, "auto_reference_revocation_not_committed", limits)
        except ValueError:
            return _error(422, "auto_reference_revocation_invalid", limits)
        except Exception as error:
            _LOGGER.error(
                "correction_job_request_failed", extra={"error_type": type(error).__name__}
            )
            return _error(500, "correction_internal_error", limits)

    return app


def _revoke_owned_auto_references(
    store: CorrectionJobStore, job_id: str, actor_id: str, expected_etag: str
) -> None:
    try:
        job = store.get_job(job_id)
        if job is None:
            raise CorrectionJobConflictError("correction job does not exist")
        if job.actor_id != actor_id:
            raise CorrectionAuthenticationError(403, "correction_job_forbidden")
        if job.etag != expected_etag:
            raise CorrectionJobConflictError("correction job ETag is stale")
    except CorrectionAuthenticationError:
        raise
    except Exception as error:
        raise AutoReferencePurgeNotCommittedError("not_committed") from error
    purge_and_report(store, job_id, reason="rights_revoked")


def correction_api_limits_from_runtime(resolved: object) -> CorrectionJobsApiLimits:
    """Map the PM-owned HTTP limits without introducing server defaults."""

    from image_correction.config import ResolvedRuntimeSettings

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise TypeError("resolved settings are invalid")
    correction = resolved.settings.correction
    if correction is None:
        raise ValueError("correction runtime is not configured")
    service = correction.service
    return CorrectionJobsApiLimits(
        multipart=CorrectionApiLimits(
            max_metadata_bytes=service.max_metadata_bytes,
            max_image_bytes=service.max_image_bytes,
            max_total_body_bytes=service.max_request_bytes,
            max_image_pixels=service.max_image_pixels,
            max_parts=service.max_parts,
            max_deadline_seconds=service.job_timeout_seconds,
            cleanup_timeout_seconds=service.cleanup_timeout_seconds,
        ),
        max_response_bytes=service.max_response_bytes,
        max_concurrent_jobs=min(
            service.max_concurrent_jobs,
            resolved.settings.execution.max_concurrent_requests,
        ),
        queue=service.queue,
        request_timeout_seconds=service.request_timeout_seconds,
        shutdown_timeout_seconds=service.graceful_shutdown_seconds,
        allowed_origins=service.allowed_origins,
        trusted_gateway_required=service.trusted_gateway_required,
        development_actor_id=service.development_actor_id,
    )


def correction_request_authorizer(
    limits: CorrectionJobsApiLimits, trusted_gateway_authorizer: RequestAuthorizer | None
) -> RequestAuthorizer:
    """The request authorizer of the configured mode; fails closed when gateway auth is absent.

    Shared by every route family of the correction listener (generation uses it too), so one
    listener never has two authentication rules.
    """

    if limits.trusted_gateway_required:
        if trusted_gateway_authorizer is None:
            raise ValueError("trusted gateway correction auth requires an authorizer")
        return trusted_gateway_authorizer
    if limits.development_actor_id is None:
        raise ValueError("loopback correction API requires a development actor")
    development_actor_id = limits.development_actor_id

    def authorizer(_request: Request) -> str:
        return development_actor_id

    return authorizer


def correction_jobs_app_from_runtime(
    *,
    resolved: object,
    runtime: DurableCorrectionRuntime,
    planning_factory: PlanningInvocationFactory,
    review_resolver: PlanReviewResolver,
    review_importer: ReviewedManifestImporter,
    trusted_gateway_authorizer: RequestAuthorizer | None = None,
    support_preview: Callable[[bytes, str, str], dict[str, object]] | None = None,
    config_sha256: str | None = None,
) -> FastAPI:
    """Create the configured app and fail closed when gateway auth is absent.

    The ``service-signals/1`` routes always come from the loaded profile's ``signals`` block;
    ``config_sha256`` is the runtime profile digest that ``/v1/service-info`` reports.
    """

    limits = correction_api_limits_from_runtime(resolved)
    from image_correction.config import ResolvedRuntimeSettings

    assert isinstance(resolved, ResolvedRuntimeSettings)
    correction = resolved.settings.correction
    references = None if correction is None else correction.references
    authorizer = correction_request_authorizer(limits, trusted_gateway_authorizer)
    return create_correction_jobs_app(
        runtime=runtime,
        limits=limits,
        planning_factory=planning_factory,
        review_resolver=review_resolver,
        review_importer=review_importer,
        authorize_request=authorizer,
        support_preview=support_preview,
        signals=SignalContext.from_runtime(resolved.settings),
        config_sha256=config_sha256,
        auto_reference_retention_interval_seconds=(
            correction.service.auto_reference_retention_interval_seconds
            if correction is not None
            and correction.service.auto_reference_retention_interval_seconds is not None
            else references.retention_sweep_interval_seconds
            if references is not None
            else None
        ),
    )


async def _maintain_auto_reference_retention(
    runtime: DurableCorrectionRuntime, stop: asyncio.Event, interval_seconds: float
) -> None:
    """Own periodic expiry cleanup until service shutdown; never abandon a store write."""
    while not stop.is_set():
        try:
            await run_non_abandonable_thread(
                sweep_auto_reference_retention, runtime.store, now=_utc_now()
            )
        except CorrectionJobStoreError as error:
            _LOGGER.error(
                "auto_reference_retention_sweep_incomplete",
                extra={"error_type": type(error).__name__},
            )
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)


async def _timed_json_body(
    request: Request,
    limits: CorrectionJobsApiLimits,
    deadline_monotonic: float,
) -> bytes:
    async with asyncio.timeout(_remaining_request_seconds(deadline_monotonic)):
        return await _bounded_json_body(request, limits.multipart)


async def _timed_bounded_body(
    request: Request,
    limits: CorrectionJobsApiLimits,
    deadline_monotonic: float,
) -> bytes:
    async with asyncio.timeout(_remaining_request_seconds(deadline_monotonic)):
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > limits.multipart.max_metadata_bytes:
                raise ValueError("reviewed authorization exceeds its configured bound")
            body.extend(chunk)
        if not body:
            raise ValueError("reviewed authorization is empty")
        data = bytes(body)
        require_json_depth(data, max_depth=MAX_REQUEST_JSON_DEPTH)
        return data


def _request_deadline(limits: CorrectionJobsApiLimits) -> float:
    return asyncio.get_running_loop().time() + limits.request_timeout_seconds


# Protocol-bound routes: the only POSTs that stop or withdraw work (job cancel, withdrawal of an
# automatic reference's image rights). Admitted while draining (decision 415, PM decision on S2
# fix round 1); every other POST creates or resumes work and is refused.
_STOP_WORK_ROUTE = re.compile(
    r"/v1/correction/jobs/[^/]+/(?:cancel|automatic-references/revoke)", re.ASCII
)


def _stops_work(scope: Scope) -> bool:
    path = scope.get("path")
    return (
        scope.get("method") == "POST"
        and isinstance(path, str)
        and _STOP_WORK_ROUTE.fullmatch(path) is not None
    )


def _remaining_request_seconds(deadline_monotonic: float) -> float:
    remaining = deadline_monotonic - asyncio.get_running_loop().time()
    if remaining <= 0:
        raise TimeoutError
    return remaining


# Protocol-bound (refusal-code compatibility with revision 0193afe4, R3-T93 4E fix round 1):
# the jobs routes accept no reference part, so this grammar only decides which refusal code a
# reference-slot part gets (a valid mask in a slot, any other slot part, or an unknown name).
# It caps no reference count: references travel as ids in the submission JSON.
_REFERENCE_PART = re.compile(r"reference-[0-9]{1,2}")
_JOBS_PART_NAME = re.compile(rf"(?:metadata|source|guide|mask|{_REFERENCE_PART.pattern})")


def _validate_submission_parts(
    metadata: bytes,
    binary: dict[str, bytes],
    media: dict[str, str],
    max_image_pixels: int,
) -> tuple[CorrectionJobSubmissionEnvelope, bytes, bytes | None]:
    envelope = _parse_json(metadata, CorrectionJobSubmissionEnvelope)
    if media.get("metadata") != "application/json" or "source" not in binary:
        raise ValueError("correction submission parts are invalid")
    source = binary["source"]
    if (
        media.get("source") != envelope.source_media_type
        or len(source) != envelope.source_byte_count
    ):
        raise ValueError("correction source metadata does not match its bytes")
    request = envelope.request
    size = (request.source_size.width, request.source_size.height)
    # References travel as ids in the JSON, never as parts. Every reference-slot part is
    # classified before any refusal is chosen, so the answer does not depend on part order.
    # Precedence (first match wins): 1 a reference-slot part that is a valid mask for this
    # source -> mask_in_reference_slot (a role mix-up, decision 384); 2 any other
    # reference-slot part -> reference_part_not_accepted; 3 any other unknown part ->
    # invalid submission; 4 a declared mask without a part or a part without a declaration
    # -> mask_metadata_mismatch; 5 the declaration disagrees with the part (role, media
    # type, size, digest); 6 the mask is a frozen reference -> reference_sent_as_mask;
    # 7 the mask fails the strict decode.
    slot_masks = 0
    slot_parts = 0
    for name in sorted(binary):
        if _REFERENCE_PART.fullmatch(name) is None:
            continue
        slot_parts += 1
        try:
            validate_user_mask(
                binary[name],
                source_width=size[0],
                source_height=size[1],
                max_image_pixels=max_image_pixels,
            )
        except UserMaskError:
            continue
        slot_masks += 1
    if slot_masks:
        raise UserMaskError(MASK_IN_REFERENCE_SLOT)
    if slot_parts:
        raise UserMaskError(REFERENCE_PART_NOT_ACCEPTED)
    if set(binary) - {"source", "mask"}:
        raise ValueError("correction submission parts are invalid")
    declared = envelope.user_mask
    mask = binary.get("mask")
    if declared is None and mask is None:
        return envelope, source, None
    if declared is None or mask is None:
        raise UserMaskError(MASK_METADATA_MISMATCH)
    issue = user_mask_part_issue(
        declared.role,
        declared.media_type,
        declared.byte_count,
        declared.sha256,
        part_media_type=media.get("mask"),
        data=mask,
    )
    if issue is not None:
        raise UserMaskError(issue)
    if declared.role == USER_MASK_ROLE and _mask_equals_reference(envelope, mask):
        raise UserMaskError(REFERENCE_SENT_AS_MASK)
    validate_user_mask(
        mask, source_width=size[0], source_height=size[1], max_image_pixels=max_image_pixels
    )
    return envelope, source, mask


def _mask_equals_reference(envelope: CorrectionJobSubmissionEnvelope, mask: bytes) -> bool:
    """A mask whose bytes are a frozen reference image is a reference sent as a mask.

    ``selected_entries`` is the complete set: the bundle validator requires the editor,
    cloud-editor and verifier projections to be subsets of it, so no frozen reference is
    missed here.
    """

    bundle = envelope.reference_bundle
    if bundle is None:
        return False
    digest = hashlib.sha256(mask).hexdigest()
    return any(entry.reference_sha256 == digest for entry in bundle.selected_entries)


def _owned_job(
    runtime: DurableCorrectionRuntime,
    job_id: str,
    actor_id: str,
) -> DurableCorrectionJob | None:
    job = runtime.store.get_job(job_id)
    if job is not None and job.actor_id != actor_id:
        raise CorrectionAuthenticationError(403, "correction_job_forbidden")
    return job


def _read_plan_review_bundle(
    runtime: DurableCorrectionRuntime,
    job_id: str,
) -> tuple[bytes, str]:
    records = tuple(
        item
        for item in runtime.store.artifacts_for_job(job_id)
        if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
    )
    if len(records) != 1:
        raise CorrectionJobConflictError("plan review bundle is unavailable")
    return runtime.store.read_artifact(records[0].artifact_id), records[0].sha256


async def _bounded_json_body(request: Request, limits: CorrectionApiLimits) -> bytes:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().casefold()
    if content_type != "application/json":
        raise ValueError("request content type is invalid")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > limits.max_metadata_bytes:
            raise ValueError("request metadata exceeds its bound")
        body.extend(chunk)
    return bytes(body)


def _parse_json[T: BaseModel](data: bytes, model: type[T]) -> T:
    def reject_constant(_: str) -> None:
        raise ValueError("non-finite JSON value")

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate JSON key")
            value[key] = item
        return value

    if not data:
        raise ValueError("request metadata is empty")
    payload = loads_bounded(
        data,
        parse_constant=reject_constant,
        object_pairs_hook=unique_object,
        max_depth=MAX_REQUEST_JSON_DEPTH,
    )
    return model.model_validate(payload)


def _partial_result(
    store: CorrectionJobStore, job: DurableCorrectionJob
) -> CorrectionPartialResult | None:
    """The stored partial-result label of a terminal job; absent or unreadable is None."""

    record = read_partial_result(store, job)
    if record is None:
        return None
    try:
        return CorrectionPartialResult.model_validate(
            {key: value for key, value in record.items() if key != "schema"}
        )
    except ValueError:
        return None


def _clarification_document(
    store: CorrectionJobStore, job: DurableCorrectionJob
) -> CorrectionClarificationDocument | None:
    """The stored question, only where R-260 allows one; anything else reads as absent.

    Exactly two shapes: ``none`` on a job failed as ``request_ambiguous``, and ``usable`` on
    a job delivered unverified. A stored question on any other job is never shown.
    """

    if job.state is CorrectionJobState.FAILED:
        wanted = CLARIFICATION_NONE if job.reason_code == REASON_REQUEST_AMBIGUOUS else None
    elif job.state is CorrectionJobState.COMPLETED_UNVERIFIED:
        wanted = CLARIFICATION_USABLE
    else:
        wanted = None
    if wanted is None:
        return None
    record = read_clarification(store, job.job_id)
    if record is None or record["interpretation"] != wanted:
        return None
    try:
        return CorrectionClarificationDocument.model_validate(record)
    except ValueError:
        return None


def _deliverable_document(
    store: CorrectionJobStore, job: DurableCorrectionJob
) -> CorrectionDeliverableDocument | None:
    """The receipt form of the job's current deliverable; unreadable or absent is None.

    A damaged record must not hide the state, reason and ETag of a job, so the receipt
    omits it; the bytes route reports the integrity failure by name. The log names each
    omission, because the receipt then reads like a job without an image.
    """

    try:
        deliverable = store.current_deliverable(job.job_id)
        if deliverable is None:
            return None
        return CorrectionDeliverableDocument.model_validate(deliverable.document())
    except ValidationError:
        # The stored record is readable and only its receipt form is refused: a code defect.
        _LOGGER.error("correction_receipt_deliverable_schema_mismatch")
        return None
    except (CorrectionJobStoreError, OSError, ValueError) as error:
        _LOGGER.error(
            "correction_receipt_deliverable_unreadable",
            extra={"error_type": type(error).__name__},
        )
        return None


# Protocol-bound: the schema id of the read-only details document (R-267).
JOB_DETAILS_SCHEMA = "correction-job-details/1"
JOB_PLANNING_DETAILS_SCHEMA = "correction-job-details/2"
# Protocol-bound: preserve the gate's closed audit diagnostic tokens only.
_AUDIT_DETAIL_CODE = re.compile(r"audit_(?:execution_failed|(?:error|reply):[A-Za-z0-9._:-]+)")


def _text_list(value: object) -> list[str] | None:
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return list(value)
    return None


def _details_verdict(store: CorrectionJobStore, job: DurableCorrectionJob) -> dict[str, Any] | None:
    """The stored automatic disposition of the job (outcome, pass flag, verifier relation)."""

    try:
        records = [
            item
            for item in store.artifacts_for_job(job.job_id)
            if item.kind is CorrectionArtifactKind.AUTOMATIC_DISPOSITION
        ]
        if not records:
            return None
        document = loads_bounded(
            store.read_artifact(records[-1].artifact_id), max_depth=MAX_STORED_JSON_DEPTH
        )
    except (CorrectionJobStoreError, OSError, ValueError, TypeError):
        return None
    if (
        not isinstance(document, dict)
        or document.get("schema") != AUTOMATIC_DISPOSITION_SCHEMA
        or document.get("job_id") != job.job_id
    ):
        return None
    relation = document.get("verifier_relation")
    return {
        "outcome": document.get("outcome") if isinstance(document.get("outcome"), str) else None,
        "terminal_state": job.state.value,
        "passed_automated_checks": document.get("passed_automated_checks") is True,
        "reason_codes": _text_list(document.get("reason_codes")),
        "defect_reasons": _text_list(document.get("defect_reasons")),
        "verifier_relation": dict(relation) if isinstance(relation, dict) else None,
    }


def _details_checks(summary: dict[str, Any]) -> tuple[list[Any], list[Any]]:
    visual = summary.get("visual_report")
    payload = visual.get("payload") if isinstance(visual, dict) else None
    payload = payload if isinstance(payload, dict) else {}
    checks = payload.get("checks")
    preservation = payload.get("preservation_checks")
    return (
        checks if isinstance(checks, list) else [],
        preservation if isinstance(preservation, list) else [],
    )


def _details_requirement_texts(
    store: CorrectionJobStore, job_id: str, service_id: str
) -> dict[str, tuple[str, str]]:
    """``id -> (kind, text)`` of the requirement list the job's route was authorised on."""

    try:
        record = store.authorization_for_job_route(job_id, service_id)
        if record is None:
            return {}
        raw = loads_bounded(
            store.read_artifact(record.payload_artifact_id), max_depth=MAX_STORED_JSON_DEPTH
        )
        entries = raw["support_request"]["reviewed_plan"]["plan"]["requirements"]
    except (CorrectionJobStoreError, OSError, ValueError, TypeError, KeyError):
        return {}
    found: dict[str, tuple[str, str]] = {}
    if isinstance(entries, list):
        for item in entries:
            if (
                isinstance(item, dict)
                and isinstance(item.get("id"), str)
                and isinstance(item.get("kind"), str)
                and isinstance(item.get("text"), str)
            ):
                found[item["id"]] = (item["kind"], item["text"])
    return found


def _details_timings(value: object) -> list[Any] | None:
    """The stored stage timings when every entry has finite seconds, else None."""

    if not isinstance(value, list):
        return None
    for entry in value:
        seconds = entry.get("seconds") if isinstance(entry, dict) else None
        if (
            not isinstance(seconds, int | float)
            or isinstance(seconds, bool)
            or not math.isfinite(seconds)
        ):
            return None
    return list(value)


def _first_stop_details(store: CorrectionJobStore, job: DurableCorrectionJob) -> dict[str, Any]:
    """Why a plan-less dispatch began: codes only, ``None`` when its record does not re-verify.

    A job without that record gets no key.
    """
    try:
        if not any(
            item.kind is CorrectionArtifactKind.UNPLANNED_DISPATCH
            for item in store.artifacts_for_job(job.job_id)
        ):
            return {}
        record = read_unplanned_record(store, job)
    except (CorrectionJobStoreError, OSError, ValueError, TypeError):
        record = None
    return {
        "first_stop_reasons": None
        if record is None
        else list(record.evidence.first_stop_reasons[:MAX_REASON_CODES])
    }


def planning_details(
    store: CorrectionJobStore, job: DurableCorrectionJob, *, diagnostics: bool = False
) -> dict[str, Any]:
    """Project one owned planning artifact without forwarding its prompt or replies."""
    unavailable: dict[str, Any] = {
        "status": "missing",
        "planner_attribution": None,
        "audit_codes": [],
    }
    if diagnostics:
        unavailable["provider_failures"] = []
    try:
        artifacts = store.artifacts_for_job(job.job_id)
        records = [
            record
            for record in artifacts
            if record.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        ]
        if not records:
            return unavailable
        unavailable["status"] = "unreadable"
        if len(records) != 1 or records[0].job_id != job.job_id:
            return unavailable
        record = records[0]
        data = store.read_artifact(record.artifact_id)
        if hashlib.sha256(data).hexdigest() != record.sha256:
            return unavailable
        document = loads_bounded(data, max_depth=MAX_STORED_JSON_DEPTH)
        if not isinstance(document, dict) or document.get("request_id") != job.job_id:
            return unavailable
        reasons = _text_list(document.get("reason_codes"))
        if reasons is None:
            return unavailable
        raw_ledger = document.get("ledger")
        attribution = None
        attempts: tuple[PlannerAttemptEvidence, ...] = ()
        if raw_ledger is not None:
            ledger = RequirementLedger.model_validate(raw_ledger)
            if ledger.sha256 != document.get("ledger_sha256"):
                return unavailable
            trusted = (
                ledger.status is LedgerStatus.COMPLETE
                and ledger.coverage_verdict is CoverageVerdict.TRUSTED
                and ledger.upgraded_from_version is None
            )
            attribution = attribute_ledger(ledger, trusted=trusted).as_record()
            attempts = ledger.planner_attempts
        elif document.get("ledger_sha256") is not None:
            return unavailable
        elif diagnostics:
            raw_attempts = document.get("planner_attempts", [])
            if not isinstance(raw_attempts, list) or len(raw_attempts) > MAX_PLANNER_ATTEMPTS:
                return unavailable
            attempts = tuple(PlannerAttemptEvidence.model_validate(item) for item in raw_attempts)
        failures: dict[str, Any] = {}
        if diagnostics:
            projected = [
                failure
                for attempt in attempts
                if (failure := EditProviderFailure.from_attempt(attempt)) is not None
            ]
            if not attempts and "planner_execution_failed" in reasons:
                projected.append(
                    EditProviderFailure.model_validate(
                        {
                            "role": "planner",
                            "phase": "planner_execution",
                            "reason": "planner_execution_failed",
                            "exception_class": document.get("planner_error_class"),
                        }
                    )
                )
            projected.extend(_stored_provider_failures(document))
            if any(item.kind is CorrectionArtifactKind.FINAL_REPORT for item in artifacts):
                for candidate in store.candidates_for_job(job.job_id):
                    result = store.read_artifact(candidate.result_artifact_id)
                    if hashlib.sha256(result).hexdigest() != candidate.result_sha256:
                        return unavailable
                    summary = loads_bounded(result, max_depth=MAX_STORED_JSON_DEPTH)
                    if not isinstance(summary, dict) or summary.get("job_id") != job.job_id:
                        return unavailable
                    projected.extend(_stored_provider_failures(summary))
            failures["provider_failures"] = [
                item.model_dump(mode="json", exclude_none=True)
                for item in projected[:MAX_EDIT_PROVIDER_FAILURES]
            ]
        return {
            "status": "available",
            "planner_attribution": attribution,
            "audit_codes": [
                code for code in reasons if len(code) <= 128 and _AUDIT_DETAIL_CODE.fullmatch(code)
            ],
            **failures,
        }
    except (CorrectionJobStoreError, OSError, ValueError, TypeError):
        return {**unavailable, "status": "unreadable"}


def _stored_provider_failures(document: Mapping[str, Any]) -> list[EditProviderFailure]:
    raw = document.get("provider_failures", [])
    if not isinstance(raw, list) or len(raw) > MAX_EDIT_PROVIDER_FAILURES:
        raise ValueError("invalid stored provider failures")
    return [EditProviderFailure.model_validate(item) for item in raw]


def _delivered_summary(store: CorrectionJobStore, job_id: str) -> tuple[str, dict[str, Any]] | None:
    """The delivered candidate's route and hash-checked report, if readable."""

    try:
        deliverable = store.current_deliverable(job_id)
        if deliverable is None:
            return None
        records = [
            item
            for item in store.candidates_for_job(job_id)
            if item.ordinal == deliverable.candidate_index
        ]
        if len(records) != 1:
            return None
        data = store.read_artifact(records[0].result_artifact_id)
        if hashlib.sha256(data).hexdigest() != records[0].result_sha256:
            return None
        summary = loads_bounded(data, max_depth=MAX_STORED_JSON_DEPTH)
    except (CorrectionJobStoreError, OSError, ValueError, TypeError):
        return None
    if not isinstance(summary, dict) or summary.get("job_id") != job_id:
        return None
    return records[0].service_id, summary


def applied_restoration(store: CorrectionJobStore, job_id: str) -> dict[str, Any] | None:
    """What the restore step did to the job's delivered picture (decision 1211).

    The store answers through the binding that serves the picture; ``None`` without one."""

    try:
        evidence = store.delivered_restoration(job_id)
    except (CorrectionJobStoreError, OSError, ValueError, TypeError):
        return None
    if evidence is None or evidence.effective is None:
        return None
    return {
        "requested": evidence.requested,
        "effective": evidence.effective,
        "restored_fraction": evidence.restored_fraction,
        "skip_reason": evidence.skip_reason,
    }


def _job_details(
    store: CorrectionJobStore,
    job: DurableCorrectionJob,
    *,
    planning: bool = False,
    diagnostics: bool = False,
    include_restoration: bool = False,
) -> dict[str, Any]:
    """The read-only details document of one job (R-267): everything is read from what the
    job already stored, hash-checked against its candidate record; a part that cannot be read
    is ``null`` (the reader says so), never filled in."""

    document: dict[str, Any] = {
        "schema": JOB_PLANNING_DETAILS_SCHEMA if planning else JOB_DETAILS_SCHEMA,
        "job_id": job.job_id,
        "state": job.state.value,
        "verdict": _details_verdict(store, job),
        "requirements": None,
        "preservation": None,
        "stage_timings": None,
    }
    if planning:
        document["planning"] = planning_details(store, job, diagnostics=diagnostics)
        if diagnostics:
            document["planning"].update(_first_stop_details(store, job))
    delivered = _delivered_summary(store, job.job_id)
    if delivered is None:
        return document
    service_id, summary = delivered
    document["stage_timings"] = _details_timings(summary.get("stage_timings"))
    if include_restoration:
        restoration = applied_restoration(store, job.job_id)
        if restoration is not None:
            document["keep_unchanged"] = restoration
    checks, preservation = _details_checks(summary)
    texts = _details_requirement_texts(store, job.job_id, service_id)
    document["requirements"] = [
        {
            "id": item["requirement_id"],
            "kind": texts.get(item["requirement_id"], (None, None))[0],
            "text": texts.get(item["requirement_id"], (None, None))[1],
            "status": item.get("status") if isinstance(item.get("status"), str) else None,
            "evidence": item.get("evidence") if isinstance(item.get("evidence"), str) else None,
        }
        for item in checks
        if isinstance(item, dict) and isinstance(item.get("requirement_id"), str)
    ]
    document["preservation"] = [
        {
            "id": item["preservation_id"],
            "status": item.get("status") if isinstance(item.get("status"), str) else None,
            "evidence": item.get("evidence") if isinstance(item.get("evidence"), str) else None,
        }
        for item in preservation
        if isinstance(item, dict) and isinstance(item.get("preservation_id"), str)
    ]
    return document


def _licence_entries(
    store: CorrectionJobStore,
    job: DurableCorrectionJob,
    deliverable: CorrectionDeliverableDocument | None,
) -> tuple[tuple[LicenceEntry, ...], bool]:
    """The delivered image's licence entries and whether its stored report was unreadable."""

    if deliverable is None:
        return (), False
    try:
        entries = delivered_licence(store, job.job_id)
    except LicenceProvenanceError:
        return (), True
    return tuple(LicenceEntry.model_validate(item) for item in entries), False


def _deliverable_image_response(
    runtime: DurableCorrectionRuntime, job: DurableCorrectionJob, *, review_ordinal: int | None
) -> Response:
    """Serve the current deliverable bytes with the ``X-Image-*`` headers of its record.

    ``review_ordinal`` is set by the candidate route, which serves only the candidate a job
    is parked on. Bytes are re-hashed against the recorded digest; a mismatch is refused.
    """

    if review_ordinal is not None and job.state is not CorrectionJobState.AWAITING_CANDIDATE_REVIEW:
        return Response(
            json.dumps({"error": "job_not_awaiting_review"}).encode(),
            status_code=409,
            media_type="application/json",
        )
    try:
        found = runtime.store.read_deliverable(job.job_id)
    except AutoReferenceRevokedError:
        return Response(
            json.dumps({"error": "deliverable_revoked"}).encode(),
            status_code=409,
            media_type="application/json",
        )
    except CorrectionJobIntegrityError:
        return Response(
            json.dumps({"error": "deliverable_integrity_failed"}).encode(),
            status_code=500,
            media_type="application/json",
        )
    if found is None:
        return Response(
            json.dumps({"error": "job_has_no_deliverable"}).encode(),
            status_code=409,
            media_type="application/json",
        )
    deliverable, data = found
    if review_ordinal is not None and deliverable.candidate_index != review_ordinal:
        return Response(
            json.dumps({"error": "candidate_not_found"}).encode(),
            status_code=404,
            media_type="application/json",
        )
    return Response(
        data,
        status_code=200,
        media_type=_sniffed_image_media_type(data),
        headers=deliverable.label.headers(deliverable.sha256),
    )


def _sniffed_image_media_type(data: bytes) -> str:
    """The media type of the served image bytes from their own signature (never a guess)."""

    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


def _job_response(
    job: CorrectionJobView,
    status_code: int,
    limits: CorrectionJobsApiLimits,
    partial: CorrectionPartialResult | None = None,
    deliverable: CorrectionDeliverableDocument | None = None,
    licence: tuple[LicenceEntry, ...] = (),
    licence_unreadable: bool = False,
    clarification: CorrectionClarificationDocument | None = None,
    place: QueuePosition | None = None,
) -> Response:
    content = CorrectionJobReceipt(
        queue=None if place is None else queue_document(place, _utc_now()),
        job_id=job.job_id,
        state=job.state.value,
        reason_code=job.reason_code,
        candidate_index=job.candidate_index,
        cancel_requested=job.cancel_requested,
        etag=job.etag,
        version=job.version,
        effective_preservation_mode=job.effective_preservation_mode,
        preservation_mode_source=job.preservation_mode_source,
        candidate_review_mode=job.candidate_review_mode,
        partial_result=partial,
        deliverable=deliverable,
        clarification=clarification,
        licence=licence,
        licence_unreadable=licence_unreadable,
    ).model_dump(mode="json")
    encoded = json.dumps(content, separators=(",", ":")).encode()
    if len(encoded) > limits.max_response_bytes:
        return _error(500, "correction_response_too_large", limits)
    return Response(
        status_code=status_code,
        content=encoded,
        media_type="application/json",
    )


def _error(
    status_code: int,
    code: str,
    limits: CorrectionJobsApiLimits,
    detail: str = "",
    fields: Mapping[str, str | int | None] | None = None,
) -> Response:
    body: dict[str, str | int | None] = {"error": code}
    if detail:
        body["detail"] = detail
    body.update(fields or {})
    encoded = json.dumps(body, separators=(",", ":")).encode()
    if len(encoded) > limits.max_response_bytes:
        return Response(status_code=500, content=b"")
    return Response(status_code=status_code, content=encoded, media_type="application/json")


def _authorize(authorizer: RequestAuthorizer, request: Request) -> str:
    try:
        actor_id = authorizer(request)
    except CorrectionAuthenticationError:
        raise
    except Exception as error:
        raise CorrectionAuthenticationError(401, "correction_authentication_required") from error
    if not isinstance(actor_id, str) or not actor_id:
        raise CorrectionAuthenticationError(401, "correction_authentication_required")
    return actor_id


def _utc_now() -> datetime:
    return datetime.now(UTC)


__all__ = [
    "CorrectionAuthenticationError",
    "CorrectionJobReceipt",
    "CorrectionJobSubmissionEnvelope",
    "CorrectionJobsApiLimits",
    "CorrectionJobsApiModel",
    "CorrectionPlanReviewRequest",
    "DurableCorrectionDispatcher",
    "PlanReviewAuthorization",
    "correction_api_limits_from_runtime",
    "correction_jobs_app_from_runtime",
    "correction_request_authorizer",
    "create_correction_jobs_app",
]
