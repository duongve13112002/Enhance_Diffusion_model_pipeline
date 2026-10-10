"""Production stages of the generation pipeline (GEN-PIPELINE).

:class:`ProductionGenerationStages` implements the orchestrator's stage contract over the
configured services: the requirement planner, the prompt enhancer, the generator clients,
the knowledge retrieval client, the visual verifier, the identity judge and the DINO
metric client. Every collaborator is injected, so the logic is testable with doubles;
:func:`build_production_stages` composes the real ones from the resolved profile and starts
nothing (clients connect per call, managed servers start on demand).

Rules kept here:

* one job id is the escalation job id of every role (planner, caller-enhanced keywords,
  enhancer, verification), so a job shares one Claude cap and failure window;
* the plain generator client has no embedded enhancer: the pipeline enhances once, here;
* the roster text is code-owned and the composed prompt is measured against the generator
  budget before any reference is sent; an unmeasurable or over-budget roster drops the
  references and caps the job (never a silent send);
* the budget counts with the selected generator's own tokenizer (R-245): the final prompt is
  measured in ``prepare_prompt`` and again before every generator call, an over-limit prompt
  fails the job (``prompt_too_long``) and a missing or changed tokenizer fails it
  (``prompt_tokenizer_setup_required``); nothing is truncated or estimated;
* a DINO client that cannot be built is a recorded ``unavailable`` metric, never ``None``
  (which would read as ``not_configured``).
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from image_correction.auto_reference_audit import JudgeCallable
from image_correction.config import (
    GenerationPipelineSettings,
    RequirementPlannerSettings,
    ResolvedRuntimeSettings,
)
from image_correction.dino_identity_client import DinoIdentityClient, DinoIdentityClientError
from image_correction.generation_acceptance import (
    GenerationAcceptanceResult,
    GenerationCandidate,
    GenerationReferenceItem,
    accept_generation_candidates,
)
from image_correction.generation_jobs import GenerationJobStore, GenerationStoreLimits
from image_correction.generation_pipeline import (
    GeneratedChunk,
    GenerationCorrector,
    GenerationPipelineService,
    GeneratorLimits,
    PlanOutcome,
    PromptOutcome,
    StageContext,
    StageFailureError,
)
from image_correction.generation_planning import (
    GenerationPlanningError,
    is_trusted_generation_ledger,
    plan_generation_prompt,
)
from image_correction.generation_prompt_budget import (
    GeneratorTokenizerBudget,
    PromptBudgetError,
    build_generator_budget,
)
from image_correction.generation_references import (
    GenerationReferenceRecord,
    RosterStyle,
    compile_generation_roster,
    prompt_conflicts_with_roster,
)
from image_correction.generation_registry import (
    GenerationCall,
    GeneratorSettings,
    plan_generation_calls,
)
from image_correction.generation_retrieval import (
    EnhancedKeywordPlan,
    GenerationRetrievalOutcome,
    build_generation_keyword_set,
    original_prompt_envelope,
    plan_caller_enhanced_keywords,
    retrieve_generation_references,
)
from image_correction.image_generation import FluxGenerationSettings, GenerationSettings
from image_correction.image_generation_client import AsyncImageGenerationClient
from image_correction.prompt_enhancement import PromptEnhancer, prompt_budget_refusal
from image_correction.qwen_client import InlineImageAttachment
from image_correction.reference_generation import ReferenceGenerationClient
from image_correction.requirement_ledger import PlannerAttemptOutcome
from image_correction.requirement_planner import (
    PlannerBusyError,
    PlannerProviderError,
    PlannerSourceImageMissingError,
    RequirementPlannerService,
)
from image_correction.visual_verifier import VisualVerifier

# Protocol-bound: the generator families of the enhancer templates and roster styles.
FAMILY_FLUX2 = "flux2"
FAMILY_QWEN_IMAGE = "qwen_image"


class FailedDinoClient(DinoIdentityClient):
    """Records a DINO setup failure as every candidate's ``unavailable`` cause.

    Passing ``None`` instead would record ``not_configured`` and hide the failure, so a
    client that cannot be built (missing key, bad CA bundle) is replaced by this one.
    """

    def __init__(self, code: str) -> None:
        self._code = code

    def __repr__(self) -> str:
        return f"FailedDinoClient(code={self._code})"

    async def embed(self, images: Sequence[Any], *, deadline_monotonic: float | None = None) -> Any:
        raise DinoIdentityClientError(self._code)


@dataclass(slots=True)
class GeneratorClients:
    """The two clients of one generator; ``reference`` is ``None`` without the capability."""

    text: AsyncImageGenerationClient
    reference: ReferenceGenerationClient | None

    async def aclose(self) -> None:
        await self.text.close()
        if self.reference is not None:
            await self.reference.close()


@dataclass(frozen=True, slots=True)
class _Binding:
    generator_id: str
    family: str
    identity: dict[str, str]
    request: GenerationSettings
    reference_limit: int
    reference_max_pixels: int
    roster_style: RosterStyle


def _planner_identity(plan_ledger: Any) -> tuple[str, str]:
    """The provider and model of the planner attempt that produced the ledger."""

    for attempt in reversed(plan_ledger.planner_attempts):
        if attempt.outcome is PlannerAttemptOutcome.SUCCEEDED:
            return str(attempt.provider_id), str(attempt.model_id)
    raise StageFailureError("planner_identity_missing")


class ProductionGenerationStages:
    """The configured services behind the orchestrator's stage contract."""

    def __init__(
        self,
        *,
        settings: GenerationPipelineSettings,
        planner_settings: RequirementPlannerSettings,
        planner: RequirementPlannerService,
        enhancer: PromptEnhancer | None,
        clients: Callable[[str], GeneratorClients],
        retrieval_client_factory: Callable[[], Any],
        verifier: VisualVerifier,
        judge: JudgeCallable | None,
        dino_factory: Callable[[], DinoIdentityClient | None],
        prompt_budgets: Callable[[str], GeneratorTokenizerBudget],
    ) -> None:
        self._settings = settings
        self._planner_settings = planner_settings
        self._planner = planner
        self._enhancer = enhancer
        self._clients_factory = clients
        self._retrieval_client_factory = retrieval_client_factory
        self._verifier = verifier
        self._judge = judge
        self._dino_factory = dino_factory
        self._prompt_budget_factory = prompt_budgets
        self._prompt_budgets: dict[str, GeneratorTokenizerBudget] = {}
        self._prompt_budget_lock = threading.Lock()
        self._clients: dict[str, GeneratorClients] = {}

    # --- facts -----------------------------------------------------------------------

    def _prompt_budget(self, binding: _Binding) -> GeneratorTokenizerBudget:
        """The generator's verified tokenizer budget, built once per process on first use.

        A setup failure is not cached (an installed tokenizer is picked up by the next job)
        and is never replaced by an estimate.
        """

        with self._prompt_budget_lock:
            budget = self._prompt_budgets.get(binding.generator_id)
            if budget is None:
                try:
                    budget = self._prompt_budget_factory(binding.generator_id)
                except PromptBudgetError as error:
                    raise StageFailureError(error.code) from None
                self._prompt_budgets[binding.generator_id] = budget
        if budget.identity != binding.identity or budget.limit != binding.request.max_prompt_tokens:
            raise StageFailureError("generator_token_budget_identity_mismatch")
        return budget

    @staticmethod
    def _require_fit(budget: GeneratorTokenizerBudget, prompt: str) -> int:
        try:
            return budget.check(prompt)
        except PromptBudgetError as error:
            raise StageFailureError(error.code) from None

    def _binding(self, generator_id: str) -> _Binding:
        generator = self._settings.generators[generator_id]
        # Only an ``openai_images`` generator has a client; a Gemini entry is refused at load.
        client = generator.client if isinstance(generator, GeneratorSettings) else None
        if client is None:
            raise StageFailureError("generator_unavailable")
        request = client.request
        family = FAMILY_FLUX2 if isinstance(request, FluxGenerationSettings) else FAMILY_QWEN_IMAGE
        block = client.reference_generation
        enabled = block is not None and block.enabled
        style: RosterStyle = (
            self._settings.roster_style.flux2
            if family == FAMILY_FLUX2
            else self._settings.roster_style.qwen_image
        )
        return _Binding(
            generator_id=generator_id,
            family=family,
            identity=dict(client.identity),
            request=request,
            reference_limit=block.max_reference_images if enabled and block is not None else 0,
            reference_max_pixels=(
                block.max_reference_pixels if enabled and block is not None else request.max_pixels
            ),
            roster_style=style,
        )

    def limits(self, generator_id: str) -> GeneratorLimits:
        binding = self._binding(generator_id)
        return GeneratorLimits(
            identity=binding.identity,
            reference_limit=binding.reference_limit,
            candidate_max_pixels=binding.request.max_pixels,
            reference_max_pixels=binding.reference_max_pixels,
        )

    def plan_calls(self, generator_id: str, n: int, seed: int | None) -> tuple[GenerationCall, ...]:
        return plan_generation_calls(self._binding(generator_id).request, n, seed)

    # --- stages ----------------------------------------------------------------------

    async def plan(self, context: StageContext) -> PlanOutcome:
        submission = context.submission
        try:
            ledger = await plan_generation_prompt(
                self._planner,
                request_id=context.job_id,
                original_prompt=submission.prompt,
                allow_cloud=submission.allow_cloud,
                escalation_job_id=context.job_id,
            )
        except GenerationPlanningError:
            raise StageFailureError("ledger_binding_mismatch") from None
        except PlannerSourceImageMissingError:
            raise StageFailureError("planner_source_image_misconfigured") from None
        except PlannerBusyError:
            raise StageFailureError("planner_busy") from None
        except PlannerProviderError:
            raise StageFailureError("planner_unavailable") from None
        except ValueError:
            raise StageFailureError("planner_request_invalid") from None
        provider_id, model_id = _planner_identity(ledger)
        retrieval = self._settings.retrieval
        keyword_set = None
        if retrieval.mode == "auto" and is_trusted_generation_ledger(ledger):
            enhanced: EnhancedKeywordPlan | None = None
            if (
                retrieval.keyword_source == "original_plus_caller_enhanced"
                and submission.enhanced_prompt is not None
            ):
                enhanced = await plan_caller_enhanced_keywords(
                    self._planner,
                    request_id=context.job_id,
                    caller_enhanced_prompt=submission.enhanced_prompt,
                    allow_cloud=submission.allow_cloud,
                    budget_calls=retrieval.enhanced_keyword_budget_calls,
                    escalation_job_id=context.job_id,
                )
            keyword_set = build_generation_keyword_set(
                ledger,
                original=original_prompt_envelope(context.job_id, submission.prompt),
                planner_settings=self._planner_settings,
                settings=retrieval,
                enhanced=enhanced,
            )
        return PlanOutcome(ledger, keyword_set, provider_id, model_id)

    def retrieve(
        self,
        context: StageContext,
        plan: PlanOutcome,
        *,
        now: datetime,
        horizon: datetime,
        generator_max_reference_images: int,
    ) -> GenerationRetrievalOutcome:
        if plan.keyword_set is None:
            raise StageFailureError("keyword_set_missing")
        return retrieve_generation_references(
            plan.keyword_set,
            settings=self._settings.retrieval,
            client_factory=self._retrieval_client_factory,
            job_id=context.job_id,
            now=now,
            horizon=horizon,
            generator_max_reference_images=generator_max_reference_images,
            # Safety-bound: every registered generator is a self-hosted ``openai_images``
            # endpoint; no registry kind sends a reference to a cloud provider.
            cloud_route=False,
            cancelled=context.cancelled,
        )

    async def prepare_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
    ) -> PromptOutcome:
        """Resolve the candidate prompt (optional enhancement) and the code-owned roster."""

        submission = context.submission
        binding = self._binding(submission.generator_id)
        limit = binding.request.max_prompt_tokens
        # The first build reads and hashes the tokenizer files: keep it off the event loop.
        budget = await asyncio.to_thread(self._prompt_budget, binding)
        caps: list[str] = []
        send = bool(references)
        if send and (
            prompt_conflicts_with_roster(submission.prompt)
            or (
                submission.enhanced_prompt is not None
                and prompt_conflicts_with_roster(submission.enhanced_prompt)
            )
        ):
            send = False
            caps.append("prompt_image_index_conflict")
        roster_text = (
            compile_generation_roster(references, style=binding.roster_style).text if send else ""
        )

        def compose(candidate: str) -> str:
            return f"{candidate}\n{roster_text}" if roster_text else candidate

        enhanced: str | None = None
        lineage: dict[str, Any] = {"mode": "off"}
        saw: tuple[int, ...] = ()
        enhancer = self._enhancer
        if enhancer is not None and enhancer.mode != "off":
            attachments = tuple(
                InlineImageAttachment(
                    label=item.subject,
                    image_id=f"reference-{item.roster_index}",
                    sha256=item.blob_id,
                    media_type=item.media_type,
                    width=item.width,
                    height=item.height,
                    data=images[item.blob_id],
                )
                for item in (references if send else ())
            )
            result = await enhancer.enhance(
                submission.prompt,
                supplied=submission.enhanced_prompt,
                ledger=plan.ledger,
                budget=budget,
                generator_identity=binding.identity,
                generator_limit=limit,
                request_id=f"{context.job_id}-enh",
                references=attachments,
                generator_family=binding.family,
                compose=compose if send else None,
                escalation_job_id=context.job_id,
            )
            enhanced = result.enhanced_prompt
            lineage = dict(result.lineage)
            shown = lineage.get("reference_images")
            if isinstance(shown, list):
                saw = tuple(range(1, len(shown) + 1))
            if send and enhanced is not None and lineage.get("composed_prompt_fits") is not True:
                send = False
                caps.append("roster_over_budget")
        candidate = enhanced if enhanced is not None else submission.prompt
        if send:
            refusal = prompt_budget_refusal(budget, compose(candidate), binding.identity, limit)
            if refusal is not None:
                send = False
                caps.append("roster_over_budget")
                lineage["roster_refusal"] = refusal
        final = compose(candidate) if send else candidate
        # The plain or enhanced candidate is the last text no check covered: measure what the
        # generator receives, and fail the job when it would be truncated or rejected.
        lineage["prompt_budget"] = {
            **budget.evidence(),
            "generator_prompt_tokens": self._require_fit(budget, final),
        }
        return PromptOutcome(
            generator_prompt=final,
            enhanced_prompt=enhanced,
            send_references=send,
            cap_reasons=tuple(caps),
            enhancer_saw=saw,
            lineage=lineage,
        )

    async def generate_call(
        self,
        context: StageContext,
        call: GenerationCall,
        prompt: str,
        references: Sequence[bytes],
    ) -> GeneratedChunk:
        generator_id = context.submission.generator_id
        binding = self._binding(generator_id)
        # The orchestrator's enhancement-timeout fallback sends a prompt no stage measured.
        self._require_fit(await asyncio.to_thread(self._prompt_budget, binding), prompt)
        clients = self._clients.get(generator_id)
        if clients is None:
            clients = self._clients_factory(generator_id)
            self._clients[generator_id] = clients
        fields: dict[str, Any] = {"size": binding.request.size, "n": call.n, "seed": call.seed}
        if references:
            if clients.reference is None:
                raise StageFailureError("reference_generation_unavailable")
            delivery = await clients.reference.generate(prompt, references, **fields)
        else:
            delivery = await clients.text.generate(prompt, **fields)
        images = tuple(delivery["images"])
        first_seed = int(delivery["request"]["seed"])
        return GeneratedChunk(
            images=images,
            seeds=tuple(first_seed + index for index in range(len(images))),
            sha256s=tuple(delivery["image_sha256s"]),
            identity=dict(delivery["identity"]),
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
        acceptance = self._settings.acceptance
        try:
            dino = self._dino_factory()
        except DinoIdentityClientError as error:
            dino = FailedDinoClient(error.code)
        except Exception:
            dino = FailedDinoClient("client_setup_failed")
        return await accept_generation_candidates(
            job_id=context.job_id,
            ledger=plan.ledger,
            original_prompt=context.submission.prompt,
            candidates=candidates,
            references=references,
            cap_reasons=cap_reasons,
            settings=acceptance,
            verifier=self._verifier,
            judge=self._judge,
            dino_client=dino,
            planner_provider_id=plan.planner_provider_id,
            planner_model_id=plan.planner_model_id,
            max_identity_references_per_call=acceptance.max_identity_references_per_call,
            max_identity_extra_calls=acceptance.max_identity_extra_calls,
            allow_cloud=context.submission.allow_cloud,
            deadline_monotonic=context.deadline_monotonic,
        )

    async def release(self, job_id: str) -> None:
        """Drain the enhancer's cancellation cleanup (a managed VLM lease) after a job."""

        if self._enhancer is not None:
            await self._enhancer.close()

    async def aclose(self) -> None:
        for clients in self._clients.values():
            await clients.aclose()
        self._clients.clear()
        if self._enhancer is not None:
            await self._enhancer.close()


def build_production_stages(
    resolved: ResolvedRuntimeSettings, *, requirement_runtime: Any
) -> ProductionGenerationStages:
    """Compose the configured services for the orchestrator without starting anything.

    ``requirement_runtime`` is the correction host's ``RequirementAuditRuntime``: its planner
    and its managed Qwen pool are shared, so one managed VLM serves every stage. Clients
    connect per call; the generator clients are built on first use of their generator.
    """

    from image_correction.auto_reference_audit import qwen_inline_judge
    from image_correction.auto_reference_client import (
        AutoReferenceKnowledgeClient,
        knowledge_bearer_authorization,
    )
    from image_correction.config import (
        outbound_ca_forbidden_secret_root,
        project_service_secret_loader,
    )
    from image_correction.dino_identity_client import dino_identity_client_from_settings
    from image_correction.knowledge_auto_bundles import GENERATION_PRINCIPAL_ID
    from image_correction.outbound_tls import resolve_ca_bundle
    from image_correction.qwen_client import qwen_client_from_settings
    from image_correction.visual_composition import (
        QwenVisualVerifierTransport,
        visual_verifier_settings_from_runtime,
    )

    settings = resolved.settings
    pipeline = settings.generation_pipeline
    planner_settings = settings.requirement_planner
    if pipeline is None or planner_settings is None:
        raise StageFailureError("generation_not_configured")
    managed = requirement_runtime.managed_clients
    enhancer = (
        None
        if settings.vlm is None
        else PromptEnhancer.from_resolved(
            resolved, managed_clients=managed, generation=pipeline.enhancement
        )
    )
    vision = settings.require_vision()
    qwen_settings = visual_verifier_settings_from_runtime(settings)
    if vision.deployment_mode == "managed_local":
        if managed is None:
            raise StageFailureError("managed_pool_missing")
        verification_context = managed.lease_factory("verification")
        audit_context = managed.lease_factory("audit")
    else:

        def verification_context() -> Any:
            return qwen_client_from_settings(resolved, stage="verification")

        def audit_context() -> Any:
            return qwen_client_from_settings(resolved, stage="audit")

    transport = QwenVisualVerifierTransport(
        client_context=verification_context, expected_model_id=qwen_settings.verifier_model_id
    )
    verifier = VisualVerifier(resolved.project_paths.root, qwen_settings, transport)
    retrieval = pipeline.retrieval

    def retrieval_client() -> Any:
        knowledge = retrieval.knowledge
        if knowledge is None:
            raise StageFailureError("retrieval_not_configured")
        secret = project_service_secret_loader(resolved).load(knowledge.api_key_file)
        return AutoReferenceKnowledgeClient(
            knowledge,
            authorization=knowledge_bearer_authorization(secret),
            ca_bundle=resolve_ca_bundle(
                resolved.project_paths,
                knowledge.tls_ca_bundle_file,
                forbidden_secret_root=outbound_ca_forbidden_secret_root(resolved),
            ),
            principal_id=GENERATION_PRINCIPAL_ID,
        )

    def clients(generator_id: str) -> GeneratorClients:
        text = AsyncImageGenerationClient.from_resolved(
            resolved, generator_id=generator_id, with_enhancer=False
        )
        generator = pipeline.generators[generator_id]
        if not isinstance(generator, GeneratorSettings):
            raise StageFailureError("generator_unavailable")
        client = generator.client
        block = None if client is None else client.reference_generation
        reference = (
            ReferenceGenerationClient.from_resolved(resolved, generator_id=generator_id)
            if block is not None and block.enabled
            else None
        )
        return GeneratorClients(text, reference)

    def prompt_budgets(generator_id: str) -> GeneratorTokenizerBudget:
        generator = pipeline.generators[generator_id]
        if not isinstance(generator, GeneratorSettings):
            raise StageFailureError("generator_unavailable")
        return build_generator_budget(resolved.project_paths, generator)

    return ProductionGenerationStages(
        settings=pipeline,
        planner_settings=planner_settings,
        planner=requirement_runtime.planner,
        enhancer=enhancer,
        clients=clients,
        retrieval_client_factory=retrieval_client,
        verifier=verifier,
        judge=qwen_inline_judge(audit_context, stage="audit"),
        dino_factory=lambda: dino_identity_client_from_settings(resolved),
        prompt_budgets=prompt_budgets,
    )


def generation_service_from_runtime(
    resolved: ResolvedRuntimeSettings,
    *,
    requirement_runtime: Any,
    config_sha256: str,
    corrector: GenerationCorrector | None = None,
) -> GenerationPipelineService | None:
    """The configured service, or ``None`` while ``generation_pipeline.enabled`` is false.

    The durable store opens at the validated, project-contained paths; no model, client or
    server starts here (the stages connect per call). The host calls ``start`` and ``aclose``.
    """

    pipeline = resolved.settings.generation_pipeline
    if pipeline is None or not pipeline.enabled:
        return None
    configured = pipeline.store
    store = GenerationJobStore(
        resolved.project_paths.root,
        resolved.component_paths["generation_database"],
        resolved.component_paths["generation_artifact_root"],
        GenerationStoreLimits(
            busy_timeout_ms=configured.busy_timeout_ms,
            idempotency_ttl_seconds=configured.idempotency_ttl_seconds,
            retention_seconds=configured.retention_seconds,
            max_recovery_jobs=configured.max_recovery_jobs,
            interruption_policy=configured.interruption_policy,
        ),
        configured.sqlite_policy,
    )
    return GenerationPipelineService(
        settings=pipeline,
        store=store,
        stages=build_production_stages(resolved, requirement_runtime=requirement_runtime),
        config_sha256=config_sha256,
        corrector=corrector,
    )


__all__ = [
    "FAMILY_FLUX2",
    "FAMILY_QWEN_IMAGE",
    "FailedDinoClient",
    "GeneratorClients",
    "ProductionGenerationStages",
    "build_production_stages",
    "generation_service_from_runtime",
]
