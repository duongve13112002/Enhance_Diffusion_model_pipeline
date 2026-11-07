"""R3-MERGED-VLM M3a/M3c: the edit gate's merged step (plan, concept verdicts, rewrite admission).

The step replaces the planner call of the correction gate. It owns three things only:

* the call (through ``MergedVlmService``), whose plan is bound by the planner's own authority;
* the concept input of the automatic reference stage (``build_merged_input``), built from the
  injected ``MergedConceptSource`` after the ledger is known;
* the edit rewrite (M3b, M3c). The editor instruction stays a deterministic template of the plan
  (``edit_compiler``); an admitted model-written prompt is added to it as one section
  (``EditRequest.rewritten_intent``). The candidate passes, in this order, the text-safety
  normalization, the reference-text leak check, the image-index check and the structured ledger
  check (no model call). Under ``merged_vlm.candidate_check: structured_then_vlm`` a candidate that
  only the structured check could not read becomes *pending*; the gate withdraws it for every
  reason that makes the model calls pointless, and only a still-pending one reaches
  ``check_rewrite``: a candidate ledger read with zero coverage tolerance, the structure rules and
  a per-requirement equivalence judgement (``merged_vlm_equivalence``), all inside one deadline.
  An admitted one becomes an ``EditRewriteBinding`` that the gate puts into the review bundle, so
  ``review_bundle_sha256`` binds it. Anything refused leaves the compiled instruction as it was,
  with the closed reason in the evidence.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from typing import Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
    model_validator,
)

from image_correction.contracts import CorrectionPolicy, RegistryId, Sha256Digest
from image_correction.editor_contracts import (
    MAX_TRANSPORT_PROMPT,
    RewrittenIntent,
    normalize_rewrite_text,
)
from image_correction.merged_concept_source import RetrievedConcepts
from image_correction.merged_reference_leak import REFERENCE_TEXT_LEAK, carries_reference_text
from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.merged_vlm_equivalence import (
    CANDIDATE_STAGE,
    EQUIVALENCE_PAIRING_INVALID,
    EQUIVALENCE_REPLY_INVALID,
    EQUIVALENCE_STAGE,
    CandidateCheck,
    EditModelCheck,
    EquivalenceReplyError,
    EquivalenceRequestError,
    ModelCheckCall,
    build_equivalence_request,
    judge_equivalence,
    parse_equivalence_reply,
    render_equivalence_request,
    structure_refusal,
)
from image_correction.merged_vlm_references import MergedConceptInput, build_merged_input
from image_correction.merged_vlm_service import (
    MergedConceptSource,
    MergedStep,
    MergedStepOutcome,
    MergedTarget,
    MergedTextSession,
    MergedVlmService,
)
from image_correction.prompt_enhancement import (
    candidate_ledger_from_reply,
    check_structured_edit_candidate,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import QwenClientError
from image_correction.reference_prompt_compiler import prompt_image_indexes
from image_correction.reply_failure_evidence import EquivalenceReplyFailure, role_reply_failure
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
)
from image_correction.requirement_planner import (
    PlannerBusyError,
    PlannerProviderError,
    RequirementPlanningInvocation,
    RequirementPlanningResult,
    render_requirement_planner_prompt_for_envelopes,
)

# Protocol-bound statuses and closed refusal reasons of the edit rewrite record.
ADMITTED: Final = "admitted"
NOT_PRODUCED: Final = "not_produced"
NOT_ADMITTED: Final = "not_admitted"
# A candidate that waits for the model check; the gate resolves it before any outcome leaves it.
PENDING_CHECK: Final = "pending_check"
REWRITE_TEXT_UNSAFE: Final = "rewrite_text_unsafe"
REWRITE_IMAGE_INDEX: Final = "rewrite_image_index"
REWRITE_BUDGET_EXCEEDED: Final = "rewrite_budget_exceeded"
REWRITE_AUTO_REFERENCE_ROUTE: Final = "rewrite_auto_reference_route"
REWRITE_REFERENCES_PRESENT: Final = "rewrite_references_present"
BOUND: Final = "bound"
CANDIDATE_CHECK_PENDING: Final = "candidate_check_pending"
CANDIDATE_CHECK_NOT_REACHED: Final = "candidate_check_not_reached"
CANDIDATE_CHECK_BUSY: Final = "candidate_check_busy"
CANDIDATE_CHECK_DEADLINE: Final = "candidate_check_deadline"
CANDIDATE_CHECK_PROVIDER_FAILURE: Final = "candidate_check_provider_failure"
CANDIDATE_CHECK_FAILED: Final = "candidate_check_failed"
CANDIDATE_PROMPT_INVALID: Final = "candidate_prompt_invalid"
CANDIDATE_INVALID_JSON: Final = "candidate_verification_invalid_json"
STRUCTURED_INCOMPLETE: Final = "candidate_ledger_structured_incomplete"
REQUIREMENT_EQUIVALENCE_JUDGED: Final = "requirement_equivalence_judged"
# The structured check's two admitting reasons; any other reason is a refusal.
_ADMITTING_REASONS: Final = frozenset({"preservation_proven", "ledger_equivalence_verified"})
# Safety-bound (M3c): the candidate ledger is read with no tolerance for a word that no
# requirement covers, so a model-written text carries no idea the structure rules cannot count.
# The planner profile's tolerances are for the user's own prompt and stay untouched.
_CANDIDATE_MIN_BLOCKING_RUN_UNITS: Final = 1
_CANDIDATE_MAX_UNCOVERED_FRACTION: Final = 0.0

RewriteFit = Callable[[RewrittenIntent], bool]


class MergedEditRewriteEvidence(BaseModel):
    """The model-written edit prompt as evidence: its digest and the closed check reason.

    ``admitted`` means the candidate passed every check; ``bound`` that the review bundle also
    carries its text (``prompt_sha256`` is then the digest of that stored, whitespace-collapsed
    text). A refused or withdrawn candidate keeps only the digest of what the model wrote and
    the closed reason. ``pending_check`` is internal to the gate and never leaves it.
    ``check_calls`` counts the model calls the check made (omitted while no check ran).
    ``reply_failure`` says why the equivalence reply was refused (a closed code and a bounded
    redacted excerpt; omitted otherwise, so every other record keeps its bytes).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["bound", "admitted", "not_admitted", "not_produced", "pending_check"]
    reason: RegistryId
    prompt_sha256: Sha256Digest | None = None
    check_calls: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    reply_failure: EquivalenceReplyFailure | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class EditRewriteBinding(BaseModel):
    """The admitted edit rewrite as the review bundle carries it (hash-bound with the bundle).

    The text is one safe visible line that names no image index (``RewrittenIntent`` is built
    from it). The permissions are recorded as the gate saw them; the route refuses a binding
    whose permissions differ from the verified request, and derives the keep lines from them.
    ``leak_min_span_bytes`` records the profile threshold the leak check ran with; the leak
    result itself is not recomputable from the bundle (the shown concept text is not stored).
    ``model_check`` is present exactly when the admission came from the model check
    (``requirement_equivalence_judged``): the pairs, model identity and call digests.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str
    text_sha256: Sha256Digest
    ledger_sha256: Sha256Digest
    original_prompt_sha256: Sha256Digest
    allow_pose_change: StrictBool
    allow_layout_change: StrictBool
    check_reason: Literal[
        "preservation_proven", "ledger_equivalence_verified", "requirement_equivalence_judged"
    ]
    leak_min_span_bytes: StrictInt
    model_check: EditModelCheck | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_text_and_digest(self) -> Self:
        # Durable bytes are untrusted: rebuild the contract record, which re-runs every
        # text rule, and recompute the digest.
        self.intent()
        if hashlib.sha256(self.text.encode("utf-8")).hexdigest() != self.text_sha256:
            raise ValueError("edit rewrite digest does not match its text")
        if self.leak_min_span_bytes < 1 or len(self.text) > MAX_TRANSPORT_PROMPT:
            raise ValueError("edit rewrite record is invalid")
        if (self.check_reason == REQUIREMENT_EQUIVALENCE_JUDGED) != (self.model_check is not None):
            raise ValueError("edit rewrite model check and check reason disagree")
        return self

    def intent(self) -> RewrittenIntent:
        """The editor contract record, with the keep lines derived from the recorded permissions."""

        return RewrittenIntent(
            text=self.text,
            keep_pose=not self.allow_pose_change,
            keep_layout=not self.allow_layout_change,
        )


@dataclass(frozen=True, slots=True)
class PendingRewrite:
    """A candidate that passed every cheap check and awaits the model check (in process only)."""

    text: str
    text_sha256: str
    original_text: str
    original_format: PromptFormat
    allow_pose_change: bool
    allow_layout_change: bool
    leak_min_span_bytes: int
    ledger_sha256: str
    original_prompt_sha256: str

    def intent(self) -> RewrittenIntent:
        return RewrittenIntent(
            text=self.text,
            keep_pose=not self.allow_pose_change,
            keep_layout=not self.allow_layout_change,
        )


@dataclass(frozen=True, slots=True)
class MergedEditRewrite:
    """The gate's result for one edit prompt: the evidence and, only if admitted, the binding.

    ``pending`` is set only between the structured check and the model check, together with the
    evidence status ``pending_check``; the gate resolves it (``check_rewrite`` or a withdrawal)
    before the result is used for a bundle or an outcome.
    """

    evidence: MergedEditRewriteEvidence
    binding: EditRewriteBinding | None
    pending: PendingRewrite | None = None

    def fit_intent(self) -> RewrittenIntent | None:
        """The text a route would be sent: the binding's, else the pending candidate's."""

        if self.binding is not None:
            return self.binding.intent()
        return None if self.pending is None else self.pending.intent()


@dataclass(frozen=True, slots=True)
class MergedEditPlan:
    """What the merged step established for one edit job, before the audit."""

    planning: RequirementPlanningResult
    outcome: MergedStepOutcome
    concepts: tuple[RetrievedConcept, ...]
    # The concept source answered ok without a complete identity: the gate blocks the plan.
    concepts_unbound: bool = False


class MergedEditPlanner:
    """The gate seam: one merged call in place of the planner call."""

    def __init__(
        self,
        *,
        service: MergedVlmService,
        concepts: MergedConceptSource,
        target: MergedTarget,
        leak_min_span_bytes: int,
        candidate_check: CandidateCheck,
    ) -> None:
        if not isinstance(service, MergedVlmService):
            raise TypeError("the merged edit step needs a MergedVlmService")
        if not isinstance(target, MergedTarget):
            raise TypeError("the merged edit step needs a MergedTarget")
        if type(leak_min_span_bytes) is not int or leak_min_span_bytes < 1:
            raise ValueError("leak_min_span_bytes must be a positive integer")
        if candidate_check not in ("structured_only", "structured_then_vlm"):
            raise ValueError("candidate_check must be structured_only or structured_then_vlm")
        if candidate_check == "structured_then_vlm" and not callable(
            getattr(service.transport, "complete_text", None)
        ):
            raise ValueError(
                "merged_vlm.candidate_check structured_then_vlm needs a transport that can "
                "complete a text-only request"
            )
        self._service = service
        self._concepts = concepts
        self._target = target
        self._leak_min_span_bytes = leak_min_span_bytes
        self._candidate_check = candidate_check

    @property
    def service(self) -> MergedVlmService:
        return self._service

    @property
    def candidate_check(self) -> CandidateCheck:
        return self._candidate_check

    async def plan(self, planning: RequirementPlanningInvocation) -> MergedEditPlan:
        """Run the merged call for ``planning``; raises the contract's closed ``ValueError``."""

        found = await self._concepts.concepts(
            original=planning.original_prompt, job_id=planning.request_id
        )
        retrieved = tuple(found)
        outcome = await self._service.run(
            MergedStep(
                mode="edit",
                job_id=planning.request_id,
                original=planning.original_prompt,
                enhanced=planning.enhanced_prompt,
                source_image=planning.source_image,
                concepts=retrieved,
                target=self._target,
                allow_cloud=planning.allow_cloud,
                escalation_job_id=planning.escalation_job_id,
                edit_instruction=planning.edit_instruction,
            )
        )
        return MergedEditPlan(
            planning=outcome.planning,
            outcome=outcome,
            concepts=retrieved,
            concepts_unbound=isinstance(found, RetrievedConcepts) and found.identity_unbound,
        )

    def concept_input(self, plan: MergedEditPlan, ledger: RequirementLedger) -> MergedConceptInput:
        """The reference stage input: verdicts, rule net and binding for the trusted ledger."""

        inputs = self._concepts.edit_inputs(ledger=ledger, concepts=plan.concepts)
        return build_merged_input(
            plan.outcome.call,
            rule_net=inputs.rule_net,
            binding=inputs.binding,
            ledger_sha256=ledger.sha256,
        )

    def rewrite(
        self,
        plan: MergedEditPlan,
        ledger: RequirementLedger,
        *,
        original_text: str,
        original_format: PromptFormat,
        policy: CorrectionPolicy,
    ) -> MergedEditRewrite:
        """Check the model-written edit prompt and bind it only if every check admits it.

        Order matters: text safety, then the reference-text leak (so a leaked description can
        never be admitted because it happens to match the ledger), then the image index, then
        the structured ledger check (no model call, read in the original's declared format).
        Under ``structured_then_vlm`` a candidate that only the structured reading could not
        cover is returned *pending*; ``check_rewrite`` resolves it. Every refusal is a closed
        reason; none costs a job cap or a call.
        """

        prompt = plan.outcome.prompt
        if prompt is None:
            return MergedEditRewrite(
                MergedEditRewriteEvidence(
                    status=NOT_PRODUCED, reason=plan.outcome.failure or NOT_PRODUCED
                ),
                None,
            )
        digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()

        def refused(reason: str) -> MergedEditRewrite:
            return MergedEditRewrite(
                MergedEditRewriteEvidence(status=NOT_ADMITTED, reason=reason, prompt_sha256=digest),
                None,
            )

        text = normalize_rewrite_text(prompt)
        if text is None or "{{" in text or "}}" in text:
            return refused(REWRITE_TEXT_UNSAFE)
        shown = plan.outcome.call.rendered.request
        if carries_reference_text(
            prompt,
            original=shown.original.raw_content,
            shown=shown.concepts,
            min_span_bytes=self._leak_min_span_bytes,
        ):
            return refused(REFERENCE_TEXT_LEAK)
        # A number the model states for its own rewrite refuses it like a tag does: the code owns
        # the image roles of an edit. No number word is read.
        if prompt_image_indexes(text) or plan.outcome.image_references:
            return refused(REWRITE_IMAGE_INDEX)
        admitted, reason = check_structured_edit_candidate(
            prompt,
            original=original_text,
            ledger=ledger,
            max_atomic_excerpt_units=self._service.planning_limits.max_atomic_excerpt_units,
            original_format=original_format,
        )
        text_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
        original_sha256 = hashlib.sha256(original_text.encode("utf-8")).hexdigest()
        if (
            not admitted
            and reason == STRUCTURED_INCOMPLETE
            and self._candidate_check == "structured_then_vlm"
        ):
            pending = PendingRewrite(
                text=text,
                text_sha256=text_sha256,
                original_text=original_text,
                original_format=original_format,
                allow_pose_change=policy.allow_pose_change,
                allow_layout_change=policy.allow_layout_change,
                leak_min_span_bytes=self._leak_min_span_bytes,
                ledger_sha256=ledger.sha256,
                original_prompt_sha256=original_sha256,
            )
            return MergedEditRewrite(
                MergedEditRewriteEvidence(
                    status=PENDING_CHECK, reason=CANDIDATE_CHECK_PENDING, prompt_sha256=text_sha256
                ),
                None,
                pending,
            )
        if not admitted or reason not in _ADMITTING_REASONS:
            return refused(reason)
        binding = EditRewriteBinding(
            text=text,
            text_sha256=text_sha256,
            ledger_sha256=ledger.sha256,
            original_prompt_sha256=original_sha256,
            allow_pose_change=policy.allow_pose_change,
            allow_layout_change=policy.allow_layout_change,
            check_reason=reason,  # type: ignore[arg-type]
            leak_min_span_bytes=self._leak_min_span_bytes,
        )
        return MergedEditRewrite(
            MergedEditRewriteEvidence(status=ADMITTED, reason=reason, prompt_sha256=text_sha256),
            binding,
        )

    async def check_rewrite(
        self,
        rewrite: MergedEditRewrite,
        ledger: RequirementLedger,
        *,
        job_id: str,
        gate_remaining_seconds: float | None = None,
    ) -> MergedEditRewrite:
        """Resolve a pending candidate with the model check; any other result is returned as is.

        One deadline (``edit_check_timeout_seconds``) covers the wait for the service's slot and
        both calls, and the planner cleanup reserve sits on top of it. ``gate_remaining_seconds``
        is what is left of the gate's own planning deadline (``None``: no deadline). The check
        starts only when the whole cap plus the reserve fits in it, so no call can outlive the
        gate; otherwise the rewrite is withdrawn with no call and the job goes on with the plan's
        own text. Cancellation propagates; every other failure is a closed refusal and the
        compiled instruction stands.
        """

        pending = rewrite.pending
        if pending is None:
            return rewrite
        calls = [0]
        refusals: list[EquivalenceReplyFailure] = []
        cap = self._service.edit_check_timeout_seconds

        def refused(reason: str) -> MergedEditRewrite:
            return MergedEditRewrite(
                MergedEditRewriteEvidence(
                    status=NOT_ADMITTED,
                    reason=reason,
                    prompt_sha256=pending.text_sha256,
                    check_calls=calls[0],
                    reply_failure=refusals[0] if refusals else None,
                ),
                None,
            )

        reserve = self._service.planning_limits.cleanup_timeout_seconds
        if gate_remaining_seconds is not None and gate_remaining_seconds < cap + reserve:
            return refused(CANDIDATE_CHECK_DEADLINE)
        try:
            async with self._service.text_session(job_id=job_id, timeout_seconds=cap) as session:
                outcome = await self._judge(session, pending, ledger, calls, refusals)
        except PlannerBusyError:
            return refused(CANDIDATE_CHECK_BUSY)
        except TimeoutError:
            return refused(CANDIDATE_CHECK_DEADLINE)
        except Exception:
            # Cancellation is not an ``Exception`` and propagates; the text of any other failure
            # is never kept.
            return refused(CANDIDATE_CHECK_FAILED)
        if isinstance(outcome, str):
            return refused(outcome)
        binding = EditRewriteBinding(
            text=pending.text,
            text_sha256=pending.text_sha256,
            ledger_sha256=pending.ledger_sha256,
            original_prompt_sha256=pending.original_prompt_sha256,
            allow_pose_change=pending.allow_pose_change,
            allow_layout_change=pending.allow_layout_change,
            check_reason=REQUIREMENT_EQUIVALENCE_JUDGED,
            leak_min_span_bytes=pending.leak_min_span_bytes,
            model_check=outcome,
        )
        return MergedEditRewrite(
            MergedEditRewriteEvidence(
                status=ADMITTED,
                reason=REQUIREMENT_EQUIVALENCE_JUDGED,
                prompt_sha256=pending.text_sha256,
                check_calls=calls[0],
            ),
            binding,
        )

    async def _judge(
        self,
        session: MergedTextSession,
        pending: PendingRewrite,
        ledger: RequirementLedger,
        calls: list[int],
        refusals: list[EquivalenceReplyFailure],
    ) -> EditModelCheck | str:
        """The two calls and the rules between them: the model check record, or a closed reason."""

        service = self._service
        limits = service.planning_limits
        descriptor = session.descriptor
        try:
            envelope = build_prompt_envelope(
                prompt_id="enhancement-candidate",
                role=PromptRole.ORIGINAL,
                raw_content=pending.text,
                declared_format=pending.original_format,
            )
        except ValueError:
            return CANDIDATE_PROMPT_INVALID
        extraction = render_requirement_planner_prompt_for_envelopes(
            envelope,
            None,
            source_image=None,
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            max_atomic_excerpt_units=limits.max_atomic_excerpt_units,
            # Under ``off`` the candidate extraction is the v7 protocol and
            # ``candidate_ledger_from_reply`` refuses any language field; under ``required`` it
            # asks for the fields and the candidate ledger carries the record.
            language_fields=limits.language_fields,
        )
        try:
            calls[0] += 1
            first = await session.complete(
                system_text=extraction.system_text,
                user_text=extraction.user_text,
                response_schema=extraction.response_schema,
                stage=CANDIDATE_STAGE,
            )
            candidate, reason = candidate_ledger_from_reply(
                envelope,
                first.content,
                response_sha256=first.sha256,
                max_response_bytes=limits.max_response_bytes,
                max_atomic_excerpt_units=limits.max_atomic_excerpt_units,
                min_blocking_uncovered_run_units=_CANDIDATE_MIN_BLOCKING_RUN_UNITS,
                max_uncovered_unit_fraction=_CANDIDATE_MAX_UNCOVERED_FRACTION,
                provider_id=descriptor.provider_id,
                model_id=descriptor.model_id,
                runtime_revision=descriptor.runtime_revision,
                method=service.extraction_method,
                language_fields_max_quote_characters=limits.language_fields_max_quote_characters,
            )
            if candidate is None:
                return reason
            refusal = structure_refusal(ledger, candidate)
            if refusal is not None:
                return refusal
            try:
                request = build_equivalence_request(
                    pending.original_text,
                    pending.text,
                    ledger,
                    candidate,
                    max_reason_characters=service.limits.max_reason_characters,
                )
                rendered = render_equivalence_request(request)
            except EquivalenceRequestError:
                return CANDIDATE_PROMPT_INVALID
            calls[0] += 1
            second = await session.complete(
                system_text=rendered.system_text,
                user_text=rendered.user_text,
                response_schema=rendered.response_schema,
                stage=EQUIVALENCE_STAGE,
            )
        except PlannerProviderError as error:
            if error.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED:
                return CANDIDATE_CHECK_DEADLINE
            return CANDIDATE_CHECK_PROVIDER_FAILURE
        except QwenClientError:
            return CANDIDATE_INVALID_JSON
        try:
            reply = parse_equivalence_reply(
                second.content, request, max_response_bytes=limits.max_response_bytes
            )
        except EquivalenceReplyError as error:
            # The reply text is in hand whichever provider answered; the sent texts are redacted
            # from the excerpt before the byte cut.
            # Evidence only: a record that cannot be built never changes the refusal.
            with suppress(ValueError):
                refusals.append(
                    role_reply_failure(
                        EquivalenceReplyFailure,
                        error.failure_code,
                        second.content,
                        self._service.reply_excerpt_bytes,
                        (rendered.system_text, rendered.user_text),
                    )
                )
            if error.code == "pair_ids":
                return EQUIVALENCE_PAIRING_INVALID
            return EQUIVALENCE_REPLY_INVALID
        refusal, pairs = judge_equivalence(request, reply)
        if refusal is not None:
            return refusal
        try:
            return EditModelCheck(
                provider_id=descriptor.provider_id,
                model_id=descriptor.model_id,
                extraction=ModelCheckCall(
                    prompt_revision=extraction.prompt_revision,
                    prompt_sha256=extraction.sha256,
                    reply_sha256=first.sha256,
                ),
                candidate_ledger_sha256=candidate.sha256,
                equivalence=ModelCheckCall(
                    prompt_revision=rendered.prompt_revision,
                    prompt_sha256=rendered.sha256,
                    reply_sha256=reply.sha256,
                ),
                pairs=pairs,
            )
        except ValidationError:
            return CANDIDATE_CHECK_FAILED


def apply_rewrite_fit(rewrite: MergedEditRewrite, fit: RewriteFit | None) -> MergedEditRewrite:
    """Drop an admitted or pending rewrite that does not fit the guarded routes (the plan stands).

    ``fit`` is the production route check (every guarded route of the chain, plan plus rewrite);
    ``None`` means no route has a prompt budget. A drop keeps the digest and names the closed
    reason, and never fails the job: the compiled instruction is the plan's own.
    """

    intent = rewrite.fit_intent()
    if intent is None or fit is None:
        return rewrite
    try:
        fits = fit(intent)
    except Exception:
        # A route that cannot say whether the text fits is a route it may not be sent to.
        fits = False
    if fits is True:
        return rewrite
    return withdraw_rewrite(rewrite, REWRITE_BUDGET_EXCEEDED)


def withdraw_rewrite(rewrite: MergedEditRewrite, reason: str) -> MergedEditRewrite:
    """An admitted or pending rewrite that is not sent after all: no binding, the closed ``reason``.

    A rewrite that was never admitted is returned as it is (its own refusal reason stays).
    """

    if rewrite.binding is None and rewrite.pending is None:
        return rewrite
    return MergedEditRewrite(
        MergedEditRewriteEvidence(
            status=NOT_ADMITTED,
            reason=reason,
            prompt_sha256=rewrite.evidence.prompt_sha256,
            check_calls=rewrite.evidence.check_calls,
        ),
        None,
    )


__all__ = [
    "ADMITTED",
    "BOUND",
    "CANDIDATE_CHECK_BUSY",
    "CANDIDATE_CHECK_DEADLINE",
    "CANDIDATE_CHECK_FAILED",
    "CANDIDATE_CHECK_NOT_REACHED",
    "CANDIDATE_CHECK_PENDING",
    "CANDIDATE_CHECK_PROVIDER_FAILURE",
    "CANDIDATE_INVALID_JSON",
    "CANDIDATE_PROMPT_INVALID",
    "NOT_ADMITTED",
    "NOT_PRODUCED",
    "PENDING_CHECK",
    "REQUIREMENT_EQUIVALENCE_JUDGED",
    "REWRITE_AUTO_REFERENCE_ROUTE",
    "REWRITE_BUDGET_EXCEEDED",
    "REWRITE_IMAGE_INDEX",
    "REWRITE_REFERENCES_PRESENT",
    "REWRITE_TEXT_UNSAFE",
    "STRUCTURED_INCOMPLETE",
    "EditRewriteBinding",
    "MergedEditPlan",
    "MergedEditPlanner",
    "MergedEditRewrite",
    "MergedEditRewriteEvidence",
    "PendingRewrite",
    "RewriteFit",
    "apply_rewrite_fit",
    "withdraw_rewrite",
]
