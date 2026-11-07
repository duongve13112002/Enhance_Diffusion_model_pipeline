"""TEST DOUBLES for the merged VLM service (R3-MERGED-VLM M3a): never live evidence.

``TransportDouble`` stands in for the planner-stage Qwen lease: it answers a rendered merged
request from the labelled ``MergedVlmDouble`` (or raises a scripted failure, or hangs) and counts
open calls so a test can prove the lease is released on every exit. ``ConceptSourceDouble`` is the
injected ``MergedConceptSource`` of the tests; the product source is R3-CONCEPT-RETRIEVAL.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from image_correction.config import MergedVlmSettings
from image_correction.generation_planning import generation_prompt_envelope
from image_correction.generation_references import GenerationReferenceBundle
from image_correction.merged_concept_source import RetrievalSummary, RetrievedConcepts
from image_correction.merged_vlm_contract import RenderedMergedRequest, RetrievedConcept
from image_correction.merged_vlm_references import ConceptBinding
from image_correction.merged_vlm_service import (
    ConceptInputs,
    MergedEscalationRoute,
    MergedPlanningLimits,
    MergedStep,
    MergedTarget,
    MergedTransportReply,
    MergedVlmService,
)
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementLedger,
)
from image_correction.requirement_planner import (
    PlannerDeploymentMode,
    PlannerProviderDescriptor,
    PlannerProviderError,
    PlannerProviderKind,
)
from tests.support.merged_vlm_double import DoubleOutageError, MergedVlmDouble

DESCRIPTOR = PlannerProviderDescriptor(
    provider_id="qwen-requirement-planner",
    provider_kind=PlannerProviderKind.LOCAL,
    model_id="qwen35-2b",
    deployment_mode=PlannerDeploymentMode.MANAGED_LOCAL,
    production_eligible=True,
    structured_repair=False,
    cloud_first=False,
    local_runtime=True,
)
CONCEPTS_CLIENT: dict[str, Any] = {
    "base_url": "http://127.0.0.1:8070",
    "allow_remote_endpoint": False,
    "api_key_file": ".secrets/knowledge-concepts.api-key",
    "tls_ca_bundle_file": None,
    "connect_timeout_seconds": 2.0,
    "retrieval_seconds": 20.0,
    "max_response_bytes": 262_144,
}
SETTINGS: dict[str, Any] = {
    "mode": "on",
    "local_attempts": 1,
    "local_timeout_seconds": 6.0,
    "escalation_timeout_seconds": 9.0,
    "max_concepts_per_call": 8,
    "description_max_characters": 600,
    "max_reason_characters": 160,
    "reference_leak_min_span_bytes": 24,
    "candidate_check": "structured_only",
    "edit_check_timeout_seconds": 15.0,
    "reply_excerpt_bytes": 512,
    "concepts": CONCEPTS_CLIENT,
}
PLANNING = MergedPlanningLimits(
    max_concurrent_requests=2,
    max_queue_depth=2,
    cleanup_timeout_seconds=1.0,
    max_response_bytes=65_536,
    max_atomic_excerpt_units=4,
    min_blocking_uncovered_run_units=1,
    max_uncovered_unit_fraction=0.34,
)
FAST: dict[str, float] = {"local_timeout_seconds": 0.2, "escalation_timeout_seconds": 0.2}
TARGET = MergedTarget(family="flux2", max_prompt_tokens=512)
# The reference-leak span the doubles' settings carry (``reference_leak_min_span_bytes``).
LEAK_SPAN = 24
EDIT_PROMPT = "Cho bé cầm một tô phở"
GEN_PROMPT = "a red cat"
TAG_PROMPT = "entity:cat"


def fast_planning(**updates: Any) -> MergedPlanningLimits:
    """The planning limits with a short cleanup reserve, so deadline tests stay fast."""

    values: dict[str, Any] = {
        "max_concurrent_requests": PLANNING.max_concurrent_requests,
        "max_queue_depth": PLANNING.max_queue_depth,
        "cleanup_timeout_seconds": 0.05,
        "max_response_bytes": PLANNING.max_response_bytes,
        "max_atomic_excerpt_units": PLANNING.max_atomic_excerpt_units,
        "min_blocking_uncovered_run_units": PLANNING.min_blocking_uncovered_run_units,
        "max_uncovered_unit_fraction": PLANNING.max_uncovered_unit_fraction,
    }
    values.update(updates)
    return MergedPlanningLimits(**values)


def settings(**updates: Any) -> MergedVlmSettings:
    return MergedVlmSettings.model_validate({**SETTINGS, **updates})


def natural(text: str, role: PromptRole = PromptRole.ORIGINAL) -> PromptEnvelope:
    return generation_prompt_envelope("job-1", role, text)


def tags(text: str = TAG_PROMPT) -> PromptEnvelope:
    return build_prompt_envelope(
        prompt_id="job-1-original",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.TAGS,
    )


@dataclass(frozen=True)
class TextCall:
    """One text-only call as the transport saw it (no image ever rides on it)."""

    system_text: str
    user_text: str
    response_schema: dict[str, Any]
    owner_run_id: str
    stage: str


@dataclass
class TransportDouble:
    """Scripted planner-stage lease. A step is a ``MergedVlmDouble``, an exception or ``"hang"``.

    A hanging step honours ``work_deadline`` like the real transport: it ends as the closed
    ``deadline_exceeded`` failure. ``open_calls`` returns to zero on every exit, including
    cancellation, which is what the lease-release tests assert.
    """

    steps: Sequence[Any] = ()
    default: Any = None
    descriptor: PlannerProviderDescriptor = DESCRIPTOR
    model_id: str | None = None
    delay: float = 0.0
    attempts: list[PlannerAttemptKind] = field(default_factory=list)
    owners: list[str] = field(default_factory=list)
    rendered: list[RenderedMergedRequest] = field(default_factory=list)
    deadlines: list[tuple[float, float]] = field(default_factory=list)
    open_calls: int = 0
    peak_open: int = 0
    started: asyncio.Event = field(default_factory=asyncio.Event)
    # The text-only calls of the M3c rewrite check: a step is a callable of the call, an
    # exception, "hang" or a plain reply string; ``text_calls`` records every call made.
    text_steps: Sequence[Any] = ()
    text_default: Any = None
    text_delays: Sequence[float] = ()
    text_model_id: str | None = None
    text_calls: list[TextCall] = field(default_factory=list)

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
        call = TextCall(system_text, user_text, dict(response_schema), owner_run_id, stage)
        index = len(self.text_calls)
        self.text_calls.append(call)
        self.deadlines.append((deadline, work_deadline))
        self.open_calls += 1
        self.peak_open = max(self.peak_open, self.open_calls)
        self.started.set()
        try:
            step = self.text_steps[index] if index < len(self.text_steps) else self.text_default
            if isinstance(step, BaseException):
                raise step
            pause = self.text_delays[index] if index < len(self.text_delays) else 0.0
            try:
                async with asyncio.timeout_at(work_deadline):
                    if step == "hang":
                        await asyncio.sleep(3600)
                    if pause:
                        await asyncio.sleep(pause)
            except TimeoutError:
                raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED) from None
            assert step is not None, "the transport double has no scripted text behaviour"
            content = step(call) if callable(step) else str(step)
            return MergedTransportReply(
                content=content,
                sha256=hashlib.sha256(content.encode("utf-8", "surrogatepass")).hexdigest(),
                model_id=self.text_model_id or self.model_id or self.descriptor.model_id,
            )
        finally:
            self.open_calls -= 1

    async def complete(
        self,
        rendered: RenderedMergedRequest,
        *,
        owner_run_id: str,
        attempt: PlannerAttemptKind,
        deadline: float,
        work_deadline: float,
    ) -> MergedTransportReply:
        index = len(self.attempts)
        self.attempts.append(attempt)
        self.owners.append(owner_run_id)
        self.rendered.append(rendered)
        self.deadlines.append((deadline, work_deadline))
        self.open_calls += 1
        self.peak_open = max(self.peak_open, self.open_calls)
        self.started.set()
        try:
            step = self.steps[index] if index < len(self.steps) else self.default
            if isinstance(step, Mapping):
                # Answer by the job that owns the call (concurrency isolation tests).
                step = step[owner_run_id]
            if isinstance(step, BaseException):
                raise step
            if step == "stuck":
                # A broken transport that ignores every deadline: only the stage budget ends it.
                await asyncio.sleep(3600)
            try:
                async with asyncio.timeout_at(work_deadline):
                    if step == "hang":
                        await asyncio.sleep(3600)
                    if self.delay:
                        await asyncio.sleep(self.delay)
            except TimeoutError:
                raise PlannerProviderError(PlannerAttemptOutcome.DEADLINE_EXCEEDED) from None
            assert step is not None, "the transport double has no scripted behaviour"
            try:
                content = step(rendered)
            except DoubleOutageError:
                raise PlannerProviderError(PlannerAttemptOutcome.PROVIDER_FAILURE) from None
            return MergedTransportReply(
                content=content,
                sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                model_id=self.model_id or self.descriptor.model_id,
            )
        finally:
            self.open_calls -= 1


def service_for(
    transport: TransportDouble,
    *,
    planning: MergedPlanningLimits = PLANNING,
    escalation: MergedEscalationRoute | None = None,
    **updates: Any,
) -> MergedVlmService:
    return MergedVlmService(
        transport=transport,
        settings=settings(**updates),
        planning=planning,
        escalation=escalation,
        order_check=None,
    )


def step_for(
    text: str = GEN_PROMPT,
    *,
    mode: Any = "generate",
    concepts: Sequence[RetrievedConcept] = (),
    job_id: str = "job-1",
    original: PromptEnvelope | None = None,
    source_image: Any = None,
    target: MergedTarget = TARGET,
    allow_cloud: bool = False,
    escalation_job_id: str | None = None,
    edit_instruction: Any = False,
) -> MergedStep:
    return MergedStep(
        edit_instruction=edit_instruction,
        mode=mode,
        job_id=job_id,
        original=original if original is not None else natural(text),
        enhanced=None,
        source_image=source_image,
        concepts=tuple(concepts),
        target=target,
        allow_cloud=allow_cloud,
        escalation_job_id=escalation_job_id,
    )


def oracle(gold: Mapping[str, str] | None = None, **options: Any) -> MergedVlmDouble:
    return MergedVlmDouble.oracle(dict(gold or {}), **options)


@dataclass
class ConceptSourceDouble:
    """Labelled ``MergedConceptSource``: fixed concepts, caller-supplied binding and rule net."""

    concepts_: Sequence[RetrievedConcept] = ()
    edit_binding: Callable[[RequirementLedger], Mapping[str, tuple[str, ...]]] = lambda _l: {}
    generation_binding: Callable[[GenerationReferenceBundle], Mapping[str, tuple[str, ...]]] = (
        lambda _b: {}
    )
    rule_net: Mapping[str, str] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    async def concepts(
        self, *, original: PromptEnvelope, job_id: str
    ) -> tuple[RetrievedConcept, ...]:
        self.calls.append(job_id)
        return tuple(self.concepts_)

    def edit_inputs(
        self, *, ledger: RequirementLedger, concepts: Sequence[RetrievedConcept]
    ) -> ConceptInputs:
        return ConceptInputs(ConceptBinding(dict(self.edit_binding(ledger))), dict(self.rule_net))

    def generation_inputs(
        self,
        *,
        bundle: GenerationReferenceBundle,
        concepts: Sequence[RetrievedConcept],
        ledger: RequirementLedger,
    ) -> ConceptInputs:
        return ConceptInputs(
            ConceptBinding(dict(self.generation_binding(bundle))), dict(self.rule_net)
        )


SUMMARY = RetrievalSummary(
    status="ok",
    failure=None,
    identity={"snapshot_id": "snap-1"},
    sent=1,
    seconds=0.5,
)


UNBOUND = RetrievalSummary(
    status="failed",
    failure="identity_unbound",
    identity=None,
    sent=0,
    seconds=0.0,
)


@dataclass
class ReportingConceptSourceDouble(ConceptSourceDouble):
    """Labelled source that reports a retrieval summary like the product source does."""

    summary: RetrievalSummary = SUMMARY

    async def concepts(self, *, original: PromptEnvelope, job_id: str) -> RetrievedConcepts:
        self.calls.append(job_id)
        return RetrievedConcepts(tuple(self.concepts_), self.summary)
