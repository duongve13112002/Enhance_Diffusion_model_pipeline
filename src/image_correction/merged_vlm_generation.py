"""R3-MERGED-VLM M3a: the generation pipeline's merged step (plan, concept verdicts, prompt).

The step replaces the planner call of the ``plan`` stage and the enhancer's rewrite call. It owns:

* the call, through ``MergedVlmService`` (the plan is bound by the planner's own authority);
* fail-closed reference handling when intent is unavailable or independent image verification
  is disabled; the merged call never claims to have judged a later, unseen catalogue;
* the in-process observation of the stage (status, closed failure, attempts, seconds) for the job
  record. Nothing here is a ledger or a verdict by itself.

The prompt the call wrote is only a candidate: the enhancer checks it (token budget, roster
composition, image index tokens, ledger equivalence) before the generator may see it.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import Any, Final

from image_correction.generation_references import GenerationReferenceBundle
from image_correction.image_references import EnhancerImageReference
from image_correction.merged_concept_source import (
    RetrievalSummary,
    positive_requirement_ids,
)
from image_correction.merged_reference_leak import REFERENCE_TEXT_LEAK, carries_reference_text
from image_correction.merged_vlm_contract import RetrievedConcept
from image_correction.merged_vlm_equivalence import CandidateCheck
from image_correction.merged_vlm_references import (
    ConceptBinding,
    MergedCallResult,
    apply_concepts_to_bundle,
)
from image_correction.merged_vlm_service import (
    MERGED_VLM_UNAVAILABLE,
    MergedEscalationError,
    MergedStep,
    MergedStepOutcome,
    MergedTarget,
    MergedTextSession,
    MergedVlmService,
)
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import PlannerImage, PlannerProviderDescriptor
from image_correction.route_a_evidence import RouteAPick

# Protocol-bound: the job-record key of the merged stage observation.
RECORD_KEY: Final = "merged_vlm"


@dataclass(frozen=True, slots=True)
class MergedGenerationPlan:
    """What the merged call established for one generation job (in process, never restored).

    A job resumed from the store has no merged state: its stored bundle and prompt are the
    already-applied results, so nothing is called or applied twice.
    """

    outcome: MergedStepOutcome
    concepts: tuple[RetrievedConcept, ...]
    # The route that authored the accepted reply (Claude after an escalation), never the local
    # service by default: the plan's provider and model identity come from here.
    descriptor: PlannerProviderDescriptor
    # ``merged_vlm.reference_leak_min_span_bytes``: the shortest copied span that is a leak.
    leak_min_span_bytes: int
    # What the product concept source observed (None for a source that reports none).
    retrieval: RetrievalSummary | None = None
    # The source answered ok without a complete identity: the pipeline treats the plan as an
    # untrusted ledger (``ledger_untrusted`` cap, no retrieval, no enhancement).
    concepts_unbound: bool = False
    # C11 e3 (Q4): the closed code that withdrew the model-written prompt. The second reader did
    # not affirm a span the merged ledger called affirmative, so the ledger the rewrite was
    # checked against is in doubt for that span; the plan's own text stands.
    rewrite_withdrawn: str | None = None

    @property
    def call(self) -> MergedCallResult:
        return self.outcome.call

    @property
    def candidate_prompt(self) -> str | None:
        """The model-written prompt, or None when there is none, it carries reference text or
        it was withdrawn (``rewrite_withdrawn``)."""

        prompt = self.outcome.prompt
        if prompt is None or self.rewrite_withdrawn is not None:
            return None
        return None if self.leaks_reference_text(prompt) else prompt

    @property
    def candidate_image_references(self) -> tuple[EnhancerImageReference, ...]:
        """The image numbers the model states its candidate prompt names (checked later)."""

        return self.outcome.image_references

    @property
    def fallback_reason(self) -> str:
        """Why no candidate reaches the enhancer: a leak is not an unavailable call."""

        if self.outcome.prompt is not None and self.rewrite_withdrawn is not None:
            return self.rewrite_withdrawn
        if self.outcome.prompt is not None and self.candidate_prompt is None:
            return REFERENCE_TEXT_LEAK
        return MERGED_VLM_UNAVAILABLE

    def leaks_reference_text(self, prompt: str) -> bool:
        """Whether ``prompt`` repeats a retrieved concept's internal id or description.

        The comparison is against the concepts as the call showed them (the description cut by
        ``description_max_characters``), script-neutral and without word boundaries
        (``merged_reference_leak``). Only text the user's own prompt does not contain counts, so
        a user who writes the same words is not refused.
        """

        request = self.call.rendered.request
        return carries_reference_text(
            prompt,
            original=request.original.raw_content,
            shown=request.concepts,
            min_span_bytes=self.leak_min_span_bytes,
        )

    def record(self) -> dict[str, Any]:
        """Payload-free job-record observation: closed codes, counts and the stage duration."""

        call = self.outcome.call
        record: dict[str, Any] = {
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
        if self.retrieval is not None:
            # A sibling key only a retrieval-reporting source adds; other records stay unchanged.
            record["retrieval"] = self.retrieval.record()
        if self.rewrite_withdrawn is not None:
            # A sibling key only a withdrawn rewrite adds; every other record keeps its keys.
            record["rewrite_withdrawn"] = self.rewrite_withdrawn
        return record


class MergedGenerationStep:
    """The stages' seam: one merged call per job, then the verdicts on the retrieved bundle."""

    def __init__(
        self,
        *,
        service: MergedVlmService,
        candidate_check: CandidateCheck,
        leak_min_span_bytes: int,
    ) -> None:
        if not isinstance(service, MergedVlmService):
            raise TypeError("the merged generation step needs a MergedVlmService")
        if candidate_check not in ("structured_only", "structured_then_vlm"):
            raise ValueError("candidate_check must be structured_only or structured_then_vlm")
        if type(leak_min_span_bytes) is not int or leak_min_span_bytes < 1:
            raise ValueError("leak_min_span_bytes must be a positive integer")
        self._service = service
        self._candidate_check = candidate_check
        self._leak_min_span_bytes = leak_min_span_bytes

    @property
    def service(self) -> MergedVlmService:
        return self._service

    @property
    def structured_only(self) -> bool:
        return self._candidate_check == "structured_only"

    @asynccontextmanager
    async def candidate_session(
        self,
        plan: MergedGenerationPlan,
        timeout_seconds: float,
        *,
        job_id: str,
        generation_candidates: int | None = None,
    ) -> AsyncIterator[MergedTextSession]:
        context = plan.outcome.check_context
        if context is None or context.descriptor != plan.descriptor:
            raise MergedEscalationError(
                "candidate_check_binding_mismatch",
                PlannerAttemptOutcome.PROVIDER_FAILURE,
                sent=False,
            )
        refusal = self._service.check_policy_refusal(context.descriptor)
        if refusal is not None:
            raise MergedEscalationError(refusal, PlannerAttemptOutcome.PROVIDER_FAILURE, sent=False)
        async with self._service.candidate_session(
            job_id=job_id,
            context=replace(context, generation_candidates=generation_candidates),
            timeout_seconds=timeout_seconds,
            calls=1,
        ) as session:
            yield session

    async def plan(
        self,
        *,
        job_id: str,
        original: PromptEnvelope,
        target: MergedTarget,
        allow_cloud: bool,
        escalation_job_id: str | None,
        source_image: PlannerImage | None = None,
    ) -> MergedGenerationPlan:
        """Run the merged call for one job; raises the contract's closed ``ValueError``.

        ``allow_cloud`` is the request's own permission for the decision-236 Claude route and
        ``escalation_job_id`` the job whose caps and failure window every Claude role shares.
        """

        # Intent precedes retrieval. The pipeline's later reference stage executes the
        # model-derived ENTITY keywords; raw prompt scoring cannot restrict this reading.
        retrieved: tuple[RetrievedConcept, ...] = ()
        outcome = await self._service.run(
            MergedStep(
                mode="generate" if source_image is None else "edit",
                job_id=job_id,
                original=original,
                enhanced=None,
                source_image=source_image,
                concepts=retrieved,
                target=target,
                allow_cloud=allow_cloud,
                escalation_job_id=escalation_job_id,
                edit_instruction=source_image is not None,
            )
        )
        return MergedGenerationPlan(
            outcome=outcome,
            concepts=retrieved,
            descriptor=self._service.authoring_descriptor(outcome.call),
            leak_min_span_bytes=self._leak_min_span_bytes,
            retrieval=None,
            concepts_unbound=False,
        )

    def apply(
        self,
        plan: MergedGenerationPlan,
        bundle: GenerationReferenceBundle,
        route_a: Sequence[RouteAPick] | None = None,
    ) -> GenerationReferenceBundle:
        """Withhold unjudged references; a failed intent call drops every one.

        ``route_a`` are the experimental route-A picks (R3-ROUTE-A-W2), bound as explicit rows;
        A pick is bound only when the ledger's checked
        record proves its requirement positive (``proven_positive_requirements``); an unproven
        pick is not bound, so its references fall to the merged rule and, with no merged verdict,
        are dropped (fail-closed: no model said the prompt asks for it).
        """

        ledger = plan.outcome.ledger
        if plan.concepts:
            raise ValueError("pre-intent concept retrieval is retired")
        proven = positive_requirement_ids(ledger)
        bound_picks = (
            None if route_a is None else [pick for pick in route_a if pick.requirement_id in proven]
        )
        return apply_concepts_to_bundle(
            bundle,
            plan.outcome.call,
            rule_net={},
            binding=ConceptBinding({}),
            route_a=bound_picks or None,
        )


__all__ = [
    "RECORD_KEY",
    "REFERENCE_TEXT_LEAK",
    "MergedGenerationPlan",
    "MergedGenerationStep",
]
