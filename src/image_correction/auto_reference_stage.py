"""Planning-time automatic reference stage (R3-A3).

One run per correction job, after the trusted ledger and the reviewed-to-be audit plan
exist and before the review bundle is frozen:

1. extract the affirmative ENTITY keywords, their stated attributes and A2 facets from
   the ledger (invariant I2, T2, T4);
2. retrieve one frozen local bundle over the knowledge-v1 HTTP contract, sending the
   stated facets;
3. audit every matched keyword with Qwen against the source image, in both triggers:
   the audit also judges whether the reference agrees with the keyword and its stated
   attributes (T2), so a contradicting reference is dropped before any edit;
4. decide every keyword, synthesize the missing edit when its flag allows it, and
   compose every reference-carrying instruction (``auto_reference_synthesis``: T1,
   decision 162b, T3);
5. return the evidence, the final plan and every received Qwen reply.

Every failure is recorded and fails closed: a retrieval failure makes every requested
keyword text-only with ``retrieval_unavailable`` (capped at NEEDS_REVIEW), an audit
failure makes the keyword ``unsupported``, a refused synthesis or placement caps the job
with its reason, and an unreadable source image means no audit call. The stage never
raises for a model or service failure; only a programming or validation error escapes,
and the gate turns it into a blocked outcome.

Explicit references (decision D17, PM decision pending user review): a request that
already names explicit references, or carries a curator ``reference_bundle``, keeps its
explicit-reference path unchanged; the stage records ``explicit_references_present``
and retrieves nothing.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, Literal, cast, get_args

from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    RequirementKind,
)
from image_correction.audit_receipt import (
    AUDIT_EVIDENCE_SOURCES,
    STAGE_PLACEMENT,
    AuditCallRecord,
    AuditExecutionReceiptV2,
    audit_picture_proof,
    bind_image_transfers,
    stored_reply_locator,
)
from image_correction.audit_service import QwenAuditExecutionReceipt
from image_correction.auto_reference_artifacts import (
    AutoReferenceCallRecord,
    StoredReply,
    call_records_digest,
    judge_reply_binding,
)
from image_correction.auto_reference_audit import (
    JudgeCallable,
    JudgedItem,
    image_limited_judge,
    run_reference_audit,
)
from image_correction.auto_reference_client import (
    AutoReferenceClientError,
    AutoReferenceKnowledgeClient,
    RetrievedBundle,
)
from image_correction.auto_reference_evidence import (
    AUTO_REFERENCE_EVIDENCE_VERSION,
    FROZEN_BUNDLE_ABSENT,
    FROZEN_BUNDLE_BINDING_MISMATCH,
    FROZEN_BUNDLE_CLOCK_NOT_AWARE,
    FROZEN_BUNDLE_EXPIRED,
    FROZEN_BUNDLE_KEYWORD_MISMATCH,
    AuditVerdict,
    AutoCatalogueReference,
    AutoExcludedRequirement,
    AutoKeywordOutcome,
    AutoMixedSpanOutcome,
    AutoMixedSpanRepair,
    AutoMixedSpanSubSpan,
    AutoNegationJudgement,
    AutoNegationReader,
    AutoNegationVerdict,
    AutoReferenceEvidence,
    AutoRetrievalFailureDetail,
    AutoUnsupportedSubSpan,
    DecisionReason,
    EvidencePartDelivery,
    ReferenceConsistency,
    cap_reasons_for,
    evidence_version,
    split_key,
)
from image_correction.auto_reference_judge_receipt import (
    KIND_AUDIT,
    KIND_NEGATION,
    verify_judge_receipt,
)
from image_correction.auto_reference_keywords import (
    KeywordCandidate,
    KeywordExtraction,
    KeywordStatus,
    NegationQuestion,
    extract_reference_keywords,
)
from image_correction.auto_reference_negation_judge import (
    CORRECTION_NEGATION_JUDGE_TEMPLATE_ID,
    CORRECTION_NEGATION_JUDGE_TEMPLATE_SHA256,
    NegationJudgeCallable,
    NegationRun,
    run_negation_judgement,
)
from image_correction.auto_reference_split_replay import admitted_sub_spans, replay_split_repair
from image_correction.auto_reference_synthesis import (
    PLACEMENT_ALLOW_CLOUD,
    PLACEMENT_ORIGINAL_PROMPT_SHA256,
    PlacementSupport,
    PlacementTransport,
    PlannedKeyword,
    SynthesisSettings,
    plan_placement_references,
    plan_reference_edits,
)
from image_correction.auto_references import (
    ReceivingEditor,
    aggregate_reference_audit,
    audit_items,
    automatic_reference_slots,
    catalogue_editor_entries,
    editor_entries,
    inline_reference,
)
from image_correction.concept_selection_schema import (
    JOB_CAP,
    NOT_ATTEMPTED,
    STAGE_ERROR,
    STAGE_TIMEOUT,
)
from image_correction.config import CorrectionReferenceSettings, RequirementPlannerSettings
from image_correction.contracts import (
    EXTRA_VLM_CALLS_UNRESOLVED,
    CorrectionRequest,
    ExtraVlmCallsUnresolvedError,
    closed_error_class,
)
from image_correction.correction_jobs import AUTO_REFERENCE_RECORDS_CURRENT
from image_correction.count_reader import StagedCountReview
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.generation_concept_selection import (
    ConceptSelectionStage,
    PromptSources,
)
from image_correction.generation_references import GenerationKeyword, GenerationReferenceError
from image_correction.generation_retrieval import check_catalogue_members, freeze_reference_request
from image_correction.image_headers import read_encoded_image_header
from image_correction.knowledge_auto_bundles import (
    SERVICE_PRINCIPAL_ID,
    AutoBundleEntry,
    AutoBundleError,
    AutoReferenceBundle,
    normalize_ingress_text,
)
from image_correction.language_fields import (
    AuthorityDecision,
    ledger_segment_decisions,
    requirement_segments,
)
from image_correction.merged_concept_evidence import edit_reason_for
from image_correction.merged_vlm_references import MergedConceptInput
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
    SPLIT_REJUDGE_FAILED,
    SPLIT_ROUTE_UNSUPPORTED,
    SPLIT_TEMPLATE_ID,
    SPLIT_TEMPLATE_SHA256,
    SPLIT_TIMEOUT,
    BoundSplitItem,
    SplitLimits,
    SplitQuery,
    SplitRepairError,
    SplitReply,
    SyncSpanSplitter,
    bind_split_reply,
    identity_matches,
    ledger_planner_identity,
    merge_admission,
    render_split_request,
    reply_is_bound,
)
from image_correction.model_text_reader import ModelTextReader
from image_correction.observation_audit import PlacementLimits
from image_correction.paths import ProjectPathError, resolve_project_path
from image_correction.polarity_authority import checked_item_ok, polarity_decisions
from image_correction.prompt_segments import segment_prompt
from image_correction.prompts import PromptEnvelope
from image_correction.qwen_client import (
    InlineImageAttachment,
    LocalImageAttachment,
    OwnedRawResponse,
    QwenClientError,
)
from image_correction.reader_judges import (
    ReaderIdentity,
    bound_reader_request_policy,
    ledger_model_authors,
)
from image_correction.reference_judge_providers import (
    CloudReferenceJudge,
    bound_judge_session,
    judge_owner_run_id,
)
from image_correction.requirement_ledger import RequirementLedger
from image_correction.reviewed_placement import PendingPlacementEvidence
from image_correction.vlm_backends import VlmBackendDefinition
from image_correction.vlm_prompts import RenderedVlmPrompt
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_GEMINI, PROVIDER_LOCAL

# Protocol-bound retrieval-failure codes recorded in evidence (never exception text).
_LOG = logging.getLogger(__name__)
EXPLICIT_REFERENCES_PRESENT = "explicit_references_present"
NEGATION_SCOPE_UNPROVEN: Final = "negation_scope_unproven"
# Protocol-bound failure code: the edit second reader's reply named another model than the reader.
READER_MODEL_MISMATCH: Final = "reader_model_mismatch"
EXTRA_VLM_CALLS_UNRESOLVED_FAILURE = EXTRA_VLM_CALLS_UNRESOLVED
_CLIENT_SETUP_FAILED = "client_setup_failed"
_RETRIEVAL_FAILED = "retrieval_failed"
# T22b S9: the configured editor takes no automatic picture, or did not report what it takes.
EDITOR_REFERENCE_LIMIT: Final = "editor_reference_limit"
EDITOR_CAPABILITY_UNAVAILABLE: Final = "editor_capability_unavailable"


@dataclass(frozen=True, slots=True)
class AutoReferenceStageResult:
    """The evidence, the plan to freeze, and the exact bytes and replies to persist.

    ``plan`` is the audited plan, or the synthesized plan that the evidence's
    ``plan_synthesis`` record reverses to it; ``replies`` holds every received audit and
    placement reply (T9), stored as job artifacts before the evidence that names them.
    """

    evidence: AutoReferenceEvidence
    plan: AuditPlan
    bundle_bytes: bytes | None = None
    # blob_id -> (media type, bytes); persisted as content-addressed job artifacts.
    blobs: Mapping[str, tuple[str, bytes]] = field(default_factory=lambda: MappingProxyType({}))
    replies: tuple[StoredReply, ...] = ()
    # Codex delta 2: the split repair's call records, stored with the replies.
    calls: tuple[AutoReferenceCallRecord, ...] = ()
    placement_proposal: PendingPlacementEvidence | None = None
    placement_receipt: QwenAuditExecutionReceipt | AuditExecutionReceiptV2 | None = None
    placement_answerers: tuple[str, ...] = ()
    placement_prompt_sha256: str | None = None
    # T-LANG-MODEL-FIRST: the authority each segment earns from the ledger's language fields and
    # the keyword negation judge as second reader; ``None`` unless the profile asks for it.
    language_decisions: Mapping[int, AuthorityDecision] | None = None


@dataclass(frozen=True, slots=True)
class _PreparedAudit:
    """Shared pre-synthesis outputs of ``AutoReferenceStage``."""

    retrieved: RetrievedBundle | None
    bundle: AutoReferenceBundle | None
    material_blobs: Mapping[str, bytes]
    planned: tuple[PlannedKeyword, ...]
    excluded: tuple[AutoExcludedRequirement, ...]
    failure: str | None
    failure_detail: AutoRetrievalFailureDetail | None
    audit_template: str | None
    audit_calls: int
    audit_digests: tuple[str, ...]
    negation: AutoNegationJudgement | None
    negation_replies: tuple[StoredReply, ...]
    replies: tuple[StoredReply, ...]
    repair: _EditRepair
    merged: MergedConceptInput | None
    frozen_unproven_ids: tuple[str, ...]
    frozen_reuse_refused: bool
    catalogue_outcomes: dict[str, str] | None
    catalogue_references: tuple[AutoCatalogueReference, ...] | None
    model_writer: ReaderIdentity | None
    model_contributors: tuple[ReaderIdentity, ...]
    language_decisions: Mapping[int, AuthorityDecision] | None
    repair_spent: int
    audit_extra_spent: int


@dataclass(frozen=True, slots=True)
class FrozenBundleInput:
    """A bundle a generation job already retrieved and froze (GEN-CORRECT).

    The stage verifies it against the expected owner principal, job id and request digest
    and against this job's ledger, then uses it instead of retrieving. It never calls the
    knowledge client; an unusable bundle (binding, keyword or expiry mismatch) leaves every
    requested keyword text-only and capped, exactly like an unavailable retrieval.
    """

    # None: the generation job froze no bundle (retrieval off, skipped or unavailable). The
    # stage then records every requested keyword as text-only and capped; it never retrieves.
    retrieved: RetrievedBundle | None
    owner_principal: str
    job_id: str
    request_sha256: str
    catalogue_bound: bool = False
    # T22b S9: the (requirement, record, asset, blob) bindings the generation job kept, in the
    # identity of ``frozen_member_bindings`` (which leaves unused reserves out). An item with a
    # binding outside it keeps only its named bindings; the rest is recorded as refused and never
    # audited or sent. None means the caller admits every member (the whole-bundle rule).
    kept_bindings: frozenset[tuple[str, str, str, str]] | None = None


class AutoReferenceStage:
    """Run keyword extraction, retrieval, audit, decision and synthesis for one job."""

    def __init__(
        self,
        *,
        settings: CorrectionReferenceSettings,
        planner_settings: RequirementPlannerSettings,
        client_factory: Callable[[], AutoReferenceKnowledgeClient],
        judge: JudgeCallable | None = None,
        judge_backend: VlmBackendDefinition | None = None,
        project_root: Path,
        max_source_bytes: int,
        placement_limits: PlacementLimits | None = None,
        placement_transport: PlacementTransport | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        negation_judge: NegationJudgeCallable | None = None,
        cloud_judge: CloudReferenceJudge | None = None,
        model_text_reader: ModelTextReader | None = None,
        placement_writer_provider_id: str | None = None,
        span_splitter: SyncSpanSplitter | None = None,
        reader_identity: Mapping[str, Any] | None = None,
        concept_selector_factory: Callable[[], ConceptSelectionStage] | None = None,
        part_delivery: EvidencePartDelivery | None = None,
        receiving_editor: Callable[[CorrectionRequest], ReceivingEditor] | None = None,
    ) -> None:
        # T22b S9: ``generation_pipeline.part_instruction.delivery`` and the editor the pictures
        # are chosen for. Both or neither, so a shared-picture freeze is always bounded.
        if (part_delivery is None) != (receiving_editor is None):
            raise ValueError("a part delivery and its receiving editor are supplied together")
        if part_delivery is not None and (
            part_delivery not in get_args(EvidencePartDelivery) or settings.catalogue is None
        ):
            raise ValueError("a part delivery needs a known mode and the correction catalogue")
        self._part_delivery = part_delivery
        self._receiving_editor = receiving_editor
        # C11 e3 (sweep row 13): the planner-stage split route of a disputed keyword; ``None``
        # where the composition has no local planner client (``split_route_unsupported``).
        self._span_splitter = span_splitter
        if not isinstance(settings, CorrectionReferenceSettings) or settings.mode != "auto":
            raise ValueError("the automatic reference stage needs references mode auto")
        # Decision 555 (1A): the profile's ``judge_provider_id`` decides which judge runs, and the
        # stage holds exactly that one. A cloud judge brings its own audit and negation callables.
        if (settings.judge_provider_id != PROVIDER_LOCAL) != (cloud_judge is not None) or (
            cloud_judge is not None
            and cloud_judge.identity.provider_id != settings.judge_provider_id
        ):
            raise ValueError(
                "the cloud judge must be the provider references.judge_provider_id names"
            )
        if (cloud_judge is None) == (judge is None) or (
            cloud_judge is not None and negation_judge is not None
        ):
            raise ValueError("the stage takes either the local judges or one cloud judge")
        if cloud_judge is not None:
            judge = cloud_judge.audit_judge()
            negation_judge = (
                cloud_judge.negation_judge() if settings.negation_judgement.mode == "vlm" else None
            )
        assert judge is not None
        self._cloud = cloud_judge
        self._model_text_reader = model_text_reader
        self._placement_writer_provider_id = placement_writer_provider_id
        self._destination: Literal["local", "cloud"] = "local" if cloud_judge is None else "cloud"
        if type(max_source_bytes) is not int or max_source_bytes < 1:
            raise ValueError("the automatic reference source bound must be positive")
        if (placement_limits is None) != (placement_transport is None):
            raise ValueError("placement limits and transport are supplied together")
        # Option 4: a VLM judge exists exactly in mode vlm (decision 712: or second_reader); never
        # a silent word-list fallback.
        negation_mode = settings.negation_judgement.mode
        if (negation_mode != "ledger") != (negation_judge is not None):
            raise ValueError(
                "a negation judge is supplied exactly in negation mode vlm or second_reader"
            )
        # Decision 712: the edit second reader is the profile's ``reviewed_second_reader`` judge
        # with its identity record; it needs a local audit judge (never beside a cloud judge), the
        # reader's own timeout and no frozen reuse (an unaffirmed keyword is never requested).
        self._second_reader = negation_mode == "second_reader"
        if self._second_reader:
            reader = planner_settings.language_fields.reviewed_second_reader
            if (
                reader_identity is None
                or cloud_judge is not None
                or reader.mode != "judge"
                or reader.timeout_seconds is None
                or settings.frozen_reuse_unproven_negation != "refuse"
            ):
                raise ValueError(
                    "negation mode second_reader needs the reviewed second reader identity and "
                    "judge with its timeout, a local audit judge and "
                    "frozen_reuse_unproven_negation refuse"
                )
            self._negation_timeout: float = reader.timeout_seconds
        else:
            if reader_identity is not None:
                raise ValueError(
                    "a reader identity is supplied only in negation mode second_reader"
                )
            timeout = settings.negation_judgement.timeout_seconds
            self._negation_timeout = float(timeout) if timeout is not None else 0.0
        self._reader_identity = None if reader_identity is None else dict(reader_identity)
        self._negation_judge = negation_judge
        # S8: an absent semantic guard deliberately leaves both values unset. The
        # keyword records placement_not_configured without spending a placement call.
        self._settings = settings
        if (settings.catalogue is None) != (concept_selector_factory is None):
            raise ValueError("correction catalogue mode requires its configured concept selector")
        self._concept_selector_factory = concept_selector_factory
        self._synthesis = SynthesisSettings(
            trigger=settings.trigger,
            synthesize_mismatch_edits=settings.synthesize_mismatch_edits,
            mismatch_edit_operation=EditOperationKind(settings.mismatch_edit_operation),
            synthesize_absent_add=settings.synthesize_absent_add,
        )
        self._planner_settings = planner_settings
        self._client_factory = client_factory
        self._judge = judge if judge_backend is None else image_limited_judge(judge, judge_backend)
        self._root = project_root
        self._max_source_bytes = max_source_bytes
        self._placement_limits = placement_limits
        self._placement_transport = placement_transport
        self._clock = clock

    def count_review_questions(
        self,
        *,
        original: PromptEnvelope,
        ledger: RequirementLedger,
        removed: frozenset[str],
    ) -> tuple[NegationQuestion, ...]:
        """Use the same keyword eligibility as the ordinary reference-stage reader."""

        if not self._second_reader:
            return ()
        cohort: list[NegationQuestion] = []

        def capture(questions: tuple[NegationQuestion, ...]) -> None:
            cohort.extend(questions)

        extract_reference_keywords(
            ledger,
            None,
            original=original,
            planner_settings=self._planner_settings,
            max_keywords=self._settings.max_keywords,
            removed_requirement_ids=removed,
            negation_judge=capture,
            second_reader=True,
        )
        return tuple(cohort)

    def run(
        self,
        *,
        request: CorrectionRequest,
        original: PromptEnvelope,
        source: LocalImageAttachment,
        explicit_references: bool,
        ledger: RequirementLedger,
        plan: AuditPlan,
        context: AuditPlanValidationContext,
        cancelled: Callable[[], bool] = lambda: False,
        frozen: FrozenBundleInput | None = None,
        merged: MergedConceptInput | None = None,
        model_writer: ReaderIdentity | None = None,
        count_review: StagedCountReview | None = None,
        deadline_monotonic: float | None = None,
    ) -> AutoReferenceStageResult:
        return self._execute_with_cloud_judge(
            request=request,
            ledger=ledger,
            cancelled=cancelled,
            deadline=deadline_monotonic,
            runner=lambda: self._run(
                request=request,
                original=original,
                source=source,
                explicit_references=explicit_references,
                ledger=ledger,
                plan=plan,
                context=context,
                cancelled=cancelled,
                frozen=frozen,
                merged=merged,
                model_writer=model_writer,
                count_review=count_review,
                deadline_monotonic=deadline_monotonic,
            ),
        )

    def run_for_placement(
        self,
        *,
        request: CorrectionRequest,
        original: PromptEnvelope,
        source: LocalImageAttachment,
        explicit_references: bool,
        ledger: RequirementLedger,
        stopped_plan: AuditPlan,
        placement_proposal: PendingPlacementEvidence,
        context: AuditPlanValidationContext,
        cancelled: Callable[[], bool] = lambda: False,
        frozen: FrozenBundleInput | None = None,
        merged: MergedConceptInput | None = None,
        model_writer: ReaderIdentity | None = None,
        placement_answerers: tuple[str, ...] = (),
        count_review: StagedCountReview | None = None,
        deadline_monotonic: float | None = None,
    ) -> AutoReferenceStageResult:
        """Bind automatic references to an auditor-planned Path A placement proposal."""

        return self._execute_with_cloud_judge(
            request=request,
            ledger=ledger,
            cancelled=cancelled,
            deadline=deadline_monotonic,
            runner=lambda: self._run_for_placement(
                request=request,
                original=original,
                source=source,
                explicit_references=explicit_references,
                ledger=ledger,
                stopped_plan=stopped_plan,
                placement_proposal=placement_proposal,
                context=context,
                cancelled=cancelled,
                frozen=frozen,
                merged=merged,
                model_writer=model_writer,
                placement_answerers=placement_answerers,
                count_review=count_review,
                deadline_monotonic=deadline_monotonic,
            ),
        )

    def _execute_with_cloud_judge(
        self,
        *,
        request: CorrectionRequest,
        ledger: RequirementLedger,
        runner: Callable[[], AutoReferenceStageResult],
        cancelled: Callable[[], bool],
        deadline: float | None,
    ) -> AutoReferenceStageResult:
        cloud = self._cloud
        if cloud is None:
            return runner()
        prompt_sha256 = hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest()
        if prompt_sha256 != ledger.original_prompt_sha256:
            raise ValueError("the request prompt differs from its ledger")
        session = cloud.new_session(
            request_id=request.request_id,
            ledger_sha256=ledger.sha256,
            original_prompt_sha256=prompt_sha256,
            allow_cloud=request.policy.allow_cloud is True,
            source_sha256=request.source_sha256,
            deadline=deadline,
            cancelled=cancelled,
        )
        with bound_judge_session(session):
            result = runner()
        receipt = cloud.finish(session)
        evidence = result.evidence
        negation = evidence.negation_judgement
        repair = evidence.mixed_span_repair
        # The ledger rows were checked by ``finish``; the shared verifier binds the rest. The
        # C11 e3 split re-judge is the second negation call of this judge (fix A).
        verify_judge_receipt(
            receipt,
            expected=cloud.identity,
            request_id=request.request_id,
            ledger_sha256=ledger.sha256,
            original_prompt_sha256=prompt_sha256,
            reply_digests={
                KIND_AUDIT: evidence.audit_response_sha256s,
                KIND_NEGATION: (
                    *(() if negation is None else negation.reply_sha256s),
                    *(() if repair is None else repair.rejudge_reply_sha256s),
                ),
            },
        )
        payload = evidence.model_dump(mode="python")
        payload.update(destination="cloud", judge_receipt=receipt)
        hosted_replies = {
            (call.kind, call.response_sha256)
            for call in receipt.calls
            if call.wire_sha256 is not None and call.response_sha256 is not None
        }
        binding = judge_reply_binding(receipt)
        replies = tuple(
            replace(reply, receipt_sha256=binding)
            if (reply.stage, reply.sha256) in hosted_replies
            else reply
            for reply in result.replies
        )
        return replace(
            result, evidence=AutoReferenceEvidence.model_validate(payload), replies=replies
        )

    def _language_decisions(
        self, ledger: RequirementLedger, original: PromptEnvelope, run: NegationRun | None
    ) -> Mapping[int, AuthorityDecision] | None:
        """The authority the ledger's language fields earn when the keyword judge reads them too.

        Needs ``language_fields.mode: required``, ``reviewed_second_reader.mode: judge`` and a
        ledger that carries the structure record; the judge verdicts are the ones the stage already
        asked for (no extra call). Without a judged run every segment has no second reader.
        """

        fields = self._planner_settings.language_fields
        if (
            fields.mode != "required"
            or fields.reviewed_second_reader.mode != "judge"
            or ledger.language_fields is None
        ):
            return None
        spans = [(item.index, item.start, item.end) for item in segment_prompt(original)]
        return ledger_segment_decisions(
            ledger,
            mode=fields.mode,
            listed=[(item.provider_id, item.model) for item in fields.authority],
            requirement_segments=requirement_segments(ledger, spans),
            verdicts=None if run is None else run.verdicts,
        )

    def _repair_mixed_spans(
        self,
        *,
        ledger: RequirementLedger,
        original: PromptEnvelope,
        extraction: KeywordExtraction,
        run: NegationRun | None,
        judge: Callable[[tuple[NegationQuestion, ...]], Mapping[str, str] | None] | None,
        runs: Sequence[NegationRun],
        extra_calls_left: int | None,
        owner_run_id: str,
        cancelled: Callable[[], bool],
    ) -> _EditRepair:
        """C11 e3 on the edit path: split what the negation judge did not affirm, judge again.

        A disputed requirement is an ENTITY whose checked planner item is affirmative and whose
        judge verdict is not ``affirmed``. It is split by the ledger's own planner identity; when
        affirmative ENTITY sub-spans are affirmed, each becomes a keyword under its split key
        (``split_key``), up to ``max_keywords``; the audit ledger is unchanged. Anything else
        keeps the exclusion and counts ``mixed_span_unrepaired``. Splits are bounded by
        ``mixed_span_repair_max_calls`` and, with the one re-judge, by the request's optional
        VLM calls (``extra_calls_left``).
        """

        unchanged = _EditRepair(extraction, None, (), 0)
        fields = self._planner_settings.language_fields
        budget = fields.mixed_span_repair_max_calls or 0
        if (
            fields.mode != "required"
            or budget == 0
            or judge is None
            or run is None
            or run.verdicts is None
            or extraction.failure is not None
        ):
            return unchanged
        limits = SplitLimits.from_profile(
            fields.mixed_span_repair_max_split_items, self._planner_settings.max_stated_items
        )
        verdicts = run.verdicts
        decisions = polarity_decisions(ledger, original, self._planner_settings)
        by_id = {item.id: item for item in ledger.requirements}
        position = {item.id: index for index, item in enumerate(ledger.requirements)}
        # Codex delta A: ledger order, so the calls, the re-judge questions and the outcomes have
        # one canonical order the replay rebuilds from the ledger (never from the evidence).
        disputed = sorted(
            (
                entry.requirement_id
                for entry in extraction.excluded
                if verdicts.get(entry.requirement_id, "affirmed") != "affirmed"
                and checked_item_ok(decisions.get(entry.requirement_id))
                and entry.requirement_id in by_id
                and by_id[entry.requirement_id].kind is RequirementKind.ENTITY
            ),
            key=position.__getitem__,
        )
        if not disputed:
            return unchanged
        # One optional call stays reserved for the re-judge (Q4).
        allowed = budget if extra_calls_left is None else min(budget, extra_calls_left - 1)
        splitter = self._span_splitter
        identity = _ledger_identity(ledger)
        raw = original.raw_content
        codes: dict[str, str] = {}
        pending: list[tuple[str, int, SplitQuery]] = []
        request_digests: list[str] = []
        # F2: one reply entry per sent call (``None`` when none came back); a requirement names
        # its call, so equal reply bytes of two parents with equal text stay two calls.
        reply_digests: list[str | None] = []
        split_replies: list[StoredReply] = []
        split_reply_of: dict[str, str] = {}
        split_call_of: dict[str, int] = {}
        unsupported: dict[str, tuple[tuple[int, int], ...]] = {}
        call_records: list[AutoReferenceCallRecord] = []
        calls = 0
        for parent_id in disputed:
            parent = by_id[parent_id]
            start, end = parent.source.start, parent.source.end
            code: str | None = None
            if calls >= allowed:
                code = SPLIT_BUDGET_EXHAUSTED
            elif splitter is None:
                code = SPLIT_ROUTE_UNSUPPORTED
            elif identity is None or splitter.identity != identity:
                code = SPLIT_IDENTITY_MISMATCH
            elif start is None or end is None:
                code = SPLIT_PARENT_UNBOUND
            elif any(parent_id in other.depends_on for other in ledger.requirements):
                code = SPLIT_DEPENDANTS
            elif cancelled():
                code = SPLIT_CANCELLED
            items: tuple[BoundSplitItem, ...] = ()
            sent: str | None = None
            received: SplitReply | None = None
            if code is None and splitter is not None and start is not None and end is not None:
                calls += 1
                timeout = fields.mixed_span_repair_timeout_seconds or 0.0
                code, items, sent, received = _split_blocking(
                    splitter, raw, (start, end), owner_run_id, timeout, limits
                )
                if sent is not None:
                    split_call_of[parent_id] = len(request_digests)
                    request_digests.append(sent)
                    reply_digests.append(None if received is None else received.sha256)
                else:
                    calls -= 1  # nothing was sent (the parent span did not render)
                if received is not None:
                    assert sent is not None  # a reply answers a sent request
                    split_reply_of[parent_id] = received.sha256
                    # The call record: the reply with the digest of the request bytes sent and
                    # the requirement it split (one record per call, even for equal bytes).
                    split_replies.append(
                        StoredReply(
                            stage="requirement_split_span",
                            sha256=received.sha256,
                            content=received.content,
                            request_sha256=sent,
                            owner=parent_id,
                        )
                    )
            if code is None:
                # Source order: sub-span ``n`` is the n-th admitted sub-span (``split_key``);
                # a sub-span that cannot be a keyword is recorded, never dropped (Q5).
                queries, refused = admitted_sub_spans(items, raw, parent_id, limits)
                if refused:
                    unsupported[parent_id] = refused
                if not queries:
                    code = SPLIT_NO_KEYWORD
                pending.extend((parent_id, number, query) for number, query in enumerate(queries))
            if code is not None:
                codes[parent_id] = code
            # Codex delta 2: the call record of this parent, written for every disputed parent
            # (also one never called), so the replay rebuilds which calls happened and how
            # each ended from the records, never from the evidence.
            call_records.append(
                AutoReferenceCallRecord(
                    kind="split",
                    ledger_sha256=ledger.sha256,
                    owner=parent_id,
                    call=split_call_of.get(parent_id),
                    request_sha256=sent,
                    reply_sha256=None if received is None else received.sha256,
                    provider_id=None if received is None else received.provider_id,
                    model_id=None if received is None else received.model_id,
                    code=code,
                )
            )
        chosen: dict[str, list[tuple[int, SplitQuery]]] = {}
        spans: dict[str, list[AutoMixedSpanSubSpan]] = {}
        rejudge_calls = 0
        rejudge_digests: tuple[str, ...] = ()
        rejudge_request: str | None = None
        if pending:
            questions = tuple(
                NegationQuestion(
                    requirement_id=split_key(parent_id, number + 1),
                    text=query.query,
                    excerpts=(raw[query.start : query.end],),
                )
                for parent_id, number, query in pending
            )
            before = len(runs)
            answers = judge(questions)
            rejudge_calls = 1
            rejudge_model: str | None = None
            if len(runs) > before:
                rejudge_digests = tuple(item.sha256 for item in runs[-1].replies)
                rejudge_request = runs[-1].request_sha256
                # The model the kept reply itself named (also for a reply kept on failure).
                rejudge_model = runs[-1].replies[0].model if runs[-1].replies else None
                # Round 4 (Q2): the profile has no separate re-judge model key, so the re-judge
                # must be answered by the model that answered the first judgement (current
                # behaviour, never a source constant); another model is a recorded refusal.
                if rejudge_digests and rejudge_model != run.model:
                    answers = None
            call_records.append(
                AutoReferenceCallRecord(
                    kind="rejudge",
                    ledger_sha256=ledger.sha256,
                    owner=None,
                    call=None if rejudge_request is None else 0,
                    request_sha256=rejudge_request,
                    reply_sha256=rejudge_digests[0] if rejudge_digests else None,
                    provider_id=None,
                    model_id=rejudge_model if rejudge_digests else None,
                    code=SPLIT_REJUDGE_FAILED if answers is None else None,
                )
            )
            for (parent_id, number, query), question in zip(pending, questions, strict=True):
                said = None if answers is None else answers.get(question.requirement_id)
                # Allowlist: anything but the three closed verdicts is recorded ``unknown``.
                verdict: Literal["affirmed", "negated", "unknown"] = (
                    "affirmed"
                    if said == "affirmed"
                    else "negated"
                    if said == "negated"
                    else "unknown"
                )
                spans.setdefault(parent_id, []).append(
                    AutoMixedSpanSubSpan(start=query.start, end=query.end, verdict=verdict)
                )
                if answers is None:
                    codes[parent_id] = SPLIT_REJUDGE_FAILED
                elif verdict == "affirmed":
                    chosen.setdefault(parent_id, []).append((number + 1, query))
            for parent_id, _, _ in pending:
                if answers is not None and parent_id not in chosen:
                    codes[parent_id] = SPLIT_NOT_AFFIRMED
        candidates = list(extraction.candidates)
        requested = sum(item.status == "request" for item in candidates)
        for parent_id in disputed:
            # C11 round 2: every affirmed sub-span is its own keyword under its split key; the
            # covering edits of the ledger parent carry all of them (one edit, one requirement).
            for number, picked in chosen.get(parent_id, ()):
                status: KeywordStatus = "request"
                if requested >= self._settings.max_keywords:
                    status = "keyword_limit_exceeded"
                else:
                    requested += 1
                bound_text = raw[picked.start : picked.end]
                candidates.append(
                    KeywordCandidate(
                        keyword_id=f"K{len(candidates) + 1}",
                        requirement_id=split_key(parent_id, number),
                        query=picked.query,
                        status=status,
                        stated_attributes=picked.stated_attributes,
                        ledger_requirement_id=parent_id,
                        subject=bound_text,
                        source_span=(picked.start, picked.end),
                        source_span_text=bound_text,
                    )
                )
        evidence = AutoMixedSpanRepair(
            template_id=SPLIT_TEMPLATE_ID,
            template_sha256=SPLIT_TEMPLATE_SHA256,
            split_calls=calls,
            split_request_sha256s=tuple(request_digests),
            split_reply_sha256s=tuple(reply_digests),
            rejudge_calls=rejudge_calls,
            rejudge_reply_sha256s=rejudge_digests,
            rejudge_request_sha256=rejudge_request,
            call_records_sha256=call_records_digest(call_records),
            outcomes=tuple(
                AutoMixedSpanOutcome(
                    requirement_id=parent_id,
                    code=None if parent_id in chosen else codes[parent_id],
                    parent_start=by_id[parent_id].source.start,
                    parent_end=by_id[parent_id].source.end,
                    split_reply_sha256=split_reply_of.get(parent_id),
                    sub_spans=tuple(sorted(spans.get(parent_id, ()), key=lambda item: item.start)),
                    split_call=split_call_of.get(parent_id),
                    unsupported_sub_spans=tuple(
                        AutoUnsupportedSubSpan(start=start, end=end)
                        for start, end in unsupported.get(parent_id, ())
                    ),
                )
                for parent_id in disputed
            ),
        )
        repaired = replace(
            extraction,
            candidates=tuple(candidates),
            excluded=tuple(
                entry for entry in extraction.excluded if entry.requirement_id not in chosen
            ),
            admission=merge_admission(
                extraction.admission, {ADMISSION_MIXED_SPAN_UNREPAIRED: len(codes)}
            ),
        )
        return _EditRepair(
            repaired, evidence, tuple(split_replies), calls + rejudge_calls, tuple(call_records)
        )

    def _prepare_stage_audit(
        self,
        *,
        request: CorrectionRequest,
        original: PromptEnvelope,
        source: LocalImageAttachment,
        explicit_references: bool,
        ledger: RequirementLedger,
        plan: AuditPlan,
        cancelled: Callable[[], bool],
        frozen: FrozenBundleInput | None,
        merged: MergedConceptInput | None,
        model_writer: ReaderIdentity | None,
        count_review: StagedCountReview | None,
        deadline_monotonic: float | None,
    ) -> AutoReferenceStageResult | _PreparedAudit:
        settings = self._settings
        if merged is not None:
            # R3-MERGED-VLM: the merged concept judgement and the keyword negation judge never
            # both decide, and the verdicts must answer this very request and ledger.
            if self._negation_judge is not None:
                raise ValueError("a merged concept judgement replaces the negation judge")
            if (
                merged.evidence.ledger_sha256 != ledger.sha256
                or merged.evidence.request_sha256 != ledger.original_prompt_sha256
            ):
                raise ValueError("the merged concept judgement answers another request")
        try:
            request.policy.extra_vlm_calls_limit()
        except ExtraVlmCallsUnresolvedError:
            # An unresolved limit is never unlimited: refuse before any optional call is made.
            return AutoReferenceStageResult(
                evidence=_evidence(
                    settings,
                    ledger,
                    failure=EXTRA_VLM_CALLS_UNRESOLVED_FAILURE,
                    execution_extra_calls=None,
                    execution_unlimited=False,
                    negation=self._negation_record(ledger, None),
                ),
                plan=plan,
            )
        if explicit_references:
            return AutoReferenceStageResult(
                evidence=_evidence(
                    settings,
                    ledger,
                    failure=EXPLICIT_REFERENCES_PRESENT,
                    execution_extra_calls=request.policy.extra_vlm_calls_left(),
                    execution_unlimited=request.policy.extra_vlm_calls_limit() is None,
                    negation=self._negation_record(ledger, None),
                ),
                plan=plan,
            )
        negation_runs: list[NegationRun] = []
        negation_judge = self._negation_judge

        second_reader = self._second_reader
        reader_model = None if self._reader_identity is None else self._reader_identity["model_id"]

        def judge_negation(questions: tuple[NegationQuestion, ...]) -> Mapping[str, str] | None:
            assert negation_judge is not None and self._negation_timeout > 0
            if second_reader and count_review is not None and count_review.run is not None:
                run = count_review.run
                if questions != count_review.questions:
                    run = replace(
                        run, verdicts=None, failure="count_reader_polarity_cohort_mismatch"
                    )
                elif cancelled():
                    run = replace(run, verdicts=None, failure="cancelled")
                negation_runs.append(run)
                return run.verdicts
            # The cloud policy is bound where the call is made (a ContextVar is per thread); a
            # request without it makes the cloud reader refuse before any provider call.
            with bound_reader_request_policy(request.policy.allow_cloud is True):
                run = run_negation_judgement(
                    negation_judge,
                    questions=questions,
                    request_text=original.raw_content,
                    ledger=ledger,
                    timeout_seconds=self._negation_timeout,
                    owner_run_id=judge_owner_run_id(request.request_id, KIND_NEGATION),
                    cancelled=cancelled,
                )
            if second_reader and run.verdicts is not None:
                # Fail closed: a verdict that arrives after a cancel starts nothing, and a reply
                # that names a model other than the configured reader is not that reader's reading.
                # ``model_identity`` is the proof (an alias proves nothing); the evidence records
                # ``model``, which must then be the configured id too.
                if cancelled():
                    run = replace(run, verdicts=None, failure="cancelled")
                elif not (
                    # Exactly one reply backs the verdicts; with several, none may be accepted
                    # on the strength of another.
                    len(run.replies) == 1
                    and run.replies[0].model_identity == reader_model
                    and run.replies[0].model == reader_model
                ):
                    run = replace(run, verdicts=None, failure=READER_MODEL_MISMATCH)
            negation_runs.append(run)
            return run.verdicts

        extraction = extract_reference_keywords(
            ledger,
            plan,
            original=original,
            planner_settings=self._planner_settings,
            max_keywords=settings.max_keywords,
            negation_judge=None if negation_judge is None else judge_negation,
            second_reader=second_reader,
        )
        negation_run = negation_runs[-1] if negation_runs else None
        language_decisions = self._language_decisions(ledger, original, negation_run)
        negation = self._negation_record(
            ledger, negation_run, rejected=extraction.failure is not None
        )
        negation_replies = tuple(
            StoredReply(stage="negation_judgement", sha256=item.sha256, content=item.content)
            for item in (() if negation_run is None else negation_run.replies)
        )
        first_runs = len(negation_runs)
        repair = self._repair_mixed_spans(
            ledger=ledger,
            original=original,
            extraction=extraction,
            run=negation_run,
            # No split route under the second reader: a sub-span is not a checked planner item.
            judge=None if negation_judge is None or second_reader else judge_negation,
            runs=negation_runs,
            extra_calls_left=request.policy.extra_vlm_calls_left(),
            owner_run_id=f"{request.request_id}.auto-reference-split"[:256],
            cancelled=cancelled,
        )
        extraction = repair.extraction
        if len(negation_runs) > first_runs:
            # The re-judge of split keywords is stored as a call record: its reply with the
            # digest of the request bytes sent (question list included), which the replay
            # re-renders from the ledger and the stored split records (Codex delta A).
            rejudge_run = negation_runs[-1]
            negation_replies = (
                *negation_replies,
                *(
                    StoredReply(
                        stage="negation_judgement",
                        sha256=item.sha256,
                        content=item.content,
                        request_sha256=rejudge_run.request_sha256,
                    )
                    for item in rejudge_run.replies
                ),
            )
        negation_replies = (*negation_replies, *repair.replies)
        repair_spent = repair.spent
        catalogue_outcomes: dict[str, str] | None = None
        retrieved: RetrievedBundle | None = None
        failure: str | None = None
        failure_detail: AutoRetrievalFailureDetail | None = None
        frozen_reuse_refused = False
        # Q5 (fixes round-1 F8): a frozen bundle is keyed by the generation job's keywords and
        # cannot prove an edit sub-span, so frozen reuse with a sub-span keyword is refused.
        sub_spans = any(item.ledger_requirement_id is not None for item in extraction.candidates)
        if (
            frozen is not None
            and settings.catalogue is None
            and not sub_spans
            and settings.frozen_reuse_unproven_negation == "allow"
            and (
                extraction.failure == NEGATION_SCOPE_UNPROVEN
                or any(item.reason == NEGATION_SCOPE_UNPROVEN for item in extraction.excluded)
            )
            and not cancelled()
        ):
            frozen_keywords = () if frozen.retrieved is None else frozen.retrieved.bundle.keywords
            alternative = extract_reference_keywords(
                ledger,
                plan,
                original=original,
                planner_settings=self._planner_settings,
                max_keywords=settings.max_keywords,
                negation_judge=None
                if negation_judge is None
                else lambda _: None if negation_run is None else negation_run.verdicts,
                frozen_requirement_ids=frozenset(
                    item.requirement_id for item in frozen_keywords if item.status == "matched"
                ),
            )
            if alternative.frozen_unproven_ids or (
                frozen.retrieved is None
                and any(item.reason == NEGATION_SCOPE_UNPROVEN for item in alternative.excluded)
            ):
                retrieved, failure = self._use_frozen(frozen, ledger, alternative.requested)
                frozen_reuse_refused = failure is not None
                if retrieved is not None:
                    extraction = alternative
                elif extraction.failure is not None:
                    extraction = replace(
                        extraction,
                        excluded=(
                            *alternative.excluded,
                            *(
                                AutoExcludedRequirement(
                                    requirement_id=item, reason=NEGATION_SCOPE_UNPROVEN
                                )
                                for item in alternative.frozen_unproven_ids
                            ),
                        ),
                    )
        if extraction.failure is not None:
            return AutoReferenceStageResult(
                evidence=_evidence(
                    settings,
                    ledger,
                    failure=failure or NEGATION_SCOPE_UNPROVEN,
                    execution_extra_calls=request.policy.extra_vlm_calls_left(),
                    execution_unlimited=request.policy.extra_vlm_calls_limit() is None,
                    negation=negation,
                    excluded=extraction.excluded,
                    frozen_reuse_refused=frozen_reuse_refused,
                ),
                plan=plan,
                replies=negation_replies,
                # Empty here: the repair runs only when extraction has not failed.
                calls=repair.calls,
                language_decisions=language_decisions,
            )
        requested = extraction.requested
        if requested and retrieved is None and failure is None:
            if frozen is not None and sub_spans:
                failure = FROZEN_BUNDLE_KEYWORD_MISMATCH
            elif frozen is not None:
                if settings.catalogue is not None and not frozen.catalogue_bound:
                    failure = "frozen_catalogue_authority_unavailable"
                else:
                    retrieved, failure = self._use_frozen(frozen, ledger, requested)
                    if settings.catalogue is not None and retrieved is not None:
                        frozen_ids = {item.requirement_id for item in retrieved.bundle.keywords}
                        catalogue_outcomes = {
                            item.requirement_id: (
                                "frozen_catalogue_bound"
                                if item.requirement_id in frozen_ids
                                else "frozen_catalogue_unselected"
                            )
                            for item in requested
                        }
            else:
                retrieved, failure, failure_detail, catalogue_outcomes, selection_calls = (
                    self._retrieve(
                        request,
                        ledger,
                        requested,
                        cancelled,
                        repair_spent,
                        deadline_monotonic=deadline_monotonic,
                    )
                )
                repair_spent += selection_calls
        bundle = None if retrieved is None else retrieved.bundle
        statuses = (
            {} if bundle is None else {item.requirement_id: item.status for item in bundle.keywords}
        )
        resolutions: dict[str, str] = {}
        for candidate in extraction.candidates:
            status = statuses.get(candidate.requirement_id)
            resolutions[candidate.keyword_id] = (
                status
                if candidate.status == "request" and status is not None
                else "retrieval_unavailable"
            )
        # A matched keyword whose concept is not kept (not wanted, no verdict, unbound or
        # ambiguous) is neither audited nor sent; the evidence validator re-derives this.
        concept_drops: dict[str, DecisionReason] = {}
        if merged is not None:
            for candidate in extraction.candidates:
                if resolutions[candidate.keyword_id] != "matched":
                    continue
                reason = edit_reason_for(candidate.requirement_id, merged.evidence)
                if reason is not None:
                    concept_drops[candidate.keyword_id] = cast(DecisionReason, reason)
        verdicts: dict[str, AuditVerdict] = {
            item.keyword_id: "not_audited" for item in extraction.candidates
        }
        consistency: dict[str, ReferenceConsistency] = {
            item.keyword_id: "not_audited" for item in extraction.candidates
        }
        audit_template: str | None = None
        replies: list[StoredReply] = []
        audit_extra_spent = 0
        catalogue_references: tuple[AutoCatalogueReference, ...] | None = None
        material_blobs: Mapping[str, bytes] = {} if retrieved is None else retrieved.blobs
        if retrieved is not None:
            # T2: every matched keyword is audited in both triggers; the audit is also
            # the consistency check of its reference against the stated attributes.
            to_audit = [
                candidate
                for candidate in extraction.candidates
                if resolutions[candidate.keyword_id] == "matched"
                and candidate.keyword_id not in concept_drops
            ]
            if settings.catalogue is not None:
                (catalogue_references, material_blobs, audit_template, audit_extra_spent) = (
                    self._audit_catalogue(
                        retrieved,
                        extraction.candidates,
                        to_audit,
                        source=source,
                        request=request,
                        spent=repair_spent,
                        cancelled=cancelled,
                        verdicts=verdicts,
                        consistency=consistency,
                        replies=replies,
                        admitted=None if frozen is None else frozen.kept_bindings,
                    )
                )
            elif to_audit:
                for candidate in to_audit:
                    verdicts[candidate.keyword_id] = "unsupported"
                    consistency[candidate.keyword_id] = "unknown"
                items, _missing, owners = audit_items(
                    retrieved.bundle,
                    retrieved.blobs,
                    [(candidate, candidate.requirement_id) for candidate in to_audit],
                )
                anchor = self._source_attachment(source) if items else None
                if items and anchor is not None and not cancelled():
                    run = run_reference_audit(
                        self._judge,
                        source=anchor,
                        items=items,
                        max_references_per_call=settings.max_audit_reference_images,
                        # The C11 e3 split and re-judge calls are already spent (Q4).
                        max_extra_calls=request.policy.extra_vlm_calls_left(repair_spent),
                        owner_run_id=judge_owner_run_id(request.request_id, KIND_AUDIT),
                        remaining_seconds=lambda: 0.0 if cancelled() else 1.0,
                    )
                    audit_extra_spent = max(0, run.attempted_calls - 1)
                    for keyword_id, (verdict, agreement) in aggregate_reference_audit(
                        run, owners
                    ).items():
                        verdicts[keyword_id] = verdict
                        consistency[keyword_id] = agreement
                    if run.calls:
                        audit_template = run.template_sha256
                        replies.extend(
                            StoredReply(
                                stage="reference_audit", sha256=item.sha256, content=item.content
                            )
                            for item in run.replies
                        )
        audit_digests = tuple(item.sha256 for item in replies)
        planned = tuple(
            PlannedKeyword(
                candidate=candidate,
                resolution=resolutions[candidate.keyword_id],
                audit_verdict=verdicts[candidate.keyword_id],
                consistency=consistency[candidate.keyword_id],
                concept_drop=concept_drops.get(candidate.keyword_id),
            )
            for candidate in extraction.candidates
        )
        contributors = ledger_model_authors(ledger) if self._model_text_reader is not None else ()
        if contributors is None:
            model_writer = None
        return _PreparedAudit(
            retrieved=retrieved,
            bundle=bundle,
            material_blobs=material_blobs,
            planned=planned,
            excluded=extraction.excluded,
            failure=failure,
            failure_detail=failure_detail,
            audit_template=audit_template,
            audit_calls=len(audit_digests),
            audit_digests=audit_digests,
            negation=negation,
            negation_replies=negation_replies,
            replies=tuple(replies),
            repair=repair,
            merged=merged,
            frozen_unproven_ids=extraction.frozen_unproven_ids,
            frozen_reuse_refused=frozen_reuse_refused,
            catalogue_outcomes=catalogue_outcomes,
            catalogue_references=catalogue_references,
            model_writer=model_writer,
            model_contributors=tuple(contributors or ()),
            language_decisions=language_decisions,
            repair_spent=repair_spent,
            audit_extra_spent=audit_extra_spent,
        )

    def _build_evidence(
        self,
        *,
        request: CorrectionRequest,
        ledger: RequirementLedger,
        prepared: _PreparedAudit,
        outcomes: tuple[AutoKeywordOutcome, ...],
        placement_response_sha256s: tuple[str, ...],
        plan_synthesis: Any,
        model_text_reading: Any,
        placement_extra_spent: int,
    ) -> AutoReferenceEvidence:
        settings = self._settings
        bundle = prepared.bundle
        extra_left = request.policy.extra_vlm_calls_left(
            prepared.repair_spent + prepared.audit_extra_spent + placement_extra_spent
        )
        return AutoReferenceEvidence(
            schema_version=evidence_version(prepared.repair.evidence),
            trigger=settings.trigger,
            ledger_sha256=ledger.sha256,
            destination="local",
            bundle_id=None if bundle is None else bundle.bundle_id,
            bundle_sha256=None if bundle is None else bundle.bundle_sha256,
            threshold_set_digest=None if bundle is None else bundle.threshold_set_digest,
            request_sha256=None if bundle is None else bundle.request_sha256,
            keywords=outcomes,
            excluded=prepared.excluded,
            retrieval_failure=prepared.failure,
            retrieval_failure_detail=prepared.failure_detail,
            audit_template_sha256=prepared.audit_template,
            audit_calls=prepared.audit_calls,
            execution_extra_vlm_calls_remaining=extra_left if settings.multipass.enabled else None,
            execution_extra_vlm_calls_unlimited=settings.multipass.enabled
            and request.policy.extra_vlm_calls_limit() is None,
            audit_response_sha256s=prepared.audit_digests,
            placement_response_sha256s=placement_response_sha256s,
            plan_synthesis=plan_synthesis,
            model_text_reading=model_text_reading,
            cap_reasons=cap_reasons_for(
                outcomes,
                retrieval_failure=prepared.failure,
                excluded=prepared.excluded,
                frozen_reused_under_unproven_negation=bool(prepared.frozen_unproven_ids),
                catalogue_selection=prepared.catalogue_outcomes,
            ),
            negation_judgement=prepared.negation,
            frozen_reused_under_unproven_negation=bool(prepared.frozen_unproven_ids),
            frozen_reuse_refused_under_unproven_negation=prepared.frozen_reuse_refused,
            frozen_unproven_requirement_ids=prepared.frozen_unproven_ids,
            merged_concepts=None if prepared.merged is None else prepared.merged.evidence,
            mixed_span_repair=prepared.repair.evidence,
            catalogue_selection=prepared.catalogue_outcomes,
            catalogue_references=prepared.catalogue_references,
            frozen_candidate_count=(
                None if bundle is None else sum(len(row.entries) for row in bundle.keywords)
            ),
            empty_pool_requirement_ids=(
                ()
                if bundle is None
                else tuple(
                    row.requirement_id for row in bundle.keywords if row.above_threshold_count == 0
                )
            ),
            part_delivery=(
                None if bundle is None or bundle.picture_selection is None else self._part_delivery
            ),
        )

    def _has_editor_entries(
        self,
        bundle: AutoReferenceBundle | None,
        catalogue_references: tuple[AutoCatalogueReference, ...] | None,
    ) -> Callable[[str], bool]:
        return lambda requirement_id: (
            bundle is not None
            and (
                bool(editor_entries(bundle, requirement_id))
                if catalogue_references is None
                else any(
                    row.requirement_id == requirement_id and row.verified
                    for row in catalogue_references
                )
            )
        )

    def _blobs_mapping(
        self, retrieved: RetrievedBundle, material_blobs: Mapping[str, bytes]
    ) -> Mapping[str, tuple[str, bytes]]:
        media = {
            entry.blob.blob_id: entry.blob.media_type
            for keyword in retrieved.bundle.keywords
            for entry in keyword.entries
        }
        return MappingProxyType(
            {blob_id: (media[blob_id], data) for blob_id, data in material_blobs.items()}
        )

    def _run_for_placement(
        self,
        *,
        request: CorrectionRequest,
        original: PromptEnvelope,
        source: LocalImageAttachment,
        explicit_references: bool,
        ledger: RequirementLedger,
        stopped_plan: AuditPlan,
        placement_proposal: PendingPlacementEvidence,
        context: AuditPlanValidationContext,
        cancelled: Callable[[], bool],
        frozen: FrozenBundleInput | None,
        merged: MergedConceptInput | None,
        model_writer: ReaderIdentity | None,
        placement_answerers: tuple[str, ...],
        count_review: StagedCountReview | None,
        deadline_monotonic: float | None,
    ) -> AutoReferenceStageResult:
        prepared = self._prepare_stage_audit(
            request=request,
            original=original,
            source=source,
            explicit_references=explicit_references,
            ledger=ledger,
            plan=stopped_plan,
            cancelled=cancelled,
            frozen=frozen,
            merged=merged,
            model_writer=model_writer,
            count_review=count_review,
            deadline_monotonic=deadline_monotonic,
        )
        if isinstance(prepared, AutoReferenceStageResult):
            return replace(
                prepared,
                plan=stopped_plan,
                placement_proposal=placement_proposal,
                placement_answerers=placement_answerers,
            )
        contributors: tuple[ReaderIdentity, ...] = (
            *prepared.model_contributors,
            *(
                (
                    ReaderIdentity(prepared.model_writer.provider_id, ans)
                    for ans in placement_answerers
                )
                if prepared.model_writer is not None
                else ()
            ),
        )
        decided = plan_placement_references(
            prepared.planned,
            proposal=placement_proposal,
            ledger=ledger,
            request=request,
            bundle=prepared.bundle,
            settings=self._synthesis,
            context=context,
            has_editor_entries=self._has_editor_entries(
                prepared.bundle, prepared.catalogue_references
            ),
            placement_limits=self._placement_limits,
            cancelled=cancelled,
            model_text_reader=self._model_text_reader,
            model_writer=prepared.model_writer,
            model_contributors=contributors,
            reference_roster=(
                source.manifest.sha256,
                *(hashlib.sha256(value).hexdigest() for value in prepared.material_blobs.values()),
            ),
        )
        evidence = self._build_evidence(
            request=request,
            ledger=ledger,
            prepared=prepared,
            outcomes=decided.outcomes,
            placement_response_sha256s=(),
            plan_synthesis=None,
            model_text_reading=decided.model_text_reading,
            placement_extra_spent=0,
        )
        stored = (
            *prepared.negation_replies,
            *(() if prepared.merged is None else prepared.merged.replies),
            *prepared.replies,
        )
        replay_split_repair(
            evidence,
            prompt=original.raw_content,
            ledger=ledger,
            replies=(*stored, *prepared.repair.calls),
            identity=_ledger_identity(ledger),
            records_format=AUTO_REFERENCE_RECORDS_CURRENT,
            limits=SplitLimits.optional(
                self._planner_settings.language_fields.mixed_span_repair_max_split_items,
                self._planner_settings.max_stated_items,
            ),
        )
        retrieved = prepared.retrieved
        return AutoReferenceStageResult(
            evidence=evidence,
            plan=stopped_plan,
            language_decisions=prepared.language_decisions,
            bundle_bytes=None if retrieved is None else retrieved.bundle_bytes,
            blobs=(
                MappingProxyType({})
                if retrieved is None
                else self._blobs_mapping(retrieved, prepared.material_blobs)
            ),
            replies=stored,
            calls=prepared.repair.calls,
            placement_proposal=decided.proposal,
            placement_answerers=placement_answerers,
        )

    def _run(
        self,
        *,
        request: CorrectionRequest,
        original: PromptEnvelope,
        source: LocalImageAttachment,
        explicit_references: bool,
        ledger: RequirementLedger,
        plan: AuditPlan,
        context: AuditPlanValidationContext,
        cancelled: Callable[[], bool],
        frozen: FrozenBundleInput | None,
        merged: MergedConceptInput | None,
        model_writer: ReaderIdentity | None,
        count_review: StagedCountReview | None,
        deadline_monotonic: float | None,
    ) -> AutoReferenceStageResult:
        prepared = self._prepare_stage_audit(
            request=request,
            original=original,
            source=source,
            explicit_references=explicit_references,
            ledger=ledger,
            plan=plan,
            cancelled=cancelled,
            frozen=frozen,
            merged=merged,
            model_writer=model_writer,
            count_review=count_review,
            deadline_monotonic=deadline_monotonic,
        )
        if isinstance(prepared, AutoReferenceStageResult):
            return prepared
        placement = None
        placement_extra_spent = 0
        transport = self._placement_transport
        if self._placement_limits is not None and transport is not None:

            def debit_placement(**kwargs: Any) -> Any:
                nonlocal placement_extra_spent
                try:
                    result = transport(**kwargs)
                except QwenClientError as error:
                    placement_extra_spent = max(
                        error.extra_calls_attempted, len(error.raw_responses) - 1
                    )
                    raise
                placement_extra_spent = max(int(result.repaired), len(result.raw_responses) - 1)
                return result

            placement = PlacementSupport(
                limits=self._placement_limits,
                transport=debit_placement,
                source=source,
                original_prompt=request.original_prompt,
                owner_run_id=f"{request.request_id}.auto-reference-placement"[:256],
                max_extra_calls=request.policy.extra_vlm_calls_left(
                    prepared.repair_spent + prepared.audit_extra_spent
                ),
                writer_provider_id=self._placement_writer_provider_id,
            )
        # Decision 555: a cloud placement transport names the job by this digest and is told the
        # request policy's cloud permission itself (it refuses without it, whatever ran before).
        digest_token = PLACEMENT_ORIGINAL_PROMPT_SHA256.set(
            hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest()
        )
        cloud_token = PLACEMENT_ALLOW_CLOUD.set(request.policy.allow_cloud is True)
        try:
            decided = plan_reference_edits(
                prepared.planned,
                plan=plan,
                ledger=ledger,
                bundle=prepared.bundle,
                settings=self._synthesis,
                context=context,
                policy=request.policy,
                has_editor_entries=self._has_editor_entries(
                    prepared.bundle, prepared.catalogue_references
                ),
                placement=placement,
                cancelled=cancelled,
                model_text_reader=self._model_text_reader,
                model_writer=prepared.model_writer,
                model_contributors=prepared.model_contributors,
                reference_roster=(
                    source.manifest.sha256,
                    *(
                        hashlib.sha256(value).hexdigest()
                        for value in prepared.material_blobs.values()
                    ),
                ),
            )
        finally:
            PLACEMENT_ALLOW_CLOUD.reset(cloud_token)
            PLACEMENT_ORIGINAL_PROMPT_SHA256.reset(digest_token)
        cloud_calls: tuple[AuditCallRecord, ...] = ()
        if (
            decided.placement_proposal is not None
            and decided.placement_prompt is not None
            and decided.placement_replies
            and decided.placement_replies[-1].provider_id in {PROVIDER_CLAUDE, PROVIDER_GEMINI}
        ):
            cloud_calls = _cloud_placement_calls(
                decided.placement_replies, decided.placement_prompt
            )
        placement_replies = tuple(
            StoredReply(
                stage="placement",
                sha256=item.sha256,
                content=item.content,
                picture_proof=(
                    _placement_picture_proof(str(item.provider_id), index, cloud_calls[index - 1])
                    if cloud_calls
                    else None
                ),
            )
            for index, item in enumerate(decided.placement_replies, start=1)
        )
        evidence = self._build_evidence(
            request=request,
            ledger=ledger,
            prepared=prepared,
            outcomes=decided.outcomes,
            placement_response_sha256s=tuple(item.sha256 for item in placement_replies),
            plan_synthesis=decided.synthesis,
            model_text_reading=decided.model_text_reading,
            placement_extra_spent=placement_extra_spent,
        )
        stored = (
            *prepared.negation_replies,
            *(() if prepared.merged is None else prepared.merged.replies),
            *prepared.replies,
            *placement_replies,
        )
        # F1 self-check: the evidence this stage writes must replay from the bytes it stores.
        replay_split_repair(
            evidence,
            prompt=original.raw_content,
            ledger=ledger,
            replies=(*stored, *prepared.repair.calls),
            identity=_ledger_identity(ledger),
            # This code writes the current record format (the store stamps new jobs with it).
            records_format=AUTO_REFERENCE_RECORDS_CURRENT,
            limits=SplitLimits.optional(
                self._planner_settings.language_fields.mixed_span_repair_max_split_items,
                self._planner_settings.max_stated_items,
            ),
        )
        pending = (
            None
            if decided.placement_proposal is None
            else PendingPlacementEvidence.from_execution(decided.placement_proposal)
        )
        receipt: QwenAuditExecutionReceipt | AuditExecutionReceiptV2 | None = None
        prompt_digest = None
        placement_answerers: tuple[str, ...] = ()
        if pending is not None:
            assert decided.placement_prompt is not None and decided.placement_replies
            response = decided.placement_replies[-1]
            if cloud_calls:
                receipt = _cloud_placement_receipt(
                    request=request,
                    ledger=ledger,
                    plan=plan,
                    provider=str(response.provider_id),
                    calls=cloud_calls,
                )
            else:
                receipt = QwenAuditExecutionReceipt(
                    request_id=request.request_id,
                    source_sha256=request.source_sha256,
                    original_prompt_sha256=ledger.original_prompt_sha256,
                    plan_sha256=canonical_plan_sha256(plan),
                    model_id=response.model_identity or response.model,
                    response_stage="schema_repair"
                    if response.stage == "schema_repair"
                    else "audit_plan",
                    response_sha256=response.sha256,
                    # Protocol-bound locator of the exact stored reply, not a filesystem path.
                    response_artifact_relative_path="auto-reference-reply/" + response.sha256,
                )
            placement_answerers = tuple(
                dict.fromkeys(
                    item.model_identity or item.model for item in decided.placement_replies
                )
            )
            if (
                not placement_answerers
                or any(not item for item in placement_answerers)
                or (receipt.model_id not in placement_answerers)
            ):
                raise ValueError("placement answerers are empty or unbound")
            prompt_digest = hashlib.sha256(
                (
                    decided.placement_prompt.system_text + "\0" + decided.placement_prompt.user_text
                ).encode()
            ).hexdigest()
        retrieved = prepared.retrieved
        if retrieved is None:
            return AutoReferenceStageResult(
                evidence=evidence,
                plan=decided.plan,
                replies=stored,
                calls=prepared.repair.calls,
                language_decisions=prepared.language_decisions,
            )
        return AutoReferenceStageResult(
            evidence=evidence,
            plan=decided.plan,
            language_decisions=prepared.language_decisions,
            bundle_bytes=retrieved.bundle_bytes,
            blobs=self._blobs_mapping(retrieved, prepared.material_blobs),
            replies=stored,
            calls=prepared.repair.calls,
            placement_proposal=pending,
            placement_receipt=receipt,
            placement_answerers=placement_answerers,
            placement_prompt_sha256=prompt_digest,
        )

    def _audit_catalogue(
        self,
        retrieved: RetrievedBundle,
        candidates: Sequence[KeywordCandidate],
        to_audit: Sequence[KeywordCandidate],
        *,
        source: LocalImageAttachment,
        request: CorrectionRequest,
        spent: int,
        cancelled: Callable[[], bool],
        verdicts: dict[str, AuditVerdict],
        consistency: dict[str, ReferenceConsistency],
        replies: list[StoredReply],
        admitted: frozenset[tuple[str, str, str, str]] | None = None,
    ) -> tuple[tuple[AutoCatalogueReference, ...], dict[str, bytes], str | None, int]:
        catalogue = self._settings.catalogue
        assert catalogue is not None
        per_keyword = self._settings.per_keyword_max_references
        per_call = self._settings.max_audit_reference_images
        extra = request.policy.extra_vlm_calls_left(spent)
        call_limit = None if extra is None else 1 + extra
        eligible = {item.requirement_id for item in to_audit}
        dispositions: dict[tuple[str, str], AutoCatalogueReference] = {}
        primary: list[tuple[KeywordCandidate, AutoBundleEntry]] = []
        reserve: dict[str, deque[AutoBundleEntry]] = {}
        kept: dict[str, list[tuple[AutoBundleEntry, str, bytes]]] = {}
        template: str | None = None
        calls = 0
        vacancies: dict[str, int] = {}
        snippets: dict[str, KeywordCandidate] = {}

        def mark(item: KeywordCandidate, entry: AutoBundleEntry, outcome: Any) -> None:
            dispositions[(item.requirement_id, entry.record_id)] = AutoCatalogueReference(
                requirement_id=item.requirement_id,
                record_id=entry.record_id,
                disposition=outcome,
            )

        for item in candidates:
            snippets[item.requirement_id] = item
            entries = catalogue_editor_entries(retrieved.bundle, item.requirement_id)
            for entry, compatible in entries:
                mark(item, entry, "not_audited" if compatible else "identity_conflict")
            if admitted is not None:
                refused = {
                    entry.record_id
                    for entry, _ in entries
                    if _binding_identity(item.requirement_id, entry) not in admitted
                }
                if not any(
                    entry.record_id in refused and not entry.reserve for entry, _ in entries
                ):
                    # Only unused reserves are missing: the generation never judged them.
                    refused = set()
                for entry, _ in entries:
                    if entry.record_id in refused:
                        mark(item, entry, "generation_refused")
                entries = tuple(row for row in entries if row[0].record_id not in refused)
            if item.requirement_id not in eligible:
                continue
            verdicts[item.keyword_id] = "unsupported"
            consistency[item.keyword_id] = "unknown"
            usable = [entry for entry, compatible in entries if compatible]
            if any(entry.reserve is not None for entry, _ in entries):
                primaries = [entry for entry in usable if not entry.reserve]
                extras = [entry for entry in usable if entry.reserve]
            else:
                primaries = usable[:per_keyword]
                extras = usable[per_keyword:]
            primary.extend((item, entry) for entry in primaries[:per_keyword])
            extras = extras[: catalogue.reserve_per_keyword]
            reserve[item.requirement_id] = deque(extras)
            for entry in extras:
                mark(item, entry, "reserve_unused")

        anchor = self._source_attachment(source) if primary else None

        def audit(
            rows: Sequence[tuple[KeywordCandidate, AutoBundleEntry]], *, refill: bool
        ) -> None:
            nonlocal calls, template
            if anchor is None:
                return
            for start in range(0, len(rows), per_call):
                if cancelled() or (call_limit is not None and calls >= call_limit):
                    return
                items: list[JudgedItem] = []
                bound: list[tuple[KeywordCandidate, AutoBundleEntry, bytes]] = []
                for item, entry in rows[start : start + per_call]:
                    expiry = entry.rights.expires_at
                    if refill and expiry is not None and expiry <= self._clock():
                        mark(item, entry, "blob_unavailable")
                        continue
                    try:
                        data = retrieved.blobs[entry.blob.blob_id]
                    except (AutoReferenceClientError, KeyError):
                        mark(item, entry, "blob_unavailable")
                        continue
                    item_id = f"{item.keyword_id}_reference_{entry.rank}"
                    items.append(
                        JudgedItem(
                            keyword_id=item_id,
                            description=item.query,
                            reference=inline_reference(entry, data, keyword_id=item_id),
                            stated_attributes=item.stated_attributes,
                        )
                    )
                    bound.append((item, entry, data))
                if not items:
                    continue
                run = run_reference_audit(
                    self._judge,
                    source=anchor,
                    items=items,
                    max_references_per_call=per_call,
                    max_extra_calls=0,
                    owner_run_id=judge_owner_run_id(request.request_id, KIND_AUDIT),
                    remaining_seconds=lambda: 0.0 if cancelled() else 1.0,
                )
                calls += run.attempted_calls
                if run.replies:
                    template = run.template_sha256
                    replies.extend(
                        StoredReply(
                            stage="reference_audit", sha256=reply.sha256, content=reply.content
                        )
                        for reply in run.replies
                    )
                for judged, (item, entry, data) in zip(items, bound, strict=True):
                    verdict = run.verdicts.get(judged.keyword_id)
                    agreement = run.consistency.get(judged.keyword_id)
                    if verdict in {"matches", "mismatch", "absent"} and agreement == "consistent":
                        kept.setdefault(item.requirement_id, []).append((entry, verdict, data))
                        mark(item, entry, "verified_reserve" if refill else "verified_primary")
                        if refill:
                            vacancies[item.requirement_id] -= 1
                    elif agreement == "contradicts":
                        mark(item, entry, "audit_conflict")
                        if not refill:
                            vacancies[item.requirement_id] = (
                                vacancies.get(item.requirement_id, 0) + 1
                            )
                    else:
                        mark(item, entry, "audit_unavailable")
                        if refill:
                            vacancies[item.requirement_id] -= 1

        audit(primary, refill=False)
        while not cancelled() and (call_limit is None or calls < call_limit):
            alternates = [
                (snippets[key], reserve[key].popleft())
                for key, count in vacancies.items()
                if count and reserve[key]
            ]
            if not alternates:
                break
            audit(alternates, refill=True)
            if anchor is None:
                break

        blobs: dict[str, bytes] = {}
        for key, selected in kept.items():
            item = snippets[key]
            readings = {verdict for _, verdict, _ in selected}
            if "absent" in readings and len(readings) > 1:
                for entry, _, _ in selected:
                    mark(item, entry, "audit_unavailable")
                continue
            consistency[item.keyword_id] = "consistent"
            verdicts[item.keyword_id] = (
                "absent"
                if readings == {"absent"}
                else "mismatch"
                if "mismatch" in readings
                else "matches"
            )
            blobs.update((entry.blob.blob_id, data) for entry, _, data in selected)
        return tuple(dispositions.values()), blobs, template, max(0, calls - 1)

    def _negation_record(
        self, ledger: RequirementLedger, run: NegationRun | None, *, rejected: bool = False
    ) -> AutoNegationJudgement | None:
        """The option-4 record: absent in word-list mode, else what the one call did.

        ``rejected`` marks an extraction that refused the verdicts it was given; such a
        judgement records a failure and no verdict, so evidence never shows unused ones.
        """

        if self._negation_judge is None:
            return None
        failure = None if run is None else run.failure
        verdicts = {} if run is None or run.verdicts is None else run.verdicts
        if rejected and run is not None and failure is None:
            failure, verdicts = "vlm_verdicts_rejected", {}
        return AutoNegationJudgement(
            mode="second_reader" if self._second_reader else "vlm",
            reader=None
            if self._reader_identity is None
            else AutoNegationReader(**self._reader_identity),
            template_id=(None if run is None else run.template_id)
            or CORRECTION_NEGATION_JUDGE_TEMPLATE_ID,
            template_sha256=(None if run is None else run.template_sha256)
            or CORRECTION_NEGATION_JUDGE_TEMPLATE_SHA256,
            request_sha256=ledger.original_prompt_sha256,
            calls=0 if run is None else run.calls,
            reply_sha256s=() if run is None else tuple(item.sha256 for item in run.replies),
            model=None if run is None else run.model,
            failure=failure,
            verdicts=tuple(
                AutoNegationVerdict(requirement_id=key, verdict=value)  # type: ignore[arg-type]
                for key, value in verdicts.items()
            ),
        )

    def _retrieve(
        self,
        request: CorrectionRequest,
        ledger: RequirementLedger,
        requested: tuple[KeywordCandidate, ...],
        cancelled: Callable[[], bool],
        spent: int,
        *,
        deadline_monotonic: float | None = None,
    ) -> tuple[
        RetrievedBundle | None,
        str | None,
        AutoRetrievalFailureDetail | None,
        dict[str, str] | None,
        int,
    ]:
        knowledge = self._settings.knowledge
        if knowledge is None:
            return None, _CLIENT_SETUP_FAILED, None, None, 0
        catalogue = self._settings.catalogue
        selector_factory = self._concept_selector_factory
        outcomes, calls, picks = None, 0, {}
        picture_limit: int | None = None
        if self._receiving_editor is not None:
            try:
                editor = self._receiving_editor(request)
                picture_limit = automatic_reference_slots(
                    editor.capabilities,
                    request.policy,
                    total_reference_limit=self._settings.total_reference_limit,
                    reserved_slots=editor.reserved_slots,
                )
            except Exception as error:
                _log_stage_failure("receiving_editor", error)
                return None, EDITOR_CAPABILITY_UNAVAILABLE, None, None, 0
            if picture_limit == 0:
                # Nothing could be sent, so no concept call and no knowledge request is made.
                return None, EDITOR_REFERENCE_LIMIT, None, None, 0
        if catalogue is not None and selector_factory is None:
            return (
                None,
                "catalogue_selection_unavailable",
                None,
                {item.requirement_id: STAGE_ERROR for item in requested},
                0,
            )
        if catalogue is not None and selector_factory is not None:
            try:
                selector = selector_factory()
            except Exception as error:
                _log_stage_failure("catalogue_selector", error)
                return (
                    None,
                    "catalogue_selection_unavailable",
                    None,
                    {item.requirement_id: STAGE_ERROR for item in requested},
                    0,
                )
            record = selector.new_record()
            left = request.policy.extra_vlm_calls_left(spent)
            if left is not None:
                record.max_calls_per_job = (
                    left
                    if record.max_calls_per_job is None
                    else min(left, record.max_calls_per_job)
                )
            keywords = [
                GenerationKeyword(
                    keyword_id=item.keyword_id,
                    requirement_id=item.requirement_id,
                    ledger_requirement_id=item.ledger_id,
                    source="original",
                    query=item.query,
                    status="request",
                    subject=item.subject,
                    stated_attributes=item.stated_attributes,
                    facets=item.facets,
                    source_span=item.source_span,
                    source_span_text=item.source_span_text,
                )
                for item in requested
            ]

            async def select() -> None:
                nonlocal picks
                overrun = False
                clock = asyncio.get_running_loop().time
                deadline = clock() + catalogue.selection.stage_seconds
                if deadline_monotonic is not None:
                    deadline = min(deadline, deadline_monotonic)

                async def watch_cancel() -> None:
                    while not cancelled():
                        await asyncio.sleep(knowledge.cancel_poll_interval_seconds)

                try:
                    async with asyncio.TaskGroup() as group:
                        pending_selection = group.create_task(
                            selector.select(
                                job_id=request.request_id,
                                allow_cloud=request.policy.allow_cloud is True,
                                original_prompt_sha256=ledger.original_prompt_sha256,
                                keywords=keywords,
                                record=record,
                                sources=PromptSources(
                                    {"original": request.original_prompt},
                                    {"original": ledger.original_prompt_sha256},
                                ),
                                deadline_monotonic=deadline,
                                cancelled=cancelled,
                            )
                        )
                        watch = group.create_task(watch_cancel())
                        done, _ = await asyncio.wait(
                            (pending_selection, watch),
                            timeout=max(0.0, deadline - clock()),
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        watch.cancel()
                        if pending_selection not in done or clock() >= deadline or cancelled():
                            pending_selection.cancel()
                            overrun = not cancelled()
                        else:
                            picks = {
                                pick.requirement_id: pick
                                for pick in pending_selection.result().route_a_picks()
                            }
                    if overrun:
                        raise TimeoutError("catalogue selection deadline")
                finally:
                    await selector.close()

            try:
                if not cancelled() and record.max_calls_per_job != 0:
                    asyncio.run(select())
            except (Exception, asyncio.CancelledError) as error:
                _log_stage_failure("catalogue_selection", error)
                code = STAGE_TIMEOUT if isinstance(error, TimeoutError) else STAGE_ERROR
                return (
                    None,
                    "catalogue_selection_unavailable",
                    None,
                    {item.requirement_id: code for item in requested},
                    record.calls_dispatched,
                )
            calls = record.calls_dispatched
            reasons = {row.requirement_id: row.outcome for row in record.keywords}
            unattempted = JOB_CAP if record.max_calls_per_job == 0 else NOT_ATTEMPTED
            outcomes = {
                item.requirement_id: reasons.get(item.requirement_id, unattempted)
                for item in requested
            }
            if not picks or cancelled():
                return None, None, None, outcomes, calls
        bundle_request = freeze_reference_request(
            requested,
            job_id=request.request_id,
            ledger_sha256=ledger.sha256,
            destination=self._destination,
            max_bundle_bytes=knowledge.max_bundle_bytes,
            per_keyword_max_references=self._settings.per_keyword_max_references
            + (0 if catalogue is None else catalogue.reserve_per_keyword),
            picks=picks,
            catalogue_only=catalogue is not None,
            reserve_per_keyword=0 if catalogue is None else catalogue.reserve_per_keyword,
            total_reference_limit=picture_limit,
            prefer_item_alone=self._part_delivery == "prefer_item_alone",
        )
        try:
            client = self._client_factory()
        except Exception as error:
            _log_stage_failure("client_setup", error)
            return None, _CLIENT_SETUP_FAILED, None, outcomes, calls
        try:
            if catalogue is not None:
                if client.principal_id != SERVICE_PRINCIPAL_ID:
                    return None, "client_principal_invalid", None, outcomes, calls
                retrieved = client.retrieve(
                    bundle_request, now=self._clock(), cancelled=cancelled, defer_blobs=True
                )
                check_catalogue_members(retrieved.bundle, picks)
            else:
                retrieved = client.retrieve(bundle_request, now=self._clock(), cancelled=cancelled)
            return retrieved, None, None, outcomes, calls
        except GenerationReferenceError:
            return None, "bundle_concept_binding_mismatch", None, outcomes, calls
        except AutoReferenceClientError as error:
            return None, error.code, _failure_detail(error), outcomes, calls
        except Exception as error:
            _log_stage_failure("retrieval", error)
            return None, _RETRIEVAL_FAILED, None, outcomes, calls

    def _use_frozen(
        self,
        frozen: FrozenBundleInput,
        ledger: RequirementLedger,
        requested: tuple[KeywordCandidate, ...],
    ) -> tuple[RetrievedBundle | None, str | None]:
        """Verify a pre-frozen bundle without any network call (allowlist of checks)."""

        if frozen.retrieved is None:
            return None, FROZEN_BUNDLE_ABSENT
        bundle = frozen.retrieved.bundle
        if (
            bundle.owner_principal != frozen.owner_principal
            or bundle.job_id != frozen.job_id
            or bundle.ledger_sha256 != ledger.sha256
            or bundle.destination != self._destination
            or bundle.request_sha256 != frozen.request_sha256
        ):
            return None, FROZEN_BUNDLE_BINDING_MISMATCH
        if frozen.kept_bindings is not None:
            members = {
                _binding_identity(keyword.requirement_id, entry): bool(entry.reserve)
                for keyword in bundle.keywords
                for entry in keyword.entries
            }
            refused = [
                key
                for key, reserve in members.items()
                if not reserve and key not in frozen.kept_bindings
            ]
            # A per-item refusal is recorded by the catalogue audit and needs the delivery of the
            # kept items: without either, a partly refused bundle stays withheld whole.
            if not frozen.kept_bindings <= members.keys() or (
                refused and (self._settings.catalogue is None or self._part_delivery is None)
            ):
                return None, FROZEN_BUNDLE_BINDING_MISMATCH
        try:
            asked = {
                item.requirement_id: (
                    normalize_ingress_text(item.query, field="keyword"),
                    item.facets,
                )
                for item in requested
            }
        except AutoBundleError:
            return None, FROZEN_BUNDLE_KEYWORD_MISMATCH
        for keyword in bundle.keywords:
            wanted = asked.get(keyword.requirement_id)
            have = (
                keyword.query_text,
                tuple((str(name), str(value)) for name, value in keyword.stated_facets),
            )
            if (self._settings.catalogue is not None or wanted is not None) and have != wanted:
                return None, FROZEN_BUNDLE_KEYWORD_MISMATCH
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            # A naive clock cannot be compared with the aware expiry: fail closed.
            return None, FROZEN_BUNDLE_CLOCK_NOT_AWARE
        if bundle.expires_at <= now:
            return None, FROZEN_BUNDLE_EXPIRED
        return frozen.retrieved, None

    def _source_attachment(self, source: LocalImageAttachment) -> InlineImageAttachment | None:
        """Read the audited source exactly as the Qwen client does; None on any doubt."""

        manifest = source.manifest
        try:
            path = resolve_project_path(
                self._root, source.path, approved_directories={"runs"}, require_exists=True
            )
            size = path.stat().st_size
            if size <= 0 or size > self._max_source_bytes:
                return None
            data = path.read_bytes()
            if len(data) != size or hashlib.sha256(data).hexdigest() != manifest.sha256:
                return None
            header = read_encoded_image_header(
                data, max_image_pixels=manifest.width * manifest.height
            )
            return InlineImageAttachment(
                label="SOURCE",
                image_id=manifest.image_id,
                sha256=manifest.sha256,
                media_type=header.media_type,
                width=manifest.width,
                height=manifest.height,
                data=data,
            )
        except (OSError, ValueError, ProjectPathError, QwenClientError):
            return None


def _binding_identity(requirement_id: str, entry: AutoBundleEntry) -> tuple[str, str, str, str]:
    """The identity ``frozen_member_bindings`` gives one item's binding to its picture."""

    return (
        requirement_id,
        entry.record_id,
        entry.binding.reference_asset_id,
        entry.blob.blob_id,
    )


def _placement_picture_proof(provider: str, index: int, call: AuditCallRecord) -> str:
    return audit_picture_proof(
        provider_id=provider,
        stage=call.stage,
        index=index,
        call_id_sha256=call.call_id_sha256,
        request_sha256=call.request_sha256,
        response_sha256=call.response_sha256,
        image_transfers=call.image_transfers or (),
    )


def _cloud_placement_calls(
    responses: Sequence[OwnedRawResponse], prompt: RenderedVlmPrompt
) -> tuple[AuditCallRecord, ...]:
    """Every call of a Claude or Gemini placement, in order, with the pictures it saw.

    The replies live in the job store, not in a run directory, so each call names its reply by a
    protocol-bound locator. Locator and stored record both carry the call's picture proof.
    """

    first = responses[0]
    provider = first.provider_id
    if provider not in {PROVIDER_CLAUDE, PROVIDER_GEMINI}:
        raise ValueError("placement replies carry no cloud audit provider")
    first_model = first.model_identity or first.model
    calls: list[AuditCallRecord] = []
    for index, response in enumerate(responses, start=1):
        answering_model = response.model_identity or response.model
        if (
            response.provider_id != provider
            or answering_model != first_model
            or response.request_sha256 is None
            or response.call_id_sha256 is None
            or response.prompt_revision is None
            or response.identity_verified is not True
        ):
            raise ValueError("placement replies do not come from one verified cloud provider")
        call = AuditCallRecord(
            stage=STAGE_PLACEMENT,
            prompt_revision=response.prompt_revision,
            call_id_sha256=response.call_id_sha256,
            request_sha256=response.request_sha256,
            response_sha256=response.sha256,
            response_artifact_relative_path=stored_reply_locator(index, response.sha256),
            answering_model_id=answering_model,
            identity_verified=True,
            # A schema repair is a text call: it shows no picture.
            image_transfers=bind_image_transfers(
                () if response.stage == "schema_repair" else prompt.images,
                response.image_transfers,
            ),
        )
        proof = _placement_picture_proof(provider, index, call)
        calls.append(
            call.model_copy(
                update={
                    "response_artifact_relative_path": stored_reply_locator(
                        index, response.sha256, proof
                    )
                }
            )
        )
    return tuple(calls)


def _cloud_placement_receipt(
    *,
    request: CorrectionRequest,
    ledger: RequirementLedger,
    plan: AuditPlan,
    provider: str,
    calls: tuple[AuditCallRecord, ...],
) -> AuditExecutionReceiptV2:
    """The v2 receipt of a Claude or Gemini placement."""

    return AuditExecutionReceiptV2(
        provider_id=cast(Literal["claude", "gemini"], provider),
        evidence_source=cast(
            Literal["claude_live", "gemini_live"], AUDIT_EVIDENCE_SOURCES[provider]
        ),
        request_id=request.request_id,
        source_sha256=request.source_sha256,
        original_prompt_sha256=ledger.original_prompt_sha256,
        plan_sha256=canonical_plan_sha256(plan),
        model_id=calls[0].answering_model_id,
        protocol="observation_first_v1",
        calls=calls,
    )


def _split_blocking(
    splitter: SyncSpanSplitter,
    raw: str,
    span: tuple[int, int],
    owner_run_id: str,
    timeout_seconds: float,
    limits: SplitLimits,
) -> tuple[str | None, tuple[BoundSplitItem, ...], str | None, SplitReply | None]:
    """One blocking split call: a closed ``split_*`` code or the bound items, the digest of the
    sent request payload (``None`` when nothing was sent) and the bound reply to store."""

    try:
        request = render_split_request(raw, span, limits)
    except SplitRepairError as error:
        return error.code, (), None, None
    sent = hashlib.sha256(request.user_text.encode("utf-8")).hexdigest()
    try:
        reply = splitter.split(request, owner_run_id=owner_run_id, timeout_seconds=timeout_seconds)
    except TimeoutError:
        return SPLIT_TIMEOUT, (), sent, None
    except Exception as error:
        _log_stage_failure("split_provider", error)
        return SPLIT_PROVIDER_FAILURE, (), sent, None
    # Only a reply whose digest proves its text is stored; an unbound one is never kept.
    kept = reply if reply_is_bound(reply) else None
    if kept is not None and not identity_matches(splitter.identity, kept):
        return SPLIT_IDENTITY_MISMATCH, (), sent, kept
    try:
        items = bind_split_reply(
            reply, prompt=raw, span=span, request_sha256=request.request_sha256, limits=limits
        )
    except SplitRepairError as error:
        return error.code, (), sent, kept
    return None, items, sent, kept


@dataclass(frozen=True, slots=True)
class _EditRepair:
    """The edit-path repair: the extraction, its evidence block, the split replies to store and
    the optional VLM calls it spent (split calls plus the re-judge), and the call records."""

    extraction: KeywordExtraction
    evidence: AutoMixedSpanRepair | None
    replies: tuple[StoredReply, ...]
    spent: int
    calls: tuple[AutoReferenceCallRecord, ...] = ()


def _ledger_identity(ledger: RequirementLedger) -> tuple[str, str] | None:
    """The planner identity that produced ``ledger``, or ``None`` when it is not one identity."""

    return ledger_planner_identity(ledger)


def _log_stage_failure(site: str, error: BaseException) -> None:
    """Log the site and the closed class of a degraded step, never the exception message.

    The step's recorded evidence carries a closed failure code that does not name the class; the
    evidence is hash-bound, so the class is kept in the log instead.
    """

    _LOG.warning("auto_reference_stage_degraded:%s:%s", site, closed_error_class(error))


def _failure_detail(error: AutoReferenceClientError) -> AutoRetrievalFailureDetail | None:
    """The strict byte integers of a size failure, or None (no number is invented)."""

    bound, measured = error.bound_bytes, error.measured_bytes
    if bound is None:
        return None
    if error.code == "bundle_exceeds_client_bound" and measured is not None and measured > bound:
        return AutoRetrievalFailureDetail(bound_bytes=bound, measured_bytes=measured)
    if error.code == "response_too_large":
        return AutoRetrievalFailureDetail(bound_bytes=bound)
    return None


def _evidence(
    settings: CorrectionReferenceSettings,
    ledger: RequirementLedger,
    *,
    failure: str,
    execution_extra_calls: int | None,
    execution_unlimited: bool,
    negation: AutoNegationJudgement | None,
    excluded: tuple[AutoExcludedRequirement, ...] = (),
    frozen_reuse_refused: bool = False,
) -> AutoReferenceEvidence:
    return AutoReferenceEvidence(
        schema_version=AUTO_REFERENCE_EVIDENCE_VERSION,
        trigger=settings.trigger,
        ledger_sha256=ledger.sha256,
        destination="local",
        keywords=(),
        excluded=excluded,
        retrieval_failure=failure,
        audit_calls=0,
        execution_extra_vlm_calls_remaining=execution_extra_calls
        if settings.multipass.enabled
        else None,
        execution_extra_vlm_calls_unlimited=settings.multipass.enabled and execution_unlimited,
        cap_reasons=cap_reasons_for((), retrieval_failure=failure, excluded=excluded),
        negation_judgement=negation,
        frozen_reuse_refused_under_unproven_negation=frozen_reuse_refused,
    )


__all__ = [
    "EXPLICIT_REFERENCES_PRESENT",
    "NEGATION_SCOPE_UNPROVEN",
    "AutoReferenceStage",
    "AutoReferenceStageResult",
    "FrozenBundleInput",
]
