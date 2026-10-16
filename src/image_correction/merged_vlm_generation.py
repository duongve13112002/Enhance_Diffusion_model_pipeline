"""R3-MERGED-VLM M3a: the generation pipeline's merged step (plan, concept verdicts, prompt).

The step replaces the planner call of the ``plan`` stage and the enhancer's rewrite call. It owns:

* the call, through ``MergedVlmService`` (the plan is bound by the planner's own authority);
* the application of the concept verdicts to the retrieved bundle (``apply_concepts_to_bundle``,
  the M2 survival rule), after retrieval and before the image verification;
* the in-process observation of the stage (status, closed failure, attempts, seconds) for the job
  record. Nothing here is a ledger or a verdict by itself.

The prompt the call wrote is only a candidate: the enhancer checks it (token budget, roster
composition, image index tokens, ledger equivalence) before the generator may see it.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Final, Literal

from image_correction.generation_references import GenerationReferenceBundle
from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.merged_vlm_references import MergedCallResult, apply_concepts_to_bundle
from image_correction.merged_vlm_service import (
    MERGED_VLM_UNAVAILABLE,
    MergedConceptSource,
    MergedStep,
    MergedStepOutcome,
    MergedTarget,
    MergedVlmService,
)
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_planner import PlannerProviderDescriptor

CandidateCheck = Literal["structured_only", "structured_then_vlm"]
# Protocol-bound: the job-record key of the merged stage observation.
RECORD_KEY: Final = "merged_vlm"
# Safety-bound closed reason: the model-written prompt carries reference text (R-261, zero leaks).
REFERENCE_TEXT_LEAK: Final = "merged_reference_text_leak"


def _folded(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _carries(marker: str, folded_prompt: str) -> bool:
    """Whether ``marker`` stands as its own token run inside the folded prompt."""

    return (
        re.search(rf"(?<!\w){re.escape(marker)}(?!\w)", folded_prompt) is not None
        if marker
        else False
    )


@dataclass(frozen=True, slots=True)
class MergedGenerationPlan:
    """What the merged call established for one generation job (in process, never restored).

    A job resumed from the store has no merged state: its stored bundle and prompt are the
    already-applied results, so nothing is called or applied twice.
    """

    outcome: MergedStepOutcome
    concepts: tuple[RetrievedConcept, ...]
    descriptor: PlannerProviderDescriptor

    @property
    def call(self) -> MergedCallResult:
        return self.outcome.call

    @property
    def candidate_prompt(self) -> str | None:
        """The model-written prompt, or None when there is none or it carries reference text."""

        prompt = self.outcome.prompt
        return None if prompt is None or self.leaks_reference_text(prompt) else prompt

    @property
    def fallback_reason(self) -> str:
        """Why no candidate reaches the enhancer: a leak is not an unavailable call."""

        if self.outcome.prompt is not None and self.candidate_prompt is None:
            return REFERENCE_TEXT_LEAK
        return MERGED_VLM_UNAVAILABLE

    def leaks_reference_text(self, prompt: str) -> bool:
        """Whether ``prompt`` repeats a retrieved concept's internal id or description.

        Only text the user's own prompt does not contain counts, so a user who writes the same
        words is not refused. An all-letter id is an ordinary word and cannot be told from prose;
        every other id (an underscore, a digit) is an internal key and is matched as a token.
        """

        original = _folded(self.call.rendered.request.original.raw_content)
        folded = _folded(prompt)
        for concept in self.concepts:
            id_marker = _folded(concept.concept_id)
            for marker in (
                id_marker if not id_marker.isalpha() else "",
                _folded(concept.description),
            ):
                if marker and _carries(marker, folded) and not _carries(marker, original):
                    return True
        return False

    def record(self) -> dict[str, Any]:
        """Payload-free job-record observation: closed codes, counts and the stage duration."""

        call = self.outcome.call
        return {
            "status": "applied" if call.reply is not None else "unavailable",
            "failure": call.failure,
            "plan_requested": self.outcome.plan_requested,
            "ledger_trusted": self.outcome.ledger_trusted,
            "attempts": call.calls,
            "route": call.route,
            "model": call.model,
            "concepts": len(self.concepts),
            "reply_sha256s": [item.sha256 for item in call.replies],
            "seconds": round(self.outcome.seconds, 6),
        }


class MergedGenerationStep:
    """The stages' seam: one merged call per job, then the verdicts on the retrieved bundle."""

    def __init__(
        self,
        *,
        service: MergedVlmService,
        concepts: MergedConceptSource,
        candidate_check: CandidateCheck,
    ) -> None:
        if not isinstance(service, MergedVlmService):
            raise TypeError("the merged generation step needs a MergedVlmService")
        if candidate_check not in ("structured_only", "structured_then_vlm"):
            raise ValueError("candidate_check must be structured_only or structured_then_vlm")
        self._service = service
        self._concepts = concepts
        self._candidate_check = candidate_check

    @property
    def service(self) -> MergedVlmService:
        return self._service

    @property
    def structured_only(self) -> bool:
        return self._candidate_check == "structured_only"

    async def plan(
        self, *, job_id: str, original: PromptEnvelope, target: MergedTarget
    ) -> MergedGenerationPlan:
        """Run the merged call for one job; raises the contract's closed ``ValueError``."""

        retrieved = tuple(await self._concepts.concepts(original=original, job_id=job_id))
        outcome = await self._service.run(
            MergedStep(
                mode="generate",
                job_id=job_id,
                original=original,
                enhanced=None,
                source_image=None,
                concepts=retrieved,
                target=target,
            )
        )
        return MergedGenerationPlan(
            outcome=outcome,
            concepts=retrieved,
            descriptor=self._service.descriptor,
        )

    def apply(
        self, plan: MergedGenerationPlan, bundle: GenerationReferenceBundle
    ) -> GenerationReferenceBundle:
        """Drop the references whose concept is not kept; a failed call drops every one."""

        inputs = self._concepts.generation_inputs(bundle=bundle, concepts=plan.concepts)
        return apply_concepts_to_bundle(
            bundle, plan.outcome.call, rule_net=inputs.rule_net, binding=inputs.binding
        )


__all__ = [
    "RECORD_KEY",
    "REFERENCE_TEXT_LEAK",
    "MergedGenerationPlan",
    "MergedGenerationStep",
]
