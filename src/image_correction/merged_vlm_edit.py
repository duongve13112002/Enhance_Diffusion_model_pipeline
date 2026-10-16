"""R3-MERGED-VLM M3a: the edit gate's merged step (plan, concept verdicts, rewrite evidence).

The step replaces the planner call of the correction gate. It owns three things only:

* the call (through ``MergedVlmService``), whose plan is bound by the planner's own authority;
* the concept input of the automatic reference stage (``build_merged_input``), built from the
  injected ``MergedConceptSource`` after the ledger is known;
* the edit rewrite (M3b). The editor instruction stays a deterministic template of the plan
  (``edit_compiler``); an admitted model-written prompt is added to it as one section
  (``EditRequest.rewritten_intent``). The candidate passes, in this order, the text-safety
  normalization, the reference-text leak check, the image-index check and the strict structured
  ledger equivalence (no model call); an admitted one becomes an ``EditRewriteBinding`` that the
  gate puts into the review bundle, so ``review_bundle_sha256`` binds it. Anything refused leaves
  the compiled instruction as it was, with the closed reason in the evidence.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Literal, Self

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, model_validator

from image_correction.contracts import CorrectionPolicy, RegistryId, Sha256Digest
from image_correction.editor_contracts import (
    MAX_TRANSPORT_PROMPT,
    RewrittenIntent,
    normalize_rewrite_text,
)
from image_correction.merged_reference_leak import REFERENCE_TEXT_LEAK, carries_reference_text
from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.merged_vlm_references import MergedConceptInput, build_merged_input
from image_correction.merged_vlm_service import (
    MergedConceptSource,
    MergedStep,
    MergedStepOutcome,
    MergedTarget,
    MergedVlmService,
)
from image_correction.prompt_enhancement import check_structured_edit_candidate
from image_correction.reference_prompt_compiler import prompt_image_indexes
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_planner import (
    RequirementPlanningInvocation,
    RequirementPlanningResult,
)

# Protocol-bound statuses and closed refusal reasons of the edit rewrite record.
ADMITTED: Final = "admitted"
NOT_PRODUCED: Final = "not_produced"
NOT_ADMITTED: Final = "not_admitted"
REWRITE_TEXT_UNSAFE: Final = "rewrite_text_unsafe"
REWRITE_IMAGE_INDEX: Final = "rewrite_image_index"
REWRITE_BUDGET_EXCEEDED: Final = "rewrite_budget_exceeded"
REWRITE_AUTO_REFERENCE_ROUTE: Final = "rewrite_auto_reference_route"
BOUND: Final = "bound"
# The structured check's two admitting reasons; any other reason is a refusal.
_ADMITTING_REASONS: Final = frozenset({"preservation_proven", "ledger_equivalence_verified"})

RewriteFit = Callable[[RewrittenIntent], bool]


class MergedEditRewriteEvidence(BaseModel):
    """The model-written edit prompt as evidence: its digest and the closed check reason.

    ``admitted`` means the candidate passed every check; ``bound`` that the review bundle also
    carries its text (``prompt_sha256`` is then the digest of that stored, whitespace-collapsed
    text). A refused or withdrawn candidate keeps only the digest of what the model wrote and
    the closed reason.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["bound", "admitted", "not_admitted", "not_produced"]
    reason: RegistryId
    prompt_sha256: Sha256Digest | None = None


class EditRewriteBinding(BaseModel):
    """The admitted edit rewrite as the review bundle carries it (hash-bound with the bundle).

    The text is one safe visible line that names no image index (``RewrittenIntent`` is built
    from it). The permissions are recorded as the gate saw them; the route refuses a binding
    whose permissions differ from the verified request, and derives the keep lines from them.
    ``leak_min_span_bytes`` records the profile threshold the leak check ran with; the leak
    result itself is not recomputable from the bundle (the shown concept text is not stored).
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str
    text_sha256: Sha256Digest
    ledger_sha256: Sha256Digest
    original_prompt_sha256: Sha256Digest
    allow_pose_change: StrictBool
    allow_layout_change: StrictBool
    check_reason: Literal["preservation_proven", "ledger_equivalence_verified"]
    leak_min_span_bytes: StrictInt

    @model_validator(mode="after")
    def validate_text_and_digest(self) -> Self:
        # Durable bytes are untrusted: rebuild the contract record, which re-runs every
        # text rule, and recompute the digest.
        self.intent()
        if hashlib.sha256(self.text.encode("utf-8")).hexdigest() != self.text_sha256:
            raise ValueError("edit rewrite digest does not match its text")
        if self.leak_min_span_bytes < 1 or len(self.text) > MAX_TRANSPORT_PROMPT:
            raise ValueError("edit rewrite record is invalid")
        return self

    def intent(self) -> RewrittenIntent:
        """The editor contract record, with the keep lines derived from the recorded permissions."""

        return RewrittenIntent(
            text=self.text,
            keep_pose=not self.allow_pose_change,
            keep_layout=not self.allow_layout_change,
        )


@dataclass(frozen=True, slots=True)
class MergedEditRewrite:
    """The gate's result for one edit prompt: the evidence and, only if admitted, the binding."""

    evidence: MergedEditRewriteEvidence
    binding: EditRewriteBinding | None


@dataclass(frozen=True, slots=True)
class MergedEditPlan:
    """What the merged step established for one edit job, before the audit."""

    planning: RequirementPlanningResult
    outcome: MergedStepOutcome
    concepts: tuple[RetrievedConcept, ...]


class MergedEditPlanner:
    """The gate seam: one merged call in place of the planner call."""

    def __init__(
        self,
        *,
        service: MergedVlmService,
        concepts: MergedConceptSource,
        target: MergedTarget,
        leak_min_span_bytes: int,
    ) -> None:
        if not isinstance(service, MergedVlmService):
            raise TypeError("the merged edit step needs a MergedVlmService")
        if not isinstance(target, MergedTarget):
            raise TypeError("the merged edit step needs a MergedTarget")
        if type(leak_min_span_bytes) is not int or leak_min_span_bytes < 1:
            raise ValueError("leak_min_span_bytes must be a positive integer")
        self._service = service
        self._concepts = concepts
        self._target = target
        self._leak_min_span_bytes = leak_min_span_bytes

    @property
    def service(self) -> MergedVlmService:
        return self._service

    async def plan(self, planning: RequirementPlanningInvocation) -> MergedEditPlan:
        """Run the merged call for ``planning``; raises the contract's closed ``ValueError``."""

        retrieved = tuple(
            await self._concepts.concepts(
                original=planning.original_prompt, job_id=planning.request_id
            )
        )
        outcome = await self._service.run(
            MergedStep(
                mode="edit",
                job_id=planning.request_id,
                original=planning.original_prompt,
                enhanced=planning.enhanced_prompt,
                source_image=planning.source_image,
                concepts=retrieved,
                target=self._target,
            )
        )
        return MergedEditPlan(planning=outcome.planning, outcome=outcome, concepts=retrieved)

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
        policy: CorrectionPolicy,
    ) -> MergedEditRewrite:
        """Check the model-written edit prompt and bind it only if every check admits it.

        Order matters: text safety, then the reference-text leak (so a leaked description can
        never be admitted because it happens to match the ledger), then the image index, then
        the strict structured ledger equivalence (no model call). Every refusal is a closed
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
        if prompt_image_indexes(text):
            return refused(REWRITE_IMAGE_INDEX)
        admitted, reason = check_structured_edit_candidate(
            prompt,
            original=original_text,
            ledger=ledger,
            max_atomic_excerpt_units=self._service.planning_limits.max_atomic_excerpt_units,
        )
        if not admitted or reason not in _ADMITTING_REASONS:
            return refused(reason)
        text_sha256 = hashlib.sha256(text.encode("utf-8")).hexdigest()
        binding = EditRewriteBinding(
            text=text,
            text_sha256=text_sha256,
            ledger_sha256=ledger.sha256,
            original_prompt_sha256=hashlib.sha256(original_text.encode("utf-8")).hexdigest(),
            allow_pose_change=policy.allow_pose_change,
            allow_layout_change=policy.allow_layout_change,
            check_reason=reason,  # type: ignore[arg-type]
            leak_min_span_bytes=self._leak_min_span_bytes,
        )
        return MergedEditRewrite(
            MergedEditRewriteEvidence(status=ADMITTED, reason=reason, prompt_sha256=text_sha256),
            binding,
        )


def apply_rewrite_fit(rewrite: MergedEditRewrite, fit: RewriteFit | None) -> MergedEditRewrite:
    """Drop an admitted rewrite that does not fit the guarded routes (the plan then stands).

    ``fit`` is the production route check (every guarded route of the chain, plan plus rewrite);
    ``None`` means no route has a prompt budget. A drop keeps the digest and names the closed
    reason, and never fails the job: the compiled instruction is the plan's own.
    """

    binding = rewrite.binding
    if binding is None or fit is None:
        return rewrite
    try:
        fits = fit(binding.intent())
    except Exception:
        # A route that cannot say whether the text fits is a route it may not be sent to.
        fits = False
    if fits is True:
        return rewrite
    return withdraw_rewrite(rewrite, REWRITE_BUDGET_EXCEEDED)


def withdraw_rewrite(rewrite: MergedEditRewrite, reason: str) -> MergedEditRewrite:
    """An admitted rewrite that is not sent after all: no binding, the closed ``reason``.

    A rewrite that was never admitted is returned as it is (its own refusal reason stays).
    """

    if rewrite.binding is None:
        return rewrite
    return MergedEditRewrite(
        MergedEditRewriteEvidence(
            status=NOT_ADMITTED, reason=reason, prompt_sha256=rewrite.evidence.prompt_sha256
        ),
        None,
    )


__all__ = [
    "ADMITTED",
    "BOUND",
    "NOT_ADMITTED",
    "NOT_PRODUCED",
    "REWRITE_AUTO_REFERENCE_ROUTE",
    "REWRITE_BUDGET_EXCEEDED",
    "REWRITE_IMAGE_INDEX",
    "REWRITE_TEXT_UNSAFE",
    "EditRewriteBinding",
    "MergedEditPlan",
    "MergedEditPlanner",
    "MergedEditRewrite",
    "MergedEditRewriteEvidence",
    "RewriteFit",
    "apply_rewrite_fit",
    "withdraw_rewrite",
]
