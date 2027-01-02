"""Generation pipeline orchestrator (GEN-PIPELINE, R-165, R-206, R-219, R-221, R-229).

One job runs: plan the original prompt (once) -> retrieve references (optional) -> prepare
the prompt (optional enhancement, code-owned roster) -> generate ``n`` candidates -> verify
and rank them -> select -> one terminal state. Every stage is an injected
:class:`GenerationStages` call, so the state machine, the deadlines, the caps and the
terminal decision live here and are testable without a model.

Fail-closed invariant (an allowlist, not a denylist):

* the terminal set is closed (:data:`generation_jobs.TERMINAL_STATES`) and a job reaches
  one of them exactly once (a compare-and-set in the store);
* ``completed`` is the only pass and exactly one function, :func:`_terminal_for_verdict`,
  can name it; it needs the selected verdict to be a pass produced for this job, ledger,
  prompt and sent references, over the stored candidate bytes, with the job's cap set empty
  and equal to the verdict's caps;
* every other outcome is the most severe allowlisted non-pass; an exception that is not on
  an explicit mapping becomes ``failed`` with ``internal_error``; there is no default
  branch that yields ``completed``;
* a cap is job state: every stage adds its reasons to one set that acceptance receives and
  the final decision compares again;
* a job past its deadline with at least one candidate is ``completed_unverified`` and never
  a pass (R-205); without a candidate it is ``timed_out``;
* a stage that overruns its own seconds is not the job deadline: it follows that stage's
  failure rule (planning ``failed``; retrieval text-only and capped ``retrieval_unavailable``;
  enhancement plain text-only and capped; generation keeps the finished candidates and caps
  ``n_incomplete``; verification ``completed_unverified``), and only the job deadline is
  ``timed_out``;
* every job-record write has a terminal fallback, so no persistence failure can leave a job
  open: the terminal write retries with a minimal record, and a job that still cannot be
  written is excluded from the admission count (and retried) instead of holding its slot.
* a manual-selection wait that survived a restart can end ``completed`` only through
  :func:`_terminal_for_verdict`, and only after the stored candidate bytes, the stored
  verdict record (bound to that candidate digest, the request, the planner ids and the
  configuration) and the job's own record re-hash identically (decision 247); any mismatch,
  missing or unreadable item is a non-pass. A wait is never removed before its fallible
  checks ran: an unexpected error leaves a wait selectable (a retryable refusal) or ends the
  job ``failed``, and never leaves it neither selectable nor terminal.

Generate-then-correct (GEN-CORRECT, R-008, R-165): after selection, and only when
``generation_pipeline.correction`` asks for it, one injected :class:`GenerationCorrector` call
corrects the selected candidate's exact bytes with the job's own ledger and frozen bundle (no
second plan, no second retrieval). ``_terminal_for_verdict`` stays the only writer of
``completed`` and is called once more with the correction claim: a correction that is a full
automatic pass bound to this job (same candidate bytes, ledger and bundle, no cap) completes the
job with the corrected image as the named deliverable; every other correction outcome leaves
the generation verdict's own terminal. The generation candidate and its verdict stay in the
record beside the correction, and a correction failure, timeout or cancellation never drops
them. The stage is durable in the job row (``correcting``); an interrupted one ends ``failed``
(``correction_interrupted``, the interrupt policy) on every path: a crash (recovery), a graceful
``aclose`` and a restart alike, and never in the generation verdict's own terminal state. Every
path that concludes a job (automatic selection, a manual ``select``, the selection timer) is
registered in ``_concluding``: ``cancel`` and ``aclose`` then only set a flag, cancel the
correction task if it exists and wait for the conclusion's single terminal write, so a stop or
cancel landing before the correction task exists (while ``correcting`` is written) takes effect
when the stage registers its task. Resume is GEN-RESUME.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import secrets
import threading
import time
from collections import Counter
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Coroutine,
    Iterable,
    Mapping,
    Sequence,
)
from contextlib import AbstractContextManager, asynccontextmanager, suppress
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, Final, Literal, NoReturn, Protocol, TypeVar, cast

from image_correction import generation_reference_send
from image_correction.audit_plan import RequirementStatus
from image_correction.audit_receipt import (
    GeneratedSourceDispatch,
    GeneratedSourceProof,
    LiveGeneratedSource,
)
from image_correction.auto_reference_access import is_release_refusal
from image_correction.auto_reference_client import AutoReferenceClientError, parse_stored_bundle
from image_correction.auto_reference_evidence import CAP_REASON_NEGATION_SCOPE
from image_correction.candidate_text import (
    BoundOcrReader,
    CandidateTextChecker,
    FrozenTextPlan,
    ReviewedTextScope,
    TextEvidence,
    TextOutcome,
    judge_candidate_text,
)
from image_correction.concept_selection_schema import (
    BATCH_RECORD_DIGEST,
    ConceptSelectionRecord,
    selection_outcome_available,
    selection_record_sha256,
)
from image_correction.concept_selection_schema import (
    evidence_class_of as concept_evidence_class_of,
)
from image_correction.concept_selection_schema import parse_record as parse_concept_selection_record
from image_correction.config import (
    PROMPT_TEXT_TOO_LARGE,
    GenerationPipelineSettings,
    GenerationPromptTextRecordSettings,
)
from image_correction.correction_jobs import CorrectionJobState
from image_correction.count_reader import CountReaderReceipt
from image_correction.deliverable_label import (
    LABEL_AWAITING_REVIEW,
    LABEL_UNVERIFIED,
    REQUIREMENT_ID,
    SELECTION_TIE_GENERATION_WINS,
    UNPLANNED_DISPATCH_TOKENS,
    DeliverableLabel,
    GenerationLabelState,
    demote_unbound,
    generation_label_for,
    label_rank,
    prefer_second,
)
from image_correction.editor_contracts import ImagePayload, ImageRole
from image_correction.generation_acceptance import (
    CANDIDATE_LEAK_CHECK_UNAVAILABLE,
    CANDIDATE_REFERENCE_TEXT_LEAK,
    PASS_REASON,
    CandidateVerdict,
    GenerationAcceptanceError,
    GenerationAcceptanceResult,
    GenerationCandidate,
    GenerationReferenceItem,
    GenerationSelection,
    SourceTextEvidence,
    attested_violation_rows,
    check_image_candidate_leak,
    count_repair_counts,
    count_shortfall_only,
    has_count_requirement,
    leak_roster_sha256,
    rank_candidates,
    references_sha256,
    resolve_selection,
    verdict_measurement_flags,
)
from image_correction.generation_concept_selection import (
    STAGE_ERROR as CONCEPT_STAGE_ERROR,
)
from image_correction.generation_concept_selection import (
    STAGE_TIMEOUT as CONCEPT_STAGE_TIMEOUT,
)
from image_correction.generation_concept_selection import ConceptSelection
from image_correction.generation_correction_skip import (
    REASON_CORRECTION_SKIPPED_CAPPED,
    REASON_CORRECTION_SKIPPED_NOTHING_VIOLATED,
    correction_limits,
    nothing_violated,
)
from image_correction.generation_jobs import (
    CANCELLED_BY_CALLER,
    NO_VERDICT_STATES,
    RESUMABLE_STATES,
    TERMINAL_STATES,
    GeneratedPicture,
    GenerationArtifact,
    GenerationArtifactError,
    GenerationJob,
    GenerationJobConflictError,
    GenerationJobState,
    GenerationJobStore,
    GenerationJobStoreError,
    TerminalProposal,
    new_job_id,
    read_verified_bundle,
)
from image_correction.generation_keyword_evidence import (
    keyword_decision_record,
    no_request_resolution,
    reference_stage_record,
    valid_reference_stage_record,
)
from image_correction.generation_media_authority import (
    CorrectionMediaInputs,
    GenerationMediaAuthority,
    frozen_media_authority,
)
from image_correction.generation_output_size import (
    OUTPUT_SIZE_REFERENCE_UNREADABLE,
    SOURCE_AUTO,
    SOURCE_USER,
    OutputGeometry,
    OutputSizeError,
    OutputSizePlan,
    ReferenceDims,
    geometry_matches,
    plan_output_size,
    select_first_reference,
)
from image_correction.generation_planning import (
    edit_reply_unusable,
    generation_prompt_envelope,
    is_trusted_generation_ledger,
)
from image_correction.generation_prompt_composition import ROSTER_LINEAGE_KEY
from image_correction.generation_reference_send import (
    CAP_REFERENCE_SEND_DROPPED,
    HOSTED_OPENAI_EDITOR_FAMILY,
    ReferenceSendBindingError,
    ReferenceSendPlan,
    plan_reference_send,
    verify_sent_bytes,
)
from image_correction.generation_reference_verification import (
    ReferenceVerificationResult,
    apply_reference_verdicts,
    is_verification_of,
    recorded_provider_id,
)
from image_correction.generation_references import (
    DROP_CODES_KEY,
    FROZEN_MEMBER_UNVERIFIED,
    REFERENCE_VERIFICATION_UNAVAILABLE,
    GenerationReferenceBundle,
    GenerationReferenceRecord,
    GenerationRefillCandidate,
    build_generation_bundle,
    frozen_bundle_withheld,
    frozen_member_bindings,
    reference_drop_codes,
    reference_trim_of,
)
from image_correction.generation_registry import (
    ASPECT_RATIO_PATTERN,
    SIZE_PATTERN,
    GeminiGeneratorSettings,
    GenerationCall,
    GeneratorSettings,
    HostedGeneratorSettings,
    OpenAIImageGeneratorSettings,
    check_deadline_feasible,
    size_exceeds_measured_capacity,
)
from image_correction.generation_request_images import (
    LABEL_PLACE_IDENTITY_UNVERIFIED,
    LABEL_REFERENCE_USED_AS_CANVAS,
    EditSource,
    EditSourceEnvelope,
    RequestImageError,
    canvas_document,
    is_user_reference,
    place_label_document,
    prepare_edit_source,
    select_canvas,
    user_reference_document,
    user_reference_records,
)
from image_correction.generation_requirement_verdicts import requirement_verdict_record
from image_correction.generation_resume import (
    CANDIDATE_TAMPERED,
    CANDIDATE_UNAVAILABLE,
    CLOUD_DISPATCH_INTERRUPTED,
    CLOUD_DISPATCHING,
    CLOUD_FINISHED,
    CLOUD_NOT_REDISPATCHED,
    CLOUD_RIGHTS_UNAVAILABLE,
    GENERATOR_CHANGED,
    GENERATOR_UNAVAILABLE,
    PLAN_COUNT_SCHEMA,
    PLAN_INTENT_SCHEMA,
    PLAN_SCHEMA,
    PLAN_UNAVAILABLE,
    PROGRESS_UNREADABLE,
    PROMPT_SCHEMA,
    PROMPT_UNAVAILABLE,
    REFERENCE_VERIFICATION_MISSING,
    REQUEST_IMAGE_UNAVAILABLE,
    REQUEST_UNAVAILABLE,
    RESUME_FAILED,
    RETRIEVAL_EXPIRED,
    RETRIEVAL_PARTIAL,
    RETRIEVAL_UNAVAILABLE,
    STATE_NOT_RESUMABLE,
    Progress,
    ProgressCandidate,
    ResumeRefusedError,
    decode_document,
    decode_request,
    encode_document,
    historical_ledger_sha256,
    parse_plan,
    parse_progress,
    parse_prompt,
    parse_request,
    plan_document,
    progress_document,
    prompt_document,
    remaining_ranges,
    request_document,
)
from image_correction.generation_retrieval import (
    IDENTITY_UNREFERENCED,
    GenerationKeywordSet,
    GenerationRetrievalOutcome,
    IdentityCapFinding,
    check_unreferenced_identity_finding,
    original_prompt_envelope,
)
from image_correction.generation_untrusted_keywords import LEDGER_MODE, UntrustedRetrievalPlan
from image_correction.generation_verifier_route import (
    REFUSAL_NAMED_BUDGET,
    VERIFIER_ROUTE_NAMED_CLAUDE,
)
from image_correction.image_generation import (
    MAX_CANDIDATES_PER_JOB,
    GenerationError,
    normalize_generation,
)
from image_correction.image_headers import (
    ImagePixelBoundError,
    read_encoded_image_header,
    require_single_frame_image,
)
from image_correction.images_edit_endpoint import build_image_payload
from image_correction.job_queue import (
    DispatchDrain,
    QueueClaim,
    QueueError,
    QueuePosition,
    QueuePump,
    QueueReceipt,
    UploadTurn,
    can_finish,
    forget_abandoned,
    place_of_row,
    queue_refusal,
)
from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    loads_bounded,
    validate_json_bounded,
)
from image_correction.keep_unchanged import edit_delivery
from image_correction.licence_provenance import (
    LicenceProvenanceError,
    LicenceUse,
    licence_entry,
    merge_licence,
)
from image_correction.likeness_block import LIKENESS_UNVERIFIED_CODE, likeness_refusal
from image_correction.merged_vlm_contract import (
    IntentReading,
    MergedReplyError,
    RetrievedConcept,
    validate_intent_reading,
)
from image_correction.merged_vlm_generation import RECORD_KEY as MERGED_RECORD_KEY
from image_correction.merged_vlm_generation import MergedGenerationPlan
from image_correction.model_memory_pass import LABEL as MODEL_MEMORY_LABEL
from image_correction.model_memory_pass import (
    REASON_DEADLINE as MODEL_MEMORY_DEADLINE,
)
from image_correction.model_memory_pass import (
    REASON_RECORD_INVALID as MODEL_MEMORY_RECORD_INVALID,
)
from image_correction.model_memory_pass import (
    SCHEMA as MODEL_MEMORY_SCHEMA,
)
from image_correction.model_memory_pass import (
    WAIVED_CAP as MODEL_MEMORY_WAIVED_CAP,
)
from image_correction.model_memory_pass import Item as ModelMemoryItem
from image_correction.model_memory_pass import record_is_intact as model_memory_record_is_intact
from image_correction.model_memory_stage import CandidateImage as ModelMemoryCandidate
from image_correction.observation_audit import AttestedViolation, CountRepairFact
from image_correction.planning_dispatch import (
    EDIT_SCOPE_WHOLE_IMAGE,
    IN_PROCESS_JOB_SUFFIX,
    INPUT_ENHANCED_PROMPT,
    PLANNER_STOP_UNUSABLE_REPLY,
)
from image_correction.prompt_enhancement import (
    ORIGINAL_LEDGER_UNTRUSTED,
    UNTRUSTED_LEDGER_KEY,
    original_ledger_refusal,
    refused_untrusted_ledger_rewrite,
    untrusted_ledger_record,
    untrusted_ledger_rewrite_accepted,
)
from image_correction.prompts import PromptRole
from image_correction.reference_dispatch import (
    GENERATION_DISPATCH,
    EditReferencePlan,
    PlannedEditReference,
)
from image_correction.reference_downscale import (
    REFERENCE_TOO_LARGE_FOR_HARDWARE,
    ReferenceTooLargeError,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_planner import PlannerImage
from image_correction.resources import run_non_abandonable_thread, wait_non_abandonable_task
from image_correction.result_gate import FinalResultStatus
from image_correction.source_text_attribution import SourceTextScope
from image_correction.store_instance import StoreInstanceHold, ensure_store_instance
from image_correction.technical_verifier import outside_user_mask_changes
from image_correction.text_carriers import occurs_on_unit_boundary
from image_correction.text_check import TEXT_CHECK_MODES, extract_prompt_excerpt
from image_correction.user_mask import (
    USER_MASK_MEDIA_TYPE,
    UserMaskError,
    ValidatedUserMask,
    validate_user_mask,
)
from image_correction.user_supplied_references import UserReferenceError, UserSuppliedReference
from image_correction.variant_selection import decisions_document
from image_correction.vlm_provider_ids import PROVIDER_OPENAI
from image_correction.wait_limits import bounded_offset, bounded_wait, utc_deadline

logger = logging.getLogger(__name__)

T = TypeVar("T")

# Protocol-bound: cap reasons the orchestrator itself adds (retrieval, prompt and licence
# reasons come from their stages; the set is open on purpose, a reason only ever *blocks*).
CAP_DEADLINE: Final = "deadline_exceeded"
CAP_N_INCOMPLETE: Final = "n_incomplete"
CAP_RETRIEVAL_UNAVAILABLE: Final = "retrieval_unavailable"
CAP_REFERENCE_NOT_ASSIGNABLE: Final = "reference_not_assignable"
CAP_REFERENCES_NOT_VERIFIED: Final = "references_not_verified"
CAP_ENHANCEMENT_TIMEOUT: Final = "enhancement_timeout"
CAP_ENHANCEMENT_UNAVAILABLE: Final = "enhancement_unavailable"
# Decision 1071: the generator got a rewrite of a prompt whose ledger is untrusted, accepted by
# the same-intent verdict alone. It stands beside ``ledger_untrusted`` and nothing lifts it.
CAP_ENHANCED_ON_UNTRUSTED_LEDGER: Final = "enhanced_on_untrusted_ledger"
# Protocol-bound: the refusal of a rewrite whose lineage does not match the job's ledger trust.
_REWRITE_TRUST_UNBOUND: Final = "enhanced_prompt_trust_unbound"
# Protocol-bound: the prompt stage's cap for references dropped because the prompt with their
# roster exceeds the token limit; also the refusal of a rewrite that caused it.
_ROSTER_OVER_BUDGET: Final = "roster_over_budget"
# Protocol-bound: lineage keys that describe one composed generator prompt. A refused rewrite's
# own are dropped: the prompt that is sent was composed by the untrusted-ledger path.
_COMPOSITION_LINEAGE_KEYS: Final = frozenset(
    {ROSTER_LINEAGE_KEY, "roster_refusal", "prompt_budget", "glossary"}
)
# Protocol-bound reasons for planner-less, permanently unverified generation.
PLANNER_UNAVAILABLE: Final = "planner_unavailable"
PLANNER_PAYLOAD_REJECTED: Final = "planner_payload_rejected"
# Decision 1050 A1: the local planner's bound reply was refused by the payload validator.
LOCAL_PLANNER_PAYLOAD_REJECTED: Final = "local_planner_payload_rejected"
# Decision 1050, protocol-bound labels of ``original_prompt_dispatch`` (cause, route, proof).
DISPATCH_CAUSE_PAYLOAD_VALIDATION: Final = "payload_validation"
DISPATCH_CAUSE_PLANNER_FAILED: Final = "planner_attempts_failed"
DISPATCH_CAUSE_PLANNING_TIMEOUT: Final = "planning_timeout"
DISPATCH_ROUTE_STANDALONE_LOCAL: Final = "standalone_local"
DISPATCH_PROOF_LOCAL_DIGEST: Final = "local_digest"
DISPATCH_PROOF_NONE: Final = "none_no_reply"
# An overrun cut the planner call off: no ledger and nothing bound, whether or not an earlier
# attempt of that call had already received a reply (review F1), so no "no reply" claim.
DISPATCH_PROOF_INTERRUPTED: Final = "none_planner_interrupted"
# Evidence-bound record key, persisted with GENERATING before the single dispatch (decision 1040).
_ORIGINAL_PROMPT_DISPATCH: Final = "original_prompt_dispatch"
# Decision 1066: the job-record key of ``PlanOutcome.planner_stop``.
_PLANNER_STOP: Final = "planner_stop"
# Protocol-bound non-pass reason for the adopted source of a reference-guided edit.
INPUT_REFERENCE_EDIT_UNVERIFIED: Final = "input_reference_edit_unverified"
INPUT_MASK_EDIT_UNVERIFIED: Final = "input_mask_edit_unverified"
USER_MASK_OUTSIDE_CHANGE: Final = "user_mask_outside_change"
CAP_VERIFICATION_TIMEOUT: Final = "verification_timeout"
# Protocol-bound: the enhancement modes that admit a caller-supplied enhanced prompt.
_CALLER_ENHANCED_MODES: Final = frozenset({"caller_supplied", "caller_or_vlm"})
# Protocol-bound: bound of one reason code (the store's own pattern).
_CODE = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
# Protocol-bound: the job-record key of reader 2's image-number evidence (``ImageReadingEvidence``).
IMAGE_READING_RECORD_KEY: Final = "image_reading"
# Protocol-bound: the job-record key of the effective n and its reason (decision 929).
CANDIDATE_COUNT_RECORD_KEY: Final = "candidate_count"
# Protocol-bound: the priority of a stage queued for a heavy slot (lower is admitted first).
# The enhancer (a managed VLM that the generator cannot share a small GPU with) is admitted
# before every queued stage and never waits behind a generation, which may hold the slot for
# up to the generation stage deadline; a running stage is never pre-empted and equal priorities
# stay first-in first-out. The ranks order stages, they are not deployment choices.
_ENHANCEMENT_PRIORITY: Final = 0
_DEFAULT_PRIORITY: Final = 1
# The reference check (R3-REF-VERIFY) uses the same managed VLM right before enhancement.
_HEAVY_PRIORITY: Final = {
    "enhancement": _ENHANCEMENT_PRIORITY,
    "reference_verification": _ENHANCEMENT_PRIORITY,
}
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
# Protocol-bound: caps kept in the minimal terminal record of a persistence fallback (the
# full record is what failed to fit) and the reason code of a job whose result cannot be
# stored at all.
_MINIMAL_RECORD_ITEMS: Final = 32
PERSIST_FAILED: Final = "persist_failed"
# Protocol-bound: the schema of the stored verdict record a restored wait re-hashes, and the
# name of its failed-candidate item.
# V2 records attest the typed ledger applicability rules. V1 cannot prove that
# every required participant was judged, even when the stored hashes agree.
VERDICT_RECORD_SCHEMA: Final = "generation_verdict_record_v2"
TEXT_VERDICT_RECORD_SCHEMA: Final = "generation_verdict_record_v3"
_ITEM_CANDIDATE: Final = "candidate_bytes"
# Protocol-bound: bound of the cap reasons a resumed job restores (the store caps a record).
_MAX_STORED_CAPS: Final = 128
# Protocol-bound: record fields that carry charged-call and generator-cause evidence between writes.
_CALL_EVIDENCE_KEYS: Final = ("cloud_generation", "generator_errors")


class GenerationPipelineError(RuntimeError):
    """A refusal or conflict with a fixed ``code`` and the HTTP status that carries it."""

    def __init__(
        self,
        code: str,
        status: int = 400,
        *,
        detail: str = "",
        fields: Mapping[str, str | int | None] | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        # Numbers behind a limit refusal (requested, limit); never request text.
        self.detail = detail
        # The same numbers by name (setting, limit, usage) for a caller that acts on them.
        self.fields = {} if fields is None else dict(fields)


class StageFailureError(RuntimeError):
    """A stage ended the job with a known failure; ``code`` becomes the reason code."""

    def __init__(self, code: str, evidence: Mapping[str, Any] | None = None) -> None:
        super().__init__(code)
        self.code = code if _CODE.fullmatch(code) is not None else "stage_failed"
        # Payload-free diagnosis the stage wants kept with the failed job (for example the
        # planner attempt outcomes); stored under ``failure_evidence`` in the job record.
        self.evidence = dict(evidence) if evidence else None


class OriginalPromptAdmittedError(StageFailureError):
    """The planner stage admitted one original-prompt dispatch (decisions 1040, 1050).

    ``code`` is the terminal reason. ``dispatch`` holds the record's closed ``cause``, ``route``
    and ``proof`` labels (decision 1050); the decision-1040 route keeps its record without them.
    The orchestrator dispatches only when the route's own profile switch is on.
    """

    def __init__(
        self,
        evidence: Mapping[str, Any] | None,
        *,
        reason: str,
        dispatch: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(reason, evidence)
        self.dispatch = dict(dispatch) if dispatch is not None else None


class PlannerPayloadRejectedError(OriginalPromptAdmittedError):
    """The configured planner's current authenticated response failed payload validation."""

    def __init__(self, evidence: Mapping[str, Any]) -> None:
        super().__init__(evidence, reason=PLANNER_PAYLOAD_REJECTED)


class StageReviewError(RuntimeError):
    """A stage stopped the job for review before any candidate exists (decision 590, 3A).

    ``code`` becomes the reason code of a ``needs_review`` job: nothing is generated, the request
    waits for a person. No cap or deadline is added here; the job simply ends in that state.
    """

    def __init__(self, code: str, evidence: Mapping[str, Any] | None = None) -> None:
        super().__init__(code)
        self.code = code if _CODE.fullmatch(code) is not None else "stage_review"
        # Payload-free evidence of why the stage stopped (for example the image reading), kept
        # in the job record under ``image_reading`` by ``_run``.
        self.evidence = dict(evidence) if evidence else None


class GeneratorCallError(RuntimeError):
    """A generator call that failed with a fixed, payload-free ``code`` (never provider text).

    The failed chunk is recorded and the job ends with this ``code``; no other generator is
    tried. A hosted generator's egress record is not carried here: it registers it through
    :attr:`StageContext.cloud_record` before the call, so it also survives a cancellation.
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code if _CODE.fullmatch(code) is not None else "generator_failed"


async def _await_unowned(tasks: Iterable[asyncio.Task[Any]]) -> None:
    """Wait for ``tasks`` to finish without ever cancelling them.

    The caller does not own these tasks, so its own cancellation (a client disconnect, a
    ``wait_for``) must not reach them: ``asyncio.gather`` propagates a cancel to its children
    and would cancel a runner that is writing its terminal state. Only unfinished tasks are
    awaited (``gather`` over finished tasks completes without yielding, which spun the loop),
    and the exception of every finished task is retrieved so none is logged late. A task of a
    closed event loop can never finish: a queue pass that a runner's end started while its loop
    was shutting down. It is not awaited; its job is still in the queue for the next start.
    """

    snapshot = tuple(tasks)
    pending = [task for task in snapshot if can_finish(task)]
    if pending:
        await asyncio.wait(pending)
    for task in snapshot:
        if task.done() and not task.cancelled():
            task.exception()


class _PriorityGate:
    """A counting gate that admits queued stages by (priority, arrival).

    ``asyncio.Semaphore`` is first-in first-out, so an enhancement queued behind a long
    generation waited for it. This gate keeps the semaphore's guarantees (bounded holders,
    FIFO within one priority, a cancelled waiter never leaks or steals a slot) and admits the
    lowest priority number first. It never pre-empts a holder.
    """

    def __init__(self, slots: int) -> None:
        self._value = slots
        self._waiters: list[tuple[int, int, asyncio.Future[None]]] = []
        self._arrivals = 0

    @asynccontextmanager
    async def slot(self, priority: int) -> AsyncIterator[None]:
        await self._acquire(priority)
        try:
            yield
        finally:
            self._release()

    async def _acquire(self, priority: int) -> None:
        if self._value > 0 and not self._waiters:
            self._value -= 1
            return
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._arrivals += 1
        entry = (priority, self._arrivals, future)
        self._waiters.append(entry)
        try:
            await future
        except asyncio.CancelledError:
            if future.done() and not future.cancelled():
                # Granted at the same moment the waiter was cancelled: hand the slot on.
                self._release()
            elif entry in self._waiters:
                self._waiters.remove(entry)
            raise

    def _release(self) -> None:
        self._value += 1
        while self._waiters and self._value > 0:
            best = min(self._waiters, key=lambda item: (item[0], item[1]))
            self._waiters.remove(best)
            if best[2].done():
                continue
            self._value -= 1
            best[2].set_result(None)

    def waiting(self) -> int:
        return len(self._waiters)


class _DeadlineExceededError(Exception):
    """The JOB deadline was reached (never an ``Exception`` a stage may swallow)."""


class _StageOverrunError(Exception):
    """One stage used up its own seconds (or its client timed out); the job deadline was
    not reached. Each stage maps this to its own failure rule."""

    def __init__(self, stage: str) -> None:
        super().__init__(stage)
        self.stage = stage


class _UnverifiedError(Exception):
    """The candidates exist but could not be verified in time: never a pass."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _require_verification_window(record: Mapping[str, Any]) -> None:
    block = record.get("verifier")
    if (
        isinstance(block, Mapping)
        and block.get("route") == VERIFIER_ROUTE_NAMED_CLAUDE
        and block.get("refusal") == REFUSAL_NAMED_BUDGET
    ):
        raise _UnverifiedError(REFUSAL_NAMED_BUDGET)


# --- request ----------------------------------------------------------------------------

# Protocol-bound: the request contract a submission is resolved under; it is bound into the
# request digest, so a request of another contract can never replay or resume as this one.
REQUEST_CONTRACT: Final = "generation-jobs/2"
# Protocol-bound: the optional request fields that need a consumer. A non-null value of a
# field the service's ``request_capabilities`` does not name is refused as
# ``<field>_unsupported``, never ignored (decision 315).
OPTIONAL_REQUEST_FIELDS: Final = (
    "aspect_ratio",
    "size",
    "text_check",
    "expected_text",
    "input_image",
    "user_references",
    "edit_scope",
    "user_mask",
    "keep_unchanged",
)
# The optional fields this build consumes (the production capability set). ``text_check`` and
# ``expected_text`` have no consumer yet (batch E2, stage E2e) and are refused by name;
# ``input_image`` and ``user_references`` are consumed by the request-image stages of
# ``_execute`` (batch E1). ``edit_scope`` is consumed only while the profile lets an edit reach the
# editor without a plan (``PlanlessEditOptions.from_generation``). ``keep_unchanged`` is consumed
# by the correction stage, so a service without one refuses it.
SUPPORTED_REQUEST_FIELDS: Final[frozenset[str]] = frozenset(
    {"aspect_ratio", "size", "input_image", "user_references", "user_mask", "keep_unchanged"}
)
# Protocol-bound: the correction stage's refusal for an editor whose capability takes no
# references, and the request-level code the job record names it by when the user sent some.
_EDITOR_REFERENCES_UNSUPPORTED: Final = "references_unsupported"
# Protocol-bound: the correction job's terminal states that name neither a completion nor a
# delivery; only these can be recorded as ended before the reference stage.
_STOPPED_CORRECTION_STATES: Final[frozenset[str]] = frozenset(
    {
        CorrectionJobState.NEEDS_REVIEW,
        CorrectionJobState.FAILED,
        CorrectionJobState.CANCELLED,
        CorrectionJobState.TIMED_OUT,
    }
)
USER_REFERENCES_WITH_INPUT_IMAGE_UNSUPPORTED: Final = "user_references_with_input_image_unsupported"
# Protocol-bound: media types of a declared request image.
REQUEST_IMAGE_MEDIA_TYPES: Final = frozenset({"image/png", "image/jpeg", "image/webp"})
_ASPECT_RATIO = re.compile(ASPECT_RATIO_PATTERN, re.ASCII)
_SIZE = re.compile(SIZE_PATTERN, re.ASCII)


@dataclass(frozen=True, slots=True)
class RequestImage:
    """A request image declared by the SHA-256 of its exact bytes and its media type (never a
    path); a user reference may carry a short label and explicit cloud comparison permission."""

    sha256: str
    media_type: str
    label: str | None = None
    allow_cloud_comparison: bool = False

    def document(self) -> dict[str, Any]:
        if type(self.allow_cloud_comparison) is not bool:
            raise GenerationPipelineError("user_references_invalid")
        document: dict[str, Any] = {
            "sha256": self.sha256,
            "media_type": self.media_type,
            "label": self.label,
        }
        if self.allow_cloud_comparison is True:
            document["allow_cloud_comparison"] = True
        return document


@dataclass(frozen=True, slots=True)
class GenerationSubmission:
    """What a caller may send: the prompt, an optional enhanced prompt, ``n``, a generator
    id, a seed, the cloud permission, the output geometry, the text-check mode, an input
    image and user references. Selection mode, deadlines and correction are profile settings
    and can never be set here."""

    prompt: str
    enhanced_prompt: str | None = None
    n: int | None = None
    generator_id: str | None = None
    seed: int | None = None
    # None takes the profile's ``admission.default_allow_cloud`` (decision 296d).
    allow_cloud: bool | None = None
    aspect_ratio: str | None = None
    size: str | None = None
    text_check: str | None = None
    input_image: RequestImage | None = None
    user_references: tuple[RequestImage, ...] | None = None
    # Decision 524: verbatim prompt excerpts the final image must show (present polarity
    # only). Left out of the digest documents while None, so no request digest moves.
    expected_text: tuple[str, ...] | None = None
    # Decision 1052: the user's own scope of an ``input_image`` edit (``whole_image``), used when
    # the edit is sent without a plan. Left out of the digest documents while None, as above.
    edit_scope: str | None = None
    user_mask: RequestMask | None = None
    # Decision 1211: the user's restore choice for an ``input_image`` edit; None follows the
    # correction route's profile. Left out of the digest documents while None, as above.
    keep_unchanged: bool | None = None


@dataclass(frozen=True, slots=True)
class RequestMask:
    """The identity of the separate, role-bound generation mask upload."""

    sha256: str
    media_type: str

    def document(self) -> dict[str, str]:
        return {"sha256": self.sha256, "media_type": self.media_type}


def _user_mask_document(mask: RequestMask | None) -> dict[str, Any]:
    return {} if mask is None else {"user_mask": mask.document()}


def _edit_scope_document(scope: str | None) -> dict[str, Any]:
    return {} if scope is None else {"edit_scope": {"kind": scope}}


def _keep_unchanged_document(choice: bool | None) -> dict[str, Any]:
    return {} if choice is None else {"keep_unchanged": choice}


def _expected_text_document(texts: tuple[str, ...] | None) -> dict[str, Any]:
    return {} if texts is None else {"expected_text": list(texts)}


def _requested_values(submission: GenerationSubmission) -> dict[str, Any]:
    return {
        "n": submission.n,
        "generator_id": submission.generator_id,
        "allow_cloud": submission.allow_cloud,
        "aspect_ratio": submission.aspect_ratio,
        "size": submission.size,
        "text_check": submission.text_check,
        **_expected_text_document(submission.expected_text),
        **_edit_scope_document(submission.edit_scope),
        **_keep_unchanged_document(submission.keep_unchanged),
    }


def _images_document(images: tuple[RequestImage, ...] | None) -> list[dict[str, Any]] | None:
    return None if images is None else [image.document() for image in images]


@dataclass(frozen=True, slots=True)
class ResolvedSubmission:
    """A validated submission with the generator, ``n`` and geometry resolved from the
    profile; ``requested`` is the caller's submission as sent."""

    prompt: str
    enhanced_prompt: str | None
    n: int
    generator_id: str
    seed: int | None
    allow_cloud: bool
    # Output geometry as sent to the generator: a local generator's ``WxH`` size, or a
    # hosted generator's aspect wire value (None lets the provider choose).
    aspect_ratio: str | None
    size: str | None
    text_check: str | None
    input_image: RequestImage | None
    user_references: tuple[RequestImage, ...] | None
    expected_text: tuple[str, ...] | None
    # Decision 929: the largest n this job may run with (an explicit n, else the profile's
    # count-conditional bound); checked at admission, never part of the request digest.
    n_bound: int
    requested: GenerationSubmission

    def document(self) -> dict[str, Any]:
        """The digest document: the caller's values (an absent field stays None, so an
        explicit default never collides with an omitted one) beside the resolved ones."""

        return {
            "contract": REQUEST_CONTRACT,
            "prompt": self.prompt,
            "enhanced_prompt": self.enhanced_prompt,
            "seed": self.seed,
            "input_image": None if self.input_image is None else self.input_image.document(),
            "user_references": _images_document(self.user_references),
            **_user_mask_document(self.requested.user_mask),
            "requested": _requested_values(self.requested),
            "resolved": {
                "n": self.n,
                "generator_id": self.generator_id,
                "allow_cloud": self.allow_cloud,
                "aspect_ratio": self.aspect_ratio,
                "size": self.size,
                "text_check": self.text_check,
                **_expected_text_document(self.expected_text),
            },
        }

    def record_document(self) -> dict[str, Any]:
        """The request as the job record keeps it: digests and lengths of the prompts and
        digests of the images, never their text or labels, so a caller can never grow the
        record (F2)."""

        enhanced = self.enhanced_prompt
        references = self.user_references
        return {
            "contract": REQUEST_CONTRACT,
            "prompt_sha256": _sha256_text(self.prompt),
            "prompt_characters": len(self.prompt),
            "enhanced_prompt_sha256": None if enhanced is None else _sha256_text(enhanced),
            "enhanced_prompt_characters": None if enhanced is None else len(enhanced),
            "n": self.n,
            "generator_id": self.generator_id,
            "seed": self.seed,
            "allow_cloud": self.allow_cloud,
            "aspect_ratio": self.aspect_ratio,
            "size": self.size,
            "text_check": self.text_check,
            **self._expected_text_record(),
            **_edit_scope_document(self.requested.edit_scope),
            **_keep_unchanged_document(self.requested.keep_unchanged),
            **_user_mask_document(self.requested.user_mask),
            "input_image_sha256": None if self.input_image is None else self.input_image.sha256,
            "user_reference_count": None if references is None else len(references),
            "user_references_sha256": (
                None if references is None else _canonical_sha256(_images_document(references))
            ),
            "request_sha256": self.sha256(),
        }

    def _expected_text_record(self) -> dict[str, Any]:
        """Count and digest of the expected texts (never the texts: the record stays small)."""

        texts = self.expected_text
        if texts is None:
            return {}
        return {
            "expected_text_count": len(texts),
            "expected_text_sha256": _canonical_sha256(list(texts)),
        }

    def sha256(self) -> str:
        """Digest of the exact UTF-8 bytes of every field (no normalization, UN-01)."""

        return _canonical_sha256(self.document())

    def request_images(self) -> tuple[RequestImage, ...]:
        """The declared images in transport and storage order: the input image first, then
        the user references in request order."""

        head = () if self.input_image is None else (self.input_image,)
        return head + (self.user_references or ())

    def request_parts(self) -> tuple[RequestImage | RequestMask, ...]:
        images = self.request_images()
        mask = self.requested.user_mask
        return images if mask is None else (*images, mask)


def bind_request_images(resolved: ResolvedSubmission, images: Sequence[bytes]) -> tuple[bytes, ...]:
    """The request image and mask bytes, one per declaration in ``request_parts()`` order, each
    hashing to its declared SHA-256 (the digest binds the bytes, never a path or a name)."""

    declared = resolved.request_parts()
    if not isinstance(images, Sequence) or len(images) != len(declared):
        raise GenerationPipelineError("request_image_parts_mismatch")
    for image, data in zip(declared, images, strict=True):
        if type(data) is not bytes or hashlib.sha256(data).hexdigest() != image.sha256:
            raise GenerationPipelineError("request_image_digest_mismatch")
    return tuple(images)


def _canonical_sha256(value: Any) -> str:
    text = json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def submission_from_document(document: Mapping[str, Any]) -> GenerationSubmission:
    """The caller's submission a stored digest document was resolved from (resume, queue).

    A resume checks the document's shape and types with ``generation_resume.parse_request``;
    the queue reads back bytes it wrote, bound by their digest. Either caller then re-resolves
    it and requires the same document and digest.
    """

    def image(value: Mapping[str, Any]) -> RequestImage:
        return RequestImage(
            value["sha256"],
            value["media_type"],
            value["label"],
            value.get("allow_cloud_comparison", False),
        )

    requested = dict(document["requested"])
    stored_image = document["input_image"]
    references = document["user_references"]
    expected = requested.pop("expected_text", None)
    scope = requested.pop("edit_scope", None)
    mask = document.get("user_mask")
    return GenerationSubmission(
        expected_text=None if expected is None else tuple(expected),
        edit_scope=None if scope is None else scope["kind"],
        user_mask=None if mask is None else RequestMask(mask["sha256"], mask["media_type"]),
        prompt=document["prompt"],
        enhanced_prompt=document["enhanced_prompt"],
        seed=document["seed"],
        input_image=None if stored_image is None else image(stored_image),
        user_references=None if references is None else tuple(map(image, references)),
        **requested,
    )


def _text_refusal(value: object, code: str, *, limit: int) -> str:
    """A prompt is text without NUL or lone surrogates, within the configured length."""

    if not isinstance(value, str) or not value.strip():
        raise GenerationPipelineError(code)
    if len(value) > limit:
        raise GenerationPipelineError(code.replace("_invalid", "_too_long"), 413)
    if "\x00" in value:
        raise GenerationPipelineError(code)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise GenerationPipelineError(code) from None
    return value


def _expected_text_refusal(value: object, prompt: str) -> tuple[str, ...] | None:
    """The request's ``expected_text``: a non-empty tuple of verbatim excerpts of the prompt.

    Each entry passes the text check's own excerpt rule (not blank, no bidi control, a whole
    quote pair at most, found in the prompt after NFC, at a place that cuts no word), so a
    translated or invented text is refused here and never reaches the judge. Equal entries are
    allowed: the plan merges them.
    The count and size limits are the profile's ``text_verification`` keys, applied by the
    plan (``text_expectations``), which has the profile.
    """

    if value is None:
        return None
    if type(value) is not tuple or not value:
        raise GenerationPipelineError("expected_text_invalid")
    for item in value:
        if type(item) is not str:
            raise GenerationPipelineError("expected_text_invalid")
        excerpt = extract_prompt_excerpt(prompt, item).excerpt
        if excerpt is None or not occurs_on_unit_boundary(prompt, excerpt.text):
            raise GenerationPipelineError("expected_text_invalid")
    return value


def _image_refusal(value: object, code: str, *, label_limit: int | None) -> RequestImage:
    """A declared image: a lowercase SHA-256, a listed media type and, for a user reference
    only (``label_limit`` set), an optional label that is valid prompt-like text."""

    if (
        type(value) is not RequestImage
        or type(value.sha256) is not str
        or _DIGEST.fullmatch(value.sha256) is None
        or type(value.media_type) is not str
        or value.media_type not in REQUEST_IMAGE_MEDIA_TYPES
        or type(value.allow_cloud_comparison) is not bool
        or (label_limit is None and value.allow_cloud_comparison)
    ):
        raise GenerationPipelineError(code)
    if value.label is not None:
        if label_limit is None:
            raise GenerationPipelineError(code)
        _text_refusal(value.label, code, limit=label_limit)
    return value


def _request_images(
    submission: GenerationSubmission, *, label_limit: int
) -> tuple[RequestImage | None, tuple[RequestImage, ...] | None]:
    """The input image and the ordered user references; one image is never sent twice."""

    image = submission.input_image
    if image is not None:
        image = _image_refusal(image, "input_image_invalid", label_limit=None)
    references = submission.user_references
    if references is None:
        return image, None
    if type(references) is not tuple:
        raise GenerationPipelineError("user_references_invalid")
    checked = tuple(
        _image_refusal(item, "user_references_invalid", label_limit=label_limit)
        for item in references
    )
    digests = [item.sha256 for item in checked]
    if image is not None:
        digests.append(image.sha256)
    if len(set(digests)) != len(digests):
        raise GenerationPipelineError("user_reference_duplicate")
    if any(item.allow_cloud_comparison for item in checked):
        if image is None or submission.allow_cloud is not True:
            raise GenerationPipelineError("user_reference_cloud_comparison_not_allowed", 403)
        if not all(item.allow_cloud_comparison for item in checked):
            raise GenerationPipelineError("user_reference_cloud_comparison_incomplete")
    return image, checked


def _resolve_geometry(
    generator: GeneratorSettings | HostedGeneratorSettings, submission: GenerationSubmission
) -> tuple[str | None, str | None]:
    """``(aspect_ratio, size)`` resolved for the generator; at most one may be requested.

    A local generator serves an aspect ratio as its ``output_geometry.aspect_sizes`` entry,
    a ``WxH`` size inside its own request bounds (the image service's validator decides) and
    not above the measured capacity, and neither as its ``default_aspect_ratio`` entry; it is
    always sent a size. A hosted Gemini generator takes only an aspect wire value of its
    ``allowed_aspect_ratios``; without one it uses its profile ``aspect_ratio``. The hosted
    OpenAI generator serves exactly the sizes of its ``output_geometry``.
    """

    aspect_ratio, size = submission.aspect_ratio, submission.size
    if aspect_ratio is not None and (
        type(aspect_ratio) is not str or _ASPECT_RATIO.fullmatch(aspect_ratio) is None
    ):
        raise GenerationPipelineError("aspect_ratio_invalid")
    if size is not None and (type(size) is not str or _SIZE.fullmatch(size) is None):
        raise GenerationPipelineError("size_invalid")
    if aspect_ratio is not None and size is not None:
        raise GenerationPipelineError("output_geometry_conflict")
    if isinstance(generator, GeminiGeneratorSettings):
        if size is not None:
            raise GenerationPipelineError("size_unsupported_by_generator")
        if aspect_ratio is None:
            return generator.aspect_ratio, None
        if aspect_ratio not in generator.allowed_aspect_ratios:
            raise GenerationPipelineError("aspect_ratio_unsupported_by_generator")
        return aspect_ratio, None
    if isinstance(generator, OpenAIImageGeneratorSettings):
        sizes = generator.output_geometry.aspect_sizes
        if size is not None:
            if size not in sizes.values():
                raise GenerationPipelineError("size_unsupported_by_generator")
            return None, size
        named = aspect_ratio or generator.output_geometry.default_aspect_ratio
        if named not in sizes:
            raise GenerationPipelineError("aspect_ratio_unsupported_by_generator")
        return named, sizes[named]
    client, geometry = generator.client, generator.output_geometry
    # An enabled local generator has a client, and with it an output geometry.
    assert client is not None and geometry is not None
    if aspect_ratio is not None:
        served = geometry.aspect_sizes.get(aspect_ratio)
        if served is None:
            raise GenerationPipelineError("aspect_ratio_unsupported_by_generator")
        return aspect_ratio, served
    if size is None:
        return geometry.default_aspect_ratio, geometry.default_size()
    normalize_generation({"prompt": "geometry-check", "size": size}, client.request)
    if size_exceeds_measured_capacity(generator, size):
        raise GenerationPipelineError("size_exceeds_measured_capacity")
    return None, size


# --- stage contract ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StageContext:
    """What one stage may read: the job id (also the escalation job id of every role), the
    resolved request, the monotonic deadline and the cancel flag (thread safe)."""

    job_id: str
    submission: ResolvedSubmission
    deadline_monotonic: float
    cancelled: Callable[[], bool]
    # Hosted generator evidence sinks (None outside a job run). ``cloud_record`` takes a LIVE
    # dict that the job record then holds by reference, so a call that is cut off by a
    # cancellation, an overrun or the deadline still leaves its record; ``salvage`` takes the
    # finished candidates of such a call (kept only on an overrun or the job deadline).
    cloud_record: Callable[[dict[str, Any]], None] | None = None
    salvage: Callable[[GeneratedChunk], None] | None = None
    # R3-GEN-SIZE-REF: the geometry decided from the first sent reference (None keeps the
    # admitted ``submission`` geometry); generation reads it instead of ``submission``.
    output_geometry: OutputGeometry | None = None
    # Audit 953 C3: job-scoped extra reference images (user/enhancer_saw/unassignable) and
    # reference OCR cache shared across candidates & reseed rounds.
    extra_reference_images: tuple[ImagePayload, ...] = ()
    reference_ocr_cache: dict[str, tuple[str, ...]] | None = None
    # Only a declared, admitted input_image supplies planning SOURCE. User references
    # remain distinct ordered request material, subject to each receiving role's grant.
    planning_source: PlannerImage | None = field(default=None, repr=False)
    user_references: tuple[UserSuppliedReference, ...] = field(default=(), repr=False)
    # The host's raw upload pixel bound, carried into the verifier's edit comparisons.
    edit_request_max_image_pixels: int | None = None
    media_authority: GenerationMediaAuthority | None = field(default=None, repr=False)
    # R-262: the job-private source-text evidence of a typed ``input_image`` edit (None for
    # every other flow); acceptance fills its baseline from the adopted source's leak read.
    source_text: SourceTextEvidence | None = field(default=None, repr=False)
    # Decision 1066: an edit whose planner reply is unusable may go on without a plan
    # (``_unusable_reply_dispatch``). Safety-bound: absent, today's stop stands.
    unusable_reply_dispatch: bool = False
    # Whether the job must not pay for anything more. It reads the job store, so it also sees a
    # cancellation that is committed but not yet signalled, and it must not run on the event
    # loop. ``None`` outside a job run.
    stopped: Callable[[], bool] | None = None
    # Acceptance alone supplies proof that this job generated its candidates.
    candidates_generated_here: bool = False
    reference_descriptions: tuple[GenerationReferenceRecord, ...] = field(default=(), repr=False)
    # Only planning can ask the generation store to prove the prepared SOURCE.
    planning_source_lookup: Callable[[], Awaitable[LiveGeneratedSource | None]] | None = field(
        default=None, repr=False
    )


@dataclass(frozen=True, slots=True)
class GeneratorLimits:
    """Facts of the selected generator the orchestrator needs before it calls it."""

    identity: Mapping[str, str]
    reference_limit: int
    candidate_max_pixels: int
    reference_max_pixels: int
    # A hosted generator: its calls neither need nor take the local heavy-GPU slot (decision
    # 253); the generator bounds its own concurrency.
    cloud: bool = False
    # Inclusive seed bounds of a self-hosted generator (decision 295 F3 ``new_seed``); None
    # when unknown, which leaves a fresh-seed reseed round unplanned.
    seed_range: tuple[int, int] | None = None
    # The family of a self-hosted generator that takes references (``flux2`` or
    # ``qwen_image``): the orchestrator brings a reference to that family's bound before it is
    # sent (R3-GEN-REF-DOWNSCALE). None: references travel as they are (hosted generator).
    reference_family: str | None = None
    # Provider requests one generator call may make, retries included.
    transport_attempts: int = 1
    # This adapter accepts job uploads and owns the fitting of their exact originals.
    original_reference_uploads: bool = False
    reference_upload_refusal: str | None = None


@dataclass(frozen=True, slots=True)
class _EditReceivingLimits:
    """Image limits for a typed source edit, independent of any generator selection."""

    candidate_max_pixels: int
    reference_limit: int
    reference_max_pixels: int
    request_image_max_pixels: int
    corrected_max_pixels: int


@dataclass(frozen=True, slots=True)
class PlanOutcome:
    """The one planner result of a job: the original trusted-or-not ledger, the keyword set
    (``None`` while retrieval is off) and the planner identity acceptance needs."""

    ledger: RequirementLedger
    keyword_set: GenerationKeywordSet | None
    planner_provider_id: str
    planner_model_id: str
    # Payload-free planner attempt outcomes (``generation_planning.planner_evidence``); empty
    # for a plan restored on resume, whose record already holds them.
    evidence: Mapping[str, Any] | None = None
    # R3-MERGED-VLM: the merged call of this run (None in mode off and for a resumed plan, whose
    # stored bundle and prompt already hold the applied results).
    merged: MergedGenerationPlan | None = None
    # R3-ROUTE-A-W2: the experimental concept picks of this run (None while route A is off and
    # for a resumed plan, whose retrieval is never re-run).
    concept_selection: ConceptSelection | None = None
    # Decisions 531, 532: the segment keywords of a job whose ledger is untrusted (None while the
    # ledger is trusted, the path is off, or for a resumed plan, whose retrieval is never re-run).
    # ``keyword_set`` is then this plan's candidate set, judged inside the retrieval stage.
    untrusted: UntrustedRetrievalPlan | None = None
    # B7b: reader 2's evidence of the request's image numbers (``ImageReadingEvidence`` as JSON;
    # ``None`` while ``language_fields.image_reader`` is off and for a resumed plan, whose record
    # already holds it). A stopped reading never reaches here: ``StageReviewError`` carries it.
    image_reading: Mapping[str, Any] | None = None
    # C11 e3: the second reader already judged ``keyword_set`` inside ``plan`` (its payload-free
    # record; ``None``: retrieval judges as before) and the mixed-span repair evidence.
    keyword_judge_record: Mapping[str, Any] | None = None
    mixed_span_record: Mapping[str, Any] | None = None
    restored_likeness_intent: IntentReading | None = None
    count_receipt: CountReaderReceipt | None = None
    # Decision 1066: why the ledger holds no plan at all, set only for an edit that may still be
    # sent without one (``PLANNER_STOP_UNUSABLE_REPLY``).
    planner_stop: str | None = None

    @property
    def ledger_trusted(self) -> bool:
        """The job's one trust verdict: the pipeline, the retrieval stage and the reference
        verifier all read it, so none of them re-derives it from the ledger alone."""

        return plan_ledger_is_trusted(self.ledger, self.merged)


def plan_ledger_is_trusted(ledger: RequirementLedger, merged: MergedGenerationPlan | None) -> bool:
    """Whether later stages may build on the ledger: complete and trusted, and, under the merged
    call, with complete concept identity (``concepts_unbound`` makes the plan untrusted)."""

    return is_trusted_generation_ledger(ledger) and not (
        merged is not None and merged.concepts_unbound
    )


@dataclass(frozen=True, slots=True)
class PromptOutcome:
    """The prompt the generator receives and whether the references travel with it.

    ``send_references`` False means the stage dropped the roster (budget, index conflict,
    generator limit) and the text-only client is used; the reasons are in ``cap_reasons``.
    ``enhancer_saw`` lists the roster indexes the enhancer role looked at (Q-2).
    """

    generator_prompt: str
    enhanced_prompt: str | None
    send_references: bool
    cap_reasons: tuple[str, ...]
    enhancer_saw: tuple[int, ...]
    lineage: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class PromptTexts:
    """The rewritten prompt text a job sent to its generator (R-267, decision 567).

    Held in service memory only (never in the job record, a digest, a log line or an error):
    for the life of the run and, bounded by ``admission.prompt_text_hold_*``, after its
    terminal state. ``enhanced_prompt`` is None when the enhancer did not run.
    """

    # ``repr=False``: a later log of the object (or of a run holding it) can never show the text.
    generator_prompt: str = field(repr=False)
    enhanced_prompt: str | None = field(repr=False)
    requirements: tuple[tuple[str, str, str, bool], ...] = field(default=(), repr=False)

    @property
    def byte_size(self) -> int:
        # ``surrogatepass``: a model reply may carry a lone surrogate, which must size (3 bytes)
        # and never raise inside the terminal write.
        enhanced = self.enhanced_prompt
        return (
            len(self.generator_prompt.encode("utf-8", "surrogatepass"))
            + (0 if enhanced is None else len(enhanced.encode("utf-8", "surrogatepass")))
            + sum(
                len(identifier.encode("utf-8", "surrogatepass"))
                + len(kind.encode("utf-8", "surrogatepass"))
                + len(content.encode("utf-8", "surrogatepass"))
                + 1  # One byte for the carrier flag.
                for identifier, kind, content, _ in self.requirements
            )
        )


@dataclass(slots=True)
class _HeldTexts:
    texts: PromptTexts = field(repr=False)
    expires_at: float


@dataclass(frozen=True, slots=True)
class GeneratedChunk:
    """The reply of one generator call: bytes, effective seeds, digests and identity.

    ``failure`` set marks a PARTIAL reply: a hosted call stopped after the images it holds,
    which are kept like the finished chunks of a local generator (``1 <= len <= call.n``
    images with strictly increasing seeds inside the call's seed range).
    """

    images: tuple[bytes, ...]
    seeds: tuple[int, ...]
    sha256s: tuple[str, ...]
    identity: Mapping[str, str]
    failure: str | None = None


@dataclass(frozen=True, slots=True)
class CorrectionHandoff:
    """Everything the correction stage may read (GEN-CORRECT): the selected candidate's exact
    bytes and digest, the ORIGINAL prompt, the job's trusted ledger, and the frozen bundle with
    its service reply and member blobs (None while the job froze none). Nothing in it is
    planned or retrieved again; the corrector binds all of it into one correction job.

    ``frozen_bundle_withheld`` names why the frozen service bundle is not reused (a member the
    reference verification did not keep, R3-REF-VERIFY); the handoff then carries no service
    reply and no reference blob, and the correction runs as if the job froze no bundle."""

    job_id: str
    actor_id: str
    original_prompt: str
    candidate_index: int
    candidate_sha256: str
    candidate_bytes: bytes
    media_type: str
    width: int
    height: int
    ledger: RequirementLedger
    bundle: GenerationReferenceBundle | None
    service_bundle_bytes: bytes | None
    reference_blobs: Mapping[str, bytes]
    allow_cloud: bool
    generator_identity: Mapping[str, str]
    # Corfix (RCA corrca): the mandatory rows a listed, trusted verifier attested violated on the
    # selected candidate (ledger ids, never row text). Required, so no caller drops them by
    # omission: the correction acts on each or settles explicitly, and never reads them as met.
    attested_violations: tuple[AttestedViolation, ...]
    frozen_bundle_withheld: str | None = None
    # E1c (decision 497): the user's references of an edit-flow job, class ``user_supplied``,
    # bound to the whole job. The corrector sends them to the editor before any other reference.
    user_references: tuple[UserSuppliedReference, ...] = ()
    edit_reference_plan: EditReferencePlan | None = None
    text_plan_sha256: str | None = None
    count_receipt: CountReaderReceipt | None = None
    # Decision 930: the attested wrong counts of the selected candidate when the count repair
    # fired (empty for a generic correction); the corrector caps its rounds and binds them.
    count_repair: tuple[CountRepairFact, ...] = ()
    edit_instruction: bool = False
    user_reference_cloud_sha256s: tuple[str, ...] = ()
    # Decision 1052: the user's own scope of the edit, or None when the request named none (the
    # profile never fills it in).
    edit_scope: str | None = None
    user_mask: tuple[RequestMask, bytes] | None = None
    # Decision 1066: ``PlanOutcome.planner_stop``; the ledger then holds no plan and no edit job.
    planner_stop: str | None = None
    # True only for a candidate that a generator of this job made. Safety-bound: absent, the
    # source is an upload, a reference or unknown, and no generated-source consent covers it.
    source_generated: bool = False
    # The stored generation job that made exactly these bytes; None for an uploaded, retrieved or
    # resized picture.
    generated_source: GeneratedPicture | None = None
    # Decision 1211: the user's restore choice, or None when the request made none.
    keep_unchanged: bool | None = None

    def __post_init__(self) -> None:
        if type(self.source_generated) is not bool:
            raise TypeError("handoff source origin is invalid")
        facts = self.attested_violations
        if type(facts) is not tuple or not all(
            isinstance(item, AttestedViolation) for item in facts
        ):
            raise TypeError("handoff attested violations are invalid")
        if len({item.requirement_id for item in facts}) != len(facts):
            raise ValueError("handoff attested violations name a row twice")

    @property
    def frozen_service_ids(self) -> tuple[str | None, str | None]:
        """The service bundle ids a correction must echo: none while no bundle is reused."""

        bundle = self.bundle
        if bundle is None or self.frozen_bundle_withheld is not None:
            return None, None
        return bundle.service_bundle_id, bundle.service_bundle_sha256


@dataclass(frozen=True, slots=True)
class CorrectionOutcome:
    """What a corrector reports about its correction job. The echoed digests are checked
    against the handoff before anything is recorded as bound (a mismatch is never trusted)."""

    correction_job_id: str
    state: str
    reason_code: str | None
    source_sha256: str
    ledger_sha256: str
    bundle_id: str | None
    bundle_sha256: str | None
    result_sha256: str | None
    cap_reasons: tuple[str, ...]
    passed: bool
    # Why a ``completed`` correction job is not a proven pass (a precise cause), if known.
    unverified_reason: str | None = None
    # Decision 321(3): the labelled verified part of a job that could not meet every
    # requirement, present only when permitted and requested; it is never a pass.
    partial_result: Mapping[str, Any] | None = None
    # Decision 384(3): the image the correction job's own store delivers (digest and the label
    # record it wrote for exactly those bytes), when it delivers one that can be served.
    delivered_sha256: str | None = None
    delivered_label: Mapping[str, Any] | None = None
    # E1c (decision 497): why the editor was not sent the job's user references (generation flow
    # only; the edit flow refuses instead). ``None``: sent, or the job has none.
    user_references_not_sent: str | None = None
    # R-238: the duty-carrying references the correction job's delivered image sent to the
    # editor (deduplicated per rights version), and whether its stored report was unreadable.
    licence: tuple[Mapping[str, Any], ...] = ()
    licence_unreadable: bool = False
    frozen_reused_under_unproven_negation: bool = False
    reference_payload: Mapping[str, object] | None = None
    text_scope: ReviewedTextScope | None = None
    media_inputs: CorrectionMediaInputs | None = field(default=None, repr=False)
    # The fixed reason codes of the correction job's last stored candidate (the store bounds
    # them), recorded on a ``not_corrected`` generation job (a failed correction, or a
    # completed one that proved nothing) so it can be diagnosed from the job record.
    candidate_reason_codes: tuple[str, ...] = ()
    # The correction job's stored record proves that it ended before its reference stage, so
    # the absent bundle ids mean "none stored yet". Absent: unproven, a binding mismatch.
    bundle_not_reached: bool = False
    # Decision 1211: what the restore step did to the delivered picture (the correction job's
    # details view of it), or None when its stored evidence names none.
    keep_unchanged: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class PlanlessEditOptions:
    """The profile's choices for an ``input_image`` edit sent without a plan (1052, 1066).

    Each is the ``correction.planning_dispatch`` key of the same meaning. Safety-bound: absent
    means none is on; production wiring always passes the profile values.
    """

    from_generation: bool = False
    implied_whole_image_scope: bool = False
    deliver_edit: bool = False
    after_unusable_reply: bool = False
    carry_unsent_inputs: bool = False

    def __post_init__(self) -> None:
        values = (
            self.from_generation,
            self.implied_whole_image_scope,
            self.deliver_edit,
            self.after_unusable_reply,
            self.carry_unsent_inputs,
        )
        if any(type(value) is not bool for value in values):
            raise TypeError("plan-less edit options must be boolean")


class GenerationCorrector(Protocol):
    """The correction side as the orchestrator sees it (wired in ``generation_entry``)."""

    async def correct(self, handoff: CorrectionHandoff) -> CorrectionOutcome:
        """Submit and await one correction job; on cancellation cancel that job, then raise."""
        ...

    async def release(self, job_id: str) -> None:
        """Release everything the correction of this generation job holds; always called."""
        ...

    def job_id_for(self, job_id: str) -> str:
        """The id of the correction job that belongs to this generation job (the link)."""
        ...

    async def abandon(self, job_id: str) -> None:
        """Stop the correction job of a generation job that a restart already ended, if it
        still exists and runs (idempotent; never raises for a missing or finished job)."""
        ...

    async def result_bytes(self, correction_job: str, sha256: str) -> tuple[bytes, str]:
        """Bytes (re-hashed by the store) and media type of the corrected image that
        ``correction_job`` stored under ``sha256``; raises when no such artifact exists."""
        ...

    async def aclose(self) -> None:
        """Cancel every correction job this corrector started and wait until none runs."""
        ...


class GenerationStages(Protocol):
    async def validate_prompt_reading(
        self,
        context: StageContext,
        plan: PlanOutcome,
        prompt: PromptOutcome,
        references: tuple[GenerationReferenceRecord, ...],
    ) -> bool:
        """Deterministic receipt validation under the stage's configured reader policy."""
        ...

    """The model-facing steps of a job. Production wiring: ``generation_pipeline_runtime``."""

    def limits(self, generator_id: str) -> GeneratorLimits: ...

    async def remaining_cloud_calls(self, generator_id: str) -> int | None:
        """Advisory admission read of a hosted generator's remaining total call budget
        (``None``: unknown). Called only for a hosted generator; never authoritative."""
        ...

    def plan_calls(
        self, generator_id: str, n: int, seed: int | None
    ) -> tuple[GenerationCall, ...]: ...

    async def plan(self, context: StageContext) -> PlanOutcome: ...

    def planner_overrun_admits_original(self, job_id: str) -> bool:
        """Decision 1050 A3: whether a planning-stage overrun may admit one original-prompt
        dispatch: only when it interrupted the job's own planner call on the standalone route
        of a local planner. Called only while the profile's
        ``dispatch_original_on_planner_unavailable`` switch is on."""
        ...

    def judge_untrusted(self, context: StageContext, plan: PlanOutcome) -> PlanOutcome:
        """The plan with the mentions of its untrusted ledger judged (blocking). Called only for
        a plan whose ``untrusted.judge_first`` is set."""
        ...

    async def select_concepts(self, context: StageContext, plan: PlanOutcome) -> ConceptSelection:
        """R3-ROUTE-A-W2: the experimental concept picks of the requested keywords. Called only
        when the profile carries ``retrieval.concept_selection``; never raises for a route-A
        failure (a keyword without a pick keeps the cosine path) and leaves its own record."""
        ...

    def concept_selection_record(self, job_id: str) -> Mapping[str, Any] | None:
        """The job's route-A evidence so far (``record["concept_selection"]``), or ``None``."""
        ...

    def denied_texts(self, context: StageContext, plan: PlanOutcome) -> tuple[str, ...] | None:
        """Texts of the requirements the ORIGINAL prompt denies (its NEGATIVE requirements and
        their scope), or ``None`` when that negative scope cannot be proven."""
        ...

    def canvas_cloud_withhold_reason(
        self, context: StageContext, record: GenerationReferenceRecord
    ) -> str | None:
        """Why a retrieved asset may not be a ``reference_as_canvas`` edit source of a job that
        may use the cloud (decision 352), or ``None`` when its frozen grant allows it: the same
        decision a retrieved reference needs before it leaves for a cloud destination."""
        ...

    def retrieve(
        self,
        context: StageContext,
        plan: PlanOutcome,
        *,
        now: datetime,
        horizon: datetime,
        generator_max_reference_images: int,
    ) -> GenerationRetrievalOutcome:
        """Blocking retrieval; the legacy cap parameter names the job's actual receiver."""
        ...

    def verify_references(
        self,
        context: StageContext,
        plan: PlanOutcome,
        bundle: GenerationReferenceBundle,
        images: Mapping[str, bytes],
        reserve: Sequence[GenerationRefillCandidate] = (),
    ) -> ReferenceVerificationResult:
        """R3-REF-VERIFY: the VLM check of the retrieved references against the original
        request. Blocking; the orchestrator runs it in a thread under the heavy slot.
        ``reserve`` holds the approved refill candidates (decision 477)."""
        ...

    def confirm_model_memory(
        self,
        context: StageContext,
        plan: PlanOutcome,
        *,
        items: Sequence[ModelMemoryItem],
        candidates: Sequence[ModelMemoryCandidate],
        stored: Mapping[str, Any] | None,
    ) -> dict[str, Any] | None:
        """T-E2f (decision 514): the waiver record of the unreferenced IDENTITY ``items`` on
        every candidate, or ``None`` when no confirmer is composed (or a ``stored`` record of a
        resumed job no longer re-verifies). Called only when the profile has the pass ``on``.
        Blocking; the orchestrator runs it in a thread under the heavy slot."""
        ...

    async def prepare_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
    ) -> PromptOutcome: ...

    async def fallback_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
    ) -> PromptOutcome:
        """The enhancement-off prompt (original text, code-owned roster, same budget check and
        reference sending) for a job whose enhancement overran; it must not call the enhancer
        and must cap the job with ``enhancement_timeout``."""
        ...

    async def untrusted_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
    ) -> PromptOutcome:
        """Decision 531: the prompt of a job whose ledger is untrusted and that retrieved
        references: the original text with the code-owned roster and the same budget check and
        reference sending as the enhancement-off path. It must not call the enhancer and must
        add no enhancement cap (none ran); the job's ``ledger_untrusted`` cap stands."""
        ...

    async def generate_call(
        self,
        context: StageContext,
        call: GenerationCall,
        prompt: str,
        references: Sequence[bytes],
    ) -> GeneratedChunk: ...

    async def accept(
        self,
        context: StageContext,
        plan: PlanOutcome,
        *,
        candidates: tuple[GenerationCandidate, ...],
        references: tuple[GenerationReferenceItem, ...],
        cap_reasons: tuple[str, ...],
    ) -> GenerationAcceptanceResult: ...

    def verifier_record(self, job_id: str) -> Mapping[str, Any] | None:
        """The job's verifier identity and call counts so far, or ``None`` before any accept.

        Written to ``record["verifier"]`` (R3-GEN-VERIFIER-SELECT) so a reader can tell which
        verifier judged the job and how many calls it made without the run's arm file.
        """
        ...

    async def release(self, job_id: str) -> None:
        """Release everything the job's stages hold (leases, clients); always called."""
        ...

    async def resume_job(self, job_id: str) -> None:
        """A restart resumes this job (decision 246 b), called once after its bindings
        re-verified and before any stage runs: the Claude calls the dead process had in
        flight stop counting against the job's per-job cap (the rolling-day share still
        counts them). Evidence a hosted generator charged is never touched here."""
        ...

    async def aclose(self) -> None: ...


# --- the terminal decision --------------------------------------------------------------


class _VerdictClaims(Protocol):
    """The fields of a verdict the pass decision reads: a live :class:`CandidateVerdict` or the
    :class:`_RestoredVerdict` of a re-checked stored record."""

    @property
    def job_id(self) -> str: ...

    @property
    def candidate_sha256(self) -> str: ...

    @property
    def ledger_sha256(self) -> str: ...

    @property
    def original_prompt_sha256(self) -> str: ...

    @property
    def references_sha256(self) -> str: ...

    @property
    def cap_reasons(self) -> tuple[str, ...]: ...

    @property
    def status(self) -> FinalResultStatus: ...


@dataclass(frozen=True, slots=True)
class _RestoredVerdict:
    """The claims of a stored verdict after its record re-hashed identically (decision 247).

    Built only by :meth:`GenerationPipelineService._recheck_restored`. Unlike a live verdict
    it proves integrity (the bytes and bindings are the ones written before the restart),
    not origin: the user accepted that trade for a restored wait.
    """

    job_id: str
    candidate_index: int
    candidate_sha256: str
    ledger_sha256: str
    original_prompt_sha256: str
    references_sha256: str
    cap_reasons: tuple[str, ...]
    status: FinalResultStatus
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Facts:
    """Everything the single pass decision reads; all of it is checked, none is trusted."""

    job_id: str
    job_caps: frozenset[str]
    stage_failure: str | None
    verdict: _VerdictClaims | None
    selection_status: str | None
    stored_sha256: str | None
    ledger_sha256: str
    original_prompt_sha256: str
    references_sha256: str
    # GEN-CORRECT: the bundle the generation job froze and the claim of a verified correction
    # pass; both stay empty while correction is off or did not pass.
    bundle_id: str | None = None
    bundle_sha256: str | None = None
    correction: _CorrectionClaim | None = None
    # T-E2f: the job's ``identity_unreferenced`` cap was lifted by a model-memory pass (the
    # re-checked record covers the selected candidate). It never makes a correction a pass.
    model_memory_waiver: bool = False
    # The adopted SOURCE is only the input to a reference-guided edit.
    requires_reference_edit: bool = False
    requires_mask_edit: bool = False


@dataclass(frozen=True, slots=True)
class _CorrectionClaim:
    """A correction job's claim to be a full automatic pass; built only by
    :meth:`GenerationPipelineService._correction_claim` from an outcome whose echoed digests
    matched the handoff, and re-checked field by field by :func:`_terminal_for_verdict`."""

    correction_job_id: str
    source_sha256: str
    ledger_sha256: str
    bundle_id: str | None
    bundle_sha256: str | None
    result_sha256: str
    cap_reasons: tuple[str, ...]
    passed: bool
    # The digest the correction store itself bound to its delivered image, when it named one.
    offered_sha256: str | None = None
    text_scope: ReviewedTextScope | None = None


@dataclass(frozen=True, slots=True)
class _Decision:
    state: GenerationJobState
    reason: str
    passed: bool = False
    # ``generation`` or ``correction`` when passed: the image the job delivers.
    deliverable: str | None = None
    # The generation verdict's own pass (kept truthful beside a corrected pass).
    generation_passed: bool = False


def _restrict_text_status(existing: FinalResultStatus, outcome: TextOutcome) -> FinalResultStatus:
    if existing is not FinalResultStatus.PASSED_AUTOMATED_CHECKS or outcome is TextOutcome.PASSED:
        return existing
    if outcome is TextOutcome.FAILED:
        return FinalResultStatus.NOT_COMPLETED
    return FinalResultStatus.NEEDS_REVIEW


def _verdict_gate(facts: _Facts) -> _Decision | None:
    """The generation verdict's non-pass decision, or ``None`` when it is a full pass.

    Order: a recorded stage failure and every binding mismatch end ``failed`` before the
    verdict's own tier is read; a verdict tier maps to its non-pass state.
    """

    verdict = facts.verdict
    if facts.stage_failure is not None:
        return _Decision(GenerationJobState.FAILED, facts.stage_failure)
    if verdict is None or facts.selection_status not in {"automatic", "manual", "deadline_default"}:
        return _Decision(GenerationJobState.FAILED, "selection_missing")
    if verdict.job_id != facts.job_id:
        return _Decision(GenerationJobState.FAILED, "verdict_binding_mismatch")
    if (
        verdict.ledger_sha256 != facts.ledger_sha256
        or verdict.original_prompt_sha256 != facts.original_prompt_sha256
        or verdict.references_sha256 != facts.references_sha256
        or facts.stored_sha256 is None
        or verdict.candidate_sha256 != facts.stored_sha256
    ):
        return _Decision(GenerationJobState.FAILED, "verdict_binding_mismatch")
    if frozenset(verdict.cap_reasons) != facts.job_caps:
        return _Decision(GenerationJobState.FAILED, "verdict_cap_mismatch")
    if verdict.status is FinalResultStatus.NOT_COMPLETED:
        return _Decision(GenerationJobState.NOT_COMPLETED, "candidate_not_completed")
    if verdict.status is FinalResultStatus.NEEDS_REVIEW:
        return _Decision(GenerationJobState.NEEDS_REVIEW, "candidate_needs_review")
    if verdict.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS:
        return _Decision(GenerationJobState.COMPLETED_UNVERIFIED, "candidate_unverified")
    if facts.job_caps:
        # A pass that carries a cap is inconsistent evidence, never a pass.
        return _Decision(GenerationJobState.FAILED, "verdict_cap_mismatch")
    if facts.requires_reference_edit:
        return _Decision(GenerationJobState.COMPLETED_UNVERIFIED, INPUT_REFERENCE_EDIT_UNVERIFIED)
    if facts.requires_mask_edit:
        return _Decision(GenerationJobState.COMPLETED_UNVERIFIED, INPUT_MASK_EDIT_UNVERIFIED)
    return None


def _bundle_not_reached(handoff: CorrectionHandoff, outcome: CorrectionOutcome) -> bool:
    """Whether absent bundle ids mean that the correction ended before its reference stage.

    An allowlist: source and ledger match, both bundle ids are absent, the corrector proved the
    stop from the stored record, and the outcome names no pass, image, candidate, cap or
    reference use. Anything else stays a binding mismatch."""

    return (
        outcome.bundle_not_reached is True
        and outcome.source_sha256 == handoff.candidate_sha256
        and outcome.ledger_sha256 == handoff.ledger.sha256
        and outcome.bundle_id is None
        and outcome.bundle_sha256 is None
        and outcome.state in _STOPPED_CORRECTION_STATES
        and outcome.passed is False
        and outcome.result_sha256 is None
        and outcome.partial_result is None
        and outcome.delivered_sha256 is None
        and outcome.delivered_label is None
        and outcome.media_inputs is None
        and outcome.reference_payload is None
        and outcome.text_scope is None
        and not outcome.cap_reasons
        and not outcome.candidate_reason_codes
        and not outcome.licence
        and not outcome.licence_unreadable
    )


def _correction_pass_is_bound(facts: _Facts) -> bool:
    """True only for a correction that is a full automatic pass of THIS job's candidate:
    the same selected bytes, the original trusted ledger and the frozen bundle, a delivered
    image digest, and no cap or unverifiable reason (an allowlist: every field must match).
    A job that carries any cap is never a pass (decisions 286a, 344, 355): the correction
    verified only its own image against this ledger and frozen bundle, so it cannot lift a
    gap the job recorded (an incomplete batch, an unavailable retrieval or reference
    verification, an unreferenced identity, an enhancement or timeout cap). The job then ends
    in the generation verdict's own non-pass state and the correction image competes by
    label. The delivered image is a different image from the generation candidate, and the
    correction store's own digest, when it named one, equals it."""

    claim = facts.correction
    return (
        claim is not None
        and not facts.job_caps
        # The correction verified only its own image; it cannot take over a pass whose last
        # gap was closed by the model-memory pass on the generation candidate (T-E2f).
        and not facts.model_memory_waiver
        and claim.passed
        and claim.result_sha256 != facts.stored_sha256
        and claim.offered_sha256 in {None, claim.result_sha256}
        and facts.stored_sha256 is not None
        and claim.source_sha256 == facts.stored_sha256
        and claim.ledger_sha256 == facts.ledger_sha256
        and claim.bundle_id == facts.bundle_id
        and claim.bundle_sha256 == facts.bundle_sha256
        and re.fullmatch(r"[0-9a-f]{64}", claim.result_sha256) is not None
        and not claim.cap_reasons
    )


def _terminal_for_verdict(facts: _Facts) -> _Decision:
    """The ONLY place that can name ``completed`` (pre-mortem invariant, single writer).

    ``completed`` needs a full pass of at least one of the two verdicts: the generation
    verdict through every proof of :func:`_verdict_gate`, or a correction claim that is bound
    to the same candidate, ledger and bundle (:func:`_correction_pass_is_bound`). A job that
    failed its own checks (``failed``) is never rescued by a correction. The deliverable is
    the corrected image when the correction passed, else the generation candidate.
    """

    gate = _verdict_gate(facts)
    generation_passed = gate is None
    if (gate is None or gate.state is not GenerationJobState.FAILED) and _correction_pass_is_bound(
        facts
    ):
        return _Decision(
            GenerationJobState.COMPLETED,
            "all_automated_checks_passed" if generation_passed else "corrected_checks_passed",
            passed=True,
            deliverable="correction",
            generation_passed=generation_passed,
        )
    if gate is not None:
        return gate
    return _Decision(
        GenerationJobState.COMPLETED,
        "all_automated_checks_passed",
        passed=True,
        deliverable="generation",
        generation_passed=True,
    )


def _incident_terminal(
    *,
    cancelled: bool,
    deadline: bool,
    shutdown: bool,
    failure: str | None,
    candidates: int,
    unverified: str | None = None,
    review: str | None = None,
) -> tuple[GenerationJobState, str]:
    """Terminal state of a run that ended without a verdict (never ``completed``)."""

    if cancelled:
        return GenerationJobState.CANCELLED, "cancelled_by_caller"
    if shutdown:
        return GenerationJobState.FAILED, "interrupted"
    if review is not None and failure is None:
        # A stage stopped the job for a person before any candidate (``StageReviewError``).
        return GenerationJobState.NEEDS_REVIEW, review
    if failure is not None:
        return GenerationJobState.FAILED, failure
    if unverified is not None:
        # Candidates exist but no verdict does: an unverifiable result, never a pass.
        if candidates > 0:
            return GenerationJobState.COMPLETED_UNVERIFIED, unverified
        return GenerationJobState.FAILED, unverified
    if deadline:
        if candidates > 0:
            return GenerationJobState.COMPLETED_UNVERIFIED, CAP_DEADLINE
        return GenerationJobState.TIMED_OUT, CAP_DEADLINE
    return GenerationJobState.FAILED, "internal_error"


# --- the deliverable and its label (decisions 375, 382, 384) -------------------------------

_LABEL_STATES: Final[Mapping[GenerationJobState, GenerationLabelState]] = {
    GenerationJobState.COMPLETED: "completed",
    GenerationJobState.COMPLETED_UNVERIFIED: "completed_unverified",
    GenerationJobState.NEEDS_REVIEW: "needs_review",
    GenerationJobState.NOT_COMPLETED: "not_completed",
    GenerationJobState.AWAITING_SELECTION: "awaiting_selection",
    # Q2 (decision 378): a failed job delivers a candidate only when the store still holds it
    # intact; without one it ends imageless (the caller of ``_choose_deliverable`` decides).
    GenerationJobState.FAILED: "failed",
}


@dataclass(frozen=True, slots=True)
class _CorrectionImage:
    """The image a correction job offers, as that job's own store bound it (digest and label).

    Offered only by a correction whose echoed digests matched the handoff. Its label is the
    correction store's, never the generation verdict's: the generation verdict verified other
    bytes and gives them no credit."""

    sha256: str
    label: DeliverableLabel
    correction_job_id: str


@dataclass(frozen=True, slots=True)
class _Delivery:
    """The one image a job delivers: its role, digest and label, beside both candidates'
    digests (decision 384(3): the generation candidate and the correction result)."""

    kind: str
    candidate_index: int
    sha256: str
    label: DeliverableLabel
    generation_sha256: str
    correction_sha256: str | None = None
    correction_job_id: str | None = None
    # ``tie_generation_wins`` when the correction reached the same label (never in a label).
    selection_reason: str | None = None

    def document(self, state: GenerationJobState) -> dict[str, Any]:
        """The record stored with the terminal (or waiting) state it was decided for."""

        document: dict[str, Any] = {
            "kind": self.kind,
            "state": state.value,
            "candidate_index": self.candidate_index,
            "sha256": self.sha256,
            **self.label.record(),
            "generation_candidate_sha256": self.generation_sha256,
            "correction_result_sha256": self.correction_sha256,
        }
        if self.kind == "correction":
            document["source_sha256"] = self.generation_sha256
            document["correction_job_id"] = self.correction_job_id
        if self.selection_reason is not None:
            document["selection_reason"] = self.selection_reason
        return document


def _unmet_ids(
    verdict: CandidateVerdict | _RestoredVerdict, served_sha256: str
) -> tuple[tuple[str, ...], bool]:
    """The violated requirement and identity ids a verdict measured on exactly the served
    bytes, and whether that list is available.

    A verdict that is not ``not_completed`` needs no list. Otherwise the ids are read only
    from evidence whose provenance digest equals the served digest; a restored verdict has no
    per-row evidence, and an id that does not fit the wire grammar makes the whole list
    unavailable (never partly trusted).
    """

    if verdict.status is not FinalResultStatus.NOT_COMPLETED:
        return (), True
    if not isinstance(verdict, CandidateVerdict) or verdict.candidate_sha256 != served_sha256:
        return (), False
    ids: list[str] = []
    report = verdict.verification
    if report is not None:
        if report.provenance.candidate_sha256 != served_sha256:
            return (), False
        ids.extend(
            item.requirement_id
            for item in report.payload.checks
            if item.status is RequirementStatus.VIOLATED
        )
    identity = verdict.identity
    if identity is not None:
        if identity.candidate_sha256 != served_sha256:
            return (), False
        ids.extend(
            f"identity:{item.keyword_id}" for item in identity.items if item.verdict == "mismatch"
        )
    if not all(REQUIREMENT_ID.fullmatch(item) for item in ids):
        return (), False
    return tuple(ids), True


def _generation_own_label(
    label_state: GenerationLabelState,
    decision: _Decision,
    *,
    verdict: CandidateVerdict | _RestoredVerdict,
    candidate_sha256: str,
    caps: Sequence[str],
    extra_reasons: Sequence[str] = (),
) -> DeliverableLabel:
    """Build the generation candidate's own deliverable label via the single label writer."""

    unmet, unmet_available = _unmet_ids(verdict, candidate_sha256)
    return generation_label_for(
        label_state,
        gate_passed=decision.passed and decision.generation_passed,
        defect_reasons=(
            ()
            if decision.passed
            else (*(item for item in verdict.reason_codes if item != PASS_REASON), *extra_reasons)
        ),
        cap_reasons=tuple(caps),
        violated_requirement_ids=unmet,
        unmet_list_available=unmet_available,
    )


def _offered_preferred(
    own: DeliverableLabel, offered: DeliverableLabel, *, unplanned_edit: bool
) -> bool:
    """Whether the offered correction image is delivered instead of the generation candidate.

    The better label wins and a tie keeps the generation candidate. With ``unplanned_edit``
    (decision 1052: an ``input_image`` job of a profile with ``deliver_unplanned_edit``) that
    candidate is the user's unedited source, so an edit whose own record carries a path B token
    wins the tie. The label stays as recorded: such an edit is never a pass.
    """

    return prefer_second(own, offered) or (
        unplanned_edit
        and label_rank(offered) == label_rank(own)
        and any(code in UNPLANNED_DISPATCH_TOKENS for code in offered.reason_codes)
    )


def _choose_deliverable(
    decision: _Decision,
    *,
    verdict: CandidateVerdict | _RestoredVerdict | None,
    candidate_index: int | None,
    candidate_sha256: str | None,
    caps: Sequence[str],
    claim: _CorrectionClaim | None = None,
    offered: _CorrectionImage | None = None,
    extra_reasons: Sequence[str] = (),
    unplanned_edit: bool = False,
) -> _Delivery | None:
    """The image a decided job delivers, or ``None`` when it ends without one.

    Decision 384(3): generate-then-correct delivers the better label (``passed`` >
    ``unverified`` > ``not_met``) and the generation candidate wins ties, also when both
    passed; a tie is recorded as ``tie_generation_wins``. ``unplanned_edit`` changes one tie only
    (:func:`_offered_preferred`). Each side's label comes from its
    own record: the generation candidate's from :func:`generation_label_for`, the
    correction's from a bound correction pass or from the correction store's own record with
    a claimed ``passed`` demoted. Both digests are recorded either way. A correction that
    returns the generation candidate's bytes is no other image and never wins.

    A ``failed`` job (Q2) ended without a usable verdict: its candidate, which the caller has
    re-verified against the store, is delivered as ``unverified`` with the failure reason and
    never as a correction image, an unmet list or a pass.
    """

    label_state = _LABEL_STATES.get(decision.state)
    if label_state is None or candidate_index is None or candidate_sha256 is None:
        return None
    if label_state == "failed":
        failed = generation_label_for(
            "failed",
            gate_passed=False,
            defect_reasons=(decision.reason,),
            cap_reasons=tuple(caps),
        )
        return _Delivery("generation", candidate_index, candidate_sha256, failed, candidate_sha256)
    if verdict is None:
        return None
    own = _generation_own_label(
        label_state,
        decision,
        verdict=verdict,
        candidate_sha256=candidate_sha256,
        caps=caps,
        extra_reasons=extra_reasons,
    )
    other: _CorrectionImage | None = None
    if decision.passed and decision.deliverable == "correction" and claim is not None:
        other = _CorrectionImage(
            claim.result_sha256,
            # The gate refuses a capped job; the caps are passed on anyway, so a cap that
            # reached this call can only ever make the label unverified, never a pass.
            generation_label_for(
                label_state,
                gate_passed=decision.passed,
                cap_reasons=(*caps, *claim.cap_reasons),
            ),
            claim.correction_job_id,
        )
    # A wait is a view, not a conclusion: no other image replaces what the reviewer is shown.
    elif (
        offered is not None
        and label_state != "awaiting_selection"
        and offered.sha256 != candidate_sha256
    ):
        other = replace(offered, label=demote_unbound(offered.label, ()))
    recorded = other or offered
    correction_sha256 = None if recorded is None else recorded.sha256
    correction_job_id = None if recorded is None else recorded.correction_job_id
    if other is not None and _offered_preferred(own, other.label, unplanned_edit=unplanned_edit):
        return _Delivery(
            "correction",
            candidate_index,
            other.sha256,
            other.label,
            candidate_sha256,
            correction_sha256,
            correction_job_id,
        )
    tie = other is not None and label_rank(other.label) == label_rank(own)
    return _Delivery(
        "generation",
        candidate_index,
        candidate_sha256,
        own,
        candidate_sha256,
        correction_sha256,
        correction_job_id,
        SELECTION_TIE_GENERATION_WINS if tie else None,
    )


def _correction_image(correction: Mapping[str, Any] | None) -> _CorrectionImage | None:
    """The image the stored correction part offers, or ``None`` when it offers none or the
    offer is malformed (a record that cannot be read is never trusted)."""

    if correction is None:
        return None
    offer, job_id = correction.get("delivered"), correction.get("correction_job_id")
    if not isinstance(offer, Mapping) or not isinstance(job_id, str):
        return None
    digest = offer.get("sha256")
    if not isinstance(digest, str) or _DIGEST.fullmatch(digest) is None:
        return None
    try:
        label = DeliverableLabel.from_record(offer)
    except ValueError:
        return None
    return _CorrectionImage(digest, label, job_id)


def deliverable_record(job: GenerationJob) -> dict[str, Any] | None:
    """The job's deliverable record, only if it was written for the job's current state.

    A record of an earlier state (the ``awaiting_review`` view of a wait that has since been
    concluded) is never shown or served for the state the job is in now."""

    value = job.record.get("deliverable")
    if not isinstance(value, Mapping) or value.get("state") != job.state.value:
        return None
    return dict(value)


@dataclass(frozen=True, slots=True)
class GenerationDeliverableImage:
    """The served bytes of a job's deliverable with the label the record names for them."""

    data: bytes
    media_type: str
    sha256: str
    label: DeliverableLabel


# --- evidence helpers -------------------------------------------------------------------


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# Protocol-bound job-record keys of the opt-in prompt texts (b1fix A4): the text key beside each
# digest key (the omission label ``PROMPT_TEXT_TOO_LARGE`` lives in ``config``).
PROMPT_TEXT_KEYS: Final = (
    ("generator_prompt_text", "generator_prompt_sha256"),
    ("enhanced_prompt_text", "enhanced_prompt_sha256"),
)


def prompt_text_record(
    generator_prompt: str,
    enhanced_prompt: str | None,
    settings: GenerationPromptTextRecordSettings,
) -> dict[str, Any]:
    """The prompt texts the job record keeps next to their digests (empty when off).

    A text whose UTF-8 size exceeds ``settings.max_bytes`` is never cut: the record names it
    under ``prompt_text_omitted`` instead. An absent enhanced prompt stores nothing.
    """

    if not settings.enabled:
        return {}
    record: dict[str, Any] = {}
    omitted: list[str] = []
    for (key, _digest_key), text in zip(
        PROMPT_TEXT_KEYS, (generator_prompt, enhanced_prompt), strict=True
    ):
        if text is None:
            continue
        if len(text.encode("utf-8", "surrogatepass")) > settings.max_bytes:
            omitted.append(key)
        else:
            record[key] = text
    if omitted:
        record["prompt_text_omitted"] = dict.fromkeys(omitted, PROMPT_TEXT_TOO_LARGE)
    return record


def recorded_prompt_texts(block: Mapping[str, Any]) -> dict[str, str]:
    """The stored prompt texts of a job record ``prompt`` block, each re-checked against its
    digest; a text that is not a string or does not hash to its digest is refused."""

    texts: dict[str, str] = {}
    for key, digest_key in PROMPT_TEXT_KEYS:
        if key not in block:
            continue
        text = block[key]
        if not isinstance(text, str) or block.get(digest_key) != _sha256_text(text):
            raise GenerationPipelineError("prompt_text_digest_mismatch")
        texts[key] = text
    return texts


def _not_requested_of(bundle: GenerationReferenceBundle) -> list[dict[str, str]]:
    """Why an entity of the prompt got no retrieval request, from the frozen bundle (dec. 538).

    Payload-free: the source, the ledger requirement id and a closed reason, either the
    exclusion reason or the status of a keyword that was listed but not requested. It never
    allows a job without references; the refs-0 gate reads it only as diagnostic detail."""

    rows = [
        {
            "source": item.source,
            "ledger_requirement_id": item.ledger_requirement_id,
            "reason": item.reason,
        }
        for item in bundle.excluded
    ]
    rows.extend(
        {
            "source": item.source,
            "ledger_requirement_id": item.ledger_requirement_id,
            "reason": item.status,
        }
        for item in bundle.keywords
        if item.status != "request"
    )
    return rows


def _retrieved_untrusted(run: _Run, plan: PlanOutcome) -> bool:
    """Whether the references of this job were retrieved on the untrusted-ledger path.

    A fresh job carries the plan; a resumed job's restored plan has no keyword set, so the
    stored retrieval record decides (decision 531): the prompt stage then rebuilds the same
    roster instead of dropping references that were already retrieved and verified."""

    if plan.untrusted is not None:
        return True
    retrieval = run.record.get("retrieval")
    untrusted = retrieval.get("untrusted") if isinstance(retrieval, Mapping) else None
    return isinstance(untrusted, Mapping) and untrusted.get("ledger_mode") == LEDGER_MODE


def licence_duties(
    records: Sequence[GenerationReferenceRecord],
    *,
    sent: bool,
    enhancer_saw: Sequence[int],
) -> list[dict[str, Any]]:
    """The licence and attribution duties of the references that shaped the result (R-238).

    Only a reference that carries an attribution or ShareAlike duty is listed (CC0, a
    ``rights-class:*`` declaration and a user-supplied image add nothing). One that went to
    the generator carries its frozen duty (``use: generator``); one only the enhancer looked
    at is recorded too (Q-2, decision 512: over-recording is the safe legal error) as
    ``use: enhancer_only``. A dropped reference nobody looked at adds nothing. The values come
    from the frozen bundle, never from a later registry lookup, and are bound to the policy id,
    version and payload digest of that moment. One entry per rights version.
    """

    saw = set(enhancer_saw)
    duties: list[dict[str, Any]] = []
    for record in records:
        use: LicenceUse
        if sent:
            use = "generator"
        elif record.roster_index in saw:
            use = "enhancer_only"
        else:
            continue
        entry = licence_entry(
            reference_asset_id=record.reference_asset_id,
            use=use,
            license_id=record.license_id,
            rights_holder=record.rights_holder,
            attribution_duties=record.attribution_duties,
            rights_policy_id=record.rights_policy_id,
            rights_version_id=record.rights_version_id,
            rights_payload_sha256=record.rights_payload_sha256,
            roster_index=record.roster_index,
        )
        if entry is not None:
            duties.append(entry)
    return merge_licence(duties)


def reference_items(
    bundle: GenerationReferenceBundle,
    images: Mapping[str, bytes],
    ledger: RequirementLedger,
    *,
    max_image_pixels: int,
    user_reference_digests: frozenset[str] = frozenset(),
) -> tuple[tuple[GenerationReferenceItem, ...], bool]:
    """The references the generator received, as acceptance items, in send order.

    A reference is bound to the ORIGINAL-ledger requirements of its keywords; one that
    only a caller-enhanced keyword asked for has none and cannot be verified (cap
    ``reference_not_assignable``). The second value is True when any reference was left out
    for that reason. Never reads a blob that is not in ``images``.
    """

    known = {item.id for item in ledger.requirements} - ledger.negative_carrier_ids()
    keyword_by_id = {item.keyword_id: item for item in bundle.keywords}
    items: list[GenerationReferenceItem] = []
    unassignable = False
    for record in bundle.references:
        owned = tuple(
            dict.fromkeys(
                keyword_by_id[keyword_id].ledger_requirement_id
                for keyword_id in record.keyword_ids
                if keyword_by_id[keyword_id].source == "original"
                and keyword_by_id[keyword_id].ledger_requirement_id in known
            )
        )
        if not owned:
            unassignable = True
            continue
        data = images.get(record.blob_id)
        if data is None or hashlib.sha256(data).hexdigest() != record.blob_id:
            raise StageFailureError("reference_evidence_invalid")
        try:
            header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
        except ValueError:
            raise StageFailureError("reference_evidence_invalid") from None
        if (header.media_type, header.width, header.height, len(data)) != (
            record.media_type,
            record.width,
            record.height,
            record.byte_size,
        ):
            raise StageFailureError("reference_evidence_invalid")
        payload = build_image_payload(
            data,
            media=header.media_type,
            image_id=f"reference-{record.roster_index}",
            role=ImageRole.REFERENCE,
            max_image_pixels=max_image_pixels,
        )
        first = keyword_by_id[record.keyword_ids[0]]
        items.append(
            GenerationReferenceItem(
                keyword_id=f"R{record.roster_index}",
                description=record.subject,
                image=payload,
                requirement_ids=owned,
                stated_attributes=first.stated_attributes,
                store_reference=(
                    not is_user_reference(record) and record.blob_id not in user_reference_digests
                ),
            )
        )
    return tuple(items), unassignable


def candidate_payload(
    index: int, seed: int | None, data: bytes, sha256: str, *, max_image_pixels: int
) -> GenerationCandidate:
    header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
    payload = build_image_payload(
        data,
        media=header.media_type,
        image_id=f"candidate-{index}",
        role=ImageRole.CANDIDATE,
        max_image_pixels=max_image_pixels,
    )
    return GenerationCandidate(index=index, seed=seed, image=payload, expected_sha256=sha256)


def verdict_summary(verdict: CandidateVerdict, rank: int) -> dict[str, Any]:
    passed, unverifiable = verdict_measurement_flags(verdict)
    summary: dict[str, Any] = {
        "rank": rank,
        "candidate_index": verdict.candidate_index,
        "seed": verdict.seed,
        "candidate_sha256": verdict.candidate_sha256,
        "status": verdict.status.value,
        "reason_codes": list(verdict.reason_codes),
        "mandatory_total": verdict.mandatory_total,
        "mandatory_satisfied": verdict.mandatory_satisfied,
        "unverifiable_count": verdict.unverifiable_count,
        # R-256: how COUNT rows were judged (decision 317(1) labels unqualified passes).
        "count_basis": verdict.count_basis,
        "count_unattested": verdict.count_unattested,
        "violated_count": verdict.violated_count,
        "identity_total": verdict.identity_total,
        "identity_matches": verdict.identity_matches,
        "cap_reasons": list(verdict.cap_reasons),
        "dino": {
            "status": verdict.dino.status,
            "cause": verdict.dino.cause,
            "mean": verdict.dino.mean,
        },
        "passed": passed,
        "unverifiable": unverifiable,
    }
    if verdict.identity is not None and verdict.identity.judge is not None:
        # Decision 950: which provider and model judged the reference identity of this candidate.
        summary["identity_judge"] = verdict.identity.judge.record()
    if verdict.leak_check is not None:
        # Audit 953 C3: compact payload-free leak-check outcome (never raw OCR text).
        summary["candidate_leak"] = {
            "status": verdict.leak_check.status,
            "reason": verdict.leak_check.reason,
        }
    provenance = None if verdict.verification is None else verdict.verification.provenance
    escalation = None if provenance is None else provenance.escalation
    if provenance is not None and escalation is not None:
        # Decision 236 and 248: Claude's verification is always labelled with its provider and
        # model, and the local failure that caused it stays visible.
        summary["escalation"] = {
            "provider_id": provenance.verifier_provider_id,
            "model_id": provenance.verifier_model_id,
            "trigger": escalation.trigger,
            "local_outcome": escalation.local_outcome,
            "local_error_code": escalation.local_error_code,
            "local_evidence_request_id": escalation.local_evidence_request_id,
            "claude_evidence_request_id": escalation.claude_evidence_request_id,
            "claude_filled": len(escalation.claude_filled),
            "disagreements": len(escalation.disagreements),
        }
    return summary


# --- run state --------------------------------------------------------------------------


@dataclass(slots=True)
class _Stored:
    index: int
    seed: int | None
    sha256: str
    data: bytes


def _trim_edit_reference_tail(
    plan: ReferenceSendPlan, records: tuple[GenerationReferenceRecord, ...], count: int
) -> ReferenceSendPlan:
    """Keep the admitted prefix and bind the envelope losses to the edit job record."""
    # The size planner renumbers its survivors. Evidence always names the original roster.
    excluded = {item.blob_id for item in plan.records[count:]}
    dropped = list(plan.dropped)
    dropped.extend(
        generation_reference_send._dropped(item, "edit_reference_envelope_exceeded")
        for item in records
        if item.blob_id in excluded
    )
    dropped.sort(key=lambda row: row["source_roster_index"])
    body = {key: value for key, value in plan.document.items() if key != "sha256"}
    body.update(sent=list(plan.sent[:count]), dropped=dropped)
    return ReferenceSendPlan(
        records=plan.records[:count],
        payloads=plan.payloads[:count],
        sent=plan.sent[:count],
        dropped=tuple(dropped),
        document={**body, "sha256": generation_reference_send._digest(body)},
    )


@dataclass(frozen=True, slots=True)
class _EditFlow:
    """The edit source that replaces the generation of a job (``kind`` is the record's
    ``generation.source``): the bytes become candidate 0."""

    kind: str
    data: bytes
    sha256: str
    canvas_sha256: str | None = None


@dataclass(slots=True)
class _Run:
    job_id: str
    submission: ResolvedSubmission
    deadline_monotonic: float
    cancel: threading.Event = field(default_factory=threading.Event)
    caps: set[str] = field(default_factory=set)
    candidates: list[_Stored] = field(default_factory=list)
    record: dict[str, Any] = field(default_factory=dict)
    timeline: list[dict[str, Any]] = field(default_factory=list)
    shutdown: bool = False
    runner_started: bool = False
    deadline_hit: bool = False
    correction_task: asyncio.Task[CorrectionOutcome] | None = None
    salvaged: list[GeneratedChunk] = field(default_factory=list)
    # The resume epoch this run owns (0 for a first run): every durable write of a resumed
    # run is fenced by it, so a superseded run can never overwrite the run that replaced it.
    resumes: int = 0
    # The hosted-call dispatch ledger (resume policy): written BEFORE a call is sent.
    cloud_calls: list[dict[str, Any]] = field(default_factory=list)
    # Decision 1040: process-local observations. The durable preparation count is unknown.
    original_prompt_transport_attempts: int | None = None
    # The reason and decision-1050 labels of that dispatch, written again at the terminal record.
    original_prompt_dispatch: dict[str, str] | None = None
    # Verified bytes in ``submission.request_parts()`` order, without conversion.
    request_images: tuple[bytes, ...] = ()
    planning_source: PlannerImage | None = field(default=None, repr=False)
    user_references: tuple[UserSuppliedReference, ...] = field(default=(), repr=False)
    edit_request_max_image_pixels: int | None = None
    reference_origins: tuple[Literal["user", "automatic", "reserve"], ...] = ()
    # The geometry decided from the first sent reference (None: the admitted one stays).
    output_geometry: OutputGeometry | None = None
    # Decision 567: the rewritten prompt text, memory only; never copied into ``record``.
    prompt_texts: PromptTexts | None = field(default=None, repr=False)
    edit_reference_plan: EditReferencePlan | None = None
    edit_bundle_withheld: str | None = None
    text_plan: FrozenTextPlan | None = None
    count_receipt: CountReaderReceipt | None = None
    # Decision 929: the n the job generates with once its trusted ledger is known (None until
    # then); ``submission.n`` stays the admitted value bound into the request digest.
    candidate_n: int | None = None
    # Audit 953 C3: extra reference images, merged concepts and shared reference OCR cache.
    extra_reference_images: tuple[ImagePayload, ...] = ()
    reference_concepts: tuple[RetrievedConcept, ...] = ()
    reference_ocr_cache: dict[str, tuple[str, ...]] = field(default_factory=dict)
    media_authority: GenerationMediaAuthority | None = field(default=None, repr=False)
    # R-262: memory only, never written to ``record``; a restored run starts without it.
    source_text: SourceTextEvidence | None = field(default=None, repr=False)
    # Decision 1066: decided from the request and the profile before the planner is asked.
    unusable_reply_dispatch: bool = False

    @property
    def n(self) -> int:
        return self.submission.n if self.candidate_n is None else self.candidate_n

    def context(self) -> StageContext:
        return StageContext(
            job_id=self.job_id,
            submission=self.submission,
            deadline_monotonic=self.deadline_monotonic,
            cancelled=self.cancel.is_set,
            cloud_record=self._register_cloud_record,
            salvage=self.salvaged.append,
            output_geometry=self.output_geometry,
            extra_reference_images=self.extra_reference_images,
            reference_ocr_cache=self.reference_ocr_cache,
            planning_source=self.planning_source,
            user_references=self.user_references,
            edit_request_max_image_pixels=self.edit_request_max_image_pixels,
            media_authority=self.media_authority,
            source_text=self.source_text,
            unusable_reply_dispatch=self.unusable_reply_dispatch,
        )

    def _register_cloud_record(self, entry: dict[str, Any]) -> None:
        self.record.setdefault("cloud_generation", []).append(entry)


@dataclass(slots=True)
class _ResumePoint:
    """What a resumed run starts from: the stage it re-enters (``planning`` re-runs the
    planner and every later stage) and the stage evidence that re-verified. A field a stage
    after ``entry`` does not need stays empty."""

    entry: str
    plan: PlanOutcome | None = None
    bundle: GenerationReferenceBundle | None = None
    images: Mapping[str, bytes] = field(default_factory=dict)
    prompt: PromptOutcome | None = None
    caps: frozenset[str] = frozenset()
    failed_seeds: tuple[int, ...] = ()
    last_failure: str | None = None
    cloud: bool = False


class _SupersededError(Exception):
    """A later resume owns this job: the run stops without writing anything more."""


@dataclass(slots=True)
class _Pending:
    """A job waiting for a manual choice: in memory only, bounded by the selection deadline
    and holding no lease. A restart restores it as a :class:`_RestoredWait` (decision 247)."""

    run: _Run
    result: GenerationAcceptanceResult
    ledger_sha256: str
    original_prompt_sha256: str
    references_sha256: str
    licence: list[dict[str, Any]]
    started: float
    timer: asyncio.Task[None] | None = None
    # GEN-CORRECT: what the optional correction stage binds (memory only, like the verdicts).
    ledger: RequirementLedger | None = None
    bundle: GenerationReferenceBundle | None = None
    images: Mapping[str, bytes] = field(default_factory=dict)
    # The service bundle ids the correction handoff froze (None until a handoff exists).
    frozen_service_ids: tuple[str | None, str | None] | None = None
    references: tuple[GenerationReferenceItem, ...] = ()
    correction_media_inputs: CorrectionMediaInputs | None = field(default=None, repr=False)


@dataclass(slots=True)
class _RestoredWait:
    """A manual-selection wait that survived a restart (decisions 245 and 247, ``fail`` policy).

    No stage runs for it. Its live verdict objects are gone, so a choice or the deadline
    re-hashes the stored candidate bytes and the stored verdict record
    (:meth:`GenerationPipelineService._recheck_restored`); only then does
    :func:`_terminal_for_verdict` decide, and anything that does not re-hash identically
    ends ``needs_review``. ``ranking`` is the stored order of
    ``(candidate_index, candidate_sha256)``; the choice is validated against it.
    """

    job_id: str
    record: dict[str, Any]
    ranking: tuple[tuple[int, str], ...]
    since: datetime
    timer: asyncio.Task[None] | None = None


class GenerationPipelineService:
    """Durable, concurrent generation jobs over injected stages.

    Admission: up to ``admission.max_concurrent_jobs`` jobs overlap; every further one waits
    on disk in the durable queue, without a count limit (decision 1205), and starts as soon as
    a job slot is free. A waiting job holds no task, no image bytes and no store row. Model
    stages are bounded by ``max_concurrent_heavy_stages`` (1 keeps one heavy
    model resident on the 8 GB profile), so CPU-side work overlaps while GPU stages
    serialize; the measured timeline is stored with the job and is never a claim of
    parallel GPU execution.
    """

    def __init__(
        self,
        *,
        settings: GenerationPipelineSettings,
        store: GenerationJobStore,
        stages: GenerationStages,
        config_sha256: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        corrector: GenerationCorrector | None = None,
        edit_source_envelope: EditSourceEnvelope | None = None,
        require_edit_source_envelope: bool = False,
        required_edit_reference_refusal: Callable[[ResolvedSubmission], str | None] | None = None,
        request_capabilities: frozenset[str] = SUPPORTED_REQUEST_FIELDS,
        text_checker: CandidateTextChecker | None = None,
        leak_readers: (
            Sequence[BoundOcrReader] | Callable[[], Sequence[BoundOcrReader]] | None
        ) = None,
        cloud_authorized: bool | None = None,
        planless_edit: PlanlessEditOptions | None = None,
        user_mask_pixel_change_threshold: int | None = None,
        restore_override_refused: bool = False,
        composites_every_local_edit: bool = False,
    ) -> None:
        correction = settings.correction
        if correction is not None and correction.mode == "after_generation" and corrector is None:
            # Fail closed: a profile that asks for correction never silently runs without it.
            raise StageFailureError("correction_not_wired")
        if type(request_capabilities) is not frozenset or not request_capabilities.issubset(
            OPTIONAL_REQUEST_FIELDS
        ):
            raise ValueError("request_capabilities names an unknown request field")
        self._text_checker = text_checker
        self._leak_readers = (
            getattr(stages, "leak_readers", None) if leak_readers is None else leak_readers
        )
        self._cloud_authorized = (
            bool(getattr(stages, "cloud_authorized", False))
            if cloud_authorized is None
            else cloud_authorized
        )
        self._capabilities = request_capabilities
        self._user_mask_pixel_change_threshold = user_mask_pixel_change_threshold
        if (
            settings.request_images is None
            or corrector is None
            or user_mask_pixel_change_threshold is None
        ):
            self._capabilities -= {"user_mask"}
        if correction is None or correction.mode != "after_generation":
            self._capabilities -= {"keep_unchanged"}
        self._restore_override_refused = restore_override_refused
        self._composites_every_local_edit = composites_every_local_edit
        # Without the whole-picture grant every edit is local; with it, only the plan tells.
        self._edit_whole_picture = (
            None if correction is not None and correction.permissions.global_edit else False
        )
        if text_checker is not None and text_checker.can_attest:
            self._capabilities |= {"text_check", "expected_text"}
        self._planless_edit = PlanlessEditOptions() if planless_edit is None else planless_edit
        if self._planless_edit.from_generation:
            self._capabilities |= {"edit_scope"}
        self._corrector = corrector
        self._edit_source_envelope = edit_source_envelope
        self._require_edit_source_envelope = require_edit_source_envelope
        self._required_edit_reference_refusal = required_edit_reference_refusal
        self._settings = settings
        self._store = store
        self._stages = stages
        # Decision 245: under ``resume`` the stage evidence a resume needs is written as the
        # job runs; under ``fail`` (the default) nothing extra is stored, not even prompt text.
        self._resume = store.limits.interruption_policy == "resume"
        self._config_sha256 = config_sha256
        self._clock = clock
        self._monotonic = monotonic
        self._sleep = sleep
        self._slots = asyncio.Semaphore(settings.admission.max_concurrent_jobs)
        self._heavy = _PriorityGate(settings.admission.max_concurrent_heavy_stages)
        self._queue = store.waiting_queue(settings.admission, clock=clock)
        # Held from a queue claim until its job has a runner or stays unstarted. Taken before
        # ``_owner_lock``, never inside it.
        self._claim_lock = asyncio.Lock()
        # Every claim this process owns, until the job's terminal state is on its receipt.
        self._claims: dict[str, QueueClaim] = {}
        # Claimed jobs without a runner yet: the scan starts them from the queue's own copy.
        self._unstarted: dict[str, QueueClaim] = {}
        self._pump = QueuePump(
            start_next=self._claim_one,
            settle_due=self._settle_due,
            own=self._own_operation,
            scan_interval_seconds=settings.admission.queue.scan_interval_seconds,
            logger=logger,
        )
        self._recovering = False
        self._owner_lock = asyncio.Lock()
        self._operations: set[asyncio.Task[Any]] = set()
        self._unpublished: set[str] = set()
        self._selection_timers: set[asyncio.Task[None]] = set()
        self._close_task: asyncio.Task[None] | None = None
        self._tasks: dict[str, asyncio.Task[None]] = {}
        # Every runner task until it has returned (a done callback discards it). A runner also
        # stays in ``_tasks`` until its terminal write is done (``_run``); idling and closing
        # wait on this set, whose membership is the task's own completion.
        self._runners: set[asyncio.Task[None]] = set()
        self._runs: dict[str, _Run] = {}
        # Decision 567: the rewritten prompt texts of ended jobs, oldest first, memory only.
        self._held_texts: dict[str, _HeldTexts] = {}
        self._pending: dict[str, _Pending] = {}
        # A terminal selection owns its job until all settlement writes have finished.
        self._concluding: dict[str, asyncio.Event] = {}
        self._selection_settlements: set[asyncio.Task[None]] = set()
        # Jobs whose runner is past its stage work and releases its stage resources; the
        # runner stays in ``_tasks`` until then, but must not be cancelled any more (that
        # would skip its terminal write).
        self._finishing: set[str] = set()
        self._restored: dict[str, _RestoredWait] = {}
        # Jobs whose terminal state could not be written at all; they do not hold a
        # queue slot and every submit and lookup retries their terminal write. Each keeps the
        # resume epoch of the writer that stranded it, so a retry is fenced like the original.
        self._stranded: dict[str, int] = {}
        self._closing = False
        self._instance: StoreInstanceHold | None = None

    # --- lifecycle -------------------------------------------------------------------

    @property
    def has_owned_work(self) -> bool:
        """Report active work to the listener. An idle manual choice holds no worker."""
        return bool(self._concluding) or any(
            can_finish(task)
            for task in self._operations | self._runners | self._selection_settlements
        )

    @property
    def released(self) -> bool:
        close = self._close_task
        return (
            close is not None
            and close.done()
            and not close.cancelled()
            and close.exception() is None
            and not self.has_owned_work
            and not any(can_finish(timer) for timer in self._selection_timers)
            and (self._instance is None or not self._instance.held)
        )

    def _require_open(self) -> None:
        if self._closing:
            raise GenerationPipelineError("service_closing", 503)

    def _own_operation(self, call: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
        """Register a service operation before it can start a durable write."""

        task = asyncio.create_task(call)
        self._operations.add(task)
        task.add_done_callback(self._forget_operation)
        return task

    def _forget_operation(self, task: asyncio.Task[Any]) -> None:
        self._operations.discard(task)
        if not task.cancelled():
            task.exception()

    def _start_selection_timer(self, call: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(call)
        self._selection_timers.add(task)
        task.add_done_callback(self._selection_timers.discard)
        return task

    async def start(self) -> tuple[tuple[str, GenerationJobState, str], ...]:
        """Apply ``store.interruption_policy`` (decision 245) and purge expired bytes.

        ``fail``: a job a previous process left running ends ``failed`` with ``interrupted``
        (no stage is re-run); a job that only waited for a manual selection keeps waiting
        and its selection deadline still applies.

        ``resume`` (decision 246): the same, except that an interrupted job in a resumable
        stage is claimed by one compare-and-set, its stored evidence is re-verified and it
        continues from its last durable stage (:meth:`_resume_open_jobs`); a job that fails
        any check ends ``failed`` with a precise cause. A job in its correction stage always
        ends ``failed`` / ``correction_interrupted``.
        """

        self._require_open()
        return await asyncio.shield(self._own_operation(self._start()))

    async def _start(self) -> tuple[tuple[str, GenerationJobState, str], ...]:

        # S4: one process per local store; a second process is refused here, before its
        # recovery could fail the first one's live jobs (held until ``aclose``). A hold
        # released by an earlier ``aclose`` is taken again, never trusted.
        self._instance = ensure_store_instance(self._instance, self._store.database_path)
        self._recovering = True
        try:
            recovered = await self._recover()
        finally:
            self._recovering = False
        self._pump.kick()
        return recovered

    async def _recover(self) -> tuple[tuple[str, GenerationJobState, str], ...]:
        """Reconcile the queue and the store before the first claim of this process."""

        await self._db(self._queue.recover)
        not_begun = await self._db(self._claims_not_begun)
        # The resume scan and a cancel leave these alone until they have a runner.
        self._unpublished |= not_begun
        try:
            recovered = await self._recover_store(not_begun)
            await self._recover_claims(not_begun)
        finally:
            self._unpublished -= not_begun
        return recovered

    def _claims_not_begun(self) -> frozenset[str]:
        """Claimed jobs no stage of which ever ran: the queue still holds their inputs."""

        found: set[str] = set()
        after = 0
        while (entry := self._queue.pending_claim(after=after)) is not None:
            after, job_id, _token = entry
            job = self._store.get_job(job_id)
            if job is None or (
                job.state is GenerationJobState.ACCEPTED
                and not job.cancel_requested
                and job.config_sha256 == self._config_sha256
                and job.stored_deadline > self._clock()
                and not self._queue.inputs_released(job_id)
            ):
                found.add(job_id)
        return frozenset(found)

    async def _recover_claims(self, not_begun: frozenset[str]) -> None:
        """Take over every claim of the stopped process: start it, keep it or settle it."""

        after = 0
        while (entry := await self._db(self._queue.pending_claim, after=after)) is not None:
            after, job_id, token = entry
            receipt = await self._db(self._queue.receipt, job_id)
            assert receipt is not None
            if job_id in not_begun:
                self._claims[job_id] = self._unstarted[job_id] = QueueClaim(receipt, token, ())
                await self._start_unstarted(job_id)
                continue
            try:
                self._claims[job_id] = await self._db(self._queue.adopt_claim, job_id, token=token)
            except QueueError as error:
                logger.error("generation job %s claim not adopted: %s", job_id, error.code)
                continue
            await self._settle_receipt(job_id)

    async def _recover_store(
        self, not_begun: frozenset[str]
    ) -> tuple[tuple[str, GenerationJobState, str], ...]:
        async with self._owner_lock:
            recovered = list(
                await self._db(
                    self._store.recover_interrupted,
                    now=self._clock(),
                    config_sha256=self._config_sha256,
                    not_begun=not_begun,
                )
            )
        waiting = await asyncio.to_thread(self._store.waiting_selection_jobs)
        for job in waiting:
            async with self._owner_lock:
                if self._closing:
                    break
                latest = await self._db(self._store.get_job, job.job_id)
                if (
                    self._closing
                    or latest is None
                    or latest.state is not GenerationJobState.AWAITING_SELECTION
                    or latest.job_id in self._restored
                    or latest.job_id in self._pending
                    or latest.job_id in self._concluding
                ):
                    continue
                if latest.cancel_requested:
                    ended = await self._finalize_ownerless_cancel(latest)
                    outcome = await self._stored_end(latest.job_id) if ended else None
                else:
                    outcome = await self._restore_wait(latest)
            if outcome is not None:
                recovered.append(outcome)
        if self._resume:
            recovered.extend(await self._resume_open_jobs())
        await self._abandon_orphans(recovered)
        await asyncio.to_thread(self._store.sweep_expired, self._clock())
        return tuple(recovered)

    async def _abandon_orphans(
        self, recovered: Sequence[tuple[str, GenerationJobState, str]]
    ) -> None:
        """A job a restart ended ``correction_interrupted`` must not leave its correction
        job running alone: stop it through the corrector (the correction API), best effort."""

        corrector = self._corrector
        if corrector is None:
            return
        for job_id, _state, reason in recovered:
            if reason != "correction_interrupted":
                continue
            try:
                await corrector.abandon(job_id)
            except Exception as error:
                logger.error(
                    "generation job %s orphan correction not stopped: %s",
                    job_id,
                    type(error).__name__,
                )

    async def _restore_wait(self, job: GenerationJob) -> tuple[str, GenerationJobState, str] | None:
        """Re-arm one stored manual-selection wait, or end it when it cannot be kept."""

        record = dict(job.record)
        since = _parse_instant(record.get("awaiting_since"))
        ranking = _stored_ranking(record.get("ranking"))
        if job.config_sha256 != self._config_sha256:
            # Written under another configuration (the selection rules may differ).
            reason = "config_changed"
        elif since is None or not ranking:
            reason = "selection_state_unreadable"
        else:
            reason = ""
        if reason:
            # Nothing is listed as ended when a successor already ended or owns the job.
            if not await self._finalize(
                job.job_id,
                GenerationJobState.NEEDS_REVIEW,
                reason,
                {**record, "failure": reason, "restored": True},
                epoch=_resumes_of(record),
            ):
                return None
            return await self._stored_end(job.job_id)
        assert since is not None
        wait = _RestoredWait(job.job_id, record, ranking, since)
        self._restored[job.job_id] = wait
        deadline = self._settings.acceptance.selection_deadline_seconds
        remaining = max(0.0, bounded_wait(deadline) - (self._clock() - since).total_seconds())
        wait.timer = self._start_selection_timer(self._restored_timer(job.job_id, remaining))
        return None

    async def aclose(self) -> None:
        """Cancel running jobs (they end ``failed: interrupted``), stop timers, close stages.

        A job in its correction stage, on any path (automatic, manual ``select``, the
        selection timer), has its correction cancelled and awaited, ends ``failed`` with
        ``correction_interrupted`` and keeps the generation result in its record; the
        corrector is then drained so no correction keeps running after this returns. A
        manual-selection wait is left open exactly as a crash would leave it: no work runs
        for it, so the next start restores it (decision 245). The owner task of a concluding
        job is not cancelled: it unwinds through the flag and writes its own terminal.
        """

        if self._close_task is None:
            self._closing = True
            self.stop_dispatch()
            self._close_task = asyncio.create_task(self._close())
        await asyncio.shield(self._close_task)

    async def _close(self) -> None:
        # Every admission registered before closing either publishes or settles its durable
        # row while the dependencies and store hold are still live. A claimed job without a
        # runner stays in the queue: the next start runs it.
        forget_abandoned(self._operations)
        await _await_unowned(self._operations)
        for run in self._runs.values():
            run.shutdown = True
        for job_id, task in list(self._tasks.items()):
            # A concluding job owns its terminal write: its owner task is never cancelled
            # mid-conclusion (that would lose the correction record or the reason code); the
            # flag above and the correction task cancelled below are enough.
            owner = self._runs.get(job_id)
            if (
                owner is not None
                and owner.runner_started
                and not task.cancelling()
                and job_id not in self._concluding
                and job_id not in self._finishing
            ):
                task.cancel()
        for run in list(self._runs.values()):
            if run.correction_task is not None:
                run.correction_task.cancel()
        for pending in list(self._pending.values()):
            if pending.timer is not None:
                pending.timer.cancel()
        for wait in list(self._restored.values()):
            if wait.timer is not None:
                wait.timer.cancel()
        await _await_unowned(self._runners)
        await _await_unowned(self._selection_timers)
        # The conclusions that no runner task owns (a manual choice, the selection timer).
        await asyncio.gather(
            *(event.wait() for event in list(self._concluding.values())), return_exceptions=True
        )
        # Decision 567: no text stays reachable after close, also for a run that returned without
        # a terminal write (policy ``resume`` on shutdown keeps its ``_Run`` in ``_runs``).
        for run in self._runs.values():
            run.prompt_texts = None
        for pending in self._pending.values():
            pending.run.prompt_texts = None
        self._pending.clear()
        self._restored.clear()
        self._held_texts.clear()
        try:
            try:
                if self._corrector is not None:
                    await self._corrector.aclose()
            finally:
                await self._stages.aclose()
        finally:
            # Every job task has ended above, so nothing of this service writes the store
            # any more: the lock is released even when a stage fails to close (the same
            # policy as the correction dispatcher; review S4 F8).
            if self._instance is not None:
                self._instance.release()

    def _start_runner(self, run: _Run, point: _ResumePoint | None = None) -> None:
        task = asyncio.create_task(self._run(run, point))
        self._tasks[run.job_id] = task
        self._runners.add(task)
        task.add_done_callback(self._runner_ended)

    def _runner_ended(self, task: asyncio.Task[None]) -> None:
        self._runners.discard(task)
        self._pump.kick()

    # --- queue dispatch ----------------------------------------------------------------

    def hold_dispatch_while(self, held: Callable[[], bool]) -> None:
        """Hold dispatch while the supplied condition is true."""

        self._pump.held = held

    def bind_dispatch_drain(self, drain: DispatchDrain) -> None:
        self._pump.drain = drain

    def stop_dispatch(self) -> None:
        self._pump.stop()

    @property
    def max_concurrent_uploads(self) -> int:
        return self._settings.admission.queue.max_concurrent_uploads

    def _may_claim(self) -> bool:
        running = sum(not task.done() for task in self._runners) + len(self._unstarted)
        return (
            self._pump.may_start()
            and not self._recovering
            and running < self._settings.admission.max_concurrent_jobs
        )

    async def _settle_due(self) -> None:
        if self._recovering:
            return
        await self._reap_stranded()
        for job_id in list(self._claims):
            if job_id not in self._tasks and job_id not in self._unstarted:
                await self._settle_receipt(job_id)
        for job_id in list(self._unstarted):
            await self._start_unstarted(job_id)
        while not self._closing and await self._db(self._queue.expire_next) is not None:
            pass

    async def _claim_one(self) -> bool:
        """Start or settle the next job in line; False when no waiting job can start."""

        async with self._claim_lock:
            if not self._may_claim():
                return False
            result = await self._db(
                self._queue.claim_next,
                execution_seconds=self._settings.deadlines.job_seconds,
                may_start=self._pump.may_start,
                start_fence=self._pump.start_fence,
                monotonic=self._monotonic,
            )
            if isinstance(result, QueueClaim):
                await self._start_claim(result)
            return result is not None

    async def _start_unstarted(self, job_id: str) -> None:
        """Start a claimed job from the queue's own copy of its inputs."""

        async with self._claim_lock:
            held = self._unstarted.get(job_id)
            if held is None or not self._pump.may_start():
                return
            deadline = held.deadline_monotonic

            def expired() -> bool:
                assert deadline is not None
                return self._monotonic() >= deadline

            claim = await self._db(
                self._queue.restore_claim,
                job_id,
                token=held.token,
                deadline_expired=None if deadline is None else expired,
            )
            if claim is None:
                return  # The input is unreadable for now; the next scan reads it again.
            if isinstance(claim, QueueReceipt):
                # The queue ended it (deadline passed or input lost); a registered row follows.
                del self._unstarted[job_id]
                del self._claims[job_id]
                job = await self._db(self._store.get_job, job_id)
                if job is not None and not job.terminal:
                    await self._end_unstarted_row(
                        job, GenerationJobState(claim.state), claim.reason or claim.state
                    )
                return
            await self._start_claim(replace(claim, deadline_monotonic=deadline))

    async def _start_claim(self, claim: QueueClaim) -> None:
        """Register the job, take its inputs over and start its runner, in this order.

        A stop, a drain or a close before the hand-over leaves the inputs in the queue, so the
        next start runs the job from them; after it the job counts as started and the store's
        interruption policy applies. No stage runs before the hand-over, so no work is ever done
        twice.
        """

        job_id = claim.receipt.job_id
        self._unpublished.add(job_id)
        try:
            deadline = claim.deadline_monotonic
            if deadline is None:
                # Restoring from disk is the only conversion from the durable UTC deadline.
                left = (_claim_deadline(claim) - self._clock()).total_seconds()
                deadline = self._monotonic() + min(left, self._settings.deadlines.job_seconds)
                claim = replace(claim, deadline_monotonic=deadline)
            self._claims[job_id] = self._unstarted[job_id] = claim
            if not self._pump.may_start():
                return
            if deadline <= self._monotonic():
                raise QueueError("deadline_exceeded")
            run = await self._register_claim(claim, deadline)
            if not await self._db(
                self._queue.release_inputs,
                claim,
                may_start=self._pump.may_start,
                start_fence=self._pump.start_fence,
            ):
                return
            del self._unstarted[job_id]
            await self._publish_claimed(run)
        except StageFailureError as refusal:
            await self._refuse_claim(claim, GenerationJobState.FAILED, refusal.code)
        except QueueError as error:
            timed_out = error.code == "deadline_exceeded"
            state = GenerationJobState.TIMED_OUT if timed_out else GenerationJobState.FAILED
            await self._refuse_claim(claim, state, error.code)
        except Exception as error:
            # Nothing began: the job keeps its claim and the next scan starts it again.
            logger.error("generation job %s not started: %s", job_id, type(error).__name__)
            await self._end_if_cancelled(claim)
        finally:
            self._unpublished.discard(job_id)

    async def _end_if_cancelled(self, claim: QueueClaim) -> None:
        """End a job that could not start and was cancelled meanwhile, instead of retrying it."""

        try:
            job = await self._db(self._store.get_job, claim.receipt.job_id)
        except Exception as error:
            logger.error("generation claim not read: %s", type(error).__name__)
            return
        if job is not None and job.cancel_requested and not job.terminal:
            await self._refuse_claim(claim, GenerationJobState.CANCELLED, CANCELLED_BY_CALLER)

    async def _publish_claimed(self, run: _Run) -> None:
        try:
            await self._publish_runner(run)
        except Exception as error:
            logger.error("generation job %s not published: %s", run.job_id, type(error).__name__)
            # The inputs are handed over, so the row must end: the scan retries this write.
            self._stranded[run.job_id] = run.resumes

    async def _register_claim(self, claim: QueueClaim, deadline_monotonic: float) -> _Run:
        receipt = claim.receipt
        if receipt.config_sha256 != self._config_sha256:
            raise StageFailureError("config_changed")
        key, resolved, images = self._queued_request(claim)
        mask_info = None
        if resolved.requested.user_mask is not None:
            try:
                mask_info = await self._db(self._validate_request_mask, resolved, images)
            except GenerationPipelineError as error:
                raise StageFailureError(error.code) from None
        await self._db(
            self._store.create_job,
            actor_id=receipt.actor_id,
            idempotency_key=key,
            request_sha256=receipt.request_sha256,
            config_sha256=self._config_sha256,
            deadline_at=_claim_deadline(claim),
            now=self._clock(),
            job_id=receipt.job_id,
            queue_claim=(self._queue, claim),
        )
        run = _Run(
            job_id=receipt.job_id,
            submission=resolved,
            deadline_monotonic=deadline_monotonic,
            request_images=images,
        )
        run.record["request"] = resolved.record_document()
        run.record["escalation_job_id"] = run.job_id
        if mask_info is not None:
            artifact = await self._put_artifact(
                run, "request_mask", 0, images[-1], media_type=USER_MASK_MEDIA_TYPE
            )
            run.record["user_mask"] = {
                "sha256": artifact.sha256,
                "width": mask_info.width,
                "height": mask_info.height,
                "editable_pixels": mask_info.editable_pixels,
            }
        if self._resume:
            await self._store_request(run.job_id, resolved, images)
        return run

    def _queued_request(
        self, claim: QueueClaim
    ) -> tuple[str, ResolvedSubmission, tuple[bytes, ...]]:
        """The admitted request, resolved again and required to be the one the receipt binds."""

        try:
            document = loads_bounded(claim.parts[0], max_depth=MAX_STORED_JSON_DEPTH)
            if document["schema"] != _QUEUED_REQUEST_SCHEMA:
                raise ValueError("queued request schema")
            key = document["idempotency_key"]
            resolved = self._resolve(submission_from_document(document["submission"]))
            images = bind_request_images(resolved, claim.parts[1:])
        except (GenerationPipelineError, LookupError, RecursionError, TypeError, ValueError):
            raise StageFailureError(REQUEST_UNAVAILABLE) from None
        if resolved.sha256() != claim.receipt.request_sha256:
            raise StageFailureError(REQUEST_UNAVAILABLE)
        return key, resolved, images

    async def _refuse_claim(
        self, claim: QueueClaim, state: GenerationJobState, reason: str
    ) -> None:
        """End a claimed job that never started. A failed write leaves it to the next scan."""

        job_id = claim.receipt.job_id
        try:
            job = await self._db(self._store.get_job, job_id)
            if job is None:
                await self._db(self._queue.finish, claim, state=state, reason=reason)
                self._claims.pop(job_id, None)
            elif not job.terminal:
                await self._end_unstarted_row(job, state, reason)
            else:
                await self._settle_receipt(job_id)
        except QueueError as error:
            # The receipt no longer belongs to this claim: nothing of it is left to end here.
            logger.error("generation job %s claim lost: %s", job_id, error.code)
            self._claims.pop(job_id, None)
        except Exception as error:
            logger.error("generation job %s not ended: %s", job_id, type(error).__name__)
            return
        self._unstarted.pop(job_id, None)

    async def _end_unstarted_row(
        self, job: GenerationJob, state: GenerationJobState, reason: str
    ) -> None:
        await self._finalize(
            job.job_id,
            state,
            reason,
            {**job.record, "failure": reason},
            epoch=_resumes_of(job.record),
        )

    async def _settle_receipt(self, job_id: str) -> None:
        """Copy the stored end of a job onto its queue receipt; the store is the authority."""

        claim = self._claims.get(job_id)
        if claim is None:
            return
        try:
            job = await self._db(self._store.get_job, job_id)
            if job is None or not job.terminal:
                return
            await self._db(
                self._queue.finish,
                claim,
                state=job.state,
                reason=job.reason_code or job.state.value,
            )
        except QueueError as error:
            logger.error("generation job %s receipt not settled: %s", job_id, error.code)
        except Exception as error:
            # The scan, or the next start, writes it again.
            logger.error("generation job %s receipt pending: %s", job_id, type(error).__name__)
            return
        self._claims.pop(job_id, None)

    async def _publish_runner(self, run: _Run, point: _ResumePoint | None = None) -> None:
        """Order owner registration against a cancel while the job has no runner."""

        async with self._owner_lock:
            latest = await self._db(self._store.get_job, run.job_id)
            if latest is None or latest.terminal or _resumes_of(latest.record) != run.resumes:
                return
            if latest.cancel_requested:
                run.cancel.set()
                await self._finalize_incident(run, failure=None, cancelled=True)
            elif self._closing:
                if not self._resume:
                    await self._finalize_incident(run, failure=None, shutdown=True)
            else:
                self._runs[run.job_id] = run
                self._start_runner(run, point)

    async def wait_idle(self) -> None:
        """Wait until no admission, cancellation or runner task is active.

        Only runners that are not done are awaited. ``gather`` over finished tasks completes
        without yielding, and a finished runner leaves ``_runners`` through a callback that
        needs a loop iteration, so looping on ``gather`` spun the loop thread forever. Unlike
        ``gather``, ``asyncio.wait`` leaves the runners alone when the caller is cancelled
        (a timeout around this wait never cancels a concluding job).
        """

        forget_abandoned(self._operations)
        while any(can_finish(task) for task in self._operations | self._runners):
            await _await_unowned(self._operations | self._runners)

    # --- admission -------------------------------------------------------------------

    @property
    def unsupported_request_fields(self) -> tuple[str, ...]:
        """The optional request fields this service refuses by name (service-info)."""

        return tuple(name for name in OPTIONAL_REQUEST_FIELDS if name not in self._capabilities)

    def _resolve(self, submission: GenerationSubmission) -> ResolvedSubmission:
        pipeline = self._settings
        if not isinstance(submission, GenerationSubmission):
            raise GenerationPipelineError("request_invalid")
        if submission.expected_text is not None and submission.text_check == "off":
            raise GenerationPipelineError("expected_text_requires_text_check")
        if submission.user_mask is not None and "user_mask" in self._capabilities:
            if submission.input_image is None:
                raise GenerationPipelineError("user_mask_requires_input_image")
            if submission.edit_scope is not None:
                raise GenerationPipelineError("user_mask_conflicts_with_edit_scope")
        for name in self.unsupported_request_fields:
            if getattr(submission, name) is not None:
                raise GenerationPipelineError(f"{name}_unsupported")
        limit = pipeline.admission.max_prompt_characters
        prompt = _text_refusal(submission.prompt, "prompt_invalid", limit=limit)
        enhanced = submission.enhanced_prompt
        if enhanced is not None:
            enhanced = _text_refusal(enhanced, "enhanced_prompt_invalid", limit=limit)
            mode = pipeline.enhancement.mode
            if mode not in _CALLER_ENHANCED_MODES:
                raise GenerationPipelineError(f"enhanced_prompt_refused_mode_{mode}")
        if submission.allow_cloud is not None and type(submission.allow_cloud) is not bool:
            raise GenerationPipelineError("allow_cloud_invalid")
        allow_cloud = (
            pipeline.admission.default_allow_cloud
            if submission.allow_cloud is None
            else submission.allow_cloud
        )
        if submission.seed is not None and (
            type(submission.seed) is not int or submission.seed < 0
        ):
            raise GenerationPipelineError("seed_invalid")
        text_check = submission.text_check
        if text_check is not None and (
            type(text_check) is not str or text_check not in TEXT_CHECK_MODES
        ):
            raise GenerationPipelineError("text_check_invalid")
        expected_text = _expected_text_refusal(submission.expected_text, prompt)
        if expected_text is not None or text_check in {"strict", "lenient"}:
            checker = self._text_checker
            if checker is None or not checker.can_attest:
                raise GenerationPipelineError("text_verification_unavailable")
            if expected_text is not None:
                if (text_check or checker.settings.default_mode) == "off":
                    raise GenerationPipelineError("expected_text_requires_text_check")
                if len(expected_text) > checker.settings.max_expected_texts or any(
                    len(item) > checker.settings.max_expected_text_characters
                    for item in expected_text
                ):
                    raise GenerationPipelineError("text_expectation_limit")
        input_image, user_references = _request_images(submission, label_limit=limit)
        mask = submission.user_mask
        if mask is not None:
            if (
                not isinstance(mask, RequestMask)
                or not _digest_text(mask.sha256)
                or mask.media_type != USER_MASK_MEDIA_TYPE
            ):
                raise GenerationPipelineError("user_mask_invalid")
            assert input_image is not None
            if mask.sha256 in {input_image.sha256, *(ref.sha256 for ref in user_references or ())}:
                raise GenerationPipelineError("user_mask_role_conflict")
        if submission.edit_scope is not None:
            if submission.edit_scope != EDIT_SCOPE_WHOLE_IMAGE:
                raise GenerationPipelineError("edit_scope_invalid")
            if input_image is None:
                raise GenerationPipelineError("edit_scope_requires_input_image")
        if submission.keep_unchanged is not None:
            if type(submission.keep_unchanged) is not bool:
                raise GenerationPipelineError("keep_unchanged_invalid")
            if input_image is None:
                raise GenerationPipelineError("keep_unchanged_requires_input_image")
            # The correction service's own refusals, made before any stage has run.
            restore_refusal = edit_delivery(
                composite_route=self._composites_every_local_edit,
                has_user_mask=submission.user_mask is not None,
                whole_picture=self._edit_whole_picture,
                requested=submission.keep_unchanged,
                override_refused=self._restore_override_refused,
            ).refusal
            if restore_refusal is not None:
                raise GenerationPipelineError(restore_refusal, 422)
        try:
            generator_id, generator = pipeline.select_generator(submission.generator_id)
            aspect_ratio, size = _resolve_geometry(generator, submission)
            n = pipeline.resolve_count(submission.n)
            # Decision 929: a count prompt may raise an unset n after planning, so the largest
            # n it may receive must already fit the seeds and the deadline here. An input-image
            # edit generates nothing, so it is never raised.
            n_bound = n if input_image is not None else pipeline.resolve_count_bound(submission.n)
            if input_image is None:
                calls = self._stages.plan_calls(generator_id, n_bound, submission.seed)
                check_deadline_feasible(
                    generator, n_bound, len(calls), pipeline.deadlines.generation_seconds
                )
                # Only explicit per-job consent buys a hosted generation call.
                if generator.kind != "openai_images" and submission.allow_cloud is not True:
                    raise GenerationPipelineError("cloud_not_allowed", 403)
            elif submission.seed is not None:
                # An explicitly supplied seed still has to be compatible with the selected
                # registry entry. It is request metadata, never an editor instruction.
                if isinstance(generator, HostedGeneratorSettings):
                    raise GenerationError("seed_unsupported", 400)
                assert generator.client is not None
                request = generator.client.request
                if (
                    submission.seed < request.seed_minimum()
                    or submission.seed + n_bound - 1 > request.max_seed
                ):
                    raise GenerationError("inference_setting_out_of_bounds", 400)
        except GenerationError as error:
            raise GenerationPipelineError(error.code, error.status, detail=error.detail) from None
        except GenerationPipelineError:
            raise
        except ValueError as error:
            # A seed range outside the generator's bounds.
            code = getattr(error, "code", "request_invalid")
            raise GenerationPipelineError(str(code), 400) from None
        self._check_request_images(generator_id, n, input_image, user_references)
        # The prompt contract (length, characters, format) decides what a prompt is.
        try:
            generation_prompt_envelope("admission-check", PromptRole.ORIGINAL, prompt)
        except ValueError:
            raise GenerationPipelineError("prompt_invalid") from None
        return ResolvedSubmission(
            prompt=prompt,
            enhanced_prompt=enhanced,
            n=n,
            generator_id=generator_id,
            seed=submission.seed,
            allow_cloud=allow_cloud,
            aspect_ratio=aspect_ratio,
            size=size,
            text_check=text_check,
            input_image=input_image,
            user_references=user_references,
            expected_text=expected_text,
            n_bound=n_bound,
            requested=submission,
        )

    def _check_request_images(
        self,
        generator_id: str,
        n: int,
        input_image: RequestImage | None,
        user_references: tuple[RequestImage, ...] | None,
    ) -> None:
        """Refuse a request-image combination this build cannot honour, before any job exists.

        ``input_image`` starts the edit flow: the (optionally resized) input is the one candidate
        the correction stage edits, so ``n`` must be 1, correction must be on and the job must not
        resume (an adopted candidate has no seed to resume from). ``user_references`` condition a
        generator that accepts job uploads; they are never silently left out. Together
        with an ``input_image`` (E1c, decision 497) they go to the correction's editor instead,
        within ``correction.max_reference_images``; whether the configured editor takes
        references is that editor's own capability, answered when the correction runs."""

        pipeline = self._settings
        if input_image is not None:
            if n != 1:
                raise GenerationPipelineError("input_image_n_unsupported")
            correction = pipeline.correction
            if correction is None or correction.mode != "after_generation":
                raise GenerationPipelineError("input_image_requires_correction")
            if self._resume:
                raise GenerationPipelineError("input_image_unsupported_with_resume")
            if user_references and len(user_references) > correction.max_reference_images:
                raise GenerationPipelineError("user_references_over_limit")
        elif user_references:
            limits = self._stages.limits(generator_id)
            if limits.reference_limit < 1 or (
                limits.reference_family is None and not limits.original_reference_uploads
            ):
                raise GenerationPipelineError(
                    limits.reference_upload_refusal or "user_references_unsupported_by_generator"
                )
            if len(user_references) > limits.reference_limit:
                raise GenerationPipelineError("user_references_over_limit")

    def _edit_receiving_limits(self) -> _EditReceivingLimits:
        """Use the configured correction receiver's image limits for a supplied canvas."""

        correction = self._settings.correction
        assert correction is not None and correction.mode == "after_generation"
        envelope = self._edit_source_envelope
        pipeline_decode_limit = self._settings.reference_send.max_decode_pixels
        if envelope is None:
            if self._require_edit_source_envelope:
                raise StageFailureError("editor_envelope_unproven")
            # Injected stages without a qualified receiver use the pipeline's explicit decode
            # bound, never a generator capability. Production always requires the envelope.
            return _EditReceivingLimits(
                candidate_max_pixels=pipeline_decode_limit,
                reference_limit=correction.max_reference_images,
                reference_max_pixels=pipeline_decode_limit,
                request_image_max_pixels=pipeline_decode_limit,
                corrected_max_pixels=pipeline_decode_limit,
            )
        host_pixels = envelope.host_max_image_pixels
        request_pixels = pipeline_decode_limit if host_pixels is None else host_pixels
        source_pixels = envelope.geometry.max_pixels
        if host_pixels is not None:
            source_pixels = min(source_pixels, host_pixels)
        reference_settings = envelope.reference_settings
        reference_pixels = request_pixels
        if (
            reference_settings is not None
            and envelope.reference_family != HOSTED_OPENAI_EDITOR_FAMILY
        ):
            reference_pixels = reference_settings.max_decode_pixels
        reference_limit = (
            min(correction.max_reference_images, envelope.max_reference_images)
            if reference_settings is not None and envelope.reference_family is not None
            else 0
        )
        return _EditReceivingLimits(
            candidate_max_pixels=source_pixels,
            reference_limit=reference_limit,
            reference_max_pixels=reference_pixels,
            request_image_max_pixels=request_pixels,
            corrected_max_pixels=envelope.corrected_max_image_pixels or source_pixels,
        )

    async def _check_cloud_budget(self, resolved: ResolvedSubmission) -> None:
        """Refuse a NEW hosted job the remaining TOTAL call budget cannot cover (read-only).

        Advisory: the atomic all-n reservation inside the generator stays the authority, so a
        concurrent job that takes the slots after this read is still refused there (before any
        call is sent), as ``cloud_budget_exhausted`` of the job. An unreadable budget defers
        to that reservation instead of refusing.
        """

        if resolved.input_image is not None:
            return
        generator = self._settings.select_generator(resolved.generator_id)[1]
        if generator.kind == "openai_images":
            return
        try:
            remaining = await self._stages.remaining_cloud_calls(resolved.generator_id)
        except Exception as error:
            logger.warning("cloud budget pre-check unavailable: %s", type(error).__name__)
            return
        if remaining is not None and remaining < resolved.n:
            raise GenerationPipelineError("cloud_budget_exhausted", 400)

    def validate_submission(self, submission: GenerationSubmission) -> ResolvedSubmission:
        """Every admission refusal of the request fields, without a job or a stage call (the
        route screens a request with it before it reads any image header)."""

        if not self._settings.enabled:
            raise GenerationPipelineError("generation_pipeline_disabled", 503)
        if self._closing:
            raise GenerationPipelineError("service_closing", 503)
        return self._resolve(submission)

    async def submit(
        self,
        *,
        actor_id: str,
        idempotency_key: str,
        submission: GenerationSubmission,
        images: Sequence[bytes] = (),
        turn: UploadTurn | None = None,
    ) -> tuple[GenerationJob, bool]:
        """Admit a job (``(job, created)``); a refusal creates no job and calls no stage.

        ``images`` are the bytes of the declared request images in
        :meth:`ResolvedSubmission.request_parts` order; the transport has checked their
        format and pixel bound, this binds each to its declared digest.
        """

        if not self._settings.enabled:
            raise GenerationPipelineError("generation_pipeline_disabled", 503)
        self._require_open()
        resolved = self._resolve(submission)
        request_parts = bind_request_images(resolved, images)
        if submission.user_mask is not None:
            await run_non_abandonable_thread(self._validate_request_mask, resolved, request_parts)
        admission = self._own_operation(
            self._submit(actor_id, idempotency_key, resolved, request_parts)
        )
        if turn is not None:
            turn.carry(admission)
        return await asyncio.shield(admission)

    def _validate_request_mask(
        self, resolved: ResolvedSubmission, parts: tuple[bytes, ...]
    ) -> ValidatedUserMask:
        limits = self._edit_receiving_limits()
        envelope = self._edit_source_envelope
        if envelope is not None:
            if envelope.host_max_image_bytes is not None and any(
                len(data) > envelope.host_max_image_bytes for data in parts
            ):
                raise GenerationPipelineError("request_image_too_large", 413)
            if (
                envelope.host_max_request_bytes is not None
                and sum(len(data) for data in parts) > envelope.host_max_request_bytes
            ):
                raise GenerationPipelineError("generation_request_too_large", 413)
        try:
            source = read_encoded_image_header(
                parts[0], max_image_pixels=limits.request_image_max_pixels
            )
            require_single_frame_image(parts[0])
        except ImagePixelBoundError:
            raise GenerationPipelineError("request_image_too_large", 413) from None
        except ValueError:
            raise GenerationPipelineError("edit_source_invalid", 422) from None
        assert resolved.input_image is not None
        assert self._settings.request_images is not None
        if source.media_type != resolved.input_image.media_type:
            raise GenerationPipelineError("request_image_media_type_mismatch")
        long_side = self._settings.request_images.edit_source_long_side
        if long_side is not None and long_side != max(source.width, source.height):
            raise GenerationPipelineError("user_mask_source_resize", 422)
        try:
            mask = validate_user_mask(
                parts[-1],
                source_width=source.width,
                source_height=source.height,
                max_image_pixels=limits.request_image_max_pixels,
            )
        except UserMaskError as error:
            raise GenerationPipelineError(error.code, 422) from None
        if mask.editable_pixels == mask.width * mask.height:
            raise GenerationPipelineError("user_mask_full_canvas", 422)
        return mask

    async def _submit(
        self,
        actor_id: str,
        idempotency_key: str,
        resolved: ResolvedSubmission,
        request_images: tuple[bytes, ...],
    ) -> tuple[GenerationJob, bool]:
        digest = resolved.sha256()
        self._require_open()
        await self._reap_stranded()
        began = self._monotonic()
        try:
            prior = await self._replay(actor_id, idempotency_key, digest)
            if prior is not None:
                return prior, False
            try:
                utc_deadline(self._clock(), self._settings.deadlines.job_seconds)
            except OverflowError:
                raise GenerationPipelineError("job_deadline_unrepresentable") from None
            # New-job admission only: a replay of an existing job never meets the budget.
            await self._check_cloud_budget(resolved)
            self._require_open()
            began = self._monotonic()
            receipt, created = await self._db(
                self._queue.accept,
                job_id=new_job_id(),
                actor_id=actor_id,
                idempotency_key=idempotency_key,
                request_sha256=digest,
                config_sha256=self._config_sha256,
                parts=(_queued_request_part(idempotency_key, resolved), *request_images),
            )
        except GenerationPipelineError:
            raise
        except GenerationJobConflictError as error:
            raise GenerationPipelineError(error.code, 409) from None
        except ValueError:
            raise GenerationPipelineError("identifier_invalid") from None
        except Exception as error:
            raise self._admission_refusal(error, began) from error
        if created:
            self._pump.kick()
        return await self.get(actor_id, receipt.job_id), created

    async def _replay(self, actor_id: str, key: str, digest: str) -> GenerationJob | None:
        receipt = await asyncio.to_thread(self._queue.find, actor_id=actor_id, idempotency_key=key)
        if receipt is not None:
            if receipt.request_sha256 != digest:
                raise GenerationPipelineError("idempotency_key_reused", 409)
            return await self.get(actor_id, receipt.job_id)
        # A job admitted before the queue existed keeps its key in the store alone.
        return await asyncio.to_thread(
            self._store.lookup_replay,
            actor_id=actor_id,
            idempotency_key=key,
            request_sha256=digest,
            now=self._clock(),
        )

    def _admission_refusal(self, error: Exception, began: float) -> Exception:
        if isinstance(error, QueueError) and error.code in _REUSED_KEY_CODES:
            return GenerationPipelineError("idempotency_key_reused", 409)
        refusal = queue_refusal(
            error,
            queue_block="generation_pipeline.admission.queue",
            busy_setting="generation_pipeline.store.busy_timeout_ms",
            busy_timeout_ms=self._store.limits.busy_timeout_ms,
            waited_ms=round((self._monotonic() - began) * 1000),
        )
        if refusal is None:
            return error
        return GenerationPipelineError(
            refusal.code, refusal.status, detail=refusal.detail, fields=refusal.fields
        )

    # --- queries ---------------------------------------------------------------------

    async def get(self, actor_id: str, job_id: str) -> GenerationJob:
        # A foreign job answers exactly like an unknown one (404, no existence oracle). The
        # correction listener answers 403 for the same condition: a recorded PM decision.
        if job_id in self._stranded and not self._closing:
            await asyncio.shield(self._own_operation(self._reap_stranded()))
        return await asyncio.to_thread(self._read_job, actor_id, job_id)

    def _read_job(self, actor_id: str, job_id: str) -> GenerationJob:
        # The queue is read first: a job claimed in between then has its row below.
        place = self._place(actor_id, job_id)
        job = self._store.get_job(job_id)
        if job is None:
            if place is None:
                raise GenerationPipelineError("generation_job_not_found", 404)
            return _queued_view(place)
        if job.actor_id != actor_id:
            raise GenerationPipelineError("generation_job_not_found", 404)
        if place is not None and place.receipt.started_at is None:
            place = self._place(actor_id, job_id)
        if place is not None:
            place = place_of_row(place, ended=job.terminal)
        return replace(job, queue=place)

    def _place(self, actor_id: str, job_id: str) -> QueuePosition | None:
        try:
            return self._queue.position(job_id, actor_id=actor_id)
        except ValueError:
            return None  # No queue identifier, so no queued job of this actor.

    async def prompt_text_view(
        self, actor_id: str, job_id: str
    ) -> tuple[GenerationJob, PromptTexts | None]:
        """The job and its rewritten prompt text, or None once it is gone (decision 567).

        The owner check is :meth:`get`'s: a foreign job answers like an unknown one. The text is
        found on the live run or in the bounded hold of ended jobs; after eviction, expiry or a
        restart there is none, and nothing is invented in its place.
        """

        job = await self.get(actor_id, job_id)
        run = self._runs.get(job_id)
        if run is not None and run.prompt_texts is not None:
            return job, run.prompt_texts
        self._purge_held_texts()
        held = self._held_texts.get(job_id)
        return job, None if held is None else held.texts

    def _purge_held_texts(self) -> None:
        now = self._monotonic()
        for job_id in [key for key, item in self._held_texts.items() if item.expires_at <= now]:
            del self._held_texts[job_id]

    def _hold_prompt_texts(self, job_id: str, texts: PromptTexts) -> None:
        """Keep an ended job's text within the three admission bounds (oldest dropped first)."""

        admission = self._settings.admission
        self._purge_held_texts()
        self._held_texts.pop(job_id, None)
        if (
            admission.prompt_text_hold_entries < 1
            or admission.prompt_text_hold_seconds <= 0.0
            or texts.byte_size > admission.prompt_text_hold_bytes
        ):
            return
        self._held_texts[job_id] = _HeldTexts(
            texts, self._monotonic() + admission.prompt_text_hold_seconds
        )
        total = sum(item.texts.byte_size for item in self._held_texts.values())
        while self._held_texts and (
            len(self._held_texts) > admission.prompt_text_hold_entries
            or total > admission.prompt_text_hold_bytes
        ):
            oldest = next(iter(self._held_texts))
            total -= self._held_texts.pop(oldest).texts.byte_size

    async def cancel(self, actor_id: str, job_id: str) -> GenerationJob:
        """Request a cancel; the job ends ``cancelled`` unless another terminal state won."""

        self._require_open()
        await asyncio.shield(self._own_operation(self._request_cancel(actor_id, job_id)))
        # A manual choice or timer can own a conclusion without a runner task.
        concluding = self._concluding.get(job_id)
        if concluding is not None:
            await concluding.wait()
        owner = self._tasks.get(job_id)
        if owner is not None:
            await _await_unowned((owner,))
        return await self.get(actor_id, job_id)

    async def _request_cancel(self, actor_id: str, job_id: str) -> None:
        job = await self.get(actor_id, job_id)
        if job.terminal:
            raise GenerationPipelineError("job_already_terminal", 409)
        if job.queue is not None and job.queue.receipt.started_at is None:
            receipt = await self._db(self._queue.cancel_waiting, job_id, actor_id=actor_id)
            if receipt is not None and receipt.started_at is None:
                return  # It ended without ever starting.
        stored = await asyncio.to_thread(self._store.get_job, job_id)
        if stored is None or (job_id in self._unstarted and job_id not in self._unpublished):
            async with self._claim_lock:
                # A claim in progress has now either a runner or no work at all.
                claim = self._unstarted.get(job_id)
                if claim is not None:
                    await self._refuse_claim(
                        claim, GenerationJobState.CANCELLED, CANCELLED_BY_CALLER
                    )
                    return
        # A stored job takes the durable flag without waiting for any claim: publication reads it.
        async with self._owner_lock:
            cancelled = await self._db(self._store.request_cancel, job_id)
            if not cancelled.terminal:
                await self._signal_cancel(cancelled)

    async def _signal_cancel(self, job: GenerationJob) -> None:
        """Signal the current owner or settle its row while publication is fenced."""

        job_id = job.job_id
        run = self._runs.get(job_id)
        pending = self._pending.pop(job_id, None)
        restored = self._restored.pop(job_id, None)
        if restored is not None:
            if restored.timer is not None:
                restored.timer.cancel()
            await self._finalize(
                job_id,
                GenerationJobState.CANCELLED,
                "cancelled_by_caller",
                {**restored.record, "failure": "cancelled_by_caller"},
                epoch=_resumes_of(restored.record),
            )
        elif pending is not None:
            if pending.timer is not None:
                pending.timer.cancel()
            await self._finalize_incident(pending.run, failure=None, cancelled=True)
        elif run is not None and job_id in self._concluding:
            # A concluding job (its correction stage included, also the window before the
            # correction task exists) owns its terminal write: the cancel sets the flag the
            # stage checks, stops the correction task if there is one and waits below. The
            # generation result is already decided and is delivered beside the cancelled
            # correction; the owner task is never cancelled mid-conclusion.
            run.cancel.set()
            if run.correction_task is not None:
                run.correction_task.cancel()
        elif run is not None:
            run.cancel.set()
            task = self._tasks.get(job_id)
            if (
                task is not None
                and run.runner_started
                and not task.cancelling()
                and job_id not in self._finishing
            ):
                task.cancel()
        elif job_id not in self._unpublished and job_id not in self._concluding:
            await self._finalize_ownerless_cancel(job)

    async def _finalize_ownerless_cancel(self, job: GenerationJob) -> bool:
        return await self._finalize(
            job.job_id,
            GenerationJobState.CANCELLED,
            "cancelled_by_caller",
            {**job.record, "failure": "cancelled_by_caller"},
            epoch=_resumes_of(job.record),
        )

    async def select(self, actor_id: str, job_id: str, choice: object) -> GenerationJob:
        """Apply a manual choice (strict ``candidate_index``) to an ``awaiting_selection`` job."""

        job = await self.get(actor_id, job_id)
        self._require_open()
        if self._settings.acceptance.selection != "manual":
            raise GenerationPipelineError("manual_selection_not_enabled", 409)
        pending = self._pending.get(job_id)
        restored = self._restored.get(job_id)
        if job.state is not GenerationJobState.AWAITING_SELECTION or (
            pending is None and restored is None
        ):
            raise GenerationPipelineError("job_not_awaiting_selection", 409)
        if restored is not None:
            await self._select_restored(restored, choice)
            return await self.get(actor_id, job_id)
        assert pending is not None
        waited = self._monotonic() - pending.started
        try:
            selection = resolve_selection(
                pending.result,
                self._settings.acceptance,
                manual_choice=choice,
                waited_seconds=max(0.0, waited),
            )
        except GenerationAcceptanceError as error:
            code = str(error)
            status = 409 if code == "selection_deadline_expired" else 400
            raise GenerationPipelineError(code, status) from None
        if selection is None:
            raise GenerationPipelineError("selection_pending", 409)
        if self._pending.get(job_id) is not pending:
            raise GenerationPipelineError("job_already_terminal", 409)
        settlement = self._own_selection(job_id, self._settle_live(pending, selection))
        del self._pending[job_id]
        if pending.timer is not None:
            pending.timer.cancel()
        await asyncio.shield(settlement)
        return await self.get(actor_id, job_id)

    async def candidate_bytes(self, actor_id: str, job_id: str, index: int) -> tuple[bytes, str]:
        """Bytes (re-hashed) and media type of one candidate of a job that has a result."""

        job = await self.get(actor_id, job_id)
        if job.state not in _RESULT_STATES:
            raise GenerationPipelineError("job_has_no_result", 409)
        return await self._candidate_blob(job_id, index)

    async def _candidate_blob(self, job_id: str, index: int) -> tuple[bytes, str]:
        if type(index) is not int or index < 0:
            raise GenerationPipelineError("candidate_index_invalid", 400)
        try:
            data, artifact = await asyncio.to_thread(
                self._store.read_artifact, job_id, "candidate", index
            )
        except GenerationJobStoreError as error:
            raise GenerationPipelineError(
                error.code, 410 if "purged" in error.code else 404
            ) from None
        return data, artifact.media_type

    async def deliverable_bytes(self, actor_id: str, job_id: str) -> tuple[bytes, str]:
        """Bytes and media type of the image the job delivers (see :meth:`deliverable_image`)."""

        image = await self.deliverable_image(actor_id, job_id)
        return image.data, image.media_type

    async def deliverable_image(self, actor_id: str, job_id: str) -> GenerationDeliverableImage:
        """The image the job delivers with its label: the corrected image when the record
        names a correction, otherwise the selected generation candidate.

        The record is the only authority, and only the record written for the job's current
        state: bytes whose digest differs are refused, a label that contradicts the state
        (``passed`` outside ``completed``, ``awaiting_review`` outside a wait) is refused, so a
        client never receives an image or a label the job did not declare."""

        job = await self.get(actor_id, job_id)
        no_verdict = job.state in NO_VERDICT_STATES
        if job.state not in _RESULT_STATES and not no_verdict:
            raise GenerationPipelineError("job_has_no_result", 409)
        deliverable = deliverable_record(job)
        if deliverable is None:
            # A timed-out job that kept no image still has no result (its code is unchanged).
            raise GenerationPipelineError(
                "job_has_no_result"
                if job.state is GenerationJobState.TIMED_OUT
                else "job_has_no_deliverable",
                409,
            )
        digest = deliverable.get("sha256")
        index = deliverable.get("candidate_index")
        if (
            not isinstance(digest, str)
            or _DIGEST.fullmatch(digest) is None
            or type(index) is not int
        ):
            raise GenerationPipelineError("job_has_no_deliverable", 409)
        try:
            label = DeliverableLabel.from_record(deliverable)
        except ValueError:
            raise GenerationPipelineError("deliverable_record_invalid", 500) from None
        state_label = _LABEL_STATES.get(job.state)
        if label.is_pass != (state_label == "completed") or (
            label.label == LABEL_AWAITING_REVIEW
        ) != (state_label == "awaiting_selection"):
            raise GenerationPipelineError("deliverable_label_inconsistent", 500)
        if no_verdict and (
            label.label != LABEL_UNVERIFIED or deliverable.get("kind") != "generation"
        ):
            # A failed or recovered timed-out job delivers nothing but its own candidate,
            # labelled unverified.
            raise GenerationPipelineError("deliverable_label_inconsistent", 500)
        if deliverable.get("kind") == "generation":
            if no_verdict:
                data, media_type = await self._candidate_blob(job_id, index)
            else:
                data, media_type = await self.candidate_bytes(actor_id, job_id, index)
        else:
            correction_job_id = deliverable.get("correction_job_id")
            if (
                deliverable.get("kind") != "correction"
                or self._corrector is None
                or not isinstance(correction_job_id, str)
            ):
                raise GenerationPipelineError("job_has_no_deliverable", 409)
            try:
                data, media_type = await self._corrector.result_bytes(correction_job_id, digest)
            except Exception as error:
                logger.error(
                    "generation job %s deliverable failed: %s", job_id, type(error).__name__
                )
                raise GenerationPipelineError("deliverable_unavailable", 410) from None
        if hashlib.sha256(data).hexdigest() != digest:
            raise GenerationPipelineError("deliverable_digest_mismatch", 500)
        return GenerationDeliverableImage(data, media_type, digest, label)

    # --- runner ----------------------------------------------------------------------

    async def _db(self, function: Callable[..., T], /, *args: Any, **kwargs: Any) -> T:
        # A stage cancelled by shutdown must finish its store work before teardown.
        return await run_non_abandonable_thread(function, *args, **kwargs)

    async def _advance(
        self, run: _Run, state: GenerationJobState, update: Mapping[str, Any] | None = None
    ) -> None:
        """Write the stage or resumed evidence in the store's epoch-fenced transaction."""

        document = {**run.record, **(update or {})}
        if self._resume:
            document["caps_progress"] = sorted(run.caps)
        try:
            await self._db(
                self._store.advance_run,
                run.job_id,
                expected_resumes=run.resumes,
                to_state=state,
                record_update=document,
            )
        except KeyError as error:
            raise StageFailureError("job_missing") from error
        except GenerationJobConflictError as error:
            if error.code == "job_superseded":
                raise _SupersededError from None
            if error.code == "job_already_terminal":
                raise StageFailureError(error.code) from error
            raise

    async def _merge(self, run: _Run, update: Mapping[str, Any]) -> None:
        """Durable progress without a state change, fenced by the run's resume epoch."""

        try:
            await self._db(
                self._store.merge_record,
                run.job_id,
                expected_resumes=run.resumes,
                record_update=update,
            )
        except GenerationJobConflictError as error:
            if error.code == "job_superseded":
                raise _SupersededError from None
            raise
        # The terminal write replays ``run.record``: it must carry what is now durable.
        run.record.update(update)

    # --- resume (decisions 245, 246) --------------------------------------------------

    async def _store_request(
        self, job_id: str, resolved: ResolvedSubmission, images: tuple[bytes, ...]
    ) -> None:
        """Keep the request text and image bytes a resume re-runs from (policy ``resume``
        only; ``request_image`` ordinal = position in ``request_images()``). A request that
        cannot be stored is not an error of the job: a restart then ends it ``failed`` /
        ``resume_request_unavailable`` (or ``resume_request_image_unavailable``) instead of
        guessing the request. Written at resume epoch 0: no claim exists before the job is
        accepted, and a claimed job refuses these writes."""

        for ordinal, (image, payload) in enumerate(
            zip(resolved.request_images(), images, strict=True)
        ):
            try:
                await self._db(
                    self._store.add_artifact,
                    job_id,
                    "request_image",
                    ordinal,
                    payload,
                    media_type=image.media_type,
                    expected_resumes=0,
                )
            except Exception as error:
                logger.error(
                    "generation job %s request image not stored: %s",
                    job_id,
                    type(error).__name__,
                )
        data = encode_document(request_document(job_id, resolved.document()))
        try:
            await self._db(
                self._store.add_artifact,
                job_id,
                "request",
                0,
                data,
                media_type="application/json",
                expected_resumes=0,
            )
        except Exception as error:
            logger.error("generation job %s request not stored: %s", job_id, type(error).__name__)

    async def _put_artifact(
        self, run: _Run, kind: str, ordinal: int, data: bytes, **options: Any
    ) -> GenerationArtifact:
        """Store one artifact under the run's resume epoch: a run that a later resume
        superseded stops here, and its bytes are never indexed."""

        try:
            return await self._db(
                self._store.add_artifact,
                run.job_id,
                kind,
                ordinal,
                data,
                expected_resumes=run.resumes,
                **options,
            )
        except GenerationJobConflictError as error:
            if error.code == "job_superseded":
                raise _SupersededError from None
            if error.code == "job_already_terminal":
                raise StageFailureError("job_already_terminal") from None
            raise

    async def _store_stage_document(
        self, run: _Run, kind: str, document: Mapping[str, Any]
    ) -> None:
        """Store one stage document under the run's resume epoch and name it in the record,
        so a later epoch never overwrites (and never trusts anything but) what this one wrote.
        Best effort like the request: a missing document refuses the resume, never guesses."""

        data = encode_document(document)
        try:
            artifact = await self._put_artifact(
                run, kind, run.resumes, data, media_type="application/json"
            )
        except _SupersededError:
            raise
        except Exception as error:
            logger.error(
                "generation job %s %s not stored: %s", run.job_id, kind, type(error).__name__
            )
            return
        names = run.record.setdefault("resume_artifacts", {})
        names[kind] = {"ordinal": run.resumes, "sha256": artifact.sha256}

    def _apply_candidate_count(self, run: _Run, plan: PlanOutcome, *, resumed: bool) -> None:
        """Decision 929: the n the job generates with, once its trusted ledger is known.

        An unset n takes ``n.when_count_requirement`` when the trusted ledger has a COUNT row
        (an input-image edit never does); an explicit n is never raised. The result and its
        reason go into the record; a resume recomputes them from the re-verified plan and must
        find the stored ones. A raised n is checked against the deadline again (admission
        already checked the bound, so a refusal here means the profile changed under the job).
        """

        submission = run.submission
        count_requirement = (
            plan.ledger_trusted
            and submission.input_image is None
            and has_count_requirement(plan.ledger)
        )
        settings = self._settings
        try:
            n, reason = settings.candidate_count(
                submission.requested.n, count_requirement=count_requirement
            )
            if n > submission.n_bound:
                raise GenerationError("inference_setting_out_of_bounds", 400)
            if n != submission.n:
                generator = settings.select_generator(submission.generator_id)[1]
                calls = self._stages.plan_calls(submission.generator_id, n, submission.seed)
                check_deadline_feasible(
                    generator, n, len(calls), settings.deadlines.generation_seconds
                )
        except (GenerationError, ValueError) as error:
            if resumed:
                raise ResumeRefusedError(PLAN_UNAVAILABLE) from None
            raise StageFailureError(str(getattr(error, "code", "request_invalid"))) from None
        document = {"n": n, "reason": reason}
        if resumed and run.record.get(CANDIDATE_COUNT_RECORD_KEY) != document:
            raise ResumeRefusedError(PLAN_UNAVAILABLE)
        run.record[CANDIDATE_COUNT_RECORD_KEY] = document
        run.candidate_n = n

    async def _store_plan(self, run: _Run, plan: PlanOutcome) -> None:
        reply = None if plan.merged is None else plan.merged.call.reply
        intent = (
            reply.intent
            if self._settings.likeness.block_named_persons and reply is not None
            else None
        )
        counts = None if plan.count_receipt is None else asdict(plan.count_receipt)
        if counts is None:
            run.record.pop("prompt_count_receipt_sha256", None)
        else:
            run.record["prompt_count_receipt_sha256"] = hashlib.sha256(
                encode_document(counts)
            ).hexdigest()
        await self._store_stage_document(
            run,
            "plan",
            plan_document(
                run.job_id,
                ledger_json=plan.ledger.model_dump_json(),
                provider_id=plan.planner_provider_id,
                model_id=plan.planner_model_id,
                likeness_intent=None if intent is None else intent.model_dump(mode="json"),
                prompt_counts=counts,
            ),
        )

    async def _store_prompt(self, run: _Run, prompt: PromptOutcome) -> None:
        await self._store_stage_document(
            run,
            "prompt",
            prompt_document(
                run.job_id,
                generator_prompt=prompt.generator_prompt,
                enhanced_prompt=prompt.enhanced_prompt,
                send_references=prompt.send_references,
                cap_reasons=prompt.cap_reasons,
                enhancer_saw=prompt.enhancer_saw,
                lineage=prompt.lineage,
            ),
        )

    async def _save_progress(
        self,
        run: _Run,
        failed_seeds: Sequence[int],
        last_failure: str | None,
        extra: _Stored | None = None,
    ) -> None:
        """Make the generation progress durable. ``extra`` is a candidate whose bytes are
        about to be stored: its entry is written FIRST, so a crash between the two leaves an
        entry without bytes (dropped and re-generated), never bytes nobody accounts for."""

        stored = list(run.candidates)
        if extra is not None:
            stored.append(extra)
        entries: list[ProgressCandidate] = []
        for item in stored:
            if item.seed is None:
                raise StageFailureError("generator_output_invalid")
            entries.append(ProgressCandidate(item.index, item.seed, item.sha256))
        document = progress_document(entries, failed_seeds, last_failure, run.cloud_calls)
        update: dict[str, Any] = {"progress": document}
        # The charged-call records and the generator causes live only in ``run.record`` until
        # a terminal write; under ``resume`` a restart can end the run first, so every progress
        # save carries them (GEN-GEMINI-WIRING: a call that may have been charged stays on record).
        for key in _CALL_EVIDENCE_KEYS:
            if key in run.record:
                update[key] = run.record[key]
        await self._merge(run, update)

    async def _flush_record(self, run: _Run) -> None:
        """Make everything the stopped run holds durable, under its fence (policy ``resume``).

        A graceful stop writes no terminal record, so without this the open job would carry
        only what the last transition or progress save wrote. Best effort: a store error here
        costs only the in-memory delta (the dispatch marker in ``progress`` stays the durable
        proof of a hosted call), and a superseded run writes nothing.
        """

        # Only call evidence and the request bindings: a cap or licence collected by a stage the
        # restart re-runs belongs to that attempt, and a restored cap would taint the re-run.
        update: dict[str, Any] = {
            key: run.record[key]
            for key in (*_CALL_EVIDENCE_KEYS, "request", "escalation_job_id")
            if key in run.record
        }
        try:
            await asyncio.shield(self._merge(run, update))
        except _SupersededError:
            return
        except GenerationJobStoreError as error:
            logger.error(
                "generation job %s stop record not stored: %s", run.job_id, type(error).__name__
            )

    async def _resume_open_jobs(self) -> list[tuple[str, GenerationJobState, str]]:
        """Resume every open job in a resumable stage (policy ``resume``); returns the jobs
        that ended instead, as ``recover_interrupted`` does."""

        ended: list[tuple[str, GenerationJobState, str]] = []
        tried: set[str] = set()
        while not self._closing:
            jobs = await self._db(
                self._store.resumable_jobs,
                exclude=frozenset(tried | self._runs.keys() | self._unpublished),
            )
            if not jobs:
                return ended
            for job in jobs:
                tried.add(job.job_id)
                outcome = await self._resume_one(job)
                if outcome is not None:
                    ended.append(outcome)
        return ended

    async def _resume_one(self, job: GenerationJob) -> tuple[str, GenerationJobState, str] | None:
        try:
            async with self._owner_lock:
                if self._closing or job.job_id in self._unpublished or job.job_id in self._runs:
                    return None
                claim = await self._db(
                    self._store.claim_resume,
                    job.job_id,
                    expected_version=job.version,
                    now=self._clock(),
                    config_sha256=self._config_sha256,
                )
                if claim.terminal is None:
                    self._unpublished.add(job.job_id)
        except GenerationJobStoreError as error:
            # Another restart claimed it, a cancel or a terminal write moved it, or the store
            # is unreadable: in every case this process does not run it.
            logger.warning("generation job %s not resumed: %s", job.job_id, error.code)
            return None
        if claim.terminal is not None:
            return job.job_id, claim.terminal[0], claim.terminal[1]
        try:
            return await self._restore_claim(claim.job)
        finally:
            self._unpublished.discard(job.job_id)

    async def _restore_claim(
        self, claimed: GenerationJob
    ) -> tuple[str, GenerationJobState, str] | None:
        try:
            await self._restore_run(claimed)
            return None
        except ResumeRefusedError as error:
            reason = error.reason
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.error(
                "generation job %s resume failed: %s", claimed.job_id, type(error).__name__
            )
            reason = RESUME_FAILED
        # Q2: the claimed record names the candidates stored so far; a verified one is delivered.
        delivered = await self._db(self._store.failed_deliverable_update, claimed, reason)
        # Fenced by this claim's epoch: a claimant that a later claim superseded ends nothing
        # (the later one owns the job) and reports nothing as ended.
        async with self._owner_lock:
            current = await self._db(self._store.get_job, claimed.job_id)
            epoch = _resumes_of(claimed.record)
            if current is None or current.terminal or _resumes_of(current.record) != epoch:
                return None
            if current.cancel_requested:
                if await self._finalize_ownerless_cancel(current):
                    return await self._stored_end(claimed.job_id)
                return None
            if not await self._finalize(
                claimed.job_id,
                GenerationJobState.FAILED,
                reason,
                {**claimed.record, "failure": reason, "recovered": True, **delivered},
                epoch=epoch,
            ):
                return None
        return await self._stored_end(claimed.job_id)

    async def _restore_run(self, job: GenerationJob) -> None:
        """Re-verify every stored binding of a claimed job and start its runner.

        Fail closed: anything that does not re-verify raises :class:`ResumeRefusedError`
        and the job ends ``failed`` with that cause. Nothing is reused unverified: not a
        stored request, plan, prompt, candidate, bundle or reference, not the generator
        identity, and no lease or GPU residency of the dead process.
        """

        record = dict(job.record)
        epoch = _resumes_of(record)
        if epoch < 1 or job.state not in RESUMABLE_STATES:
            raise ResumeRefusedError(STATE_NOT_RESUMABLE)
        submission = await self._restore_submission(job)
        request_images = await self._restore_request_images(job.job_id, submission)
        # Set by ``submit`` in memory only and persisted by the first transition: a job that
        # stopped before it would otherwise end without them. Both are functions of the
        # request that just re-verified against the row digest.
        record.setdefault("request", submission.record_document())
        record.setdefault("escalation_job_id", job.job_id)
        stages = self._stages
        try:
            limits = stages.limits(submission.generator_id)
        except Exception:
            raise ResumeRefusedError(GENERATOR_UNAVAILABLE) from None
        recorded = record.get("generator_identity")
        if recorded is not None and recorded != dict(limits.identity):
            raise ResumeRefusedError(GENERATOR_CHANGED)
        restored_at = self._monotonic()
        seconds = (job.stored_deadline - self._clock()).total_seconds()
        run = _Run(
            job_id=job.job_id,
            submission=submission,
            deadline_monotonic=restored_at + seconds,
            record=record,
            resumes=epoch,
            request_images=request_images,
        )
        point = await self._resume_point(job, run, limits)
        if point.entry == "enhancing" and limits.cloud:
            # The hosted rights the dead process reserved are not carried over.
            raise ResumeRefusedError(CLOUD_RIGHTS_UNAVAILABLE)
        await self._publish_runner(run, point)

    async def _restore_request_images(
        self, job_id: str, resolved: ResolvedSubmission
    ) -> tuple[bytes, ...]:
        """The stored bytes of every declared request image, re-hashed by the store and
        required to be the declared digest and media type at the declared position."""

        images: list[bytes] = []
        for ordinal, image in enumerate(resolved.request_images()):
            try:
                data, artifact = await self._db(
                    self._store.read_artifact, job_id, "request_image", ordinal
                )
            except GenerationJobStoreError:
                raise ResumeRefusedError(REQUEST_IMAGE_UNAVAILABLE) from None
            if (artifact.sha256, artifact.media_type) != (image.sha256, image.media_type):
                raise ResumeRefusedError(REQUEST_IMAGE_UNAVAILABLE)
            images.append(data)
        return tuple(images)

    async def _restore_submission(self, job: GenerationJob) -> ResolvedSubmission:
        try:
            data, _artifact = await self._db(self._store.read_artifact, job.job_id, "request", 0)
        except GenerationJobStoreError:
            raise ResumeRefusedError(REQUEST_UNAVAILABLE) from None
        fields = parse_request(decode_request(data, job_id=job.job_id))
        try:
            resolved = self._resolve(submission_from_document(fields))
        except GenerationPipelineError:
            raise ResumeRefusedError(REQUEST_UNAVAILABLE) from None
        # The row's digest was computed at admission from the resolved request: a stored
        # request that does not hash to it is not the request this job was admitted with.
        if resolved.sha256() != job.request_sha256 or resolved.document() != fields:
            raise ResumeRefusedError(REQUEST_UNAVAILABLE)
        return resolved

    async def _stored_document(
        self, job: GenerationJob, kind: str, *, schema: str | tuple[str, ...], reason: str
    ) -> dict[str, Any]:
        names = job.record.get("resume_artifacts")
        entry = names.get(kind) if isinstance(names, Mapping) else None
        if not isinstance(entry, Mapping):
            raise ResumeRefusedError(reason)
        ordinal, digest = entry.get("ordinal"), entry.get("sha256")
        if type(ordinal) is not int or ordinal < 0 or not isinstance(digest, str):
            raise ResumeRefusedError(reason)
        try:
            data, artifact = await self._db(self._store.read_artifact, job.job_id, kind, ordinal)
        except GenerationJobStoreError:
            raise ResumeRefusedError(reason) from None
        if artifact.sha256 != digest:
            raise ResumeRefusedError(reason)
        return decode_document(data, schema=schema, job_id=job.job_id, reason=reason)

    async def _resume_point(
        self, job: GenerationJob, run: _Run, limits: GeneratorLimits
    ) -> _ResumePoint:
        """The stage a claimed job re-enters and the re-verified evidence it starts from."""

        record = run.record
        state = job.state
        if _ORIGINAL_PROMPT_DISPATCH in record:
            # The preceding process may already have sent the prompt. This path has no plan
            # that can be safely resumed and may never redispatch or advance to verification.
            raise ResumeRefusedError("resume_original_prompt_dispatch_interrupted")
        if state in {
            GenerationJobState.ACCEPTED,
            GenerationJobState.PLANNING,
            GenerationJobState.RETRIEVING,
        }:
            # Re-planned from the request. Retrieval is only reused as a whole bundle that the
            # record names (written when ENHANCING began); leftovers of an interrupted
            # retrieval are never mixed into a new one.
            for kind in ("bundle", "service_bundle", "reference"):
                if await self._db(self._store.artifacts, job.job_id, kind):
                    raise ResumeRefusedError(RETRIEVAL_PARTIAL)
            return _ResumePoint("planning")
        plan, stored_ledger_digest = await self._restore_plan(job, run)
        # Decision 929: replay the stored n before the progress check reads the planned seeds.
        self._apply_candidate_count(run, plan, resumed=True)
        bundle, images = await self._restore_bundle(job, plan, stored_ledger_digest)
        caps = _stored_caps(record.get("caps_progress"))
        if state is GenerationJobState.ENHANCING:
            return _ResumePoint(
                "enhancing", plan=plan, bundle=bundle, images=images, caps=caps, cloud=limits.cloud
            )
        document = await self._stored_document(
            job, "prompt", schema=PROMPT_SCHEMA, reason=PROMPT_UNAVAILABLE
        )
        prompt = self._restore_prompt(job, document, bundle)
        failed, last = await self._restore_progress(job, run, state)
        entry = "generating" if state is GenerationJobState.GENERATING else "verifying"
        return _ResumePoint(
            entry,
            plan=plan,
            bundle=bundle,
            images=images,
            prompt=prompt,
            caps=caps,
            failed_seeds=failed,
            last_failure=last,
            cloud=limits.cloud,
        )

    async def _restore_plan(self, job: GenerationJob, run: _Run) -> tuple[PlanOutcome, str]:
        document = await self._stored_document(
            job,
            "plan",
            schema=(PLAN_SCHEMA, PLAN_INTENT_SCHEMA, PLAN_COUNT_SCHEMA),
            reason=PLAN_UNAVAILABLE,
        )
        ledger_json, provider, model = parse_plan(document)
        try:
            ledger = validate_json_bounded(
                RequirementLedger, ledger_json.encode("utf-8"), max_depth=MAX_STORED_JSON_DEPTH
            )
        except ValueError:
            raise ResumeRefusedError(PLAN_UNAVAILABLE) from None
        record = run.record
        planner = record.get("planner")
        ledger_digest = (
            historical_ledger_sha256(ledger_json)
            if ledger.has_untyped_model_negative
            else ledger.sha256
        )
        if (
            ledger_digest != record.get("ledger_sha256")
            or ledger.original_prompt_sha256 != record.get("original_prompt_sha256")
            or not isinstance(planner, Mapping)
            or planner.get("provider_id") != provider
            or planner.get("model_id") != model
            or ledger.enhanced_prompt_id is not None
        ):
            raise ResumeRefusedError(PLAN_UNAVAILABLE)
        intent = None
        if (
            document["schema"] in {PLAN_INTENT_SCHEMA, PLAN_COUNT_SCHEMA}
            and "likeness_intent" in document
        ):
            try:
                intent = validate_intent_reading(document["likeness_intent"], run.submission.prompt)
            except MergedReplyError:
                raise ResumeRefusedError(PLAN_UNAVAILABLE) from None
        receipt = None
        count_digest = record.get("prompt_count_receipt_sha256")
        has_counts = document["schema"] == PLAN_COUNT_SCHEMA
        if has_counts != ("prompt_count_receipt_sha256" in record):
            raise ResumeRefusedError(PLAN_UNAVAILABLE)
        if has_counts:
            from pydantic import TypeAdapter

            stored_counts = document["prompt_counts"]
            try:
                receipt = TypeAdapter(CountReaderReceipt).validate_python(stored_counts)
            except ValueError:
                raise ResumeRefusedError(PLAN_UNAVAILABLE) from None
            if (
                count_digest != hashlib.sha256(encode_document(stored_counts)).hexdigest()
                or receipt.job_id != run.job_id
                or receipt.ledger_sha256 != ledger.sha256
                or hashlib.sha256(run.submission.prompt.encode()).hexdigest()
                != ledger.original_prompt_sha256
                or any(
                    item.prompt_sha256 != ledger.original_prompt_sha256 for item in receipt.verdicts
                )
            ):
                raise ResumeRefusedError(PLAN_UNAVAILABLE)
            run.count_receipt = receipt
        planner_stop = record.get(_PLANNER_STOP)
        if planner_stop is not None and not (
            planner_stop == PLANNER_STOP_UNUSABLE_REPLY
            and self._unusable_reply_dispatch(run.submission)
            and edit_reply_unusable(
                ledger, original_prompt_envelope(run.job_id, run.submission.prompt)
            )
        ):
            raise ResumeRefusedError(PLAN_UNAVAILABLE)
        # The keyword set only feeds retrieval, which is never re-run from here on.
        return (
            PlanOutcome(
                ledger=ledger,
                keyword_set=None,
                planner_provider_id=provider,
                planner_model_id=model,
                restored_likeness_intent=intent,
                count_receipt=receipt,
                planner_stop=planner_stop,
            ),
            ledger_digest,
        )

    async def _restore_bundle(
        self, job: GenerationJob, plan: PlanOutcome, stored_ledger_digest: str
    ) -> tuple[GenerationReferenceBundle | None, Mapping[str, bytes]]:
        retrieval = job.record.get("retrieval")
        if not isinstance(retrieval, Mapping):
            raise ResumeRefusedError(RETRIEVAL_UNAVAILABLE)
        if "bundle_sha256" not in retrieval:
            # Text-only by the record's own account (off, skipped, unavailable): nothing stored.
            stray = await self._db(self._store.artifacts, job.job_id, "bundle")
            if retrieval.get("status") not in {"off", "skipped", "unavailable"} or stray:
                raise ResumeRefusedError(RETRIEVAL_UNAVAILABLE)
            return None, {}
        try:
            bundle = await self._db(read_verified_bundle, self._store, job.job_id)
        except (GenerationJobStoreError, ValueError):
            raise ResumeRefusedError(RETRIEVAL_UNAVAILABLE) from None
        if bundle.original_prompt_sha256 != plan.ledger.original_prompt_sha256 or (
            # Only caller-enhanced keywords bind the combined digest of both ledgers.
            bundle.enhanced_keywords_source != "caller_enhanced"
            and bundle.ledger_sha256 != stored_ledger_digest
        ):
            raise ResumeRefusedError(RETRIEVAL_UNAVAILABLE)
        record = bundle.reference_verification
        if (
            self._settings.retrieval.reference_verification.mode != "off"
            and bundle.references
            and (record is None or record.status != "verified")
        ):
            # A config change already refuses the resume (``config_changed``); this keeps a
            # bundle frozen without verification from ever sending references under mode on.
            raise ResumeRefusedError(REFERENCE_VERIFICATION_MISSING)
        if bundle.expires_at is not None and bundle.expires_at <= self._clock():
            raise ResumeRefusedError(RETRIEVAL_EXPIRED)
        settings = self._settings.retrieval
        if (
            settings.catalogue_required
            and any(keyword.status == "request" for keyword in bundle.keywords)
            and not bundle.catalogue_selection
        ):
            raise ResumeRefusedError(RETRIEVAL_UNAVAILABLE)
        stages = retrieval.get("stages")
        selection = settings.concept_selection
        batch = selection is not None and selection.batch is not None
        if batch and selection is not None:
            raw = job.record.get("concept_selection")
            if not isinstance(stages, Mapping) or not isinstance(raw, Mapping):
                raise ResumeRefusedError(RETRIEVAL_UNAVAILABLE)
            try:
                if raw != {"status": "skipped", "reason": "ledger_untrusted"}:
                    saved = parse_concept_selection_record(raw)
                    if isinstance(saved, ConceptSelectionRecord) and (
                        saved.batch != selection.batch
                        or saved.prompt_sha256 != selection.prompt_sha256
                    ):
                        raise ValueError("stored selection policy mismatch")
                digest = selection_record_sha256(raw)
            except (TypeError, ValueError):
                raise ResumeRefusedError(RETRIEVAL_UNAVAILABLE) from None
            if stages.get(BATCH_RECORD_DIGEST) != digest:
                raise ResumeRefusedError(RETRIEVAL_UNAVAILABLE)
        if (
            batch
            or (
                bundle.references
                and (
                    stages is not None
                    or selection is not None
                    or settings.refill_reserve_per_keyword
                )
            )
        ) and not valid_reference_stage_record(
            stages,
            job_id=job.job_id,
            profile_sha256=self._config_sha256,
            bundle_sha256=bundle.sha256,
        ):
            raise ResumeRefusedError(RETRIEVAL_UNAVAILABLE)
        images: dict[str, bytes] = {}
        for reference in bundle.references:
            try:
                data, _artifact = await self._db(
                    self._store.read_artifact, job.job_id, "reference", reference.roster_index - 1
                )
            except GenerationArtifactError as error:
                raise ResumeRefusedError(
                    RETRIEVAL_EXPIRED if error.code == "artifact_purged" else RETRIEVAL_UNAVAILABLE
                ) from None
            except GenerationJobStoreError:
                raise ResumeRefusedError(RETRIEVAL_UNAVAILABLE) from None
            if hashlib.sha256(data).hexdigest() != reference.blob_id:
                raise ResumeRefusedError(RETRIEVAL_UNAVAILABLE)
            images[reference.blob_id] = data
        return bundle, images

    @staticmethod
    def _restore_prompt(
        job: GenerationJob, document: Mapping[str, Any], bundle: GenerationReferenceBundle | None
    ) -> PromptOutcome:
        prompt = PromptOutcome(**parse_prompt(document))
        stored = job.record.get("prompt")
        references = () if bundle is None else bundle.references
        enhanced = None if prompt.enhanced_prompt is None else _sha256_text(prompt.enhanced_prompt)
        if (
            not isinstance(stored, Mapping)
            or stored.get("generator_prompt_sha256") != _sha256_text(prompt.generator_prompt)
            or stored.get("enhanced_prompt_sha256") != enhanced
            or stored.get("send_references") != (prompt.send_references and bool(references))
            or stored.get("lineage") != dict(prompt.lineage)
        ):
            raise ResumeRefusedError(PROMPT_UNAVAILABLE)
        # b1fix A4: a stored text must hash to its digest and equal the restored prompt.
        try:
            texts = recorded_prompt_texts(stored)
        except GenerationPipelineError:
            raise ResumeRefusedError(PROMPT_UNAVAILABLE) from None
        if texts.get("generator_prompt_text", prompt.generator_prompt) != prompt.generator_prompt:
            raise ResumeRefusedError(PROMPT_UNAVAILABLE)
        return prompt

    async def _restore_progress(
        self, job: GenerationJob, run: _Run, state: GenerationJobState
    ) -> tuple[tuple[int, ...], str | None]:
        """Reload the candidates of a generation that was interrupted (decision 246 a) into
        ``run`` and return its failed seeds and last failure.

        Each candidate must re-hash to the digest in the progress document. The progress
        entry is written before the bytes, so the last entry may have none (dropped and
        re-generated); a missing entry anywhere else, a purged or altered artifact, or an
        artifact the progress does not account for refuses the resume.
        """

        value = job.record.get("progress")
        if value is None and state is GenerationJobState.GENERATING:
            progress = Progress((), (), None, ())
        else:
            progress = parse_progress(value)
        submission = run.submission
        planned = {
            seed
            for call in self._stages.plan_calls(submission.generator_id, run.n, submission.seed)
            for seed in range(call.seed, call.seed + call.n)
        }
        accounted = {item.seed for item in progress.candidates} | set(progress.failed_seeds)
        if not accounted <= planned:
            raise ResumeRefusedError(PROGRESS_UNREADABLE)
        kept: list[_Stored] = []
        last_index = len(progress.candidates) - 1
        for item in progress.candidates:
            try:
                data, _artifact = await self._db(
                    self._store.read_artifact, job.job_id, "candidate", item.index
                )
            except GenerationArtifactError as error:
                if error.code == "artifact_unknown" and item.index == last_index:
                    break
                raise ResumeRefusedError(
                    CANDIDATE_TAMPERED
                    if error.code == "artifact_tampered"
                    else CANDIDATE_UNAVAILABLE
                ) from None
            except GenerationJobStoreError:
                raise ResumeRefusedError(CANDIDATE_UNAVAILABLE) from None
            if hashlib.sha256(data).hexdigest() != item.sha256:
                raise ResumeRefusedError(CANDIDATE_TAMPERED)
            kept.append(_Stored(item.index, item.seed, item.sha256, data))
        listed = await self._db(self._store.artifacts, job.job_id, "candidate")
        if [item.ordinal for item in listed] != list(range(len(kept))):
            raise ResumeRefusedError(CANDIDATE_TAMPERED)
        if state is GenerationJobState.VERIFYING and (
            not kept
            or len(kept) != len(progress.candidates)
            or planned - {item.seed for item in kept} - set(progress.failed_seeds)
        ):
            raise ResumeRefusedError(PROGRESS_UNREADABLE)
        run.candidates.extend(kept)
        run.cloud_calls.extend(dict(item) for item in progress.cloud_calls)
        return progress.failed_seeds, progress.last_failure

    def _remaining(self, run: _Run) -> float:
        return run.deadline_monotonic - self._monotonic()

    @asynccontextmanager
    async def _job_slot(self, run: _Run) -> AsyncIterator[None]:
        remaining = self._remaining(run)
        if remaining <= 0:
            raise _DeadlineExceededError
        acquired = False
        try:
            scope = asyncio.timeout(remaining)
            try:
                async with scope:
                    await self._slots.acquire()
                    acquired = True
            except TimeoutError:
                if scope.expired():
                    raise _DeadlineExceededError from None
                raise
            if self._remaining(run) <= 0:
                raise _DeadlineExceededError
            yield
        finally:
            if acquired:
                self._slots.release()

    async def _check_stage_admission(self, run: _Run) -> None:
        """Order admission against the cancel commit after the last resource wait.

        Callers enter the callback in the same task without a scheduling point after this
        check. Releasing the lock is synchronous, so it never covers callback execution.
        """

        async with self._owner_lock:
            current = await self._db(self._store.get_job, run.job_id)
            if current is None:
                raise StageFailureError("job_missing")
            if current.terminal or _resumes_of(current.record) != run.resumes:
                raise _SupersededError
            if current.cancel_requested or run.cancel.is_set():
                run.cancel.set()
                raise asyncio.CancelledError
            if self._closing:
                run.shutdown = True
                raise asyncio.CancelledError

    def _durably_stopped(self, run: _Run) -> bool:
        """The store's answer inside a paid stage, for ``StageContext.stopped``. It blocks.

        A job that is cancelled, over, owned by a later run or unreadable pays nothing more.
        """

        if run.cancel.is_set():
            return True
        try:
            current = self._store.get_job(run.job_id)
        except Exception as error:
            logger.error("generation job %s state unread: %s", run.job_id, type(error).__name__)
            return True
        return (
            current is None
            or current.terminal
            or current.cancel_requested
            or _resumes_of(current.record) != run.resumes
        )

    async def _stage(
        self,
        run: _Run,
        name: str,
        seconds: float,
        call: Callable[[], Awaitable[T]],
        *,
        heavy: bool,
    ) -> T:
        """Run one stage; two different events can end it early (F1).

        The OUTER scope is the job deadline (what remains of ``job_seconds``, expiry ``>=``)
        and covers the wait for a heavy slot: its expiry is :class:`_DeadlineExceededError`.
        The INNER scope is the stage's own seconds and starts only once the stage runs: its
        expiry, like a client's own ``TimeoutError``, is :class:`_StageOverrunError`, which
        each stage maps to its own failure rule. If both fire at once the job deadline wins.
        """

        remaining = self._remaining(run)
        if remaining <= 0:
            raise _DeadlineExceededError
        started = self._monotonic()
        entry: dict[str, Any] = {"stage": name, "queued_at": started, "started_at": None}
        run.timeline.append(entry)
        job_scope: asyncio.Timeout | None = None
        try:
            async with asyncio.timeout(remaining) as job_scope:
                if heavy:
                    async with self._heavy.slot(_HEAVY_PRIORITY.get(name, _DEFAULT_PRIORITY)):
                        await self._check_stage_admission(run)
                        entry["started_at"] = self._monotonic()
                        return await self._within_stage(name, seconds, call)
                await self._check_stage_admission(run)
                entry["started_at"] = self._monotonic()
                return await self._within_stage(name, seconds, call)
        except TimeoutError:
            if job_scope is not None and job_scope.expired():
                raise _DeadlineExceededError from None
            raise _StageOverrunError(name) from None
        except _StageOverrunError:
            entry["overrun"] = True
            raise
        finally:
            entry["finished_at"] = self._monotonic()

    @staticmethod
    async def _within_stage(name: str, seconds: float, call: Callable[[], Awaitable[T]]) -> T:
        try:
            delay = float(seconds)
        except OverflowError:
            # asyncio adds the duration to its floating-point clock. Preserve every
            # representable logical timeout, bounding only values it cannot convert.
            delay = bounded_wait(seconds)
        try:
            async with asyncio.timeout(delay):
                return await call()
        except TimeoutError:
            raise _StageOverrunError(name) from None

    @staticmethod
    async def _blocking(stop: threading.Event, function: Callable[[], T]) -> T:
        """Run a blocking call in a thread and never abandon it: when this await is cancelled
        (job cancel, job deadline or a stage overrun) the call's own ``stop`` flag is set and
        the thread is awaited (its client has its own bound). The flag belongs to this call
        only, so one stage's overrun never reads as a job cancel in a later stage."""

        task = asyncio.ensure_future(asyncio.to_thread(function))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # Only our own await was cancelled; the thread's own exceptions propagate
            # unchanged and must not look like a cancel.
            stop.set()
            with suppress(asyncio.CancelledError, Exception):
                await wait_non_abandonable_task(task)
            raise

    async def _run(self, run: _Run, resume: _ResumePoint | None = None) -> None:
        """The runner task of a job: it stays registered in ``_tasks`` until the very end
        (stage release and terminal write included), so ``cancel`` returns only once this
        runner has ended and its terminal state is written."""

        run.runner_started = True
        try:
            await self._run_job(run, resume)
        finally:
            self._tasks.pop(run.job_id, None)
            self._finishing.discard(run.job_id)

    async def _run_job(self, run: _Run, resume: _ResumePoint | None = None) -> None:
        failure: str | None = None
        unverified: str | None = None
        review: str | None = None
        cancelled = False
        superseded = False
        try:
            if run.cancel.is_set() or run.shutdown:
                raise asyncio.CancelledError
            async with self._job_slot(run):
                await self._check_stage_admission(run)
                if resume is not None:
                    try:
                        await self._stages.resume_job(run.job_id)
                    except Exception as error:
                        # A failed exemption leaves the existing per-job call cap in force.
                        logger.error(
                            "generation job %s resume hook failed: %s",
                            run.job_id,
                            type(error).__name__,
                        )
                    await self._check_stage_admission(run)
                from .model_text_reader import bound_model_text_job

                with bound_model_text_job(
                    request_id=run.job_id,
                    request_sha256=hashlib.sha256(
                        run.submission.prompt.encode("utf-8")
                    ).hexdigest(),
                    allow_cloud=run.submission.allow_cloud,
                    cancelled=run.cancel.is_set,
                    remaining_seconds=lambda: self._remaining(run),
                    replay=run.resumes > 0,
                    generation=True,
                    mode="edit" if run.submission.input_image is not None else "generate",
                ):
                    await self._execute(run, resume)
            return
        except _SupersededError:
            superseded = True
        except asyncio.CancelledError:
            cancelled = run.cancel.is_set() or not run.shutdown
        except _DeadlineExceededError:
            run.deadline_hit = True
            run.caps.add(CAP_DEADLINE)
        except _UnverifiedError as error:
            unverified = error.reason
        except StageReviewError as error:
            review = error.code
            if error.evidence is not None:
                run.record[IMAGE_READING_RECORD_KEY] = error.evidence
        except _StageOverrunError as error:
            # A stage with no softer rule of its own: failed, never timed out (F1).
            failure = f"{error.stage}_timeout"
        except StageFailureError as error:
            failure = error.code
            if error.evidence is not None:
                run.record["failure_evidence"] = error.evidence
        except GenerationAcceptanceError as error:
            failure = "acceptance_binding_error"
            run.record["acceptance_error"] = str(error)[:128]
        except GenerationError as error:
            failure = "generator_failed"
            run.record["generator_error"] = error.code
        except GenerationJobStoreError as error:
            failure = "store_failed"
            run.record["store_error"] = error.code
        except Exception as error:
            # Allowlist: nothing unmapped can yield a pass. Only the type is logged; the
            # text of an exception may carry prompt or path content.
            logger.error("generation job %s failed: %s", run.job_id, type(error).__name__)
            failure = "internal_error"
        finally:
            # From here the runner only releases and writes its terminal state: ``cancel`` and
            # ``aclose`` no longer cancel it (``_run`` clears the marker at the very end).
            self._finishing.add(run.job_id)
            with suppress(Exception):
                await asyncio.shield(self._stages.release(run.job_id))
        if superseded:
            # A later resume owns the job: nothing this run holds may be written.
            self._runs.pop(run.job_id, None)
            return
        if (
            self._resume
            and run.shutdown
            and not cancelled
            and failure is None
            and unverified is None
            and review is None
            and not run.deadline_hit
            and run.job_id not in self._concluding
        ):
            # Policy ``resume``: a graceful stop leaves the job open exactly like a crash, so
            # the next start resumes it (a correction in flight is ended by its own path). The
            # evidence this run holds is made durable first, as the ``fail`` path does at its
            # terminal write.
            await self._flush_record(run)
            return
        if self._pending.get(run.job_id) is None:
            if (
                run.original_prompt_transport_attempts is not None
                and run.original_prompt_dispatch is not None
            ):
                run.record[_ORIGINAL_PROMPT_DISPATCH] = {
                    **run.original_prompt_dispatch,
                    "transport_attempts": run.original_prompt_transport_attempts,
                }
            await self._finalize_incident(
                run,
                failure=failure,
                cancelled=cancelled,
                deadline=run.deadline_hit,
                unverified=unverified,
                review=review,
            )

    async def _execute(self, run: _Run, resume: _ResumePoint | None = None) -> None:
        settings = self._settings
        deadlines = settings.deadlines
        submission = run.submission
        stages = self._stages
        generator_limits = (
            stages.limits(submission.generator_id) if submission.input_image is None else None
        )
        limits = self._edit_receiving_limits() if generator_limits is None else generator_limits
        if generator_limits is not None:
            run.record["generator_identity"] = dict(generator_limits.identity)
            run.record["generator_route"] = "cloud" if generator_limits.cloud else "self_hosted"

        entry = "planning" if resume is None else resume.entry
        plan: PlanOutcome
        bundle: GenerationReferenceBundle | None = None
        images: Mapping[str, bytes] = {}
        if resume is not None and resume.plan is not None:
            # Resumed past retrieval: the plan, bundle and caps are the re-verified stored ones.
            await self._preflight_request_images(run, limits)
            context = run.context()
            plan = resume.plan
            bundle = resume.bundle
            images = resume.images
            trusted = plan.ledger_trusted
            run.caps.update(resume.caps)
            self._require_likeness_intent(plan)
        else:
            await self._advance(run, GenerationJobState.PLANNING)
            run.unusable_reply_dispatch = self._unusable_reply_dispatch(submission)
            try:
                plan = await self._stage(
                    run,
                    "planning",
                    deadlines.planning_seconds,
                    lambda: self._plan_with_request_images(run, limits),
                    heavy=True,
                )
            except _StageOverrunError:
                # No ledger exists, so nothing can be verified. Decision 1050 A3 admits the
                # original prompt only when the overrun interrupted this job's own local
                # planner call, behind its own switch; otherwise failed (F1).
                if not (
                    settings.dispatch_original_on_planner_unavailable
                    and self._stages.planner_overrun_admits_original(run.job_id)
                ):
                    raise StageFailureError("planning_timeout") from None
                await self._generate_after_payload_rejection(
                    run,
                    generator_limits,
                    reason=PLANNER_UNAVAILABLE,
                    dispatch={
                        "cause": DISPATCH_CAUSE_PLANNING_TIMEOUT,
                        "route": DISPATCH_ROUTE_STANDALONE_LOCAL,
                        "proof": DISPATCH_PROOF_INTERRUPTED,
                    },
                )
            except OriginalPromptAdmittedError as error:
                if not self._original_dispatch_enabled(error.code) or not error.evidence:
                    raise
                run.record["failure_evidence"] = error.evidence
                await self._generate_after_payload_rejection(
                    run, generator_limits, reason=error.code, dispatch=error.dispatch
                )
            except StageFailureError as error:
                if error.code != PLANNER_UNAVAILABLE:
                    raise
                if error.evidence is not None:
                    run.record["failure_evidence"] = error.evidence
                if settings.likeness.block_named_persons:
                    raise StageReviewError(LIKENESS_UNVERIFIED_CODE) from None
                await self._generate_without_planner(run, generator_limits)
            context = run.context()
            if plan.ledger.enhanced_prompt_id is not None:
                raise StageFailureError("ledger_binding_mismatch")
            # A plan whose concept evidence has no complete identity is untrusted too.
            trusted = plan.ledger_trusted
            run.record["ledger_sha256"] = plan.ledger.sha256
            run.record["original_prompt_sha256"] = plan.ledger.original_prompt_sha256
            run.record["planner"] = {
                "provider_id": plan.planner_provider_id,
                "model_id": plan.planner_model_id,
            }
            if plan.evidence is not None:
                run.record["planner_evidence"] = dict(plan.evidence)
                # Decision 296e: who authored the final ledger and, if untrusted, why.
                run.record["planner_attribution"] = plan.evidence.get("attribution")
            if plan.planner_stop is not None:
                run.record[_PLANNER_STOP] = plan.planner_stop
            if plan.image_reading is not None:
                run.record[IMAGE_READING_RECORD_KEY] = dict(plan.image_reading)
            if plan.merged is not None:
                # R3-MERGED-VLM: the stage observation (closed codes, counts, seconds) and the
                # received reply texts the evidence digests name (purged with the prompts).
                run.record[MERGED_RECORD_KEY] = plan.merged.record()
                for ordinal, reply in enumerate(plan.merged.call.replies):
                    if not reply.content:
                        continue
                    await self._put_artifact(
                        run,
                        "merged_reply",
                        ordinal,
                        reply.content.encode("utf-8"),
                        media_type="application/json",
                    )
            self._require_likeness_intent(plan)
            if not trusted:
                run.caps.add("ledger_untrusted")
            plan = await self._judge_before_selection(run, plan)
            if plan.keyword_set is not None:
                run.caps.update(plan.keyword_set.cap_reasons)
            self._apply_candidate_count(run, plan, resumed=False)
            if self._resume:
                await self._store_plan(run, plan)
            run.count_receipt = plan.count_receipt

            await self._advance(run, GenerationJobState.RETRIEVING)
            if not trusted and plan.untrusted is None:
                run.record["retrieval"] = {"status": "skipped", "reason": "ledger_untrusted"}
            elif plan.untrusted is not None and plan.untrusted.refusal is not None:
                # Decision 531: the prompt cannot be segmented within the profile limits. No
                # reference is searched, and the shortfall is visible (S25), never a silent zero.
                run.record["retrieval"] = {
                    "status": "unavailable",
                    "cause": plan.untrusted.refusal,
                    "ledger_mode": LEDGER_MODE,
                }
                run.caps.add(CAP_RETRIEVAL_UNAVAILABLE)
            elif settings.retrieval.mode == "off" or plan.keyword_set is None:
                run.record["retrieval"] = {"status": "off"}
            else:
                # The user's own references take places of the receiving route's limit first.
                taken = len(submission.user_references or ())
                bundle, images = await self._retrieve_with_route_a(
                    run, plan, max(0, limits.reference_limit - taken), context
                )

        kb_references: tuple[GenerationReferenceRecord, ...] = (
            () if bundle is None else bundle.references
        )
        # Rebind the durable freeze on both fresh and resumed jobs. Missing optional cloud
        # authority does not invalidate the local allocation or require another retrieval.
        service_bytes = None
        if (
            submission.allow_cloud
            and self._cloud_authorized
            and bundle is not None
            and bundle.service_bundle_sha256 is not None
        ):
            with suppress(GenerationArtifactError, GenerationJobStoreError):
                service_bytes, _ = await self._db(
                    self._store.read_artifact, run.job_id, "service_bundle", 0
                )
        run.media_authority = self._media_authority(run, bundle, service_bytes, kb_references)
        context = run.context()
        previous_payload = run.record.get("reference_payload")
        run.record["reference_payload"] = _generation_reference_payload(bundle, run.record)
        if isinstance(previous_payload, Mapping):
            for key in ("sent", "user_sent", "wire_sent", "reserve_used", "dispatches"):
                if key in {"sent", "reserve_used"} and "wire_sent" not in previous_payload:
                    # The older count combined user and automatic attachments.
                    continue
                if type(previous_payload.get(key)) is int:
                    run.record["reference_payload"][key] = previous_payload[key]
        descriptions = tuple(item for item in kb_references if item.description_only)
        kb_references = tuple(item for item in kb_references if not item.description_only)
        references = kb_references
        # Batch E1: an input image, or a reference used as the canvas (decision 352), is edited
        # instead of generating; the generator is not called and nothing is sent to it.
        edit_source = await self._edit_source(run, limits, kb_references, images, context)
        if generator_limits is None and edit_source is None:
            raise StageFailureError("planner_source_binding_mismatch")
        # Decision 351: the place label is a record annotation; it never changes a verdict.
        self._annotate_place_label(run, kb_references, context, plan)
        user_records: tuple[GenerationReferenceRecord, ...] = ()
        edit_user_records: tuple[GenerationReferenceRecord, ...] = ()
        send_images: Mapping[str, bytes] = images
        if edit_source is None and submission.user_references:
            user_records, user_images = self._user_references(run, kb_references)
            send_images = {**images, **user_images}
            references = user_records + references
            if generator_limits is not None and generator_limits.original_reference_uploads:
                # The adapter fits later. Number the complete original roster for the prompt now.
                references = tuple(
                    row.model_copy(update={"roster_index": position})
                    for position, row in enumerate(references, start=1)
                )
        elif submission.user_references:
            edit_user_records, user_images = self._user_references(run, kb_references)
            send_images = {**images, **user_images}
        # R3-GEN-REF-DOWNSCALE: a self-hosted generator receives each reference brought to its
        # bound (the correction path's downscale), so the roster below names exactly what is sent.
        reference_plan: ReferenceSendPlan | None = None
        if edit_source is not None:
            references = ()
            if self._edit_source_envelope is not None:
                await self._validate_edit_reference_send(
                    run,
                    edit_source,
                    plan.ledger,
                    bundle,
                    edit_user_records,
                    kb_references,
                    send_images,
                    context,
                )
        elif (
            references
            and generator_limits is not None
            and generator_limits.reference_family is not None
        ):
            reference_plan = await self._plan_reference_send(
                run, generator_limits.reference_family, references, send_images, resume
            )
            references = reference_plan.records
            if reference_plan.dropped:
                run.caps.add(CAP_REFERENCE_SEND_DROPPED)
            if user_records:
                self._require_user_references_sent(reference_plan, user_records)
            try:
                verify_sent_bytes(reference_plan, reference_plan.payloads)
            except ReferenceSendBindingError:
                raise StageFailureError("reference_send_binding_mismatch") from None
            run.media_authority = run.media_authority.with_reference_derivatives(
                (str(row["original_sha256"]), str(row["sent_sha256"]))
                for row in reference_plan.sent
            )
        if edit_source is not None and edit_source.canvas_sha256 is not None:
            run.media_authority = run.media_authority.with_candidate_input(
                edit_source.canvas_sha256, edit_source.sha256, user_source=False
            )
        context = replace(
            run.context(), reference_descriptions=descriptions if edit_source is None else ()
        )

        resumed_prompt = resume is not None and resume.prompt is not None
        prompt: PromptOutcome
        if edit_source is not None:
            # No generator prompt exists: the original prompt stays the correction's request.
            prompt = PromptOutcome(
                generator_prompt=submission.prompt,
                enhanced_prompt=None,
                send_references=False,
                cap_reasons=(),
                enhancer_saw=(),
                lineage={"skipped": "edit_flow"},
            )
        elif resume is not None and resume.prompt is not None:
            # Resumed past enhancement: the stored, re-verified prompt (no second enhancer call).
            prompt = resume.prompt
        else:
            await self._advance(run, GenerationJobState.ENHANCING)
            prompt = await self._prepare_prompt(
                run, plan, trusted, references, send_images, context
            )
        if prompt.enhanced_prompt is not None:
            if not self._rewrite_matches_trust(prompt, trusted):
                raise StageReviewError(_REWRITE_TRUST_UNBOUND)
            validate_reading = getattr(self._stages, "validate_prompt_reading", None)
            if not callable(validate_reading) or not await validate_reading(
                context, plan, prompt, references
            ):
                raise StageReviewError("model_text_reading_invalid")
        run.caps.update(prompt.cap_reasons)
        if edit_source is None:
            # Decisions 567 and 574: these prompt-derived texts stay in the memory hold.
            carriers = plan.ledger.negative_carrier_ids()
            run.prompt_texts = PromptTexts(
                prompt.generator_prompt,
                prompt.enhanced_prompt,
                tuple(
                    (row.id, row.kind.value, row.text, row.id in carriers)
                    for row in plan.ledger.requirements
                ),
            )
        send = prompt.send_references and bool(references)
        if user_records and not send:
            # The user's references are the point of the request: never generate without them.
            raise StageFailureError("user_references_not_sent")
        sent_records = references if send else ()
        users = {item.record_id for item in user_records}
        reserve = _kept_generation_reserve(bundle)
        run.reference_origins = tuple(
            "user"
            if item.record_id in users
            else "reserve"
            if item.record_id in reserve
            else "automatic"
            for item in sent_records
        )
        # Edit acceptance judges admitted originals. Reopening a discarded store image here
        # would undo the receiver's decode refusal, including on resume.
        accepted_records = kb_references if edit_source is not None else sent_records
        if edit_source is not None and run.edit_reference_plan is not None:
            roster = run.edit_reference_plan
            admitted = {row.reference_id for row in roster.references if row.automatic}
            accepted_records = tuple(
                item
                for item in kb_references
                if item.reference_asset_id in admitted or item.blob_id == roster.canvas_sha256
            )
        # P4 (decision 355), on every path (retrieval off, fresh or resumed): an in-scope
        # IDENTITY with no reference to judge against never passes on the checker's memory alone.
        identity_finding = check_unreferenced_identity_finding(
            plan.ledger,
            original=original_prompt_envelope(run.job_id, run.submission.prompt),
            sent_requirement_ids={key for item in accepted_records for key in item.requirement_ids},
            settings=settings.acceptance,
        )
        if identity_finding.capped:
            run.caps.add(IDENTITY_UNREFERENCED)
        licence: list[dict[str, Any]]
        if resumed_prompt:
            licence = list(run.record.get("licence", ()))
        else:
            run.record["prompt"] = {
                "enhanced_prompt_sha256": (
                    None if prompt.enhanced_prompt is None else _sha256_text(prompt.enhanced_prompt)
                ),
                "generator_prompt_sha256": _sha256_text(prompt.generator_prompt),
                "send_references": send,
                "lineage": dict(prompt.lineage),
                **prompt_text_record(
                    prompt.generator_prompt, prompt.enhanced_prompt, settings.prompt_text_record
                ),
            }
            # Every reference goes through the one classifier (fail-closed): a user's own
            # reference carries no rights policy, so it adds nothing unless it states a duty.
            licence = licence_duties(references, sent=send, enhancer_saw=prompt.enhancer_saw)
            if licence:
                run.record["licence"] = licence
            if self._resume:
                await self._store_prompt(run, prompt)
        if len(sent_records) > limits.reference_limit:
            raise StageFailureError("reference_limit_exceeded")
        sent_images: tuple[bytes, ...]
        if reference_plan is not None and send:
            sent_images = reference_plan.payloads
        else:
            sent_images = tuple(send_images[item.blob_id] for item in sent_records)
        payload = run.record["reference_payload"]
        if isinstance(payload, dict):
            payload["planned"] = len(sent_images)
            payload["planned_reserve"] = run.reference_origins.count("reserve")
            dropped: Counter[str] = Counter(payload.get("dropped", {}))
            if reference_plan is not None:
                dropped.update(item["reason"] for item in reference_plan.dropped)
            if not send and edit_source is None:
                dropped["prompt_omits_references"] += len(references)
            if descriptions:
                dropped["description_only"] += len(descriptions)
            if edit_source is not None:
                dropped["edit_flow"] += len(kb_references)
            payload["dropped"] = {reason: count for reason, count in dropped.items() if count}
        if edit_source is None:
            await self._decide_output_size(run, sent_records, reference_plan, send_images, resume)

        judged_records = tuple(item for item in accepted_records if not is_user_reference(item))
        items: tuple[GenerationReferenceItem, ...] = ()
        if edit_source is not None and judged_records:
            run.record["acceptance_references"] = {
                "source": "retrieved",
                "count": len(judged_records),
            }
        if judged_records and trusted:
            assert bundle is not None
            items, unassignable = reference_items(
                bundle.model_copy(update={"references": judged_records}),
                images,
                plan.ledger,
                user_reference_digests=frozenset(
                    item.sha256 for item in submission.user_references or ()
                ),
                max_image_pixels=(
                    limits.reference_max_pixels
                    if generator_limits is None
                    else (
                        settings.reference_send.max_decode_pixels
                        if edit_source is not None or reference_plan is not None
                        else limits.reference_max_pixels
                    )
                ),
            )
            if unassignable:
                run.caps.add(CAP_REFERENCE_NOT_ASSIGNABLE)

        if settings.acceptance.candidate_leak_check.mode == "ocr":
            item_digests = {item.image.descriptor.sha256 for item in items}
            saw_indexes = set(prompt.enhancer_saw)
            extra_records = (
                *user_records,
                *edit_user_records,
                *accepted_records,
                *sent_records,
                *(record for record in kb_references if record.roster_index in saw_indexes),
            )
            max_extra_pixels = (
                limits.reference_max_pixels
                if generator_limits is None
                else max(limits.reference_max_pixels, settings.reference_send.max_decode_pixels)
            )
            extra_images: list[ImagePayload] = []
            seen_extra: set[str] = set()
            for record in extra_records:
                data = send_images.get(record.blob_id)
                if data is None:
                    continue
                digest = hashlib.sha256(data).hexdigest()
                if digest in item_digests or digest in seen_extra:
                    continue
                try:
                    header = read_encoded_image_header(data, max_image_pixels=max_extra_pixels)
                except ValueError:
                    raise StageFailureError("reference_evidence_invalid") from None
                extra_images.append(
                    build_image_payload(
                        data,
                        media=header.media_type,
                        image_id=f"extra-reference-{record.roster_index}",
                        role=ImageRole.REFERENCE,
                        max_image_pixels=max_extra_pixels,
                    )
                )
                seen_extra.add(digest)
            run.extra_reference_images = tuple(extra_images)
            run.reference_concepts = () if plan.merged is None else plan.merged.concepts

        checker = self._text_checker
        if checker is not None and checker.can_attest:
            mode = run.submission.text_check or checker.settings.default_mode
            if mode != "off":
                run.text_plan = checker.freeze(
                    plan.ledger,
                    run.submission.prompt,
                    run.submission.expected_text or (),
                    mode=mode,
                    global_request_scope=edit_source is None and not accepted_records,
                    explicit_check=run.submission.text_check is not None,
                )
                if run.text_plan is None:
                    run.record["candidate_text"] = {"plan_sha256": None, "candidates": {}}

        if entry != "verifying":
            await self._advance(run, GenerationJobState.GENERATING)
            if edit_source is None:
                assert generator_limits is not None
                await self._generate(
                    run, generator_limits, prompt.generator_prompt, sent_images, resume
                )
            else:
                await self._adopt_edit_source(run, limits, edit_source)

        run.record["caps"] = sorted(run.caps)
        await self._advance(run, GenerationJobState.VERIFYING)
        candidates = tuple(
            candidate_payload(
                item.index,
                item.seed,
                item.data,
                item.sha256,
                max_image_pixels=limits.candidate_max_pixels,
            )
            for item in run.candidates
        )
        # An untrusted ledger judges no reference: its segment keywords bind to no ledger
        # requirement, and acceptance cannot verify the job whatever it is shown (the
        # ``ledger_untrusted`` cap stands); ``reference_not_assignable`` would only mislabel it.
        # T-E2f (decisions 347, 514): the optional model-memory pass acts here, after every other
        # cap is known and before acceptance and the verdict gate read the caps, so a lifted cap
        # is lifted in the verdicts too (their cap set must equal the job's).
        await self._model_memory_pass(run, plan, identity_finding, resume)
        run.record["caps"] = sorted(run.caps)
        accept_caps = tuple(sorted(run.caps))
        if (
            edit_source is not None
            and edit_source.kind == "input_image"
            and settings.acceptance.candidate_leak_check.mode == "ocr"
        ):
            scope = self._source_text_scope(
                run,
                ledger_sha256=plan.ledger.sha256,
                original_prompt_sha256=plan.ledger.original_prompt_sha256,
                references=items,
            )
            run.source_text = None if scope is None else SourceTextEvidence(scope)
        accept_context = replace(
            context,
            stopped=partial(self._durably_stopped, run),
            extra_reference_images=run.extra_reference_images,
            reference_ocr_cache=run.reference_ocr_cache,
            source_text=run.source_text,
            candidates_generated_here=all(self._is_generated(run, item) for item in run.candidates),
        )
        try:
            result = await self._stage(
                run,
                "verification",
                settings.verification_stage_seconds,
                lambda: stages.accept(
                    accept_context,
                    plan,
                    candidates=candidates,
                    references=items,
                    cap_reasons=accept_caps,
                ),
                heavy=True,
            )
        except _StageOverrunError:
            # Candidates exist and no verdict does: unverifiable, never a pass (F1).
            run.caps.add(CAP_VERIFICATION_TIMEOUT)
            raise _UnverifiedError(CAP_VERIFICATION_TIMEOUT) from None
        finally:
            self._record_verifier(run)
        _require_verification_window(run.record)
        if result.job_id != run.job_id:
            raise StageFailureError("verdict_binding_mismatch")
        reseed = settings.count_reseed
        if reseed is not None and reseed.enabled:
            try:
                result = await self._count_reseed(
                    run,
                    plan,
                    limits,
                    prompt.generator_prompt,
                    sent_images,
                    items,
                    accept_caps,
                    result,
                    adopted_source=edit_source,
                )
            finally:
                # Reseed rounds verify again, so their calls join the job's record.
                self._record_verifier(run)
            _require_verification_window(run.record)
        if run.text_plan is not None:
            text_deadline = min(
                run.deadline_monotonic, self._monotonic() + deadlines.verification_seconds
            )
            result = await self._check_ranked_text(run, result, text_deadline)
        ranking = [verdict_summary(item, rank) for rank, item in enumerate(result.ranked, 1)]
        run.record["ranking"] = ranking
        if result.ranked:
            run.record["requirement_verdicts"] = self._requirement_verdicts(result.ranked[0])
        run.record["automatic_passes"] = list(result.automatic_passes)
        pending = _Pending(
            run=run,
            result=result,
            ledger_sha256=plan.ledger.sha256,
            original_prompt_sha256=plan.ledger.original_prompt_sha256,
            references_sha256=references_sha256(items),
            licence=licence,
            started=self._monotonic(),
            ledger=plan.ledger,
            bundle=bundle,
            images=images,
            references=items,
        )
        run.record["references_sha256"] = pending.references_sha256
        selection = resolve_selection(
            result, settings.acceptance, manual_choice=None, waited_seconds=0.0
        )
        if selection is not None:
            await self._conclude(pending, selection)
            return
        await self._await_selection(pending)

    def _requirement_verdicts(self, verdict: CandidateVerdict) -> dict[str, Any] | None:
        admission = self._settings.admission
        return requirement_verdict_record(
            verdict,
            reason_characters=admission.verdict_reason_characters,
            rows_bytes=admission.verdict_rows_bytes,
        )

    async def _check_candidate_text(
        self,
        run: _Run,
        data: bytes,
        digest: str,
        deadline: float,
        *,
        bound_plan: FrozenTextPlan | None = None,
    ) -> TextEvidence:
        checker = self._text_checker
        plan = bound_plan or run.text_plan
        assert checker is not None and plan is not None
        if plan.problem is not None:
            return TextEvidence(digest, plan.sha256, TextOutcome.UNVERIFIED, plan.problem)
        if hashlib.sha256(data).hexdigest() != digest:
            return TextEvidence(
                digest, plan.sha256, TextOutcome.UNVERIFIED, "text_candidate_binding_mismatch"
            )
        remaining = deadline - self._monotonic()
        if remaining > 0:
            try:
                async with asyncio.timeout(remaining):
                    reads = await checker.read(
                        data, deadline_monotonic=deadline, allow_cloud=run.submission.allow_cloud
                    )
                return judge_candidate_text(
                    plan,
                    reads,
                    candidate_sha256=digest,
                    quorum=checker.settings.min_agreeing_readers or 0,
                )
            except TimeoutError:
                pass
        return TextEvidence(digest, plan.sha256, TextOutcome.UNVERIFIED, "text_deadline_exceeded")

    async def _check_ranked_text(
        self, run: _Run, result: GenerationAcceptanceResult, deadline: float
    ) -> GenerationAcceptanceResult:
        assert run.text_plan is not None
        candidates = {entry.index: entry for entry in run.candidates}
        verdicts: list[CandidateVerdict] = []
        documents: dict[str, dict[str, str | list[str]]] = {}
        receipts: dict[str, TextEvidence] = {}
        for item in result.ranked:
            if item.passed:
                await self._check_stage_admission(run)
                stored = candidates.get(item.candidate_index)
                data = b"" if stored is None else stored.data
                intact = hashlib.sha256(data).hexdigest() == item.candidate_sha256
                evidence = receipts.get(item.candidate_sha256) if intact else None
                if evidence is None:
                    evidence = await self._check_candidate_text(
                        run, data, item.candidate_sha256, deadline
                    )
                    if intact:
                        receipts[item.candidate_sha256] = evidence
                documents[str(item.candidate_index)] = evidence.document()
                status = _restrict_text_status(item.status, evidence.outcome)
                if status is not item.status:
                    item = replace(item, status=status, reason_codes=(evidence.reason,))
            verdicts.append(item)
        run.record["candidate_text"] = {
            "plan_sha256": run.text_plan.sha256,
            "candidates": documents,
        }
        return rank_candidates(verdicts, identity_metric=result.identity_metric)

    async def _plan_with_request_images(
        self, run: _Run, limits: GeneratorLimits | _EditReceivingLimits
    ) -> PlanOutcome:
        if run.submission.request_images():
            await self._preflight_request_images(run, limits)
            # A CPU-side image preparation can yield while a cancellation is committed.
            await self._check_stage_admission(run)
        context = run.context()
        if context.planning_source is not None:
            context = replace(
                context, planning_source_lookup=partial(self._planning_source_proof, run)
            )
        return await self._stages.plan(context)

    async def _preflight_request_images(
        self, run: _Run, limits: GeneratorLimits | _EditReceivingLimits
    ) -> None:
        """Admit request-owned images before spending an avoidable planner call."""
        submission = run.submission
        if submission.input_image is not None:
            assert isinstance(limits, _EditReceivingLimits)
            envelope = self._edit_source_envelope
            if envelope is not None:
                if envelope.host_max_image_bytes is not None and any(
                    len(data) > envelope.host_max_image_bytes for data in run.request_images
                ):
                    raise StageFailureError("request_image_too_large")
                if (
                    envelope.host_max_request_bytes is not None
                    and sum(len(data) for data in run.request_images)
                    > envelope.host_max_request_bytes
                ):
                    raise StageFailureError("generation_request_too_large")
            try:
                prepared = await run_non_abandonable_thread(
                    prepare_edit_source,
                    run.request_images[0],
                    submission.input_image,
                    self._settings.request_images,
                    max_decode_pixels=limits.request_image_max_pixels,
                    max_pixels=limits.candidate_max_pixels,
                    envelope=envelope,
                )
            except RequestImageError as error:
                raise StageFailureError(error.code) from None
            if envelope is not None and any(
                cap is not None and len(prepared.data) > cap
                for cap in (
                    envelope.host_max_image_bytes,
                    envelope.editor_max_input_image_bytes,
                    envelope.editor_max_total_input_bytes,
                )
            ):
                raise StageFailureError("edit_source_too_large")
            try:
                header = read_encoded_image_header(
                    prepared.data, max_image_pixels=limits.candidate_max_pixels
                )
                run.planning_source = PlannerImage(
                    image_id=f"{run.job_id}-input-image",
                    sha256=prepared.sha256,
                    data=prepared.data,
                    media_type=cast(
                        Literal["image/png", "image/jpeg", "image/webp"], header.media_type
                    ),
                    width=header.width,
                    height=header.height,
                )
            except ValueError:
                raise StageFailureError("edit_source_invalid") from None
            run.record["edit_source"] = prepared.document
            run.edit_request_max_image_pixels = limits.request_image_max_pixels

        if submission.user_references:
            records, images = self._user_references(run, ())
            run.user_references = self._correction_user_references(run)
            if submission.input_image is not None:
                assert run.planning_source is not None
                if run.planning_source.sha256 in images:
                    raise StageFailureError("edit_comparison_binding_mismatch")
                if self._edit_source_envelope is not None:
                    # Later retrieved references can add constraints. The user's own required
                    # samples already have to fit as a group, independent of any planner response.
                    await self._plan_edit_reference_transport(
                        run, records, images, {item.blob_id for item in records}
                    )
                if self._required_edit_reference_refusal is not None:
                    refusal = self._required_edit_reference_refusal(submission)
                    if refusal is not None:
                        raise StageFailureError(refusal)

    async def _edit_source(
        self,
        run: _Run,
        limits: GeneratorLimits | _EditReceivingLimits,
        kb_references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
        context: StageContext,
    ) -> _EditFlow | None:
        """The bytes the correction stage edits instead of a generation, or ``None``.

        The request's ``input_image`` (brought to the profile's edit-source long side, decision
        346) or, when the request names none and the profile allows it (decision 352), a
        retrieved reference whose frozen role is a configured canvas role, used as it is and
        labelled ``reference_used_as_canvas``. A canvas that does not fit is recorded as not
        eligible and the job generates as usual. The canvas is the candidate and so the editor's
        and verifier's source: under ``allow_cloud`` (the only way a cloud boundary is reached)
        it needs the same frozen cloud grant a retrieved reference needs, else it is not
        eligible (``canvas_cloud_*``)."""

        submission = run.submission
        settings = self._settings.request_images
        if submission.input_image is not None:
            prepared = run.planning_source
            if prepared is None:
                raise StageFailureError("planner_source_binding_mismatch")
            return _EditFlow("input_image", prepared.data, prepared.sha256)
        max_decode = self._settings.reference_send.max_decode_pixels
        canvas = select_canvas(kb_references, settings)
        if canvas is None:
            return None
        reason: str | None = None
        data = images.get(canvas.blob_id)
        if submission.user_references:
            reason = "user_references_present"
        elif self._require_edit_source_envelope and self._edit_source_envelope is None:
            reason = "editor_envelope_unproven"
        elif self._resume:
            # An adopted candidate has no seed to resume from (the same rule that refuses an
            # ``input_image`` under ``interruption_policy: resume``).
            reason = "resume_policy"
        elif data is None or hashlib.sha256(data).hexdigest() != canvas.blob_id:
            reason = "canvas_bytes_unavailable"
        elif submission.allow_cloud:
            withheld = self._stages.canvas_cloud_withhold_reason(context, canvas)
            if withheld is not None:
                reason = f"canvas_cloud_{withheld}"
        prepared_canvas: EditSource | None = None
        if reason is None and data is not None:
            # The canvas takes the same edit-source long side as a supplied input image (346).
            try:
                prepared_canvas = await run_non_abandonable_thread(
                    prepare_edit_source,
                    data,
                    RequestImage(canvas.blob_id, canvas.media_type),
                    settings,
                    max_decode_pixels=max_decode,
                    max_pixels=limits.candidate_max_pixels,
                    envelope=self._edit_source_envelope,
                )
            except RequestImageError as error:
                reason = error.code
        if prepared_canvas is None or data is None:
            run.record["canvas"] = {"status": "not_eligible", "reason": reason}
            return None
        run.record["canvas"] = {
            "status": "used",
            **canvas_document(canvas, data),
            "edit_source": prepared_canvas.document,
        }
        self._add_label(run, LABEL_REFERENCE_USED_AS_CANVAS)
        return _EditFlow(
            "reference_canvas", prepared_canvas.data, prepared_canvas.sha256, canvas.blob_id
        )

    @staticmethod
    def _add_label(run: _Run, label: str) -> None:
        labels = run.record.setdefault("labels", [])
        if label not in labels:
            labels.append(label)

    def _annotate_place_label(
        self,
        run: _Run,
        kb_references: tuple[GenerationReferenceRecord, ...],
        context: StageContext,
        plan: PlanOutcome,
    ) -> None:
        """Decision 351: a place judged only against a retrieved place reference is labelled.

        Only complete, exact entity-bound model identity fields can remove the label."""

        import unicodedata

        settings = self._settings.place_identity
        reply = None if plan.merged is None else plan.merged.call.reply
        readings = {}
        if reply is not None:
            for reading in reply.intent.identities:
                if reading.kind != "place":
                    continue
                quote = unicodedata.normalize("NFC", reading.quote)
                matches = [
                    item
                    for item in plan.ledger.requirements
                    if unicodedata.normalize("NFC", item.source.excerpt) == quote
                ]
                if len(matches) == 1:
                    readings[matches[0].id] = reading
        document = place_label_document(
            run.submission.prompt,
            kb_references,
            settings,
            readings,
            reading_complete=reply is not None and reply.intent.complete,
        )
        if document is None:
            return
        run.record["place_identity"] = document
        if document["reading_status"] == "unverified":
            run.caps.add(LABEL_PLACE_IDENTITY_UNVERIFIED)
        if document["label"] is not None:
            self._add_label(run, LABEL_PLACE_IDENTITY_UNVERIFIED)

    def _require_likeness_intent(self, plan: PlanOutcome) -> None:
        reply = None if plan.merged is None else plan.merged.call.reply
        refusal = likeness_refusal(
            enabled=self._settings.likeness.block_named_persons,
            intent=(
                getattr(plan, "restored_likeness_intent", None) if reply is None else reply.intent
            ),
        )
        if refusal is not None:
            raise StageReviewError(refusal)

    def _user_references(
        self, run: _Run, kb_references: tuple[GenerationReferenceRecord, ...]
    ) -> tuple[tuple[GenerationReferenceRecord, ...], dict[str, bytes]]:
        """The synthetic records and bytes of the request's ``user_references`` (they lead the
        send order); a reference that cannot be used refuses the job."""

        submission = run.submission
        declared = submission.user_references or ()
        start = 0 if submission.input_image is None else 1
        payloads = run.request_images[start : start + len(declared)]
        # Source indexes follow the retrieved ones, so the send plan's rows stay unique.
        first = max((item.roster_index for item in kb_references), default=0) + 1
        max_decode_pixels = (
            self._edit_receiving_limits().request_image_max_pixels
            if submission.input_image is not None
            else self._settings.reference_send.max_decode_pixels
        )
        try:
            records = user_reference_records(
                declared,
                payloads,
                first_source_index=first,
                max_decode_pixels=max_decode_pixels,
            )
        except RequestImageError as error:
            raise StageFailureError(error.code) from None
        run.record["user_references"] = user_reference_document(declared, records)
        return records, {item.blob_id: data for item, data in zip(records, payloads, strict=True)}

    def _correction_user_references(self, run: _Run) -> tuple[UserSuppliedReference, ...]:
        """The user's references as the correction stage takes them (decision 497: bound to the
        whole job), rebuilt from the verified request images so a resumed job hands over the same
        bytes. In the edit flow the editor must take them; in the generation flow, where the
        generator already used them, an editor that cannot take them gets them left out with a
        labelled reason (``user_references_not_sent_*`` in the correction's cap reasons)."""

        submission = run.submission
        declared = submission.user_references or ()
        if not declared:
            return ()
        start = 0 if submission.input_image is None else 1
        payloads = run.request_images[start : start + len(declared)]
        max_decode_pixels = (
            self._edit_receiving_limits().request_image_max_pixels
            if submission.input_image is not None
            else self._settings.reference_send.max_decode_pixels
        )
        try:
            records = user_reference_records(
                declared,
                payloads,
                first_source_index=1,
                max_decode_pixels=max_decode_pixels,
            )
            return tuple(
                UserSuppliedReference(
                    sha256=item.blob_id,
                    media_type=item.media_type,
                    subject=item.subject,
                    data=data,
                    required=submission.input_image is not None,
                )
                for item, data in zip(records, payloads, strict=True)
            )
        except (RequestImageError, UserReferenceError):
            raise StageFailureError("user_reference_unusable") from None

    @staticmethod
    def _require_user_references_sent(
        plan: ReferenceSendPlan, user_records: tuple[GenerationReferenceRecord, ...]
    ) -> None:
        """A user's reference the send plan left out refuses the job: it is never skipped."""

        wanted = {item.reference_asset_id for item in user_records}
        if any(row["reference_asset_id"] in wanted for row in plan.dropped):
            raise StageFailureError("user_reference_unusable")

    async def _validate_edit_reference_send(
        self,
        run: _Run,
        source: _EditFlow,
        ledger: RequirementLedger,
        bundle: GenerationReferenceBundle | None,
        user_records: tuple[GenerationReferenceRecord, ...],
        retrieved: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
        context: StageContext,
    ) -> None:
        """Check original rights and receiving geometry before adopting an edit source."""
        envelope = self._edit_source_envelope
        assert envelope is not None
        settings = envelope.reference_settings
        family = envelope.reference_family
        if settings is None or family is None or envelope.max_reference_images == 0:
            if user_records:
                raise StageFailureError("edit_reference_envelope_exceeded")
            retrieved = ()
        if retrieved and not envelope.automatic_references:
            # The route refuses store references, so the correction must not get their bundle back.
            run.edit_bundle_withheld = CAP_REFERENCE_SEND_DROPPED
            run.caps.add(CAP_REFERENCE_SEND_DROPPED)
            retrieved = ()
        active = {item.id for item in ledger.requirements} - ledger.negative_carrier_ids()
        # Correction cannot reuse even the kept members of a partially verified reply.
        if (
            user_records
            and bundle is not None
            and bundle.service_bundle_sha256 is not None
            and (
                bundle.reference_verification is not None
                or self._settings.retrieval.reference_verification.mode != "off"
            )
        ):
            service, _ = await self._db(self._store.read_artifact, run.job_id, "service_bundle", 0)
            withheld = self._frozen_withheld(bundle, service)
            if withheld in (FROZEN_MEMBER_UNVERIFIED, REFERENCE_VERIFICATION_UNAVAILABLE):
                run.edit_bundle_withheld = withheld
                if retrieved:
                    run.caps.add(CAP_REFERENCE_SEND_DROPPED)
                retrieved = ()
        canvas_digest = source.canvas_sha256
        by_digest: dict[str, GenerationReferenceRecord] = {}
        for item in (*user_records, *retrieved):
            if item.blob_id == canvas_digest and not is_user_reference(item):
                continue
            if (
                run.submission.allow_cloud
                and not is_user_reference(item)
                and self._stages.canvas_cloud_withhold_reason(context, item) is not None
            ):
                raise StageFailureError("edit_reference_rights_unproven")
            if by_digest.setdefault(item.blob_id, item) != item:
                raise StageFailureError("edit_reference_plan_incomplete")
        references: tuple[PlannedEditReference, ...] = ()
        if by_digest:
            plan = await self._plan_edit_reference_transport(
                run, tuple(by_digest.values()), images, active
            )
            references = tuple(
                PlannedEditReference(
                    reference_id=record.reference_asset_id,
                    automatic=not is_user_reference(record),
                    original_sha256=record.blob_id,
                    requirement_ids=tuple(key for key in record.requirement_ids if key in active)
                    if not is_user_reference(record)
                    else (),
                    sent_sha256=row["sent_sha256"],
                    sent_width=row["sent_width"],
                    sent_height=row["sent_height"],
                    sent_byte_count=row["sent_byte_count"],
                )
                for record, row in zip(plan.records, plan.sent, strict=True)
            )
            if retrieved and user_records and not any(row.automatic for row in references):
                # Never let the frozen allocator put a discarded sample back on a user-only edit.
                run.edit_bundle_withheld = CAP_REFERENCE_SEND_DROPPED
        try:
            binding = EditReferencePlan(
                source_sha256=source.sha256,
                ledger_sha256=ledger.sha256,
                bundle_sha256=(
                    None
                    if bundle is None or run.edit_bundle_withheld
                    else bundle.service_bundle_sha256
                ),
                canvas_sha256=canvas_digest,
                route_id=envelope.route_id,
                references=references,
            )
        except ValueError:
            raise StageFailureError("edit_reference_plan_incomplete") from None
        if run.record.get("edit_reference_plan_sha256", binding.sha256) != binding.sha256:
            raise StageFailureError("edit_reference_plan_mismatch")
        run.record["edit_reference_plan_sha256"] = binding.sha256
        run.edit_reference_plan = binding

    async def _plan_edit_reference_transport(
        self,
        run: _Run,
        records: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
        active: set[str],
    ) -> ReferenceSendPlan:
        """Fit store samples around mandatory user references and check transport rights."""
        envelope = self._edit_source_envelope
        assert envelope is not None
        settings = envelope.reference_settings
        family = envelope.reference_family
        if settings is None or family is None or len(records) > envelope.max_reference_images:
            raise StageFailureError("edit_reference_envelope_exceeded")
        consent_at_editor = family == HOSTED_OPENAI_EDITOR_FAMILY
        if consent_at_editor and envelope.host_max_image_pixels is not None:
            # Preserve the uploaded roster through correction. The authorized editor applies
            # its destination ceiling after checking the original ordered grant.
            settings = settings.model_copy(
                update={
                    "max_pixels": envelope.host_max_image_pixels,
                    "max_decode_pixels": envelope.host_max_image_pixels,
                }
            )
        if run.submission.input_image is None:
            # An optional retrieved canvas still admits its references through the generation
            # retrieval profile before choosing to edit instead of generating.
            settings = settings.model_copy(
                update={
                    "max_decode_pixels": min(
                        settings.max_decode_pixels, self._settings.reference_send.max_decode_pixels
                    )
                }
            )
        try:
            plan = await run_non_abandonable_thread(
                plan_reference_send, records, images, settings, family=family
            )
        except ReferenceTooLargeError:
            raise StageFailureError(REFERENCE_TOO_LARGE_FOR_HARDWARE) from None
        except ReferenceSendBindingError:
            raise StageFailureError("reference_send_binding_mismatch") from None
        users = {item.blob_id for item in records if is_user_reference(item)}
        # Only automatic rows after a complete user prefix may yield to the envelope.
        pixels = 0
        byte_count = 0
        if run.submission.input_image is not None:
            assert run.planning_source is not None
            byte_count = len(run.planning_source.data)
        over_capacity = False
        for index, (row, data) in enumerate(zip(plan.sent, plan.payloads, strict=True)):
            pixels += row["sent_width"] * row["sent_height"]
            byte_count += len(data)
            over_bytes = run.submission.input_image is not None and (
                (
                    envelope.editor_max_input_image_bytes is not None
                    and len(data) > envelope.editor_max_input_image_bytes
                )
                or (
                    envelope.editor_max_total_input_bytes is not None
                    and byte_count > envelope.editor_max_total_input_bytes
                )
            )
            if not consent_at_editor and (
                pixels > envelope.max_total_reference_pixels or over_bytes
            ):
                if users and users.issubset(item.blob_id for item in plan.records[:index]):
                    plan = _trim_edit_reference_tail(plan, records, index)
                else:
                    over_capacity = True
                break
        run.record["edit_reference_send"] = {"route_id": envelope.route_id, **plan.document}
        if consent_at_editor:
            run.record["edit_reference_send"]["transport_stage"] = "authorized_editor"
        if plan.dropped:
            run.caps.add(CAP_REFERENCE_SEND_DROPPED)
            sent = {item.blob_id for item in plan.records}
            if not users.issubset(sent):
                raise StageFailureError("edit_mandatory_reference_unusable")
            if not users:
                # Without user samples, preserve the last attachment of each active requirement.
                needed = {key for item in records for key in item.requirement_ids if key in active}
                covered = {key for item in plan.records for key in item.requirement_ids}
                if not needed.issubset(covered):
                    raise StageFailureError("edit_mandatory_reference_unusable")
        if over_capacity:
            raise StageFailureError("edit_reference_envelope_exceeded")
        if run.submission.allow_cloud and plan.downscaled:
            raise StageFailureError("edit_reference_derivative_rights_unproven")
        return plan

    async def _adopt_edit_source(
        self, run: _Run, limits: GeneratorLimits | _EditReceivingLimits, flow: _EditFlow
    ) -> None:
        """The edit source is the job's one candidate (no seed, no generator call)."""

        try:
            header = read_encoded_image_header(
                flow.data, max_image_pixels=limits.candidate_max_pixels
            )
        except ValueError:
            raise StageFailureError("edit_source_invalid") from None
        await self._db(
            self._store.add_artifact,
            run.job_id,
            "candidate",
            0,
            flow.data,
            media_type=header.media_type,
        )
        run.candidates.append(_Stored(0, None, flow.sha256, flow.data))
        run.record["generation"] = {
            **_generation_document(run, (), None),
            "seed_kind": "none",
            "source": flow.kind,
        }

    @staticmethod
    def _is_generated(run: _Run, stored: _Stored) -> bool:
        """Whether a generator call of this job made the candidate (never an adopted source)."""

        generation = run.record.get("generation")
        return (
            run.submission.input_image is None
            and stored.seed is not None
            and isinstance(generation, Mapping)
            and "source" not in generation
        )

    async def _generated_source(
        self, run: _Run, candidate_sha256: str, actor_id: str
    ) -> GeneratedPicture | None:
        """The job that generated exactly these candidate bytes, proved from the store, or None.

        A generation's own candidate is pinned to its job. An edit of an input image has one
        candidate, that input, and counts as generated only when a job of the same actor generated
        it. An input this service fitted (``edit_source_long_side``) is a derived picture, which
        inherits no proof. An upload from elsewhere and a retrieved canvas have no such job.
        """

        declared = run.submission.input_image
        if declared is not None and declared.sha256 != candidate_sha256:
            return None
        return await self._db(
            self._store.generated_picture,
            candidate_sha256,
            actor_id,
            job_id=run.job_id if declared is None else None,
        )

    async def _planning_source_proof(self, run: _Run) -> LiveGeneratedSource | None:
        """Prove the prepared SOURCE as a generated candidate of this edit's actor."""
        source = run.planning_source
        if run.submission.input_image is None or source is None:
            return None
        try:
            job = await self._db(self._store.get_job, run.job_id)
            if job is None or job.cancel_requested or run.cancel.is_set():
                return None
            parent = await self._generated_source(run, source.sha256, job.actor_id)
        except GenerationJobStoreError:
            return None
        if parent is None:
            return None
        return LiveGeneratedSource(
            GeneratedSourceProof(run.job_id, parent.sha256, parent.job_id, parent.prompt_sha256),
            self.generated_source_current,
            self.guard_generated_source,
        )

    def generated_source_current(self, proof: GeneratedSourceProof) -> bool:
        """Check SOURCE during preflight. Paid calls require the guarded store decision."""

        return self._store.still_generated(
            GeneratedPicture(
                proof.generation_job_id, proof.generation_prompt_sha256, proof.source_sha256
            ),
            for_job=proof.correction_job_id.removesuffix(IN_PROCESS_JOB_SUFFIX),
        )

    def guard_generated_source(
        self, proof: GeneratedSourceProof, dispatch: GeneratedSourceDispatch
    ) -> AbstractContextManager[bool]:
        """Let the owning store protect this exact SOURCE decision from concurrent mutations."""

        return self._store.guard_generated(
            GeneratedPicture(
                proof.generation_job_id, proof.generation_prompt_sha256, proof.source_sha256
            ),
            for_job=proof.correction_job_id.removesuffix(IN_PROCESS_JOB_SUFFIX),
            dispatch=dispatch,
        )

    @staticmethod
    def _source_text_scope(
        run: _Run,
        *,
        ledger_sha256: str,
        original_prompt_sha256: str,
        references: Sequence[GenerationReferenceItem],
    ) -> SourceTextScope | None:
        """R-262: the source-text scope of a typed ``input_image`` edit, rebuilt from job state.

        Only the request's own admitted source qualifies: its one adopted candidate must be the
        prepared planning source. A generated image, a reference canvas or any other candidate
        has no scope, so its leak check keeps the unchanged matcher.
        """

        declared = run.submission.input_image
        source = run.planning_source
        if (
            declared is None
            or source is None
            or len(run.candidates) != 1
            or run.candidates[0].sha256 != source.sha256
        ):
            return None
        try:
            return SourceTextScope(
                job_id=run.job_id,
                original_sha256=declared.sha256,
                prepared_sha256=source.sha256,
                original_prompt_sha256=original_prompt_sha256,
                ledger_sha256=ledger_sha256,
                reference_roster_sha256=leak_roster_sha256(
                    references, run.extra_reference_images, run.reference_concepts
                ),
            )
        except ValueError:
            return None

    async def _plan_reference_send(
        self,
        run: _Run,
        family: str,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
        resume: _ResumePoint | None,
    ) -> ReferenceSendPlan:
        """Plan and record what the generator receives; a resumed job must plan the same.

        The plan is deterministic in the stored original bytes and the profile block, so a
        stored record must re-derive to the same digest. A job stored before the record
        existed has none: it is refused when its stored prompt names a reference that would
        now be left out, or when it already holds candidates made from references that would
        now change.
        """

        try:
            plan = await run_non_abandonable_thread(
                plan_reference_send,
                references,
                images,
                self._settings.reference_send,
                family=family,
            )
        except ReferenceTooLargeError as error:
            # Decision 349: no reference long side is chosen, so an over-bound reference
            # refuses the job rather than being shrunk on its own.
            raise StageFailureError(
                REFERENCE_TOO_LARGE_FOR_HARDWARE,
                {
                    "original_pixels": error.original[0] * error.original[1],
                    "max_pixels": error.max_pixels,
                },
            ) from None
        except ReferenceSendBindingError:
            raise StageFailureError("reference_send_binding_mismatch") from None
        stored = run.record.get("reference_send")
        if resume is not None:
            if isinstance(stored, Mapping):
                if stored.get("sha256") != plan.sha256:
                    raise StageFailureError("reference_send_changed")
            elif resume.prompt is not None and (
                plan.dropped or (bool(run.candidates) and plan.downscaled)
            ):
                raise StageFailureError("reference_send_unrecorded")
        transmitted = (
            resume is not None and isinstance(stored, Mapping) and stored.get("transmitted") is True
        )
        run.record["reference_send"] = {**plan.document, "transmitted": transmitted}
        return plan

    async def _decide_output_size(
        self,
        run: _Run,
        sent_records: tuple[GenerationReferenceRecord, ...],
        reference_plan: ReferenceSendPlan | None,
        images: Mapping[str, bytes],
        resume: _ResumePoint | None,
    ) -> None:
        """R3-GEN-SIZE-REF: a request that names no geometry takes the aspect of the first
        reference the generator actually receives (decisions 467, 470); the record binds it.

        The size follows the oriented original of that reference, after verification, the
        R-225 trim and the send plan, so it never follows an image the generator does not
        get. A resumed job re-derives the record and must reach the same digest.
        """

        pipeline = self._settings
        settings = pipeline.output_size
        requested = run.submission.requested
        explicit = requested.size is not None or requested.aspect_ratio is not None
        first: ReferenceDims | None = None
        if sent_records and not explicit and settings.policy == "first_reference":
            lead = sent_records[0]
            try:
                header = read_encoded_image_header(
                    images[lead.blob_id], max_image_pixels=pipeline.reference_send.max_decode_pixels
                )
            except (KeyError, ValueError):
                raise StageFailureError(OUTPUT_SIZE_REFERENCE_UNREADABLE) from None
            source_index = (
                lead.roster_index
                if reference_plan is None
                else int(reference_plan.sent[0]["source_roster_index"])
            )
            dims = ReferenceDims(
                SOURCE_USER if is_user_reference(lead) else SOURCE_AUTO,
                lead.roster_index,
                lead.reference_asset_id,
                lead.blob_id,
                header.width,
                header.height,
                source_index,
            )
            # The user's references lead the send order, so the lead is the first user
            # reference whenever there is one (decision 467).
            first = select_first_reference(
                (dims,) if dims.kind == SOURCE_USER else (),
                () if dims.kind == SOURCE_USER else (dims,),
            )
        generator = pipeline.select_generator(run.submission.generator_id)[1]
        try:
            plan: OutputSizePlan = await run_non_abandonable_thread(
                lambda: plan_output_size(
                    settings=settings, generator=generator, explicit=explicit, first=first
                )
            )
        except OutputSizeError as error:
            raise StageFailureError(error.code) from None
        stored = run.record.get("output_size")
        if (
            resume is not None
            and isinstance(stored, Mapping)
            and stored.get("sha256") != plan.document["sha256"]
        ):
            raise StageFailureError("output_size_changed")
        if not geometry_matches(plan.document, plan.geometry):
            raise StageFailureError("output_size_binding_mismatch")
        run.record["output_size"] = plan.document
        run.output_geometry = plan.geometry

    def _original_dispatch_enabled(self, reason: str) -> bool:
        """The profile switch of the route that admitted an original-prompt dispatch."""

        settings = self._settings
        if reason == PLANNER_PAYLOAD_REJECTED:
            return settings.dispatch_original_on_planner_schema_rejection
        if reason == LOCAL_PLANNER_PAYLOAD_REJECTED:
            return settings.dispatch_original_on_local_planner_schema_rejection
        if reason == PLANNER_UNAVAILABLE:
            return settings.dispatch_original_on_planner_unavailable
        return False

    def _text_check_requested(self, submission: ResolvedSubmission) -> bool:
        """Whether the request, or the checker's default, asks for an exact-text check."""

        checker = self._text_checker
        mode = submission.text_check
        if mode is None and checker is not None and checker.can_attest:
            mode = checker.settings.default_mode
        return submission.expected_text is not None or mode in {"strict", "lenient"}

    async def _generate_after_payload_rejection(
        self,
        run: _Run,
        limits: GeneratorLimits | None,
        *,
        reason: str = PLANNER_PAYLOAD_REJECTED,
        dispatch: Mapping[str, str] | None = None,
    ) -> NoReturn:
        """Decisions 1040 and 1050: proceed only when the original text is independently
        admissible. Every route applies the same request and profile checks."""

        submission = run.submission
        if self._settings.likeness.block_named_persons:
            raise StageFailureError(LIKENESS_UNVERIFIED_CODE)
        if submission.request_images():
            raise StageFailureError("request_images_need_planner")
        if submission.enhanced_prompt is not None:
            raise StageFailureError("caller_enhancement_needs_planner")
        if self._text_check_requested(submission):
            raise StageFailureError("text_check_needs_planner")
        request_images = self._settings.request_images
        if request_images is not None and request_images.reference_as_canvas == "on":
            raise StageFailureError("reference_canvas_needs_planner")

        assert limits is not None
        generator = self._settings.select_generator(submission.generator_id)[1]
        if limits.cloud and (
            not self._cloud_authorized or submission.requested.allow_cloud is not True
        ):
            raise StageFailureError("cloud_not_allowed")
        calls = self._stages.plan_calls(submission.generator_id, run.n, submission.seed)
        # One transport dispatch must carry the full request. A hosted batch makes one
        # provider call per candidate and can retry internally under its own profile.
        if (
            len(calls) != 1
            or calls[0].n != run.n
            or (
                isinstance(generator, HostedGeneratorSettings)
                and (
                    calls[0].n != 1
                    or limits.transport_attempts != 1
                    or (
                        isinstance(generator, GeminiGeneratorSettings)
                        and generator.max_transport_attempts != 1
                    )
                )
            )
        ):
            raise StageFailureError("original_prompt_requires_single_dispatch")
        await self._decide_output_size(run, (), None, {}, None)
        run.record["original_prompt_sha256"] = _sha256_text(submission.prompt)
        run.original_prompt_dispatch = {"reason": reason, **(dispatch or {})}
        run.record[_ORIGINAL_PROMPT_DISPATCH] = {
            **run.original_prompt_dispatch,
            "transport_attempts": None,
        }
        run.original_prompt_transport_attempts = 0
        await self._generate_without_planner(run, limits, reason=reason, one_call=calls[0])

    async def _generate_without_planner(
        self,
        run: _Run,
        limits: GeneratorLimits | None,
        *,
        reason: str = PLANNER_UNAVAILABLE,
        one_call: GenerationCall | None = None,
    ) -> NoReturn:
        """Generate from the original text without a ledger and deliver any result unverified.

        Decisions 375 and 1040 reuse this terminal path. The generator's own failure ends the
        job when it produces no candidate. Retrieval, enhancement, verification and correction
        require a ledger, so no later stage can lift the reason that capped this result.
        """

        if run.submission.input_image is not None or run.submission.user_references:
            # Without a ledger the request's images cannot be edited, judged or described: a
            # plain text generation would silently drop what the user supplied.
            raise StageFailureError("request_images_need_planner")
        assert limits is not None
        prompt = run.submission.prompt
        run.caps.add(reason)
        run.record["retrieval"] = {"status": "skipped", "reason": reason}
        run.record["prompt"] = {
            "enhanced_prompt_sha256": None,
            "generator_prompt_sha256": _sha256_text(prompt),
            "send_references": False,
            "lineage": {"reason": reason},
        }
        if one_call is None:
            run.record["prompt"].update(
                prompt_text_record(prompt, None, self._settings.prompt_text_record)
            )
        await self._advance(run, GenerationJobState.GENERATING)
        await self._generate(run, limits, prompt, (), one_call=one_call)
        run.record["caps"] = sorted(run.caps)
        raise _UnverifiedError(reason)

    async def _count_reseed(
        self,
        run: _Run,
        plan: PlanOutcome,
        limits: GeneratorLimits | _EditReceivingLimits,
        prompt: str,
        sent_images: tuple[bytes, ...],
        items: tuple[GenerationReferenceItem, ...],
        accept_caps: tuple[str, ...],
        result: GenerationAcceptanceResult,
        *,
        adopted_source: _EditFlow | None,
    ) -> GenerationAcceptanceResult:
        """Extra generate-and-verify rounds while the only misses are typed count misses
        (decision 295 F3, R-249). Each round runs new seeds through the same generator and
        the same acceptance; the merged ranking is the real one, so a reseeded candidate
        passes only on its own verdicts. A round never adds a cap: it either fits its
        reserved budget or is not started, and every stop is recorded with its reason."""

        reseed = self._settings.count_reseed
        assert reseed is not None
        deadlines = self._settings.deadlines
        submission = run.submission
        stages = self._stages
        rounds: list[dict[str, Any]] = []
        document: dict[str, Any] = {"seed_policy": reseed.seed_policy, "rounds": rounds}
        run.record["count_reseed"] = document
        if adopted_source is not None:
            # A text generator cannot reseed an adopted canvas. The same source and
            # count verdict remain available to the correction stage's count repair.
            document["stopped"] = "adopted_edit_source"
            return result
        assert isinstance(limits, GeneratorLimits)
        round_seconds = deadlines.generation_seconds + self._settings.verification_stage_seconds
        share_seconds = reseed.deadline_share * deadlines.job_seconds
        planned = stages.plan_calls(submission.generator_id, run.n, submission.seed)
        used = [(call.seed, call.n) for call in planned]
        stopped: str | None = None
        for _ in range(reseed.max_rounds):
            stopped = self._reseed_refusal(limits, result)
            if stopped is not None:
                break
            if (len(rounds) + 1) * round_seconds > share_seconds:
                stopped = "deadline_share_spent"
                break
            if self._remaining(run) < round_seconds:
                stopped = "job_deadline"
                break
            size = min(reseed.candidates_per_round, MAX_CANDIDATES_PER_JOB - len(run.candidates))
            if size < 1:
                stopped = "candidate_limit"
                break
            first = _reseed_first_seed(
                reseed.seed_policy, limits.seed_range, used, size, reseed.max_seed_draws
            )
            if first is None:
                stopped = (
                    "seed_range_unknown" if limits.seed_range is None else "seed_range_exhausted"
                )
                break
            try:
                calls = stages.plan_calls(submission.generator_id, size, first)
                _, generator = self._settings.select_generator(submission.generator_id)
                check_deadline_feasible(generator, size, len(calls), deadlines.generation_seconds)
            except ValueError:
                # GenerationError is a ValueError: a seed range or size the generator refuses.
                stopped = "round_infeasible"
                break
            used.extend((call.seed, call.n) for call in calls)
            before = len(run.candidates)
            entry: dict[str, Any] = {"seeds": [[call.seed, call.n] for call in calls]}
            rounds.append(entry)
            try:
                failed, last_failure = await self._generate(
                    run, limits, prompt, sent_images, reseed=calls
                )
            except _DeadlineExceededError:
                entry["produced"] = len(run.candidates) - before
                document["stopped"] = "job_deadline"
                self._record_reseed_candidates(run, ())
                raise
            entry.update(
                produced=len(run.candidates) - before,
                failed_seeds=failed,
                last_failure=last_failure,
            )
            self._record_reseed_candidates(run, failed)
            fresh = run.candidates[before:]
            if not fresh:
                continue
            candidates = tuple(
                candidate_payload(
                    item.index,
                    item.seed,
                    item.data,
                    item.sha256,
                    max_image_pixels=limits.candidate_max_pixels,
                )
                for item in fresh
            )
            verify = partial(
                stages.accept,
                replace(
                    run.context(),
                    candidates_generated_here=all(self._is_generated(run, item) for item in fresh),
                    stopped=partial(self._durably_stopped, run),
                ),
                plan,
                candidates=candidates,
                references=items,
                cap_reasons=accept_caps,
            )
            try:
                second = await self._stage(
                    run,
                    "verification",
                    self._settings.verification_stage_seconds,
                    verify,
                    heavy=True,
                )
            except _StageOverrunError:
                # The new candidates stay unranked (never selectable); the earlier verdicts
                # are the result, exactly as before this round.
                stopped = "verification_timeout"
                break
            except _DeadlineExceededError:
                document["stopped"] = "job_deadline"
                raise
            if second.job_id != run.job_id:
                raise StageFailureError("verdict_binding_mismatch")
            self._record_verifier(run)
            _require_verification_window(run.record)
            result = rank_candidates(
                (*result.ranked, *second.ranked), identity_metric=result.identity_metric
            )
        else:
            stopped = self._reseed_refusal(limits, result) or "max_rounds"
        document["stopped"] = stopped
        return result

    def _record_verifier(self, run: _Run) -> None:
        """Keep the verifier identity and its call counts in the job record (never removed)."""

        document = self._stages.verifier_record(run.job_id)
        if document is not None:
            run.record["verifier"] = dict(document)

    def _reseed_refusal(
        self, limits: GeneratorLimits, result: GenerationAcceptanceResult
    ) -> str | None:
        """Why no (further) count-reseed round may start, or None when one may."""

        if limits.cloud:
            # A hosted call is paid and budgeted per job (decision 247): never re-sent here.
            return "cloud_generator"
        if self._resume:
            # Reseeded seeds lie outside the planned seeds a resume re-verifies.
            return "resume_policy"
        if result.automatic_passes:
            return "automatic_pass"
        if not count_shortfall_only(result):
            return "not_count_only"
        return None

    @staticmethod
    def _record_reseed_candidates(run: _Run, failed: Sequence[int]) -> None:
        """Keep the ``generation`` record listing every stored candidate (the selected
        digest and the candidate download read it); ``requested`` stays the job's ``n``."""

        generation = run.record.get("generation")
        if not isinstance(generation, dict):
            return
        current = _generation_document(run, (), None)
        generation["produced"] = current["produced"]
        generation["candidates"] = current["candidates"]
        if failed:
            generation["failed_seeds"] = [*generation.get("failed_seeds", ()), *failed]

    async def _prepare_prompt(
        self,
        run: _Run,
        plan: PlanOutcome,
        trusted: bool,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
        context: StageContext,
    ) -> PromptOutcome:
        """The enhancement stage (with its overrun fallback) or the untrusted-ledger prompt."""

        stages = self._stages
        deadlines = self._settings.deadlines
        prompt: PromptOutcome
        if trusted:
            try:
                prompt = await self._stage(
                    run,
                    "enhancement",
                    deadlines.enhancement_seconds,
                    lambda: stages.prepare_prompt(context, plan, references, images),
                    heavy=True,
                )
            except _StageOverrunError:
                # The stage timer fired. Generate from the original prompt through exactly the
                # enhancement-off path (code-owned roster, the same prompt-budget check, the
                # same reference sending): the retrieved references are kept, and the job is
                # capped, never plain ``completed`` (PM decision Q1, Q4). If that path refuses,
                # its own refusal stands. The fallback runs under its own stage timer (the same
                # ``enhancement_seconds``) inside the job deadline; an overrun there fails the
                # job as ``enhancement_fallback_timeout``.
                prompt = await self._stage(
                    run,
                    "enhancement_fallback",
                    deadlines.enhancement_seconds,
                    lambda: stages.fallback_prompt(context, plan, references, images),
                    heavy=False,
                )
                prompt = replace(
                    prompt,
                    lineage={
                        **prompt.lineage,
                        "stage_overrun": CAP_ENHANCEMENT_TIMEOUT,
                        "stage_deadline_seconds": deadlines.enhancement_seconds,
                    },
                )
        elif self._may_rewrite_untrusted(run, plan):
            prompt = await self._rewrite_untrusted(run, plan, references, images, context)
        else:
            prompt = await self._untrusted_prompt(run, plan, references, images, context)
        return prompt

    async def _untrusted_prompt(
        self,
        run: _Run,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
        context: StageContext,
    ) -> PromptOutcome:
        """The prompt of an untrusted ledger without a rewrite: the original text."""

        stages = self._stages
        if (references or context.reference_descriptions) and _retrieved_untrusted(run, plan):
            # Decision 531: an untrusted ledger skips the enhancer but still sends the approved
            # references it retrieved, with the code-owned roster and the same budget check. No
            # enhancement ran, so no enhancement cap is added.
            return await self._stage(
                run,
                "untrusted_roster",
                self._settings.deadlines.enhancement_seconds,
                lambda: stages.untrusted_prompt(context, plan, references, images),
                heavy=False,
            )
        # An untrusted ledger skips the enhancer and the roster (plain text generation).
        return PromptOutcome(
            generator_prompt=run.submission.prompt,
            enhanced_prompt=None,
            send_references=False,
            cap_reasons=(),
            enhancer_saw=(),
            lineage={"skipped": "ledger_untrusted"},
        )

    def _may_rewrite_untrusted(self, run: _Run, plan: PlanOutcome) -> bool:
        """Whether the enhancer may run although the ledger is untrusted (decision 1071).

        An allowlist: the profile's own state, the enhancer role as the writer (no caller prompt,
        no merged call) and a valid ledger of this prompt whose only defect is its trust.
        """

        enhancement = self._settings.enhancement
        return (
            enhancement.untrusted_ledger == "same_intent_check"
            and enhancement.mode in {"vlm", "caller_or_vlm"}
            and run.submission.enhanced_prompt is None
            and plan.merged is None
            and original_ledger_refusal(run.submission.prompt, plan.ledger)
            == ORIGINAL_LEDGER_UNTRUSTED
        )

    async def _rewrite_untrusted(
        self,
        run: _Run,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
        context: StageContext,
    ) -> PromptOutcome:
        """The enhancement stage on an untrusted ledger, else exactly the prompt without it.

        The enhancer accepts such a rewrite only on the same-intent verdict; anything this method
        does not recognise as that acceptance is dropped. So is an accepted rewrite that is too long
        to carry the references the prompt without it still sends. A refused or overrun attempt
        keeps its lineage and adds the cap every failed enhancement has.
        """

        stages = self._stages
        seconds = self._settings.deadlines.enhancement_seconds
        attempt: PromptOutcome | None = None
        failure: str | None = None
        try:
            attempt = await self._stage(
                run,
                "enhancement",
                seconds,
                lambda: stages.prepare_prompt(context, plan, references, images),
                heavy=True,
            )
        except _StageOverrunError:
            pass
        except StageFailureError as error:
            # This stage's own refusal (such as the token check of the prompt it composed) must
            # not fail a job that the path without a rewrite still serves; that path decides.
            failure = error.code
        rewrite: PromptOutcome | None = None
        if (
            attempt is not None
            and attempt.enhanced_prompt is not None
            and untrusted_ledger_rewrite_accepted(attempt.lineage)
        ):
            rewrite = replace(
                attempt, cap_reasons=(*attempt.cap_reasons, CAP_ENHANCED_ON_UNTRUSTED_LEDGER)
            )
            if _ROSTER_OVER_BUDGET not in rewrite.cap_reasons:
                return rewrite
        try:
            plain = await self._untrusted_prompt(run, plan, references, images, context)
        except StageFailureError:
            if rewrite is None:
                raise
            # The prompt without the rewrite cannot be sent at all, so the rewrite loses nothing.
            return rewrite
        if rewrite is not None and not plain.send_references:
            # Neither prompt carries the references: the rewrite sends no fewer than today.
            return rewrite
        refused: dict[str, Any] = {
            "mode": self._settings.enhancement.mode,
            "enhancement_status": "fallback",
            UNTRUSTED_LEDGER_KEY: untrusted_ledger_record(plan.ledger),
        }
        cap = CAP_ENHANCEMENT_UNAVAILABLE
        if failure is not None:
            refused["reason"] = failure
        elif attempt is None:
            cap = CAP_ENHANCEMENT_TIMEOUT
            refused |= {
                "reason": "timeout",
                "stage_overrun": CAP_ENHANCEMENT_TIMEOUT,
                "stage_deadline_seconds": seconds,
            }
        elif attempt.enhanced_prompt is not None and rewrite is None:
            refused["reason"] = _REWRITE_TRUST_UNBOUND
        else:
            if CAP_ENHANCEMENT_TIMEOUT in attempt.cap_reasons:
                cap = CAP_ENHANCEMENT_TIMEOUT
            lineage = (
                attempt.lineage
                if rewrite is None
                else refused_untrusted_ledger_rewrite(attempt.lineage, _ROSTER_OVER_BUDGET)
            )
            refused = {
                key: value for key, value in lineage.items() if key not in _COMPOSITION_LINEAGE_KEYS
            }
        # The enhancer ran, so the plain path's ``skipped`` and ``mode: off`` would be untrue.
        composed = {
            key: value for key, value in plain.lineage.items() if key not in {"mode", "skipped"}
        }
        return replace(
            plain,
            cap_reasons=(*plain.cap_reasons, cap),
            # A cut-off enhancer may have seen any reference: over-recording is the safe error.
            enhancer_saw=(
                tuple(record.roster_index for record in references)
                if attempt is None
                else attempt.enhancer_saw
            ),
            lineage={**refused, **composed, "path": "untrusted_ledger_fallback"},
        )

    def _rewrite_matches_trust(self, prompt: PromptOutcome, trusted: bool) -> bool:
        """Whether an enhanced prompt, fresh or resumed, was accepted for this ledger's trust.

        A trusted job never uses a rewrite made without a ledger check, and an untrusted one only
        a rewrite that says so, under a profile that admits it, with its cap (decision 1071).
        """

        if trusted:
            return (
                UNTRUSTED_LEDGER_KEY not in prompt.lineage
                and CAP_ENHANCED_ON_UNTRUSTED_LEDGER not in prompt.cap_reasons
            )
        return (
            self._settings.enhancement.untrusted_ledger == "same_intent_check"
            and untrusted_ledger_rewrite_accepted(prompt.lineage)
            and CAP_ENHANCED_ON_UNTRUSTED_LEDGER in prompt.cap_reasons
        )

    async def _judge_before_selection(self, run: _Run, plan: PlanOutcome) -> PlanOutcome:
        """The plan with its untrusted mentions judged, where concept selection will read them.

        The call has what the planning stage left of ``deadlines.planning_seconds``. Its thread is
        never abandoned, so it runs outside that stage: a judge that overruns costs the mentions,
        not the job, which then goes on as with ``untrusted_ledger`` off.
        """

        untrusted = plan.untrusted
        if untrusted is None or not untrusted.judge_first or untrusted.refusal is not None:
            return plan
        unjudged = replace(plan, keyword_set=None, untrusted=None)
        planning = run.timeline[-1]
        left = self._settings.deadlines.planning_seconds - (
            planning["finished_at"] - planning["started_at"]
        )
        if left <= 0:
            return unjudged
        stages = self._stages
        stop = threading.Event()
        base = run.context()

        def judge() -> PlanOutcome:
            context = replace(
                base,
                deadline_monotonic=min(base.deadline_monotonic, self._monotonic() + left),
                cancelled=lambda: base.cancelled() or stop.is_set(),
            )
            return stages.judge_untrusted(context, plan)

        try:
            judged = await self._stage(
                run, "keyword_judge", left, lambda: self._blocking(stop, judge), heavy=True
            )
        except (_DeadlineExceededError, asyncio.CancelledError):
            raise
        except _StageOverrunError:
            judged = unjudged
        except StageFailureError:
            raise
        except Exception as error:
            logger.warning("keyword judge failed: %s", type(error).__name__)
            judged = unjudged
        if run.cancel.is_set():
            raise asyncio.CancelledError
        return judged

    async def _retrieve_with_route_a(
        self, run: _Run, plan: PlanOutcome, reference_limit: int, context: StageContext
    ) -> tuple[GenerationReferenceBundle | None, Mapping[str, bytes]]:
        """Retrieval, preceded by the experimental route-A pick when the profile carries it.

        A configured catalogue selection runs under its own stage timer before the freeze.
        Only successful picks are eligible for that freeze. Selection evidence remains in
        ``job.json`` when the stage abstains or fails.
        """

        selection = self._settings.retrieval.concept_selection
        if selection is None:
            return await self._retrieve(run, plan, reference_limit)
        if plan.untrusted is not None and plan.keyword_judge_record is None:
            # A partial ledger needs its own independent affirmation before concept selection.
            run.record["concept_selection"] = {"status": "skipped", "reason": "ledger_untrusted"}
            result = await self._retrieve(run, plan, reference_limit)
            if selection.batch is not None:
                _bind_selection_record(run.record)
            return result
        stage_code: str | None = None
        chosen: ConceptSelection | None
        try:
            try:
                chosen = await self._stage(
                    run,
                    "concept_selection",
                    selection.stage_seconds,
                    lambda: self._stages.select_concepts(context, plan),
                    heavy=False,
                )
            except (_DeadlineExceededError, asyncio.CancelledError):
                raise
            except _StageOverrunError:
                chosen, stage_code = None, CONCEPT_STAGE_TIMEOUT
            except StageFailureError:
                raise
            except Exception:
                chosen, stage_code = None, CONCEPT_STAGE_ERROR
            if stage_code is not None:
                chosen = ConceptSelection({}, stage_failure=stage_code)
            if chosen is not None:
                plan = replace(plan, concept_selection=chosen)
            return await self._retrieve(run, plan, reference_limit)
        finally:
            document = self._stages.concept_selection_record(run.job_id)
            if document is not None or stage_code is not None:
                # A stage that failed before it left a record still names its code, its label
                # and the arm it would have booked into.
                run.record["concept_selection"] = {
                    **(
                        {
                            "label": selection.label,
                            "evidence_class": concept_evidence_class_of(selection.provider_id),
                            "qwen_2b_evidence": False,
                            "arm_role": selection.arm_role,
                            "window_decision": selection.window_key,
                        }
                        if document is None
                        else document
                    ),
                    **({} if stage_code is None else {"stage_outcome": stage_code}),
                }
                if selection.batch is not None:
                    _bind_selection_record(run.record)

    async def _retrieve(
        self, run: _Run, plan: PlanOutcome, reference_limit: int
    ) -> tuple[GenerationReferenceBundle | None, Mapping[str, bytes]]:
        """Retrieve in a worker thread. An unavailable service is text-only AND capped
        (R-229); an empty result is text-only and not capped; neither is a no-op."""

        stages = self._stages
        # The stop flag is this call's own: a stage overrun stops the retrieval client
        # without marking the whole job cancelled.
        stop = threading.Event()
        base = run.context()
        context = replace(base, cancelled=lambda: base.cancelled() or stop.is_set())
        now = self._clock()
        horizon = now + timedelta(seconds=bounded_offset(self._remaining(run)))
        try:
            outcome = await self._stage(
                run,
                "retrieval",
                self._settings.deadlines.retrieval_seconds,
                lambda: self._blocking(
                    stop,
                    lambda: stages.retrieve(
                        context,
                        plan,
                        now=now,
                        horizon=horizon,
                        generator_max_reference_images=reference_limit,
                    ),
                ),
                heavy=False,
            )
        except (_DeadlineExceededError, asyncio.CancelledError):
            raise
        except _StageOverrunError:
            # A slow knowledge service is "unavailable", not the job deadline: text-only
            # generation, capped (R-229, FT-06).
            run.record["retrieval"] = {"status": "unavailable", "cause": "stage_timeout"}
            run.caps.add(CAP_RETRIEVAL_UNAVAILABLE)
            return None, {}
        except StageFailureError:
            raise
        except Exception as error:
            run.record["retrieval"] = {
                "status": "unavailable",
                "cause": "orchestrator_error",
                "error_type": type(error).__name__,
            }
            run.caps.add(CAP_RETRIEVAL_UNAVAILABLE)
            return None, {}
        if run.cancel.is_set():
            # A cancel that reached the client must never read as "retrieval unavailable".
            raise asyncio.CancelledError
        bundle = outcome.bundle
        binding_ok = (
            bundle.job_id == run.job_id
            and bundle.original_prompt_sha256 == plan.ledger.original_prompt_sha256
            and plan.keyword_set is not None
            and bundle.ledger_sha256 == plan.keyword_set.ledger_sha256
            and (bundle.expires_at is None or bundle.expires_at > self._clock())
        )
        if not binding_ok:
            run.record["retrieval"] = {"status": "unavailable", "cause": "bundle_binding"}
            run.caps.add(CAP_RETRIEVAL_UNAVAILABLE)
            return None, {}
        if self._settings.retrieval.concept_selection is not None:
            selection = plan.concept_selection or ConceptSelection({})
            outcomes = tuple(
                (item.requirement_id, selection.outcome_for(item.requirement_id))
                for item in bundle.keywords
                if item.status == "request"
            )
            if outcomes:
                caps = set(bundle.cap_reasons)
                if any(not selection_outcome_available(code) for _, code in outcomes):
                    caps.add(CAP_RETRIEVAL_UNAVAILABLE)
                bundle = build_generation_bundle(
                    {
                        **bundle.model_dump(exclude={"sha256"}),
                        "catalogue_selection": outcomes,
                        "cap_reasons": tuple(sorted(caps)),
                    }
                )
        # R3-REF-VERIFY: only the verified bundle is stored, so resume reuses it. The service
        # reply stays as received (digest-bound); correction reuses it only when every member
        # is a kept reference (``_frozen_withheld``).
        images = dict(outcome.images)
        if run.submission.allow_cloud and self._cloud_authorized:
            run.media_authority = self._media_authority(
                run,
                bundle,
                outcome.service_bundle_bytes,
                (*bundle.references, *(item.reference for item in outcome.reserve)),
            )
        bundle = await self._verify_references(run, plan, bundle, images, outcome.reserve)
        kept = {item.blob_id for item in bundle.references}
        for item in outcome.reserve:
            blob_id = item.reference.blob_id
            if blob_id in kept and blob_id not in images:
                images[blob_id] = item.read()
        run.caps.update(bundle.cap_reasons)
        document = bundle.model_dump_json().encode("utf-8")
        await self._put_artifact(run, "bundle", 0, document, media_type="application/json")
        if outcome.service_bundle_bytes is not None:
            await self._put_artifact(
                run,
                "service_bundle",
                0,
                outcome.service_bundle_bytes,
                media_type="application/json",
            )
        for record in bundle.references:
            await self._put_artifact(
                run,
                "reference",
                record.roster_index - 1,
                images[record.blob_id],
                media_type=record.media_type,
                purge_at=bundle.expires_at,
            )
        run.record["retrieval"] = {
            "status": bundle.status,
            "failure": bundle.retrieval_failure,
            "bundle_sha256": bundle.sha256,
            "references": len(bundle.references),
            "cap_reasons": list(bundle.cap_reasons),
            # E12: what was sent, dropped and why, digest-bound to this bundle.
            "reference_trim": reference_trim_of(bundle),
        }
        if drop_codes := reference_drop_codes(run.record["retrieval"]["reference_trim"]):
            # Audit row 27: a reference a requirement lost is a visible code, not only a trim row.
            # Informational: it is no cap and changes no verdict.
            run.record["retrieval"][DROP_CODES_KEY] = drop_codes
        if bundle.catalogue_selection:
            run.record["retrieval"]["catalogue_selection"] = dict(bundle.catalogue_selection)
        verification = bundle.reference_verification
        run.record["retrieval"]["stages"] = reference_stage_record(
            {
                "job_id": bundle.job_id,
                "profile_sha256": self._config_sha256,
                "ledger_sha256": bundle.ledger_sha256,
                "bundle_sha256": bundle.sha256,
                "service_bundle_sha256": bundle.service_bundle_sha256,
                "requested": [
                    item.requirement_id for item in bundle.keywords if item.status == "request"
                ],
                "catalogue_unselected": list(outcome.catalogue_unselected),
                "candidates": [
                    {"requirement_id": rid, "eligible_pool": pool, "frozen": frozen}
                    for rid, pool, frozen in outcome.service_keyword_counts
                ],
                "verification": [
                    {"asset_id": item.reference_asset_id, "verdict": item.verdict}
                    for item in (() if verification is None else verification.verdicts)
                ],
                "kept": [item.reference_asset_id for item in bundle.references],
            }
        )
        if not bundle.references and outcome.above_threshold_counts is not None:
            run.record["retrieval"]["keyword_resolution"] = {
                "record_version": "1",
                "bundle_sha256": bundle.sha256,
                "request_sha256": bundle.request_sha256,
                "service_bundle_sha256": bundle.service_bundle_sha256,
                "above_threshold_counts": list(outcome.above_threshold_counts),
            }
        if outcome.keyword_decisions:
            decisions = keyword_decision_record(
                outcome.keyword_decisions,
                job_id=bundle.job_id,
                prompt_sha256=bundle.original_prompt_sha256,
                bundle_sha256=bundle.sha256,
            )
            run.record["retrieval"]["keyword_decisions"] = decisions
            if (
                is_trusted_generation_ledger(plan.ledger)
                and outcome.untrusted_record is None
                and outcome.above_threshold_counts is None
                and outcome.service_bundle_bytes is None
                and bundle.retrieval_failure is None
                and bundle.request_sha256 is None
                and bundle.service_bundle_sha256 is None
                and not bundle.references
                and not bundle.allocations
                and not any(item.status == "request" for item in bundle.keywords)
            ):
                run.record["retrieval"]["keyword_resolution"] = no_request_resolution(
                    decisions, len(outcome.keyword_decisions)
                )
        if bundle.retrieval_failure_detail is not None:
            # Decision 740: the byte integers of a size failure (bound, and the measured size
            # when the service measured it), digest-bound through the frozen bundle.
            run.record["retrieval"]["failure_detail"] = bundle.retrieval_failure_detail.model_dump(
                mode="json"
            )
        if not_requested := _not_requested_of(bundle):
            # Decision 538: no main entity leaves retrieval without its reason in the record.
            run.record["retrieval"]["excluded"] = not_requested
        if variants := decisions_document(outcome.variants):
            # Decision 357: which variant of a keyword's references was sent, and why.
            run.record["retrieval"]["variants"] = variants
        if outcome.untrusted_record is not None:
            # Decision 531: the segment count and the negation judge's closed evidence.
            run.record["retrieval"]["untrusted"] = dict(outcome.untrusted_record)
        if outcome.keyword_judge_record is not None:
            # T-LANG-MODEL-FIRST G5: the second reader's closed evidence for a trusted job.
            run.record["retrieval"]["keyword_judge"] = dict(outcome.keyword_judge_record)
        if outcome.admission:
            # C11 e4: why the extraction withheld keywords (closed codes and counts only); a
            # diagnostic beside ``reason_unrecorded``, never an allowed zero reason (538).
            run.record["retrieval"]["admission"] = dict(outcome.admission)
        if outcome.mixed_span_record is not None:
            # C11 e3: the split repair's closed evidence (offsets, codes, digests; no text).
            run.record["retrieval"]["mixed_span_repair"] = dict(outcome.mixed_span_record)
        if bundle.expires_at is not None and any(
            item.outcome == "dropped_bundle_ttl_insufficient" for item in bundle.allocations
        ):
            # The service froze a bundle whose age limit ends before this job's horizon: the
            # remote service profile cannot be checked at load, so the numbers are recorded.
            run.record["retrieval"]["bundle_ttl"] = {
                "bundle_expires_at": bundle.expires_at.isoformat(),
                "horizon": horizon.isoformat(),
            }
        # Only the kept references go on: enhancement, generation, acceptance and correction
        # never see a reference the verification dropped (R3-REF-VERIFY).
        return bundle, {item.blob_id: images[item.blob_id] for item in bundle.references}

    def _media_authority(
        self,
        run: _Run,
        bundle: GenerationReferenceBundle | None,
        service_bundle_bytes: bytes | None,
        records: Sequence[GenerationReferenceRecord],
    ) -> GenerationMediaAuthority:
        user_digests = [item.sha256 for item in run.submission.user_references or ()]
        source = run.submission.input_image
        prepared = run.planning_source
        if source is not None and prepared is None:
            user_digests.append(source.sha256)
        authority = frozen_media_authority(
            job_id=run.job_id,
            prompt_sha256=_sha256_text(run.submission.prompt),
            deadline_monotonic=run.deadline_monotonic,
            cancelled=run.cancel.is_set,
            horizon=self._clock() + timedelta(seconds=bounded_offset(self._remaining(run))),
            bundle=bundle,
            service_bundle_bytes=service_bundle_bytes,
            records=records,
            user_reference_digests=user_digests,
        )
        if source is not None and prepared is not None:
            # Bind the source before the first reference-verification call as well as acceptance.
            authority = authority.with_candidate_input(
                source.sha256, prepared.sha256, user_source=True
            )
        return authority

    async def _verify_references(
        self,
        run: _Run,
        plan: PlanOutcome,
        bundle: GenerationReferenceBundle,
        images: Mapping[str, bytes],
        reserve: Sequence[GenerationRefillCandidate] = (),
    ) -> GenerationReferenceBundle:
        """The VLM check of the retrieved references (R3-REF-VERIFY, R-250), once per job.

        Off or no reference: the bundle is unchanged and nothing is called. Otherwise the
        stage holds the heavy slot (the 8 GB GPU lease). A stage overrun, an error or a
        result that is not this bundle's verification sends no reference and caps the job
        ``reference_verification_unavailable``; a cancel stays a cancel.
        """

        settings = self._settings.retrieval.reference_verification
        if settings.mode == "off" or not bundle.references:
            status = "off" if settings.mode == "off" else "not_applicable"
            run.record["reference_verification"] = {"status": status}
            return bundle
        stages = self._stages
        stop = threading.Event()
        base = run.context()
        context = replace(base, cancelled=lambda: base.cancelled() or stop.is_set())
        failure: str | None = None
        result: ReferenceVerificationResult | None = None
        try:
            result = await self._stage(
                run,
                "reference_verification",
                settings.timeout_seconds,
                lambda: self._blocking(
                    stop,
                    lambda: stages.verify_references(context, plan, bundle, images, reserve),
                ),
                heavy=True,
            )
        except (_DeadlineExceededError, asyncio.CancelledError):
            raise
        except _StageOverrunError:
            failure = "stage_timeout"
        except StageFailureError:
            raise
        except Exception as error:
            logger.warning("reference verification failed: %s", type(error).__name__)
            failure = "orchestrator_error"
        if run.cancel.is_set():
            raise asyncio.CancelledError
        if result is not None:
            record = result.bundle.reference_verification
            if (
                record is not None
                and result.status == record.status
                and is_verification_of(
                    bundle,
                    result.bundle,
                    template_id=settings.template_id,
                    reserve=reserve,
                    max_refills=settings.max_refills_per_concept,
                    provider_id=recorded_provider_id(settings),
                )
            ):
                run.record["reference_verification"] = result.evidence
                return result.bundle
            failure = "verification_binding_mismatch"
        verified = apply_reference_verdicts(
            bundle,
            verdicts=None,
            failure=failure or "orchestrator_error",
            vlm_stage=settings.vlm_stage,
            template_id=settings.template_id,
            vlm_model=None,
            calls=0,
            reply_sha256s=(),
            max_refills=settings.max_refills_per_concept,
            provider_id=recorded_provider_id(settings),
        )
        run.record["reference_verification"] = ReferenceVerificationResult(
            verified, "unavailable", failure
        ).evidence
        return verified

    async def _model_memory_pass(
        self,
        run: _Run,
        plan: PlanOutcome,
        finding: IdentityCapFinding,
        resume: _ResumePoint | None,
    ) -> None:
        """The optional model-memory pass (T-E2f; decisions 347, 352, 514).

        Lifts exactly one cap, ``identity_unreferenced``, and only when it is the job's SOLE cap,
        every unreferenced IDENTITY keyword is listable and the profile has the pass ``on``; any
        other state asks nothing and changes nothing. Every configured confirmer must answer
        ``recognised`` for every keyword on every candidate (the stage's record is the only
        evidence): the cap is removed from ``run.caps`` only after that record re-checks
        (:func:`record_is_intact` on every candidate), so a missing, failed, partial or odd
        outcome leaves the cap and the job ``completed_unverified``. The record is persisted
        before the cap is lifted, and a resumed job replays only a stored record that re-binds
        to this job (never a bare verdict). Never raises for a confirmer's fault.
        """

        block = self._settings.model_memory_pass
        if (
            block is None
            or block.mode != "on"
            or not finding.capped
            or not finding.items
            or run.caps != {IDENTITY_UNREFERENCED}
            or not run.candidates
        ):
            return
        items = tuple(ModelMemoryItem(item.id, item.text) for item in finding.items)
        candidates = tuple(ModelMemoryCandidate(c.index, c.data, c.sha256) for c in run.candidates)
        stored: Mapping[str, Any] | None = None
        if resume is not None:
            job = await self._db(self._store.get_job, run.job_id)
            found = None if job is None else job.record.get("model_memory_pass")
            stored = found if isinstance(found, Mapping) else None
        stages = self._stages
        stop = threading.Event()
        base = run.context()
        context = replace(base, cancelled=lambda: base.cancelled() or stop.is_set())
        # The stage bounds each call by its own timeout and ends by ``stage_seconds``; the outer
        # scope adds the longest confirmer timeout so a call that began in time can finish.
        seconds = float(block.stage_seconds) + max(c.timeout_seconds for c in block.confirmers)
        record: dict[str, Any] | None = None
        reason = MODEL_MEMORY_RECORD_INVALID
        try:
            record = await self._stage(
                run,
                "model_memory",
                seconds,
                lambda: self._blocking(
                    stop,
                    lambda: stages.confirm_model_memory(
                        context, plan, items=items, candidates=candidates, stored=stored
                    ),
                ),
                heavy=True,
            )
        except (_DeadlineExceededError, asyncio.CancelledError):
            raise
        except _StageOverrunError:
            reason = MODEL_MEMORY_DEADLINE
        except Exception as error:
            logger.warning("model-memory pass failed: %s", type(error).__name__)
        if run.cancel.is_set():
            raise asyncio.CancelledError
        if record is None:
            # Nothing re-verified (a stored record that no longer re-binds is replaced, never
            # kept): say why there is no confirmation.
            record = {
                "schema": MODEL_MEMORY_SCHEMA,
                "label": MODEL_MEMORY_LABEL,
                "status": "not_confirmed",
                "reason_code": reason,
                "waived_cap": MODEL_MEMORY_WAIVED_CAP,
                "reference": None,
            }
        await self._merge(run, {"model_memory_pass": record})
        if all(
            model_memory_record_is_intact(record, job_id=run.job_id, candidate_sha256=c.sha256)
            for c in run.candidates
        ):
            run.caps.discard(IDENTITY_UNREFERENCED)

    async def _generate(
        self,
        run: _Run,
        limits: GeneratorLimits,
        prompt: str,
        references: tuple[bytes, ...],
        resume: _ResumePoint | None = None,
        *,
        reseed: tuple[GenerationCall, ...] | None = None,
        one_call: GenerationCall | None = None,
    ) -> tuple[list[int], str | None]:
        """Run the generator calls of one job in one heavy hold, keeping every candidate
        produced so far if the deadline hits. The same generator serves every call.

        A resumed run (decision 246 a) keeps the candidates that re-verified, generates only
        the seeds neither a candidate nor a failed call covers, and continues with the
        original seeds. A hosted generator is never called again after a restart: its calls
        that may have reached the provider stay charged (GEN-GEMINI-WIRING) and the rest are
        not sent without the rights the dead process held; those slots stay missing.

        ``reseed`` is one count-reseed round (decision 295 F3): exactly these calls, never
        resumed, and its outcome is returned for the round record. The first round's
        ``generation`` record and caps stay as they were, and a job deadline is re-raised
        with no cap so the caller keeps the verdicts it already has.

        ``one_call`` is a pre-admitted, single original-prompt dispatch (decision 1040).
        It uses the same output checks and deadlines and cannot retry.
        """

        stages = self._stages
        submission = run.submission
        admission = self._settings.admission
        calls: tuple[GenerationCall, ...]
        if one_call is not None:
            calls = (one_call,)
        elif reseed is not None:
            calls = reseed
        else:
            calls = stages.plan_calls(submission.generator_id, run.n, submission.seed)
        failed_seeds: list[int] = []
        last_failure: str | None = None
        if resume is not None and resume.entry == "generating":
            failed_seeds = list(resume.failed_seeds)
            last_failure = resume.last_failure
            covered = {item.seed for item in run.candidates if item.seed is not None}
            covered.update(failed_seeds)
            runs = remaining_ranges([(call.seed, call.n) for call in calls], covered)
            if limits.cloud:
                # Never re-sent: a call that may have reached the provider stays charged, and
                # the rest would need rights the dead process held (GEN-GEMINI-WIRING).
                for seed, count in runs:
                    failed_seeds.extend(range(seed, seed + count))
                if runs:
                    last_failure = (
                        CLOUD_DISPATCH_INTERRUPTED
                        if any(item["status"] == CLOUD_DISPATCHING for item in run.cloud_calls)
                        else CLOUD_NOT_REDISPATCHED
                    )
                calls = ()
            else:
                calls = tuple(GenerationCall(seed, count) for seed, count in runs)
        expected = dict(limits.identity)

        inflight: list[GenerationCall] = []

        async def ingest(call: GenerationCall, chunk: GeneratedChunk) -> None:
            """Validate and store one chunk; a partial chunk records its missing seeds."""

            nonlocal last_failure
            if dict(chunk.identity) != expected:
                raise StageFailureError("generator_identity_mismatch")
            sizes = {len(chunk.images), len(chunk.seeds), len(chunk.sha256s)}
            if chunk.failure is None:
                if sizes != {call.n}:
                    raise StageFailureError("generator_output_invalid")
            else:
                inside = all(call.seed <= seed < call.seed + call.n for seed in chunk.seeds)
                increasing = all(a < b for a, b in zip(chunk.seeds, chunk.seeds[1:], strict=False))
                if (
                    len(sizes) != 1
                    or not 1 <= len(chunk.images) <= call.n
                    or not (inside and increasing)
                ):
                    raise StageFailureError("generator_output_invalid")
            produced = zip(chunk.images, chunk.seeds, chunk.sha256s, strict=True)
            for data, seed, claimed in produced:
                digest = hashlib.sha256(data).hexdigest()
                if digest != claimed:
                    raise StageFailureError("candidate_digest_mismatch")
                index = len(run.candidates)
                try:
                    header = read_encoded_image_header(
                        data, max_image_pixels=limits.candidate_max_pixels
                    )
                except ValueError:
                    raise StageFailureError("generator_output_invalid") from None
                if self._resume:
                    # The seed is durable BEFORE the bytes, so a crash between the two leaves
                    # a progress entry without an artifact (re-generated), never the reverse.
                    await self._save_progress(
                        run, failed_seeds, last_failure, extra=_Stored(index, seed, digest, data)
                    )
                await self._put_artifact(
                    run, "candidate", index, data, media_type=header.media_type
                )
                run.candidates.append(_Stored(index, seed, digest, data))
            if chunk.failure is not None:
                last_failure = (
                    chunk.failure if _CODE.fullmatch(chunk.failure) else "generator_failed"
                )
                kept = set(chunk.seeds)
                failed_seeds.extend(
                    seed for seed in range(call.seed, call.seed + call.n) if seed not in kept
                )

        async def settle(call: GenerationCall, chunk: GeneratedChunk | str) -> None:
            """Account one finished call: a failure code fails its seeds, a chunk is kept."""

            nonlocal last_failure
            if isinstance(chunk, str):
                last_failure = chunk
                failed_seeds.extend(range(call.seed, call.seed + call.n))
            else:
                await ingest(call, chunk)

        async def windowed(width: int) -> None:
            """Keep up to ``width`` local calls in flight (decision 282a: the rest queued),
            ingesting strictly in plan order so candidate indexes and seeds stay deterministic.

            Every started call is awaited or cancelled before this returns or raises, so none
            outlives the heavy hold (job cancel, deadline, overrun or a failure).
            """

            queued = list(calls)
            started: list[tuple[GenerationCall, asyncio.Task[GeneratedChunk | str]]] = []
            try:
                while queued or started:
                    if run.cancel.is_set():
                        raise asyncio.CancelledError
                    while queued and len(started) < width:
                        call = queued.pop(0)
                        task = asyncio.create_task(
                            self._call_with_retry(run, call, prompt, references, admission)
                        )
                        started.append((call, task))
                        inflight.append(call)
                    call, task = started[0]
                    chunk = await task
                    started.pop(0)
                    await settle(call, chunk)
                    inflight.remove(call)
                    if self._resume:
                        await self._save_progress(run, failed_seeds, last_failure)
            finally:
                for _, task in started:
                    task.cancel()
                if started:
                    await asyncio.gather(*(task for _, task in started), return_exceptions=True)

        async def loop() -> None:
            width = _parallel_calls(self._settings, submission.generator_id)
            if one_call is None and not limits.cloud and width > 1:
                await windowed(width)
                return
            cloud_deadline = (
                asyncio.get_running_loop().time()
                + min(self._remaining(run), self._settings.deadlines.generation_seconds)
                if limits.cloud
                else None
            )
            for call in calls:
                if run.cancel.is_set():
                    raise asyncio.CancelledError
                inflight[:] = [call]
                if self._resume and limits.cloud:
                    # Written BEFORE the request leaves: a restart that finds the entry
                    # unfinished treats the call as sent and charged and never sends it again.
                    run.cloud_calls.append(
                        {"seed": call.seed, "n": call.n, "status": CLOUD_DISPATCHING}
                    )
                    await self._save_progress(run, failed_seeds, last_failure)
                chunk = await self._call_with_retry(
                    run,
                    call,
                    prompt,
                    references,
                    admission,
                    cloud_deadline=cloud_deadline,
                    allow_retry=one_call is None,
                )
                await settle(call, chunk)
                inflight.clear()
                if self._resume:
                    for entry in run.cloud_calls:
                        if entry["seed"] == call.seed and entry["n"] == call.n:
                            entry["status"] = CLOUD_FINISHED
                    await self._save_progress(run, failed_seeds, last_failure)

        async def salvage() -> None:
            """Keep the paid images a cut-off hosted call finished (overrun or job deadline)."""

            for call in inflight:
                for chunk in run.salvaged:
                    try:
                        await ingest(call, chunk)
                    except StageFailureError as error:
                        run.record.setdefault("generator_errors", []).append(error.code)
            run.salvaged.clear()

        try:
            await self._stage(
                run,
                "generation",
                self._settings.deadlines.generation_seconds,
                loop,
                heavy=bool(calls) and not limits.cloud,
            )
        except _StageOverrunError:
            # The stage's seconds are spent, the job deadline is not: the call in flight
            # fails, nothing more starts (the stage budget is the bound), and the finished
            # candidates are kept and verified, capped ``n_incomplete`` (F1).
            await salvage()
            last_failure = "generation_timeout"
            for call in inflight:
                stored = {item.seed for item in run.candidates}
                failed_seeds.extend(
                    seed
                    for seed in range(call.seed, call.seed + call.n)
                    if seed not in stored and seed not in failed_seeds
                )
        except _DeadlineExceededError:
            await salvage()
            if reseed is not None:
                raise
            run.caps.update({CAP_DEADLINE, CAP_N_INCOMPLETE})
            run.record["generation"] = _generation_document(run, failed_seeds, last_failure)
            raise
        if reseed is not None:
            return failed_seeds, last_failure
        run.record["generation"] = _generation_document(run, failed_seeds, last_failure)
        if not run.candidates:
            raise StageFailureError(last_failure or "generator_failed")
        if len(run.candidates) < run.n:
            run.caps.add(CAP_N_INCOMPLETE)
        return failed_seeds, last_failure

    async def _call_with_retry(
        self,
        run: _Run,
        call: GenerationCall,
        prompt: str,
        references: tuple[bytes, ...],
        admission: Any,
        *,
        cloud_deadline: float | None = None,
        allow_retry: bool = True,
    ) -> GeneratedChunk | str:
        """One generator call; ``overloaded`` is retried a bounded number of times inside
        the stage deadline. Returns the failure code on a chunk failure (other chunks still
        run); a different generator is never tried."""

        context = replace(run.context(), stopped=partial(self._durably_stopped, run))
        if cloud_deadline is not None:
            context = replace(context, deadline_monotonic=cloud_deadline)
        payload = run.record.get("reference_payload")

        def dispatched(positions: tuple[int, ...]) -> None:
            if run.original_prompt_transport_attempts is not None:
                run.original_prompt_transport_attempts += 1
                run.prompt_texts = PromptTexts(prompt, None)
                run.record["prompt"].update(
                    prompt_text_record(prompt, None, self._settings.prompt_text_record)
                )
            if isinstance(payload, dict):
                origins = tuple(run.reference_origins[position] for position in positions)
                users = origins.count("user")
                payload["sent"] = max(payload["sent"], len(origins) - users)
                payload["user_sent"] = max(payload["user_sent"], users)
                payload["wire_sent"] = max(payload["wire_sent"], len(positions))
                payload["reserve_used"] = max(payload["reserve_used"], origins.count("reserve"))
                payload["dispatches"] += 1
            if positions and "reference_send" in run.record:
                run.record["reference_send"]["transmitted"] = True

        retries = admission.generator_busy_retries if allow_retry else 0
        for attempt in range(retries + 1):
            await self._check_stage_admission(run)
            token = GENERATION_DISPATCH.set(dispatched)
            try:
                return await self._stages.generate_call(context, call, prompt, references)
            except GeneratorCallError as failure:
                run.record.setdefault("generator_errors", []).append(failure.code)
                return failure.code
            except GenerationError as error:
                run.record.setdefault("generator_errors", []).append(error.code)
                if error.code == "overloaded":
                    if attempt < retries:
                        await self._sleep(bounded_wait(admission.generator_busy_backoff_seconds))
                        continue
                    return "generator_busy"
                return "generator_failed"
            finally:
                GENERATION_DISPATCH.reset(token)
        return "generator_busy"

    # --- selection and the terminal write --------------------------------------------

    async def _store_verdict_record(self, pending: _Pending) -> None:
        """Keep the ranked verdicts as evidence a restart can re-hash (decision 247).

        A record that cannot be stored is not an error of the job: the wait is still valid,
        but after a restart it can only end ``needs_review`` (nothing to re-check).
        """

        run = pending.run
        document = _verdict_record_document(
            pending,
            request_sha256=run.submission.sha256(),
            config_sha256=self._config_sha256,
        )
        data = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
        try:
            artifact = await self._put_artifact(
                run, "verdicts", 0, data, media_type="application/json"
            )
        except _SupersededError:
            raise
        except Exception as error:
            logger.error(
                "generation job %s verdict record not stored: %s", run.job_id, type(error).__name__
            )
            return
        run.record["verdict_record_sha256"] = artifact.sha256

    async def _await_selection(self, pending: _Pending) -> None:
        run = pending.run
        await self._store_verdict_record(pending)
        update: dict[str, Any] = {"awaiting_since": self._clock().isoformat()}
        # E9: the top-ranked candidate is viewable while a person chooses, labelled so.
        top = pending.result.ranked[0] if pending.result.ranked else None
        stored = (
            None
            if top is None
            else next((item for item in run.candidates if item.index == top.candidate_index), None)
        )
        if top is not None and stored is not None and stored.sha256 == top.candidate_sha256:
            waiting = generation_label_for(
                "awaiting_selection",
                gate_passed=False,
                defect_reasons=tuple(item for item in top.reason_codes if item != PASS_REASON),
                cap_reasons=tuple(sorted(run.caps)),
            )
            update["deliverable"] = _Delivery(
                "generation", stored.index, stored.sha256, waiting, stored.sha256
            ).document(GenerationJobState.AWAITING_SELECTION)
        await self._advance(run, GenerationJobState.AWAITING_SELECTION, update)
        self._pending[run.job_id] = pending
        deadline = self._settings.acceptance.selection_deadline_seconds
        pending.timer = self._start_selection_timer(self._selection_timer(run.job_id, deadline))

    async def _selection_timer(self, job_id: str, seconds: float) -> None:
        await self._sleep(bounded_wait(seconds))
        pending = self._pending.get(job_id)
        if self._closing or pending is None:
            return
        settlement = self._own_selection(job_id, self._settle_live(pending, None, seconds=seconds))
        del self._pending[job_id]
        await asyncio.shield(settlement)

    async def _settle_live(
        self, pending: _Pending, selection: GenerationSelection | None, *, seconds: float = 0
    ) -> None:
        try:
            if selection is None:
                selection = resolve_selection(
                    pending.result,
                    self._settings.acceptance,
                    manual_choice=None,
                    waited_seconds=max(seconds, self._monotonic() - pending.started),
                )
            if selection is None:
                raise StageFailureError("selection_missing")
            await self._conclude_job(pending, selection)
        except Exception as error:
            logger.error(
                "generation job %s selection failed: %s", pending.run.job_id, type(error).__name__
            )
            await self._finalize_incident(pending.run, failure="internal_error")

    def _own_selection(self, job_id: str, settle: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        """Register before the caller removes the wait, with no intervening yield."""

        done = asyncio.Event()
        self._concluding[job_id] = done
        task = asyncio.create_task(settle)
        self._selection_settlements.add(task)

        def finished(result: asyncio.Task[None]) -> None:
            self._selection_settlements.discard(result)
            self._end_conclusion(job_id, done)
            if not result.cancelled():
                result.exception()

        task.add_done_callback(finished)
        return task

    def _end_conclusion(self, job_id: str, done: asyncio.Event) -> None:
        done.set()
        if self._concluding.get(job_id) is done:
            del self._concluding[job_id]

    async def _conclude(self, pending: _Pending, selection: GenerationSelection) -> None:
        """Write the one terminal state of a job that has a selected verdict.

        The job is registered as concluding for the whole call, whichever path got here, so
        ``cancel`` and ``aclose`` can wait for the terminal write.
        """

        job_id = pending.run.job_id
        done = asyncio.Event()
        self._concluding[job_id] = done
        try:
            await self._conclude_job(pending, selection)
        finally:
            self._end_conclusion(job_id, done)

    async def _conclude_job(self, pending: _Pending, selection: GenerationSelection) -> None:
        run = pending.run
        verdict = selection.verdict
        stored = next((c for c in run.candidates if c.index == verdict.candidate_index), None)
        facts = _Facts(
            job_id=run.job_id,
            job_caps=frozenset(run.caps),
            stage_failure=None,
            verdict=verdict,
            selection_status=selection.selection_status,
            stored_sha256=None if stored is None else stored.sha256,
            ledger_sha256=pending.ledger_sha256,
            original_prompt_sha256=pending.original_prompt_sha256,
            references_sha256=pending.references_sha256,
            model_memory_waiver=_model_memory_waiver(
                run.record, run.job_id, None if stored is None else stored.sha256
            ),
            requires_reference_edit=(
                run.submission.input_image is not None and bool(run.submission.user_references)
            ),
            requires_mask_edit=run.submission.requested.user_mask is not None,
        )
        # The generation verdict alone first (it decides whether a correction runs), then the
        # same single writer once more with the correction claim: one terminal write follows.
        generation = _terminal_for_verdict(facts)
        correction, claim = await self._correct(pending, selection, generation, stored)
        decision = generation
        if correction is not None and correction.get("reason") == USER_MASK_OUTSIDE_CHANGE:
            decision = _Decision(GenerationJobState.COMPLETED_UNVERIFIED, USER_MASK_OUTSIDE_CHANGE)
        if claim is not None:
            # The bundle a claim must echo is the one the handoff froze (none while withheld);
            # an unset value matches no claim, so it fails closed.
            frozen = pending.frozen_service_ids
            bundle_id, bundle_sha256 = ("", "") if frozen is None else frozen
            decision = _terminal_for_verdict(
                replace(facts, bundle_id=bundle_id, bundle_sha256=bundle_sha256, correction=claim)
            )
            if (
                decision.passed
                and decision.deliverable == "correction"
                and run.text_plan is not None
            ):
                decision = await self._check_corrected_text(run, claim, decision)
                if not decision.passed and correction is not None:
                    correction.pop("delivered", None)
                    correction.update(status="not_corrected", reason=decision.reason)
        decision, correction = await self._check_corrected_candidate_leak(
            pending, verdict, stored, decision, correction, claim
        )
        if run.shutdown and correction is not None and correction.get("status") == "interrupted":
            # Interrupt policy (decision 253): a graceful stop in the correction stage ends the
            # job exactly as a crash does, never in the generation verdict's own terminal.
            decision = _Decision(
                GenerationJobState.FAILED,
                "correction_interrupted",
                generation_passed=generation.passed,
            )
        if (
            decision.state is GenerationJobState.FAILED
            and stored is not None
            and not await self._candidate_intact(run.job_id, stored.index, stored.sha256)
        ):
            stored = None  # Q2: a candidate the store no longer holds intact is not delivered
        update = self._verdict_terminal_record(
            pending, selection, stored, decision, generation, correction, claim
        )
        correction_cancel = None
        if correction is not None and "source_sha256" in correction:
            # The correction handoff bound a generation result before correction could run.
            # On a late cancel only that result and the cancelled handoff are eligible.
            cancelled_correction: dict[str, Any] = {
                key: correction[key]
                for key in (
                    "policy",
                    "correction_job_id",
                    "source_sha256",
                    "candidate_index",
                    "ledger_sha256",
                    "generation_bundle_sha256",
                    "bundle_id",
                    "bundle_sha256",
                    "frozen_bundle_withheld",
                )
                if key in correction
            }
            cancelled_correction.update(status="cancelled", reason=CANCELLED_BY_CALLER)
            cancelled_update = self._verdict_terminal_record(
                pending, selection, stored, generation, generation, cancelled_correction
            )
            correction_cancel = generation.state, generation.reason, cancelled_update
        await self._finalize(
            run.job_id,
            decision.state,
            decision.reason,
            update,
            epoch=run.resumes,
            correction_cancel=correction_cancel,
        )

    async def _check_corrected_text(
        self, run: _Run, claim: _CorrectionClaim, decision: _Decision
    ) -> _Decision:
        assert self._corrector is not None and run.text_plan is not None
        deadline = min(
            run.deadline_monotonic,
            self._monotonic() + self._settings.deadlines.verification_seconds,
        )
        try:
            async with asyncio.timeout(max(0.0, deadline - self._monotonic())):
                data, _media = await self._corrector.result_bytes(
                    claim.correction_job_id, claim.result_sha256
                )
                plan = run.text_plan
                if claim.text_scope is not None:
                    plan = claim.text_scope.bind(
                        plan,
                        source_sha256=claim.source_sha256,
                        candidate=data,
                        candidate_sha256=claim.result_sha256,
                    )
                evidence = await self._check_candidate_text(
                    run, data, claim.result_sha256, deadline, bound_plan=plan
                )
        except Exception:
            evidence = TextEvidence(
                claim.result_sha256,
                run.text_plan.sha256,
                TextOutcome.UNVERIFIED,
                "text_corrected_candidate_unavailable",
            )
        run.record["corrected_candidate_text"] = evidence.document()
        if evidence.outcome is TextOutcome.PASSED:
            return decision
        status = (
            GenerationJobState.NOT_COMPLETED
            if evidence.outcome is TextOutcome.FAILED
            else GenerationJobState.NEEDS_REVIEW
        )
        return _Decision(status, evidence.reason, generation_passed=decision.generation_passed)

    async def _check_corrected_candidate_leak(
        self,
        pending: _Pending,
        verdict: CandidateVerdict | _RestoredVerdict | None,
        stored: _Stored | None,
        decision: _Decision,
        correction: dict[str, Any] | None,
        claim: _CorrectionClaim | None,
    ) -> tuple[_Decision, dict[str, Any] | None]:
        """Check the correction image this job would deliver; withhold it unless it is clean.

        What is delivered is read from :meth:`_delivery_for`, the decision the terminal record
        writes, in every state. A bound pass is checked even when the generation image wins its
        tie, because the pass itself rests on the corrected image.
        """

        leak_settings = self._settings.acceptance.candidate_leak_check
        if leak_settings.mode != "ocr":
            return decision, correction
        delivery = self._delivery_for(pending.run, verdict, stored, decision, correction, claim)
        target_source: object
        if claim is not None and decision.passed and decision.deliverable == "correction":
            target_job_id, target_sha256 = claim.correction_job_id, claim.result_sha256
            target_source = claim.source_sha256
        elif (
            delivery is not None
            and delivery.kind == "correction"
            and delivery.correction_job_id is not None
        ):
            target_job_id, target_sha256 = delivery.correction_job_id, delivery.sha256
            target_source = None if correction is None else correction.get("source_sha256")
        else:
            return decision, correction

        run = pending.run
        deadline = min(
            run.deadline_monotonic,
            self._monotonic() + self._settings.deadlines.verification_seconds,
        )
        status: Literal["passed", "no_reference", "leak_detected", "unavailable"]
        reason: str
        try:
            if self._corrector is None:
                raise RuntimeError("corrector_unavailable")
            async with asyncio.timeout(max(0.0, deadline - self._monotonic())):
                data, _media = await self._corrector.result_bytes(target_job_id, target_sha256)
            if hashlib.sha256(data).hexdigest() != target_sha256:
                raise ValueError("corrected_bytes_mismatch")
            max_candidate_pixels = (
                self._edit_receiving_limits().corrected_max_pixels
                if run.submission.input_image is not None
                else self._stages.limits(run.submission.generator_id).candidate_max_pixels
            )
            candidate_index = 0 if stored is None else stored.index
            candidate_seed = None if stored is None else stored.seed
            corr_candidate = candidate_payload(
                candidate_index,
                candidate_seed,
                data,
                target_sha256,
                max_image_pixels=max_candidate_pixels,
            )
            inputs = pending.correction_media_inputs
            media_authority = run.media_authority
            if (
                inputs is None
                or inputs.correction_job_id != target_job_id
                or stored is None
                or inputs.source_sha256 != stored.sha256
                or target_sha256 not in inputs.result_sha256s
                or media_authority is None
            ):
                media_authority = None
            else:
                media_authority = media_authority.with_correction_inputs(inputs)
            source_text = self._corrected_source_text(pending, stored, target_job_id, target_source)
            evidence = await check_image_candidate_leak(
                candidate=corr_candidate,
                original_prompt=run.submission.prompt,
                original_prompt_sha256=pending.original_prompt_sha256,
                references=pending.references,
                extra_reference_images=run.extra_reference_images,
                reference_concepts=run.reference_concepts,
                settings=leak_settings,
                readers=() if self._leak_readers is None else self._leak_readers,
                allow_cloud=run.submission.allow_cloud,
                cloud_authorized=self._cloud_authorized,
                media_authority=media_authority,
                job_id=run.job_id,
                deadline_monotonic=deadline,
                reference_ocr_cache=run.reference_ocr_cache,
                source_text=source_text,
                ledger_sha256=pending.ledger_sha256,
            )
            status, reason = evidence.status, evidence.reason
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if is_release_refusal(error):
                raise
            status, reason = "unavailable", "corrected_leak_check_unavailable"
        run.record["corrected_candidate_leak"] = {
            "status": status,
            "reason": reason,
            "candidate_sha256": target_sha256,
        }
        if status == "leak_detected":
            if correction is not None:
                correction.pop("delivered", None)
                correction.update(status="not_corrected", reason=CANDIDATE_REFERENCE_TEXT_LEAK)
            return (
                _Decision(
                    GenerationJobState.NOT_COMPLETED,
                    CANDIDATE_REFERENCE_TEXT_LEAK,
                    generation_passed=decision.generation_passed,
                ),
                correction,
            )
        if status == "unavailable":
            if correction is not None:
                correction.pop("delivered", None)
                correction.update(status="not_corrected", reason=CANDIDATE_LEAK_CHECK_UNAVAILABLE)
            # Only a pass loses its state here; any other job keeps the one it already had.
            next_state = (
                GenerationJobState.COMPLETED_UNVERIFIED if decision.passed else decision.state
            )
            return (
                _Decision(
                    next_state,
                    CANDIDATE_LEAK_CHECK_UNAVAILABLE,
                    generation_passed=decision.generation_passed,
                ),
                correction,
            )
        return decision, correction

    def _corrected_source_text(
        self,
        pending: _Pending,
        stored: _Stored | None,
        target_job_id: str,
        target_source: object,
    ) -> SourceTextEvidence | None:
        """R-262: source-text evidence for a corrected or offered image of a typed source edit.

        The scope is rebuilt from the pending job, so a baseline captured under another job,
        prompt, ledger or reference roster no longer binds. The held baseline is used only when
        the correction edited the adopted source itself; otherwise the check has no baseline and
        an attributed match is unavailable. Other flows get ``None`` (unchanged matcher).
        """

        run = pending.run
        if run.submission.input_image is None:
            return None
        scope = self._source_text_scope(
            run,
            ledger_sha256=pending.ledger_sha256,
            original_prompt_sha256=pending.original_prompt_sha256,
            references=pending.references,
        )
        if scope is None:
            return None
        held = run.source_text
        inputs = pending.correction_media_inputs
        bound = (
            held is not None
            and stored is not None
            and stored.sha256 == scope.prepared_sha256
            and target_source == scope.prepared_sha256
            and (inputs is None or inputs.correction_job_id == target_job_id)
        )
        return SourceTextEvidence(scope, held.baseline if bound and held is not None else None)

    def _delivery_for(
        self,
        run: _Run,
        verdict: CandidateVerdict | _RestoredVerdict | None,
        stored: _Stored | None,
        decision: _Decision,
        correction: Mapping[str, Any] | None,
        claim: _CorrectionClaim | None,
    ) -> _Delivery | None:
        """The one delivery decision of a concluded verdict.

        The terminal record writes it, and every check that depends on which image is delivered
        reads it, so no second predicate can disagree with what the user receives.
        """

        extra_reasons = (
            (decision.reason,)
            if not decision.passed
            and decision.reason
            in {
                CANDIDATE_REFERENCE_TEXT_LEAK,
                CANDIDATE_LEAK_CHECK_UNAVAILABLE,
                INPUT_REFERENCE_EDIT_UNVERIFIED,
                INPUT_MASK_EDIT_UNVERIFIED,
                USER_MASK_OUTSIDE_CHANGE,
            }
            else ()
        )
        offered = _correction_image(correction)
        if (
            decision.reason == USER_MASK_OUTSIDE_CHANGE
            and offered is not None
            and stored is not None
            and offered.label.reason_codes[:1] == (USER_MASK_OUTSIDE_CHANGE,)
        ):
            return _Delivery(
                "correction",
                stored.index,
                offered.sha256,
                offered.label,
                stored.sha256,
                offered.sha256,
                offered.correction_job_id,
            )
        return _choose_deliverable(
            decision,
            verdict=verdict,
            candidate_index=None if stored is None else stored.index,
            candidate_sha256=None if stored is None else stored.sha256,
            caps=tuple(sorted(run.caps)),
            claim=claim,
            offered=offered,
            extra_reasons=extra_reasons,
            unplanned_edit=self._delivers_unplanned_edit(run),
        )

    def _verdict_terminal_record(
        self,
        pending: _Pending,
        selection: GenerationSelection,
        stored: _Stored | None,
        decision: _Decision,
        generation: _Decision,
        correction: dict[str, Any] | None,
        claim: _CorrectionClaim | None = None,
    ) -> dict[str, Any]:
        run = pending.run
        verdict = selection.verdict
        state, reason = decision.state, decision.reason
        memory_waiver = _model_memory_waiver(
            run.record, run.job_id, None if stored is None else stored.sha256
        )
        passed, unverifiable = verdict_measurement_flags(verdict)
        source_only = generation.reason in {
            INPUT_REFERENCE_EDIT_UNVERIFIED,
            INPUT_MASK_EDIT_UNVERIFIED,
        }
        outside_change = decision.reason == USER_MASK_OUTSIDE_CHANGE
        if source_only or outside_change:
            passed, unverifiable = False, True
        update: dict[str, Any] = {
            **run.record,
            "caps": sorted(run.caps),
            "timeline": run.timeline,
            "requirement_verdicts": self._requirement_verdicts(verdict),
            "result": {
                "selected_candidate": verdict.candidate_index,
                "selection_status": selection.selection_status,
                "status": (
                    FinalResultStatus.COMPLETED_UNVERIFIED.value
                    if source_only or outside_change
                    else verdict.status.value
                ),
                "passed": decision.passed,
                "reason_codes": (
                    [decision.reason]
                    if outside_change
                    else [generation.reason]
                    if source_only
                    else list(verdict.reason_codes)
                ),
            },
            # PM-5: one aggregate measurement record per job (the selected candidate's flags;
            # the human label is added by the evaluation, never here).
            "measurement": {
                "candidates": len(run.candidates),
                "automatic_passes": (
                    0 if source_only or outside_change else len(pending.result.automatic_passes)
                ),
                "selected_passed": passed,
                "selected_unverifiable": unverifiable,
            },
        }
        if pending.licence:
            update["licence"] = pending.licence
        if state is GenerationJobState.FAILED:
            update["failure"] = reason
        if decision.passed:
            update["pass_proof"] = {
                "verdict_candidate_sha256": verdict.candidate_sha256,
                "ledger_sha256": pending.ledger_sha256,
                "references_sha256": pending.references_sha256,
                "selection_status": selection.selection_status,
            }
            if claim is not None and decision.deliverable == "correction":
                update["pass_proof"].update(
                    {
                        "deliverable": "correction",
                        "correction_job_id": claim.correction_job_id,
                        "correction_source_sha256": claim.source_sha256,
                        "correction_result_sha256": claim.result_sha256,
                        "bundle_id": claim.bundle_id,
                        "bundle_sha256": claim.bundle_sha256,
                    }
                )
        if correction is not None:
            update["correction"] = correction
            # The generation verdict stays truthful beside a corrected pass.
            update["result"]["generation_passed"] = generation.passed
        if decision.passed and memory_waiver:
            # Only a pass carries the label; a job that did not pass keeps the record alone.
            _stamp_model_memory_label(update)
        # Every job that has an image delivers it: the label comes from the one label writer,
        # and the record is written in the same terminal write as the state.
        delivery = self._delivery_for(run, verdict, stored, decision, correction, claim)
        if delivery is not None:
            update["deliverable"] = delivery.document(state)
            if delivery.kind == "correction" and correction is not None:
                # R-238: the delivered image is the correction's, so its references' duties join
                # the generation's (one entry per rights version). An unreadable correction
                # report is said so, never recorded as an empty list.
                try:
                    merged = merge_licence(pending.licence, correction.get("licence", ()))
                except LicenceProvenanceError:
                    merged = list(pending.licence)
                    update["licence_unreadable"] = True
                if correction.get("licence_unreadable"):
                    update["licence_unreadable"] = True
                if merged:
                    update["licence"] = merged
            update["result"]["label"] = delivery.label.label
            if decision.passed and memory_waiver:
                update["deliverable"]["model_memory_label"] = MODEL_MEMORY_LABEL
            if "deliverable" in update.get("pass_proof", {}):
                # The proof keeps the correction's evidence; its deliverable is the served image.
                update["pass_proof"]["deliverable"] = delivery.kind
        return update

    # --- generate-then-correct (GEN-CORRECT) -------------------------------------------

    def _delivers_unplanned_edit(self, run: _Run) -> bool:
        """Whether a plan-less edit of this job is delivered over its equally labelled source."""

        return self._planless_edit.deliver_edit and run.submission.input_image is not None

    def _planless_edit_scoped(self, submission: ResolvedSubmission) -> bool:
        """Whether the profile lets this request's edit go without a plan, inside a scope the
        request named or the profile implies."""

        options = self._planless_edit
        return (
            options.from_generation
            and submission.input_image is not None
            and (
                submission.requested.user_mask is not None
                or submission.requested.edit_scope is not None
                or options.implied_whole_image_scope
            )
        )

    def _unusable_reply_dispatch(self, submission: ResolvedSubmission) -> bool:
        """Decision 1066: whether this edit may go on when its planner reply is unusable.

        A likeness block, an exact-text check or an enhanced prompt nobody may leave out (the
        last without ``carry_unsent_inputs``) needs the planner, so such a job keeps its stop.
        """

        options = self._planless_edit
        return (
            options.after_unusable_reply
            and self._planless_edit_scoped(submission)
            and not self._settings.likeness.block_named_persons
            and not self._text_check_requested(submission)
            and (submission.enhanced_prompt is None or options.carry_unsent_inputs)
        )

    def _planless_dispatch_possible(self, run: _Run) -> bool:
        """Whether an edit with an untrusted ledger may still be sent without a plan, so its
        correction is worth starting. The correction's own admission decides."""

        return "ledger_untrusted" in run.caps and self._planless_edit_scoped(run.submission)

    async def _correct(
        self,
        pending: _Pending,
        selection: GenerationSelection,
        decision: _Decision,
        stored: _Stored | None,
    ) -> tuple[dict[str, Any] | None, _CorrectionClaim | None]:
        """Run the optional correction of the selected candidate; the record it returns sits
        beside the unchanged generation result. Never raises. The claim is not None only for a
        verified full pass; :func:`_terminal_for_verdict` re-checks it before it can matter.

        A ``None`` record means the profile has no correction (the record then looks as before).
        """

        config = self._settings.correction
        if config is None or config.mode != "after_generation":
            return None, None
        policy = {"mode": config.mode, "correct_when": config.correct_when}
        run = pending.run
        if run.edit_reference_plan is None and "edit_reference_plan_sha256" in run.record:
            return {
                "status": "refused",
                "reason": "edit_reference_plan_mismatch",
                "policy": policy,
            }, None
        verdict = selection.verdict
        if decision.state is GenerationJobState.FAILED:
            reason = "generation_not_deliverable"
            return {"status": "skipped", "reason": reason, "policy": policy}, None
        requested_mask = run.submission.requested.user_mask
        if requested_mask is None and config.correct_when == "not_passed" and decision.passed:
            return {"status": "skipped", "reason": "candidate_passed", "policy": policy}, None
        # Decision 930: an attested wrong count of the selected candidate starts the count repair
        # (the same correction, with the verified counts and its own round cap); an unattested
        # count never does, and any other miss keeps the generic path below.
        repair = config.count_repair
        repair_counts = (
            count_repair_counts(verdict, repair.trigger)
            if repair.enabled and not decision.passed
            else ()
        )
        repair_facts = tuple(
            CountRepairFact(requirement_id, observed, required)
            for requirement_id, observed, required in repair_counts
        )
        # Decision 410: nothing but limits a correction cannot lift remains, so it only spends
        # time. ``always`` is the deployment's way to correct such a candidate anyway. An
        # attested wrong count is an edit target, so a count repair is never skipped here. Nor is
        # an edit the plan-less route may still send (decision 1052), here or below.
        planless = self._planless_dispatch_possible(run)
        limits = (
            correction_limits(verdict.status, run.caps, verdict.reason_codes)
            if requested_mask is None
            and config.correct_when == "not_passed"
            and not repair_facts
            and not planless
            else None
        )
        # These protocol caps limit the verdict. The user's samples still need an editor call.
        if (
            limits
            and run.edit_reference_plan is not None
            and run.submission.user_references
            and set(limits)
            <= {
                CAP_REFERENCE_SEND_DROPPED,
                REFERENCE_VERIFICATION_UNAVAILABLE,
                "editor_reference_limit",
            }
        ):
            limits = None
        if limits is not None:
            return {
                "status": "skipped",
                "reason": REASON_CORRECTION_SKIPPED_CAPPED,
                "capped_by": list(limits),
                "policy": policy,
            }, None
        # A verdict with no violated mandatory row (unverifiable rows, verifier uncertainty, an
        # absent count route) names nothing to repair; the job keeps the verdict's own state. An
        # unverified text scope is a repair target of its own: the correction can return the
        # reviewed scope the handoff asks for (text_plan_sha256 below), so it always runs.
        text_scope_unverified = (
            run.text_plan is not None and run.text_plan.problem == "text_scope_unverified"
        )
        if (
            config.correct_when == "not_passed"
            and not repair_facts
            and not planless
            and not text_scope_unverified
            and requested_mask is None
            and not (run.submission.input_image is not None and run.submission.user_references)
            and nothing_violated(verdict.status, verdict.violated_count)
        ):
            return {
                "status": "skipped",
                "reason": REASON_CORRECTION_SKIPPED_NOTHING_VIOLATED,
                "violated_count": verdict.violated_count,
                "unverifiable_count": verdict.unverifiable_count,
                "policy": policy,
            }, None
        corrector = self._corrector
        ledger = pending.ledger
        if (
            corrector is None
            or ledger is None
            or stored is None
            or hashlib.sha256(stored.data).hexdigest() != stored.sha256
            or stored.sha256 != verdict.candidate_sha256
            or ledger.sha256 != pending.ledger_sha256
            or ledger.original_prompt_sha256 != _sha256_text(run.submission.prompt)
        ):
            # The bytes or the ledger are not the ones the verdict names: nothing is handed over.
            reason = "handoff_binding_mismatch"
            return {"status": "refused", "reason": reason, "policy": policy}, None
        bundle = pending.bundle
        withheld: str | None = None
        try:
            service_bytes: bytes | None = None
            if bundle is not None and bundle.service_bundle_sha256 is not None:
                stored_service, _ = await self._db(
                    self._store.read_artifact, run.job_id, "service_bundle", 0
                )
                withheld = self._frozen_withheld(bundle, stored_service)
                if withheld is None and run.edit_bundle_withheld == CAP_REFERENCE_SEND_DROPPED:
                    withheld = run.edit_bundle_withheld
                if withheld is None:
                    service_bytes = stored_service
                elif run.edit_reference_plan is not None and withheld != run.edit_bundle_withheld:
                    return {
                        "status": "refused",
                        "reason": "edit_reference_plan_incomplete",
                        "policy": policy,
                    }, None
            job = await self._db(self._store.get_job, run.job_id)
            if job is None:
                raise StageFailureError("job_missing")
            user_references = self._correction_user_references(run)
            user_mask = None
            if requested_mask is not None:
                mask_bytes, mask_artifact = await self._db(
                    self._store.read_artifact, run.job_id, "request_mask", 0
                )
                if (mask_artifact.sha256, mask_artifact.media_type) != (
                    requested_mask.sha256,
                    requested_mask.media_type,
                ):
                    raise StageFailureError("user_mask_integrity")
                user_mask = (requested_mask, mask_bytes)
            generated_source = await self._generated_source(run, stored.sha256, job.actor_id)
            header = read_encoded_image_header(
                stored.data,
                max_image_pixels=(
                    self._edit_receiving_limits().candidate_max_pixels
                    if run.submission.input_image is not None
                    else self._stages.limits(run.submission.generator_id).candidate_max_pixels
                ),
            )
        except (GenerationJobStoreError, StageFailureError, ValueError):
            reason = "handoff_material_unavailable"
            return {"status": "refused", "reason": reason, "policy": policy}, None
        handoff = CorrectionHandoff(
            job_id=run.job_id,
            actor_id=job.actor_id,
            original_prompt=run.submission.prompt,
            candidate_index=stored.index,
            candidate_sha256=stored.sha256,
            candidate_bytes=stored.data,
            media_type=header.media_type,
            width=header.width,
            height=header.height,
            ledger=ledger,
            bundle=bundle,
            service_bundle_bytes=service_bytes,
            # Withheld: no reference blob reaches the correction (R3-REF-VERIFY).
            reference_blobs={} if withheld is not None else pending.images,
            allow_cloud=run.submission.allow_cloud,
            generator_identity=dict(run.record.get("generator_identity") or {}),
            attested_violations=tuple(
                AttestedViolation(requirement_id, provider_id, route)
                for requirement_id, provider_id, route in attested_violation_rows(
                    verdict,
                    ledger,
                    required_samples=(
                        user_references if run.submission.input_image is not None else ()
                    ),
                    references=pending.references,
                )
            ),
            frozen_bundle_withheld=withheld,
            user_references=user_references,
            user_reference_cloud_sha256s=tuple(
                item.sha256
                for item in run.submission.user_references or ()
                if item.allow_cloud_comparison
            ),
            edit_reference_plan=run.edit_reference_plan,
            count_receipt=run.count_receipt,
            edit_instruction=run.submission.input_image is not None,
            text_plan_sha256=(
                run.text_plan.sha256
                if run.text_plan is not None and text_scope_unverified
                else None
            ),
            count_repair=repair_facts,
            edit_scope=run.submission.requested.edit_scope,
            user_mask=user_mask,
            planner_stop=run.record.get(_PLANNER_STOP),
            source_generated=self._is_generated(run, stored),
            generated_source=generated_source,
            keep_unchanged=run.submission.requested.keep_unchanged,
        )
        pending.frozen_service_ids = handoff.frozen_service_ids
        bundle_id, bundle_sha256 = handoff.frozen_service_ids
        record: dict[str, Any] = {
            "policy": policy,
            # The link to the correction job (recovery keeps it; a restart abandons that job).
            "correction_job_id": corrector.job_id_for(run.job_id),
            "source_sha256": stored.sha256,
            "candidate_index": stored.index,
            "ledger_sha256": ledger.sha256,
            "generation_bundle_sha256": None if bundle is None else bundle.sha256,
            "bundle_id": bundle_id,
            "bundle_sha256": bundle_sha256,
        }
        if withheld is not None:
            record["frozen_bundle_withheld"] = withheld
        if (
            planless
            and self._planless_edit.carry_unsent_inputs
            and run.submission.enhanced_prompt is not None
        ):
            # Decision 1066: the editor gets the typed instruction alone; the job says what it
            # carried and did not send.
            record["unsent_inputs"] = [INPUT_ENHANCED_PROMPT]
        if repair.enabled:
            # The correction's own re-verification decides the result (never this record).
            record["count_repair"] = {
                "trigger": repair.trigger,
                "triggered": bool(repair_facts),
                "max_rounds": repair.max_rounds if repair_facts else None,
                "counts": [item.document() for item in repair_facts],
            }
        if run.shutdown:
            return {**record, "status": "interrupted", "reason": "service_closing"}, None
        if run.cancel.is_set():
            return {**record, "status": "cancelled", "reason": "cancelled_by_caller"}, None
        try:
            await self._advance(
                run,
                GenerationJobState.CORRECTING,
                {
                    # A wait's viewable candidate is not a delivery of this state.
                    "deliverable": None,
                    "requirement_verdicts": self._requirement_verdicts(verdict),
                    # The selected candidate stays available if the stage is interrupted.
                    "result": {
                        "selected_candidate": verdict.candidate_index,
                        "selection_status": selection.selection_status,
                        "status": verdict.status.value,
                        "passed": False,
                        "generation_passed": decision.passed,
                        "reason_codes": list(verdict.reason_codes),
                    },
                    "correction": {**record, "status": "running"},
                },
            )
        except StageFailureError as error:
            return {**record, "status": "refused", "reason": error.code}, None
        entry: dict[str, Any] = {
            "stage": "correction",
            "queued_at": self._monotonic(),
            "started_at": None,
        }
        run.timeline.append(entry)
        try:
            outcome = await self._run_correction(
                run, corrector, handoff, config.timeout_seconds, entry
            )
        finally:
            entry["finished_at"] = self._monotonic()
        part = self._correction_record(handoff, outcome)
        if (
            handoff.user_mask is not None
            and isinstance(outcome, CorrectionOutcome)
            and outcome.correction_job_id != record["correction_job_id"]
        ):
            return {**record, "status": "refused", "reason": "correction_binding_mismatch"}, None
        if (
            isinstance(outcome, CorrectionOutcome)
            and part["status"] != "binding_mismatch"
            and outcome.correction_job_id == record["correction_job_id"]
        ):
            pending.correction_media_inputs = outcome.media_inputs
            if handoff.user_mask is not None:
                part = await self._check_user_mask_result(
                    corrector, handoff, outcome, part, run.deadline_monotonic - self._monotonic()
                )
        return {**record, **part}, self._correction_claim(outcome, part)

    async def _check_user_mask_result(
        self,
        corrector: GenerationCorrector,
        handoff: CorrectionHandoff,
        outcome: CorrectionOutcome,
        part: dict[str, Any],
        remaining_seconds: float,
    ) -> dict[str, Any]:
        corrected = part["status"] == "corrected"
        digest = outcome.result_sha256 if corrected else outcome.delivered_sha256
        if not corrected and (digest is None or digest == handoff.candidate_sha256):
            return part
        assert handoff.user_mask is not None
        assert self._settings.request_images is not None
        threshold = self._user_mask_pixel_change_threshold
        assert threshold is not None
        try:
            if digest is None or digest == handoff.candidate_sha256:
                raise ValueError("masked correction has no distinct result")
            if corrected and outcome.delivered_sha256 not in (None, digest):
                raise ValueError("masked correction offered a different result")
            async with asyncio.timeout(remaining_seconds):
                data, _ = await corrector.result_bytes(outcome.correction_job_id, digest)
                if hashlib.sha256(data).hexdigest() != digest:
                    raise ValueError("masked correction result digest mismatch")
                count, outside = await run_non_abandonable_thread(
                    outside_user_mask_changes,
                    handoff.candidate_bytes,
                    data,
                    handoff.user_mask[1],
                    max_image_pixels=self._edit_receiving_limits().candidate_max_pixels,
                    threshold=threshold,
                )
        except Exception as error:
            if is_release_refusal(error):
                raise
            part.pop("delivered", None)
            return {**part, "status": "refused", "reason": "user_mask_result_unproven"}
        part["user_mask_comparison"] = {
            "source_sha256": handoff.candidate_sha256,
            "candidate_sha256": digest,
            "user_mask_sha256": handoff.user_mask[0].sha256,
            "changed_pixels": count,
            "outside_pixels": outside,
            "changed_share": count / outside,
            "pixel_change_threshold": threshold,
        }
        if count == 0:
            return part
        part.pop("delivered", None)
        if self._settings.request_images.outside_user_mask_change == "deliver_unverified":
            label = generation_label_for(
                "completed_unverified",
                gate_passed=False,
                defect_reasons=(USER_MASK_OUTSIDE_CHANGE,),
            )
            part["delivered"] = {"sha256": digest, **label.record()}
            return {**part, "status": "not_corrected", "reason": USER_MASK_OUTSIDE_CHANGE}
        return {**part, "status": "refused", "reason": USER_MASK_OUTSIDE_CHANGE}

    def _frozen_withheld(
        self, bundle: GenerationReferenceBundle, service_bytes: bytes
    ) -> str | None:
        """Why the correction may not reuse the frozen service bundle, or None (R3-REF-VERIFY).

        The stored service reply is digest-bound, so it cannot be trimmed to the kept
        references: a bundle with any member the verification did not keep is withheld whole,
        unless its pictures carry item parts (``frozen_kept_bindings`` then splits it per item).
        A reply that does not re-parse to the bundle the record names is withheld as well.
        """

        verification_on = self._settings.retrieval.reference_verification.mode != "off"
        if (
            bundle.reference_verification is None
            and not verification_on
            and not any(row.part is not None for row in bundle.allocations)
        ):
            return None
        try:
            service = parse_stored_bundle(service_bytes)
        except AutoReferenceClientError:
            return "frozen_bundle_unreadable"
        if (
            service.bundle_id != bundle.service_bundle_id
            or service.bundle_sha256 != bundle.service_bundle_sha256
        ):
            return "frozen_bundle_binding_mismatch"
        return frozen_bundle_withheld(
            bundle, frozen_member_bindings(service), verification_on=verification_on
        )

    @staticmethod
    def _correction_claim(
        outcome: CorrectionOutcome | tuple[str, str], part: Mapping[str, Any]
    ) -> _CorrectionClaim | None:
        """The pass claim of a bound, verified, uncapped correction; ``None`` otherwise."""

        if isinstance(outcome, tuple) or part.get("status") != "corrected":
            return None
        return _CorrectionClaim(
            correction_job_id=outcome.correction_job_id,
            source_sha256=outcome.source_sha256,
            ledger_sha256=outcome.ledger_sha256,
            bundle_id=outcome.bundle_id,
            bundle_sha256=outcome.bundle_sha256,
            result_sha256=outcome.result_sha256 or "",
            cap_reasons=outcome.cap_reasons,
            passed=outcome.passed,
            offered_sha256=outcome.delivered_sha256,
            text_scope=outcome.text_scope,
        )

    async def _run_correction(
        self,
        run: _Run,
        corrector: GenerationCorrector,
        handoff: CorrectionHandoff,
        timeout_seconds: int,
        entry: dict[str, Any],
    ) -> CorrectionOutcome | tuple[str, str]:
        """One bounded corrector call as a task a cancel can reach; returns the outcome or a
        ``(status, reason)`` pair. A failure, timeout or cancel never escapes: the generation
        result is delivered either way, and the corrector's release always runs."""

        async def call() -> CorrectionOutcome:
            async with asyncio.timeout(timeout_seconds):
                async with self._heavy.slot(_DEFAULT_PRIORITY):
                    await self._check_stage_admission(run)
                    entry["started_at"] = self._monotonic()
                    return await corrector.correct(handoff)

        task = asyncio.ensure_future(call())
        run.correction_task = task
        try:
            try:
                # A stop or cancel that landed while the ``correcting`` row was written.
                if run.shutdown or run.cancel.is_set():
                    task.cancel()
                await asyncio.wait({task})
            except asyncio.CancelledError:
                # The service is closing (a caller cancel reaches the task instead): the
                # corrector cancels its correction job and the generation result is kept.
                task.cancel()
                await asyncio.wait({task})
                return ("interrupted", "service_closing")
            if task.cancelled():
                if run.shutdown:
                    return ("interrupted", "service_closing")
                return ("cancelled", "cancelled_by_caller")
            error = task.exception()
            if error is None:
                return task.result()
            if isinstance(error, TimeoutError):
                return ("timed_out", "correction_timeout")
            logger.error(
                "generation job %s correction failed: %s", run.job_id, type(error).__name__
            )
            code = getattr(error, "code", None)
            if isinstance(code, str) and _CODE.fullmatch(code) is not None:
                return ("failed", code)
            return ("failed", "correction_failed")
        finally:
            run.correction_task = None
            with suppress(Exception):
                await asyncio.shield(corrector.release(run.job_id))

    @staticmethod
    def _correction_record(
        handoff: CorrectionHandoff, outcome: CorrectionOutcome | tuple[str, str]
    ) -> dict[str, Any]:
        """The correction half of the job record; digests echoed by the corrector must equal
        the handoff's, otherwise the outcome is recorded as a binding mismatch and nothing of
        it is trusted. The one exception is a job proven to have ended before its reference
        stage (:func:`_bundle_not_reached`): it stored no bundle to compare, and is recorded as
        not corrected with its own state and reason."""

        if isinstance(outcome, tuple):
            status, reason = outcome
            return {"status": status, "reason": reason}
        expected = (handoff.candidate_sha256, handoff.ledger.sha256, *handoff.frozen_service_ids)
        echoed = (
            outcome.source_sha256,
            outcome.ledger_sha256,
            outcome.bundle_id,
            outcome.bundle_sha256,
        )
        not_reached = echoed != expected and _bundle_not_reached(handoff, outcome)
        if (echoed != expected and not not_reached) or (
            outcome.frozen_reused_under_unproven_negation
            and (
                outcome.bundle_sha256 is None
                or CAP_REASON_NEGATION_SCOPE not in outcome.cap_reasons
            )
        ):
            return {
                "status": "binding_mismatch",
                "reason": "correction_binding_mismatch",
                "correction_job_id": outcome.correction_job_id,
            }
        # ``corrected`` is a verified full automatic pass only: a completed job that the
        # corrector could not prove (or one that carries a cap) is ``not_corrected``.
        verified = (
            outcome.passed
            and outcome.state == "completed"
            and re.fullmatch(r"[0-9a-f]{64}", outcome.result_sha256 or "") is not None
            and not outcome.cap_reasons
        )
        unproven = "correction_pass_unverified" if outcome.state == "completed" else outcome.state
        cause = (
            {"unverified_reason": outcome.unverified_reason}
            if not verified and outcome.unverified_reason is not None
            else {}
        )
        partial = (
            {"partial_result": dict(outcome.partial_result)}
            if outcome.partial_result is not None and not verified
            else {}
        )
        offer = (
            {"delivered": {"sha256": outcome.delivered_sha256, **dict(outcome.delivered_label)}}
            if outcome.delivered_sha256 is not None and outcome.delivered_label is not None
            else {}
        )
        reason = outcome.reason_code or unproven
        candidate_codes = (
            {"candidate_reason_codes": list(outcome.candidate_reason_codes)}
            if outcome.candidate_reason_codes and not verified
            else {}
        )
        if (
            any(item.required for item in handoff.user_references)
            and reason == _EDITOR_REFERENCES_UNSUPPORTED
        ):
            # E1c: the configured editor takes no references, so the edit job's were not sent;
            # the record says so in the request's own terms instead of the support stage's.
            reason = USER_REFERENCES_WITH_INPUT_IMAGE_UNSUPPORTED
        unsent = (
            {"user_references_not_sent": outcome.user_references_not_sent}
            if outcome.user_references_not_sent is not None
            else {}
        )
        # R-238: the correction's own entries sit beside the generation's, which the job-level
        # ``licence`` merges only when the correction's image is the one delivered.
        duties = {"licence": [dict(item) for item in outcome.licence]} if outcome.licence else {}
        unreadable = {"licence_unreadable": True} if outcome.licence_unreadable else {}
        frozen_reuse = (
            {"frozen_reused_under_unproven_negation": True}
            if outcome.frozen_reused_under_unproven_negation
            else {}
        )
        return {
            **cause,
            **partial,
            **offer,
            **unsent,
            **duties,
            **unreadable,
            **frozen_reuse,
            **(
                {}
                if outcome.reference_payload is None
                else {"reference_payload": dict(outcome.reference_payload)}
            ),
            **(
                {}
                if outcome.keep_unchanged is None
                else {"keep_unchanged": dict(outcome.keep_unchanged)}
            ),
            "status": "corrected" if verified else "not_corrected",
            "reason": reason,
            **({"bundle_not_reached": True} if not_reached else {}),
            **candidate_codes,
            "correction_job_id": outcome.correction_job_id,
            "state": outcome.state,
            "result_sha256": outcome.result_sha256,
            "cap_reasons": list(outcome.cap_reasons),
            "passed": outcome.passed,
        }

    def _restored_correction(self) -> dict[str, Any]:
        """A restored wait has no live ledger or bundle, so the correction is recorded as
        skipped (GEN-RESUME owns resuming it); absent while correction is off."""

        config = self._settings.correction
        if config is None or config.mode != "after_generation":
            return {}
        return {
            "correction": {
                "status": "skipped",
                "reason": "restored_after_restart",
                "policy": {"mode": config.mode, "correct_when": config.correct_when},
            }
        }

    async def _finalize_incident(
        self,
        run: _Run,
        *,
        failure: str | None,
        cancelled: bool = False,
        deadline: bool = False,
        shutdown: bool = False,
        unverified: str | None = None,
        review: str | None = None,
    ) -> None:
        state, reason = _incident_terminal(
            cancelled=cancelled,
            deadline=deadline or run.deadline_hit,
            shutdown=shutdown or run.shutdown,
            failure=failure,
            candidates=len(run.candidates),
            unverified=unverified,
            review=review,
        )
        update: dict[str, Any] = {
            **run.record,
            "caps": sorted(run.caps),
            "timeline": run.timeline,
            "failure": reason,
        }
        # No verdict exists: the first candidate the store still holds intact is delivered
        # (never position 0 blindly), labelled unverified.
        first = (
            await self._first_intact(run)
            if state in (GenerationJobState.COMPLETED_UNVERIFIED, GenerationJobState.FAILED)
            else None
        )
        if state is GenerationJobState.COMPLETED_UNVERIFIED and run.candidates and first is None:
            # It holds no image to call completed: the job ends failed under the same reason.
            state = GenerationJobState.FAILED
        if state is GenerationJobState.COMPLETED_UNVERIFIED and first is not None:
            update["result"] = {
                "selected_candidate": first.index,
                "selection_status": "unverified_default",
                "status": FinalResultStatus.COMPLETED_UNVERIFIED.value,
                "passed": False,
                "reason_codes": [reason],
            }
            label = generation_label_for(
                "completed_unverified",
                gate_passed=False,
                defect_reasons=(reason,),
                cap_reasons=tuple(sorted(run.caps)),
            )
            update["result"]["label"] = label.label
            update["deliverable"] = _Delivery(
                "generation", first.index, first.sha256, label, first.sha256
            ).document(state)
        elif state is GenerationJobState.FAILED and first is not None:
            # Q2: the run failed after it stored a candidate. Deliver the first intact one,
            # labelled unverified with the failure reason.
            delivery = _choose_deliverable(
                _Decision(state, reason),
                verdict=None,
                candidate_index=first.index,
                candidate_sha256=first.sha256,
                caps=tuple(sorted(run.caps)),
            )
            if delivery is not None:
                update["result"] = {
                    "selected_candidate": first.index,
                    "selection_status": "unverified_default",
                    "passed": False,
                    "reason_codes": [reason],
                    "label": delivery.label.label,
                }
                update["deliverable"] = delivery.document(state)
        if "result" not in update:
            # Preserve a correcting job's durable selection when an incident has no image.
            update.pop("requirement_verdicts", None)
        await self._finalize(run.job_id, state, reason, update, epoch=run.resumes)

    async def _first_intact(self, run: _Run) -> _Stored | None:
        """The first stored candidate, in order, the store still holds byte for byte."""

        for stored in run.candidates:
            if await self._candidate_intact(run.job_id, stored.index, stored.sha256):
                return stored
        return None

    async def _candidate_intact(self, job_id: str, index: int, sha256: str) -> bool:
        """True when the store still holds the candidate byte for byte (fail closed on error)."""

        try:
            return bool(await self._db(self._store.candidate_intact, job_id, index, sha256))
        except (GenerationJobStoreError, OSError, ValueError):
            return False

    # --- restored manual-selection waits (decisions 245, 247) --------------------------

    def _restored_wait_seconds(self, wait: _RestoredWait) -> float:
        return max(0.0, (self._clock() - wait.since).total_seconds())

    async def _select_restored(self, wait: _RestoredWait, choice: object) -> None:
        deadline = self._settings.acceptance.selection_deadline_seconds
        if self._restored_wait_seconds(wait) >= deadline:
            raise GenerationPipelineError("selection_deadline_expired", 409)
        if type(choice) is not int:
            raise GenerationPipelineError("selection_index_invalid", 400)
        if choice not in {index for index, _digest in wait.ranking}:
            raise GenerationPipelineError("selection_index_out_of_range", 400)
        # Every fallible read happens while the wait is still registered and its timer still
        # armed: a transient error is a retryable refusal and the deadline still applies.
        try:
            recheck = await self._recheck_restored(wait, choice)
        except Exception as error:
            logger.error(
                "generation job %s restored re-check failed: %s", wait.job_id, type(error).__name__
            )
            raise GenerationPipelineError("restored_recheck_unavailable", 503) from None
        self._require_open()
        if self._restored.get(wait.job_id) is not wait:
            raise GenerationPipelineError("job_already_terminal", 409)
        settlement = self._own_selection(
            wait.job_id, self._settle_restored(wait, choice, "manual", recheck)
        )
        del self._restored[wait.job_id]
        if wait.timer is not None:
            wait.timer.cancel()
        await asyncio.shield(settlement)

    async def _restored_timer(self, job_id: str, seconds: float) -> None:
        await self._sleep(bounded_wait(seconds))
        wait = self._restored.get(job_id)
        if self._closing or wait is None:
            return
        settlement = self._own_selection(
            job_id, self._settle_restored(wait, wait.ranking[0][0], "deadline_default")
        )
        del self._restored[job_id]
        await asyncio.shield(settlement)

    async def _settle_restored(
        self, wait: _RestoredWait, index: int, status: str, recheck: _Recheck | None = None
    ) -> None:
        try:
            if recheck is None:
                recheck = await self._recheck_restored(wait, index)
            await self._apply_restored(wait, index, status, recheck)
        except Exception as error:
            logger.error(
                "generation job %s restored wait failed: %s", wait.job_id, type(error).__name__
            )
            await self._finalize(
                wait.job_id,
                GenerationJobState.FAILED,
                "internal_error",
                {
                    **wait.record,
                    "failure": "internal_error",
                    **await self._restored_failed(wait, "internal_error"),
                },
                epoch=_resumes_of(wait.record),
            )

    async def _restored_failed(self, wait: _RestoredWait, reason: str) -> dict[str, Any]:
        """Q2 for a restored wait that failed with ``reason``: the first ranked candidate the
        store still holds intact (digest-bound, as for every other failed job), as the
        ``unverified`` image of the failed job. No intact candidate: no image."""

        caps = wait.record.get("caps")
        cap_reasons = (
            tuple(sorted(item for item in caps if isinstance(item, str)))
            if isinstance(caps, list)
            else ()
        )
        for index, digest in wait.ranking:
            if not await self._candidate_intact(wait.job_id, index, digest):
                continue
            delivery = _choose_deliverable(
                _Decision(GenerationJobState.FAILED, reason),
                verdict=None,
                candidate_index=index,
                candidate_sha256=digest,
                caps=cap_reasons,
            )
            if delivery is None:
                return {}
            return {
                "deliverable": delivery.document(GenerationJobState.FAILED),
                "result": {
                    "selected_candidate": index,
                    "selection_status": "unverified_default",
                    "passed": False,
                    "reason_codes": [reason],
                    "label": delivery.label.label,
                },
            }
        return {}

    async def _recheck_restored(self, wait: _RestoredWait, candidate_index: int) -> _Recheck:
        """Re-hash everything a restored pass would stand on; no state is changed here.

        Items in order: the stored candidate bytes against the ranked digest, the job head
        (state and configuration), the stored verdict record against the digest in the job
        record, and its bindings (job, request, configuration, planner ids, ledger, prompt,
        references, caps, candidate digest and rank order). A store refusal (missing, purged,
        tampered) is a failed item; any other error propagates to the caller, which keeps the
        wait selectable or ends the job ``failed``.
        """

        digest = dict(wait.ranking).get(candidate_index)
        try:
            data, _artifact = await self._db(
                self._store.read_artifact, wait.job_id, "candidate", candidate_index
            )
        except GenerationJobStoreError:
            return _Recheck(failure=_ITEM_CANDIDATE)
        if digest is None or hashlib.sha256(data).hexdigest() != digest:
            return _Recheck(failure=_ITEM_CANDIDATE)
        job = await self._db(self._store.get_job, wait.job_id)
        if job is None or job.state is not GenerationJobState.AWAITING_SELECTION:
            return _Recheck(failure="job_not_waiting")
        if job.config_sha256 != self._config_sha256:
            return _Recheck(failure="config_changed")
        recorded = job.record.get("verdict_record_sha256")
        if not isinstance(recorded, str) or _DIGEST.fullmatch(recorded) is None:
            return _Recheck(failure="verdict_record_missing")
        try:
            raw, _artifact = await self._db(self._store.read_artifact, wait.job_id, "verdicts", 0)
        except GenerationJobStoreError:
            return _Recheck(failure="verdict_record_unreadable")
        if hashlib.sha256(raw).hexdigest() != recorded:
            return _Recheck(failure="verdict_record_mismatch")
        verdict = _restored_verdict(raw, job, wait, candidate_index, self._config_sha256)
        if verdict is None:
            return _Recheck(failure="verdict_record_invalid")
        record = job.record
        request = record.get("request")
        checker = self._text_checker
        explicit = request.get("text_check") if isinstance(request, Mapping) else None
        if "candidate_text" not in record and (
            _request_needs_text_evidence(request)
            or (
                checker is not None
                and checker.can_attest
                and (explicit or checker.settings.default_mode) != "off"
            )
        ):
            return _Recheck(failure="restored_text_evidence_unavailable")
        caps = record.get("caps")
        generation = record.get("generation")
        adopted = isinstance(generation, Mapping) and generation.get("source") == "input_image"
        direct_edit = adopted or (
            isinstance(request, Mapping) and request.get("input_image_sha256") is not None
        )
        reference_count = (
            request.get("user_reference_count") if isinstance(request, Mapping) else None
        )
        reference_free = (
            isinstance(request, Mapping)
            and "user_reference_count" in request
            and (reference_count is None or (type(reference_count) is int and reference_count == 0))
            and not record.get("user_references")
        )
        facts = _Facts(
            job_id=wait.job_id,
            job_caps=(
                frozenset(item for item in caps if isinstance(item, str))
                if isinstance(caps, list)
                else frozenset()
            ),
            stage_failure=None,
            verdict=verdict,
            selection_status="manual",
            stored_sha256=digest,
            ledger_sha256=_text(record.get("ledger_sha256")),
            original_prompt_sha256=_text(record.get("original_prompt_sha256")),
            references_sha256=_text(record.get("references_sha256")),
            model_memory_waiver=_model_memory_waiver(record, wait.job_id, digest),
            requires_reference_edit=direct_edit and not reference_free,
        )
        stored_pass = record.get("model_memory_pass")
        if (
            isinstance(stored_pass, Mapping)
            and stored_pass.get("status") == "confirmed"
            and not facts.model_memory_waiver
        ):
            # A confirmation that does not re-check is a review item, never a waived cap.
            return _Recheck(failure=MODEL_MEMORY_RECORD_INVALID)
        decision = _terminal_for_verdict(facts)
        if decision.state is GenerationJobState.FAILED:
            # A binding that does not hold is a review item, never a failed pass (decision 247).
            return _Recheck(failure=decision.reason)
        return _Recheck(
            verdict=verdict,
            decision=decision,
            record_sha256=recorded,
            model_memory_waiver=facts.model_memory_waiver,
        )

    async def _apply_restored(
        self, wait: _RestoredWait, candidate_index: int, selection_status: str, recheck: _Recheck
    ) -> None:
        """Write the one terminal state of a restored wait whose re-check ran (never raises).

        The state is the live path's: ``_terminal_for_verdict`` over re-hashed evidence.
        A candidate that cannot be read back is ``failed``; any other failed item is
        ``needs_review``.
        """

        if recheck.failure == _ITEM_CANDIDATE:
            # Q2: the chosen candidate is lost, another stored one may be intact.
            reason = "restored_candidate_unavailable"
            await self._finalize(
                wait.job_id,
                GenerationJobState.FAILED,
                reason,
                {
                    **wait.record,
                    "failure": reason,
                    "restored": True,
                    **await self._restored_failed(wait, reason),
                },
                epoch=_resumes_of(wait.record),
            )
            return
        raw_caps = wait.record.get("caps")
        caps = (
            {item for item in raw_caps if isinstance(item, str)}
            if isinstance(raw_caps, list)
            else set()
        )
        verdict, decision = recheck.verdict, recheck.decision
        if recheck.failure is not None or verdict is None or decision is None:
            caps.add("restored_after_restart")
            review: dict[str, Any] = {
                **wait.record,
                "caps": sorted(caps),
                "restored": True,
                **self._restored_correction(),
                "restored_recheck": recheck.failure or "recheck_incomplete",
                "result": {
                    "selected_candidate": candidate_index,
                    "selection_status": selection_status,
                    "status": FinalResultStatus.NEEDS_REVIEW.value,
                    "passed": False,
                    "reason_codes": ["restored_after_restart"],
                },
            }
            # The candidate bytes re-hashed to the ranked digest (the candidate item is the
            # first check), so that image is delivered, unverified.
            digest = dict(wait.ranking).get(candidate_index)
            if digest is not None:
                label = generation_label_for(
                    "needs_review",
                    gate_passed=False,
                    defect_reasons=(
                        "restored_after_restart",
                        recheck.failure or "recheck_incomplete",
                    ),
                    cap_reasons=tuple(sorted(caps)),
                )
                review["result"]["label"] = label.label
                review["deliverable"] = _Delivery(
                    "generation", candidate_index, digest, label, digest
                ).document(GenerationJobState.NEEDS_REVIEW)
            await self._finalize(
                wait.job_id,
                GenerationJobState.NEEDS_REVIEW,
                "restored_after_restart",
                review,
                epoch=_resumes_of(wait.record),
            )
            return
        update: dict[str, Any] = {
            **wait.record,
            "restored": True,
            **self._restored_correction(),
            "restored_recheck": "verified",
            "result": {
                "selected_candidate": candidate_index,
                "selection_status": selection_status,
                "status": (
                    FinalResultStatus.COMPLETED_UNVERIFIED.value
                    if decision.reason == INPUT_REFERENCE_EDIT_UNVERIFIED
                    else verdict.status.value
                ),
                "passed": decision.passed,
                "reason_codes": (
                    [INPUT_REFERENCE_EDIT_UNVERIFIED]
                    if decision.reason == INPUT_REFERENCE_EDIT_UNVERIFIED
                    else list(verdict.reason_codes)
                ),
            },
        }
        if decision.passed:
            update["pass_proof"] = {
                "verdict_candidate_sha256": verdict.candidate_sha256,
                "ledger_sha256": verdict.ledger_sha256,
                "references_sha256": verdict.references_sha256,
                "selection_status": selection_status,
                "verdict_record_sha256": recheck.record_sha256,
                "restored": True,
            }
        if decision.passed and recheck.model_memory_waiver:
            _stamp_model_memory_label(update)
        delivery = _choose_deliverable(
            decision,
            verdict=verdict,
            candidate_index=candidate_index,
            candidate_sha256=verdict.candidate_sha256,
            caps=tuple(sorted(caps)),
            extra_reasons=(
                ("restored_after_restart", INPUT_REFERENCE_EDIT_UNVERIFIED)
                if decision.reason == INPUT_REFERENCE_EDIT_UNVERIFIED
                else ("restored_after_restart",)
            ),
        )
        if delivery is not None:
            update["deliverable"] = delivery.document(decision.state)
            update["result"]["label"] = delivery.label.label
            if decision.passed and recheck.model_memory_waiver:
                update["deliverable"]["model_memory_label"] = MODEL_MEMORY_LABEL
        await self._finalize(
            wait.job_id, decision.state, decision.reason, update, epoch=_resumes_of(wait.record)
        )

    # --- the terminal write ------------------------------------------------------------

    @staticmethod
    def _terminal_attempts(
        state: GenerationJobState, reason: str, update: Mapping[str, Any]
    ) -> list[tuple[GenerationJobState, str, Mapping[str, Any], bool]]:
        """The terminal writes to try, in order: the full record merged in, then a minimal
        record that replaces it, then the smallest possible one. A pass is never retried
        as a pass (its proof does not fit a minimal record): it ends ``failed``."""

        # The store accepts a pass only with its proof, and that proof is too big to carry
        # into a minimal record: an update that holds one is demoted, never kept as a pass.
        fallback_state = GenerationJobState.FAILED if "pass_proof" in update else state
        fallback_reason = PERSIST_FAILED if fallback_state is not state else reason
        caps = update.get("caps")
        minimal: dict[str, Any] = {
            "failure": fallback_reason,
            "persist_fallback": True,
            "caps": (
                [item for item in caps if isinstance(item, str)][:_MINIMAL_RECORD_ITEMS]
                if isinstance(caps, list)
                else []
            ),
        }
        result = update.get("result")
        if fallback_state is state and isinstance(result, Mapping):
            minimal["result"] = {
                key: result.get(key)
                for key in ("selected_candidate", "selection_status", "status", "passed", "label")
                if isinstance(result.get(key), str | int | bool)
            }
        # Only a deliverable written for this very state is kept; one inherited from an earlier
        # state (a wait's record merged into a failure) is cleared, never carried along.
        delivery = update.get("deliverable")
        bound = (
            dict(delivery)
            if isinstance(delivery, Mapping) and delivery.get("state") == state.value
            else None
        )
        # The delivery rides along when the state survives: it is small and the job's image.
        if fallback_state is state and bound is not None:
            minimal["deliverable"] = bound
        if _ORIGINAL_PROMPT_DISPATCH in update:
            minimal[_ORIGINAL_PROMPT_DISPATCH] = update[_ORIGINAL_PROMPT_DISPATCH]
        smallest: dict[str, Any] = {"failure": PERSIST_FAILED, "persist_fallback": True}
        return [
            (state, reason, {**update, "deliverable": bound}, False),
            (fallback_state, fallback_reason, minimal, True),
            (GenerationJobState.FAILED, PERSIST_FAILED, smallest, True),
        ]

    async def _write_terminal(
        self,
        job_id: str,
        attempts: Sequence[tuple[GenerationJobState, str, Mapping[str, Any], bool]],
        epoch: int,
        *,
        cancellation_attempts: Sequence[tuple[GenerationJobState, str, Mapping[str, Any], bool]]
        | None = None,
    ) -> Literal["written", "already_terminal", "superseded", "failed"]:
        """``written`` when this call wrote the terminal row, ``already_terminal`` when the job
        was terminal before (a successor ended it; nothing is written), ``superseded`` when a
        later resume owns the job (the writer's ``epoch`` is no longer the stored one: nothing
        is written, whatever the attempt), else ``failed``. An earlier attempt of this call that
        raised an unknown error may have committed before it raised: a later "already
        terminal" counts as ``written`` only when the stored row proves it is this writer's
        (same resume epoch and the state and reason of an attempt that raised); a row of a
        successor, or of any other writer, stays ``already_terminal``."""

        raised: list[tuple[GenerationJobState, str]] = []
        for index, (state, reason, update, replace_record) in enumerate(attempts):
            assert state in TERMINAL_STATES
            options: dict[str, TerminalProposal] = {}
            if cancellation_attempts is not None:
                options["correction_cancel"] = TerminalProposal(*cancellation_attempts[index])
            try:
                _, applied = await self._db(
                    self._store.finalize,
                    job_id,
                    expected_version=None,
                    terminal_state=state,
                    reason_code=reason,
                    record_update=update,
                    now=self._clock(),
                    replace_record=replace_record,
                    expected_resumes=epoch,
                    **options,
                )
                if applied or not raised:
                    return "written" if applied else "already_terminal"
                return (
                    "written"
                    if await self._is_own_row(job_id, epoch, raised)
                    else ("already_terminal")
                )
            except GenerationJobConflictError as error:
                if error.code == "job_superseded":
                    return "superseded"
                logger.error("generation job %s finalize failed: %s", job_id, type(error).__name__)
            except Exception as error:
                raised.append((state, reason))
                alternative = options.get("correction_cancel")
                raised.append(
                    (alternative.state, alternative.reason)
                    if alternative is not None
                    else (GenerationJobState.CANCELLED, CANCELLED_BY_CALLER)
                )
                logger.error("generation job %s finalize failed: %s", job_id, type(error).__name__)
        return "failed"

    async def _is_own_row(
        self, job_id: str, epoch: int, raised: Sequence[tuple[GenerationJobState, str]]
    ) -> bool:
        """Whether the stored terminal row is one an attempt of this writer may have written.

        A successor resumed the job (another epoch), or another writer ended it (a cancel or a
        completion with another state or reason), leaves a row that is not this writer's. An
        unreadable job proves nothing, so it is not this writer's either (fail closed).
        """

        try:
            job = await self._db(self._store.get_job, job_id)
        except Exception as error:
            logger.error("generation job %s read failed: %s", job_id, type(error).__name__)
            return False
        return (
            job is not None
            and _resumes_of(job.record) == epoch
            and (job.state, job.reason_code) in raised
        )

    async def _reap_stranded(self) -> None:
        """Retry the terminal write of jobs whose every attempt failed (a transient lock)."""

        for job_id, epoch in list(self._stranded.items()):
            smallest = {"failure": PERSIST_FAILED, "persist_fallback": True}
            attempt = [(GenerationJobState.FAILED, PERSIST_FAILED, smallest, True)]
            if await self._write_terminal(job_id, attempt, epoch) != "failed":
                self._stranded.pop(job_id, None)
                await self._settle_receipt(job_id)

    async def _stored_end(self, job_id: str) -> tuple[str, GenerationJobState, str] | None:
        job = await self._db(self._store.get_job, job_id)
        if job is not None and job.terminal and job.reason_code is not None:
            return job_id, job.state, job.reason_code
        return None

    async def _finalize(
        self,
        job_id: str,
        state: GenerationJobState,
        reason: str,
        update: Mapping[str, Any],
        *,
        epoch: int,
        correction_cancel: tuple[GenerationJobState, str, Mapping[str, Any]] | None = None,
    ) -> bool:
        """Write the one terminal state of a job; it can never stay open on a write error.

        ``epoch`` is the resume epoch of the writing run or claimant (its claim record's
        ``resumes``): the write is fenced by it like every other record write, so a superseded
        writer ends nothing and changes nothing; the result is then False (the job belongs to
        the later claimant), and also False when the job was already terminal (a successor
        ended it; this call wrote nothing), else True: only a caller whose own write landed
        may announce the outcome.

        Order: the full record, a minimal record (replacing the stored one), the smallest
        one. A job none of them could be written for is retried by the queue scan and by later
        submissions and lookups; it holds no job slot meanwhile.
        """

        assert state in TERMINAL_STATES
        attempts = self._terminal_attempts(state, reason, update)
        if correction_cancel is None:
            outcome = await self._write_terminal(job_id, attempts, epoch)
        else:
            outcome = await self._write_terminal(
                job_id,
                attempts,
                epoch,
                cancellation_attempts=self._terminal_attempts(*correction_cancel),
            )
        if outcome == "failed":
            self._stranded[job_id] = epoch
        await self._settle_receipt(job_id)
        ended = self._runs.pop(job_id, None)
        if (
            ended is not None
            and ended.prompt_texts is not None
            and outcome in ("written", "failed")
        ):
            self._hold_prompt_texts(job_id, ended.prompt_texts)
            ended.prompt_texts = None
        with suppress(Exception):
            await self._db(self._store.sweep_expired, self._clock())
        return outcome in ("written", "failed")


_RESULT_STATES: Final = frozenset(
    {
        GenerationJobState.AWAITING_SELECTION,
        GenerationJobState.COMPLETED,
        GenerationJobState.COMPLETED_UNVERIFIED,
        GenerationJobState.NEEDS_REVIEW,
        GenerationJobState.NOT_COMPLETED,
    }
)


# Protocol-bound: the queue's metadata part of a waiting generation request.
_QUEUED_REQUEST_SCHEMA: Final = "generation-queued-request/1"
# The queue's names for one public condition: the key already names another request.
_REUSED_KEY_CODES: Final = frozenset({"queue_idempotency_conflict", "queue_legacy_job_exists"})


def _queued_request_part(idempotency_key: str, resolved: ResolvedSubmission) -> bytes:
    """Canonical, so a repeated request has the same bytes and replays its receipt."""

    return encode_document(
        {
            "schema": _QUEUED_REQUEST_SCHEMA,
            "idempotency_key": idempotency_key,
            "submission": resolved.document(),
        }
    )


def _claim_deadline(claim: QueueClaim) -> datetime:
    deadline = claim.receipt.deadline_at
    if deadline is None:
        raise QueueError("queue_clock_invalid")
    return deadline


def _queued_view(place: QueuePosition) -> GenerationJob:
    """A job that has no store row: it waits, starts right now, or ended without starting."""

    receipt = place.receipt
    ended = receipt.finished_at is not None
    return GenerationJob(
        job_id=receipt.job_id,
        actor_id=receipt.actor_id,
        state=GenerationJobState(receipt.state),
        # 0 exactly while the job waits. A stored row starts at 1, so the number never falls.
        version=0 if receipt.started_at is None and not ended else 1,
        request_sha256=receipt.request_sha256,
        config_sha256=receipt.config_sha256 or "",
        created_at=receipt.accepted_at,
        updated_at=receipt.finished_at or receipt.started_at or receipt.accepted_at,
        deadline_at=receipt.deadline_at,
        terminal_at=receipt.finished_at,
        cancel_requested=receipt.state == GenerationJobState.CANCELLED.value,
        # A reason on an open job (an unreadable input) stays in the queue block.
        reason_code=receipt.reason if ended else None,
        record={},
        queue=place,
    )


def _bind_selection_record(record: dict[str, Any]) -> None:
    retrieval = record.get("retrieval")
    if not isinstance(retrieval, dict):
        return
    stages = retrieval.get("stages")
    if isinstance(stages, dict):
        body = {key: value for key, value in stages.items() if key != "sha256"}
        body[BATCH_RECORD_DIGEST] = selection_record_sha256(record["concept_selection"])
        retrieval["stages"] = reference_stage_record(body)


def _resumes_of(record: Mapping[str, Any]) -> int:
    """The resume epoch a record counts; a malformed value is ``-1``, which no run owns."""

    value = record.get("resumes", 0)
    return value if type(value) is int and value >= 0 else -1


def _stored_caps(value: object) -> frozenset[str]:
    """The cap reasons a job had when it was interrupted, or a refusal."""

    if (
        not isinstance(value, list)
        or len(value) > _MAX_STORED_CAPS
        or not all(isinstance(item, str) and _CODE.fullmatch(item) for item in value)
    ):
        raise ResumeRefusedError(PROGRESS_UNREADABLE)
    return frozenset(value)


def _parallel_calls(settings: GenerationPipelineSettings, generator_id: str) -> int:
    """Calls of one job kept in flight together (``generators.<id>.batch.parallel_calls``).

    A hosted generator has no batch block and stays sequential: its dispatch ledger records
    one call at a time (GEN-GEMINI-WIRING).
    """

    generator = settings.generators.get(generator_id)
    if not isinstance(generator, GeneratorSettings) or generator.batch is None:
        return 1
    return generator.batch.parallel_calls


def _reseed_first_seed(
    policy: str,
    seed_range: tuple[int, int] | None,
    used: Sequence[tuple[int, int]],
    size: int,
    max_draws: int,
) -> int | None:
    """The first seed of a count-reseed round of ``size`` consecutive seeds, disjoint from
    every ``(seed, n)`` run already planned; None when the range is unknown or exhausted.

    ``next_candidate`` continues after the highest planned seed (reproducible from the job
    seed); ``new_seed`` draws a uniformly random start from the generator's seed range, at most
    ``max_draws`` times.
    """

    if policy == "next_candidate":
        start = max(seed + n for seed, n in used)
        if seed_range is not None and start + size - 1 > seed_range[1]:
            return None
        return start
    if seed_range is None:
        return None
    low, high = seed_range
    starts = high - size + 2 - low
    if starts < 1:
        return None
    for _ in range(max_draws):
        first = low + secrets.randbelow(starts)
        if all(first + size <= seed or first >= seed + n for seed, n in used):
            return first
    return None


def _generation_reference_payload(
    bundle: GenerationReferenceBundle | None,
    record: Mapping[str, Any],
) -> dict[str, Any]:
    retrieval = record.get("retrieval", {})
    stages = retrieval.get("stages", {})
    found = sum(row["frozen"] for row in stages.get("candidates", ()))
    drops: Counter[str] = Counter()
    abstained: Counter[str] = Counter()
    no_match: set[str] = set()
    if bundle is not None:
        drops.update(item.outcome for item in bundle.allocations if item.outcome != "sent")
        found = max(found, len(bundle.allocations))
        no_match.update(
            row["requirement_id"]
            for row in stages.get("candidates", ())
            if row["eligible_pool"] == 0
        )
        abstained.update(item.reason for item in bundle.excluded)
        if bundle.retrieval_failure:
            abstained[bundle.retrieval_failure] += 1
    if bundle is not None and bundle.catalogue_selection:
        selected = bundle.catalogue_selection
    else:
        selection = record.get("concept_selection", {})
        selected = tuple(
            (row.get("requirement_id"), row.get("outcome")) for row in selection.get("keywords", ())
        )
    for requirement_id, reason in selected:
        if isinstance(reason, str) and reason != "picked":
            abstained[reason] += 1
            if reason == "pool_empty" and isinstance(requirement_id, str):
                no_match.add(requirement_id)
    return {
        "found": found,
        "dropped": dict(drops),
        "abstained": dict(abstained),
        "reserve_used": 0,
        "sent": 0,
        "user_sent": 0,
        "wire_sent": 0,
        "dispatches": 0,
        "genuine_no_match": len(no_match),
    }


def _kept_generation_reserve(bundle: GenerationReferenceBundle | None) -> frozenset[str]:
    verification = None if bundle is None else bundle.reference_verification
    return frozenset(
        item.candidate_record_id
        for item in (() if verification is None else verification.refills)
        if item.verdict == "keep" and item.candidate_record_id is not None
    )


def _generation_document(
    run: _Run, failed_seeds: Sequence[int], last_failure: str | None
) -> dict[str, Any]:
    return {
        "requested": run.n,
        "produced": len(run.candidates),
        "candidates": [
            {"index": item.index, "seed": item.seed, "sha256": item.sha256}
            for item in run.candidates
        ],
        "failed_seeds": list(failed_seeds),
        "last_failure": last_failure,
        # A hosted generator has no seed: its numbers only name the slot of the candidate.
        "seed_kind": "slot_index" if run.record.get("generator_route") == "cloud" else "seed",
    }


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


@dataclass(frozen=True, slots=True)
class _Recheck:
    """What the re-check of a restored wait found: a failed item, or a verified verdict and
    the decision :func:`_terminal_for_verdict` took over it."""

    failure: str | None = None
    verdict: _RestoredVerdict | None = None
    decision: _Decision | None = None
    record_sha256: str | None = None
    model_memory_waiver: bool = False


def _stamp_model_memory_label(update: dict[str, Any]) -> None:
    """Put the exact label of a model-memory pass on a PASSED job's record and result (T-E2f).

    Called only for a pass. The label is a label, not a reference: it never becomes evidence."""

    labels = [item for item in update.get("labels", ()) if isinstance(item, str)]
    if MODEL_MEMORY_LABEL not in labels:
        labels.append(MODEL_MEMORY_LABEL)
    update["labels"] = labels
    result = update.get("result")
    if isinstance(result, dict):
        result["model_memory_label"] = MODEL_MEMORY_LABEL


def _model_memory_waiver(
    record: Mapping[str, Any], job_id: str, candidate_sha256: str | None
) -> bool:
    """Whether the job record holds an intact model-memory confirmation of THIS candidate
    (T-E2f). The one reader behind the correction rule and the label; never raises."""

    return candidate_sha256 is not None and model_memory_record_is_intact(
        record.get("model_memory_pass"), job_id=job_id, candidate_sha256=candidate_sha256
    )


def _verdict_record_document(
    pending: _Pending, *, request_sha256: str, config_sha256: str
) -> dict[str, Any]:
    """The stored evidence a restored wait re-hashes: one entry per ranked verdict, bound to
    the job, request, configuration, planner ids, ledger, prompts and references."""

    run = pending.run
    ranked = pending.result.ranked
    planner = run.record.get("planner")
    memory_pin = _openai_model_memory_pin(run.record)
    return {
        "schema": TEXT_VERDICT_RECORD_SCHEMA
        if "candidate_text" in run.record
        else VERDICT_RECORD_SCHEMA,
        "job_id": run.job_id,
        "request_sha256": request_sha256,
        "config_sha256": config_sha256,
        "planner": dict(planner) if isinstance(planner, Mapping) else {},
        "ledger_sha256": pending.ledger_sha256,
        "requirements_sha256": ranked[0].requirements_sha256,
        "original_prompt_sha256": pending.original_prompt_sha256,
        "references_sha256": pending.references_sha256,
        **({"model_memory_sha256": memory_pin} if memory_pin is not None else {}),
        **(
            {"candidate_text": run.record["candidate_text"]}
            if "candidate_text" in run.record
            else {}
        ),
        "verdicts": [
            {
                "candidate_index": item.candidate_index,
                "candidate_sha256": item.candidate_sha256,
                "status": item.status.value,
                "reason_codes": list(item.reason_codes),
                "cap_reasons": list(item.cap_reasons),
                "mandatory_total": item.mandatory_total,
                "mandatory_satisfied": item.mandatory_satisfied,
                "unverifiable_count": item.unverifiable_count,
                "violated_count": item.violated_count,
                "identity_total": item.identity_total,
                "identity_matches": item.identity_matches,
            }
            for item in ranked
        ],
    }


_VERDICT_RECORD_KEYS: Final = frozenset(
    {
        "schema",
        "job_id",
        "request_sha256",
        "config_sha256",
        "planner",
        "ledger_sha256",
        "requirements_sha256",
        "original_prompt_sha256",
        "references_sha256",
        "verdicts",
    }
)


def _openai_model_memory_pin(record: Mapping[str, Any]) -> str | None:
    memory = record.get("model_memory_pass")
    if not isinstance(memory, Mapping) or memory.get("status") != "confirmed":
        return None
    confirmers = memory.get("confirmers")
    if not isinstance(confirmers, list) or not any(
        isinstance(item, Mapping) and item.get("provider_id") == PROVIDER_OPENAI
        for item in confirmers
    ):
        return None
    pin = memory.get("record_sha256")
    return pin if isinstance(pin, str) and _digest_text(pin) else None


_VERDICT_ENTRY_KEYS: Final = frozenset(
    {
        "candidate_index",
        "candidate_sha256",
        "status",
        "reason_codes",
        "cap_reasons",
        "mandatory_total",
        "mandatory_satisfied",
        "unverifiable_count",
        "violated_count",
        "identity_total",
        "identity_matches",
    }
)
_VERDICT_COUNTS: Final = (
    "mandatory_total",
    "mandatory_satisfied",
    "unverifiable_count",
    "violated_count",
    "identity_total",
    "identity_matches",
)


def _digest_text(value: object) -> bool:
    return isinstance(value, str) and _DIGEST.fullmatch(value) is not None


def _str_list(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return None
    return tuple(value)


def _restored_verdict(
    raw: bytes,
    job: GenerationJob,
    wait: _RestoredWait,
    candidate_index: int,
    config_sha256: str,
) -> _RestoredVerdict | None:
    """The claims of one candidate from a stored verdict record, or ``None`` when the record
    is malformed or any binding differs (fail closed: nothing is partially trusted).

    The record bytes were already matched to the digest in the job record; this checks the
    document itself against the job head (job, request, configuration), the job record
    (planner ids) and the stored ranking (candidate digests in rank order). The ledger,
    prompt, reference and cap bindings are compared by :func:`_terminal_for_verdict`.
    """

    try:
        document = loads_bounded(raw, max_depth=MAX_STORED_JSON_DEPTH)
    except ValueError:
        return None
    if not isinstance(document, dict):
        return None
    memory_pin = _openai_model_memory_pin(job.record)
    expected_keys = _VERDICT_RECORD_KEYS
    if memory_pin is not None:
        expected_keys = expected_keys | {"model_memory_sha256"}
        if document.get("model_memory_sha256") != memory_pin:
            return None
    text = job.record.get("candidate_text")
    if text is None:
        if set(document) != expected_keys or document["schema"] != VERDICT_RECORD_SCHEMA:
            return None
    elif (
        set(document) != expected_keys | {"candidate_text"}
        or document["schema"] != TEXT_VERDICT_RECORD_SCHEMA
        or document["candidate_text"] != text
        or not isinstance(text, dict)
        or set(text) != {"plan_sha256", "candidates"}
    ):
        return None
    planner = job.record.get("planner")
    if (
        document["job_id"] != job.job_id
        or job.job_id != wait.job_id
        or document["request_sha256"] != job.request_sha256
        or document["config_sha256"] != config_sha256
        or not isinstance(planner, dict)
        or not planner
        or document["planner"] != planner
        or not all(
            _digest_text(document[key])
            for key in (
                "ledger_sha256",
                "requirements_sha256",
                "original_prompt_sha256",
                "references_sha256",
            )
        )
    ):
        return None
    entries = document["verdicts"]
    if not isinstance(entries, list) or not all(isinstance(item, dict) for item in entries):
        return None
    if [(item.get("candidate_index"), item.get("candidate_sha256")) for item in entries] != [
        (index, digest) for index, digest in wait.ranking
    ]:
        return None
    entry = next((item for item in entries if item["candidate_index"] == candidate_index), None)
    if entry is None or set(entry) != _VERDICT_ENTRY_KEYS:
        return None
    reasons, caps = _str_list(entry["reason_codes"]), _str_list(entry["cap_reasons"])
    counts = [entry[key] for key in _VERDICT_COUNTS]
    try:
        status = FinalResultStatus(entry["status"])
    except ValueError:
        return None
    if (
        not reasons
        or caps is None
        or any(type(item) is not int or item < 0 for item in counts)
        or counts[1] + counts[2] + counts[3] != counts[0]
        or counts[5] > counts[4]
    ):
        return None
    passed = status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    if (
        passed
        and _request_needs_text_evidence(job.record.get("request"))
        and (not isinstance(text, dict) or text["plan_sha256"] is None)
    ):
        return None
    if passed and isinstance(text, dict) and text["plan_sha256"] is not None:
        candidates = text["candidates"]
        receipt = candidates.get(str(candidate_index)) if isinstance(candidates, dict) else None
        identities = (
            _str_list(receipt.get("reader_identities")) if isinstance(receipt, dict) else None
        )
        if (
            not isinstance(receipt, dict)
            or receipt.get("schema") != "candidate-text/1"
            or receipt.get("outcome") != TextOutcome.PASSED.value
            or receipt.get("reason") != "text_matched"
            or receipt.get("candidate_sha256") != entry["candidate_sha256"]
            or not _digest_text(text.get("plan_sha256"))
            or receipt.get("obligations_sha256") != text.get("plan_sha256")
            or not identities
            or len(set(identities)) != len(identities)
            or not all(_digest_text(identity) for identity in identities)
        ):
            return None
    if isinstance(text, dict) and text["plan_sha256"] is None and text["candidates"] != {}:
        return None
    if passed and (
        reasons != (PASS_REASON,)
        or caps
        or counts[0] < 1
        or counts[1] != counts[0]
        or counts[2]
        or counts[3]
        or counts[5] != counts[4]
    ):
        return None
    if not passed and PASS_REASON in reasons:
        return None
    return _RestoredVerdict(
        job_id=job.job_id,
        candidate_index=candidate_index,
        candidate_sha256=entry["candidate_sha256"],
        ledger_sha256=document["ledger_sha256"],
        original_prompt_sha256=document["original_prompt_sha256"],
        references_sha256=document["references_sha256"],
        cap_reasons=caps,
        status=status,
        reason_codes=reasons,
    )


def _request_needs_text_evidence(request: object) -> bool:
    return isinstance(request, Mapping) and (
        request.get("text_check") in ("strict", "lenient") or "expected_text_count" in request
    )


def _parse_instant(value: object) -> datetime | None:
    """A stored UTC timestamp, or ``None`` when it is missing, naive or not UTC."""

    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        return None
    return parsed.astimezone(UTC)


def _stored_ranking(value: object) -> tuple[tuple[int, str], ...]:
    """``(candidate_index, candidate_sha256)`` in rank order, or ``()`` if the stored ranking
    is not exactly that (a malformed ranking is never partially trusted)."""

    if not isinstance(value, list):
        return ()
    ranking: list[tuple[int, str]] = []
    for item in value:
        if not isinstance(item, dict):
            return ()
        index, digest = item.get("candidate_index"), item.get("candidate_sha256")
        if (
            type(index) is not int
            or index < 0
            or not isinstance(digest, str)
            or _DIGEST.fullmatch(digest) is None
        ):
            return ()
        ranking.append((index, digest))
    if len({index for index, _digest in ranking}) != len(ranking):
        return ()
    return tuple(ranking)


def job_document(job: GenerationJob) -> dict[str, Any]:
    """The JSON-safe view of a job (no bytes, no secrets)."""

    return {
        "job_id": job.job_id,
        "state": job.state.value,
        "terminal": job.terminal,
        "reason_code": job.reason_code,
        "created_at": job.created_at.isoformat(),
        "updated_at": job.updated_at.isoformat(),
        "deadline_at": None if job.deadline_at is None else job.deadline_at.isoformat(),
        "terminal_at": None if job.terminal_at is None else job.terminal_at.isoformat(),
        "cancel_requested": job.cancel_requested,
        "generation": _generation_view(job.record),
        "correction": job.record.get("correction"),
        "deliverable": deliverable_record(job),
        "record": dict(job.record),
    }


def _generation_view(record: Mapping[str, Any]) -> dict[str, Any] | None:
    """The generation-only output (selected candidate, its digest and verdict), always
    present once a result exists and never replaced by a correction result."""

    result = record.get("result")
    if not isinstance(result, Mapping):
        return None
    index = result.get("selected_candidate")
    generation = record.get("generation")
    digest = None
    if isinstance(generation, Mapping) and isinstance(generation.get("candidates"), list):
        digest = next(
            (
                item.get("sha256")
                for item in generation["candidates"]
                if isinstance(item, Mapping) and item.get("index") == index
            ),
            None,
        )
    return {
        "selected_candidate": index,
        "candidate_sha256": digest,
        "status": result.get("status"),
        # With a correction the job-level ``passed`` may come from the corrected image.
        "passed": result.get("generation_passed", result.get("passed")),
        "reason_codes": result.get("reason_codes"),
    }


__all__ = [
    "CAP_DEADLINE",
    "CAP_ENHANCED_ON_UNTRUSTED_LEDGER",
    "CAP_ENHANCEMENT_TIMEOUT",
    "CAP_ENHANCEMENT_UNAVAILABLE",
    "CAP_N_INCOMPLETE",
    "CAP_REFERENCE_NOT_ASSIGNABLE",
    "CAP_RETRIEVAL_UNAVAILABLE",
    "CAP_VERIFICATION_TIMEOUT",
    "LOCAL_PLANNER_PAYLOAD_REJECTED",
    "PERSIST_FAILED",
    "PLANNER_UNAVAILABLE",
    "CorrectionHandoff",
    "CorrectionOutcome",
    "GeneratedChunk",
    "GenerationCorrector",
    "GenerationDeliverableImage",
    "GenerationPipelineError",
    "GenerationPipelineService",
    "GenerationStages",
    "GenerationSubmission",
    "GeneratorCallError",
    "GeneratorLimits",
    "OriginalPromptAdmittedError",
    "PlanOutcome",
    "PromptOutcome",
    "PromptTexts",
    "ResolvedSubmission",
    "StageContext",
    "StageFailureError",
    "candidate_payload",
    "deliverable_record",
    "job_document",
    "licence_duties",
    "reference_items",
    "verdict_summary",
]
