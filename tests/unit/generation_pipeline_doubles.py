"""Labelled doubles for the GEN-PIPELINE tests (no network, model, GPU or credential).

``ScriptedStages`` implements the orchestrator's stage contract with scripted behaviour. It is
NOT live inference: images are tiny synthetic PNGs, the verifier transport and the identity
judge are scripted, and the retrieval service is the JSON double of the GEN-RETRIEVAL tests.
Acceptance runs the real ``accept_generation_candidates`` over those scripted answers, so
verdicts, caps and ranking are produced by the real code. Every call is recorded in
``events`` with a monotonic timestamp so a test can inspect order and overlap.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import yaml

from image_correction.config import GenerationPipelineSettings
from image_correction.generation_acceptance import (
    GenerationAcceptanceResult,
    GenerationCandidate,
    GenerationCountGate,
    GenerationReferenceItem,
    accept_generation_candidates,
)
from image_correction.generation_concept_selection import ConceptSelection
from image_correction.generation_jobs import GenerationJobStore, GenerationStoreLimits
from image_correction.generation_keywords import original_denied_texts
from image_correction.generation_pipeline import (
    GeneratedChunk,
    GenerationPipelineService,
    GenerationSubmission,
    GeneratorLimits,
    PlanOutcome,
    PromptOutcome,
    ResolvedSubmission,
    StageContext,
)
from image_correction.generation_reference_verification import (
    ReferenceVerificationResult,
    ReferenceVerifyCallable,
    verify_generation_references,
)
from image_correction.generation_references import (
    GenerationReferenceBundle,
    GenerationReferenceRecord,
    GenerationRefillCandidate,
    VariantRequest,
)
from image_correction.generation_registry import GenerationCall, plan_generation_calls
from image_correction.generation_retrieval import (
    EnhancedKeywordPlan,
    GenerationRetrievalOutcome,
    build_generation_keyword_set,
    original_prompt_envelope,
    retrieve_generation_references,
)
from image_correction.generation_untrusted_keywords import (
    apply_judgement,
    judge_segments,
    judgement_record,
)
from image_correction.reference_dispatch import observe_generation_dispatch
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.support.model_text import fixture_enhancement_lineage, verify_fixture_enhancement
from tests.support.store_transfer import fixture_store_policy
from tests.unit.auto_reference_doubles import NOW
from tests.unit.generation_acceptance_doubles import (
    LISTED_GATE,
    PROMPT_TAGS,
    ScriptedJudge,
    ScriptedTransport,
    png_bytes,
    real_verifier,
)
from tests.unit.test_generation_retrieval import PLANNER, _tags

ROOT = Path(__file__).resolve().parents[2]
GENERATOR = "flux2-klein"
# Test-owned colors: candidate i gets COLORS[i % len(COLORS)] so every candidate differs.
COLORS = ("red", "green", "blue", "yellow", "purple", "orange")


def pipeline_settings(**updates: Any) -> GenerationPipelineSettings:
    """The dev profile's ``generation_pipeline`` block, switched on with one enabled
    generator; ``updates`` replace whole sections (already validated objects or dicts)."""

    raw = yaml.safe_load((ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8"))
    block = raw["generation_pipeline"]
    block["enabled"] = True
    block["generators"][GENERATOR]["client"]["request"]["mode"] = "qualification"
    base = GenerationPipelineSettings.model_validate(block)
    return base.model_copy(update=updates) if updates else base


def build_store(root: Path, **limits: int | str) -> GenerationJobStore:
    values = {
        "max_resumes_bound": 10,
        "busy_timeout_ms": 5_000,
        "idempotency_ttl_seconds": 86_400,
        "retention_seconds": 3_600,
        "max_recovery_jobs": 100,
        "interruption_policy": "fail",
        "max_resumes_per_job": 2,
    }
    values.update(limits)
    root.mkdir(parents=True, exist_ok=True)
    return GenerationJobStore(
        root,
        root / "jobs.sqlite3",
        root / "artifacts",
        GenerationStoreLimits(**values),
        TEST_SQLITE_POLICY,
    )


class ScriptedStages:
    """Scripted stage implementation. Override behaviour through the public attributes."""

    def __init__(
        self,
        settings: GenerationPipelineSettings,
        *,
        reference_limit: int = 4,
        transport: ScriptedTransport | None = None,
        judge: ScriptedJudge | None = None,
        retrieval_client_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.settings = settings
        self.reference_limit = reference_limit
        # Labelled double: the reference family a real runtime names for a self-hosted
        # generator; None keeps references as they are (hosted generator).
        self.reference_family: str | None = None
        # The real runtime decodes references up to the client ceiling, not the candidate bound.
        self.reference_max_pixels: int | None = None
        self.transport = transport or ScriptedTransport()
        self.judge = judge or ScriptedJudge()
        self.retrieval_client_factory = retrieval_client_factory
        self.events: list[tuple[str, str, float]] = []
        self.released: list[str] = []
        # Labelled double: the jobs a restart resumed (the production hook exempts Claude calls).
        self.resumed: list[str] = []
        self.closed = False
        self.plan_text = PROMPT_TAGS
        self.enhanced_tags: str | None = None
        # Behaviours: a callable run at the start of a stage (to sleep, block or raise).
        self.on_plan: Callable[[StageContext], Any] | None = None
        self.on_prepare: Callable[[StageContext], Any] | None = None
        self.on_fallback: Callable[[StageContext], Any] | None = None
        self.on_generate: Callable[[StageContext, GenerationCall], Any] | None = None
        self.on_accept: Callable[[StageContext], Any] | None = None
        self.on_retrieve: Callable[[StageContext], Any] | None = None
        self.on_verify: Callable[[StageContext], Any] | None = None
        self.reference_verifier: ReferenceVerifyCallable | None = None
        # Labelled scripted VLM of the untrusted-ledger negation judge (decision 531).
        self.negation_judge: ReferenceVerifyCallable | None = None
        self.verify_override: (
            Callable[[GenerationReferenceBundle], ReferenceVerificationResult] | None
        ) = None
        self.prompt_override: PromptOutcome | None = None
        self.chunk_override: Callable[[GenerationCall], GeneratedChunk] | None = None
        self.plan_override: PlanOutcome | None = None
        # The ORIGINAL prompt's denied texts: "ledger" derives them from the plan's ledger like the
        # runtime; a tuple or None (the negative scope is unproven) is scripted.
        self.denied: tuple[str, ...] | str | None = "ledger"
        # Decision 352: why a canvas asset may not go to a cloud correction. Labelled double that
        # fails closed like the production stage (no frozen grant); a test sets None to grant.
        self.canvas_cloud_reason: str | None = "cloud_rights_unproven"
        self.accept_override: Callable[..., GenerationAcceptanceResult] | None = None
        # Composes a labelled escalation double behind the runtime's gate (``may_escalate``).
        self.escalation_factory: Callable[[], Any] | None = None
        # R-256: the acceptance count gate. The default is the profile these doubles stand for,
        # which lists the local verifier and Claude (decision 537) and binds no count route; a
        # test sets None for the closed gate (nobody listed, nothing attests).
        self.count_gate: GenerationCountGate | None = LISTED_GATE
        # Labelled double: the verifier record a real route would give each job.
        self.verifier_records: dict[str, Mapping[str, Any]] = {}
        # Labelled doubles of the R3-ROUTE-A-W2 stage: the picks a route would have made, a
        # behaviour run at its start, and the record a real stage would have left per job.
        self.concept_selection: ConceptSelection | None = None
        self.on_select: Callable[[StageContext], Any] | None = None
        self.concept_records: dict[str, Mapping[str, Any]] = {}
        self.calls: dict[str, list[Any]] = {}

    def _log(self, name: str, context: StageContext | None = None) -> None:
        self.events.append((name, "" if context is None else context.job_id, time.monotonic()))
        self.calls.setdefault(name, []).append(context)

    async def _behave(self, behaviour: Any, *args: Any) -> None:
        if behaviour is None:
            return
        outcome = behaviour(*args)
        if asyncio.iscoroutine(outcome):
            await outcome

    def names(self) -> list[str]:
        return [item[0] for item in self.events]

    # --- GenerationStages ------------------------------------------------------------

    def limits(self, generator_id: str) -> GeneratorLimits:
        client = self.settings.generators[generator_id].client
        assert client is not None
        return GeneratorLimits(
            identity=dict(client.identity),
            reference_limit=self.reference_limit,
            candidate_max_pixels=client.request.max_pixels,
            reference_max_pixels=self.reference_max_pixels or client.request.max_pixels,
            seed_range=(client.request.seed_minimum(), client.request.max_seed),
            reference_family=self.reference_family,
        )

    def plan_calls(self, generator_id: str, n: int, seed: int | None) -> tuple[GenerationCall, ...]:
        client = self.settings.generators[generator_id].client
        assert client is not None
        return plan_generation_calls(client.request, n, seed)

    async def plan(self, context: StageContext) -> PlanOutcome:
        self._log("plan", context)
        await self._behave(self.on_plan, context)
        if self.plan_override is not None:
            return self.plan_override
        envelope, ledger = _tags(self.plan_text)
        text = envelope.raw_content
        assert text == context.submission.prompt
        keyword_set = None
        if self.settings.retrieval.mode == "auto":
            enhanced = None
            if self.enhanced_tags is not None:
                caller, caller_ledger = _tags(self.enhanced_tags, "caller-enhanced")
                enhanced = EnhancedKeywordPlan("caller_enhanced", 1, caller_ledger, caller)
            keyword_set = build_generation_keyword_set(
                ledger,
                original=envelope,
                planner_settings=PLANNER,
                settings=self.settings.retrieval,
                enhanced=enhanced,
            )
        return PlanOutcome(ledger, keyword_set, "qwen", "qwen-planner")

    async def select_concepts(self, context: StageContext, plan: PlanOutcome) -> ConceptSelection:
        self._log("select_concepts", context)
        await self._behave(self.on_select, context)
        return self.concept_selection or ConceptSelection({})

    def concept_selection_record(self, job_id: str) -> Mapping[str, Any] | None:
        return self.concept_records.get(job_id) or self.concept_records.get("*")

    def canvas_cloud_withhold_reason(self, context: Any, record: Any) -> str | None:
        self._log("canvas_cloud_withhold_reason", context)
        return self.canvas_cloud_reason

    def denied_texts(self, context: Any, plan: Any) -> tuple[str, ...] | None:
        if self.denied == "ledger":
            return original_denied_texts(
                plan.ledger,
                original=original_prompt_envelope(context.job_id, context.submission.prompt),
                planner_settings=PLANNER,
            )
        assert not isinstance(self.denied, str)
        return self.denied

    def retrieve(
        self,
        context: StageContext,
        plan: PlanOutcome,
        *,
        now: Any,
        horizon: Any,
        generator_max_reference_images: int,
    ) -> GenerationRetrievalOutcome:
        self._log("retrieve", context)
        if self.on_retrieve is not None:
            self.on_retrieve(context)
        assert plan.keyword_set is not None and self.retrieval_client_factory is not None
        keyword_set = plan.keyword_set
        untrusted_record = None
        if plan.untrusted is not None:
            # Mirrors the runtime: the judge runs inside the retrieval stage on the candidates.
            block = self.settings.retrieval.untrusted_ledger.negation_judge
            judged = judge_segments(
                keyword_set,
                prompt=context.submission.prompt,
                exposed=plan.untrusted.exposed,
                verifier=self.negation_judge,
                owner_run_id=context.job_id,
                timeout_seconds=block.timeout_seconds,
                remaining_seconds=lambda: context.deadline_monotonic - time.monotonic(),
                cancelled=context.cancelled,
            )
            keyword_set = apply_judgement(
                keyword_set,
                judged,
                exposed=plan.untrusted.exposed,
                unknown_policy=block.unknown_policy,
            )
            untrusted_record = judgement_record(
                plan.keyword_set, keyword_set, judged, policy=block.unknown_policy
            )
        variants = None
        chosen = self.settings.variant_selection
        if chosen is not None and chosen.mode == "on":
            # Labelled model fields supplied by the test; no prompt reading in this double.
            variants = VariantRequest(
                prompt=context.submission.prompt,
                readings=getattr(self, "variant_readings", {}),
                tie_rule=chosen.tie_rule,
            )
        outcome = retrieve_generation_references(
            keyword_set,
            settings=self.settings.retrieval,
            client_factory=self.retrieval_client_factory,
            job_id=context.job_id,
            now=NOW,
            horizon=NOW,
            generator_max_reference_images=generator_max_reference_images,
            cloud_route=False,
            cancelled=context.cancelled,
            picks=() if plan.concept_selection is None else plan.concept_selection.route_a_picks(),
            variants=variants,
            transfer_reader_policy=fixture_store_policy(),
        )
        if untrusted_record is not None:
            outcome = replace(outcome, untrusted_record=untrusted_record)
        return outcome

    def verify_references(
        self,
        context: StageContext,
        plan: PlanOutcome,
        bundle: GenerationReferenceBundle,
        images: Mapping[str, bytes],
        reserve: Sequence[GenerationRefillCandidate] = (),
    ) -> ReferenceVerificationResult:
        """The real verification over ``reference_verifier`` (a labelled scripted VLM)."""
        self._log("verify_references", context)
        if self.on_verify is not None:
            self.on_verify(context)
        if self.verify_override is not None:
            return self.verify_override(bundle)
        assert self.reference_verifier is not None, "a test that verifies sets a verifier"
        return verify_generation_references(
            self.reference_verifier,
            bundle=bundle,
            images=images,
            request_text=context.submission.prompt,
            ledger=plan.ledger,
            ledger_trusted=plan.ledger_trusted,
            bound_ledger_sha256=None
            if plan.keyword_set is None
            else plan.keyword_set.ledger_sha256,
            settings=self.settings.retrieval.reference_verification,
            owner_run_id=context.job_id,
            remaining_seconds=lambda: context.deadline_monotonic - time.monotonic(),
            cancelled=context.cancelled,
            reserve=reserve,
        )

    async def prepare_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
    ) -> PromptOutcome:
        self._log("prepare_prompt", context)
        await self._behave(self.on_prepare, context)
        if self.prompt_override is not None:
            prompt = self.prompt_override
            if prompt.enhanced_prompt is not None:
                prompt = replace(
                    prompt,
                    lineage=fixture_enhancement_lineage(
                        prompt.enhanced_prompt,
                        tuple(item.blob_id for item in references),
                        prompt.lineage,
                    ),
                )
            return prompt
        roster = "".join(
            f"\nImage {item.roster_index} shows the {item.subject}." for item in references
        )
        return PromptOutcome(
            generator_prompt=context.submission.prompt + roster,
            enhanced_prompt=None,
            send_references=bool(references),
            cap_reasons=(),
            enhancer_saw=(),
            lineage={"double": True},
        )

    async def validate_prompt_reading(self, context, plan, prompt, references):
        return prompt.enhanced_prompt is None or verify_fixture_enhancement(
            prompt.enhanced_prompt,
            tuple(item.blob_id for item in references),
            prompt.lineage,
            request_sha256=hashlib.sha256(context.submission.prompt.encode()).hexdigest(),
            allow_cloud=context.submission.allow_cloud,
        )

    async def fallback_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
    ) -> PromptOutcome:
        """Test double of the enhancement-off path used after an enhancement overrun."""
        self._log("fallback_prompt", context)
        await self._behave(self.on_fallback, context)
        roster = "".join(
            f"\nImage {item.roster_index} shows the {item.subject}." for item in references
        )
        return PromptOutcome(
            generator_prompt=context.submission.prompt + roster,
            enhanced_prompt=None,
            send_references=bool(references),
            cap_reasons=("enhancement_timeout",),
            enhancer_saw=(),
            lineage={"double": True},
        )

    async def untrusted_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
    ) -> PromptOutcome:
        """Test double of the untrusted-ledger roster path: no enhancer, no enhancement cap."""
        self._log("untrusted_prompt", context)
        await self._behave(self.on_prepare, context)
        roster = "".join(
            f"\nImage {item.roster_index} shows the {item.subject}." for item in references
        )
        return PromptOutcome(
            generator_prompt=context.submission.prompt + roster,
            enhanced_prompt=None,
            send_references=bool(references),
            cap_reasons=(),
            enhancer_saw=(),
            lineage={"double": True, "skipped": "ledger_untrusted"},
        )

    async def generate_call(
        self,
        context: StageContext,
        call: GenerationCall,
        prompt: str,
        references: Sequence[bytes],
    ) -> GeneratedChunk:
        self._log("generate_call", context)
        self.calls.setdefault("generate_args", []).append((call, prompt, tuple(references)))
        await self._behave(self.on_generate, context, call)
        observe_generation_dispatch(tuple(range(len(references))))
        if self.chunk_override is not None:
            return self.chunk_override(call)
        images = tuple(png_bytes(COLORS[(call.seed + i) % len(COLORS)]) for i in range(call.n))
        client = self.settings.generators[context.submission.generator_id].client
        assert client is not None
        return GeneratedChunk(
            images=images,
            seeds=tuple(call.seed + i for i in range(call.n)),
            sha256s=tuple(hashlib.sha256(item).hexdigest() for item in images),
            identity=dict(client.identity),
        )

    async def accept(
        self,
        context: StageContext,
        plan: PlanOutcome,
        *,
        candidates: tuple[GenerationCandidate, ...],
        references: tuple[GenerationReferenceItem, ...],
        cap_reasons: tuple[str, ...],
    ) -> GenerationAcceptanceResult:
        self._log("accept", context)
        self.calls.setdefault("accept_args", []).append(
            {
                "candidates": candidates,
                "references": references,
                "caps": cap_reasons,
                "deadline": context.deadline_monotonic,
                "ledger": plan.ledger,
            }
        )
        await self._behave(self.on_accept, context)
        if self.accept_override is not None:
            return self.accept_override(
                context=context,
                plan=plan,
                candidates=candidates,
                references=references,
                cap_reasons=cap_reasons,
            )
        acceptance = self.settings.acceptance
        return await accept_generation_candidates(
            job_id=context.job_id,
            ledger=plan.ledger,
            original_prompt=context.submission.prompt,
            candidates=candidates,
            references=references,
            cap_reasons=cap_reasons,
            settings=acceptance,
            verifier=real_verifier(self.transport),
            judge=self.judge,
            dino_client=None,
            planner_provider_id=plan.planner_provider_id,
            planner_model_id=plan.planner_model_id,
            max_identity_references_per_call=acceptance.max_identity_references_per_call,
            max_identity_extra_calls=acceptance.max_identity_extra_calls,
            deadline_monotonic=context.deadline_monotonic,
            allow_cloud=context.submission.allow_cloud,
            escalation=(
                self.escalation_factory()
                if self.escalation_factory is not None and context.may_escalate
                else None
            ),
            count_gate=self.count_gate,
        )

    async def resume_job(self, job_id: str) -> None:
        self.resumed.append(job_id)
        self.events.append(("resume", job_id, time.monotonic()))

    def verifier_record(self, job_id: str) -> Mapping[str, Any] | None:
        # A labelled double: tests script the record a real route would have produced ("*"
        # answers every job; a job id answers that job only).
        return self.verifier_records.get(job_id) or self.verifier_records.get("*")

    async def release(self, job_id: str) -> None:
        self.released.append(job_id)
        self.events.append(("release", job_id, time.monotonic()))

    async def aclose(self) -> None:
        self.closed = True


def make_service(
    root: Path,
    stages: ScriptedStages | None = None,
    *,
    settings: GenerationPipelineSettings | None = None,
    store: GenerationJobStore | None = None,
    config_sha256: str = "c" * 64,
    **kwargs: Any,
) -> tuple[GenerationPipelineService, ScriptedStages, GenerationJobStore]:
    chosen = settings or pipeline_settings()
    scripted = stages or ScriptedStages(chosen)
    job_store = store or build_store(root)
    service = GenerationPipelineService(
        settings=chosen,
        store=job_store,
        stages=scripted,
        config_sha256=config_sha256,
        **kwargs,
    )
    return service, scripted, job_store


_DEV_DEFAULT = object()


@functools.cache
def _dev_default_geometry(generator_id: str) -> tuple[str | None, str | None]:
    generator = pipeline_settings().generators.get(generator_id)
    geometry = getattr(generator, "output_geometry", None)
    if geometry is None:
        return None, None
    return geometry.default_aspect_ratio, geometry.default_size()


def resolved_submission(
    prompt: str,
    enhanced_prompt: str | None,
    n: int,
    generator_id: str,
    seed: int | None,
    allow_cloud: bool,
    *,
    aspect_ratio: str | object | None = _DEV_DEFAULT,
    size: str | object | None = _DEV_DEFAULT,
) -> ResolvedSubmission:
    """A resolved request for a stage test that builds its own :class:`StageContext` (the
    caller's submission named the same values and no geometry, so a geometry not given is
    what admission resolves: the dev profile's ``output_geometry`` default of a local
    generator, else none)."""

    default = _dev_default_geometry(generator_id)
    if aspect_ratio is _DEV_DEFAULT:
        aspect_ratio = default[0]
    if size is _DEV_DEFAULT:
        size = default[1]
    assert aspect_ratio is None or isinstance(aspect_ratio, str)
    assert size is None or isinstance(size, str)
    return ResolvedSubmission(
        prompt=prompt,
        enhanced_prompt=enhanced_prompt,
        n=n,
        generator_id=generator_id,
        seed=seed,
        allow_cloud=allow_cloud,
        aspect_ratio=aspect_ratio,
        size=size,
        text_check=None,
        input_image=None,
        user_references=None,
        expected_text=None,
        n_bound=n,
        requested=GenerationSubmission(
            prompt=prompt,
            enhanced_prompt=enhanced_prompt,
            n=n,
            generator_id=generator_id,
            seed=seed,
            allow_cloud=allow_cloud,
        ),
    )
