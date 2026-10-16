"""R3-MERGED-VLM M3a: the edit gate's merged step (plan, concept verdicts, rewrite evidence).

The step replaces the planner call of the correction gate. It owns three things only:

* the call (through ``MergedVlmService``), whose plan is bound by the planner's own authority;
* the concept input of the automatic reference stage (``build_merged_input``), built from the
  injected ``MergedConceptSource`` after the ledger is known;
* the edit rewrite evidence. The editor instruction is a deterministic template of the plan
  (``edit_compiler``), so a model-written edit prompt has no slot until batch M3b. M3a checks the
  candidate (strict structured ledger equivalence, no model call), records only its digest and the
  closed reason, and reports it ``not_wired_to_editor``: the editor never receives it.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict

from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.merged_concept_source import RetrievalSummary, RetrievedConcepts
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
from image_correction.requirement_ledger import RequirementLedger
from image_correction.requirement_planner import (
    RequirementPlanningInvocation,
    RequirementPlanningResult,
)

# Protocol-bound: the status of an edit rewrite that exists only as evidence in M3a.
NOT_WIRED_TO_EDITOR: Final = "not_wired_to_editor"
NOT_PRODUCED: Final = "not_produced"
NOT_ADMITTED: Final = "not_admitted"


class MergedEditRewriteEvidence(BaseModel):
    """The model-written edit prompt as evidence: its digest and the closed check reason.

    The text itself is not stored here (it is in the stored merged reply); ``status`` is
    ``not_wired_to_editor`` when the strict ledger equivalence check admitted the candidate, and
    the editor still receives the compiled instruction.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["not_wired_to_editor", "not_admitted", "not_produced"]
    reason: RegistryId
    prompt_sha256: Sha256Digest | None = None


@dataclass(frozen=True, slots=True)
class MergedEditPlan:
    """What the merged step established for one edit job, before the audit."""

    planning: RequirementPlanningResult
    outcome: MergedStepOutcome
    concepts: tuple[RetrievedConcept, ...]
    # What the product concept source observed (None for a source that reports none).
    retrieval: RetrievalSummary | None = None


class MergedEditPlanner:
    """The gate seam: one merged call in place of the planner call."""

    def __init__(
        self,
        *,
        service: MergedVlmService,
        concepts: MergedConceptSource,
        target: MergedTarget,
    ) -> None:
        if not isinstance(service, MergedVlmService):
            raise TypeError("the merged edit step needs a MergedVlmService")
        if not isinstance(target, MergedTarget):
            raise TypeError("the merged edit step needs a MergedTarget")
        self._service = service
        self._concepts = concepts
        self._target = target

    @property
    def service(self) -> MergedVlmService:
        return self._service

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
            )
        )
        return MergedEditPlan(
            planning=outcome.planning,
            outcome=outcome,
            concepts=retrieved,
            retrieval=found.retrieval if isinstance(found, RetrievedConcepts) else None,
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

    def rewrite_evidence(
        self,
        plan: MergedEditPlan,
        ledger: RequirementLedger,
        *,
        original_text: str,
    ) -> MergedEditRewriteEvidence:
        """Check the model-written edit prompt (structured equivalence only) and record it."""

        prompt = plan.outcome.prompt
        if prompt is None:
            return MergedEditRewriteEvidence(
                status=NOT_PRODUCED, reason=plan.outcome.failure or NOT_PRODUCED
            )
        digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        admitted, reason = check_structured_edit_candidate(
            prompt,
            original=original_text,
            ledger=ledger,
            max_atomic_excerpt_units=self._service.planning_limits.max_atomic_excerpt_units,
        )
        return MergedEditRewriteEvidence(
            status=NOT_WIRED_TO_EDITOR if admitted else NOT_ADMITTED,
            reason=reason,
            prompt_sha256=digest,
        )


__all__ = [
    "NOT_ADMITTED",
    "NOT_PRODUCED",
    "NOT_WIRED_TO_EDITOR",
    "MergedEditPlan",
    "MergedEditPlanner",
    "MergedEditRewriteEvidence",
]
