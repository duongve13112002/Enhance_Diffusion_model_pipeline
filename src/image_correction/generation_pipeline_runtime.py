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
* a hosted Gemini generator (decision 253) is cloud work: its calls take no local GPU slot (the
  generator bounds its own concurrency); it receives no matched reference unless
  ``cloud_references: rights_checked`` and the frozen rights of every sent reference allow it
  (otherwise the job is text-only and capped ``cloud_references_forbidden``); its prompt is
  gated by a character ceiling; a failed call keeps its precise cause and never falls back;
* a DINO client that cannot be built is a recorded ``unavailable`` metric, never ``None``
  (which would read as ``not_configured``).
"""

from __future__ import annotations

import asyncio
import hashlib
import threading
import time
import unicodedata
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any, Final, Literal

from pydantic import ValidationError

from image_correction.audit_service import audit_image_admission_refusal
from image_correction.auto_reference_audit import JudgeCallable
from image_correction.auto_reference_client import AutoReferenceClientError, parse_stored_bundle
from image_correction.auto_reference_negation_judge import (
    NegationJudgeCallable,
    NegationJudgeReply,
    run_negation_judgement,
)
from image_correction.call_limits import admits
from image_correction.candidate_text import BoundOcrReader, candidate_text_from_settings
from image_correction.claude_call_ledger import (
    ClaudeCallLedger,
    StoreTransferWindowError,
    store_transfer_window_check,
)
from image_correction.claude_settings import CLAUDE_MODEL_MEMORY_ROLE
from image_correction.concept_pool_client import KnowledgeConceptPoolClient
from image_correction.config import (
    _REFERENCE_DECODE_PIXELS_LIMIT,
    GenerationCountProjectionSettings,
    GenerationPipelineSettings,
    GenerationReferenceSendSettings,
    RequirementPlannerSettings,
    ResolvedRuntimeSettings,
)
from image_correction.contracts import CorrectionPolicy
from image_correction.correction_pipeline import SourceGeometryBounds
from image_correction.count_reader import COUNT_READER_REVISION, CountReader, count_targets
from image_correction.count_reader_failure_capture import (
    CountReaderFailureCapture,
    FailedCountReaderReply,
)
from image_correction.dino_identity_client import DinoIdentityClient, DinoIdentityClientError
from image_correction.editor_contracts import ImagePayload, ImageRole
from image_correction.gemini_generator import (
    GeminiGenerator,
    GeminiGeneratorError,
    GeminiProgress,
    GeminiReference,
    gemini_generator_identity,
)
from image_correction.generation_acceptance import (
    GenerationAcceptanceResult,
    GenerationCandidate,
    GenerationCountGate,
    GenerationReferenceItem,
    accept_generation_candidates,
    build_generation_verification_request,
    candidate_request_id,
    comparison_role,
    comparison_targets,
)
from image_correction.generation_concept_selection import (
    ConceptSelection,
    ConceptSelectionJobRecord,
    ConceptSelectionStage,
    PromptSources,
    mark_unbound,
    record_binding,
)
from image_correction.generation_identity_judge import IdentityJudgeRoute, local_identity_call
from image_correction.generation_jobs import GenerationJobStore, GenerationStoreLimits
from image_correction.generation_keyword_gate import (
    KeywordGate,
    generation_subject_is_safe,
    keyword_refusal,
)
from image_correction.generation_keywords import original_denied_texts
from image_correction.generation_media_authority import (
    CLOUD_MEDIA_NOT_AUTHORIZED,
    external_media_permitted,
)
from image_correction.generation_pipeline import (
    CAP_ENHANCEMENT_TIMEOUT,
    CAP_ENHANCEMENT_UNAVAILABLE,
    DISPATCH_CAUSE_PAYLOAD_VALIDATION,
    DISPATCH_CAUSE_PLANNER_FAILED,
    DISPATCH_PROOF_LOCAL_DIGEST,
    DISPATCH_PROOF_NONE,
    DISPATCH_ROUTE_STANDALONE_LOCAL,
    LOCAL_PLANNER_PAYLOAD_REJECTED,
    PLANNER_UNAVAILABLE,
    GeneratedChunk,
    GenerationCorrector,
    GenerationPipelineService,
    GeneratorCallError,
    GeneratorLimits,
    OriginalPromptAdmittedError,
    PlanlessEditOptions,
    PlannerPayloadRejectedError,
    PlanOutcome,
    PromptOutcome,
    ResolvedSubmission,
    StageContext,
    StageFailureError,
    StageReviewError,
    plan_ledger_is_trusted,
)
from image_correction.generation_planning import (
    PLANNER_IDENTITY_MISSING,
    GenerationPlanningError,
    authenticated_payload_rejection,
    edit_reply_unusable,
    fresh_call_stop,
    is_trusted_generation_ledger,
    local_payload_rejection,
    local_planner_overrun_admissible,
    local_planner_unavailable,
    plan_generation_prompt,
    planner_evidence,
)
from image_correction.generation_prompt_budget import (
    GeminiCharacterBudget,
    GeneratorTokenizerBudget,
    OpenAIImageCharacterBudget,
    PromptBudgetError,
    build_generator_budget,
    gemini_prompt_limit,
)
from image_correction.generation_prompt_composition import (
    ROSTER_LINEAGE_KEY,
    compose_prompt,
    roster_basis,
)
from image_correction.generation_reference_second_look import SecondLookBudget, SecondLookStage
from image_correction.generation_reference_verification import (
    ReferenceVerificationResult,
    ReferenceVerifierError,
    ReferenceVerifyCallable,
    VerifierReply,
    qwen_reference_verifier,
    verify_generation_references,
)
from image_correction.generation_references import (
    GenerationExcludedRecord,
    GenerationKeyword,
    GenerationReferenceBundle,
    GenerationReferenceRecord,
    GenerationRefillCandidate,
    RosterStyle,
    VariantRequest,
    compile_generation_roster,
    compile_reference_descriptions,
    prompt_conflicts_with_roster,
)
from image_correction.generation_registry import (
    GeminiGeneratorSettings,
    GenerationCall,
    GeneratorSettings,
    OpenAIImageGeneratorSettings,
    plan_generation_calls,
)
from image_correction.generation_request_images import (
    EditSourceEnvelope,
    is_user_reference,
    user_reference_subject,
)
from image_correction.generation_retrieval import (
    EnhancedKeywordPlan,
    GenerationKeywordSet,
    GenerationRetrievalOutcome,
    bind_catalogue_allocations,
    build_generation_keyword_set,
    keyword_decisions,
    keyword_gate,
    original_prompt_envelope,
    plan_caller_enhanced_keywords,
    retrieve_generation_references,
)
from image_correction.generation_untrusted_keywords import (
    JUDGE_UNAVAILABLE,
    TRUSTED_JUDGE_MODE,
    JudgeOutcome,
    UntrustedRetrievalPlan,
    apply_judgement,
    build_untrusted_plan,
    judge_segments,
    judgement_record,
    planner_entity_quotes,
)
from image_correction.generation_verifier_route import (
    GeminiGenerationVerifierSource,
    GenerationVerifier,
    GenerationVerifierSession,
    GenerationVerifierSource,
    LocalGenerationVerifierSource,
    NamedClaudeGenerationVerifierSource,
    OpenAIGenerationVerifierSource,
    RefusedGenerationVerifier,
    VerifierJobRecord,
    claude_arm_verifier_source_from_settings,
)
from image_correction.image_generation import (
    FluxGenerationSettings,
    GenerationError,
    GenerationSettings,
)
from image_correction.image_generation_client import AsyncImageGenerationClient
from image_correction.image_headers import read_encoded_image_header
from image_correction.image_references import (
    ImageReading,
    image_reading_evidence,
    run_image_reader,
)
from image_correction.images_edit_endpoint import build_image_payload
from image_correction.knowledge_auto_bundles import AutoBundleRights, cloud_rights_withhold_reason
from image_correction.merged_vlm_generation import MergedGenerationPlan, MergedGenerationStep
from image_correction.merged_vlm_service import STAGE_DEADLINE, MergedTarget
from image_correction.mixed_span_repair import (
    ADMISSION_MIXED_SPAN_UNREPAIRED,
    SPLIT_BUDGET_EXHAUSTED,
    SPLIT_CANCELLED,
    SPLIT_DEPENDANTS,
    SPLIT_IDENTITY_MISMATCH,
    SPLIT_NO_KEYWORD,
    SPLIT_NOT_AFFIRMED,
    SPLIT_PARENT_UNBOUND,
    SPLIT_PROVIDER_FAILURE,
    SPLIT_READER_CAP,
    SPLIT_READER_FAILED,
    SPLIT_REJUDGE_FAILED,
    SPLIT_ROUTE_UNSUPPORTED,
    SPLIT_TEMPLATE_ID,
    SPLIT_TEMPLATE_SHA256,
    SPLIT_TIMEOUT,
    AsyncSpanSplitter,
    BoundSplitItem,
    MergedTransportSplitter,
    PlannerProviderSplitter,
    SplitLimits,
    SplitRepairError,
    bind_split_reply,
    identity_matches,
    ledger_planner_identity,
    merge_admission,
    negated_spans,
    render_split_request,
    reply_is_bound,
    split_queries,
)
from image_correction.mixed_span_repair import (
    MAX_SPLIT_KEY_CHARACTERS as _MAX_SPLIT_ID_CHARACTERS,
)
from image_correction.model_memory_pass import Item as ModelMemoryItem
from image_correction.model_memory_stage import (
    CandidateImage as ModelMemoryCandidate,
)
from image_correction.model_memory_stage import (
    ConfirmerHandle,
    ModelMemoryStage,
    OpenAIModelMemoryVerifier,
    StageLimits,
)
from image_correction.ocr_client import text_readers_from_settings
from image_correction.openai_image_settings import OpenAIImageSettings, ReferenceGrantRight
from image_correction.openai_vlm_ledger import LedgerError
from image_correction.planning_dispatch import PLANNER_STOP_UNUSABLE_REPLY
from image_correction.prompt_enhancement import (
    ENHANCEMENT_OVERRUN_REASONS,
    ENHANCEMENT_SKIPPED_REASONS,
    ENHANCEMENT_TIMING_SINK,
    ORIGINAL_WITH_REFERENCES,
    EnhancementResult,
    PromptEnhancer,
    prompt_budget_refusal,
)
from image_correction.qwen_client import InlineImageAttachment
from image_correction.reader_judges import (
    ReaderIdentity,
    bound_reader_request_policy,
    reader_as_verifier,
)
from image_correction.reference_generation import ReferenceGenerationClient
from image_correction.references import StoreReaderPolicy
from image_correction.requirement_ledger import (
    PlannerEvidenceIncompleteError,
    RequirementLedger,
)
from image_correction.requirement_planner import (
    PLANNER_SAFETY_BLOCKED,
    PlannerBusyError,
    PlannerProviderError,
    PlannerSourceImageMissingError,
    RequirementPlannerService,
    configured_local_reply_artifact,
)
from image_correction.resources import run_non_abandonable_thread
from image_correction.route_a_evidence import RouteAPick
from image_correction.user_supplied_references import USER_REFERENCES_CLOUD_NOT_ALLOWED
from image_correction.verifier_attestation import configured_verifier_rule, verifier_may_attest
from image_correction.visual_verifier import (
    GenerationVerificationReport,
    GenerationVerificationRequest,
    VerificationReference,
    VisualVerifier,
    VisualVerifierError,
    generation_prompt_sha256,
)
from image_correction.vlm_backends import VlmBackendDefinition, backend_image_refusal, bound_backend
from image_correction.vlm_provider_ids import (
    PROVIDER_CLAUDE,
    PROVIDER_GEMINI,
    PROVIDER_LOCAL,
    PROVIDER_OPENAI,
)
from image_correction.wait_limits import bounded_offset, bounded_wait

if TYPE_CHECKING:
    from image_correction.csv_glossary import CompiledGlossary
    from image_correction.openai_image_generator import (
        OpenAIImageGenerator,
        ReferenceGenerationRequest,
    )
    from image_correction.route_a_provider import SelectionProvider

# The OpenAI image modules need the OpenAI transport packages, which a local, Gemini or Claude
# composition may lack: every use below imports them inside its OpenAI-only branch.

# Protocol-bound: the generator families of the enhancer templates and roster styles.
FAMILY_FLUX2 = "flux2"
FAMILY_QWEN_IMAGE = "qwen_image"
FAMILY_GEMINI = "gemini"
FAMILY_OPENAI_IMAGE = "openai_image"
# Protocol-bound: the cap reason of a job whose matched references were not sent to the cloud.
CAP_CLOUD_REFERENCES_FORBIDDEN = "cloud_references_forbidden"
# Protocol-bound: the enhancement modes in which the merged call's prompt replaces the enhancer's
# own rewrite (a caller-supplied prompt, or the modes without a VLM rewrite, keep their path).
_MERGED_REWRITE_MODES = frozenset({"vlm", "caller_or_vlm"})
# Protocol-bound lineage reasons of a merged rewrite that produced no candidate.
MERGED_STATE_NOT_RESTORED = "merged_state_not_restored"

PromptBudget = GeneratorTokenizerBudget | GeminiCharacterBudget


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
    # ``None`` for a hosted generator (it has no self-hosted request settings).
    request: GenerationSettings | None
    prompt_limit: int
    candidate_max_pixels: int
    reference_limit: int
    reference_max_pixels: int
    roster_style: RosterStyle
    gemini: GeminiGeneratorSettings | None = None
    openai: OpenAIImageSettings | None = None

    @property
    def hosted(self) -> bool:
        return self.gemini is not None or self.openai is not None


# The only attempt outcomes that return a ledger (``requirement_planner._attempt``).


# Protocol-bound: why a merged job's model-written prompt was withdrawn (C11 e3, Q4).
REWRITE_WITHDRAWN_MIXED_SPAN: Final = "mixed_span_disputed"
# Protocol-bound: the suffix of a split keyword's knowledge requirement id (``<parent>.split<n>``).
_SPLIT_ID_SUFFIX: Final = ".split"


async def _split_once(
    splitter: AsyncSpanSplitter,
    prompt: str,
    span: tuple[int, int],
    *,
    owner_run_id: str,
    timeout_seconds: float,
    replies: list[str],
    limits: SplitLimits,
) -> tuple[str | None, tuple[BoundSplitItem, ...]]:
    """One split call bounded by ``timeout_seconds``; a closed code or the bound items.

    Cancellation of the job propagates (nothing was changed yet); every other failure is one
    closed ``split_*`` code and the parent stays excluded.
    """

    try:
        request = render_split_request(prompt, span, limits)
    except SplitRepairError as error:
        return error.code, ()
    if timeout_seconds <= 0:
        return SPLIT_TIMEOUT, ()
    try:
        reply = await asyncio.wait_for(
            splitter.split(request, owner_run_id=owner_run_id, timeout_seconds=timeout_seconds),
            timeout=timeout_seconds,
        )
    except TimeoutError:
        return SPLIT_TIMEOUT, ()
    except asyncio.CancelledError:
        raise
    except Exception:
        return SPLIT_PROVIDER_FAILURE, ()
    if reply_is_bound(reply):
        replies.append(reply.sha256)
        if not identity_matches(splitter.identity, reply):
            return SPLIT_IDENTITY_MISMATCH, ()
    try:
        items = bind_split_reply(
            reply, prompt=prompt, span=span, request_sha256=request.request_sha256, limits=limits
        )
    except SplitRepairError as error:
        return error.code, ()
    return None, items


def _split_keywords(
    parent: GenerationKeyword,
    items: tuple[BoundSplitItem, ...],
    prompt: str,
    gate: KeywordGate,
    limits: SplitLimits,
) -> list[GenerationKeyword]:
    """One keyword per affirmative ENTITY item, owned by the parent's ledger requirement."""

    keywords: list[GenerationKeyword] = []
    for number, query in enumerate(split_queries(items, prompt, limits), start=1):
        requirement_id = f"{parent.requirement_id}{_SPLIT_ID_SUFFIX}{number}"
        raw = prompt[query.start : query.end]
        refusal = keyword_refusal((raw,), query.query, gate)
        subject = unicodedata.normalize("NFC", " ".join(raw.split()))
        keywords.append(
            GenerationKeyword(
                keyword_id=f"{parent.keyword_id}s{number}",
                requirement_id=requirement_id,
                ledger_requirement_id=parent.ledger_requirement_id,
                source="original",
                query=query.query,
                status=(
                    "request"
                    if query.supported
                    and refusal is None
                    and len(requirement_id) <= _MAX_SPLIT_ID_CHARACTERS
                    else "query_unsupported"
                ),
                subject=subject if generation_subject_is_safe(subject) else None,
                stated_attributes=query.stated_attributes,
                source_span=(query.start, query.end),
                source_span_text=raw,
            )
        )
    return keywords


def _sub_span(
    owner: GenerationKeyword, start: int, end: int, polarity: str, verdict: str | None
) -> dict[str, Any]:
    """Payload-free evidence of one split sub-span: offsets, polarity and reader verdict."""

    return {
        "requirement_id": owner.ledger_requirement_id,
        "start": start,
        "end": end,
        "polarity": polarity,
        "verdict": verdict,
    }


def _planner_identity(plan_ledger: Any, *, source_not_shown: bool = False) -> tuple[str, str]:
    """The provider and model of the planner attempt that produced the ledger.

    The planner stamps every provider-authored requirement with the ``provider_id`` of the
    attempt whose reply built it, so that id names the producer. It is not the last attempt:
    an escalated Claude attempt that fails keeps the local ledger, and a window-routed Claude
    attempt may precede the local ones. A reply that parsed but was not trusted
    (``INCOMPLETE_COVERAGE``) still yields a ledger, which the orchestrator caps
    ``ledger_untrusted`` (docs/note/N078-generation-pipeline-design.md, stage 1 and failure
    table). A ledger with no provider-authored requirement accepts only a single candidate
    identity. No ledger-bearing attempt, several producers or several candidate identities
    fail closed with the redacted planner evidence.
    """

    identity = ledger_planner_identity(plan_ledger)
    if identity is None:
        raise StageFailureError(
            PLANNER_IDENTITY_MISSING,
            _planner_record(plan_ledger, source_not_shown=source_not_shown),
        )
    return identity


def _planner_record(ledger: RequirementLedger, *, source_not_shown: bool = False) -> dict[str, Any]:
    """The job-record evidence of a planner ledger; an attempt without evidence fails the stage.

    ``source_not_shown``: the profile shows SOURCE but this job had none, so the record says
    the plan was made from text. Every other record is as the profile states and stays silent.
    """

    try:
        record = planner_evidence(ledger)
    except PlannerEvidenceIncompleteError:
        raise StageFailureError("planner_evidence_incomplete") from None
    if source_not_shown:
        record["source_image_shown"] = False
    return record


def _unconfigured_reference_verifier(**_: Any) -> VerifierReply:
    raise ReferenceVerifierError("verifier_not_configured")


def _refuse_openai_second_look_job_binding(**_: Any) -> str:
    # Protocol-bound second-look refusal for an unproven generation origin.
    return "openai_second_look_job_binding"


def _edit_comparisons(
    context: StageContext,
    ledger: RequirementLedger,
    candidates: tuple[GenerationCandidate, ...],
    max_image_pixels: int | None,
    *,
    verifier_provider_id: str | None = None,
) -> tuple[VerificationReference, ...]:
    """Bind the adopted source and its declared illustrations, never retrieved identities."""
    submission = context.submission
    declared = submission.user_references
    if submission.input_image is None or not declared or not is_trusted_generation_ledger(ledger):
        return ()
    if ledger.enhanced_prompt_id is not None:
        return ()
    source = context.planning_source
    samples = context.user_references
    if (
        ledger.edit_job is None
        or ledger.original_prompt_sha256 != hashlib.sha256(submission.prompt.encode()).hexdigest()
        or source is None
        or len(candidates) != 1
        or candidates[0].image.descriptor.sha256 != source.sha256
        or submission.requested.user_references != declared
        or len(declared) != len(samples)
        or len({item.sha256 for item in declared}) != len(declared)
    ):
        raise StageFailureError("edit_comparison_binding_mismatch")
    # The ambient cloud grant may be for the planner alone. Only the selected
    # verifier determines the destination. Unscoped custom clients stay conservative.
    rule = configured_verifier_rule(verifier_provider_id)
    if verifier_provider_id is not None and rule is None:
        return ()
    remote = submission.allow_cloud if rule is None else rule.cloud
    if remote and (
        not submission.allow_cloud
        or submission.requested.allow_cloud is not True
        or not all(item.allow_cloud_comparison is True for item in declared)
    ):
        return ()

    targets = comparison_targets(ledger)
    if not targets:
        return ()
    if type(max_image_pixels) is not int or max_image_pixels < 1:
        raise StageFailureError("edit_comparison_binding_mismatch")
    result = []
    for item, sample in zip(declared, samples, strict=True):
        if (
            sample.required is not True
            or sample.sha256 != item.sha256
            or sample.sha256 in {submission.input_image.sha256, source.sha256}
            or sample.media_type != item.media_type
            or sample.subject != user_reference_subject(item.label)[0]
        ):
            raise StageFailureError("edit_comparison_binding_mismatch")
        try:
            image = build_image_payload(
                sample.data,
                media=sample.media_type,
                image_id=sample.image_id,
                role=ImageRole.REFERENCE,
                max_image_pixels=max_image_pixels,
            )
        except ValueError:
            raise StageFailureError("edit_comparison_image_invalid") from None
        if image.descriptor.sha256 != item.sha256:
            raise StageFailureError("edit_comparison_binding_mismatch")
        result.append(
            VerificationReference(
                reference_id=sample.reference_id,
                image=image,
                role_description=comparison_role(sample.subject),
                requirement_ids=targets,
            )
        )
    return tuple(result)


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
        verifier: GenerationVerifier,
        judge: JudgeCallable | None,
        dino_factory: Callable[[], DinoIdentityClient | None],
        prompt_budgets: Callable[[str], PromptBudget],
        gemini: Callable[[str], GeminiGenerator] | None = None,
        openai_image: OpenAIImageSettings | None = None,
        openai: Callable[[], OpenAIImageGenerator] | None = None,
        openai_reference_qualified: bool = False,
        resume_job: Callable[[str], Awaitable[None]] | None = None,
        reference_verifier: ReferenceVerifyCallable | None = None,
        reference_backend: VlmBackendDefinition | None = None,
        reference_admission: Callable[..., str | None] | None = None,
        count_gate: GenerationCountGate | None = None,
        count_projection: GenerationCountProjectionSettings | None = None,
        count_projection_source: GenerationVerifierSource | None = None,
        count_projection_timeout: float | None = None,
        count_projection_media: Callable[[ImagePayload], bool] | None = None,
        merged: MergedGenerationStep | None = None,
        merged_edit_target: MergedTarget | None = None,
        verifier_source: GenerationVerifierSource | None = None,
        verifier_provider_id: str | None = None,
        concept_stage: ConceptSelectionStage | None = None,
        model_memory: ModelMemoryStage | None = None,
        second_reader: NegationJudgeCallable | None = None,
        second_reader_identity: Mapping[str, Any] | None = None,
        image_reader: NegationJudgeCallable | None = None,
        image_reader_identity: Mapping[str, Any] | None = None,
        transfer_reader_policy: StoreReaderPolicy | None = None,
        transfer_window_check: Callable[[], None] | None = None,
        identity_route: IdentityJudgeRoute | None = None,
        count_reader_capture: CountReaderFailureCapture | None = None,
        glossary: CompiledGlossary | None = None,
        leak_readers: Callable[[], Sequence[BoundOcrReader]] | None = None,
        cloud_authorized: bool = False,
        verifier_close: Callable[[], None] | None = None,
    ) -> None:
        self._settings = settings
        self._glossary = glossary
        self._leak_readers = leak_readers
        self._cloud_authorized = cloud_authorized
        # Decision 950: the configured identity judge route; when present it replaces ``judge``
        # and is bound to each job (admission, per-job call cap, per-call timeout, provenance).
        self._identity_route = identity_route
        self._count_reader_capture = count_reader_capture
        self._transfer_reader_policy = transfer_reader_policy
        self._transfer_window_check = transfer_window_check
        # Reader 2 of a model-stated image number (``language_fields.image_reader``, decision 589);
        # None unless its mode is ``judge``. A ``judge`` profile without it sends a request with
        # attached images to review. The identity (``reader_identity_record``) goes into the
        # evidence of every reading.
        self._image_reader = image_reader
        self._image_reader_identity = image_reader_identity
        # The profile's ``language_fields.reviewed_second_reader`` judge (provider by its role, the
        # reader factory); None unless the reader mode is ``judge``.
        self._second_reader = second_reader
        self._second_reader_identity = second_reader_identity
        # T-E2f: the optional model-memory confirmers (None unless the profile has the pass on).
        self._model_memory = model_memory
        # R3-ROUTE-A-W2: the experimental concept pick (None unless the profile carries
        # ``retrieval.concept_selection``) and each job's own record of it (memory only).
        self._concept_stage = concept_stage
        self._concept_records: dict[str, ConceptSelectionJobRecord] = {}
        # R3-MERGED-VLM: the merged call replaces the planner call and the enhancer rewrite.
        self._merged = merged
        self._merged_edit_target = merged_edit_target
        # R-256: the configured count route; absent fails closed (no COUNT row attests).
        self._count_gate = count_gate
        self._count_projection = count_projection
        self._count_projection_source = count_projection_source
        self._count_projection_timeout = count_projection_timeout
        self._count_projection_media = count_projection_media
        self._count_projection_resumed: set[str] = set()
        self._resume_job = resume_job
        # R3-REF-VERIFY: without a configured verifier every check fails closed (the job is
        # text-only and capped), never skipped.
        self._reference_verifier = reference_verifier or _unconfigured_reference_verifier
        self._reference_backend = reference_backend
        # The verifier provider's answer for a job it may not serve at all (the Claude verifier
        # refuses a job that forbids cloud use or is not in the arm manifest); None: no rule.
        self._reference_admission = reference_admission
        self._planner_settings = planner_settings
        self._planner = planner
        self._enhancer = enhancer
        self._clients_factory = clients
        self._retrieval_client_factory = retrieval_client_factory
        self._verifier = verifier
        self._verifier_close = verifier_close
        # R3-GEN-VERIFIER-SELECT: the route that serves each job's verification and what it
        # recorded (memory only, dropped in ``release``). Without a source the single ``verifier``
        # serves every job and no verifier record exists.
        self._verifier_source = verifier_source
        if isinstance(verifier, VisualVerifier):
            self._verifier_provider_id = (
                verifier.provider_id
                if verifier_provider_id in (None, verifier.provider_id)
                else None
            )
        else:
            self._verifier_provider_id = verifier_provider_id
        self._verifier_records: dict[str, VerifierJobRecord] = {}
        # Decision 945: the second look's per-job budget (calls and timer) outlives every accept
        # pass of the job, count_reseed rounds included; dropped in ``release``.
        self._second_look_budgets: dict[str, SecondLookBudget] = {}
        self._judge = judge
        self._dino_factory = dino_factory
        self._prompt_budget_factory = prompt_budgets
        self._prompt_budgets: dict[str, PromptBudget] = {}
        self._prompt_budget_lock = threading.Lock()
        self._clients: dict[str, GeneratorClients] = {}
        # Hosted generators: one instance per generator id, so its concurrency limit and its
        # ledger are shared by every job.
        self._gemini_factory = gemini
        self._gemini_generators: dict[str, GeminiGenerator] = {}
        self._gemini_lock = asyncio.Lock()
        self._openai_image = openai_image
        self._openai_reference_qualified = openai_reference_qualified
        self._openai_factory = openai
        self._openai_generator: OpenAIImageGenerator | None = None
        self._openai_lock = asyncio.Lock()
        # Per-job cloud material (memory only, dropped in ``release``): the frozen rights of the
        # retrieved records and the references staged for the one generator call.
        self._job_lock = threading.Lock()
        # Decision 1050 A3 (review F1): the jobs whose standalone planner call a cancellation
        # interrupted while it was in flight (memory only, consumed by the overrun check and
        # dropped in ``release``). Tracked only while the A3 switch is on.
        self._planner_calls_in_flight: set[str] = set()
        self._rights: dict[str, Mapping[str, AutoBundleRights]] = {}
        self._cloud_references: dict[str, tuple[GeminiReference, ...]] = {}
        self._openai_references: dict[str, tuple[str, tuple[GenerationReferenceRecord, ...]]] = {}
        self._openai_store_bindings: dict[str, frozenset[tuple[str, str, str, str]]] = {}
        # The local enhancement attempt's timing, kept when the stage deadline cancels it.
        self._enhancement_timing: dict[str, dict[str, Any]] = {}

    @property
    def leak_readers(self) -> Callable[[], Sequence[BoundOcrReader]] | None:
        return self._leak_readers

    @property
    def cloud_authorized(self) -> bool:
        return self._cloud_authorized

    # --- facts -----------------------------------------------------------------------

    def _prompt_budget(self, binding: _Binding) -> PromptBudget:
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
        if budget.identity != binding.identity or budget.limit != binding.prompt_limit:
            raise StageFailureError("generator_token_budget_identity_mismatch")
        return budget

    @staticmethod
    def _require_fit(budget: PromptBudget, prompt: str) -> int:
        try:
            return budget.check(prompt)
        except PromptBudgetError as error:
            raise StageFailureError(error.code) from None

    def _binding(self, generator_id: str) -> _Binding:
        generator = self._settings.generators[generator_id]
        if isinstance(generator, OpenAIImageGeneratorSettings):
            service = self._openai_image
            if service is None:
                raise StageFailureError("generator_unavailable")
            from image_correction.openai_image_generator import openai_image_identity

            return _Binding(
                generator_id=generator_id,
                family=generator.enhancer_family,
                identity=openai_image_identity(service),
                request=None,
                prompt_limit=service.max_prompt_chars,
                candidate_max_pixels=service.max_output_pixels,
                reference_limit=service.reference_generation_limit(
                    qualified=self._openai_reference_qualified
                ),
                reference_max_pixels=(
                    service.reference_transfer.max_decode_pixels
                    if service.reference_generation.enabled
                    else service.max_input_pixels
                ),
                roster_style=getattr(self._settings.roster_style, generator.enhancer_family),
                openai=service,
            )
        if isinstance(generator, GeminiGeneratorSettings):
            # References are offered only in the rights-checked mode; ``forbidden`` is a limit
            # of zero, so the orchestrator never stages one.
            sendable = generator.cloud_references == "rights_checked"
            return _Binding(
                generator_id=generator_id,
                family=FAMILY_GEMINI,
                identity=gemini_generator_identity(generator),
                request=None,
                prompt_limit=gemini_prompt_limit(generator),
                candidate_max_pixels=generator.max_output_pixels,
                reference_limit=generator.max_reference_images if sendable else 0,
                reference_max_pixels=generator.max_output_pixels,
                roster_style=self._settings.roster_style.gemini,
                gemini=generator,
            )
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
            prompt_limit=request.max_prompt_tokens,
            candidate_max_pixels=request.max_pixels,
            reference_limit=block.max_reference_images if enabled and block is not None else 0,
            reference_max_pixels=(
                block.max_reference_pixels if enabled and block is not None else request.max_pixels
            ),
            roster_style=style,
        )

    def limits(self, generator_id: str) -> GeneratorLimits:
        binding = self._binding(generator_id)
        reference_upload_refusal = None
        if binding.openai is not None and binding.openai.reference_generation_needs_source:
            from image_correction.openai_image_backend import ImageCode
            from image_correction.openai_image_generator import failure_code

            reference_upload_refusal = failure_code(ImageCode.REFERENCE_SOURCE_REQUIRED)
        return GeneratorLimits(
            identity=binding.identity,
            reference_limit=binding.reference_limit,
            candidate_max_pixels=binding.candidate_max_pixels,
            reference_max_pixels=binding.reference_max_pixels,
            cloud=binding.hosted,
            reference_family=None if binding.hosted else binding.family,
            seed_range=(
                None
                if binding.request is None
                else (binding.request.seed_minimum(), binding.request.max_seed)
            ),
            transport_attempts=1 if binding.openai is None else 1 + binding.openai.max_retries,
            original_reference_uploads=binding.openai is not None and binding.reference_limit > 0,
            reference_upload_refusal=reference_upload_refusal,
        )

    def plan_calls(self, generator_id: str, n: int, seed: int | None) -> tuple[GenerationCall, ...]:
        binding = self._binding(generator_id)
        if not binding.hosted:
            assert binding.request is not None
            return plan_generation_calls(binding.request, n, seed)
        # One request of n independent provider calls whose slots are reserved together, so a
        # job is never split across calls: the budget is judged for the whole job (decision 247).
        if seed is not None:
            raise GenerationError("seed_unsupported", 400)
        if type(n) is not int or n < 1:
            raise GenerationError("inference_setting_out_of_bounds", 400)
        if binding.openai is not None:
            allowed = n <= binding.openai.window.max_calls_per_job
        else:
            assert binding.gemini is not None
            allowed = admits(n, binding.gemini.max_calls_per_job)
        if not allowed:
            raise GenerationError("cloud_budget_exhausted", 400)
        return (GenerationCall(0, n),)

    # --- stages ----------------------------------------------------------------------

    def _source_not_shown(self, context: StageContext) -> bool:
        """The standalone planner planned from text although the profile shows SOURCE."""

        return (
            self._merged is None
            and context.planning_source is None
            and self._planner_settings.include_source_image
        )

    def _admit_original_prompt(self, context: StageContext, ledger: RequirementLedger) -> None:
        """Raise the admission of one original-prompt dispatch when a route's switch is on and its
        whole allowlist holds (decisions 1040 and 1050); otherwise return and keep today's stop.

        The routes are disjoint: 1040 needs a Claude descriptor, A1 and A3 a local one; A1 needs a
        reply digest on every attempt and A3 none on any.
        """

        settings = self._settings
        source_not_shown = self._source_not_shown(context)
        if not (
            settings.dispatch_original_on_planner_schema_rejection
            or settings.dispatch_original_on_local_planner_schema_rejection
            or settings.dispatch_original_on_planner_unavailable
        ):
            return
        provider = self._planner.primary_provider
        descriptor = provider.descriptor
        if descriptor.provider_id != self._planner_settings.planner_provider_id:
            return
        submission = context.submission
        original = original_prompt_envelope(context.job_id, submission.prompt)
        if settings.dispatch_original_on_planner_schema_rejection and (
            authenticated_payload_rejection(
                ledger,
                original=original,
                descriptor=descriptor,
                allow_cloud=submission.allow_cloud and self._cloud_authorized,
            )
        ):
            raise PlannerPayloadRejectedError(
                _planner_record(ledger, source_not_shown=source_not_shown)
            )
        if settings.dispatch_original_on_local_planner_schema_rejection and (
            local_payload_rejection(
                ledger,
                original=original,
                descriptor=descriptor,
                artifact_identity_sha256=configured_local_reply_artifact(provider),
            )
        ):
            raise OriginalPromptAdmittedError(
                _planner_record(ledger, source_not_shown=source_not_shown),
                reason=LOCAL_PLANNER_PAYLOAD_REJECTED,
                dispatch={
                    "cause": DISPATCH_CAUSE_PAYLOAD_VALIDATION,
                    "route": DISPATCH_ROUTE_STANDALONE_LOCAL,
                    "proof": DISPATCH_PROOF_LOCAL_DIGEST,
                },
            )
        if settings.dispatch_original_on_planner_unavailable and (
            local_planner_unavailable(ledger, original=original, descriptor=descriptor)
        ):
            raise OriginalPromptAdmittedError(
                _planner_record(ledger, source_not_shown=source_not_shown),
                reason=PLANNER_UNAVAILABLE,
                dispatch={
                    "cause": DISPATCH_CAUSE_PLANNER_FAILED,
                    "route": DISPATCH_ROUTE_STANDALONE_LOCAL,
                    "proof": DISPATCH_PROOF_NONE,
                },
            )

    def planner_overrun_admits_original(self, job_id: str) -> bool:
        """Decision 1050 A3: only an overrun that interrupted this job's own planner call.

        A planning-stage overrun anywhere else (the transfer-window check before the planner, a
        reader or judge after it, a planner that never started) leaves no marker and stays
        ``planning_timeout`` (review F1). The marker is consumed here.
        """

        with self._job_lock:
            interrupted = job_id in self._planner_calls_in_flight
            self._planner_calls_in_flight.discard(job_id)
        if (
            not interrupted
            or not self._settings.dispatch_original_on_planner_unavailable
            or self._merged is not None
        ):
            return False
        descriptor = self._planner.primary_provider.descriptor
        return (
            descriptor.provider_id == self._planner_settings.planner_provider_id
            and local_planner_overrun_admissible(descriptor)
        )

    async def _plan_standalone(self, context: StageContext) -> RequirementLedger:
        """The standalone planner call, marked in flight for the A3 overrun check.

        The marker is set just before the call and cleared when it returns or raises; only a
        cancellation (the stage overrun, a job cancel or the job deadline) leaves it set.
        """

        submission = context.submission
        track = self._settings.dispatch_original_on_planner_unavailable
        if track:
            with self._job_lock:
                self._planner_calls_in_flight.add(context.job_id)
        interrupted = False
        try:
            from image_correction.openai_requirement_provider import planner_source_authority

            with planner_source_authority(context.planning_source_lookup):
                return await plan_generation_prompt(
                    self._planner,
                    request_id=context.job_id,
                    original_prompt=submission.prompt,
                    allow_cloud=submission.allow_cloud,
                    escalation_job_id=context.job_id,
                    source_image=context.planning_source,
                )
        except asyncio.CancelledError:
            interrupted = True
            raise
        finally:
            if track and not interrupted:
                with self._job_lock:
                    self._planner_calls_in_flight.discard(context.job_id)

    async def plan(self, context: StageContext) -> PlanOutcome:
        if self._transfer_window_check is not None:
            try:
                await run_non_abandonable_thread(self._transfer_window_check)
            except StoreTransferWindowError as error:
                raise StageFailureError(error.code) from error
        submission = context.submission
        if (submission.input_image is not None) != (context.planning_source is not None):
            raise StageFailureError("planner_source_binding_mismatch")
        if (
            isinstance(self._verifier_source, OpenAIGenerationVerifierSource)
            and submission.input_image is None
            and not self._verifier_source.admits_candidates(
                self._settings.verification_candidates(submission.n_bound)
            )
        ):
            raise StageReviewError("openai_verifier_candidate_allowance")
        if (
            isinstance(self._verifier_source, GeminiGenerationVerifierSource)
            and submission.input_image is None
            and not self._verifier_source.admits_candidates(
                self._settings.verification_candidates(submission.n_bound)
            )
        ):
            # Before any planning or generation is paid for. A typed edit books no call here.
            raise StageReviewError("gemini_verifier_candidate_allowance")
        merged: MergedGenerationPlan | None = None
        try:
            if self._merged is None:
                ledger = await self._plan_standalone(context)
            else:
                merged = await self._plan_merged(context)
                ledger = merged.outcome.ledger
        except GenerationPlanningError:
            raise StageFailureError("ledger_binding_mismatch") from None
        except PlannerSourceImageMissingError:
            raise StageFailureError("planner_source_image_misconfigured") from None
        except PlannerBusyError:
            raise StageFailureError("planner_busy") from None
        except PlannerProviderError:
            raise StageFailureError(PLANNER_UNAVAILABLE) from None
        except ValueError:
            raise StageFailureError("planner_request_invalid") from None
        # Decisions 1076 and 1083: asked once, before the paths below that depend on which ledger
        # the earlier replies left, so a job ends the same way after any of them. A generation
        # stops here only for the provider's refusal.
        edit = submission.input_image is not None
        stop = fresh_call_stop(ledger, edit=edit)
        if stop is not None and (edit or stop == PLANNER_SAFETY_BLOCKED):
            raise StageFailureError(
                stop, _planner_record(ledger, source_not_shown=self._source_not_shown(context))
            )
        # A merged call the stage deadline cut off records no attempt and no ledger diagnostic; only
        # the outcome names it, so a refused earlier reply must not speak for it (decision 1066).
        unusable_reply = (
            context.unusable_reply_dispatch
            and (merged is None or merged.outcome.failure != STAGE_DEADLINE)
            and edit_reply_unusable(
                ledger, original_prompt_envelope(context.job_id, submission.prompt)
            )
        )
        no_plan = bool(ledger.planner_attempts) and not ledger.requirements
        if merged is None and no_plan and not unusable_reply:
            self._admit_original_prompt(context, ledger)
        source_not_shown = self._source_not_shown(context)
        # Once, on the final ledger (a planner repair has already settled), before retrieval.
        image_reading = await self._read_image_numbers(context, ledger)
        if unusable_reply:
            # Decision 1066: no reply built a ledger, so the identity is the last one asked.
            last = ledger.planner_attempts[-1]
            return PlanOutcome(
                ledger,
                None,
                last.provider_id,
                last.model_id,
                _planner_record(ledger, source_not_shown=source_not_shown),
                merged,
                image_reading=image_reading,
                planner_stop=PLANNER_STOP_UNUSABLE_REPLY,
            )
        if merged is None:
            provider_id, model_id = _planner_identity(ledger, source_not_shown=source_not_shown)
        else:
            # The merged call is the one author of its ledger, trusted or not; its descriptor is
            # the route that authored the accepted reply (Claude after an escalation).
            provider_id, model_id = merged.descriptor.provider_id, merged.descriptor.model_id
        retrieval = self._settings.retrieval
        keyword_set = None
        untrusted: UntrustedRetrievalPlan | None = None
        # The pipeline's own trust test (``PlanOutcome.ledger_trusted``).
        trusted = plan_ledger_is_trusted(ledger, merged)
        if retrieval.mode == "auto" and not trusted and retrieval.untrusted_ledger.mode == "on":
            # Partial model ENTITY readings may request references while the ledger stays
            # untrusted. Missing model output never starts a raw-prompt keyword fallback.
            original = original_prompt_envelope(context.job_id, submission.prompt)
            # An edit without a plan retrieves nothing (decision 1077), and a merged call that its
            # deadline cut off is a missing reading, as for the standalone planner.
            contained = submission.input_image is None and (
                merged is None or merged.outcome.failure != STAGE_DEADLINE
            )
            untrusted = build_untrusted_plan(
                ledger,
                original=original,
                settings=retrieval,
                model_quotes=(
                    planner_entity_quotes(ledger, contained_in=original if contained else None)
                    if merged is None or merged.call.reply is None
                    else tuple(
                        item.source.excerpt
                        for item in ledger.requirements
                        if item.kind.value == "entity"
                    )
                ),
            )
            # Route A must see the already affirmed spans; the pipeline asks for them next.
            untrusted = replace(untrusted, judge_first=retrieval.concept_selection is not None)
            keyword_set = untrusted.keyword_set
        elif retrieval.mode == "auto" and is_trusted_generation_ledger(ledger):
            enhanced: EnhancedKeywordPlan | None = None
            if (
                retrieval.keyword_source == "original_plus_caller_enhanced"
                and submission.enhanced_prompt is not None
            ):
                try:
                    enhanced = await plan_caller_enhanced_keywords(
                        self._planner,
                        request_id=context.job_id,
                        caller_enhanced_prompt=submission.enhanced_prompt,
                        allow_cloud=submission.allow_cloud,
                        budget_calls=retrieval.enhanced_keyword_budget_calls,
                        escalation_job_id=context.job_id,
                        source_image=context.planning_source,
                        edit_job=submission.input_image is not None,
                    )
                except PlannerSourceImageMissingError:
                    raise StageFailureError("planner_source_image_misconfigured") from None
            keyword_set = build_generation_keyword_set(
                ledger,
                original=original_prompt_envelope(context.job_id, submission.prompt),
                planner_settings=self._planner_settings,
                settings=retrieval,
                enhanced=enhanced,
            )
        judge_record: dict[str, Any] | None = None
        mixed_record: dict[str, Any] | None = None
        fields = self._planner_settings.language_fields
        count_reader = self._prompt_count_reader(context, ledger) if untrusted is None else None
        if (
            untrusted is None
            and keyword_set is not None
            and keyword_set.judge_candidates
            and fields.mode == "required"
            and fields.reviewed_second_reader.mode == "judge"
        ):
            # C11 e3: the second reader runs here, before route A and retrieval, so a keyword it
            # does not affirm can be split by the planner identity and judged again.
            keyword_set, judge_record, mixed_record = await self._judge_and_repair(
                context,
                ledger,
                keyword_set,
                identity=(provider_id, model_id),
                merged=merged,
                count_reader=count_reader,
            )
            if mixed_record is not None and merged is not None:
                merged = replace(merged, rewrite_withdrawn=REWRITE_WITHDRAWN_MIXED_SPAN)
                mixed_record["rewrite_withdrawn"] = True
        elif (
            count_reader is not None
            and self._settings.correction is not None
            and self._settings.correction.mode == "after_generation"
        ):
            await run_non_abandonable_thread(
                partial(self._read_counts_without_retrieval, context, ledger, count_reader)
            )
        return PlanOutcome(
            ledger,
            keyword_set,
            provider_id,
            model_id,
            _planner_record(ledger, source_not_shown=source_not_shown),
            merged,
            untrusted=untrusted,
            image_reading=image_reading,
            keyword_judge_record=judge_record,
            mixed_span_record=mixed_record,
            count_receipt=(
                None
                if count_reader is None or context.cancelled()
                else count_reader.receipt(ledger)
            ),
        )

    def judge_untrusted(self, context: StageContext, plan: PlanOutcome) -> PlanOutcome:
        """The plan with its candidate mentions judged; the retrieval stage reuses the reply."""

        if plan.untrusted is None:
            return plan
        keyword_set, record = self._judge_untrusted(context, plan.untrusted)
        return replace(plan, keyword_set=keyword_set, keyword_judge_record=record)

    def _prompt_count_reader(
        self, context: StageContext, ledger: RequirementLedger
    ) -> CountReader | None:
        if self._planner_settings.count_verdict.route != "reader":
            return None
        judge, identity = self._second_reader, self._second_reader_identity
        targets = count_targets(ledger)
        if judge is None or identity is None or not targets:
            return None
        return CountReader(
            judge,
            prompt=context.submission.prompt,
            job_id=context.job_id,
            model=identity["model_id"],
            targets=targets,
            max_reply_bytes=self._planner_settings.max_response_bytes,
        )

    def _read_counts_without_retrieval(
        self, context: StageContext, ledger: RequirementLedger, reader: CountReader
    ) -> None:
        timeout = self._planner_settings.language_fields.reviewed_second_reader.timeout_seconds
        remaining = context.deadline_monotonic - time.monotonic()
        if timeout is None or remaining <= 0:
            return
        with bound_reader_request_policy(context.submission.allow_cloud is True):
            result = run_negation_judgement(
                reader,
                questions=(),
                request_text=context.submission.prompt,
                ledger=ledger,
                timeout_seconds=min(remaining, timeout),
                owner_run_id=context.job_id,
                cancelled=context.cancelled,
                count_enabled=True,
            )
        self._capture_count_reader_failure(
            reader, failure=result.failure, replies=result.replies or reader.replies
        )
        if (
            result.failure is not None
            or reader.rejection_codes
            or context.deadline_monotonic <= time.monotonic()
        ):
            reader.discard_verdict()

    def _capture_count_reader_failure(
        self,
        reader: CountReader,
        *,
        failure: str | None,
        replies: tuple[NegationJudgeReply, ...],
    ) -> None:
        capture = self._count_reader_capture
        if capture is None or not (reader.rejection_codes or failure is not None):
            return
        content = reader.failed_reply_content
        if content is None and replies:
            content = replies[-1].content
        if not isinstance(content, str):
            return
        identity = self._second_reader_identity
        codes = list(reader.rejection_codes)
        if failure is not None and failure not in codes:
            codes.append(failure)
        capture.save(
            FailedCountReaderReply(
                content=content,
                model_id=identity["model_id"] if identity is not None else "",
                model_identity=(replies[-1].model_identity if replies else None),
                prompt_revision=COUNT_READER_REVISION,
                prompt_sha256=reader.user_sha256 or "",
                rejection_codes=tuple(codes),
                abstained_ids=reader.abstained_ids,
            ),
            output_directory=None,
        )

    def _span_splitter(
        self, context: StageContext, merged: MergedGenerationPlan | None
    ) -> AsyncSpanSplitter | None:
        """The split route of this job's planner identity; ``None`` where none exists.

        Only a local planner route splits (a cloud split would spend outside its counted
        window); the merged route uses its own text transport and the standalone planner uses
        its bound provider. A route the code cannot call is ``split_route_unsupported``.
        """

        if self._merged is not None:
            transport = self._merged.service.transport
            if (
                merged is None
                or not callable(getattr(transport, "complete_text", None))
                or not transport.descriptor.local_runtime
            ):
                return None
            return MergedTransportSplitter(transport)
        provider = getattr(self._planner, "primary_provider", None)
        if provider is None or not provider.descriptor.local_runtime:
            return None
        from image_correction.requirement_planner import RequirementPlanningInvocation

        original = original_prompt_envelope(context.job_id, context.submission.prompt)
        return PlannerProviderSplitter(
            provider,
            lambda: RequirementPlanningInvocation(
                request_id=context.job_id,
                allow_cloud=False,
                original_prompt=original,
                source_image=None,
                edit_instruction=False,
            ),
            wire_revision=self._planner_settings.wire_revision,
        )

    async def _judge_and_repair(
        self,
        context: StageContext,
        ledger: RequirementLedger,
        before: GenerationKeywordSet,
        *,
        identity: tuple[str, str],
        merged: MergedGenerationPlan | None,
        count_reader: CountReader | None = None,
    ) -> tuple[GenerationKeywordSet, dict[str, Any], dict[str, Any] | None]:
        """Reader call 1, then at most ``mixed_span_repair_max_calls`` splits and one re-judge.

        A requested original keyword the reader answered ``negated`` or ``unknown`` (or a failed
        reader call) is disputed: the planner called it affirmative, the reader did not. Each
        disputed keyword is split by the ledger's own planner identity (``mixed_span_repair``);
        its affirmative ENTITY sub-spans become keywords the reader judges once more, and only an
        ``affirmed`` one is kept. Any other outcome leaves the parent excluded and counts
        ``mixed_span_unrepaired``; the reader never runs more than ``max_calls_per_job`` times.
        """

        fields = self._planner_settings.language_fields
        cap = fields.reviewed_second_reader.max_calls_per_job or 0
        first = await run_non_abandonable_thread(
            partial(self._reader_outcome, context, before, frozenset(), count_reader=count_reader)
        )
        if count_reader is not None:
            self._capture_count_reader_failure(
                count_reader, failure=first.failure, replies=count_reader.replies
            )
            if (
                first.failure is not None
                or count_reader.rejection_codes
                or context.deadline_monotonic <= time.monotonic()
            ):
                count_reader.discard_verdict()
        after = apply_judgement(before, first, exposed=frozenset(), unknown_policy="exclude")
        record = judgement_record(
            before, after, first, policy="exclude", ledger_mode=TRUSTED_JUDGE_MODE
        )
        disputed = [
            item
            for item in before.requested
            if item.source == "original"
            and item.entity_span_query is None
            and (first.verdicts is None or first.verdicts.get(item.keyword_id) != "affirmed")
            and (first.verdicts is None or first.verdicts.get(item.keyword_id) != "not_plain")
        ]
        if not disputed:
            return after, record, None
        budget = fields.mixed_span_repair_max_calls or 0
        timeout = fields.mixed_span_repair_timeout_seconds or 0.0
        splitter = self._span_splitter(context, merged)
        prompt = context.submission.prompt
        gate = keyword_gate(self._settings.retrieval)
        requirements = {item.id: item for item in ledger.requirements}
        codes: dict[str, str] = {}
        minted: dict[str, list[GenerationKeyword]] = {}
        sub_spans: list[dict[str, Any]] = []
        reply_sha256s: list[str] = []
        split_calls = 0
        for item in disputed:
            parent = requirements.get(item.ledger_requirement_id)
            span = item.source_span
            code: str | None = None
            if split_calls >= budget:
                code = SPLIT_BUDGET_EXHAUSTED
            elif first.verdicts is None:
                code = SPLIT_READER_FAILED
            elif cap < first.calls + 1:
                code = SPLIT_READER_CAP
            elif splitter is None:
                code = SPLIT_ROUTE_UNSUPPORTED
            elif splitter.identity != identity:
                code = SPLIT_IDENTITY_MISMATCH
            elif parent is None or span is None:
                code = SPLIT_PARENT_UNBOUND
            elif any(parent.id in other.depends_on for other in ledger.requirements):
                code = SPLIT_DEPENDANTS
            elif context.cancelled():
                code = SPLIT_CANCELLED
            elif context.deadline_monotonic - time.monotonic() <= 0:
                code = SPLIT_TIMEOUT
            if code is None and splitter is not None and span is not None:
                split_calls += 1
                remaining = context.deadline_monotonic - time.monotonic()
                # Reached only with a split budget, which ``language_fields`` declares together
                # with this bound (required under mode required).
                limits = SplitLimits.from_profile(
                    fields.mixed_span_repair_max_split_items,
                    self._planner_settings.max_stated_items,
                )
                code, items = await _split_once(
                    splitter,
                    prompt,
                    span,
                    owner_run_id=context.job_id,
                    timeout_seconds=min(timeout, remaining),
                    replies=reply_sha256s,
                    limits=limits,
                )
                if code is None:
                    keywords = _split_keywords(item, items, prompt, gate, limits)
                    for start, end in negated_spans(items):
                        sub_spans.append(_sub_span(item, start, end, "negative", None))
                    if not any(keyword.status == "request" for keyword in keywords):
                        code = SPLIT_NO_KEYWORD
                    else:
                        minted[item.keyword_id] = keywords
            if code is not None:
                codes[item.keyword_id] = code
        second = JudgeOutcome({}, None)
        pending = [keyword for keywords in minted.values() for keyword in keywords]
        judged_by_parent: dict[str, list[GenerationKeyword]] = {}
        new_excluded: list[GenerationExcludedRecord] = []
        if pending:
            exposed = frozenset(keyword.keyword_id for keyword in pending)
            ask = replace(before, keywords=tuple(pending), excluded=())
            second = await run_non_abandonable_thread(
                partial(self._reader_outcome, context, ask, exposed)
            )
            judged = apply_judgement(ask, second, exposed=exposed, unknown_policy="exclude")
            kept = {keyword.keyword_id: keyword for keyword in judged.keywords}
            for parent_id, keywords in minted.items():
                verdicts = second.verdicts
                for keyword in keywords:
                    verdict = None if verdicts is None else verdicts.get(keyword.keyword_id)
                    assert keyword.source_span is not None
                    sub_spans.append(
                        _sub_span(keyword, *keyword.source_span, "affirmative", verdict)
                    )
                survivors = [kept[k.keyword_id] for k in keywords if k.keyword_id in kept]
                if verdicts is None:
                    codes[parent_id] = SPLIT_REJUDGE_FAILED
                elif not any(k.status == "request" for k in survivors):
                    codes[parent_id] = SPLIT_NOT_AFFIRMED
                else:
                    judged_by_parent[parent_id] = survivors
            repaired_ids = {
                keyword.ledger_requirement_id
                for keywords in judged_by_parent.values()
                for keyword in keywords
            }
            new_excluded = [
                entry for entry in judged.excluded if entry.ledger_requirement_id in repaired_ids
            ]
        repaired = {
            item.ledger_requirement_id for item in disputed if item.keyword_id in judged_by_parent
        }
        first_new = after.excluded[len(before.excluded) :]
        excluded = [
            *after.excluded[: len(before.excluded)],
            *(entry for entry in first_new if entry.ledger_requirement_id not in repaired),
            *new_excluded,
            *(
                GenerationExcludedRecord(
                    source="original", ledger_requirement_id=parent_id, reason="negated"
                )
                for parent_id in sorted(repaired)
                for entry in sub_spans
                if entry["requirement_id"] == parent_id and entry["polarity"] == "negative"
            ),
        ]
        keywords_out: list[GenerationKeyword] = list(after.keywords)
        requested = sum(keyword.status == "request" for keyword in keywords_out)
        for parent_id in (item.keyword_id for item in disputed):
            for keyword in judged_by_parent.get(parent_id, ()):
                if keyword.status == "request":
                    if requested >= self._settings.retrieval.max_keywords:
                        keyword = replace(keyword, status="keyword_limit_exceeded")
                    else:
                        requested += 1
                keywords_out.append(keyword)
        result = replace(
            after,
            keywords=tuple(keywords_out),
            excluded=tuple(excluded),
            admission=merge_admission(
                after.admission, {ADMISSION_MIXED_SPAN_UNREPAIRED: len(codes)}
            ),
        )
        mixed: dict[str, Any] = {
            "template_id": SPLIT_TEMPLATE_ID,
            "template_sha256": SPLIT_TEMPLATE_SHA256,
            "disputed": len(disputed),
            "repaired": len(judged_by_parent),
            "split_calls": split_calls,
            "reader_calls": first.calls + second.calls,
            "split_reply_sha256s": reply_sha256s,
            "rejudge_reply_sha256": second.reply_sha256,
            "unrepaired": [
                {"requirement_id": item.ledger_requirement_id, "code": codes[item.keyword_id]}
                for item in disputed
                if item.keyword_id in codes
            ],
            "sub_spans": sub_spans,
            "rewrite_withdrawn": False,
        }
        return result, record, mixed

    def _reader_outcome(
        self,
        context: StageContext,
        before: GenerationKeywordSet,
        exposed: frozenset[str],
        *,
        count_reader: CountReader | None = None,
    ) -> JudgeOutcome:
        """One second-reader call over ``before``'s requested keywords (blocking)."""

        fields = self._planner_settings.language_fields
        reader = fields.reviewed_second_reader
        if fields.mode != "required" or reader.mode != "judge":
            return JudgeOutcome(None, JUDGE_UNAVAILABLE)
        from .reader_judges import ReaderJob, bound_reader_job

        scope = (
            bound_reader_job(
                ReaderJob(
                    "edit" if context.submission.input_image is not None else "generate",
                    context.job_id,
                    before.original_prompt_sha256,
                    lambda: (
                        not context.cancelled() and time.monotonic() < context.deadline_monotonic
                    ),
                )
            )
            if reader.provider_id == PROVIDER_OPENAI
            else nullcontext()
        )
        with (
            scope,
            bound_reader_request_policy(context.submission.allow_cloud is True),
        ):
            return judge_segments(
                before,
                prompt=context.submission.prompt,
                exposed=exposed,
                verifier=reader_as_verifier(
                    count_reader or self._second_reader,
                    request_sha256=before.original_prompt_sha256,
                ),
                owner_run_id=context.job_id,
                timeout_seconds=reader.timeout_seconds,
                remaining_seconds=lambda: context.deadline_monotonic - time.monotonic(),
                cancelled=context.cancelled,
                caller_prompt=context.submission.enhanced_prompt,
                entity_span_rows=self._settings.retrieval.entity_span_rows,
                count_enabled=count_reader is not None,
            )

    async def _read_image_numbers(
        self, context: StageContext, ledger: RequirementLedger
    ) -> dict[str, Any] | None:
        """Reader 2 of the request's image numbers; a number it does not confirm stops the job.

        A typed edit numbers the admitted SOURCE first, followed by the request's user
        references in order. Plain generation numbers only its references. The profile's
        ``language_fields.image_reader`` decides whether it runs (``None``: off, nothing to
        record); a difference between reader 1 and reader 2, an ``unknown``, a failed call or a
        missing reader ends the job ``needs_review`` before anything is retrieved or generated
        (``StageReviewError``). Either way the evidence (``ImageReadingEvidence``, as JSON) goes
        to the job record: on the error for a stop, on ``PlanOutcome`` for a pass.
        """

        fields = self._planner_settings.language_fields
        if fields.image_reader.mode == "off":
            return None
        allow_cloud = context.submission.allow_cloud is True
        roster = tuple(item.sha256 for item in context.submission.user_references or ())
        if context.submission.input_image is not None:
            source = context.planning_source
            if source is None:
                raise StageFailureError("planner_source_binding_mismatch")
            if (
                tuple(item.sha256 for item in context.user_references) != roster
                or not all(item.required is True for item in context.user_references)
                or source.sha256 in roster
            ):
                raise StageFailureError("edit_comparison_binding_mismatch")
            # The admitted source may be a configured derivative. Its digest is the
            # actual correction SOURCE; the request and edit-source records keep the original.
            roster = (source.sha256, *roster)
        attached = len(roster)

        def read() -> ImageReading:
            with bound_reader_request_policy(allow_cloud):
                return run_image_reader(
                    self._image_reader,
                    ledger=ledger,
                    request_text=context.submission.prompt,
                    settings=fields.image_reader,
                    attached_images=attached,
                    reader_identity=self._image_reader_identity,
                    reference_roster=roster,
                    max_envelope_bytes=self._planner_settings.max_response_bytes,
                    owner_run_id=context.job_id,
                    cancelled=context.cancelled,
                    remaining_seconds=lambda: context.deadline_monotonic - time.monotonic(),
                    mode="edit" if context.submission.input_image is not None else "generate",
                )

        reading = await run_non_abandonable_thread(read)
        evidence = image_reading_evidence(
            reading, attached_images=attached, reader=self._image_reader_identity
        ).model_dump(mode="json")
        if reading.review is not None:
            raise StageReviewError(reading.review, evidence)
        return evidence

    async def _plan_merged(self, context: StageContext) -> MergedGenerationPlan:
        """The merged call in place of the planner call, bound to this exact original prompt."""

        assert self._merged is not None
        submission = context.submission
        if submission.input_image is not None:
            target = self._merged_edit_target
            if not isinstance(target, MergedTarget):
                raise StageFailureError("merged_edit_target_unavailable")
        else:
            binding = self._binding(submission.generator_id)
            target = MergedTarget(family=binding.family, max_prompt_tokens=binding.prompt_limit)
        # The same envelope every generation stage builds (a lone surrogate is a closed
        # ``ValueError`` here, before any model is touched).
        original = original_prompt_envelope(context.job_id, submission.prompt)
        merged = await self._merged.plan(
            job_id=context.job_id,
            original=original,
            target=target,
            allow_cloud=submission.allow_cloud,
            escalation_job_id=context.job_id,
            source_image=context.planning_source,
        )
        ledger = merged.outcome.ledger
        # A self-consistent ledger is not authority: it must name this exact prompt.
        if (
            ledger.original_prompt_id != original.prompt_id
            or ledger.original_prompt_sha256 != original.sha256
            or ledger.enhanced_prompt_id is not None
            or (
                is_trusted_generation_ledger(ledger)
                and (ledger.edit_job is not None) != (submission.input_image is not None)
            )
        ):
            raise GenerationPlanningError("merged ledger is not bound to the original prompt")
        return merged

    async def select_concepts(self, context: StageContext, plan: PlanOutcome) -> ConceptSelection:
        """The route-A picks of the requested keywords (never raises for a route-A failure)."""

        stage = self._concept_stage
        if stage is None or plan.keyword_set is None:
            # The pipeline calls this only for a profile that carries the block: a stage that is
            # absent is a composition defect, never a silent skip.
            raise StageFailureError("concept_selection_not_configured")
        record = stage.new_record()
        with self._job_lock:
            self._concept_records[context.job_id] = record
        submission = context.submission
        keyword_set = plan.keyword_set
        texts = {"original": submission.prompt}
        if submission.enhanced_prompt is not None:
            texts["caller_enhanced"] = submission.enhanced_prompt
        return await stage.select(
            job_id=context.job_id,
            allow_cloud=submission.allow_cloud,
            original_prompt_sha256=plan.ledger.original_prompt_sha256,
            keywords=keyword_set.requested,
            record=record,
            # The prompts the keyword offsets index; each is checked against the digest the
            # keyword set recorded before a sentence is cut from it.
            sources=PromptSources(
                texts=texts,
                sha256={
                    "original": keyword_set.original_prompt_sha256,
                    "caller_enhanced": keyword_set.enhanced_prompt_sha256,
                },
            ),
        )

    def concept_selection_record(self, job_id: str) -> Mapping[str, Any] | None:
        """The job's route-A evidence (``job.json`` ``concept_selection``), or None."""

        with self._job_lock:
            record = self._concept_records.get(job_id)
        return None if record is None else record.as_record()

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
        keyword_set = plan.keyword_set
        settings = self._settings.retrieval
        untrusted_record: dict[str, Any] | None = None
        judge_record: dict[str, Any] | None = None
        if plan.untrusted is not None and plan.keyword_judge_record is not None:
            untrusted_record = dict(plan.keyword_judge_record)
        elif plan.untrusted is not None:
            keyword_set, untrusted_record = self._judge_untrusted(context, plan.untrusted)
        elif plan.keyword_judge_record is not None:
            # C11 e3: ``plan`` already asked the second reader (and split what it disputed).
            judge_record = dict(plan.keyword_judge_record)
        elif keyword_set.judge_candidates:
            keyword_set, judge_record = self._judge_trusted(context, keyword_set)
        edit_destination = context.submission.input_image is not None
        target = None if edit_destination else self._binding(context.submission.generator_id)
        # A pick is a concept verdict only beside the merged call that the binding needs: without
        # it no pick travels (the keyword keeps the cosine path) and the record says so.
        picks: tuple[RouteAPick, ...] = ()
        if plan.concept_selection is not None and plan.concept_selection.picks:
            if (self._merged is not None and plan.merged is not None) or (
                self._merged is None and settings.catalogue_required
            ):
                picks = plan.concept_selection.route_a_picks()
            else:
                self._note_picks_unbound(context.job_id)
        # Safety-bound: a hosted generator without the rights-checked mode never receives a
        # reference, so every matched one is dropped and the job is capped; a self-hosted
        # generator and the rights-checked mode keep the local route.
        cloud_route = target is not None and (
            (target.openai is not None and not target.reference_limit)
            or (target.gemini is not None and target.gemini.cloud_references == "forbidden")
        )
        outcome = retrieve_generation_references(
            keyword_set,
            settings=self._settings.retrieval,
            client_factory=self._retrieval_client_factory,
            job_id=context.job_id,
            now=now,
            horizon=horizon,
            generator_max_reference_images=generator_max_reference_images,
            receiver="editor" if edit_destination else "generator",
            cloud_route=cloud_route,
            cancelled=context.cancelled,
            picks=picks,
            variants=self._variant_request(context, plan),
            transfer_reader_policy=self._transfer_reader_policy,
            part_delivery=(
                None
                if self._settings.part_instruction is None
                else self._settings.part_instruction.delivery
            ),
        )
        if keyword_set.keywords or keyword_set.excluded:
            outcome = replace(outcome, keyword_decisions=keyword_decisions(keyword_set))
        if untrusted_record is not None:
            outcome = replace(outcome, untrusted_record=untrusted_record)
        if judge_record is not None:
            outcome = replace(outcome, keyword_judge_record=judge_record)
        if plan.keyword_set.admission:
            outcome = replace(outcome, admission=plan.keyword_set.admission)
        if plan.mixed_span_record is not None:
            outcome = replace(outcome, mixed_span_record=plan.mixed_span_record)
        if (
            self._merged is not None
            and plan.merged is not None
            and plan.untrusted is None
            and (
                plan.merged.call.reply is None
                or plan.merged.call.rendered.request.concepts
                or self._settings.retrieval.reference_verification.mode == "off"
            )
        ):
            # An untrusted job's segment keywords bind to no concept row: the verdicts are not
            # applied to its bundle (the reference verification below still is).
            # R3-MERGED-VLM: the concept verdicts first, then the image verification and every
            # later stage see only the references whose concept was kept (M2 survival rule). The
            # The route-A picks the freeze actually carried are bound as explicit rows.
            outcome = replace(
                outcome,
                bundle=self._merged.apply(
                    plan.merged, outcome.bundle, route_a=outcome.route_a_picks or None
                ),
            )
        if (
            picks
            and (settings.catalogue_required or self._settings.part_instruction is not None)
            and outcome.bundle.merged_concepts is None
        ):
            outcome = replace(
                outcome,
                bundle=bind_catalogue_allocations(
                    outcome.bundle,
                    outcome.route_a_picks,
                ),
            )
        if picks:
            self._note_binding(context.job_id, outcome)
        if not cloud_route:
            # Also without a hosted generator: a canvas asset's cloud grant is read from here.
            self._remember_rights(context.job_id, outcome)
        return outcome

    def _judge_untrusted(
        self, context: StageContext, untrusted: UntrustedRetrievalPlan
    ) -> tuple[GenerationKeywordSet, dict[str, Any]]:
        """The negation judge of an untrusted job's segments (decision 531); blocking, inside
        the retrieval stage. Returns the keyword set to retrieve and its payload-free record."""

        judge = self._settings.retrieval.untrusted_ledger.negation_judge
        before = untrusted.keyword_set
        refusal = (
            self._reference_refusal(context, before.original_prompt_sha256)
            if before.requested
            else None
        )
        if refusal is not None:
            # A job this verifier may not serve is never shown to it; nothing is affirmed.
            outcome = JudgeOutcome(None, refusal)
        else:
            outcome = judge_segments(
                before,
                prompt=context.submission.prompt,
                exposed=untrusted.exposed,
                verifier=self._reference_verifier,
                owner_run_id=context.job_id,
                timeout_seconds=judge.timeout_seconds,
                remaining_seconds=lambda: context.deadline_monotonic - time.monotonic(),
                cancelled=context.cancelled,
            )
        after = apply_judgement(
            before, outcome, exposed=untrusted.exposed, unknown_policy=judge.unknown_policy
        )
        return after, judgement_record(before, after, outcome, policy=judge.unknown_policy)

    def _judge_trusted(
        self, context: StageContext, before: GenerationKeywordSet
    ) -> tuple[GenerationKeywordSet, dict[str, Any]]:
        """The second reader of a trusted job's requested keywords (T-LANG-MODEL-FIRST G5).

        One call through the profile's second reader (``reviewed_second_reader.role``, built by the
        reader factory, so its provider, model and independence check are the reader's own) reads
        the whole request and answers per keyword; the request's ``allow_cloud: false`` withdraws a
        cloud reader; a keyword stays requested only on ``affirmed`` (the planner's polarity was
        already required by the extraction). Without ``language_fields.mode: required`` and
        ``reviewed_second_reader.mode: judge`` nothing is asked and nothing is admitted: every
        requested keyword is excluded ``negation_scope_unproven`` and the record says
        ``judge_unavailable``. A caller-enhanced keyword is read in the same single call: the
        caller's enhanced prompt rides in the payload beside the request (decision 1 of the
        G5c brief), so enhanced jobs keep their references.
        """

        # Bound through the class so a caller holding only the reader's state can use it.
        outcome = ProductionGenerationStages._reader_outcome(self, context, before, frozenset())
        after = apply_judgement(before, outcome, exposed=frozenset(), unknown_policy="exclude")
        return after, judgement_record(
            before, after, outcome, policy="exclude", ledger_mode=TRUSTED_JUDGE_MODE
        )

    def canvas_cloud_withhold_reason(
        self, context: StageContext, record: GenerationReferenceRecord
    ) -> str | None:
        """Why this retrieved asset may not be a cloud correction's edit source (decision 352), or
        ``None``. The asset's bytes become the candidate, so they follow the reference path's
        rule: the frozen grant must still be the record's own, then the one shared decision
        (cloud transfer, model-input use, retention, expiry within the job's horizon). Retention
        is always required: the editor path has no profile value for it (safety-bound)."""

        with self._job_lock:
            grant = self._rights.get(context.job_id, {}).get(record.record_id)
        if grant is None or (grant.policy_id, grant.version_id, grant.payload_sha256) != (
            record.rights_policy_id,
            record.rights_version_id,
            record.rights_payload_sha256,
        ):
            return "cloud_rights_unproven"
        horizon = datetime.now(UTC) + timedelta(
            seconds=bounded_offset(max(0.0, context.deadline_monotonic - time.monotonic()))
        )
        return cloud_rights_withhold_reason(grant, require_retention=True, horizon=horizon)

    def denied_texts(self, context: StageContext, plan: PlanOutcome) -> tuple[str, ...] | None:
        """What the ORIGINAL prompt denies (``None``: the negative scope is unproven)."""

        return original_denied_texts(
            plan.ledger,
            original=original_prompt_envelope(context.job_id, context.submission.prompt),
            planner_settings=self._planner_settings,
        )

    def _variant_request(self, context: StageContext, plan: PlanOutcome) -> VariantRequest | None:
        """Bind model variant readings by exact NFC entity excerpt, never by word overlap."""

        import unicodedata

        from image_correction.variant_selection import VariantReading

        chosen = self._settings.variant_selection
        if chosen is None or chosen.mode != "on":
            return None
        prompt = context.submission.prompt
        readings: dict[str, VariantReading] = {}
        reply = None if plan.merged is None else plan.merged.call.reply
        if reply is not None and plan.untrusted is None:
            for reading in reply.intent.variants:
                quote = unicodedata.normalize("NFC", reading.entity_quote)
                bound = [
                    item
                    for item in plan.ledger.requirements
                    if item.kind.value == "entity"
                    and unicodedata.normalize("NFC", item.source.excerpt) == quote
                ]
                if len(bound) == 1:
                    readings[bound[0].id] = VariantReading(**reading.model_dump())
        return VariantRequest(
            prompt=prompt,
            readings=readings,
            tie_rule=chosen.tie_rule,
        )

    def _note_binding(self, job_id: str, outcome: GenerationRetrievalOutcome) -> None:
        """Record what the freeze and the merged binding made of the job's picks."""

        with self._job_lock:
            record = self._concept_records.get(job_id)
        if record is not None:
            record_binding(record, outcome.bundle, outcome.route_a_refusal)

    def _note_picks_unbound(self, job_id: str) -> None:
        with self._job_lock:
            record = self._concept_records.get(job_id)
        if record is not None:
            mark_unbound(record, "merged_call_missing")

    def confirm_model_memory(
        self,
        context: StageContext,
        plan: PlanOutcome,
        *,
        items: Sequence[ModelMemoryItem],
        candidates: Sequence[ModelMemoryCandidate],
        stored: Mapping[str, Any] | None,
    ) -> dict[str, Any] | None:
        """T-E2f (decisions 347, 514): the waiver record for the unreferenced IDENTITY items.

        A ``stored`` record is replayed only when it re-verifies against this job, ledger, items,
        candidates and the configured confirmers (the resume path never trusts a bare verdict);
        a stored record that does not re-verify returns ``None`` and the confirmers are not asked.
        Without a ``stored`` record the confirmers are asked. ``None`` is also returned when the
        stage is not composed (the pipeline treats that as no waiver). Blocking; the orchestrator
        runs it in a thread.
        """

        stage = self._model_memory
        if stage is None:
            return None
        shas = [item.sha256 for item in candidates]
        if stored is not None:
            return (
                dict(stored)
                if stage.is_bound(
                    stored,
                    job_id=context.job_id,
                    ledger_sha256=plan.ledger.sha256,
                    original_prompt_sha256=plan.ledger.original_prompt_sha256,
                    items=items,
                    candidate_sha256s=shas,
                )
                else None
            )
        return stage.confirm(
            job_id=context.job_id,
            allow_cloud=context.submission.allow_cloud,
            ledger_sha256=plan.ledger.sha256,
            original_prompt_sha256=plan.ledger.original_prompt_sha256,
            items=items,
            candidates=candidates,
            remaining=lambda: context.deadline_monotonic - time.monotonic(),
            cancelled=context.cancelled,
            deadline_monotonic=context.deadline_monotonic,
        )

    def _reference_refusal(self, context: StageContext, original_prompt_sha256: str) -> str | None:
        """Why the reference verifier may not serve this job at all (cloud permission, job
        registration), or ``None``. Asked before each kind of call, in the calling thread."""

        if self._reference_admission is None:
            return None
        return self._reference_admission(
            allow_cloud=context.submission.allow_cloud and self._cloud_authorized,
            original_prompt_sha256=original_prompt_sha256,
        )

    def verify_references(
        self,
        context: StageContext,
        plan: PlanOutcome,
        bundle: GenerationReferenceBundle,
        images: Mapping[str, bytes],
        reserve: Sequence[GenerationRefillCandidate] = (),
    ) -> ReferenceVerificationResult:
        settings = self._settings.retrieval.reference_verification
        # Each call's timeout is bounded by both the stage budget and the job deadline.
        stage_end = time.monotonic() + bounded_wait(settings.timeout_seconds)

        def remaining() -> float:
            return min(stage_end, context.deadline_monotonic) - time.monotonic()

        refusal = self._reference_refusal(context, plan.ledger.original_prompt_sha256)
        return verify_generation_references(
            self._reference_verifier,
            backend=self._reference_backend,
            bundle=bundle,
            images=images,
            request_text=context.submission.prompt,
            ledger=plan.ledger,
            ledger_trusted=plan.ledger_trusted,
            bound_ledger_sha256=None
            if plan.keyword_set is None
            else plan.keyword_set.ledger_sha256,
            settings=settings,
            owner_run_id=context.job_id,
            remaining_seconds=remaining,
            cancelled=context.cancelled,
            reserve=reserve,
            refusal=refusal,
            allow_cloud=context.submission.allow_cloud and self._cloud_authorized,
            role_approved=self._reference_admission is not None and refusal is None,
            media_authority=context.media_authority,
        )

    def _remember_rights(self, job_id: str, outcome: GenerationRetrievalOutcome) -> None:
        """Recover the frozen rights of every retrieved record from the verified service bundle.

        The generation bundle records only the rights ids and digest; the grants live in the
        service bundle whose hash the generation bundle binds. A record whose rights are
        missing or conflicting has none here, so it is never sent.
        """

        rights: dict[str, AutoBundleRights] = {}
        bindings: set[tuple[str, str, str, str]] = set()
        track_bindings = (
            self._openai_image is not None and self._openai_image.reference_generation.enabled
        )
        if outcome.service_bundle_bytes is not None and outcome.bundle.references:
            try:
                # The same depth-bounded, duplicate-key-rejecting parser the stored bundle gets.
                service = parse_stored_bundle(outcome.service_bundle_bytes)
            except AutoReferenceClientError:
                service = None
            if (
                service is not None
                and service.bundle_sha256 == outcome.bundle.service_bundle_sha256
            ):
                conflicted: set[str] = set()
                for keyword in service.keywords:
                    for entry in keyword.entries:
                        if rights.setdefault(entry.record_id, entry.rights) != entry.rights:
                            conflicted.add(entry.record_id)
                        if track_bindings and job_id == service.job_id == outcome.bundle.job_id:
                            bindings.add(
                                (
                                    entry.record_id,
                                    entry.binding.reference_asset_id,
                                    entry.binding.reference_version_id,
                                    entry.blob.blob_id,
                                )
                            )
                for record_id in conflicted:
                    del rights[record_id]
        with self._job_lock:
            self._rights[job_id] = rights
            if track_bindings:
                self._openai_store_bindings[job_id] = frozenset(bindings)

    async def _gemini_generator(self, generator_id: str) -> GeminiGenerator:
        """The one generator of this id, built on first use (never per job)."""

        async with self._gemini_lock:
            generator = self._gemini_generators.get(generator_id)
            if generator is None:
                if self._gemini_factory is None:
                    raise GeminiGeneratorError("generator_unavailable")
                generator = await asyncio.to_thread(self._gemini_factory, generator_id)
                if generator.identity != self._binding(generator_id).identity:
                    raise GeminiGeneratorError("generator_identity_mismatch")
                self._gemini_generators[generator_id] = generator
            return generator

    async def _stage_cloud_references(
        self,
        context: StageContext,
        binding: _Binding,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
    ) -> bool:
        """Freeze the references of the one call, or report that they cannot all be sent.

        All or nothing: the roster names every sent image by position, so a partly sendable
        set would leave the prompt naming an image the provider never received.
        """

        with self._job_lock:
            rights = self._rights.get(context.job_id, {})
        staged: list[GeminiReference] = []
        try:
            for record in references:
                grant = rights.get(record.record_id)
                if grant is None or (grant.policy_id, grant.version_id, grant.payload_sha256) != (
                    record.rights_policy_id,
                    record.rights_version_id,
                    record.rights_payload_sha256,
                ):
                    return False
                # Before any upload or charge: the acceptance stage could not verify against a
                # reference above the generator's pixel bound, so a call must not be paid for.
                try:
                    read_encoded_image_header(
                        images[record.blob_id], max_image_pixels=binding.reference_max_pixels
                    )
                except ValueError:
                    raise StageFailureError("gemini_reference_pixels_exceeded") from None
                staged.append(
                    GeminiReference(
                        reference_id=record.record_id,
                        data=images[record.blob_id],
                        media_type=record.media_type,
                        sha256=record.blob_id,
                        rights=grant,
                    )
                )
            generator = await self._gemini_generator(binding.generator_id)
            sendable, withheld = generator.partition_references(tuple(staged))
        except (GeminiGeneratorError, KeyError, ValidationError, ValueError):
            return False
        if withheld or len(sendable) != len(staged):
            return False
        with self._job_lock:
            self._cloud_references[context.job_id] = tuple(staged)
        return True

    async def prepare_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
    ) -> PromptOutcome:
        """Resolve the candidate prompt (optional enhancement) and the code-owned roster."""

        return await self._prepare_prompt(context, plan, references, images, enhance=True)

    async def fallback_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
    ) -> PromptOutcome:
        """The enhancement-off path, used when the enhancement stage overran its deadline.

        The original prompt, the code-owned roster, the same prompt-budget check and the same
        reference sending as a profile with enhancement off; a refusal or cap of that path
        stands unchanged. The overrun cap and the local attempt's timing are added.
        """

        outcome = await self._prepare_prompt(context, plan, references, images, enhance=False)
        lineage = dict(outcome.lineage)
        if self._enhancer is not None:
            # The real configured mode, not the ``off`` of the path taken; ``path`` says the
            # enhancement was skipped because it overran.
            lineage["mode"] = self._enhancer.mode
            lineage["path"] = "enhancement_off_fallback"
        with self._job_lock:
            timing = self._enhancement_timing.pop(context.job_id, None)
        if timing is not None and "timing" in timing:
            lineage["timing"] = timing["timing"]
        return PromptOutcome(
            generator_prompt=outcome.generator_prompt,
            enhanced_prompt=None,
            send_references=outcome.send_references,
            cap_reasons=(*outcome.cap_reasons, CAP_ENHANCEMENT_TIMEOUT),
            # The cancelled enhancer may have looked at any roster image: over-recording is the
            # safe legal error (Q-2).
            enhancer_saw=tuple(record.roster_index for record in references),
            lineage=lineage,
        )

    async def untrusted_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
    ) -> PromptOutcome:
        """The prompt of an untrusted-ledger job that retrieved references (decision 531): the
        original text, the code-owned roster, the same budget check and reference sending as the
        enhancement-off path. No enhancer runs, so no enhancement cap is added."""

        outcome = await self._prepare_prompt(context, plan, references, images, enhance=False)
        return PromptOutcome(
            generator_prompt=outcome.generator_prompt,
            enhanced_prompt=None,
            send_references=outcome.send_references,
            cap_reasons=outcome.cap_reasons,
            enhancer_saw=(),
            lineage={**outcome.lineage, "skipped": "ledger_untrusted"},
        )

    async def _prepare_prompt(
        self,
        context: StageContext,
        plan: PlanOutcome,
        references: tuple[GenerationReferenceRecord, ...],
        images: Mapping[str, bytes],
        *,
        enhance: bool,
    ) -> PromptOutcome:
        submission = context.submission
        binding = self._binding(submission.generator_id)
        limit = binding.prompt_limit
        # The first build reads and hashes the tokenizer files: keep it off the event loop.
        budget = await asyncio.to_thread(self._prompt_budget, binding)
        caps: list[str] = []
        send = bool(references)
        keep_original = self._settings.enhancement.with_references == "original"
        if send and (
            prompt_conflicts_with_roster(submission.prompt)
            or (
                not keep_original
                and submission.enhanced_prompt is not None
                and prompt_conflicts_with_roster(submission.enhanced_prompt)
            )
        ):
            send = False
            caps.append("prompt_image_index_conflict")
        # Hosted generator: references travel only when every frozen right allows it.
        if (
            send
            and binding.gemini is not None
            and not await self._stage_cloud_references(context, binding, references, images)
        ):
            send = False
            caps.append(CAP_CLOUD_REFERENCES_FORBIDDEN)
        image_roster = (
            compile_generation_roster(references, style=binding.roster_style).text if send else ""
        )
        descriptions = context.reference_descriptions
        description_text = compile_reference_descriptions(descriptions)

        def compose(candidate: str) -> str:
            return compose_prompt(
                compose_prompt(candidate, image_roster if send else ""), description_text
            )

        enhanced: str | None = None
        lineage: dict[str, Any] = {"mode": "off"}
        saw: tuple[int, ...] = ()
        enhancer = self._enhancer
        if enhance and enhancer is not None and enhancer.mode != "off":
            # R3-MERGED-VLM: in a rewriting mode the merged call replaces the enhancer's own
            # rewrite call; a caller-supplied prompt keeps the enhancer path. A call that failed,
            # or a resumed job (merged state is never restored), makes no second VLM call: the
            # plain prompt is used and the job is capped when a rewrite was required.
            # A sent original has no dependency on the merged candidate or its readings.
            merged_rewrite = (
                self._merged is not None
                and enhancer.mode in _MERGED_REWRITE_MODES
                and submission.enhanced_prompt is None
                and not (send and keep_original)
            )
            merged_prompt = (
                plan.merged.candidate_prompt if merged_rewrite and plan.merged is not None else None
            )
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
            sink: dict[str, Any] = {}
            with self._job_lock:
                self._enhancement_timing[context.job_id] = sink
            token = ENHANCEMENT_TIMING_SINK.set(sink)
            try:
                if merged_rewrite and merged_prompt is None:
                    result = EnhancementResult(
                        None,
                        {
                            "mode": enhancer.mode,
                            "origin": "merged_vlm",
                            "enhancement_status": "fallback",
                            "reason": (
                                MERGED_STATE_NOT_RESTORED
                                if plan.merged is None
                                else plan.merged.fallback_reason
                            ),
                        },
                    )
                else:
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
                        compose=compose if send or descriptions else None,
                        escalation_job_id=context.job_id,
                        allow_cloud=submission.allow_cloud and self._cloud_authorized,
                        media_authority=context.media_authority,
                        merged_candidate=merged_prompt if merged_rewrite else None,
                        merged_structured_only=(
                            True if self._merged is None else self._merged.structured_only
                        ),
                        merged_image_references=(
                            None
                            if not merged_rewrite or plan.merged is None
                            else plan.merged.candidate_image_references
                        ),
                        merged_writer_identity=(
                            ReaderIdentity(*_planner_identity(plan.ledger))
                            if merged_rewrite
                            else None
                        ),
                        merged_check_session=(
                            partial(
                                self._merged.candidate_session,
                                plan.merged,
                                job_id=context.job_id,
                                # Decision 929: planning precedes the ledger, so the check
                                # reserves the largest n the job may run with.
                                generation_candidates=context.submission.n_bound,
                            )
                            if merged_rewrite
                            and plan.merged is not None
                            and self._merged is not None
                            and not self._merged.structured_only
                            else None
                        ),
                    )
            finally:
                ENHANCEMENT_TIMING_SINK.reset(token)
            # Finished: the lineage carries the timing; only a cancelled call leaves the sink
            # for ``fallback_prompt``.
            with self._job_lock:
                self._enhancement_timing.pop(context.job_id, None)
            enhanced = result.enhanced_prompt
            lineage = dict(result.lineage)
            fallback_reason = lineage.get("reason")
            fallback_reason = fallback_reason if isinstance(fallback_reason, str) else None
            if enhanced is None and fallback_reason in ENHANCEMENT_OVERRUN_REASONS:
                # The enhancer ran out of time: the plain prompt is used, and the job is
                # capped so it can never end as a plain completion.
                caps.append(CAP_ENHANCEMENT_TIMEOUT)
            elif (
                enhanced is None
                and fallback_reason not in ENHANCEMENT_SKIPPED_REASONS
                and fallback_reason != ORIGINAL_WITH_REFERENCES
            ):
                # Fail closed (decisions 130, 375, E3): every other fallback, whatever its
                # reason, uses the plain prompt and caps the job, so it is delivered
                # ``unverified``, never as a pass. Only a deliberate skip is exempt.
                caps.append(CAP_ENHANCEMENT_UNAVAILABLE)
            shown = lineage.get("reference_images")
            if isinstance(shown, list):
                saw = tuple(range(1, len(shown) + 1))
            if send and enhanced is not None and lineage.get("composed_prompt_fits") is not True:
                send = False
                caps.append("roster_over_budget")
        candidate = enhanced if enhanced is not None else submission.prompt
        if enhanced is None and self._glossary is not None and not (send and keep_original):
            rendered = self._glossary.render_with_matches(submission.prompt)
            candidate = rendered.text
            lineage["glossary"] = {
                "sha256": self._glossary.sha256,
                "render_mode": self._glossary.render_mode,
                "match_count": len(rendered.matches),
            }
        if send or descriptions:
            refusal = prompt_budget_refusal(budget, compose(candidate), binding.identity, limit)
            if refusal is not None:
                send = False
                descriptions = ()
                description_text = ""
                caps.append("roster_over_budget")
                lineage["roster_refusal"] = refusal
        final = compose(candidate)
        # Evidence for a reader that recomputes the composition (the run preflight): the
        # references whose roster `final` carries, none when it is the bare candidate.
        lineage[ROSTER_LINEAGE_KEY] = roster_basis(
            references if send else (),
            binding.roster_style,
            descriptions,
        )
        # The plain or enhanced candidate is the last text no check covered: measure what the
        # generator receives, and fail the job when it would be truncated or rejected.
        lineage["prompt_budget"] = {
            **budget.evidence(),
            "generator_prompt_tokens": self._require_fit(budget, final),
        }
        if binding.openai is not None and binding.reference_limit:
            with self._job_lock:
                self._openai_references[context.job_id] = (
                    submission.sha256(),
                    references if send else (),
                )
        return PromptOutcome(
            generator_prompt=final,
            enhanced_prompt=enhanced,
            send_references=send,
            cap_reasons=tuple(caps),
            enhancer_saw=saw,
            lineage=lineage,
        )

    async def validate_prompt_reading(
        self,
        context: StageContext,
        plan: PlanOutcome,
        prompt: PromptOutcome,
        references: tuple[GenerationReferenceRecord, ...],
    ) -> bool:
        """Live and resumed model rewrites need the same receipt; replay never calls a reader."""
        if prompt.enhanced_prompt is None:
            return True
        if prompt.lineage.get("origin") == "caller":
            return prompt.enhanced_prompt == context.submission.enhanced_prompt
        if self._enhancer is None:
            return False
        roster = prompt.lineage.get("model_text_roster")
        if not isinstance(roster, (tuple, list)):
            return False
        full_roster = tuple(item.blob_id for item in references)
        actual = tuple(roster)
        if actual not in ((), full_roster) or (prompt.send_references and actual != full_roster):
            return False
        try:
            writer = (
                ReaderIdentity(*_planner_identity(plan.ledger))
                if prompt.lineage.get("origin") == "merged_vlm"
                else None
            )
        except StageFailureError:
            return False
        return self._enhancer.verify_model_text_reading(
            candidate=prompt.enhanced_prompt,
            lineage=prompt.lineage,
            roster=actual,
            request_sha256=hashlib.sha256(context.submission.prompt.encode("utf-8")).hexdigest(),
            allow_cloud=context.submission.allow_cloud is True,
            merged_writer=writer,
            original=context.submission.prompt,
        )

    async def generate_call(
        self,
        context: StageContext,
        call: GenerationCall,
        prompt: str,
        references: Sequence[bytes],
    ) -> GeneratedChunk:
        from .model_text_reader import ModelTextReadingError, require_model_text_promotions_active

        try:
            require_model_text_promotions_active()
        except ModelTextReadingError as error:
            raise StageReviewError(error.code) from None
        generator_id = context.submission.generator_id
        binding = self._binding(generator_id)
        # The orchestrator's enhancement-timeout fallback sends a prompt no stage measured.
        self._require_fit(await asyncio.to_thread(self._prompt_budget, binding), prompt)
        if binding.openai is not None:
            return await self._generate_openai(context, binding, call, prompt, references)
        if binding.gemini is not None:
            return await self._generate_hosted(context, binding, call, prompt, references)
        # Admission resolved a size for every local generator (``output_geometry``); a size
        # decided from the first sent reference (R3-GEN-SIZE-REF) replaces it.
        decided = context.output_geometry
        size = context.submission.size if decided is None else decided.size
        assert binding.request is not None and size is not None
        clients = self._clients.get(generator_id)
        if clients is None:
            clients = self._clients_factory(generator_id)
            self._clients[generator_id] = clients
        fields: dict[str, Any] = {"size": size, "n": call.n, "seed": call.seed}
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

    async def _generate_hosted(
        self,
        context: StageContext,
        binding: _Binding,
        call: GenerationCall,
        prompt: str,
        references: Sequence[bytes],
    ) -> GeneratedChunk:
        """One hosted request of ``call.n`` candidates; a failure keeps its precise cause."""

        if not context.submission.allow_cloud:
            raise GeneratorCallError("cloud_not_allowed")
        with self._job_lock:
            staged = self._cloud_references.get(context.job_id, ())
        # Only what was frozen with its rights may leave: the orchestrator's bytes must be
        # exactly the staged ones (an empty list sends nothing, whatever was staged).
        if references and tuple(item.data for item in staged) != tuple(references):
            raise GeneratorCallError("gemini_references_unbound")
        sent = staged if references else ()
        identity = binding.identity
        # The record exists before the request starts and is updated in place on every exit
        # (also a cancellation, which carries no payload), so a charged call is never lost.
        entry: dict[str, Any] = {
            "generator_kind": "gemini",
            "provider_id": identity["provider_id"],
            "model": identity["model"],
            "outcome": "dispatching",
            "failure": None,
            "request_status": None,
            "requested_calls": call.n,
            "reserved_calls": 0,
            "dispatched_calls": 0,
            "images_completed": 0,
            "provider_response_ids": [],
            "cloud_references": None,
            "seed_kind": "slot_index",
        }
        if context.cloud_record is not None:
            context.cloud_record(entry)
        progress = GeminiProgress()
        outcome = "interrupted"
        try:
            generator = await self._gemini_generator(binding.generator_id)
            delivery = await generator.generate(
                prompt,
                job_id=context.job_id,
                n=call.n,
                aspect_ratio=(
                    context.submission.aspect_ratio
                    if context.output_geometry is None
                    else context.output_geometry.aspect_ratio
                ),
                references=sent,
                progress=progress,
                allow_partial=True,
                deadline=context.deadline_monotonic,
                cancelled=context.cancelled,
            )
            outcome = "completed"
        except GeminiGeneratorError as error:
            outcome = "failed"
            entry["failure"] = error.reason
            entry["request_status"] = error.status
            raise GeneratorCallError(error.reason) from None
        finally:
            self._sync_cloud_entry(entry, progress, outcome)
            if outcome == "interrupted" and progress.completed and context.salvage is not None:
                context.salvage(
                    self._hosted_chunk(binding, call, progress, "generator_interrupted")
                )
        cloud = delivery["cloud"]
        failure = cloud["failure"]
        if failure is not None:
            entry["outcome"] = "partial"
            entry["failure"] = failure
            return self._hosted_chunk(binding, call, progress, failure)
        return GeneratedChunk(
            images=tuple(delivery["images"]),
            seeds=tuple(call.seed + slot for slot in cloud["slots"]),
            sha256s=tuple(delivery["image_sha256s"]),
            identity=dict(delivery["identity"]),
        )

    async def _openai_image_generator(self) -> OpenAIImageGenerator:
        """The one OpenAI generator of this composition, built on first use."""

        from image_correction.openai_image_backend import OpenAIImageError
        from image_correction.openai_image_generator import failure_code, openai_image_identity

        async with self._openai_lock:
            if self._openai_generator is None:
                if self._openai_factory is None or self._openai_image is None:
                    raise GeneratorCallError("generator_unavailable")
                try:
                    generator = await asyncio.to_thread(self._openai_factory)
                except OpenAIImageError as error:
                    raise GeneratorCallError(failure_code(error.code)) from None
                if generator.identity != openai_image_identity(self._openai_image):
                    raise GeneratorCallError("generator_identity_mismatch")
                self._openai_generator = generator
            return self._openai_generator

    def _openai_reference_request(
        self, context: StageContext, references: Sequence[bytes]
    ) -> ReferenceGenerationRequest:
        from image_correction.openai_image_backend import ImageCode
        from image_correction.openai_image_generator import ReferenceGenerationRequest, failure_code

        with self._job_lock:
            staged = self._openai_references.get(context.job_id)
        originals = tuple(references)
        if staged is None or staged[0] != context.submission.sha256():
            raise GeneratorCallError(failure_code(ImageCode.REFERENCE_JOB_UNBOUND))
        _, roster = staged
        if tuple(hashlib.sha256(data).hexdigest() for data in originals) != tuple(
            row.blob_id for row in roster
        ):
            raise GeneratorCallError(failure_code(ImageCode.REFERENCE_ORIGINAL_MISMATCH))
        users = tuple(row.blob_id for row in roster if is_user_reference(row))
        stores = tuple(row for row in roster if not is_user_reference(row))
        rights: tuple[ReferenceGrantRight, ...] = tuple(
            "user_approved" if is_user_reference(row) else "store_approved" for row in roster
        )

        def authorize() -> ImageCode | None:
            submission = context.submission
            if (
                self._cloud_authorized is not True
                or submission.allow_cloud is not True
                or submission.requested.allow_cloud is not True
            ):
                return ImageCode.USER_REFERENCE_CONSENT_REQUIRED if users else ImageCode.FORBIDDEN
            if (
                submission.requested.user_references != submission.user_references
                or users != tuple(row.sha256 for row in submission.user_references or ())
                or users != tuple(row.sha256 for row in context.user_references)
            ):
                return ImageCode.USER_REFERENCE_CONSENT_REQUIRED
            with self._job_lock:
                if self._openai_references.get(context.job_id) is not staged:
                    return ImageCode.REFERENCE_JOB_UNBOUND
                bindings = self._openai_store_bindings.get(context.job_id, frozenset())
            for row in stores:
                identity = (
                    row.record_id,
                    row.reference_asset_id,
                    row.reference_version_id,
                    row.blob_id,
                )
                if identity not in bindings or self.canvas_cloud_withhold_reason(context, row):
                    return ImageCode.STORE_REFERENCE_NOT_GRANTED
            return None

        refusal = authorize()
        if refusal is not None:
            raise GeneratorCallError(failure_code(refusal))
        return ReferenceGenerationRequest(originals, rights, authorize)

    async def _generate_openai(
        self,
        context: StageContext,
        binding: _Binding,
        call: GenerationCall,
        prompt: str,
        references: Sequence[bytes],
    ) -> GeneratedChunk:
        """``call.n`` paid OpenAI images. No other generator is tried after a failure."""

        from image_correction.openai_image_backend import ImageCode, OpenAIImageError
        from image_correction.openai_image_generator import OpenAIImageProgress, failure_code

        if context.submission.allow_cloud is not True:
            raise GeneratorCallError("cloud_not_allowed")
        service = binding.openai
        assert service is not None
        reference_request = None
        if references:
            if service.reference_generation_needs_source:
                raise GeneratorCallError(failure_code(ImageCode.REFERENCE_SOURCE_REQUIRED))
            if not binding.reference_limit:
                raise GeneratorCallError(failure_code(ImageCode.REFERENCES_UNSUPPORTED))
            reference_request = await run_non_abandonable_thread(
                self._openai_reference_request, context, references
            )
        elif context.submission.user_references:
            raise GeneratorCallError(failure_code(ImageCode.USER_REFERENCE_CONSENT_REQUIRED))
        geometry = context.output_geometry
        size = context.submission.size if geometry is None else geometry.size
        if size is None:
            # The reference-derived geometry of a hosted generator names a ratio only.
            generator_settings = self._settings.generators[binding.generator_id]
            assert isinstance(generator_settings, OpenAIImageGeneratorSettings)
            assert geometry is not None and geometry.aspect_ratio is not None
            size = generator_settings.output_geometry.aspect_sizes[geometry.aspect_ratio]
        entry: dict[str, Any] = {
            "generator_kind": "openai_image",
            "provider_id": binding.identity["provider_id"],
            "model": binding.identity["model"],
            "outcome": "dispatching",
            "failure": None,
            "requested_calls": call.n,
            "dispatched_calls": 0,
            "ledger_debits": 0,
            "images_completed": 0,
            "size": size,
            "candidates": [],
            "cloud_references": None,
            "seed_kind": "slot_index",
        }
        if context.cloud_record is not None:
            context.cloud_record(entry)
        progress = OpenAIImageProgress()
        outcome = "interrupted"
        failure: str | None = None

        def chunk(reason: str | None) -> GeneratedChunk:
            return GeneratedChunk(
                images=progress.images,
                seeds=tuple(call.seed + slot for slot in progress.slots),
                sha256s=tuple(item.evidence.candidate_sha256 for item in progress.completed),
                identity=dict(binding.identity),
                failure=reason,
            )

        try:
            generator = await self._openai_image_generator()
            await generator.generate(
                prompt,
                original_prompt=context.submission.prompt,
                n=call.n,
                size=size,
                progress=progress,
                deadline=context.deadline_monotonic,
                cancelled=context.cancelled if context.stopped is None else context.stopped,
                reference_request=reference_request,
            )
            outcome = "completed"
        except OpenAIImageError as error:
            failure = failure_code(error.code)
            outcome = "partial" if progress.completed else "failed"
        except GeneratorCallError as error:
            entry["failure"], outcome = error.code, "failed"
            raise
        finally:
            entry["outcome"] = outcome
            # What left for the provider, retries included. ``requested_calls`` counts the slots.
            entry["dispatched_calls"] = progress.dispatches
            entry["ledger_debits"] = progress.debits
            entry["images_completed"] = len(progress.completed)
            entry["candidates"] = progress.evidence()
            entry["cloud_references"] = progress.reference_evidence()
            if outcome == "interrupted" and progress.completed and context.salvage is not None:
                context.salvage(chunk("generator_interrupted"))
        entry["failure"] = failure
        if failure is not None and not progress.completed:
            raise GeneratorCallError(failure)
        return chunk(failure)

    @staticmethod
    def _sync_cloud_entry(entry: dict[str, Any], progress: GeminiProgress, outcome: str) -> None:
        """Copy the payload-free facts of the request so far into its job record entry."""

        entry["outcome"] = outcome
        entry["reserved_calls"] = progress.reserved_calls
        entry["dispatched_calls"] = progress.dispatched_calls
        entry["images_completed"] = len(progress.completed)
        entry["provider_response_ids"] = [
            progress.completed[slot][1] for slot in sorted(progress.completed)
        ]
        entry["cloud_references"] = progress.lineage

    @staticmethod
    def _hosted_chunk(
        binding: _Binding, call: GenerationCall, progress: GeminiProgress, failure: str
    ) -> GeneratedChunk:
        """The finished slots of a request that did not finish, as a partial chunk."""

        slots = sorted(progress.completed)
        images = tuple(progress.completed[slot][0] for slot in slots)
        return GeneratedChunk(
            images=images,
            seeds=tuple(call.seed + slot for slot in slots),
            sha256s=tuple(hashlib.sha256(image).hexdigest() for image in images),
            identity=dict(binding.identity),
            failure=failure,
        )

    async def remaining_cloud_calls(self, generator_id: str) -> int | None:
        """Advisory admission read of the durable generation call budget (see the pipeline)."""

        if self._binding(generator_id).openai is not None:
            try:
                return await (await self._openai_image_generator()).remaining_calls()
            except (GeneratorCallError, LedgerError):
                return None
        try:
            generator = await self._gemini_generator(generator_id)
        except GeminiGeneratorError:
            return None
        return await generator.remaining_calls()

    async def accept(
        self,
        context: StageContext,
        plan: PlanOutcome,
        *,
        candidates: tuple[GenerationCandidate, ...],
        references: tuple[GenerationReferenceItem, ...],
        cap_reasons: tuple[str, ...],
    ) -> GenerationAcceptanceResult:
        from .model_text_reader import ModelTextReadingError, require_model_text_promotions_active

        phase_deadline = min(
            context.deadline_monotonic, time.monotonic() + self._settings.verification_stage_seconds
        )

        try:
            require_model_text_promotions_active()
        except ModelTextReadingError as error:
            raise StageReviewError(error.code) from None
        source = self._verifier_source
        record = (
            None
            if source is None
            else self._verifier_records.setdefault(context.job_id, source.new_record())
        )
        provider_id = self._verifier_provider_id if record is None else record.provider_id
        provider_rule = configured_verifier_rule(provider_id)
        allow_cloud = context.submission.allow_cloud and self._cloud_authorized
        prompt_sha256 = plan.ledger.original_prompt_sha256
        refused: set[int] = set()
        openai_refusal = None
        if provider_id == PROVIDER_OPENAI:
            if references or context.submission.user_references:
                openai_refusal = "openai_verifier_references_unsupported"
            elif context.submission.input_image is not None:
                # An adopted edit source is not a candidate produced by a generation job.
                openai_refusal = "openai_verifier_job_binding"
            elif isinstance(
                source, OpenAIGenerationVerifierSource
            ) and not source.admits_candidates(len(candidates)):
                openai_refusal = "openai_verifier_candidate_allowance"
        if provider_rule is None or openai_refusal is not None:
            refused.update(candidate.index for candidate in candidates)
        elif provider_rule.cloud:
            references_bound = all(
                isinstance(item.image, ImagePayload)
                and hashlib.sha256(item.image.data).hexdigest() == item.image.descriptor.sha256
                for item in references
            )
            reference_digests = tuple(item.image.descriptor.sha256 for item in references)
            if (
                source is None
                or not allow_cloud
                or not references_bound
                or not external_media_permitted(
                    context.media_authority,
                    job_id=context.job_id,
                    prompt_sha256=prompt_sha256,
                    references=reference_digests,
                )
            ):
                refused.update(candidate.index for candidate in candidates)
            else:
                for candidate in candidates:
                    if (
                        hashlib.sha256(candidate.image.data).hexdigest()
                        != candidate.expected_sha256
                        or candidate.image.descriptor.sha256 != candidate.expected_sha256
                        or not external_media_permitted(
                            context.media_authority,
                            job_id=context.job_id,
                            prompt_sha256=prompt_sha256,
                            references=(),
                            candidate=candidate.expected_sha256,
                        )
                    ):
                        refused.add(candidate.index)
        comparisons = _edit_comparisons(
            context,
            plan.ledger,
            candidates,
            context.edit_request_max_image_pixels,
            verifier_provider_id=provider_id,
        )
        acceptance = self._settings.acceptance
        try:
            dino = self._dino_factory()
        except DinoIdentityClientError as error:
            dino = FailedDinoClient(error.code)
        except Exception:
            dino = FailedDinoClient("client_setup_failed")
        requests: dict[str, GenerationVerificationRequest] | None = None
        session: AbstractAsyncContextManager[GenerationVerifier]
        if len(refused) == len(candidates):
            reason = openai_refusal or CLOUD_MEDIA_NOT_AUTHORIZED
            if record is not None:
                record.refusal = reason
            session = nullcontext(RefusedGenerationVerifier(reason, "Cloud media was refused."))
        elif isinstance(source, OpenAIGenerationVerifierSource) and record is not None:
            session = source.session(
                job_id=context.job_id,
                allow_cloud=allow_cloud,
                original_prompt_sha256=prompt_sha256,
                record=record,
                candidate_sha256s={
                    candidate_request_id(context.job_id, candidate.index): candidate.expected_sha256
                    for candidate in candidates
                    if candidate.index not in refused
                },
                is_active=lambda: not context.cancelled(),
            )
        elif (
            isinstance(source, NamedClaudeGenerationVerifierSource | GeminiGenerationVerifierSource)
            and record is not None
        ):
            requests = {}
            verification_skipped = (
                not is_trusted_generation_ledger(plan.ledger)
                or plan.ledger.enhanced_prompt_id is not None
            )
            if not verification_skipped:
                for candidate in candidates:
                    if candidate.index in refused:
                        continue
                    request = build_generation_verification_request(
                        job_id=context.job_id,
                        candidate=candidate,
                        ledger=plan.ledger,
                        original_prompt=context.submission.prompt,
                        references=references,
                        comparisons=comparisons,
                        planner_provider_id=plan.planner_provider_id,
                        planner_model_id=plan.planner_model_id,
                        allow_cloud=allow_cloud,
                        predicates=acceptance.predicate_negatives == "predicate",
                        scoped_counts=(
                            self._count_gate is not None and self._count_gate.scoped_counts
                        ),
                    )
                    requests[request.request_id] = request
            common: GenerationVerifierSession = {
                "job_id": context.job_id,
                "allow_cloud": allow_cloud,
                "original_prompt_sha256": plan.ledger.original_prompt_sha256,
                "record": record,
            }
            if isinstance(source, GeminiGenerationVerifierSource):
                session = source.session(
                    **common,
                    expected_requests=requests,
                    verification_skipped=verification_skipped,
                    is_active=lambda: not context.cancelled(),
                    # An adopted source of a typed edit is not a generated candidate, whatever
                    # its prompt is registered as.
                    job_mode="edit" if context.submission.input_image is not None else "generate",
                )
            else:
                session = source.session(
                    **common,
                    expected_requests=requests,
                    verification_skipped=verification_skipped,
                )
        elif source is not None and record is not None:
            session = source.session(
                job_id=context.job_id,
                allow_cloud=allow_cloud,
                original_prompt_sha256=plan.ledger.original_prompt_sha256,
                record=record,
            )
        else:
            session = nullcontext(self._verifier)

        async def read_count(
            request: GenerationVerificationRequest, rich_request_id: str
        ) -> GenerationVerificationReport | None:
            if record is None:
                return None
            return await self._read_count_projection(
                context, record, request, rich_request_id, phase_deadline
            )

        async with session as verifier:
            return await accept_generation_candidates(
                job_id=context.job_id,
                ledger=plan.ledger,
                original_prompt=context.submission.prompt,
                candidates=candidates,
                references=references,
                cap_reasons=cap_reasons,
                settings=acceptance,
                verifier=verifier,
                judge=self._identity_judge(context, plan, candidates),
                dino_client=dino,
                planner_provider_id=plan.planner_provider_id,
                planner_model_id=plan.planner_model_id,
                max_identity_references_per_call=acceptance.max_identity_references_per_call,
                max_identity_extra_calls=acceptance.max_identity_extra_calls,
                allow_cloud=allow_cloud,
                deadline_monotonic=context.deadline_monotonic,
                count_gate=self._count_gate,
                verification_requests=requests,
                comparisons=comparisons,
                second_look=self._second_look_stage(
                    candidates_generated_here=context.candidates_generated_here
                ),
                leak_readers=self._leak_readers,
                cloud_authorized=self._cloud_authorized,
                extra_reference_images=context.extra_reference_images,
                reference_concepts=() if plan.merged is None else plan.merged.concepts,
                reference_ocr_cache=context.reference_ocr_cache,
                media_authority=context.media_authority,
                verification_media_refused=refused,
                source_text=context.source_text,
                count_reader=read_count if self._count_projection is not None else None,
            )

    async def _read_count_projection(
        self,
        context: StageContext,
        record: VerifierJobRecord,
        request: GenerationVerificationRequest,
        rich_request_id: str,
        phase_deadline: float,
    ) -> GenerationVerificationReport | None:
        from image_correction.generation_count_projection import require_blind_generation_count

        settings = self._count_projection
        source = self._count_projection_source
        timeout = self._count_projection_timeout
        if settings is None or source is None or timeout is None or not settings.max_calls_per_job:
            return None
        if (
            record.count_projection is not None
            or context.job_id in self._count_projection_resumed
            or context.cancelled()
            or context.submission.input_image is not None
            or time.monotonic() + timeout > phase_deadline
            or (
                self._count_projection_media is not None
                and not self._count_projection_media(request.candidate)
            )
            or (context.stopped is not None and await run_non_abandonable_thread(context.stopped))
        ):
            return None
        require_blind_generation_count(request)
        projected_record = source.new_record()
        if projected_record.provider_id != settings.provider_id:
            return None
        # Claim the one slot synchronously before any provider or ledger work.
        if record.count_projection is not None:
            return None
        evidence: dict[str, Any] = {
            "request_id": request.request_id,
            "rich_request_id": rich_request_id,
            "status": "unverified",
        }
        record.count_projection = evidence
        common: GenerationVerifierSession = {
            "job_id": context.job_id,
            "allow_cloud": request.allow_cloud,
            "original_prompt_sha256": generation_prompt_sha256(request.original_prompt),
            "record": projected_record,
        }
        session: AbstractAsyncContextManager[GenerationVerifier]

        def is_active() -> bool:
            return not context.cancelled() and (context.stopped is None or not context.stopped())

        if isinstance(source, OpenAIGenerationVerifierSource):
            session = source.session(
                **common,
                candidate_sha256s={request.request_id: request.candidate.descriptor.sha256},
                is_active=is_active,
            )
        elif isinstance(source, NamedClaudeGenerationVerifierSource):
            session = source.session(
                **common,
                expected_requests={request.request_id: request},
                exact_candidate=True,
                is_active=is_active,
            )
        else:
            session = source.session(**common)
        try:
            deadline = time.monotonic() + timeout
            if deadline > phase_deadline or not await run_non_abandonable_thread(is_active):
                return None
            async with session as verifier:
                answer = await verifier.verify_generation_live(request, deadline_monotonic=deadline)
            if (
                context.cancelled()
                or time.monotonic() > deadline
                or (
                    context.stopped is not None
                    and await run_non_abandonable_thread(context.stopped)
                )
            ):
                return None
            evidence["report"] = answer.model_dump(mode="json")
            evidence["status"] = "answered"
            return answer
        except VisualVerifierError as error:
            evidence["reason"] = error.code
            return None
        finally:
            evidence["verifier"] = projected_record.as_record()
            projected_record.release()

    def _identity_judge(
        self, context: Any, plan: Any, candidates: Sequence[GenerationCandidate]
    ) -> JudgeCallable | None:
        """Decision 950: the job's identity judge, bound to its admission inputs and deadline
        (the plain ``judge`` when no route was composed)."""

        route = self._identity_route
        if route is None:
            return self._judge
        deadline = context.deadline_monotonic
        return route.bind(
            job_id=context.job_id,
            allow_cloud=context.submission.allow_cloud and self._cloud_authorized,
            original_prompt_sha256=plan.ledger.original_prompt_sha256,
            remaining_seconds=None if deadline is None else lambda: deadline - time.monotonic(),
            media_authority=context.media_authority,
            cancelled=context.cancelled if route.settings.provider_id == PROVIDER_OPENAI else None,
            candidate_sha256s=(
                {
                    candidate_request_id(context.job_id, candidate.index): candidate.expected_sha256
                    for candidate in candidates
                }
                if route.settings.provider_id == PROVIDER_OPENAI
                else None
            ),
            candidates_generated_here=context.candidates_generated_here,
        )

    def _second_look_stage(
        self, *, candidates_generated_here: bool = False
    ) -> SecondLookStage | None:
        """Decision 945: the second look rides the reference verifier's provider, role and window
        (``reference_verification.provider_id``); ``None`` while the profile has it off."""

        settings = self._settings.retrieval.reference_verification.second_look
        if settings.mode != "on":
            return None
        provider = self._settings.retrieval.reference_verification.provider_id
        admission = self._reference_admission
        if provider == PROVIDER_OPENAI and not candidates_generated_here:
            admission = _refuse_openai_second_look_job_binding
        return SecondLookStage(
            settings,
            self._reference_verifier,
            admission,
            budgets=self._second_look_budgets,
            backend=self._reference_backend,
            provider_id=provider,
            wall_end=time.monotonic() + self._settings.verification_stage_seconds,
        )

    def verifier_record(self, job_id: str) -> Mapping[str, Any] | None:
        """The verifier identity and call counts of the job so far (``job.json`` evidence)."""

        record = self._verifier_records.get(job_id)
        return None if record is None else record.as_record()

    async def resume_job(self, job_id: str) -> None:
        """A restart resumes ``job_id`` (decision 246 b): the Claude calls the crash left in
        flight stop counting against its per-job cap (the day count is unchanged). Hosted
        generation needs nothing here: its calls are never re-sent."""

        if self._count_projection is not None:
            self._count_projection_resumed.add(job_id)
        if self._resume_job is not None:
            await self._resume_job(job_id)

    async def release(self, job_id: str) -> None:
        """Drop the job's cloud material and drain the enhancer's cancellation cleanup (a
        managed VLM lease) after a job."""

        with self._job_lock:
            self._rights.pop(job_id, None)
            self._cloud_references.pop(job_id, None)
            self._openai_references.pop(job_id, None)
            self._openai_store_bindings.pop(job_id, None)
            self._enhancement_timing.pop(job_id, None)
            verifier_record = self._verifier_records.pop(job_id, None)
            self._count_projection_resumed.discard(job_id)
            self._second_look_budgets.pop(job_id, None)
            if self._identity_route is not None:
                self._identity_route.release(job_id)
            self._concept_records.pop(job_id, None)
            self._planner_calls_in_flight.discard(job_id)
            if verifier_record is not None:
                verifier_record.release()
        if self._enhancer is not None:
            await self._enhancer.close()
        if self._concept_stage is not None:
            await self._concept_stage.close()

    async def aclose(self) -> None:
        try:
            for clients in self._clients.values():
                await clients.aclose()
            self._clients.clear()
            if self._enhancer is not None:
                await self._enhancer.close()
            if self._concept_stage is not None:
                await self._concept_stage.close()
        finally:
            if self._verifier_close is not None:
                await run_non_abandonable_thread(self._verifier_close)


def merged_generation_step(
    settings: Any, requirement_runtime: Any, enhancer: PromptEnhancer | None
) -> MergedGenerationStep | None:
    """The merged step of a ``merged_vlm.mode: on`` profile, else None (planner and enhancer).

    The correction host's merged service uses the configured planner lease. Reference retrieval
    runs after intent reading. ``structured_then_vlm`` needs an enhancer for its checking call.
    """

    merged = settings.merged_vlm
    if merged is None or merged.mode != "on":
        return None
    service = getattr(requirement_runtime, "merged_service", None)
    if service is None:
        raise ValueError(
            "merged_vlm.mode on needs the requirement runtime to compose the merged service"
        )
    if merged.candidate_check == "structured_then_vlm":
        if enhancer is None:
            raise ValueError(
                "merged_vlm.candidate_check structured_then_vlm needs a configured prompt enhancer"
            )
        service.require_text_route()
    return MergedGenerationStep(
        service=service,
        candidate_check=merged.candidate_check,
        leak_min_span_bytes=merged.reference_leak_min_span_bytes,
    )


def build_production_stages(
    resolved: ResolvedRuntimeSettings, *, requirement_runtime: Any
) -> ProductionGenerationStages:
    """Compose the configured services for the orchestrator without starting anything.

    ``requirement_runtime`` is the correction host's ``RequirementAuditRuntime``: its planner
    and its managed Qwen pool are shared, so one managed VLM serves every stage. Clients
    connect per call; the generator clients are built on first use of their generator.
    """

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
    from image_correction.qwen_client import (
        managed_qwen_client_pool_from_settings,
        qwen_client_from_settings,
    )
    from image_correction.visual_composition import (
        QwenVisualVerifierTransport,
        visual_verifier_settings_from_runtime,
    )
    from image_correction.vlm_backends import local_backend_override
    from image_correction.vlm_selection import connection_payload, identity_digest, role_settings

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
            resolved,
            managed_clients=managed,
            generation=pipeline.enhancement,
            model_text_reader=requirement_runtime.model_text_reader,
        )
    )
    merged_step = merged_generation_step(settings, requirement_runtime, enhancer)
    vision = settings.require_vision()
    # R3-GEN-VERIFIER-SELECT: the profile's ``verification.provider_id`` picks the one route;
    # there is no implicit selection and no fallback to the other.
    # Allowlist dispatch (R3-VLM-NEUTRAL R0): a provider the table does not name composes nothing,
    # so it can never fall into the local Qwen branch below by not being Claude.
    selection = settings.generation_verification
    provider_rule = configured_verifier_rule(selection.provider_id)
    if provider_rule is None:
        raise StageFailureError("verifier_provider_unsupported")
    cloud_verifier = provider_rule.cloud

    def local_context(
        stage: Literal["verification", "audit"],
        role: str | None = None,
        *,
        member_index: int | None = None,
    ) -> Callable[[], Any]:
        def context() -> Any:
            override = (
                None
                if role is None
                else local_backend_override(settings, role, stage, member_index=member_index)
            )
            role_kwargs: dict[str, Any] = {} if override is None else {"backend_role": override}
            if override is not None and member_index is not None:
                role_kwargs["member_index"] = member_index
            active_vision = (
                vision
                if stage == "verification" and override is None
                else role_settings(resolved, stage, **role_kwargs).settings.require_vision()
            )
            if active_vision.deployment_mode == "managed_local":
                if managed is None:
                    raise StageFailureError("managed_pool_missing")
                return managed.lease_factory(stage, **role_kwargs)()
            return qwen_client_from_settings(resolved, stage=stage, **role_kwargs)

        return context

    verification_context = local_context("verification")

    verifier: GenerationVerifier
    verifier_source: GenerationVerifierSource
    transport: QwenVisualVerifierTransport | None = None
    if settings.named_generation_verification is not None:
        verifier = RefusedGenerationVerifier(
            "generation_verifier_not_local", "Named Claude verification has no local fallback."
        )
        verifier_source = NamedClaudeGenerationVerifierSource(
            resolved, ledger=getattr(requirement_runtime, "claude_call_ledger", None)
        )
    elif selection.provider_id == PROVIDER_OPENAI:
        verifier = RefusedGenerationVerifier(
            "generation_verifier_not_local", "OpenAI verification needs its bound job."
        )
        verifier_source = OpenAIGenerationVerifierSource(
            resolved,
            visual_verifier_settings_from_runtime(
                settings, selection=selection, verifier_role="generation_verifier"
            ),
        )
    elif selection.provider_id == PROVIDER_GEMINI:
        verifier = RefusedGenerationVerifier(
            "generation_verifier_not_local", "Gemini verification needs its bound job."
        )
        verifier_source = GeminiGenerationVerifierSource(resolved)
    elif cloud_verifier:
        verifier = RefusedGenerationVerifier(
            "generation_verifier_not_local", "The arm verifier has no local verifier."
        )
        verifier_source = claude_arm_verifier_source_from_settings(
            resolved, ledger=getattr(requirement_runtime, "claude_call_ledger", None)
        )
    else:
        qwen_settings = visual_verifier_settings_from_runtime(
            settings, selection=selection, verifier_role="generation_verifier"
        )
        generation_context = verification_context
        owned_clients = None
        backend = bound_backend(settings, "generation_verifier")
        if backend is not None and backend.connection != "vision":
            selected = role_settings(resolved, "verification", backend_role="generation_verifier")
            generation_vision = selected.settings.require_vision()
            if generation_vision.deployment_mode == "managed_local":
                pool = managed
                if pool is None or pool.connection_digest != identity_digest(
                    connection_payload(generation_vision)
                ):
                    owned_clients = managed_qwen_client_pool_from_settings(
                        resolved, stage="verification", backend_role="generation_verifier"
                    )
                    pool = owned_clients
                generation_context = pool.lease_factory(
                    "verification", backend_role="generation_verifier"
                )
            else:

                def external_generation_context() -> Any:
                    return qwen_client_from_settings(
                        resolved, stage="verification", backend_role="generation_verifier"
                    )

                generation_context = external_generation_context
        transport = QwenVisualVerifierTransport(
            client_context=generation_context,
            expected_model_id=qwen_settings.verifier_model_id,
            owned_clients=owned_clients,
        )
        verifier = VisualVerifier(resolved.project_paths.root, qwen_settings, transport)
        verifier_source = LocalGenerationVerifierSource(
            verifier,
            provider_id=qwen_settings.verifier_provider_id,
            model_id=qwen_settings.verifier_model_id,
            attesting_providers=selection.attesting_providers,
            transfers=transport.image_transfers,
        )
    from image_correction.generation_count_reader import active_projection

    projection = active_projection(settings)
    count_block = settings.count_verification
    if (
        count_block is None
        or count_block.generation is None
        or count_block.generation.use != "attest"
    ):
        projection = None
    projection_source = verifier_source
    projection_media: Callable[[ImagePayload], bool] | None = None
    if projection is not None and projection.provider_id == PROVIDER_LOCAL:
        from image_correction.generation_count_projection import local_count_candidate_fits

        projection_media = partial(
            local_count_candidate_fits, vision=settings.local_verifier_vision("generation_verifier")
        )
    if projection is not None and projection.provider_id == PROVIDER_OPENAI:
        projection_source = OpenAIGenerationVerifierSource(
            resolved,
            visual_verifier_settings_from_runtime(
                settings, selection=selection, verifier_role="generation_verifier"
            ),
            projection=True,
        )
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

    concept_stage = concept_selection_stage_from_settings(
        resolved,
        ledger=getattr(requirement_runtime, "claude_call_ledger", None),
        managed_clients=managed,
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

    def prompt_budgets(generator_id: str) -> PromptBudget:
        generator = pipeline.generators[generator_id]
        if isinstance(generator, GeminiGeneratorSettings):
            return GeminiCharacterBudget(generator, gemini_generator_identity(generator))
        if isinstance(generator, OpenAIImageGeneratorSettings):
            block = settings.openai_image
            if block is None:
                raise StageFailureError("generator_unavailable")
            from image_correction.openai_image_generator import openai_image_identity

            return OpenAIImageCharacterBudget(block.max_prompt_chars, openai_image_identity(block))
        if not isinstance(generator, GeneratorSettings):
            raise StageFailureError("generator_unavailable")
        return build_generator_budget(resolved.project_paths, generator)

    reference_verifier, reference_admission = reference_verifier_from_settings(
        resolved,
        local_context=local_context(
            retrieval.reference_verification.vlm_stage, "reference_verifier"
        ),
        ledger=getattr(requirement_runtime, "claude_call_ledger", None),
    )
    from image_correction.requirement_runtime import configured_store_transfer_policy

    identity_route = identity_judge_route_from_settings(
        resolved,
        stage_contexts={
            "verification": local_context("verification", "identity_judge"),
            "audit": local_context("audit", "identity_judge"),
        },
        ledger=getattr(requirement_runtime, "claude_call_ledger", None),
    )

    def openai_generator() -> OpenAIImageGenerator:
        from image_correction.openai_image_backend import OpenAIImageBackend
        from image_correction.openai_image_generator import OpenAIImageGenerator

        return OpenAIImageGenerator(OpenAIImageBackend.shared(settings, resolved.project_paths))

    return ProductionGenerationStages(
        settings=pipeline,
        transfer_reader_policy=configured_store_transfer_policy(resolved, index=False),
        transfer_window_check=store_transfer_window_check(resolved),
        planner_settings=planner_settings,
        planner=requirement_runtime.planner,
        enhancer=enhancer,
        merged=merged_step,
        merged_edit_target=getattr(requirement_runtime, "merged_edit_target", None),
        clients=clients,
        retrieval_client_factory=retrieval_client,
        verifier=verifier,
        # Decision 950: the identity judge is the configured route (``identity_route``).
        judge=None,
        identity_route=identity_route,
        dino_factory=lambda: dino_identity_client_from_settings(resolved),
        prompt_budgets=prompt_budgets,
        gemini=lambda generator_id: GeminiGenerator.from_resolved(
            resolved, generator_id=generator_id
        ),
        openai_image=settings.openai_image,
        openai=openai_generator,
        openai_reference_qualified=(
            settings.openai_image is not None
            and settings.openai_image.reference_generation_qualified(resolved.project_paths)
        ),
        verifier_source=verifier_source,
        resume_job=_claude_resume_hook(resolved),
        reference_verifier=reference_verifier,
        reference_backend=bound_backend(settings, "reference_verifier"),
        reference_admission=reference_admission,
        count_gate=generation_count_gate(resolved, source=verifier_source),
        count_projection=projection,
        count_projection_source=projection_source if projection is not None else None,
        count_projection_timeout=selection.timeout_seconds if projection is not None else None,
        count_projection_media=projection_media,
        concept_stage=concept_stage,
        second_reader=getattr(requirement_runtime, "second_reader", None),
        second_reader_identity=getattr(requirement_runtime, "second_reader_identity", None),
        image_reader=getattr(requirement_runtime, "image_reader", None),
        image_reader_identity=getattr(requirement_runtime, "image_reader_identity", None),
        count_reader_capture=getattr(requirement_runtime, "count_reader_capture", None),
        glossary=getattr(resolved, "glossary", None),
        model_memory=model_memory_stage_from_settings(
            resolved,
            stage_contexts={},
            member_contexts={
                index: local_context(confirmer.vlm_stage, "model_memory", member_index=index)
                for index, confirmer in enumerate(pipeline.model_memory_pass.confirmers)
                if confirmer.provider_id == PROVIDER_LOCAL and confirmer.vlm_stage is not None
            },
            ledger=getattr(requirement_runtime, "claude_call_ledger", None),
        ),
        leak_readers=(
            (lambda: text_readers_from_settings(resolved))
            if settings.text_verification is not None and settings.text_verification.readers
            else None
        ),
        cloud_authorized=settings.policy.allow_cloud,
        verifier_close=None if transport is None else transport.close,
    )


def model_memory_stage_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    stage_contexts: Mapping[str, Callable[[], Any]],
    ledger: ClaudeCallLedger | None,
    member_contexts: Mapping[int, Callable[[], Any]] | None = None,
) -> ModelMemoryStage | None:
    """The confirmers of a profile whose ``model_memory_pass.mode`` is ``on`` (decision 514).

    None when the block is absent or ``off``: nothing is composed, read or sent. An allowlist on
    the provider id: ``local`` leases the stage client the confirmer names (``vlm_stage``);
    ``claude`` composes the metered arm verifier under its own ledger role
    (``model_memory_confirm``) and the admission rule of the arm; ``gemini`` composes the Gemini
    verifier of its ``model_memory`` stage (decision 555, 1B) with the admission rule of the
    pinned job list; anything else is refused by name, never served by another family. Inert: no
    credential is read and nothing is sent here.
    """

    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.claude_reference_verifier import (
        MODEL_MEMORY_CALL_PREFIX,
        claude_reference_verifier_from_settings,
    )

    pipeline = resolved.settings.generation_pipeline
    block = None if pipeline is None else pipeline.model_memory_pass
    if block is None or block.mode != "on":
        return None
    handles: list[ConfirmerHandle] = []
    for index, confirmer in enumerate(block.confirmers):
        if confirmer.provider_id == PROVIDER_LOCAL:
            context = (
                stage_contexts.get(confirmer.vlm_stage or "")
                if member_contexts is None
                else member_contexts.get(index)
            )
            if context is None:
                raise ClaudeSetupError(
                    f"vlm_provider_unavailable: no local VLM stage {confirmer.vlm_stage!r}"
                )
            handles.append(
                ConfirmerHandle(
                    confirmer.provider_id,
                    confirmer.model_id,
                    qwen_reference_verifier(context),
                    None,
                    confirmer.timeout_seconds,
                )
            )
        elif confirmer.provider_id == PROVIDER_CLAUDE:
            verifier = claude_reference_verifier_from_settings(
                resolved,
                ledger=ledger,
                role=CLAUDE_MODEL_MEMORY_ROLE,
                call_prefix=MODEL_MEMORY_CALL_PREFIX,
                candidate_image=True,
            )
            handles.append(
                ConfirmerHandle(
                    confirmer.provider_id,
                    confirmer.model_id,
                    verifier,
                    verifier.admission_refusal,
                    confirmer.timeout_seconds,
                )
            )
        elif confirmer.provider_id == PROVIDER_GEMINI:
            # Lazy: the Gemini provider imports the SDK, so only a gemini profile pays for it.
            from image_correction.gemini_generation_verifiers import (
                gemini_generation_verifier_from_settings,
            )
            from image_correction.gemini_vlm_settings import GEMINI_MODEL_MEMORY_STAGE

            # At most one Gemini confirmer exists (its model id is the window's), so its calls are
            # one per cell: the pass's per-job limit divided over the confirmers (validated >= 1).
            share = (
                None
                if block.max_calls_per_job is None
                else block.max_calls_per_job // len(block.confirmers)
            )
            gemini = gemini_generation_verifier_from_settings(
                resolved, stage=GEMINI_MODEL_MEMORY_STAGE, role_cap=share
            )
            handles.append(
                ConfirmerHandle(
                    confirmer.provider_id,
                    confirmer.model_id,
                    gemini,
                    gemini.admission_refusal,
                    confirmer.timeout_seconds,
                )
            )
        elif confirmer.provider_id == PROVIDER_OPENAI:
            from image_correction.openai_audit_enhancement import role_provider
            from image_correction.openai_vlm_settings import MODEL_MEMORY_STAGE

            share = (
                None
                if block.max_calls_per_job is None
                else block.max_calls_per_job // len(block.confirmers)
            )
            openai = OpenAIModelMemoryVerifier(
                role_provider(resolved, MODEL_MEMORY_STAGE, "generate", member_index=index), share
            )
            handles.append(
                ConfirmerHandle(
                    confirmer.provider_id,
                    confirmer.model_id,
                    openai,
                    openai.admission_refusal,
                    confirmer.timeout_seconds,
                )
            )
        else:
            raise ClaudeSetupError(
                f"vlm_provider_unavailable: model_memory_pass confirmer {confirmer.provider_id!r} "
                "has no adapter in this build"
            )
    return ModelMemoryStage(
        handles,
        StageLimits(
            block.min_confirmers,
            block.require_distinct_providers,
            block.max_calls_per_job,
            block.stage_seconds,
            block.max_image_pixels,
            block.max_image_bytes,
        ),
    )


def reference_verifier_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    local_context: Callable[[], Any],
    ledger: ClaudeCallLedger | None,
) -> tuple[ReferenceVerifyCallable, Callable[..., str | None] | None]:
    """The reference verifier the profile's ``reference_verification.provider_id`` names, and its
    admission rule (R3-REFVERIFY-B, decisions 454, 457, 477).

    An allowlist on the provider id: ``local`` leases the stage client (``local_context``) and
    has no admission rule; ``claude`` composes the metered arm verifier (the Claude profile, the
    shared ledger, the arm window and its manifest; it refuses a job that forbids cloud use or is
    not registered); ``gemini`` and ``openai`` compose the verifier of their own window. Any other
    id composes nothing and is refused by name, never served by the other family. With the check
    ``off`` nothing cloud is composed. Inert: nothing is sent and no credential is read here.
    """

    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.claude_reference_verifier import claude_reference_verifier_from_settings

    pipeline = resolved.settings.generation_pipeline
    if pipeline is None:
        raise ClaudeSetupError("the reference verifier needs the generation pipeline profile")
    check = pipeline.retrieval.reference_verification
    if check.mode == "off":
        return qwen_reference_verifier(local_context), None
    if check.provider_id in (
        PROVIDER_LOCAL,
        PROVIDER_CLAUDE,
        PROVIDER_GEMINI,
        PROVIDER_OPENAI,
    ) and not verifier_may_attest(
        check.provider_id, resolved.settings.verification.attesting_providers
    ):
        # Decision 537, defence in depth beside the loader: an unlisted provider's reference
        # verdict would admit or drop references without being an attester.
        raise ClaudeSetupError(
            f"reference_verifier_not_listed: reference_verification.provider_id "
            f"{check.provider_id!r} is not in verification.attesting_providers"
        )
    if check.provider_id == PROVIDER_LOCAL:
        return qwen_reference_verifier(local_context), None
    if check.provider_id == PROVIDER_CLAUDE:
        verifier = claude_reference_verifier_from_settings(resolved, ledger=ledger)
        return verifier, verifier.admission_refusal
    if check.provider_id == PROVIDER_GEMINI:
        # Lazy: the Gemini provider imports the SDK, so only a gemini profile pays for it.
        from image_correction.gemini_generation_verifiers import (
            gemini_generation_verifier_from_settings,
        )
        from image_correction.gemini_vlm_settings import GEMINI_REFERENCE_VERIFY_STAGE

        gemini = gemini_generation_verifier_from_settings(
            resolved,
            stage=GEMINI_REFERENCE_VERIFY_STAGE,
            role_cap=pipeline.reference_role_calls(PROVIDER_GEMINI),
        )
        return gemini, gemini.admission_refusal
    if check.provider_id == PROVIDER_OPENAI:
        # Lazy: the OpenAI transport imports its SDK, so only an openai profile pays for it.
        from image_correction.openai_reference_verifier import (
            openai_reference_verifier_from_settings,
        )

        openai = openai_reference_verifier_from_settings(resolved)
        return openai, openai.admission_refusal
    raise ClaudeSetupError(
        f"vlm_provider_unavailable: reference_verification.provider_id {check.provider_id!r} "
        "has no adapter in this build"
    )


def identity_judge_route_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    stage_contexts: Mapping[str, Callable[[], Any]],
    ledger: ClaudeCallLedger | None,
) -> IdentityJudgeRoute:
    """The identity judge the profile's ``acceptance.identity_judge.provider_id`` names (decision
    950, R-261).

    An allowlist on the provider id: ``local`` leases the stage client ``vlm_stage`` through the
    same inline judgement every earlier profile ran, with no admission rule; ``claude`` composes
    the metered reference verifier (the arm or named window granting ``reference_verify_primary``,
    its manifest and ledger); ``gemini`` the Gemini ``reference_verify`` stage of the
    ``gemini_vlm`` window. OpenAI books the generation-only identity role in its own window.
    A cloud provider the profile does not list in
    ``verification.attesting_providers`` is refused (decision 537, beside the loader). Any other
    id composes nothing and is refused by name, never served by another family. Inert: nothing is
    sent and no credential is read here.
    """

    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.claude_reference_verifier import claude_reference_verifier_from_settings

    pipeline = resolved.settings.generation_pipeline
    if pipeline is None:
        raise ClaudeSetupError("the identity judge needs the generation pipeline profile")
    settings = pipeline.acceptance.identity_judge
    backend = bound_backend(resolved.settings, "identity_judge")
    if getattr(pipeline, "enabled", False) and backend is None:
        raise ClaudeSetupError("vlm_role_backend_missing: identity_judge")
    provider = settings.provider_id
    if provider == PROVIDER_LOCAL:
        context = stage_contexts.get(settings.vlm_stage or "")
        if context is None:
            raise ClaudeSetupError(
                f"vlm_provider_unavailable: no local VLM stage {settings.vlm_stage!r}"
            )
        return IdentityJudgeRoute(
            settings,
            local_identity_call(context, stage=settings.vlm_stage or "audit"),
            backend=backend,
        )
    if provider in (PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_OPENAI) and not verifier_may_attest(
        provider, resolved.settings.verification.attesting_providers
    ):
        raise ClaudeSetupError(
            f"identity_judge_not_listed: identity_judge.provider_id {provider!r} is not in "
            "verification.attesting_providers"
        )
    if provider == PROVIDER_CLAUDE:
        verifier = claude_reference_verifier_from_settings(resolved, ledger=ledger)
        if verifier.model_id != settings.model_id:
            raise ClaudeSetupError("identity_judge.model_id is not the Claude escalation model")
        return IdentityJudgeRoute(settings, verifier, verifier.admission_refusal, backend=backend)
    if provider == PROVIDER_GEMINI:
        # Lazy: the Gemini provider imports the SDK, so only a gemini profile pays for it.
        from image_correction.gemini_generation_verifiers import (
            gemini_generation_verifier_from_settings,
        )
        from image_correction.gemini_vlm_settings import GEMINI_REFERENCE_VERIFY_STAGE

        gemini = gemini_generation_verifier_from_settings(
            resolved,
            stage=GEMINI_REFERENCE_VERIFY_STAGE,
            role_cap=pipeline.reference_role_calls(PROVIDER_GEMINI),
        )
        return IdentityJudgeRoute(settings, gemini, gemini.admission_refusal, backend=backend)
    if provider == PROVIDER_OPENAI:
        from image_correction.openai_identity_judge import openai_identity_judge_from_settings

        openai = openai_identity_judge_from_settings(resolved)
        return IdentityJudgeRoute(
            settings, None, openai.admission_refusal, backend=backend, owned_call=openai
        )
    raise ClaudeSetupError(
        f"vlm_provider_unavailable: identity_judge.provider_id {provider!r} has no adapter "
        "in this build"
    )


def concept_selection_stage_from_settings(
    resolved: ResolvedRuntimeSettings,
    *,
    ledger: ClaudeCallLedger | None,
    managed_clients: Any = None,
    pool_client: Callable[[], Any] | None = None,
    observe: Callable[[SelectionProvider], SelectionProvider] | None = None,
) -> ConceptSelectionStage | None:
    """The experimental route-A stage of a profile that carries ``retrieval.concept_selection``.

    ``pool_client`` and ``observe`` are the measurement harness's seams (``scripts/r3_e2e/
    pcr2_measure.py``): a labelled replay of frozen pools instead of the knowledge service, and a
    wrapper that records what the provider returned. Production passes neither.

    None when the block is absent (route A off: nothing is composed, read or sent). Inert: no
    credential is read and nothing is sent here; a profile that does not admit the arm role, or a
    missing shared ledger, fails the composition (never a silent skip, never an unwindowed path).
    The provider is the profile's (decisions 450, 456), composed through the registry
    (``vlm_providers``): ``claude`` composes the metered arm, ``local`` leases the profile's own
    VLM role (``managed_clients`` is the shared managed pool of the planner when that role is
    managed). A family without an adapter is refused by name, never served by another one.
    """

    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.route_a_provider import route_a_provider_from_registry

    settings = resolved.settings
    pipeline = settings.generation_pipeline
    selection = None if pipeline is None else pipeline.retrieval.concept_selection
    if pipeline is None or pipeline.retrieval.mode == "off" or selection is None:
        return None
    if pipeline.retrieval.knowledge is None:
        raise ClaudeSetupError("the route-A concept pick needs the knowledge client")
    if selection.provider_id == PROVIDER_CLAUDE and (settings.claude is None or ledger is None):
        raise ClaudeSetupError(
            "the route-A concept pick needs the Claude profile, its ledger and the knowledge client"
        )
    pools = pool_client if pool_client is not None else concept_pool_client_factory(resolved)
    provider: SelectionProvider = route_a_provider_from_registry(
        resolved, selection, managed_clients=managed_clients, ledger=ledger
    )
    if observe is not None:
        provider = observe(provider)
    return ConceptSelectionStage(
        settings=selection,
        provider=provider,
        pool_client=pools,
        glossary=getattr(resolved, "glossary", None),
        apply_to_concept_selection=(
            False if settings.glossary is None else settings.glossary.apply_to_concept_selection
        ),
    )


def concept_pool_client_factory(
    resolved: ResolvedRuntimeSettings,
) -> Callable[[], KnowledgeConceptPoolClient]:
    """The knowledge ``concept-pool-v1`` client of the profile, built per call (the key is read
    only then, by project Python, and handed straight to the client)."""

    from image_correction.claude_capabilities import ClaudeSetupError
    from image_correction.concept_pool_client import configured_concept_pool_client

    pipeline = resolved.settings.generation_pipeline
    selection = None if pipeline is None else pipeline.retrieval.concept_selection
    knowledge = None if pipeline is None else pipeline.retrieval.knowledge
    if selection is None or knowledge is None:
        raise ClaudeSetupError("the route-A concept pick needs the knowledge client")

    return configured_concept_pool_client(resolved, knowledge, selection)


def generation_count_gate(
    resolved: ResolvedRuntimeSettings, *, source: GenerationVerifierSource | None = None
) -> GenerationCountGate:
    """The configured count route of generation acceptance (R-256, decision 317(1)).

    ``use: attest`` re-verifies the bound report at composition (it may have changed since
    load, R-073); a refused report fails the composition instead of dropping the gate.
    """

    block = resolved.settings.count_verification
    if block is None:
        raise StageFailureError("count_verification_not_configured")
    generation = block.generation
    qualification = None
    projection_qualification = None
    if generation is not None and generation.use == "attest":
        from image_correction.generation_count_reader import (
            active_projection,
            verified_generation_route,
        )

        try:
            qualification = verified_generation_route(resolved.settings, resolved.project_paths)
            if active_projection(resolved.settings) is not None:
                projection_qualification = qualification
                qualification = (
                    verified_generation_route(
                        resolved.settings, resolved.project_paths, inline=True
                    )
                    if generation.inline_qualification is not None
                    else None
                )
        except ValueError as error:
            raise StageFailureError("count_qualification_refused") from error
    settings = resolved.settings
    verification = settings.generation_verification
    route = block.route if generation is None else generation.route
    return GenerationCountGate(
        enforcement=block.enforcement.generation,
        route="none" if generation is None and route == "openai" else route,
        qualification=qualification,
        projection_qualification=projection_qualification,
        # Decision 309: the committed primary Claude arm's verification never attests a count on
        # its own. Allowlist, not deny-list: a provider the table does not know, or the profile's
        # ``verification.attesting_providers`` does not list, attests nothing (decision 457).
        verifier_may_attest=verifier_may_attest(
            verification.provider_id, verification.attesting_providers
        ),
        primary_claude_arm=(
            isinstance(source, NamedClaudeGenerationVerifierSource)
            if settings.named_generation_verification is not None
            else verification.provider_id == PROVIDER_CLAUDE
        ),
        attesting_providers=verification.attesting_providers,
        scoped_counts=generation is not None,
    )


def _claude_resume_hook(
    resolved: ResolvedRuntimeSettings,
) -> Callable[[str], Awaitable[None]] | None:
    """The per-job Claude cap exemption of a resume, or ``None`` when no Claude call can
    exist (the profile has no enabled cloud Claude escalation, or resuming is off)."""

    settings = resolved.settings
    claude = settings.claude
    pipeline = settings.generation_pipeline
    if (
        pipeline is None
        or pipeline.store.interruption_policy != "resume"
        or claude is None
        or not claude.enabled
        or settings.policy.allow_cloud is not True
    ):
        return None

    async def hook(job_id: str) -> None:
        ledger = ClaudeCallLedger(resolved.project_paths, claude.ledger)
        await ledger.aexempt_interrupted_escalation_calls(job_id)

    return hook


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
            max_resumes_per_job=configured.max_resumes_per_job,
            max_resumes_bound=configured.max_resumes_bound,
        ),
        configured.sqlite_policy,
        vlm_backend_sharing=resolved.settings.vlm_backend_sharing(),
    )
    stages = build_production_stages(resolved, requirement_runtime=requirement_runtime)
    leak_readers: Sequence[BoundOcrReader] | Callable[[], Sequence[BoundOcrReader]] | None = (
        getattr(stages, "leak_readers", None)
    )
    cloud_authorized = bool(getattr(stages, "cloud_authorized", False))
    correction = resolved.settings.correction
    # Use the most sensitive configured threshold across the eligible correction routes.
    mask_threshold = (
        None
        if correction is None
        else min(
            correction.technical_verification[route].pixel_change_threshold
            for route in correction.candidate_policy.route_chain
        )
    )
    return GenerationPipelineService(
        settings=pipeline,
        store=store,
        stages=stages,
        config_sha256=config_sha256,
        corrector=corrector,
        edit_source_envelope=_edit_source_envelope(resolved),
        require_edit_source_envelope=True,
        required_edit_reference_refusal=partial(_required_edit_reference_refusal, resolved),
        text_checker=candidate_text_from_settings(resolved),
        leak_readers=leak_readers,
        cloud_authorized=cloud_authorized,
        planless_edit=_planless_edit_options(resolved),
        user_mask_pixel_change_threshold=mask_threshold,
        restore_override_refused=(
            correction is not None and bool(correction.keep_unchanged_refusing_routes)
        ),
        composites_every_local_edit=(
            correction is not None and correction.composites_every_local_edit
        ),
    )


def _planless_edit_options(resolved: ResolvedRuntimeSettings) -> PlanlessEditOptions:
    """The generation side of ``correction.planning_dispatch`` (decisions 1052, 1066)."""

    correction = resolved.settings.correction
    if correction is None:
        return PlanlessEditOptions()
    dispatch = correction.planning_dispatch
    return PlanlessEditOptions(
        from_generation=dispatch.unplanned_from_generation,
        implied_whole_image_scope=dispatch.implied_whole_image_scope,
        deliver_edit=dispatch.deliver_unplanned_edit,
        after_unusable_reply=dispatch.after_unusable_planner_reply,
        carry_unsent_inputs=dispatch.carry_unsent_inputs,
    )


def _required_edit_reference_refusal(
    resolved: ResolvedRuntimeSettings, submission: ResolvedSubmission
) -> str | None:
    """Known mandatory role constraints for a typed edit's already admitted samples."""

    runtime = resolved.settings
    pipeline = runtime.generation_pipeline
    assert pipeline is not None and pipeline.correction is not None
    correction = pipeline.correction
    planner = runtime.requirement_planner
    assert planner is not None
    references = submission.user_references or ()
    assert submission.input_image is not None and references
    cloud_comparison_allowed = submission.requested.allow_cloud is True and all(
        item.allow_cloud_comparison is True for item in references
    )
    policy = CorrectionPolicy(
        allow_cloud=submission.allow_cloud,
        max_reference_images=correction.max_reference_images,
        max_extra_vlm_calls=correction.max_extra_vlm_calls,
        extra_vlm_calls_unlimited=correction.max_extra_vlm_calls is None,
    )
    refusal = audit_image_admission_refusal(
        provider_id=planner.audit_provider_id,
        protocol=planner.audit_protocol,
        backend=bound_backend(runtime, "audit"),
        policy=policy,
        comparison_count=len(references),
        comparison_cloud_allowed=cloud_comparison_allowed,
        legacy_reference_count=0,
        typed_or_unproven_edit=True,
    )
    if refusal is not None:
        return refusal
    verifier = runtime.verification
    rule = configured_verifier_rule(verifier.provider_id)
    if rule is None:
        return "visual_verifier_unavailable"
    if rule.cloud and not (policy.allow_cloud and cloud_comparison_allowed):
        return USER_REFERENCES_CLOUD_NOT_ALLOWED
    # Every editor pass carries the mandatory user samples, and the final visual
    # verification includes SOURCE and CANDIDATE as well as those samples.
    count = 2 + len(references)
    if (
        count > verifier.max_images
        or backend_image_refusal(bound_backend(runtime, "edit_verifier"), count) is not None
    ):
        return "visual_image_count_exceeded"
    return None


def _hosted_edit_source_envelope(
    resolved: ResolvedRuntimeSettings, route_id: str
) -> EditSourceEnvelope | None:
    """What the hosted OpenAI editor receives, from its own block, model row and capability.

    ``None``, so an upload stays refused, when the service cannot run this route at all.
    """
    from image_correction.openai_image_editor import openai_image_capabilities

    runtime = resolved.settings
    service, correction, pipeline = (
        runtime.openai_image,
        runtime.correction,
        runtime.generation_pipeline,
    )
    if service is None or correction is None or pipeline is None:
        return None
    try:
        references = openai_image_capabilities(resolved, route_id).max_reference_images
    except ValueError:
        return None
    limits = service.model.limits
    sides = (
        service.dimensions
        if service.edit_canvas == "configured"
        else (limits.edge_multiple, limits.max_edge)
    )
    max_aspect_error = pipeline.reference_send.max_aspect_error
    reference_pixels = min(service.max_input_pixels, _REFERENCE_DECODE_PIXELS_LIMIT)
    return EditSourceEnvelope(
        route_id=route_id,
        geometry=SourceGeometryBounds(
            min_side=min(sides),
            max_side=max(sides),
            max_pixels=min(service.max_input_pixels, service.max_output_pixels),
            size_multiple=limits.edge_multiple,
        ),
        max_aspect_error=max_aspect_error,
        edit_source_orientation=service.edit_source_orientation,
        reference_family=FAMILY_OPENAI_IMAGE if references else None,
        reference_settings=(
            GenerationReferenceSendSettings(
                max_pixels=reference_pixels,
                size_multiple=1,
                max_decode_pixels=reference_pixels,
                max_aspect_error=max_aspect_error,
                size_policy="per_reference",
                reference_long_side=None,
            )
            if references
            else None
        ),
        max_reference_images=references,
        max_total_reference_pixels=references * reference_pixels,
        host_max_image_pixels=correction.service.max_image_pixels,
        host_max_image_bytes=correction.service.max_image_bytes,
        host_max_request_bytes=correction.service.max_request_bytes,
        editor_max_input_image_bytes=service.max_input_image_bytes,
        # Protocol-bound: base64 sends 3 bytes as 4 characters. The service counts the exact
        # request again before its debit.
        editor_max_total_input_bytes=service.max_request_bytes // 4 * 3,
        corrected_max_image_pixels=max(
            correction.technical_verification[route].max_image_pixels
            for route in correction.candidate_policy.route_chain
        ),
        admits_size=service.admits_source,
        # No registered job can name a store reference in advance.
        automatic_references=False,
    )


def _edit_source_envelope(resolved: ResolvedRuntimeSettings) -> EditSourceEnvelope | None:
    """Select the first correction route's proved source envelope before making a derivative."""
    from image_correction.openai_images_correction_route import listener_source_geometry

    runtime = resolved.settings
    correction = runtime.correction
    if correction is None:
        return None
    route_id = correction.candidate_policy.route_chain[0]
    editor = runtime.editor
    binding = editor.openai_images_for_route(route_id)
    if binding is not None:
        listener = editor.managed_listener_for(binding)
        max_pixels = binding.max_input_pixels
        max_raw_reference_pixels = binding.max_raw_reference_pixels
    elif editor.services[route_id].protocol == "project_editor_v1":
        listener = editor.local_for_route(route_id)
        if listener is None or listener.deployment_mode != "managed_local":
            return None
        max_pixels = listener.max_image_pixels
        max_raw_reference_pixels = None
    elif editor.services[route_id].protocol == "openai_image_api":
        return _hosted_edit_source_envelope(resolved, route_id)
    else:
        return None
    geometry = listener_source_geometry(
        listener,
        max_input_pixels=max_pixels,
        max_raw_reference_pixels=max_raw_reference_pixels,
    )
    if geometry is None or listener is None:
        return None
    refs = None
    family = None
    if binding is not None and binding.max_reference_images:
        family = FAMILY_QWEN_IMAGE if binding.model_variant == "qwen-image-2.1" else FAMILY_FLUX2
        # A reference is still subject to the existing decode safety bound even when the
        # selected editor has a larger raw limit. The generator profile cannot constrain it.
        raw_reference_pixels = min(
            binding.max_raw_reference_pixels or binding.max_input_pixels,
            _REFERENCE_DECODE_PIXELS_LIMIT,
        )
        refs = GenerationReferenceSendSettings(
            max_pixels=binding.reference_max_pixels
            or min(listener.max_image_pixels, binding.max_input_pixels, raw_reference_pixels),
            size_multiple=(
                binding.source_size_multiple if binding.reference_max_pixels is not None else 1
            ),
            max_decode_pixels=raw_reference_pixels,
            max_aspect_error=binding.reference_max_aspect_error,
            size_policy=(
                "keep_first_size"
                if binding.reference_size_policy == "one_size"
                else "per_reference"
            ),
            reference_long_side=binding.reference_long_side,
        )
    return EditSourceEnvelope(
        route_id=route_id,
        geometry=geometry,
        max_aspect_error=listener.reference_max_aspect_error,
        edit_source_orientation=(
            listener.edit_source_orientation if binding is None else binding.edit_source_orientation
        ),
        reference_family=family,
        reference_settings=refs,
        max_reference_images=0 if binding is None else binding.max_reference_images,
        max_total_reference_pixels=listener.max_total_reference_pixels,
        host_max_image_pixels=correction.service.max_image_pixels,
        host_max_image_bytes=correction.service.max_image_bytes,
        host_max_request_bytes=correction.service.max_request_bytes,
        editor_max_input_image_bytes=(
            listener.max_image_bytes if binding is None else binding.max_input_image_bytes
        ),
        editor_max_total_input_bytes=(
            listener.max_request_body_bytes if binding is None else binding.max_total_input_bytes
        ),
        corrected_max_image_pixels=max(
            correction.technical_verification[route].max_image_pixels
            for route in correction.candidate_policy.route_chain
        ),
    )


__all__ = [
    "CAP_CLOUD_REFERENCES_FORBIDDEN",
    "FAMILY_FLUX2",
    "FAMILY_GEMINI",
    "FAMILY_QWEN_IMAGE",
    "FailedDinoClient",
    "GeneratorClients",
    "ProductionGenerationStages",
    "build_production_stages",
    "generation_service_from_runtime",
]
