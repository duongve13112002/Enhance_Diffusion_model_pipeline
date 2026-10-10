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
  a pass (R-205); without a candidate it is ``timed_out``.

Not in this module: correction of a failed candidate (GEN-CORRECT, wave 5). There is no
``correcting`` state and no stub that pretends to correct.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import threading
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Protocol, TypeVar

from image_correction.config import (
    GenerationPipelineSettings,
)
from image_correction.editor_contracts import ImageRole
from image_correction.generation_acceptance import (
    CandidateVerdict,
    GenerationAcceptanceError,
    GenerationAcceptanceResult,
    GenerationCandidate,
    GenerationReferenceItem,
    GenerationSelection,
    references_sha256,
    resolve_selection,
    verdict_measurement_flags,
)
from image_correction.generation_jobs import (
    TERMINAL_STATES,
    GenerationJob,
    GenerationJobConflictError,
    GenerationJobState,
    GenerationJobStore,
    GenerationJobStoreError,
)
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.generation_references import (
    GenerationReferenceBundle,
    GenerationReferenceRecord,
)
from image_correction.generation_registry import GenerationCall
from image_correction.generation_retrieval import GenerationKeywordSet, GenerationRetrievalOutcome
from image_correction.image_generation import GenerationError
from image_correction.image_headers import read_encoded_image_header
from image_correction.images_edit_endpoint import build_image_payload
from image_correction.production_prompt_formats import build_verified_prompt_envelope
from image_correction.prompts import PromptRole
from image_correction.requirement_ledger import RequirementLedger
from image_correction.result_gate import FinalResultStatus

logger = logging.getLogger(__name__)

T = TypeVar("T")

# Protocol-bound: cap reasons the orchestrator itself adds (retrieval, prompt and licence
# reasons come from their stages; the set is open on purpose, a reason only ever *blocks*).
CAP_DEADLINE: Final = "deadline_exceeded"
CAP_N_INCOMPLETE: Final = "n_incomplete"
CAP_RETRIEVAL_UNAVAILABLE: Final = "retrieval_unavailable"
CAP_REFERENCE_NOT_ASSIGNABLE: Final = "reference_not_assignable"
CAP_REFERENCES_NOT_VERIFIED: Final = "references_not_verified"
# Protocol-bound: the enhancement modes that admit a caller-supplied enhanced prompt.
_CALLER_ENHANCED_MODES: Final = frozenset({"caller_supplied", "caller_or_vlm"})
# Protocol-bound: bound of one reason code (the store's own pattern).
_CODE = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
_MAX_PROMPT_CHARACTERS: Final = 1_048_576


class GenerationPipelineError(RuntimeError):
    """A refusal or conflict with a fixed ``code`` and the HTTP status that carries it."""

    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


class StageFailureError(RuntimeError):
    """A stage ended the job with a known failure; ``code`` becomes the reason code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code if _CODE.fullmatch(code) is not None else "stage_failed"


class _DeadlineExceededError(Exception):
    """A stage or the job ran out of time (never an ``Exception`` a stage may swallow)."""


# --- request ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GenerationSubmission:
    """What a caller may send: the prompt, an optional enhanced prompt, ``n``, a generator
    id, a seed and the cloud permission. Selection mode, deadlines and correction are
    profile settings and can never be set here."""

    prompt: str
    enhanced_prompt: str | None = None
    n: int | None = None
    generator_id: str | None = None
    seed: int | None = None
    allow_cloud: bool = False


@dataclass(frozen=True, slots=True)
class ResolvedSubmission:
    """A validated submission with the generator and ``n`` resolved from the profile."""

    prompt: str
    enhanced_prompt: str | None
    n: int
    generator_id: str
    seed: int | None
    allow_cloud: bool

    def document(self) -> dict[str, Any]:
        return {
            "prompt": self.prompt,
            "enhanced_prompt": self.enhanced_prompt,
            "n": self.n,
            "generator_id": self.generator_id,
            "seed": self.seed,
            "allow_cloud": self.allow_cloud,
        }

    def sha256(self) -> str:
        """Digest of the exact UTF-8 bytes of every field (no normalization, UN-01)."""

        text = json.dumps(
            self.document(),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _text_refusal(value: object, code: str) -> str:
    """A prompt is text without NUL, lone surrogates or an absurd length."""

    if not isinstance(value, str) or not value.strip() or len(value) > _MAX_PROMPT_CHARACTERS:
        raise GenerationPipelineError(code)
    if "\x00" in value:
        raise GenerationPipelineError(code)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise GenerationPipelineError(code) from None
    return value


# --- stage contract ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class StageContext:
    """What one stage may read: the job id (also the escalation job id of every role), the
    resolved request, the monotonic deadline and the cancel flag (thread safe)."""

    job_id: str
    submission: ResolvedSubmission
    deadline_monotonic: float
    cancelled: Callable[[], bool]


@dataclass(frozen=True, slots=True)
class GeneratorLimits:
    """Facts of the selected generator the orchestrator needs before it calls it."""

    identity: Mapping[str, str]
    reference_limit: int
    candidate_max_pixels: int
    reference_max_pixels: int


@dataclass(frozen=True, slots=True)
class PlanOutcome:
    """The one planner result of a job: the original trusted-or-not ledger, the keyword set
    (``None`` while retrieval is off) and the planner identity acceptance needs."""

    ledger: RequirementLedger
    keyword_set: GenerationKeywordSet | None
    planner_provider_id: str
    planner_model_id: str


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
class GeneratedChunk:
    """The reply of one generator call: bytes, effective seeds, digests and identity."""

    images: tuple[bytes, ...]
    seeds: tuple[int, ...]
    sha256s: tuple[str, ...]
    identity: Mapping[str, str]


class GenerationStages(Protocol):
    """The model-facing steps of a job. Production wiring: ``generation_pipeline_runtime``."""

    def limits(self, generator_id: str) -> GeneratorLimits: ...

    def plan_calls(
        self, generator_id: str, n: int, seed: int | None
    ) -> tuple[GenerationCall, ...]: ...

    async def plan(self, context: StageContext) -> PlanOutcome: ...

    def retrieve(
        self,
        context: StageContext,
        plan: PlanOutcome,
        *,
        now: datetime,
        horizon: datetime,
        generator_max_reference_images: int,
    ) -> GenerationRetrievalOutcome:
        """Blocking (a synchronous HTTP client); the orchestrator runs it in a thread."""
        ...

    async def prepare_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
    ) -> PromptOutcome: ...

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

    async def release(self, job_id: str) -> None:
        """Release everything the job's stages hold (leases, clients); always called."""
        ...

    async def aclose(self) -> None: ...


# --- the terminal decision --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Facts:
    """Everything the single pass decision reads; all of it is checked, none is trusted."""

    job_id: str
    job_caps: frozenset[str]
    stage_failure: str | None
    verdict: CandidateVerdict | None
    selection_status: str | None
    stored_sha256: str | None
    ledger_sha256: str
    original_prompt_sha256: str
    references_sha256: str


@dataclass(frozen=True, slots=True)
class _Decision:
    state: GenerationJobState
    reason: str
    passed: bool = False


def _terminal_for_verdict(facts: _Facts) -> _Decision:
    """The ONLY place that can name ``completed`` (pre-mortem invariant, single writer).

    Order: a recorded stage failure and every binding mismatch end ``failed`` before the
    verdict's own tier is read; a verdict tier maps to its non-pass state; only a pass that
    survives every proof is ``completed``.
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
    return _Decision(GenerationJobState.COMPLETED, "all_automated_checks_passed", passed=True)


def _incident_terminal(
    *, cancelled: bool, deadline: bool, shutdown: bool, failure: str | None, candidates: int
) -> tuple[GenerationJobState, str]:
    """Terminal state of a run that ended without a verdict (never ``completed``)."""

    if cancelled:
        return GenerationJobState.CANCELLED, "cancelled_by_caller"
    if shutdown:
        return GenerationJobState.FAILED, "interrupted"
    if failure is not None:
        return GenerationJobState.FAILED, failure
    if deadline:
        if candidates > 0:
            return GenerationJobState.COMPLETED_UNVERIFIED, CAP_DEADLINE
        return GenerationJobState.TIMED_OUT, CAP_DEADLINE
    return GenerationJobState.FAILED, "internal_error"


# --- evidence helpers -------------------------------------------------------------------


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _has_duty(record: GenerationReferenceRecord) -> bool:
    return bool(record.license_id or record.rights_holder or record.attribution_duties)


def licence_duties(
    records: Sequence[GenerationReferenceRecord],
    *,
    sent: bool,
    enhancer_saw: Sequence[int],
) -> list[dict[str, Any]]:
    """The licence and attribution duties of the references that shaped the result.

    A reference that went to the generator carries its frozen duty (``use: generator``);
    one only the enhancer looked at is recorded too (Q-2, over-recording is the safe legal
    error) as ``use: enhancer_only``. A dropped reference nobody looked at adds nothing.
    The values come from the frozen bundle, never from a later registry lookup, and are
    bound to the policy id, version and payload digest of that moment.
    """

    duties: list[dict[str, Any]] = []
    for record in records:
        if not _has_duty(record):
            continue
        if sent:
            use = "generator"
        elif record.roster_index in set(enhancer_saw):
            use = "enhancer_only"
        else:
            continue
        duties.append(
            {
                "roster_index": record.roster_index,
                "reference_asset_id": record.reference_asset_id,
                "use": use,
                "license_id": record.license_id,
                "rights_holder": record.rights_holder,
                "attribution_duties": list(record.attribution_duties),
                "rights_policy_id": record.rights_policy_id,
                "rights_version_id": record.rights_version_id,
                "rights_payload_sha256": record.rights_payload_sha256,
            }
        )
    return duties


def reference_items(
    bundle: GenerationReferenceBundle,
    images: Mapping[str, bytes],
    ledger: RequirementLedger,
    *,
    max_image_pixels: int,
) -> tuple[tuple[GenerationReferenceItem, ...], bool]:
    """The references the generator received, as acceptance items, in send order.

    A reference is bound to the ORIGINAL-ledger requirements of its keywords; one that
    only a caller-enhanced keyword asked for has none and cannot be verified (cap
    ``reference_not_assignable``). The second value is True when any reference was left out
    for that reason. Never reads a blob that is not in ``images``.
    """

    known = {item.id for item in ledger.requirements}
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
        data = images[record.blob_id]
        header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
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
    return {
        "rank": rank,
        "candidate_index": verdict.candidate_index,
        "seed": verdict.seed,
        "candidate_sha256": verdict.candidate_sha256,
        "status": verdict.status.value,
        "reason_codes": list(verdict.reason_codes),
        "mandatory_total": verdict.mandatory_total,
        "mandatory_satisfied": verdict.mandatory_satisfied,
        "unverifiable_count": verdict.unverifiable_count,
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


# --- run state --------------------------------------------------------------------------


@dataclass(slots=True)
class _Stored:
    index: int
    seed: int | None
    sha256: str
    data: bytes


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
    deadline_hit: bool = False

    def context(self) -> StageContext:
        return StageContext(
            job_id=self.job_id,
            submission=self.submission,
            deadline_monotonic=self.deadline_monotonic,
            cancelled=self.cancel.is_set,
        )


@dataclass(slots=True)
class _Pending:
    """A job waiting for a manual choice: in memory only, bounded by the selection deadline
    and holding no lease. A restart turns it into ``needs_review`` (PM-2)."""

    run: _Run
    result: GenerationAcceptanceResult
    ledger_sha256: str
    original_prompt_sha256: str
    references_sha256: str
    licence: list[dict[str, Any]]
    started: float
    timer: asyncio.Task[None] | None = None


class GenerationPipelineService:
    """Durable, concurrent generation jobs over injected stages.

    Admission: up to ``admission.max_concurrent_jobs`` jobs overlap; up to
    ``max_queue_jobs`` more wait in ``accepted``; beyond that a submission is refused with
    429. Model stages are bounded by ``max_concurrent_heavy_stages`` (1 keeps one heavy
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
    ) -> None:
        self._settings = settings
        self._store = store
        self._stages = stages
        self._config_sha256 = config_sha256
        self._clock = clock
        self._monotonic = monotonic
        self._sleep = sleep
        self._slots = asyncio.Semaphore(settings.admission.max_concurrent_jobs)
        self._heavy = asyncio.Semaphore(settings.admission.max_concurrent_heavy_stages)
        self._admit_lock = asyncio.Lock()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._runs: dict[str, _Run] = {}
        self._pending: dict[str, _Pending] = {}
        self._closing = False

    # --- lifecycle -------------------------------------------------------------------

    async def start(self) -> tuple[tuple[str, GenerationJobState, str], ...]:
        """Turn the jobs a previous process left open into terminal non-passes (PM-2) and
        purge expired bytes. No stage is re-run."""

        recovered = await asyncio.to_thread(
            self._store.recover_interrupted,
            now=self._clock(),
            config_sha256=self._config_sha256,
        )
        await asyncio.to_thread(self._store.sweep_expired, self._clock())
        return recovered

    async def aclose(self) -> None:
        """Cancel running jobs (they end ``failed: interrupted``), stop timers, close stages."""

        self._closing = True
        for run in self._runs.values():
            run.shutdown = True
        for task in list(self._tasks.values()):
            task.cancel()
        for pending in list(self._pending.values()):
            if pending.timer is not None:
                pending.timer.cancel()
        await asyncio.gather(*self._tasks.values(), return_exceptions=True)
        for job_id in list(self._pending):
            run = self._pending.pop(job_id).run
            # Like a restart (PM-2): the verdicts are not trustworthy once the wait is lost.
            await self._finalize(
                run,
                GenerationJobState.NEEDS_REVIEW,
                "interrupted",
                {**run.record, "caps": sorted(run.caps), "failure": "interrupted"},
            )
        await self._stages.aclose()

    async def wait_idle(self) -> None:
        """Wait until no runner task is active (tests and graceful shutdown)."""

        while self._tasks:
            await asyncio.gather(*list(self._tasks.values()), return_exceptions=True)

    # --- admission -------------------------------------------------------------------

    def _resolve(self, submission: GenerationSubmission) -> ResolvedSubmission:
        pipeline = self._settings
        if not isinstance(submission, GenerationSubmission):
            raise GenerationPipelineError("request_invalid")
        prompt = _text_refusal(submission.prompt, "prompt_invalid")
        enhanced = submission.enhanced_prompt
        if enhanced is not None:
            enhanced = _text_refusal(enhanced, "enhanced_prompt_invalid")
            mode = pipeline.enhancement.mode
            if mode not in _CALLER_ENHANCED_MODES:
                raise GenerationPipelineError(f"enhanced_prompt_refused_mode_{mode}")
        if type(submission.allow_cloud) is not bool:
            raise GenerationPipelineError("allow_cloud_invalid")
        if submission.seed is not None and (
            type(submission.seed) is not int or submission.seed < 0
        ):
            raise GenerationPipelineError("seed_invalid")
        try:
            generator_id, _generator = pipeline.select_generator(submission.generator_id)
            n = pipeline.resolve_count(submission.n)
            self._stages.plan_calls(generator_id, n, submission.seed)
        except GenerationError as error:
            raise GenerationPipelineError(error.code, error.status) from None
        except GenerationPipelineError:
            raise
        except ValueError as error:
            # ProductCountError and a seed range outside the generator's bounds.
            code = getattr(error, "code", "request_invalid")
            raise GenerationPipelineError(str(code), 400) from None
        # The prompt contract (length, characters, format) decides what a prompt is.
        try:
            build_verified_prompt_envelope(
                request_id="admission-check",
                role=PromptRole.ORIGINAL,
                raw_content=prompt,
                evidence=None,
            )
        except ValueError:
            raise GenerationPipelineError("prompt_invalid") from None
        return ResolvedSubmission(
            prompt=prompt,
            enhanced_prompt=enhanced,
            n=n,
            generator_id=generator_id,
            seed=submission.seed,
            allow_cloud=submission.allow_cloud,
        )

    async def submit(
        self, *, actor_id: str, idempotency_key: str, submission: GenerationSubmission
    ) -> tuple[GenerationJob, bool]:
        """Admit a job (``(job, created)``); a refusal creates no job and calls no stage."""

        if not self._settings.enabled:
            raise GenerationPipelineError("generation_pipeline_disabled", 503)
        if self._closing:
            raise GenerationPipelineError("service_closing", 503)
        resolved = self._resolve(submission)
        digest = resolved.sha256()
        admission = self._settings.admission
        capacity = admission.max_concurrent_jobs + admission.max_queue_jobs
        now = self._clock()
        try:
            async with self._admit_lock:
                replay = await asyncio.to_thread(
                    self._store.lookup_replay,
                    actor_id=actor_id,
                    idempotency_key=idempotency_key,
                    request_sha256=digest,
                    now=now,
                )
                if replay is not None:
                    return replay, False
                if await asyncio.to_thread(self._store.count_open) >= capacity:
                    raise GenerationPipelineError("generation_queue_full", 429)
                deadline_at = now + timedelta(seconds=self._settings.deadlines.job_seconds)
                job, created = await asyncio.to_thread(
                    self._store.create_job,
                    actor_id=actor_id,
                    idempotency_key=idempotency_key,
                    request_sha256=digest,
                    config_sha256=self._config_sha256,
                    deadline_at=deadline_at,
                    now=now,
                )
        except GenerationJobConflictError as error:
            raise GenerationPipelineError(error.code, 409) from None
        except ValueError:
            raise GenerationPipelineError("identifier_invalid") from None
        if created:
            run = _Run(
                job_id=job.job_id,
                submission=resolved,
                deadline_monotonic=self._monotonic() + self._settings.deadlines.job_seconds,
            )
            run.record["request"] = resolved.document()
            run.record["escalation_job_id"] = job.job_id
            self._runs[job.job_id] = run
            self._tasks[job.job_id] = asyncio.create_task(self._run(run))
        return job, created

    # --- queries ---------------------------------------------------------------------

    async def get(self, actor_id: str, job_id: str) -> GenerationJob:
        job = await asyncio.to_thread(self._store.get_job, job_id)
        if job is None or job.actor_id != actor_id:
            raise GenerationPipelineError("generation_job_not_found", 404)
        return job

    async def cancel(self, actor_id: str, job_id: str) -> GenerationJob:
        """Request a cancel; the job ends ``cancelled`` unless another terminal state won."""

        job = await self.get(actor_id, job_id)
        if job.terminal:
            raise GenerationPipelineError("job_already_terminal", 409)
        await asyncio.to_thread(self._store.request_cancel, job_id)
        run = self._runs.get(job_id)
        pending = self._pending.pop(job_id, None)
        if pending is not None:
            if pending.timer is not None:
                pending.timer.cancel()
            await self._finalize_incident(pending.run, failure=None, cancelled=True)
        elif run is not None:
            run.cancel.set()
            task = self._tasks.get(job_id)
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        return await self.get(actor_id, job_id)

    async def select(self, actor_id: str, job_id: str, choice: object) -> GenerationJob:
        """Apply a manual choice (strict ``candidate_index``) to an ``awaiting_selection`` job."""

        job = await self.get(actor_id, job_id)
        if self._settings.acceptance.selection != "manual":
            raise GenerationPipelineError("manual_selection_not_enabled", 409)
        pending = self._pending.get(job_id)
        if job.state is not GenerationJobState.AWAITING_SELECTION or pending is None:
            raise GenerationPipelineError("job_not_awaiting_selection", 409)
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
        if self._pending.pop(job_id, None) is None:
            raise GenerationPipelineError("job_already_terminal", 409)
        if pending.timer is not None:
            pending.timer.cancel()
        await self._conclude(pending, selection)
        return await self.get(actor_id, job_id)

    async def candidate_bytes(self, actor_id: str, job_id: str, index: int) -> tuple[bytes, str]:
        """Bytes (re-hashed) and media type of one candidate of a job that has a result."""

        job = await self.get(actor_id, job_id)
        if job.state not in _RESULT_STATES:
            raise GenerationPipelineError("job_has_no_result", 409)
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

    # --- runner ----------------------------------------------------------------------

    async def _db(self, function: Callable[..., T], /, *args: Any, **kwargs: Any) -> T:
        return await asyncio.to_thread(function, *args, **kwargs)

    async def _advance(
        self, run: _Run, state: GenerationJobState, update: Mapping[str, Any] | None = None
    ) -> None:
        """One compare-and-set forward; a concurrent cancel flag bump only changes the
        version, so the version is re-read (twice at most) rather than trusted."""

        for _attempt in range(3):
            job = await self._db(self._store.get_job, run.job_id)
            if job is None:
                raise StageFailureError("job_missing")
            if job.terminal:
                raise StageFailureError("job_already_terminal")
            try:
                await self._db(
                    self._store.transition,
                    run.job_id,
                    expected_version=job.version,
                    to_state=state,
                    record_update={**run.record, **(update or {})},
                )
                return
            except GenerationJobConflictError as error:
                if error.code != "job_version_stale":
                    raise
        raise StageFailureError("job_version_conflict")

    def _remaining(self, run: _Run) -> float:
        return run.deadline_monotonic - self._monotonic()

    async def _stage(
        self,
        run: _Run,
        name: str,
        seconds: float,
        call: Callable[[], Awaitable[T]],
        *,
        heavy: bool,
    ) -> T:
        """Run one stage under ``min(stage seconds, job remaining)``; expiry is ``>=``."""

        remaining = self._remaining(run)
        if remaining <= 0:
            raise _DeadlineExceededError
        started = self._monotonic()
        entry: dict[str, Any] = {"stage": name, "queued_at": started, "started_at": None}
        run.timeline.append(entry)
        try:
            async with asyncio.timeout(min(seconds, remaining)) as scope:
                if heavy:
                    async with self._heavy:
                        entry["started_at"] = self._monotonic()
                        return await call()
                entry["started_at"] = self._monotonic()
                return await call()
        except TimeoutError:
            if scope.expired():
                raise _DeadlineExceededError from None
            raise StageFailureError(f"{name}_timeout") from None
        finally:
            entry["finished_at"] = self._monotonic()

    async def _blocking(self, run: _Run, function: Callable[[], T]) -> T:
        """Run a blocking call in a thread and never abandon it: on cancel or expiry the
        job's cancel flag is set and the thread is awaited (its client has its own bound)."""

        task = asyncio.ensure_future(asyncio.to_thread(function))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            # Only our own await was cancelled (job cancel or expiry); the thread's own
            # exceptions propagate unchanged and must not look like a cancel.
            run.cancel.set()
            await asyncio.wait({task})
            raise

    async def _run(self, run: _Run) -> None:
        failure: str | None = None
        cancelled = False
        try:
            async with self._slots:
                await self._execute(run)
            return
        except asyncio.CancelledError:
            cancelled = not run.shutdown
        except _DeadlineExceededError:
            run.deadline_hit = True
            run.caps.add(CAP_DEADLINE)
        except StageFailureError as error:
            failure = error.code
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
            self._tasks.pop(run.job_id, None)
            with suppress(Exception):
                await asyncio.shield(self._stages.release(run.job_id))
        if self._pending.get(run.job_id) is None:
            await self._finalize_incident(
                run, failure=failure, cancelled=cancelled, deadline=run.deadline_hit
            )

    async def _execute(self, run: _Run) -> None:
        settings = self._settings
        deadlines = settings.deadlines
        submission = run.submission
        stages = self._stages
        context = run.context()
        limits = stages.limits(submission.generator_id)
        run.record["generator_identity"] = dict(limits.identity)

        await self._advance(run, GenerationJobState.PLANNING)
        plan = await self._stage(
            run, "planning", deadlines.planning_seconds, lambda: stages.plan(context), heavy=True
        )
        if plan.ledger.enhanced_prompt_id is not None:
            raise StageFailureError("ledger_binding_mismatch")
        trusted = is_trusted_generation_ledger(plan.ledger)
        run.record["ledger_sha256"] = plan.ledger.sha256
        run.record["original_prompt_sha256"] = plan.ledger.original_prompt_sha256
        if not trusted:
            run.caps.add("ledger_untrusted")
        if plan.keyword_set is not None:
            run.caps.update(plan.keyword_set.cap_reasons)

        await self._advance(run, GenerationJobState.RETRIEVING)
        bundle: GenerationReferenceBundle | None = None
        images: Mapping[str, bytes] = {}
        if not trusted:
            run.record["retrieval"] = {"status": "skipped", "reason": "ledger_untrusted"}
        elif settings.retrieval.mode == "off" or plan.keyword_set is None:
            run.record["retrieval"] = {"status": "off"}
        else:
            bundle, images = await self._retrieve(run, plan, limits)

        references: tuple[GenerationReferenceRecord, ...] = (
            () if bundle is None else bundle.references
        )

        await self._advance(run, GenerationJobState.ENHANCING)
        if trusted:
            prompt = await self._stage(
                run,
                "enhancement",
                deadlines.enhancement_seconds,
                lambda: stages.prepare_prompt(context, plan, references, images),
                heavy=True,
            )
        else:
            # An untrusted ledger skips the enhancer and the roster (plain text generation).
            prompt = PromptOutcome(
                generator_prompt=submission.prompt,
                enhanced_prompt=None,
                send_references=False,
                cap_reasons=(),
                enhancer_saw=(),
                lineage={"skipped": "ledger_untrusted"},
            )
        run.caps.update(prompt.cap_reasons)
        send = prompt.send_references and bool(references)
        sent_records = references if send else ()
        run.record["prompt"] = {
            "enhanced_prompt_sha256": (
                None if prompt.enhanced_prompt is None else _sha256_text(prompt.enhanced_prompt)
            ),
            "generator_prompt_sha256": _sha256_text(prompt.generator_prompt),
            "send_references": send,
            "lineage": dict(prompt.lineage),
        }
        licence = licence_duties(references, sent=send, enhancer_saw=prompt.enhancer_saw)
        if licence:
            run.record["licence"] = licence
        if len(sent_records) > limits.reference_limit:
            raise StageFailureError("reference_limit_exceeded")
        sent_images = tuple(images[item.blob_id] for item in sent_records)

        await self._advance(run, GenerationJobState.GENERATING)
        await self._generate(run, limits, prompt.generator_prompt, sent_images)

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
        items: tuple[GenerationReferenceItem, ...] = ()
        if sent_records:
            assert bundle is not None
            sent_bundle = bundle
            items, unassignable = reference_items(
                sent_bundle,
                images,
                plan.ledger,
                max_image_pixels=limits.reference_max_pixels,
            )
            if unassignable:
                run.caps.add(CAP_REFERENCE_NOT_ASSIGNABLE)
        run.record["caps"] = sorted(run.caps)
        accept_caps = tuple(sorted(run.caps))
        result = await self._stage(
            run,
            "verification",
            deadlines.verification_seconds,
            lambda: stages.accept(
                context, plan, candidates=candidates, references=items, cap_reasons=accept_caps
            ),
            heavy=True,
        )
        if result.job_id != run.job_id:
            raise StageFailureError("verdict_binding_mismatch")
        ranking = [verdict_summary(item, rank) for rank, item in enumerate(result.ranked, 1)]
        run.record["ranking"] = ranking
        run.record["automatic_passes"] = list(result.automatic_passes)
        pending = _Pending(
            run=run,
            result=result,
            ledger_sha256=plan.ledger.sha256,
            original_prompt_sha256=plan.ledger.original_prompt_sha256,
            references_sha256=references_sha256(items),
            licence=licence,
            started=self._monotonic(),
        )
        selection = resolve_selection(
            result, settings.acceptance, manual_choice=None, waited_seconds=0.0
        )
        if selection is not None:
            await self._conclude(pending, selection)
            return
        await self._await_selection(pending)

    async def _retrieve(
        self, run: _Run, plan: PlanOutcome, limits: GeneratorLimits
    ) -> tuple[GenerationReferenceBundle | None, Mapping[str, bytes]]:
        """Retrieve in a worker thread. An unavailable service is text-only AND capped
        (R-229); an empty result is text-only and not capped; neither is a no-op."""

        stages = self._stages
        context = run.context()
        now = self._clock()
        horizon = now + timedelta(seconds=self._remaining(run))
        try:
            outcome = await self._stage(
                run,
                "retrieval",
                self._settings.deadlines.retrieval_seconds,
                lambda: self._blocking(
                    run,
                    lambda: stages.retrieve(
                        context,
                        plan,
                        now=now,
                        horizon=horizon,
                        generator_max_reference_images=limits.reference_limit,
                    ),
                ),
                heavy=False,
            )
        except (_DeadlineExceededError, asyncio.CancelledError):
            raise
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
        run.caps.update(bundle.cap_reasons)
        document = bundle.model_dump_json().encode("utf-8")
        await self._db(
            self._store.add_artifact,
            run.job_id,
            "bundle",
            0,
            document,
            media_type="application/json",
        )
        if outcome.service_bundle_bytes is not None:
            await self._db(
                self._store.add_artifact,
                run.job_id,
                "service_bundle",
                0,
                outcome.service_bundle_bytes,
                media_type="application/json",
            )
        for record in bundle.references:
            await self._db(
                self._store.add_artifact,
                run.job_id,
                "reference",
                record.roster_index - 1,
                outcome.images[record.blob_id],
                media_type=record.media_type,
                purge_at=bundle.expires_at,
            )
        run.record["retrieval"] = {
            "status": bundle.status,
            "failure": bundle.retrieval_failure,
            "bundle_sha256": bundle.sha256,
            "references": len(bundle.references),
            "cap_reasons": list(bundle.cap_reasons),
        }
        return bundle, outcome.images

    async def _generate(
        self, run: _Run, limits: GeneratorLimits, prompt: str, references: tuple[bytes, ...]
    ) -> None:
        """Run the generator calls of one job in one heavy hold, keeping every candidate
        produced so far if the deadline hits. The same generator serves every call."""

        stages = self._stages
        submission = run.submission
        admission = self._settings.admission
        calls = stages.plan_calls(submission.generator_id, submission.n, submission.seed)
        failed_seeds: list[int] = []
        last_failure: str | None = None
        expected = dict(limits.identity)

        async def loop() -> None:
            nonlocal last_failure
            for call in calls:
                if run.cancel.is_set():
                    raise asyncio.CancelledError
                chunk = await self._call_with_retry(run, call, prompt, references, admission)
                if isinstance(chunk, str):
                    last_failure = chunk
                    failed_seeds.extend(range(call.seed, call.seed + call.n))
                    continue
                if dict(chunk.identity) != expected:
                    raise StageFailureError("generator_identity_mismatch")
                if not (len(chunk.images) == len(chunk.seeds) == len(chunk.sha256s) == call.n):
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
                    await self._db(
                        self._store.add_artifact,
                        run.job_id,
                        "candidate",
                        index,
                        data,
                        media_type=header.media_type,
                    )
                    run.candidates.append(_Stored(index, seed, digest, data))

        try:
            await self._stage(
                run, "generation", self._settings.deadlines.generation_seconds, loop, heavy=True
            )
        except _DeadlineExceededError:
            run.caps.update({CAP_DEADLINE, CAP_N_INCOMPLETE})
            run.record["generation"] = _generation_document(run, failed_seeds, last_failure)
            raise
        run.record["generation"] = _generation_document(run, failed_seeds, last_failure)
        if not run.candidates:
            raise StageFailureError(last_failure or "generator_failed")
        if len(run.candidates) < submission.n:
            run.caps.add(CAP_N_INCOMPLETE)

    async def _call_with_retry(
        self,
        run: _Run,
        call: GenerationCall,
        prompt: str,
        references: tuple[bytes, ...],
        admission: Any,
    ) -> GeneratedChunk | str:
        """One generator call; ``overloaded`` is retried a bounded number of times inside
        the stage deadline. Returns the failure code on a chunk failure (other chunks still
        run); a different generator is never tried."""

        context = run.context()
        for attempt in range(admission.generator_busy_retries + 1):
            try:
                return await self._stages.generate_call(context, call, prompt, references)
            except GenerationError as error:
                run.record.setdefault("generator_errors", []).append(error.code)
                if error.code == "overloaded":
                    if attempt < admission.generator_busy_retries:
                        await self._sleep(admission.generator_busy_backoff_seconds)
                        continue
                    return "generator_busy"
                return "generator_failed"
        return "generator_busy"

    # --- selection and the terminal write --------------------------------------------

    async def _await_selection(self, pending: _Pending) -> None:
        run = pending.run
        await self._advance(
            run,
            GenerationJobState.AWAITING_SELECTION,
            {"awaiting_since": self._clock().isoformat()},
        )
        self._pending[run.job_id] = pending
        deadline = self._settings.acceptance.selection_deadline_seconds
        pending.timer = asyncio.create_task(self._selection_timer(run.job_id, deadline))

    async def _selection_timer(self, job_id: str, seconds: float) -> None:
        await self._sleep(seconds)
        pending = self._pending.pop(job_id, None)
        if pending is None:
            return
        try:
            selection = resolve_selection(
                pending.result,
                self._settings.acceptance,
                manual_choice=None,
                waited_seconds=max(seconds, self._monotonic() - pending.started),
            )
            if selection is None:
                raise StageFailureError("selection_missing")
            await self._conclude(pending, selection)
        except Exception as error:
            logger.error("generation job %s selection failed: %s", job_id, type(error).__name__)
            await self._finalize_incident(pending.run, failure="internal_error")

    async def _conclude(self, pending: _Pending, selection: GenerationSelection) -> None:
        """Write the one terminal state of a job that has a selected verdict."""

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
        )
        decision = _terminal_for_verdict(facts)
        state, reason = decision.state, decision.reason
        passed, unverifiable = verdict_measurement_flags(verdict)
        update: dict[str, Any] = {
            **run.record,
            "caps": sorted(run.caps),
            "timeline": run.timeline,
            "result": {
                "selected_candidate": verdict.candidate_index,
                "selection_status": selection.selection_status,
                "status": verdict.status.value,
                "passed": decision.passed,
                "reason_codes": list(verdict.reason_codes),
            },
            # PM-5: one aggregate measurement record per job (the selected candidate's flags;
            # the human label is added by the evaluation, never here).
            "measurement": {
                "candidates": len(run.candidates),
                "automatic_passes": len(pending.result.automatic_passes),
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
        await self._finalize(run, state, reason, update)

    async def _finalize_incident(
        self,
        run: _Run,
        *,
        failure: str | None,
        cancelled: bool = False,
        deadline: bool = False,
        shutdown: bool = False,
    ) -> None:
        state, reason = _incident_terminal(
            cancelled=cancelled,
            deadline=deadline or run.deadline_hit,
            shutdown=shutdown or run.shutdown,
            failure=failure,
            candidates=len(run.candidates),
        )
        update: dict[str, Any] = {
            **run.record,
            "caps": sorted(run.caps),
            "timeline": run.timeline,
            "failure": reason,
        }
        if state is GenerationJobState.COMPLETED_UNVERIFIED and run.candidates:
            update["result"] = {
                "selected_candidate": run.candidates[0].index,
                "selection_status": "unverified_default",
                "status": FinalResultStatus.COMPLETED_UNVERIFIED.value,
                "passed": False,
                "reason_codes": [reason],
            }
        await self._finalize(run, state, reason, update)

    async def _finalize(
        self, run: _Run, state: GenerationJobState, reason: str, update: Mapping[str, Any]
    ) -> None:
        assert state in TERMINAL_STATES
        try:
            _job, applied = await self._db(
                self._store.finalize,
                run.job_id,
                expected_version=None,
                terminal_state=state,
                reason_code=reason,
                record_update=update,
                now=self._clock(),
            )
        except Exception as error:
            logger.error("generation job %s finalize failed: %s", run.job_id, type(error).__name__)
            applied = False
        if applied:
            run.record["terminal"] = state.value
        self._runs.pop(run.job_id, None)
        with suppress(Exception):
            await self._db(self._store.sweep_expired, self._clock())


_RESULT_STATES: Final = frozenset(
    {
        GenerationJobState.AWAITING_SELECTION,
        GenerationJobState.COMPLETED,
        GenerationJobState.COMPLETED_UNVERIFIED,
        GenerationJobState.NEEDS_REVIEW,
        GenerationJobState.NOT_COMPLETED,
    }
)


def _generation_document(
    run: _Run, failed_seeds: Sequence[int], last_failure: str | None
) -> dict[str, Any]:
    return {
        "requested": run.submission.n,
        "produced": len(run.candidates),
        "candidates": [
            {"index": item.index, "seed": item.seed, "sha256": item.sha256}
            for item in run.candidates
        ],
        "failed_seeds": list(failed_seeds),
        "last_failure": last_failure,
    }


def job_document(job: GenerationJob) -> dict[str, Any]:
    """The JSON-safe view of a job (no bytes, no secrets)."""

    return {
        "job_id": job.job_id,
        "state": job.state.value,
        "terminal": job.terminal,
        "reason_code": job.reason_code,
        "created_at": job.created_at.isoformat(),
        "updated_at": job.updated_at.isoformat(),
        "deadline_at": job.deadline_at.isoformat(),
        "terminal_at": None if job.terminal_at is None else job.terminal_at.isoformat(),
        "cancel_requested": job.cancel_requested,
        "record": dict(job.record),
    }


__all__ = [
    "CAP_DEADLINE",
    "CAP_N_INCOMPLETE",
    "CAP_REFERENCE_NOT_ASSIGNABLE",
    "CAP_RETRIEVAL_UNAVAILABLE",
    "GeneratedChunk",
    "GenerationPipelineError",
    "GenerationPipelineService",
    "GenerationStages",
    "GenerationSubmission",
    "GeneratorLimits",
    "PlanOutcome",
    "PromptOutcome",
    "ResolvedSubmission",
    "StageContext",
    "StageFailureError",
    "candidate_payload",
    "job_document",
    "licence_duties",
    "reference_items",
    "verdict_summary",
]
