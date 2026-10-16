"""R3-MERGED-VLM M3a: run the merged call and turn its reply into a ledger and verdicts.

One call replaces the planner call (when the structured ledger is not already trusted), the
keyword negation judge and the prompt-rewrite call. The service owns only the call: bounded
admission, the local attempts inside one derived stage budget, the lease release on every exit and
the closed failure codes. It owns no authority over what the reply says:

* a plan becomes a ledger only through the planner's own binding (``bind_merged_plan``:
  ``ledger_from_planner_payload`` and the trust test), so an untrusted plan is a failed attempt;
* the prompt and the verdicts are returned unjudged for the callers' own checks (the enhancer
  checks for generation, the survival rule of M2 for references).

A failed call has no verdicts. When it was asked for the plan it also has no trusted ledger (the
job ends ``planner_incomplete``); when the structured ledger was already trusted the plan stands and
only the references and the prompt are lost. The two reasons stay distinct in the record.
"""

from __future__ import annotations

import asyncio
import math
import re
import threading
import time
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Protocol, cast

from image_correction.auto_reference_artifacts import StoredReply
from image_correction.merged_vlm_contract import (
    MergedMode,
    MergedReply,
    MergedReplyError,
    MergedVlmLimits,
    RenderedMergedRequest,
    RetrievedConcept,
    build_merged_request,
    parse_merged_reply,
    render_merged_request,
)
from image_correction.merged_vlm_references import ConceptBinding, MergedCallResult
from image_correction.prompts import PromptEnvelope
from image_correction.qwen_client import OwnedRawResponse, QwenClientError
from image_correction.qwen_requirement_provider import (
    AsyncQwenClientContext,
    planner_provider_error_from_qwen,
    run_qwen_inline_completion,
)
from image_correction.qwen_service import QwenServiceError
from image_correction.requirement_ledger import (
    ExtractionMethod,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerQwenFailureCode,
    RequirementLedger,
    build_structured_requirement_ledger,
)
from image_correction.requirement_planner import (
    PlannerBusyError,
    PlannerImage,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerServiceDecision,
    RequirementPlanningResult,
    bind_merged_plan,
    merged_review_ledger,
)

if TYPE_CHECKING:
    from image_correction.config import MergedVlmSettings, RequirementPlannerSettings
    from image_correction.generation_references import GenerationReferenceBundle

# Protocol-bound closed codes of a call that produced no accepted reply, beyond the reply codes of
# the contract and the planner outcome names.
PLAN_UNTRUSTED: Final = "plan_untrusted"
STAGE_DEADLINE: Final = "stage_deadline"
MODEL_MISMATCH: Final = "model_mismatch"
# The ledger diagnostic of a merged step that established no trusted plan.
MERGED_VLM_UNAVAILABLE: Final = "merged_vlm_unavailable"
_OWNER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_FAMILY = re.compile(r"[a-z0-9][a-z0-9_]{0,31}")
# Outcomes after which a second local attempt cannot help (the deadline is spent, or a refusal or
# setup failure is not a model failure).
_NO_RETRY: Final = frozenset(
    {PlannerAttemptOutcome.DEADLINE_EXCEEDED, PlannerAttemptOutcome.PROVIDER_FAILURE}
)


@dataclass(frozen=True, slots=True)
class MergedTarget:
    """The image model the prompt is written for: its family and its prompt budget."""

    family: str
    max_prompt_tokens: int

    def __post_init__(self) -> None:
        if not isinstance(self.family, str) or not _FAMILY.fullmatch(self.family):
            raise ValueError("target family is not a valid family identifier")
        if type(self.max_prompt_tokens) is not int or self.max_prompt_tokens < 1:
            raise ValueError("target max_prompt_tokens must be a positive integer")


@dataclass(frozen=True, slots=True)
class ConceptInputs:
    """The caller-built inputs of the survival rule for one job: binding and per-concept rules."""

    binding: ConceptBinding
    rule_net: Mapping[str, str]


class MergedConceptSource(Protocol):
    """Where the retrieved concepts come from (product wiring is R3-CONCEPT-RETRIEVAL).

    ``concepts`` runs from the prompt text, before the merged call. The two ``*_inputs`` methods
    run after the call and bind each concept to the targets it governs: requirement ids of the
    ledger (edit) or record ids of the frozen service bundle (generation). Nothing is guessed
    from names; an unbound target drops its reference.
    """

    async def concepts(
        self, *, original: PromptEnvelope, job_id: str
    ) -> tuple[RetrievedConcept, ...]: ...

    def edit_inputs(
        self, *, ledger: RequirementLedger, concepts: Sequence[RetrievedConcept]
    ) -> ConceptInputs: ...

    def generation_inputs(
        self, *, bundle: GenerationReferenceBundle, concepts: Sequence[RetrievedConcept]
    ) -> ConceptInputs: ...


@dataclass(frozen=True, slots=True)
class MergedTransportReply:
    content: str
    sha256: str
    model_id: str


class MergedVlmTransport(Protocol):
    """One completion of a rendered merged request; failures are ``PlannerProviderError``."""

    descriptor: PlannerProviderDescriptor

    async def complete(
        self,
        rendered: RenderedMergedRequest,
        *,
        owner_run_id: str,
        attempt: PlannerAttemptKind,
        deadline: float,
        work_deadline: float,
    ) -> MergedTransportReply: ...


class MergedTextTransport(MergedVlmTransport, Protocol):
    """A transport that can also complete a text-only request (the M3c rewrite check).

    The same client lease as ``complete``; the request is any code-rendered system and user text
    with its reply schema, and never carries an image.
    """

    async def complete_text(
        self,
        *,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        owner_run_id: str,
        stage: str,
        deadline: float,
        work_deadline: float,
    ) -> MergedTransportReply: ...


class QwenMergedTransport:
    """The planner-stage Qwen client lease, used for the merged request."""

    def __init__(
        self,
        *,
        descriptor: PlannerProviderDescriptor,
        client_context: AsyncQwenClientContext,
        request_timeout_seconds: float,
    ) -> None:
        if (
            isinstance(request_timeout_seconds, bool)
            or not isinstance(request_timeout_seconds, (int, float))
            or not math.isfinite(request_timeout_seconds)
            or request_timeout_seconds <= 0
        ):
            raise ValueError("merged transport request timeout is invalid")
        self.descriptor = descriptor
        self._client_context = client_context
        self._request_timeout_seconds = float(request_timeout_seconds)

    async def complete(
        self,
        rendered: RenderedMergedRequest,
        *,
        owner_run_id: str,
        attempt: PlannerAttemptKind,
        deadline: float,
        work_deadline: float,
    ) -> MergedTransportReply:
        image = rendered.request.source_image if rendered.include_source_image else None
        return await self._complete(
            system_text=rendered.system_text,
            user_text=rendered.user_text,
            response_schema=rendered.response_schema,
            image=image,
            owner_run_id=owner_run_id,
            stage=f"merged_vlm_{attempt.value}",
            deadline=deadline,
            work_deadline=work_deadline,
        )

    async def complete_text(
        self,
        *,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        owner_run_id: str,
        stage: str,
        deadline: float,
        work_deadline: float,
    ) -> MergedTransportReply:
        return await self._complete(
            system_text=system_text,
            user_text=user_text,
            response_schema=response_schema,
            image=None,
            owner_run_id=owner_run_id,
            stage=stage,
            deadline=deadline,
            work_deadline=work_deadline,
        )

    async def _complete(
        self,
        *,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        image: PlannerImage | None,
        owner_run_id: str,
        stage: str,
        deadline: float,
        work_deadline: float,
    ) -> MergedTransportReply:
        if not math.isfinite(deadline) or not math.isfinite(work_deadline):
            raise ValueError("merged transport deadlines must be finite")
        if work_deadline > deadline:
            raise ValueError("merged transport work deadline cannot exceed its absolute deadline")
        try:
            raw: OwnedRawResponse = await run_qwen_inline_completion(
                self._client_context,
                system_text=system_text,
                user_text=user_text,
                response_schema=response_schema,
                image=image,
                owner_run_id=owner_run_id,
                stage=stage,
                deadline=deadline,
                work_deadline=work_deadline,
                request_timeout_seconds=self._request_timeout_seconds,
            )
        except asyncio.CancelledError:
            raise
        except TimeoutError as error:
            raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED) from error
        except QwenClientError as error:
            raise planner_provider_error_from_qwen(error) from error
        except QwenServiceError:
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE) from None
        return MergedTransportReply(content=raw.content, sha256=raw.sha256, model_id=raw.model)


@dataclass(frozen=True, slots=True)
class MergedPlanningLimits:
    """The planner profile values the merged call reuses (it replaces the planner call)."""

    max_concurrent_requests: int
    max_queue_depth: int
    cleanup_timeout_seconds: float
    max_response_bytes: int
    max_atomic_excerpt_units: int
    min_blocking_uncovered_run_units: int
    max_uncovered_unit_fraction: float

    def __post_init__(self) -> None:
        for value in (
            self.max_concurrent_requests,
            self.max_response_bytes,
            self.max_atomic_excerpt_units,
            self.min_blocking_uncovered_run_units,
        ):
            if type(value) is not int or value < 1:
                raise ValueError("merged planning limits must be positive integers")
        if type(self.max_queue_depth) is not int or self.max_queue_depth < 0:
            raise ValueError("merged queue depth must be a non-negative integer")
        if (
            isinstance(self.cleanup_timeout_seconds, bool)
            or not isinstance(self.cleanup_timeout_seconds, (int, float))
            or not math.isfinite(self.cleanup_timeout_seconds)
            or self.cleanup_timeout_seconds <= 0
        ):
            raise ValueError("merged cleanup reserve must be a positive finite number")
        if (
            type(self.max_uncovered_unit_fraction) is not float
            or not 0 <= self.max_uncovered_unit_fraction < 1
        ):
            raise ValueError("merged uncovered fraction must be a float in [0, 1)")

    @classmethod
    def from_settings(cls, planner: RequirementPlannerSettings) -> MergedPlanningLimits:
        return cls(
            max_concurrent_requests=planner.max_concurrent_requests,
            max_queue_depth=planner.max_queue_depth,
            cleanup_timeout_seconds=planner.cleanup_timeout_seconds,
            max_response_bytes=planner.max_response_bytes,
            max_atomic_excerpt_units=planner.max_atomic_excerpt_units,
            min_blocking_uncovered_run_units=planner.min_blocking_uncovered_run_units,
            max_uncovered_unit_fraction=planner.max_uncovered_unit_fraction,
        )


@dataclass(frozen=True, slots=True)
class MergedStep:
    """One merged call: the job's prompt, its retrieved concepts and the target model."""

    mode: MergedMode
    job_id: str
    original: PromptEnvelope
    enhanced: PromptEnvelope | None
    source_image: PlannerImage | None
    concepts: tuple[RetrievedConcept, ...]
    target: MergedTarget

    def __post_init__(self) -> None:
        if not isinstance(self.job_id, str) or not _OWNER_ID.fullmatch(self.job_id):
            raise ValueError("job_id is not a valid identifier")
        if not isinstance(self.target, MergedTarget):
            raise TypeError("target must be a MergedTarget")
        if self.mode == "edit" and self.source_image is None:
            raise ValueError("an edit call shows the SOURCE image")


@dataclass(frozen=True, slots=True)
class MergedStepOutcome:
    """What one merged call established; ``planning.ledger`` is trusted only if it says so."""

    planning: RequirementPlanningResult
    call: MergedCallResult
    plan_requested: bool
    ledger_trusted: bool
    failure: str | None
    attempts: tuple[PlannerAttemptEvidence, ...]
    seconds: float

    @property
    def ledger(self) -> RequirementLedger:
        return self.planning.ledger

    @property
    def reply(self) -> MergedReply | None:
        return self.call.reply

    @property
    def prompt(self) -> str | None:
        """The model-written prompt, or None when the call produced no accepted reply."""

        return None if self.call.reply is None else self.call.reply.prompt


class MergedTextSession:
    """The leased slot of one rewrite check: text-only calls inside one absolute deadline."""

    __slots__ = ("_deadline", "_job_id", "_transport", "_work_deadline")

    def __init__(
        self,
        transport: MergedTextTransport,
        *,
        job_id: str,
        deadline: float,
        work_deadline: float,
    ) -> None:
        self._transport = transport
        self._job_id = job_id
        self._deadline = deadline
        self._work_deadline = work_deadline

    @property
    def descriptor(self) -> PlannerProviderDescriptor:
        return self._transport.descriptor

    async def complete(
        self,
        *,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        stage: str,
    ) -> MergedTransportReply:
        """One completion. Raises ``PlannerProviderError`` (a closed outcome) or cancellation."""

        reply = await self._transport.complete_text(
            system_text=system_text,
            user_text=user_text,
            response_schema=response_schema,
            owner_run_id=self._job_id,
            stage=stage,
            deadline=self._deadline,
            work_deadline=self._work_deadline,
        )
        if reply.model_id != self._transport.descriptor.model_id:
            # A reply from another model than the configured one is not evidence of this check.
            raise PlannerProviderError(
                PlannerAttemptOutcome.RESPONSE_FAILURE,
                response_sha256=reply.sha256,
                qwen_failure_code=PlannerQwenFailureCode.MODEL_MISMATCH,
            )
        return reply


@dataclass(frozen=True, slots=True)
class MergedConcurrencySnapshot:
    admitted: int
    completed: int
    rejected: int
    active: int
    max_active: int


class MergedVlmService:
    """Bounded, cancellable merged calls over one transport; no state shared between jobs."""

    def __init__(
        self,
        *,
        transport: MergedVlmTransport,
        settings: MergedVlmSettings,
        planning: MergedPlanningLimits,
        extraction_method: ExtractionMethod = ExtractionMethod.QWEN,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if settings.mode != "on":
            raise ValueError("the merged VLM service is composed only for merged_vlm.mode on")
        self._transport = transport
        self._settings = settings
        # Derived, no key of its own; the escalation share is reserved here and spent by batch M4.
        self._stage_seconds = settings.stage_seconds(planning.cleanup_timeout_seconds)
        self._limits = MergedVlmLimits.from_settings(settings)
        self._planning = planning
        self._extraction_method = extraction_method
        self._clock = clock
        self._semaphore = asyncio.Semaphore(planning.max_concurrent_requests)
        self._max_admitted = planning.max_concurrent_requests + planning.max_queue_depth
        self._state_lock = threading.Lock()
        self._admitted = self._completed = self._rejected = self._inflight = 0
        self._active = self._max_active = 0

    @property
    def descriptor(self) -> PlannerProviderDescriptor:
        return self._transport.descriptor

    @property
    def stage_seconds(self) -> float:
        return self._stage_seconds

    @property
    def limits(self) -> MergedVlmLimits:
        return self._limits

    @property
    def planning_limits(self) -> MergedPlanningLimits:
        return self._planning

    def snapshot(self) -> MergedConcurrencySnapshot:
        with self._state_lock:
            return MergedConcurrencySnapshot(
                admitted=self._admitted,
                completed=self._completed,
                rejected=self._rejected,
                active=self._active,
                max_active=self._max_active,
            )

    @property
    def transport(self) -> MergedVlmTransport:
        return self._transport

    @property
    def extraction_method(self) -> ExtractionMethod:
        return self._extraction_method

    @property
    def edit_check_timeout_seconds(self) -> float:
        """``merged_vlm.edit_check_timeout_seconds``: the cap on one whole rewrite check."""

        return self._settings.edit_check_timeout_seconds

    @asynccontextmanager
    async def text_session(
        self, *, job_id: str, timeout_seconds: float
    ) -> AsyncIterator[MergedTextSession]:
        """One admitted slot for the text-only calls of a rewrite check, under one deadline.

        The slot is admitted and leased like a merged call (the same bounded queue, semaphore and
        counters), and one work deadline covers waiting for it and every call made inside, so the
        check as a whole is bounded by ``timeout_seconds`` plus the planner cleanup reserve that
        the transport may use to release its lease (the merged call's own shape). Raises
        ``PlannerBusyError`` when the queue is full and ``TimeoutError`` when the deadline
        passes; the slot and the counters are released on every exit, cancellation included.
        """

        if not isinstance(job_id, str) or not _OWNER_ID.fullmatch(job_id):
            raise ValueError("job_id is not a valid identifier")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("the text session timeout must be a positive finite number")
        transport = self._transport
        if not callable(getattr(transport, "complete_text", None)):
            raise ValueError("the merged transport cannot complete a text-only request")
        with self._state_lock:
            if self._inflight >= self._max_admitted:
                self._rejected += 1
                raise PlannerBusyError("merged VLM queue capacity is exhausted")
            self._inflight += 1
            self._admitted += 1
        try:
            loop = asyncio.get_running_loop()
            # Like the merged call: the cap bounds the work (the slot wait and both calls) and
            # the planner cleanup reserve sits on top of it for the transport to release its lease.
            work_deadline = loop.time() + timeout_seconds
            deadline = work_deadline + self._planning.cleanup_timeout_seconds
            async with asyncio.timeout_at(deadline):
                async with asyncio.timeout_at(work_deadline):
                    await self._semaphore.acquire()
                try:
                    with self._state_lock:
                        self._active += 1
                        self._max_active = max(self._max_active, self._active)
                    try:
                        yield MergedTextSession(
                            cast("MergedTextTransport", transport),
                            job_id=job_id,
                            deadline=deadline,
                            work_deadline=work_deadline,
                        )
                    finally:
                        with self._state_lock:
                            self._active -= 1
                finally:
                    self._semaphore.release()
        finally:
            with self._state_lock:
                self._inflight -= 1
                self._completed += 1

    async def run(self, step: MergedStep) -> MergedStepOutcome:
        """Run one merged call. Raises ``PlannerBusyError`` when the bounded queue is full.

        A request the contract refuses (too many concepts, an unencodable text) raises its
        closed ``ValueError`` before admission and before any model is touched.
        """

        if not isinstance(step, MergedStep):
            raise TypeError("step must be a MergedStep")
        planning = self._planning
        structured = build_structured_requirement_ledger(
            step.original,
            step.enhanced,
            max_atomic_excerpt_units=planning.max_atomic_excerpt_units,
        )
        plan_required = structured.status is not LedgerStatus.COMPLETE
        request = build_merged_request(
            step.original,
            step.concepts,
            mode=step.mode,
            target_family=step.target.family,
            max_prompt_tokens=step.target.max_prompt_tokens,
            plan_required=plan_required,
            limits=self._limits,
            max_atomic_excerpt_units=planning.max_atomic_excerpt_units,
            source_image=step.source_image if step.mode == "edit" else None,
        )
        rendered = render_merged_request(request)
        with self._state_lock:
            if self._inflight >= self._max_admitted:
                self._rejected += 1
                raise PlannerBusyError("merged VLM queue capacity is exhausted")
            self._inflight += 1
            self._admitted += 1
        started = self._clock()
        try:
            state = _CallState()
            try:
                async with asyncio.timeout(self._stage_seconds):
                    await self._attempts(step, rendered, structured, plan_required, state)
            except TimeoutError:
                state.failure = state.failure_if_open(STAGE_DEADLINE)
            outcome = self._outcome(step, rendered, structured, plan_required, state, started)
            with self._state_lock:
                self._completed += 1
            return outcome
        finally:
            with self._state_lock:
                self._inflight -= 1

    async def _attempts(
        self,
        step: MergedStep,
        rendered: RenderedMergedRequest,
        structured: RequirementLedger,
        plan_required: bool,
        state: _CallState,
    ) -> None:
        loop = asyncio.get_running_loop()
        planning = self._planning
        descriptor = self._transport.descriptor
        # The semaphore wait is inside the stage budget, as the planner's slot wait is inside its.
        await self._semaphore.acquire()
        try:
            with self._state_lock:
                self._active += 1
                self._max_active = max(self._max_active, self._active)
            try:
                # The local attempts end before the escalation share and the cleanup reserve.
                settings = self._settings
                stage_end = (
                    loop.time()
                    + self._stage_seconds
                    - settings.escalation_timeout_seconds
                    - planning.cleanup_timeout_seconds
                )
                for index in range(settings.local_attempts):
                    remaining = stage_end - loop.time()
                    if remaining <= 0:
                        state.failure = state.failure_if_open(STAGE_DEADLINE)
                        return
                    kind = (
                        PlannerAttemptKind.NORMAL if index == 0 else PlannerAttemptKind.REEVALUATION
                    )
                    work_deadline = loop.time() + min(settings.local_timeout_seconds, remaining)
                    state.calls += 1
                    # A failed attempt keeps nothing of an earlier one: the standing result is
                    # rebuilt from the attempt that succeeds, or not at all.
                    state.failure = None
                    try:
                        completion = await self._transport.complete(
                            rendered,
                            owner_run_id=step.job_id,
                            attempt=kind,
                            deadline=work_deadline + planning.cleanup_timeout_seconds,
                            work_deadline=work_deadline,
                        )
                    except Exception as raised:
                        # A transport defect (an out-of-memory error, a closed socket) is the
                        # closed provider failure; its text is never kept. Cancellation is not
                        # an ``Exception`` and propagates after the ``finally`` blocks below.
                        error = (
                            raised
                            if isinstance(raised, PlannerProviderError)
                            else PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)
                        )
                        state.attempts.append(
                            PlannerAttemptEvidence(
                                provider_id=descriptor.provider_id,
                                model_id=descriptor.model_id,
                                runtime_revision=descriptor.runtime_revision,
                                attempt=kind,
                                outcome=error.outcome,
                                response_sha256=error.response_sha256,
                                qwen_failure_code=error.qwen_failure_code,
                            )
                        )
                        state.failure = error.outcome.value
                        if error.outcome in _NO_RETRY:
                            return
                        continue
                    state.replies.append(
                        StoredReply(
                            stage="merged_vlm", sha256=completion.sha256, content=completion.content
                        )
                    )
                    if completion.model_id != descriptor.model_id:
                        state.attempts.append(
                            PlannerAttemptEvidence(
                                provider_id=descriptor.provider_id,
                                model_id=descriptor.model_id,
                                runtime_revision=descriptor.runtime_revision,
                                attempt=kind,
                                outcome=PlannerAttemptOutcome.RESPONSE_FAILURE,
                                response_sha256=completion.sha256,
                                qwen_failure_code=PlannerQwenFailureCode.MODEL_MISMATCH,
                            )
                        )
                        state.failure = MODEL_MISMATCH
                        continue
                    if self._accept(
                        step, rendered, structured, plan_required, completion, kind, state
                    ):
                        state.model = completion.model_id
                        return
            finally:
                with self._state_lock:
                    self._active -= 1
        finally:
            self._semaphore.release()

    def _accept(
        self,
        step: MergedStep,
        rendered: RenderedMergedRequest,
        structured: RequirementLedger,
        plan_required: bool,
        completion: MergedTransportReply,
        kind: PlannerAttemptKind,
        state: _CallState,
    ) -> bool:
        """Parse one reply and, if a plan was asked for, bind it through the planner authority."""

        descriptor = self._transport.descriptor
        planning = self._planning
        try:
            reply = parse_merged_reply(
                completion.content,
                rendered.request,
                max_response_bytes=planning.max_response_bytes,
            )
        except MergedReplyError as error:
            too_large = error.code == "response_too_large"
            state.attempts.append(
                PlannerAttemptEvidence(
                    provider_id=descriptor.provider_id,
                    model_id=descriptor.model_id,
                    runtime_revision=descriptor.runtime_revision,
                    attempt=kind,
                    outcome=(
                        PlannerAttemptOutcome.RESPONSE_FAILURE
                        if too_large
                        else PlannerAttemptOutcome.SCHEMA_FAILURE
                    ),
                    response_sha256=completion.sha256,
                    qwen_failure_code=(
                        PlannerQwenFailureCode.RESPONSE_TOO_LARGE if too_large else None
                    ),
                )
            )
            state.failure = error.code
            return False
        if plan_required:
            assert reply.plan is not None
            binding = bind_merged_plan(
                original=step.original,
                enhanced=step.enhanced,
                payload=reply.plan,
                extraction_method=self._extraction_method,
                descriptor=descriptor,
                attempt=kind,
                response_sha256=completion.sha256,
                previous_attempts=tuple(state.attempts),
                max_atomic_excerpt_units=planning.max_atomic_excerpt_units,
                min_blocking_uncovered_run_units=planning.min_blocking_uncovered_run_units,
                max_uncovered_unit_fraction=planning.max_uncovered_unit_fraction,
            )
            state.attempts.append(binding.attempt)
            if not binding.trusted or binding.ledger is None:
                state.failure = PLAN_UNTRUSTED
                return False
            state.ledger = binding.ledger
        else:
            state.attempts.append(
                PlannerAttemptEvidence(
                    provider_id=descriptor.provider_id,
                    model_id=descriptor.model_id,
                    runtime_revision=descriptor.runtime_revision,
                    attempt=kind,
                    outcome=PlannerAttemptOutcome.SUCCEEDED,
                    response_sha256=completion.sha256,
                )
            )
        state.reply = reply
        return True

    def _outcome(
        self,
        step: MergedStep,
        rendered: RenderedMergedRequest,
        structured: RequirementLedger,
        plan_required: bool,
        state: _CallState,
        started: float,
    ) -> MergedStepOutcome:
        accepted = state.reply is not None
        if accepted:
            ledger = state.ledger if plan_required else structured
            assert ledger is not None
            failure = None
        elif plan_required:
            # No plan, no trusted ledger: the review ledger of the prompt, never a stale plan.
            ledger = merged_review_ledger(
                step.original,
                step.enhanced,
                attempts=tuple(state.attempts),
                code=MERGED_VLM_UNAVAILABLE,
                max_atomic_excerpt_units=self._planning.max_atomic_excerpt_units,
            )
            failure = state.failure or STAGE_DEADLINE
        else:
            # The structured ledger was already trusted: the plan stands, only the verdicts and
            # the prompt are lost.
            ledger = structured
            failure = state.failure or STAGE_DEADLINE
        call = MergedCallResult(
            rendered=rendered,
            reply=state.reply,
            failure=failure,
            model=state.model if accepted else None,
            route="local" if accepted else None,
            calls=state.calls,
            replies=tuple(state.replies),
        )
        result = RequirementPlanningResult(
            ledger=ledger,
            decision=(
                PlannerServiceDecision.COMPLETE
                if ledger.status is LedgerStatus.COMPLETE
                else PlannerServiceDecision.NEEDS_REVIEW
            ),
            fallback_used=False,
        )
        trusted = (
            ledger.status is LedgerStatus.COMPLETE
            and ledger.coverage_verdict.value == "trusted"
            and ledger.upgraded_from_version is None
        )
        return MergedStepOutcome(
            planning=result,
            call=call,
            plan_requested=plan_required,
            ledger_trusted=trusted,
            failure=failure,
            attempts=tuple(state.attempts),
            seconds=max(0.0, self._clock() - started),
        )


class _CallState:
    """The mutable bookkeeping of one call; created per call, never shared."""

    __slots__ = ("attempts", "calls", "failure", "ledger", "model", "replies", "reply")

    def __init__(self) -> None:
        self.attempts: list[PlannerAttemptEvidence] = []
        self.replies: list[StoredReply] = []
        self.calls = 0
        self.failure: str | None = None
        self.ledger: RequirementLedger | None = None
        self.reply: MergedReply | None = None
        self.model: str | None = None

    def failure_if_open(self, code: str) -> str:
        """The earlier failure of the call if one was recorded, else ``code``."""

        return code if self.reply is not None else (self.failure or code)


__all__ = [
    "MERGED_VLM_UNAVAILABLE",
    "MODEL_MISMATCH",
    "PLAN_UNTRUSTED",
    "STAGE_DEADLINE",
    "ConceptInputs",
    "MergedConceptSource",
    "MergedConcurrencySnapshot",
    "MergedPlanningLimits",
    "MergedStep",
    "MergedStepOutcome",
    "MergedTarget",
    "MergedTextSession",
    "MergedTextTransport",
    "MergedTransportReply",
    "MergedVlmService",
    "MergedVlmTransport",
    "QwenMergedTransport",
]
