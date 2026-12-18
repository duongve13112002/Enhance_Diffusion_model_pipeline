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
from typing import TYPE_CHECKING, Any, Final, Literal, Protocol, cast

from image_correction.auto_reference_artifacts import StoredReply
from image_correction.fold_order_check import (
    MergedOrderCheck,
    OrderCheckRun,
    run_order_check,
    unsupported_order_check,
)
from image_correction.image_references import EnhancerImageReference
from image_correction.language_fields import attach_language_record
from image_correction.merged_concept_evidence import (
    CLOUD_MERGED_ROUTES,
    EscalationTrigger,
    MergedEscalation,
    RepairBaseline,
)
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
from image_correction.merged_vlm_repair import (
    REPAIR_DROPPED_BINDING,
    UNREPAIRABLE_CODES,
    render_merged_repair,
    repair_flag_refusal,
    repair_text_baseline,
    repair_text_refusal,
    repair_verdict_refusal,
)
from image_correction.planner_failure_capture import FailedReply, PlannerFailureCapture
from image_correction.planner_schema_diagnostics import schema_evidence_fields
from image_correction.prompts import PromptEnvelope
from image_correction.qwen_client import OwnedRawResponse, QwenClientError
from image_correction.qwen_requirement_provider import (
    AsyncQwenClientContext,
    planner_provider_error_from_qwen,
    run_qwen_inline_completion,
)
from image_correction.qwen_service import QwenServiceError
from image_correction.requirement_ledger import (
    OPERATION_ISSUE_CODES,
    OPERATION_REPAIR_CHANGED,
    ExtractionMethod,
    LedgerStatus,
    NegativeScopeBaseline,
    OperationRetagBaseline,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
    PlannerQwenFailureCode,
    RequirementLedger,
    RequirementPlannerPayload,
    TextBaseline,
    admit_operation_retag,
    analyse_planner_reply,
    build_structured_requirement_ledger,
    carry_unbound_text,
    operation_issue_from_attempts,
    operation_retag_baseline,
    planner_order_candidates,
    record_repair_skip,
    repair_changes_selectors,
    repair_supplied_negative_targets,
    require_attempt_evidence,
    text_baseline,
    uncarried_removal_targets,
    unparsed_domain_reason,
    with_repaired_negative_targets,
)
from image_correction.requirement_planner import (
    ESCALATION_TRIGGER_OUTCOMES,
    PlannerBusyError,
    PlannerImage,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
    RequirementPlanningResult,
    _reply_negative_scopes,
    bind_merged_plan,
    merged_repair_drops_bindings,
    merged_review_ledger,
    provider_failure_detail,
)
from image_correction.verifier_attestation import verifier_may_attest
from image_correction.vlm_provider_ids import PRIMARY_VLM_ROUTE_TRIGGER, PROVIDER_LOCAL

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
# Protocol-bound closed code of a failure (lowercase words), shared with the evidence label.
_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")
# Protocol-bound closed codes of an escalation that never produced a reply (R3-MERGED-VLM M4).
CLAUDE_BUDGET_EXHAUSTED: Final = "claude_budget_exhausted"
CLAUDE_USD_BUDGET_EXHAUSTED: Final = "claude_usd_budget_exhausted"
CLAUDE_DEADLINE_EXCEEDED: Final = "claude_deadline_exceeded"
CLAUDE_PROVIDER_FAILURE: Final = "claude_provider_failure"
CLAUDE_SETUP_REFUSED: Final = "claude_setup_refused"
CLAUDE_LEDGER_REFUSED: Final = "claude_ledger_refused"
# Decision 412: the arm window has no call left, or the job is not in the arm's manifest.
CLAUDE_ARM_WINDOW_EXHAUSTED: Final = "claude_arm_window_exhausted"
CLAUDE_JOB_NOT_REGISTERED: Final = "claude_job_not_registered"
# Protocol-bound: the planner provider kinds a merged cloud route may have (decision 526) and the
# stored route label each one writes; a refusal label is ``<route>_setup_refused`` and
# ``<route>_job_not_registered`` (the Claude values above).
_CLOUD_ROUTE_KINDS: Final = frozenset({PlannerProviderKind.CLAUDE, PlannerProviderKind.GEMINI})
_OWNER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_FAMILY = re.compile(r"[a-z0-9][a-z0-9_]{0,31}")
# Outcomes after which a second local attempt cannot help (the deadline is spent, or a refusal or
# setup failure is not a model failure).
_NO_RETRY: Final = frozenset(
    {PlannerAttemptOutcome.DEADLINE_EXCEEDED, PlannerAttemptOutcome.PROVIDER_FAILURE}
)


def _cloud_route(descriptor: PlannerProviderDescriptor) -> Literal["claude", "gemini"]:
    """The stored route label of a cloud route's descriptor; any other kind is refused."""

    if descriptor.provider_kind is PlannerProviderKind.CLAUDE:
        return "claude"
    if descriptor.provider_kind is PlannerProviderKind.GEMINI:
        return "gemini"
    raise ValueError("a merged cloud route is a Claude or Gemini route")


def _repair_issue_codes(
    failure: str, attempts: Sequence[PlannerAttemptEvidence], retag: bool
) -> tuple[str, ...]:
    """The closed issue codes one merged repair names: the failure, then the validator's own codes.

    Edf1008: the repaired reply is held to the same payload validator as the first one, so the
    fixed schema labels it refused (``field_extra``, ``binding_kind``, ``binding_version``, ...)
    ride beside the failure code. The retag repair names its one missing destination alone.
    """

    if retag or not attempts:
        return (failure,)
    codes = [failure]
    for code in attempts[-1].schema_error_codes:
        if code not in codes:
            codes.append(code)
    return tuple(codes)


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
        self,
        *,
        bundle: GenerationReferenceBundle,
        concepts: Sequence[RetrievedConcept],
        ledger: RequirementLedger,
    ) -> ConceptInputs: ...


@dataclass(frozen=True, slots=True)
class MergedTransportReply:
    content: str
    sha256: str
    model_id: str
    # The Claude ledger call that produced the reply; the local transport has none.
    call_id: str | None = None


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


class MergedEscalationError(RuntimeError):
    """A Claude call of the merged step that produced no reply: only closed facts are kept.

    ``code`` is the closed ``claude_*`` label, ``outcome`` the planner attempt outcome it belongs
    to, ``sent`` whether the ledger admitted the call (a refusal before the reservation is not a
    call) and ``escalation_failure_code`` the budget label when the ledger refused it. The text
    of the underlying failure is never kept.
    """

    def __init__(
        self,
        code: str,
        outcome: PlannerAttemptOutcome,
        *,
        sent: bool,
        response_sha256: str | None = None,
        escalation_failure_code: PlannerEscalationFailureCode | None = None,
    ) -> None:
        super().__init__(f"merged VLM escalation failed: {code}")
        if not _CODE.fullmatch(code):
            raise ValueError("an escalation failure code is a closed lowercase label")
        self.code = code
        self.outcome = outcome
        self.sent = sent
        self.response_sha256 = response_sha256
        self.escalation_failure_code = escalation_failure_code


class MergedEscalationRoute(Protocol):
    """Decision 236 hook: the merged step's one budgeted, labelled Claude route.

    The hook owns admission (cloud policy, role switch, ledger caps); the service owns when to
    ask. ``complete`` sends one already rendered request (the merged request or its repair) and
    returns the reply text; it raises ``MergedEscalationError`` for every failure.
    """

    descriptor: PlannerProviderDescriptor

    @property
    def primary(self) -> bool:
        """True for the Haiku arm of decision 412: Claude first, no local call, no fallback."""
        ...

    @property
    def per_request(self) -> bool: ...

    @property
    def repair_attempts(self) -> int: ...

    async def window_route(self, job_id: str) -> bool: ...

    async def record_local(self, job_id: str, *, failed: bool) -> None: ...

    async def complete(
        self,
        *,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        image: PlannerImage | None,
        prompt_revision: str,
        job_id: str,
        owner_run_id: str,
        trigger: EscalationTrigger,
        repair: bool,
        deadline: float,
    ) -> MergedTransportReply: ...


class MergedPrimaryRoute(MergedEscalationRoute, Protocol):
    """The primary arm's route: it also names the jobs its manifest registered (decision 412)."""

    def admits(self, *, mode: str, original_sha256: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class MergedCheckContext:
    """In-process grant inherited from the accepted merged reply."""

    descriptor: PlannerProviderDescriptor
    job_id: str
    escalation_job_id: str | None
    mode: str
    original_sha256: str
    allow_cloud: bool
    trigger: EscalationTrigger | None
    generation_candidates: int | None = None


class MergedCloudTextRoute(MergedEscalationRoute, Protocol):
    async def complete_text(
        self,
        *,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        prompt_revision: str,
        job_id: str,
        owner_run_id: str,
        trigger: EscalationTrigger,
        stage: str,
        deadline: float,
    ) -> MergedTransportReply: ...

    async def check_capacity(self, context: MergedCheckContext, calls: int) -> bool: ...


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
    """The planner-stage Qwen client lease, used for the merged request.

    ``request_timeout_seconds`` is ``None`` only under the primary Haiku arm (decision 412), which
    configures no local request: such a transport still names the local identity of a call that
    has no reply, but every request through it fails closed before it reaches a client.
    """

    def __init__(
        self,
        *,
        descriptor: PlannerProviderDescriptor,
        client_context: AsyncQwenClientContext,
        request_timeout_seconds: float | None,
    ) -> None:
        if request_timeout_seconds is not None and (
            isinstance(request_timeout_seconds, bool)
            or not isinstance(request_timeout_seconds, (int, float))
            or not math.isfinite(request_timeout_seconds)
            or request_timeout_seconds <= 0
        ):
            raise ValueError("merged transport request timeout is invalid")
        self.descriptor = descriptor
        self._client_context = client_context
        self._request_timeout_seconds = (
            None if request_timeout_seconds is None else float(request_timeout_seconds)
        )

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
        if self._request_timeout_seconds is None:
            raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE)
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
    # Both modes use V27/wire-v13; ``from_settings`` is the production mode source.
    language_fields: bool = False
    # ``requirement_planner.language_fields.max_quote_characters`` under ``required``; the bound the
    # carried ledger record was checked with. Set exactly when ``language_fields`` is true.
    language_fields_max_quote_characters: int | None = None

    def __post_init__(self) -> None:
        if type(self.language_fields) is not bool:
            raise ValueError("merged planning language_fields must be a boolean")
        bound = self.language_fields_max_quote_characters
        if self.language_fields != (bound is not None):
            raise ValueError("merged planning quote bound belongs to language_fields required only")
        if bound is not None and (type(bound) is not int or bound < 1):
            raise ValueError("merged planning quote bound must be a positive integer")
        for value in (
            self.max_concurrent_requests,
            self.max_response_bytes,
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

    @classmethod
    def from_settings(cls, planner: RequirementPlannerSettings) -> MergedPlanningLimits:
        return cls(
            max_concurrent_requests=planner.max_concurrent_requests,
            max_queue_depth=planner.max_queue_depth,
            cleanup_timeout_seconds=planner.cleanup_timeout_seconds,
            max_response_bytes=planner.max_response_bytes,
            language_fields=planner.language_fields.mode == "required",
            language_fields_max_quote_characters=(
                planner.language_fields.max_quote_characters
                if planner.language_fields.mode == "required"
                else None
            ),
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
    # The request's own cloud permission (decision 236): Claude is asked only when it is True.
    allow_cloud: bool
    # The job whose Claude caps and failure window every role shares (the planner's
    # ``escalation_job_id``); required when the service has an escalation route and the request
    # allows the cloud, never a per-call id.
    escalation_job_id: str | None
    # Decision 561: True only for an edit job (the request's typed marker); read only by the
    # ledger's edit-fragment fold. No default; a generation step passes False.
    edit_instruction: bool

    def __post_init__(self) -> None:
        if not isinstance(self.job_id, str) or not _OWNER_ID.fullmatch(self.job_id):
            raise ValueError("job_id is not a valid identifier")
        if type(self.allow_cloud) is not bool:
            raise TypeError("allow_cloud must be a bool")
        if type(self.edit_instruction) is not bool:
            raise TypeError("edit_instruction must be a bool")
        if self.edit_instruction and self.mode != "edit":
            raise ValueError("only an edit call may be an edit job")
        if self.escalation_job_id is not None and (
            not isinstance(self.escalation_job_id, str)
            or not _OWNER_ID.fullmatch(self.escalation_job_id)
        ):
            raise ValueError("escalation_job_id is not a valid identifier")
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
    check_context: MergedCheckContext | None = None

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

    @property
    def image_references(self) -> tuple[EnhancerImageReference, ...]:
        """The image numbers the model states its ``prompt`` names (empty without a reply)."""

        return () if self.call.reply is None else self.call.reply.image_references


class MergedTextSession:
    """The leased slot of one rewrite check: text-only calls inside one absolute deadline."""

    __slots__ = ("_deadline", "_job_id", "_transport", "_work_deadline", "sent")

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
        self.sent = 0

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
        prompt_revision: str | None = None,
    ) -> MergedTransportReply:
        """One completion. Raises ``PlannerProviderError`` (a closed outcome) or cancellation."""

        try:
            reply = await self._complete(
                system_text, user_text, response_schema, stage, prompt_revision or stage
            )
        except MergedEscalationError as error:
            self.sent += int(error.sent)
            raise
        except PlannerProviderError:
            self.sent += 1
            raise
        self.sent += 1
        if reply.model_id != self.descriptor.model_id:
            # A reply from another model than the configured one is not evidence of this check.
            raise PlannerProviderError(
                PlannerAttemptOutcome.RESPONSE_FAILURE,
                response_sha256=reply.sha256,
                qwen_failure_code=PlannerQwenFailureCode.MODEL_MISMATCH,
            )
        return reply

    async def _complete(
        self,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        stage: str,
        prompt_revision: str,
    ) -> MergedTransportReply:
        try:
            return await self._transport.complete_text(
                system_text=system_text,
                user_text=user_text,
                response_schema=response_schema,
                owner_run_id=self._job_id,
                stage=stage,
                deadline=self._deadline,
                work_deadline=self._work_deadline,
            )
        except (MergedEscalationError, PlannerProviderError):
            raise
        except Exception:
            # Local evidence counts the attempt even when the transport raises unexpectedly.
            self.sent += 1
            raise


class MergedCloudTextSession(MergedTextSession):
    def __init__(
        self,
        route: MergedCloudTextRoute,
        context: MergedCheckContext,
        work_deadline: float,
    ) -> None:
        self._route = route
        self._context = context
        self._work_deadline = work_deadline
        self.sent = 0

    @property
    def descriptor(self) -> PlannerProviderDescriptor:
        return self._route.descriptor

    async def _complete(
        self,
        system_text: str,
        user_text: str,
        response_schema: Mapping[str, object],
        stage: str,
        prompt_revision: str,
    ) -> MergedTransportReply:
        context = self._context
        assert context.escalation_job_id is not None and context.trigger is not None
        return await self._route.complete_text(
            system_text=system_text,
            user_text=user_text,
            response_schema=response_schema,
            job_id=context.escalation_job_id,
            owner_run_id=context.job_id,
            trigger=context.trigger,
            stage=stage,
            prompt_revision=prompt_revision,
            deadline=self._work_deadline,
        )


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
        extraction_method: ExtractionMethod = ExtractionMethod.LOCAL,
        clock: Callable[[], float] = time.monotonic,
        escalation: MergedEscalationRoute | None = None,
        failure_capture: PlannerFailureCapture | None = None,
        order_check: MergedOrderCheck | None,
        attesting_providers: Sequence[str] = (PROVIDER_LOCAL,),
        independence_scope: Literal["trust_all", "model", "provider"] = "trust_all",
    ) -> None:
        if settings.mode != "on":
            raise ValueError("the merged VLM service is composed only for merged_vlm.mode on")
        if escalation is not None and (
            escalation.descriptor.provider_kind not in _CLOUD_ROUTE_KINDS
            or escalation.repair_attempts not in {0, 1}
        ):
            raise ValueError(
                "the merged escalation route must be a Claude or Gemini route with 0 or 1 repair"
            )
        # Decision 412: a primary route makes no local call, so the local attempt keys are null
        # exactly then (the profile validator says the same; this keeps the service honest alone).
        if (escalation is not None and escalation.primary) != (settings.local_attempts is None):
            raise ValueError("the local attempt settings are null exactly for the primary route")
        self._transport = transport
        self._settings = settings
        self._escalation = escalation
        # Derived, no key of its own; the escalation share is spent by the Claude route below.
        self._stage_seconds = settings.stage_seconds(planning.cleanup_timeout_seconds)
        self._limits = MergedVlmLimits.from_settings(settings)
        self._planning = planning
        # ``None`` is ``requirement_planner.schema_failure_capture.enabled: false`` (decision 551).
        self._failure_capture = failure_capture
        # ``None`` is ``requirement_planner.edit_fold_check.mode: off`` (flag-only fold). The
        # check is answered by the local provider only; a cloud route's reply is recorded as
        # ``provider_unsupported`` and keeps every flagged event.
        self._order_check = order_check
        self._extraction_method = extraction_method
        self._clock = clock
        self._semaphore = asyncio.Semaphore(planning.max_concurrent_requests)
        self._cloud_text_slots = asyncio.Semaphore(planning.max_concurrent_requests)
        self._cloud_text_inflight = 0
        self._attesting_providers = tuple(attesting_providers)
        self._independence_scope = independence_scope
        self._max_admitted = planning.max_concurrent_requests + planning.max_queue_depth
        self._state_lock = threading.Lock()
        self._admitted = self._completed = self._rejected = self._inflight = 0
        self._active = self._max_active = 0

    @property
    def descriptor(self) -> PlannerProviderDescriptor:
        return self._transport.descriptor

    def authoring_descriptor(self, call: MergedCallResult) -> PlannerProviderDescriptor:
        """The identity of the route whose reply ``call`` accepted (the local one if none was).

        A Claude-accepted reply names the Claude route, never the local service: a record or a
        verifier that read the local descriptor would take a Claude-authored ledger for a Qwen
        one and overstate independence (decision 309). A call with no accepted reply authored
        nothing, so the nominal local descriptor stands (its ledger is capped untrusted). The
        accepted model must be the descriptor's own model, else the call is refused.
        """

        if call.route in CLOUD_MERGED_ROUTES:
            if (
                self._escalation is None
                or self._escalation.descriptor.provider_kind.value != call.route
            ):
                raise ValueError("a cloud reply needs the cloud route that accepted it")
            descriptor = self._escalation.descriptor
        else:
            descriptor = self._transport.descriptor
        if call.reply is not None and call.model != descriptor.model_id:
            raise ValueError("the accepted reply's model is not its route's model")
        return descriptor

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
    def escalation(self) -> MergedEscalationRoute | None:
        return self._escalation

    @property
    def extraction_method(self) -> ExtractionMethod:
        return self._extraction_method

    @property
    def reply_excerpt_bytes(self) -> int:
        """``merged_vlm.reply_excerpt_bytes``: the cap of a refused reply's evidence excerpt."""

        return self._settings.reply_excerpt_bytes

    @property
    def edit_check_timeout_seconds(self) -> float:
        """``merged_vlm.edit_check_timeout_seconds``: the cap on one whole rewrite check."""

        return self._settings.edit_check_timeout_seconds

    def require_text_route(self) -> None:
        routes: tuple[object, ...]
        if self._escalation is None:
            routes = (self._transport,)
        elif self._escalation.primary:
            routes = (self._escalation,)
        else:
            routes = (self._transport, self._escalation)
        if any(not callable(getattr(route, "complete_text", None)) for route in routes) or (
            self._escalation is not None
            and not callable(getattr(self._escalation, "check_capacity", None))
        ):
            raise ValueError("merged_vlm.candidate_check needs a text-only route")

    def check_policy_refusal(self, descriptor: PlannerProviderDescriptor) -> str | None:
        if not verifier_may_attest(descriptor.provider_id, self._attesting_providers):
            return "candidate_check_provider_unlisted"
        if self._independence_scope != "trust_all":
            return "candidate_check_same_model"
        return None

    @asynccontextmanager
    async def candidate_session(
        self,
        *,
        job_id: str,
        context: MergedCheckContext | None,
        timeout_seconds: float,
        calls: int,
    ) -> AsyncIterator[MergedTextSession]:
        if context is None or context.descriptor.provider_kind not in _CLOUD_ROUTE_KINDS:
            if (
                (self._escalation is not None and self._escalation.primary)
                or (context is None and self._escalation is not None)
                or (
                    context is not None
                    and (context.descriptor != self.descriptor or context.job_id != job_id)
                )
            ):
                raise ValueError("the local check requires its accepted route and job")
            async with self.text_session(job_id=job_id, timeout_seconds=timeout_seconds) as session:
                yield session
            return

        route = self._escalation
        if (
            route is None
            or route.descriptor != context.descriptor
            or context.escalation_job_id is None
            or context.trigger is None
            or route.primary != (context.trigger == PRIMARY_VLM_ROUTE_TRIGGER)
            or not context.allow_cloud
            or context.job_id != job_id
            or (
                route.primary
                and not cast("MergedPrimaryRoute", route).admits(
                    mode=context.mode, original_sha256=context.original_sha256
                )
            )
        ):
            raise MergedEscalationError(
                "candidate_check_setup_refused", PlannerAttemptOutcome.PROVIDER_FAILURE, sent=False
            )
        cloud = cast("MergedCloudTextRoute", route)
        if self._cloud_text_inflight >= self._max_admitted:
            raise PlannerBusyError("merged cloud check queue capacity is exhausted")
        self._cloud_text_inflight += 1
        work_end = asyncio.get_running_loop().time() + timeout_seconds
        try:
            async with asyncio.timeout_at(work_end + self._planning.cleanup_timeout_seconds):
                async with asyncio.timeout_at(work_end):
                    await self._cloud_text_slots.acquire()
                try:
                    if not await cloud.check_capacity(context, calls):
                        raise MergedEscalationError(
                            "candidate_check_budget_exhausted",
                            PlannerAttemptOutcome.PROVIDER_FAILURE,
                            sent=False,
                        )
                    yield MergedCloudTextSession(cloud, context, work_end)
                finally:
                    self._cloud_text_slots.release()
        finally:
            self._cloud_text_inflight -= 1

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
            source_image=step.source_image if step.mode == "edit" else None,
            language_fields=planning.language_fields,
        )
        rendered = render_merged_request(request, edit_instruction=step.edit_instruction)
        # Decision 236: escalation only under the request's own cloud permission. A service with
        # a route refuses a cloud-permitted step without the job id that every role shares (a
        # per-call id would split one job's caps and window).
        # A primary route is never skipped: without the cloud permission it refuses the call, it
        # does not turn into a local one.
        route = self._escalation
        if route is not None and not route.primary and not step.allow_cloud:
            route = None
        if route is not None and step.escalation_job_id is None:
            raise ValueError("Claude escalation needs the job id that every role shares")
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
                loop = asyncio.get_running_loop()
                # Anchored here, before the semaphore wait: the outer timeout began now, so the
                # local share and the escalation share are cut from the same origin.
                stage_start = loop.time()
                async with asyncio.timeout(self._stage_seconds):
                    await self._run_stage(
                        step, rendered, structured, plan_required, state, route, stage_start
                    )
            except TimeoutError:
                if state.escalation_open and state.claude_failure is None:
                    # The stage ended while a Claude call was in flight: it did not settle, and
                    # that, not the earlier local failure, is why the call has no reply.
                    state.claude_failure = state.failure = STAGE_DEADLINE
                else:
                    state.failure = state.failure_if_open(STAGE_DEADLINE)
            outcome = self._outcome(step, rendered, structured, plan_required, state, started)
            with self._state_lock:
                self._completed += 1
            return outcome
        finally:
            with self._state_lock:
                self._inflight -= 1

    async def _run_stage(
        self,
        step: MergedStep,
        rendered: RenderedMergedRequest,
        structured: RequirementLedger,
        plan_required: bool,
        state: _CallState,
        route: MergedEscalationRoute | None,
        stage_start: float,
    ) -> None:
        """The local attempts, then (decision 236) the Claude route when it is due.

        The stage budget is ``local_attempts * local_timeout + escalation_timeout + cleanup``. The
        local attempts end ``escalation_timeout + cleanup`` before the stage ends, so the
        escalation share is always left; a window-routed job spends no local time first, so after a
        failed Claude call its local attempts may use the share the Claude call did not.
        """

        settings = self._settings
        cleanup = self._planning.cleanup_timeout_seconds
        stage_end = stage_start + self._stage_seconds
        local_end = stage_end - settings.escalation_timeout_seconds - cleanup
        if route is None:
            await self._local(step, rendered, structured, plan_required, state, local_end)
            return
        job_id = cast("str", step.escalation_job_id)
        if route.primary:
            # Decision 412: Claude first and only; no local call, no window routing, no fallback.
            await self._primary(
                step, rendered, structured, plan_required, state, route, stage_end - cleanup
            )
            return
        if await route.window_route(job_id):
            # Trigger (b): the job goes straight to Claude and is not a local outcome.
            await self._escalate(
                step,
                rendered,
                structured,
                plan_required,
                state,
                route,
                "failure_rate_window",
                stage_end - cleanup,
            )
            if (
                state.reply is None
                and state.failure not in UNREPAIRABLE_CODES
                and operation_issue_from_attempts(state.attempts) is None
            ):
                await self._local(
                    step, rendered, structured, plan_required, state, stage_end - cleanup
                )
            return
        await self._local(step, rendered, structured, plan_required, state, local_end)
        if state.reply is not None:
            await route.record_local(job_id, failed=False)
            return
        if operation_issue_from_attempts(state.attempts) is not None:
            return
        # Only an allowlisted model failure enters the window or escalates; a refusal, a rate
        # limit, a setup failure, a busy queue or a spent stage records nothing.
        if not state.attempts or state.attempts[-1].outcome not in ESCALATION_TRIGGER_OUTCOMES:
            return
        await route.record_local(job_id, failed=True)
        if route.per_request and asyncio.get_running_loop().time() < stage_end - cleanup:
            await self._escalate(
                step,
                rendered,
                structured,
                plan_required,
                state,
                route,
                "per_request",
                stage_end - cleanup,
            )

    async def _primary(
        self,
        step: MergedStep,
        rendered: RenderedMergedRequest,
        structured: RequirementLedger,
        plan_required: bool,
        state: _CallState,
        route: MergedEscalationRoute,
        work_end: float,
    ) -> None:
        """The primary arm's one Claude call (and its repair), after the arm's own admission.

        A step without the request's cloud permission, or whose job the manifest did not register,
        is refused before the ledger is touched. Both end as a Haiku-arm failure with a closed
        code; neither is ever run locally.
        """

        refusal = None
        provider = _cloud_route(route.descriptor)
        if not step.allow_cloud:
            refusal = f"{provider}_setup_refused"
        elif not cast("MergedPrimaryRoute", route).admits(
            mode=step.mode, original_sha256=step.original.sha256
        ):
            refusal = f"{provider}_job_not_registered"
        if refusal is not None:
            descriptor = route.descriptor
            state.trigger = PRIMARY_VLM_ROUTE_TRIGGER
            state.attempts.append(
                PlannerAttemptEvidence(
                    provider_id=descriptor.provider_id,
                    model_id=descriptor.model_id,
                    runtime_revision=descriptor.runtime_revision,
                    attempt=PlannerAttemptKind.NORMAL,
                    outcome=PlannerAttemptOutcome.PROVIDER_FAILURE,
                    escalation_trigger=PRIMARY_VLM_ROUTE_TRIGGER,
                )
            )
            state.claude_failure = state.failure = refusal
            return
        await self._escalate(
            step,
            rendered,
            structured,
            plan_required,
            state,
            route,
            PRIMARY_VLM_ROUTE_TRIGGER,
            work_end,
        )

    async def _local(
        self,
        step: MergedStep,
        rendered: RenderedMergedRequest,
        structured: RequirementLedger,
        plan_required: bool,
        state: _CallState,
        stage_end: float,
    ) -> None:
        """The bounded local attempts, none of which may end after ``stage_end``."""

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
                settings = self._settings
                attempts, timeout = settings.local_attempts, settings.local_timeout_seconds
                if attempts is None or timeout is None:
                    # Unreachable for a primary route (``_run_stage`` never gets here); a profile
                    # without local attempts has no local call to make.
                    raise ValueError("the local VLM attempts are not configured")
                for index in range(attempts):
                    remaining = stage_end - loop.time()
                    if remaining <= 0:
                        state.failure = state.failure_if_open(STAGE_DEADLINE)
                        return
                    kind = (
                        PlannerAttemptKind.NORMAL if index == 0 else PlannerAttemptKind.REEVALUATION
                    )
                    work_deadline = loop.time() + min(timeout, remaining)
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
                            else PlannerProviderError(
                                PlannerAttemptOutcome.PROVIDER_FAILURE,
                                provider_detail=provider_failure_detail(raised),
                            )
                        )
                        _record_attempt(
                            state.attempts,
                            PlannerAttemptEvidence(
                                provider_id=descriptor.provider_id,
                                model_id=descriptor.model_id,
                                runtime_revision=descriptor.runtime_revision,
                                attempt=kind,
                                outcome=error.outcome,
                                response_sha256=error.response_sha256,
                                no_detail_reason=unparsed_domain_reason(error.outcome),
                                qwen_failure_code=error.qwen_failure_code,
                                provider_failure_detail=error.provider_detail,
                            ),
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
                    code = await self._accept(
                        step,
                        rendered,
                        plan_required,
                        completion,
                        kind,
                        state,
                        descriptor=descriptor,
                        method=self._extraction_method,
                        work_end=stage_end,
                    )
                    if code is None:
                        state.model = completion.model_id
                        state.route = "local"
                        return
                    state.failure = code
                    if code in OPERATION_ISSUE_CODES:
                        return
            finally:
                with self._state_lock:
                    self._active -= 1
        finally:
            self._semaphore.release()

    async def _escalate(
        self,
        step: MergedStep,
        rendered: RenderedMergedRequest,
        structured: RequirementLedger,
        plan_required: bool,
        state: _CallState,
        route: MergedEscalationRoute,
        trigger: EscalationTrigger,
        work_end: float,
    ) -> None:
        """Ask Claude (decision 236): the merged request and, when allowed, one strict repair.

        Nothing here is trusted for its source: every reply goes through ``_accept``, the same
        parse and plan binding as a local reply. One work deadline covers the call and its repair
        (``escalation_timeout_seconds``, never past ``work_end``). A failure leaves the call
        without a reply and names the Claude side's closed code; it never raises except for
        cancellation.
        """

        loop = asyncio.get_running_loop()
        deadline = min(loop.time() + self._settings.escalation_timeout_seconds, work_end)
        job_id = cast("str", step.escalation_job_id)
        state.trigger = trigger
        state.local_failure = (
            (state.failure or STAGE_DEADLINE) if trigger == "per_request" else None
        )
        image = rendered.request.source_image if rendered.include_source_image else None
        descriptor = route.descriptor
        method = ExtractionMethod(descriptor.provider_kind.value)
        previous: tuple[str, MergedReply | None] | None = None
        for repair in (False, True):
            first_content = None
            negative_scopes = None
            retag = None
            if repair:
                # Decision 296b: one strict repair of a refused reply, only for the
                # per-request trigger and only when the profile allows it.
                if (
                    previous is None
                    or trigger not in {"per_request", PRIMARY_VLM_ROUTE_TRIGGER}
                    or route.repair_attempts < 1
                    or state.claude_failure in UNREPAIRABLE_CODES
                ):
                    return
                first_content, first = previous
                if operation_issue_from_attempts(state.attempts) is not None:
                    retag = state.retag
                    if retag is None or not retag.replays(first_content, state.attempts):
                        return
                if plan_required:
                    negative_scopes = _reply_negative_scopes(
                        step.original,
                        first_content,
                        max_response_bytes=self._planning.max_response_bytes,
                        edit_instruction=step.edit_instruction,
                        merged=True,
                        decoded_plan=None if first is None else first.plan,
                    )
                    skip_reason = negative_scopes.repair_skip_reason
                    if skip_reason is not None:
                        record_repair_skip(state.attempts, skip_reason)
                        state.claude_failure = state.failure = skip_reason
                        return
                try:
                    repair_request = render_merged_repair(
                        rendered,
                        previous_reply=first_content,
                        issue_codes=_repair_issue_codes(
                            cast("str", state.claude_failure), state.attempts, retag is not None
                        ),
                        operation_retag_allowed=retag is not None,
                    )
                except ValueError:
                    # Includes ``MergedRequestError``: an unrenderable repair leaves the first
                    # reply's failure standing.
                    return
                system_text = repair_request.system_text
                user_text = repair_request.user_text
                revision = repair_request.prompt_revision
            else:
                first = None
                system_text, user_text = rendered.system_text, rendered.user_text
                revision = rendered.prompt_revision
            if loop.time() >= deadline:
                # A repair that cannot start leaves the first reply's failure standing.
                if not repair:
                    state.claude_failure = state.failure = CLAUDE_DEADLINE_EXCEEDED
                return
            # The arm's call is its first attempt, not a fallback after a local one (decision 412).
            first_kind = (
                PlannerAttemptKind.NORMAL
                if trigger == PRIMARY_VLM_ROUTE_TRIGGER
                else PlannerAttemptKind.FALLBACK
            )
            kind = PlannerAttemptKind.REPAIR if repair else first_kind
            # Counted before the await: a cancelled call was still reserved by the ledger.
            state.calls += 1
            state.claude_calls += 1
            state.repaired = repair
            # A repair of an unreadable first reply has no verdicts to be held to: it is judged by
            # the same parse, plan binding and survival checks as a first reply, and no more.
            state.repair_baseline = (
                None if not repair else ("first_verdicts" if first is not None else "none")
            )
            # The first reply's code stands if a repair is refused before it is sent (F5).
            prior_failure = state.claude_failure
            state.claude_failure = None
            try:
                completion = await route.complete(
                    system_text=system_text,
                    user_text=user_text,
                    response_schema=rendered.response_schema,
                    image=image,
                    prompt_revision=revision,
                    job_id=job_id,
                    owner_run_id=step.job_id,
                    trigger=trigger,
                    repair=repair,
                    deadline=deadline,
                )
            except Exception as raised:
                error = (
                    raised
                    if isinstance(raised, MergedEscalationError)
                    else MergedEscalationError(
                        CLAUDE_PROVIDER_FAILURE, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=True
                    )
                )
                if not error.sent:
                    state.calls -= 1
                    state.claude_calls -= 1
                    state.repaired = False
                    state.repair_baseline = None
                _record_attempt(
                    state.attempts,
                    PlannerAttemptEvidence(
                        provider_id=descriptor.provider_id,
                        model_id=descriptor.model_id,
                        runtime_revision=descriptor.runtime_revision,
                        attempt=kind,
                        outcome=error.outcome,
                        response_sha256=error.response_sha256,
                        escalation_trigger=trigger,
                        escalation_failure_code=error.escalation_failure_code,
                        no_detail_reason=unparsed_domain_reason(error.outcome),
                    ),
                )
                # A repair the ledger or setup refused never reached Claude, so the first reply's
                # code still names why the call has no reply (the refusal stays in the attempts).
                state.claude_failure = state.failure = (
                    prior_failure if repair and not error.sent else error.code
                )
                return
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
                        escalation_trigger=trigger,
                    )
                )
                state.claude_failure = state.failure = MODEL_MISMATCH
                return
            code = await self._accept(
                step,
                rendered,
                plan_required,
                completion,
                kind,
                state,
                descriptor=descriptor,
                method=method,
                work_end=deadline,
                trigger=trigger,
                hold=repair,
                first=first,
                first_content=first_content,
                negative_scopes=negative_scopes,
                retag=retag,
            )
            if code is None:
                state.model = completion.model_id
                state.route = _cloud_route(descriptor)
                state.claude_failure = None
                return
            state.claude_failure = state.failure = code
            previous = (completion.content, state.parsed)

    async def _order_check_run(
        self,
        step: MergedStep,
        plan: RequirementPlannerPayload,
        kind: PlannerAttemptKind,
        local: bool,
        work_end: float,
    ) -> OrderCheckRun | None:
        """The fold's second key for one merged plan; ``None`` when it is off or not an edit."""

        if self._order_check is None or not step.edit_instruction:
            return None
        planning = self._planning
        candidates = planner_order_candidates(step.original, plan)
        if not candidates:
            return None
        if not local:
            return unsupported_order_check(candidates)
        loop = asyncio.get_running_loop()
        work_deadline = min(work_end, loop.time() + self._order_check.timeout_seconds)
        return await run_order_check(
            self._order_check.provider,
            request_id=step.job_id,
            allow_cloud=step.allow_cloud,
            attempt="repair" if kind is PlannerAttemptKind.REPAIR else "normal",
            candidates=candidates,
            timeout_seconds=self._order_check.timeout_seconds,
            deadline=work_deadline + planning.cleanup_timeout_seconds,
            work_deadline=work_deadline,
            max_response_bytes=planning.max_response_bytes,
        )

    async def _accept(
        self,
        step: MergedStep,
        rendered: RenderedMergedRequest,
        plan_required: bool,
        completion: MergedTransportReply,
        kind: PlannerAttemptKind,
        state: _CallState,
        *,
        descriptor: PlannerProviderDescriptor,
        method: ExtractionMethod,
        work_end: float,
        trigger: EscalationTrigger | None = None,
        hold: bool = False,
        first: MergedReply | None = None,
        first_content: str | None = None,
        negative_scopes: NegativeScopeBaseline | None = None,
        retag: OperationRetagBaseline | None = None,
    ) -> str | None:
        """Parse one reply and, if a plan was asked for, bind it through the planner authority.

        Returns ``None`` when the reply is accepted (``state.reply`` and ``state.ledger`` are
        set) or the closed failure code. ``hold`` is a repair: its verdicts may not be looser than
        those of ``first`` and its plan may not raise an edit flag ``first`` did not set (``None``
        when the first reply produced no verdicts or plan).
        """

        planning = self._planning
        local = descriptor.provider_kind is PlannerProviderKind.LOCAL
        repair_baseline = None if negative_scopes is None else negative_scopes.repair_evidence
        if hold and plan_required:
            state.repair_text = repair_text_baseline(
                step.original, first, first_content, max_response_bytes=planning.max_response_bytes
            )
        state.parsed = None
        try:
            reply = parse_merged_reply(
                completion.content,
                rendered.request,
                max_response_bytes=planning.max_response_bytes,
            )
        except MergedReplyError as error:
            too_large = error.code == "response_too_large"
            saved = (
                self._failure_capture.save(
                    FailedReply(
                        content=completion.content,
                        sha256=completion.sha256,
                        provider_id=descriptor.provider_id,
                        model_id=descriptor.model_id,
                        call_id=completion.call_id,
                        attempt="repair" if kind is PlannerAttemptKind.REPAIR else "first",
                        path="merged",
                        classification=error.schema_classification,
                        failure_code=error.code,
                    ),
                    max_bytes=planning.max_response_bytes,
                )
                if not too_large and self._failure_capture is not None
                else None
            )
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
                        PlannerQwenFailureCode.RESPONSE_TOO_LARGE if too_large and local else None
                    ),
                    escalation_trigger=trigger,
                    negative_repair_baseline=repair_baseline,
                    **schema_evidence_fields(error.schema_classification, saved),
                )
            )
            return error.code
        state.parsed = reply
        if hold:
            refusal = repair_verdict_refusal(first, reply)
            if refusal is not None:
                # The refused repair still parsed: its detail is recorded like any other reply.
                if plan_required and reply.plan is not None:
                    detail_fields: dict[str, Any] = analyse_planner_reply(
                        step.original,
                        reply.plan,
                        edit_instruction=step.edit_instruction,
                    ).evidence_fields()
                else:
                    detail_fields = {"no_detail_reason": "no_plan_requested"}
                _record_attempt(
                    state.attempts,
                    PlannerAttemptEvidence(
                        provider_id=descriptor.provider_id,
                        model_id=descriptor.model_id,
                        runtime_revision=descriptor.runtime_revision,
                        attempt=kind,
                        outcome=PlannerAttemptOutcome.DOMAIN_FAILURE,
                        response_sha256=completion.sha256,
                        escalation_trigger=trigger,
                        **detail_fields,
                    ),
                )
                return refusal
        if plan_required:
            assert reply.plan is not None
            if retag is None:
                order_run = await self._order_check_run(step, reply.plan, kind, local, work_end)
            else:
                order_run = (
                    None
                    if retag.order_verdicts is None
                    else OrderCheckRun(retag.order_verdicts, None)
                )
            binding = bind_merged_plan(
                original=step.original,
                enhanced=step.enhanced,
                payload=reply.plan,
                extraction_method=method,
                descriptor=descriptor,
                attempt=kind,
                response_sha256=completion.sha256,
                previous_attempts=tuple(state.attempts),
                edit_instruction=step.edit_instruction,
                order_check=order_run,
                escalation_trigger=trigger,
            )
            uncarried = (
                uncarried_removal_targets(state.attempts, binding.ledger.requirements)
                if hold and binding.ledger is not None
                else frozenset()
            )
            supplied = (
                repair_supplied_negative_targets(
                    negative_scopes,
                    binding.ledger.requirements,
                    uncarried_removals=uncarried,
                )
                if hold and binding.ledger is not None
                else None
            )
            evidence = with_repaired_negative_targets(binding.attempt, supplied)
            if repair_baseline is not None:
                evidence = evidence.model_copy(update={"negative_repair_baseline": repair_baseline})
            proof = (
                admit_operation_retag(retag, binding.analysis, binding.ledger)
                if retag is not None and binding.ledger is not None
                else None
            )
            if (
                retag is not None
                and proof is None
                and not retag.keeps_declarations(binding.analysis)
            ):
                _record_attempt(
                    state.attempts,
                    evidence.model_copy(update={"outcome": PlannerAttemptOutcome.DOMAIN_FAILURE}),
                )
                return OPERATION_REPAIR_CHANGED
            if hold and binding.ledger is not None and binding.ledger.unbound_text_items:
                current_text = text_baseline(step.original, reply.plan)
                state.repair_text = (
                    current_text
                    if state.repair_text is None
                    else state.repair_text.include(current_text)
                )
            if hold and binding.trusted and binding.ledger is not None:
                # F-REMOVAL: a repair may keep an edit flag of the first reply, never raise one;
                # Scope and text must stay bound to the exact declarations in the first reply.
                uncarried_spans = frozenset(
                    (row.source.start, row.source.end)
                    for row in binding.ledger.requirements
                    if row.id in uncarried
                    and row.source.start is not None
                    and row.source.end is not None
                )
                refusal = (
                    "repair_changed_source_selectors"
                    if proof is None
                    and repair_changes_selectors(
                        negative_scopes,
                        step.original,
                        reply.plan,
                        first_payload=None if first is None else first.plan,
                        uncarried_removal_spans=uncarried_spans,
                        edit_instruction=step.edit_instruction,
                    )
                    else repair_flag_refusal(
                        step.original,
                        first,
                        binding.ledger,
                        negative_scopes=negative_scopes,
                        uncarried_removals=uncarried,
                        edit_instruction=step.edit_instruction,
                    )
                ) or repair_text_refusal(
                    step.original,
                    state.repair_text,
                    binding.ledger,
                    supplied_negative_ids=() if supplied is None else supplied,
                )
                if refusal is None and merged_repair_drops_bindings(
                    step.original,
                    None if first is None else first.plan,
                    binding.ledger,
                    proof,
                    edit_instruction=step.edit_instruction,
                    declarations=binding.analysis.declared_requirements(),
                    uncarried_removals=uncarried,
                ):
                    refusal = REPAIR_DROPPED_BINDING
                if refusal is not None:
                    # The binding already holds the refused repair's detail.
                    _record_attempt(
                        state.attempts,
                        evidence.model_copy(
                            update={"outcome": PlannerAttemptOutcome.DOMAIN_FAILURE}
                        ),
                    )
                    return refusal
            if proof is not None:
                evidence = evidence.model_copy(update={"operation_retag": proof})
            _record_attempt(state.attempts, evidence)
            if not binding.trusted or binding.ledger is None:
                operation_issue = operation_issue_from_attempts((evidence,))
                if (
                    operation_issue is not None
                    and binding.ledger is not None
                    and not local
                    and not hold
                ):
                    state.retag = operation_retag_baseline(
                        binding.analysis, binding.ledger, state.attempts
                    )
                return operation_issue or PLAN_UNTRUSTED
            state.ledger = carry_unbound_text(binding.ledger, state.repair_text)
            if evidence is not binding.attempt:
                state.ledger = RequirementLedger.model_validate(
                    state.ledger.model_dump(mode="python", exclude={"planner_attempts"})
                    | {"planner_attempts": tuple(state.attempts)}
                )
            if planning.language_fields_max_quote_characters is not None:
                # The merged plan is a ``required`` reply: it carries the same record the
                # planner's own ledger does, from the reply that was accepted.
                state.ledger = attach_language_record(
                    state.ledger,
                    reply.plan,
                    step.original,
                    max_quote_characters=planning.language_fields_max_quote_characters,
                )
        else:
            _record_attempt(
                state.attempts,
                PlannerAttemptEvidence(
                    provider_id=descriptor.provider_id,
                    model_id=descriptor.model_id,
                    runtime_revision=descriptor.runtime_revision,
                    attempt=kind,
                    outcome=PlannerAttemptOutcome.SUCCEEDED,
                    response_sha256=completion.sha256,
                    escalation_trigger=trigger,
                    no_detail_reason="no_plan_requested",
                ),
            )
        state.reply = reply
        return None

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
            )
            ledger = carry_unbound_text(ledger, state.repair_text)
            failure = state.failure or STAGE_DEADLINE
        else:
            # The structured ledger was already trusted: the plan stands, only the verdicts and
            # the prompt are lost.
            ledger = structured
            failure = state.failure or STAGE_DEADLINE
        label: MergedEscalation | None = None
        if state.trigger is not None:
            label = MergedEscalation(
                trigger=state.trigger,
                local_failure=state.local_failure,
                claude_calls=state.claude_calls,
                repaired=state.repaired,
                repair_baseline=state.repair_baseline,
                claude_failure=(
                    None
                    if accepted and state.route in CLOUD_MERGED_ROUTES
                    else (state.claude_failure or STAGE_DEADLINE)
                ),
            )
        call = MergedCallResult(
            rendered=rendered,
            reply=state.reply,
            failure=failure,
            model=state.model if accepted else None,
            route=state.route if accepted else None,
            calls=state.calls,
            replies=tuple(state.replies),
            escalation=label,
        )
        result = RequirementPlanningResult(
            ledger=ledger,
            decision=(
                PlannerServiceDecision.COMPLETE
                if ledger.status is LedgerStatus.COMPLETE
                else PlannerServiceDecision.NEEDS_REVIEW
            ),
            fallback_used=(
                accepted
                and state.route in CLOUD_MERGED_ROUTES
                and state.trigger != PRIMARY_VLM_ROUTE_TRIGGER
            ),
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
            check_context=(
                MergedCheckContext(
                    self.authoring_descriptor(call),
                    step.job_id,
                    step.escalation_job_id,
                    step.mode,
                    step.original.sha256,
                    step.allow_cloud,
                    state.trigger if call.route in CLOUD_MERGED_ROUTES else None,
                )
                if accepted
                else None
            ),
        )


def _record_attempt(
    attempts: list[PlannerAttemptEvidence], evidence: PlannerAttemptEvidence
) -> None:
    """Write one attempt; a parsed attempt without detail or a closed reason is refused."""

    require_attempt_evidence(evidence)
    attempts.append(evidence)


class _CallState:
    """The mutable bookkeeping of one call; created per call, never shared."""

    __slots__ = (
        "attempts",
        "calls",
        "claude_calls",
        "claude_failure",
        "failure",
        "ledger",
        "local_failure",
        "model",
        "parsed",
        "repair_baseline",
        "repair_text",
        "repaired",
        "replies",
        "reply",
        "retag",
        "route",
        "trigger",
    )

    def __init__(self) -> None:
        self.attempts: list[PlannerAttemptEvidence] = []
        self.replies: list[StoredReply] = []
        self.calls = 0
        self.failure: str | None = None
        self.ledger: RequirementLedger | None = None
        self.reply: MergedReply | None = None
        self.model: str | None = None
        self.route: Literal["local", "claude", "gemini"] | None = None
        # The reply of the latest ``_accept`` that parsed (a repair is held to the first one).
        self.parsed: MergedReply | None = None
        # Decision 236: why Claude was asked and what the Claude side did (None: never asked).
        self.trigger: EscalationTrigger | None = None
        self.local_failure: str | None = None
        self.claude_calls = 0
        self.claude_failure: str | None = None
        self.repaired = False
        self.repair_baseline: RepairBaseline | None = None
        self.repair_text: TextBaseline | None = None
        self.retag: OperationRetagBaseline | None = None

    @property
    def escalation_open(self) -> bool:
        """Claude was asked and the call still has no reply."""

        return self.trigger is not None and self.reply is None

    def failure_if_open(self, code: str) -> str:
        """The earlier failure of the call if one was recorded, else ``code``."""

        return code if self.reply is not None else (self.failure or code)


__all__ = [
    "CLAUDE_ARM_WINDOW_EXHAUSTED",
    "CLAUDE_BUDGET_EXHAUSTED",
    "CLAUDE_DEADLINE_EXCEEDED",
    "CLAUDE_JOB_NOT_REGISTERED",
    "CLAUDE_LEDGER_REFUSED",
    "CLAUDE_PROVIDER_FAILURE",
    "CLAUDE_SETUP_REFUSED",
    "CLAUDE_USD_BUDGET_EXHAUSTED",
    "MERGED_VLM_UNAVAILABLE",
    "MODEL_MISMATCH",
    "PLAN_UNTRUSTED",
    "STAGE_DEADLINE",
    "ConceptInputs",
    "MergedConceptSource",
    "MergedConcurrencySnapshot",
    "MergedEscalationError",
    "MergedEscalationRoute",
    "MergedPlanningLimits",
    "MergedPrimaryRoute",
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
