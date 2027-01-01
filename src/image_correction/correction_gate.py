"""Fail-closed bridge from requirement planning to reviewed correction composition.

This module deliberately keeps model evaluation separate from edit execution.  A
planner/auditor result can create a review bundle, but it cannot cause SAM,
support assembly, route selection, or an editor call.  Those operations remain
behind a second, exact-hash check after a human-reviewed replay is imported.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import math
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Annotated, Any, Literal, Protocol

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SkipValidation,
    StrictFloat,
    StrictInt,
    StrictStr,
    TypeAdapter,
    model_validator,
)

from image_correction.add_counts import AuditCountAuthority
from image_correction.audit_plan import (
    AuditPlan,
    EditOperationKind,
    KnowledgeApplicability,
    Recommendation,
    RequirementKind,
    RequirementStatus,
)
from image_correction.audit_receipt import (
    STAGE_PLACEMENT,
    AuditExecutionReceiptV2,
    AuditReceiptError,
    AuditReceiptView,
    GeneratedSourceProof,
    audit_receipt_view,
    bind_audit_receipt,
    bind_user_reference_audit,
    require_picture_evidence,
)
from image_correction.audit_service import (
    AuditExecution,
    AuditExecutionError,
    AuditInvocation,
    QwenAuditExecutionReceipt,
    QwenAuditService,
    execution_audit_receipt,
)
from image_correction.auto_reference_client import AutoReferenceClientError
from image_correction.auto_reference_evidence import AutoReferenceEvidence, canonical_sha256
from image_correction.auto_reference_keywords import NegationQuestion
from image_correction.auto_reference_negation_judge import (
    NegationJudgeCallable,
    run_negation_judgement,
)
from image_correction.auto_reference_stage import (
    AutoReferenceStage,
    AutoReferenceStageResult,
    FrozenBundleInput,
)
from image_correction.auto_reference_synthesis import verify_auto_plan
from image_correction.change_kinds import ChangeKind, ChangeScope, grant_pairs
from image_correction.claude_call_ledger import StoreTransferWindowError
from image_correction.concept_retrieval_client import IDENTITY_UNBOUND, ConceptRetrievalClientError
from image_correction.config import (
    ImageReaderSettings,
    RequirementPlannerSettings,
    ResolvedRuntimeSettings,
)
from image_correction.contracts import (
    PLANNER_ATTEMPT_PROTOCOL_LIMIT,
    CorrectionRequest,
    CorrectionRequestV06,
    ExtraVlmCallsUnresolvedError,
    RegistryId,
    Sha256Digest,
    closed_error_class,
)
from image_correction.correction_api import ReviewedCorrectionBinding
from image_correction.correction_composition import ReviewedCorrectionComposer
from image_correction.count_reader import (
    COUNT_READER_REVISION,
    CountReader,
    CountReaderReceipt,
    CountTarget,
    StagedCountReview,
    count_targets,
)
from image_correction.count_reader_failure_capture import (
    CountReaderFailureCapture,
    FailedCountReaderReply,
)
from image_correction.deliverable_label import (
    REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
    REASON_REQUEST_AMBIGUOUS,
    REASON_VERIFIER_VIOLATION_UNPLANNED,
)
from image_correction.editor_contracts import RewrittenIntent
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.image_references import (
    ImageReading,
    ImageReadingEvidence,
    image_reading_evidence,
    ledger_stated_numbers,
    run_image_reader,
)
from image_correction.merged_vlm_edit import (
    BOUND,
    CANDIDATE_CHECK_NOT_REACHED,
    REWRITE_AUTO_REFERENCE_ROUTE,
    REWRITE_REFERENCES_PRESENT,
    EditRewriteBinding,
    MergedEditPlan,
    MergedEditPlanner,
    MergedEditRewrite,
    MergedEditRewriteEvidence,
    apply_rewrite_fit,
    withdraw_rewrite,
)
from image_correction.merged_vlm_references import MergedConceptInput
from image_correction.merged_vlm_service import MERGED_VLM_UNAVAILABLE
from image_correction.model_text_reader import bound_model_text_job
from image_correction.observation_audit import (
    AttestedRemovalRoute,
    AttestedViolation,
    CountRepairFact,
    EditProposal,
    ObservationAuditError,
    check_attested_violations,
    check_count_repair_facts,
)
from image_correction.planner_attribution import (
    MAX_EDIT_PROVIDER_FAILURES,
    EditProviderFailure,
    collect_edit_provider_failures,
)
from image_correction.planning_dispatch import (
    KEY_AFTER_OPEN_QUESTIONS,
    OPEN_QUESTION_TRIGGER,
    PATH_OPEN_QUESTIONS,
    REFUSAL_CODES,
    REFUSED_AUTO_REFERENCES,
    REFUSED_FACT_MISSING,
    REFUSED_PLAN_INVALID,
    REFUSED_PLAN_WITHOUT_EDITS,
    STAGE_AUDIT,
    STAGE_PLANNER,
    FirstStopStage,
    OpenQuestionFacts,
    PlanningDispatchEvidence,
    PlanningFirstStop,
    admit_open_questions,
    derive_open_question_plan,
    generation_planner_stop,
    open_questions_need_unplanned,
)
from image_correction.prompt_budget import PromptBudgetFinding, PromptCounterSetupError
from image_correction.prompt_contract import PROMPT_BUDGET_UNSUPPORTED
from image_correction.reader_judges import ReaderIdentity, bound_reader_request_policy
from image_correction.reference_dispatch import EDIT_REFERENCE_PLAN_SHA256, EditReferencePlan
from image_correction.region_replan import (
    MALFORMED_AUDIT_CODES,
    AttemptDetail,
    RegionCheckError,
    RegionHint,
    RegionReplanAttempt,
    RegionReplanEvidence,
    RegionReplanHook,
    RegionVerdict,
    avoid_targets,
    plan_is_replannable,
    remaining_seconds,
    same_requirement_state,
)
from image_correction.requirement_ledger import (
    CLARIFICATION_CLEAR,
    CLARIFICATION_NONE,
    CONTEXTUAL_PLANNER_PAYLOAD_VERSION,
    OPERATION_RETAG_GRANT_REFUSED,
    PROVIDER_FAILURE_DETAIL_PATTERN,
    CoverageVerdict,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerClarification,
    RequirementLedger,
    operation_facts,
    operation_issue_from_attempts,
)
from image_correction.requirement_planner import (
    PLANNER_SAFETY_BLOCKED,
    PlannerBusyError,
    PlannerServiceDecision,
    PlannerSourceImageMissingError,
    RequirementPlannerService,
    RequirementPlanningInvocation,
    provider_failure_detail,
    safety_block_stands,
)
from image_correction.requirement_reconciliation import (
    PLAN_OPEN_QUESTIONS_REASON,
    ObservationReconciliation,
    ReconciliationOutcome,
    predicate_only_participants,
    reconcile_audit_plan,
)
from image_correction.resources import run_non_abandonable_thread, wait_non_abandonable_task
from image_correction.reviewed_placement import PendingPlacementEvidence
from image_correction.support_assembly import SupportAssemblyRequest, policy_sha256

_LOG = logging.getLogger(__name__)
_UNEXPECTED_PLANNER_ERROR = "planner_unexpected_error"

# Same character set and bound as RegistryId, so a detail code can never invalidate
# the outcome it explains.
_REASON_DETAIL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
# Protocol-bound: the maximum length of ``PreEditorOutcome.reason_codes``.
_MAX_REASON_CODES = 32
# Protocol-bound (decision 553): the closed diagnostic vocabulary behind
# ``auto_reference_stage_failed``. The detail ``auto_reference_failure:<site>:<class>`` names the
# gate site that failed and a class derived from the exception type alone, never its message.
AUTO_REFERENCE_FAILURE_PREFIX = "auto_reference_failure"
AUTO_REFERENCE_FAILURE_SITES = ("concept_input", "stage_run", "stage_result")
AUTO_REFERENCE_FAILURE_CLASSES = (
    "http_401",
    "http_403",
    "http_4xx",
    "http_5xx",
    "timeout",
    "client_error",
    "value_error",
    "type_error",
    "lookup_error",
    "os_error",
    "runtime_error",
    "inconsistent_result",
    "other",
)
# Protocol-bound: the status codes a knowledge client names (``knowledge_http_<status>``).
_HTTP_STATUS_CODE = re.compile(r"^knowledge_http_([45][0-9]{2})$")
_TIMEOUT_CLIENT_CODES = frozenset({"knowledge_timeout", "deadline_exceeded"})


class GateModel(BaseModel):
    """Immutable, redacted records at the pre-editor authority boundary."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class PreEditorStatus(StrEnum):
    """Terminal or review-handoff states that cannot execute an editor."""

    NO_OP = "no_op"
    NEEDS_REVIEW = "needs_review"
    AWAITING_REVIEW = "awaiting_review"


class CorrectionReviewBundle(GateModel):
    """Exact non-executable evidence that a reviewer may turn into a replay."""

    request_id: RegistryId
    original_prompt_id: RegistryId
    original_prompt_sha256: Sha256Digest
    enhanced_prompt_id: RegistryId | None = None
    enhanced_prompt_sha256: Sha256Digest | None = None
    source_image_id: RegistryId
    source_sha256: Sha256Digest
    policy_sha256: Sha256Digest
    ledger_sha256: Sha256Digest
    ledger: SkipValidation[RequirementLedger]
    audit_plan_sha256: Sha256Digest
    audit_plan: SkipValidation[AuditPlan]
    reconciliation: SkipValidation[ObservationReconciliation]
    prompt_count_authority: AuditCountAuthority | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    qwen_live_receipt: QwenAuditExecutionReceipt | None = None
    # Decision 555: the receipt of a Claude or Gemini audit. Omitted while absent, so every
    # bundle of a local audit keeps its bytes; at most one of the two receipt slots is set.
    audit_receipt: AuditExecutionReceiptV2 | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R3-A3: planning-time automatic reference evidence; absent (and omitted, so
    # the bundle bytes are unchanged) when references are off.
    auto_references: AutoReferenceEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    edit_reference_plan: EditReferencePlan | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # B4b: every attempt of the planning-gate region re-plan, bound into the bundle bytes (and so
    # its digest); absent (and omitted, so the bytes are unchanged) unless a re-plan was tried.
    region_replan: RegionReplanEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R3-MERGED-VLM M3b: the admitted model-written edit prompt. Part of the bundle bytes, so
    # ``review_bundle_sha256`` binds it into every authorization; absent (and omitted, so the
    # bytes are unchanged) when the merged step is off or the rewrite was refused or dropped.
    edit_rewrite: EditRewriteBinding | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # B7b: reader 2 of the request's image numbers (sets, calls, reader identity). Part of the
    # bundle bytes, so ``review_bundle_sha256`` binds it into every authorization; absent (and
    # omitted, so the bytes are unchanged) while ``language_fields.image_reader`` is off and for a
    # generate-then-correct job, whose generation job read the request.
    image_reading: ImageReadingEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 1048 path A: the dispatch record of a plan derived from an open-question stop.
    # Part of the bundle bytes (so every authorization binds it) and the mark that the job's one
    # candidate is never a pass; absent (and omitted, so the bytes are unchanged) otherwise.
    planning_dispatch: PlanningDispatchEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Process-local verification input when ``qwen_live_receipt`` and ``audit_receipt`` stay None
    # (automatic ADD / placement bundles whose placement receipt lives in PLANNING_EVIDENCE).
    placement_receipt: (
        SkipValidation[QwenAuditExecutionReceipt | AuditExecutionReceiptV2] | None
    ) = Field(default=None, exclude=True, repr=False)

    @model_validator(mode="after")
    def require_complete_edit_authority(self) -> CorrectionReviewBundle:
        _validate_bundle_integrity(self)
        return self


class PromptPreflightEvidence(GateModel):
    """What the pre-review prompt check measured when it refused a plan (n7fx3, decision 994).

    One reason-code family for every tokenizer-bound route (``prompt_<outcome>``): the compiled
    text is too long in characters or in tokens, the compiler or tokenizer raised (not a budget
    failure), or the route's family could not admit it at all (``budget_unsupported``, no
    measurement). The measured values and the profile limits (``max_prompt_characters``,
    ``prompt_contract.max_prompt_tokens``) are kept, never the prompt text, so the next occurrence
    can be replayed; ``model_family`` names the family the route's contract belongs to. A value
    never reached is ``None``: tokens are not counted for a prompt already over the character
    limit, and a raised error keeps the measurements taken before it. Stored records keep their
    older ``flux_prompt_*`` reason codes; ``prompt_contract.stored_prompt_budget_code`` reads them.
    """

    outcome: Literal[
        "characters_exceeded", "tokens_exceeded", "compile_failed", "budget_unsupported"
    ]
    route_id: RegistryId | None = Field(default=None, exclude_if=lambda value: value is None)
    model_family: RegistryId | None = Field(default=None, exclude_if=lambda value: value is None)
    prompt_characters: StrictInt | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    max_prompt_characters: StrictInt | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )
    prompt_tokens: StrictInt | None = Field(
        default=None, ge=1, exclude_if=lambda value: value is None
    )
    max_tokens: StrictInt | None = Field(default=None, ge=1, exclude_if=lambda value: value is None)
    error_class: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9]{0,47}$")] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @property
    def reason_code(self) -> str:
        return f"prompt_{self.outcome}"

    @classmethod
    def from_finding(
        cls,
        finding: PromptBudgetFinding,
        *,
        route_id: str,
        model_family: str,
        max_prompt_characters: int,
        max_tokens: int,
    ) -> PromptPreflightEvidence:
        """Wrap one counter finding with the route's identity and its profile limits."""

        if finding.outcome == "budget_unsupported":
            return cls(outcome="budget_unsupported", route_id=route_id, model_family=model_family)
        return cls(
            outcome=finding.outcome,
            route_id=route_id,
            model_family=model_family,
            prompt_characters=finding.prompt_characters,
            max_prompt_characters=max_prompt_characters,
            prompt_tokens=finding.prompt_tokens,
            max_tokens=max_tokens,
            error_class=finding.error_class,
        )

    @model_validator(mode="after")
    def validate_measurements(self) -> PromptPreflightEvidence:
        chars, limit = self.prompt_characters, self.max_prompt_characters
        if self.outcome == "budget_unsupported":
            if (
                self.error_class is not None
                or self.prompt_tokens is not None
                or self.prompt_characters is not None
            ):
                raise ValueError("an unsupported budget records no measurement")
            return self
        if self.outcome == "compile_failed":
            if self.error_class is None or self.prompt_tokens is not None:
                raise ValueError("a compile failure names its error class and counted no tokens")
            return self
        if self.error_class is not None:
            raise ValueError("only a compile failure names an error class")
        if chars is None or limit is None:
            raise ValueError("a length refusal records the characters and their limit")
        if self.outcome == "characters_exceeded":
            if chars <= limit or self.prompt_tokens is not None:
                raise ValueError("a character refusal exceeds the limit and counted no tokens")
        elif (
            chars > limit
            or self.prompt_tokens is None
            or self.max_tokens is None
            or self.prompt_tokens <= self.max_tokens
        ):
            raise ValueError("a token refusal fits the characters and exceeds the token limit")
        return self


class PreEditorOutcome(GateModel):
    """Typed result returned before any support or editor object is created."""

    status: PreEditorStatus
    reason_codes: Annotated[
        tuple[RegistryId, ...], Field(min_length=1, max_length=_MAX_REASON_CODES)
    ]
    request_id: RegistryId
    ledger_sha256: Sha256Digest | None = None
    ledger: SkipValidation[RequirementLedger] | None = None
    # Optional proof for a failed planner with no ledger; old outcome bytes stay unchanged. The
    # width is the protocol-bound attempt sequence the ledger and the profile
    # ``requirement_planner.max_attempts`` share, so a run at that profile limit is recordable.
    planner_attempts: tuple[PlannerAttemptEvidence, ...] = Field(
        default=(), max_length=PLANNER_ATTEMPT_PROTOCOL_LIMIT, exclude_if=lambda value: not value
    )
    planner_error_class: Annotated[str, Field(pattern=PROVIDER_FAILURE_DETAIL_PATTERN)] | None = (
        Field(default=None, exclude_if=lambda value: value is None)
    )
    provider_failures: tuple[EditProviderFailure, ...] = Field(
        default=(), max_length=MAX_EDIT_PROVIDER_FAILURES, exclude_if=lambda value: not value
    )
    audit_plan_sha256: Sha256Digest | None = None
    review_bundle: CorrectionReviewBundle | None = None
    placement_proposal: PendingPlacementEvidence | None = None
    placement_receipt: QwenAuditExecutionReceipt | AuditExecutionReceiptV2 | None = None
    placement_prompt_sha256: Sha256Digest | None = None
    placement_response_sha256s: tuple[Sha256Digest, ...] = ()
    placement_response_paths: tuple[str, ...] = ()
    # Decision 502: every model identity that answered a call of the placement audit, frozen
    # in the hash-bound planning evidence (the receipt names only the last). Omitted while
    # empty, so older bytes stay; an empty set can never back an independent verification.
    placement_answerers: tuple[StrictStr, ...] = Field(
        default=(), max_length=64, exclude_if=lambda value: not value
    )
    # R3-A3: the evidence (omitted when off) and, in process only, the bundle bytes
    # and member blobs the runtime persists beside it.
    auto_references: AutoReferenceEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Binds the unchanged primary placement to this job's full audit and stage result.
    unchanged_placement_reference_sha256: Sha256Digest | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    auto_reference_payload: SkipValidation[AutoReferenceStageResult] | None = Field(
        default=None, exclude=True, repr=False
    )
    # R3-MERGED-VLM: the model-written edit prompt as evidence (omitted when the merged step is
    # off, so old outcome bytes stay unchanged). It is never given to the editor in M3a.
    merged_edit_rewrite: MergedEditRewriteEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Observation of the timed merged stage; in process only, so no digest or replay sees it.
    merged_seconds: StrictFloat | None = Field(default=None, exclude=True, repr=False, ge=0)
    # B4b: the same record the review bundle carries (omitted when no re-plan was tried).
    region_replan: RegionReplanEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # R-260: the planner's question when the gate honoured it (profile on, within the length
    # limit, trusted ledger); omitted while absent, so older outcome bytes stay unchanged.
    clarification: PlannerClarification | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # B7b: reader 2's evidence of the request's image numbers, on every outcome of a run that
    # asked it (the stopped ones included, where there is no bundle); omitted while off.
    image_reading: ImageReadingEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Set by the runtime from the prior generation material, for the verifier of the edited
    # picture; omitted while absent, so older bytes stay.
    generated_source: GeneratedSourceProof | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # n7fx3: the measurement behind a pre-review FLUX prompt refusal; omitted while absent.
    prompt_preflight: PromptPreflightEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 1048 (trace option 2): the closed codes and the planner-versus-audit stage of a stop,
    # set by the gate on every stopped outcome; omitted while absent, so older bytes stay.
    first_stop: PlanningFirstStop | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 1048 path A: the same dispatch record the review bundle carries; omitted while
    # absent, so older bytes stay.
    planning_dispatch: PlanningDispatchEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # In process only: why path A did not take an open-question stop (a closed
    # ``planning_dispatch_*`` code the runtime keeps beside G01); never stored.
    dispatch_refusal: StrictStr | None = Field(default=None, exclude=True, repr=False)

    @model_validator(mode="after")
    def validate_terminal_shape(self) -> PreEditorOutcome:
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("pre-editor reason codes must be unique")
        dispatch = self.planning_dispatch
        if dispatch is not None and (
            self.status is not PreEditorStatus.AWAITING_REVIEW
            or self.review_bundle is None
            or self.review_bundle.planning_dispatch != dispatch
            or self.audit_plan_sha256 != dispatch.dispatch_plan_sha256
        ):
            raise ValueError("a planning dispatch record needs its own review bundle")
        if self.review_bundle is not None and self.review_bundle.planning_dispatch != dispatch:
            raise ValueError("review bundle planning dispatch differs from the outcome")
        if self.dispatch_refusal is not None and (
            self.status is not PreEditorStatus.NEEDS_REVIEW
            or self.dispatch_refusal not in REFUSAL_CODES
        ):
            raise ValueError("a planning dispatch refusal belongs to a stopped outcome")
        # The record is bound to the outcome's own codes. Only the gate's stop exits set it; which
        # stored statuses a reader accepts stays that reader's check (e.g. the fork parent).
        if self.first_stop is not None and self.first_stop.reasons != self.reason_codes:
            raise ValueError("pre-editor first stop must name the stopped outcome's reasons")
        if (
            self.ledger is not None
            and self.planner_attempts
            and self.planner_attempts != self.ledger.planner_attempts
        ):
            raise ValueError("pre-editor planner attempts differ from ledger evidence")
        if (self.ledger is None) != (self.ledger_sha256 is None):
            raise ValueError("pre-editor ledger and digest must be supplied together")
        if self.ledger is not None and (
            not isinstance(self.ledger, RequirementLedger)
            or self.ledger.sha256 != self.ledger_sha256
        ):
            raise ValueError("pre-editor ledger digest does not match")
        if self.status is PreEditorStatus.AWAITING_REVIEW:
            if self.review_bundle is None or self.audit_plan_sha256 is None:
                raise ValueError("review handoff requires an exact review bundle")
        elif self.review_bundle is not None:
            raise ValueError("terminal pre-editor outcomes cannot contain a review bundle")
        answerers = self.placement_answerers
        if answerers and (
            len(set(answerers)) != len(answerers)
            or any(
                not 1 <= len(item) <= 256 or any(char in item for char in "\r\n\x00")
                for item in answerers
            )
            or self.placement_receipt is None
            or self.placement_receipt.model_id not in answerers
        ):
            raise ValueError("placement answerers must be unique and include the receipt model")
        if self.placement_proposal is not None and (
            self.status is not PreEditorStatus.NEEDS_REVIEW
            or self.ledger is None
            or self.placement_receipt is None
            or self.placement_receipt.plan_sha256 != self.audit_plan_sha256
            or self.placement_prompt_sha256 is None
            or not self.placement_response_sha256s
        ):
            raise ValueError("pending placement needs complete stopped planning evidence")
        evidence = self.auto_references
        payload = self.auto_reference_payload
        if payload is not None and (
            not isinstance(payload, AutoReferenceStageResult) or payload.evidence != evidence
        ):
            raise ValueError("automatic reference payload differs from its evidence")
        if evidence is not None and evidence.ledger_sha256 != self.ledger_sha256:
            raise ValueError("automatic reference evidence belongs to another ledger")
        if self.review_bundle is not None and self.review_bundle.auto_references != evidence:
            raise ValueError("review bundle automatic evidence differs from the outcome")
        # A refusal after the loop (for example the route prompt budget) keeps the records, but
        # only against the plan they end at.
        if (
            self.region_replan is not None
            and self.review_bundle is None
            and (
                self.status is not PreEditorStatus.NEEDS_REVIEW
                or self.audit_plan_sha256 != self.region_replan.final_plan_sha256()
            )
        ):
            raise ValueError("region re-plan evidence does not match the outcome plan")
        if (
            self.review_bundle is not None
            and self.review_bundle.region_replan != self.region_replan
        ):
            raise ValueError("review bundle region re-plan evidence differs from the outcome")
        if (
            self.review_bundle is not None
            and self.review_bundle.image_reading != self.image_reading
        ):
            raise ValueError("review bundle image reading differs from the outcome")
        reading = self.image_reading
        if (
            reading is not None
            and reading.review is not None
            and (
                self.status is not PreEditorStatus.NEEDS_REVIEW
                or reading.review not in self.reason_codes
            )
        ):
            raise ValueError("a stopped image reading needs its review reason on the outcome")
        return self


@dataclass(frozen=True, slots=True)
class PriorGenerationMaterial:
    """What a generation job hands to its correction job (GEN-CORRECT, R-008).

    The trusted ledger of the ORIGINAL prompt (its digest is ``ledger_sha256``) replaces the
    planner call, and ``frozen_bundle`` (whose ``retrieved`` is None when the generation job
    froze no bundle) replaces the automatic retrieval. Nothing here is planned or retrieved
    again.
    """

    ledger: RequirementLedger
    ledger_sha256: Sha256Digest
    frozen_bundle: FrozenBundleInput
    edit_reference_plan: EditReferencePlan | None = None
    count_receipt: CountReaderReceipt | None = None
    # Decision 930: the verified wrong counts of a count repair (empty for a generic correction).
    count_repair: tuple[CountRepairFact, ...] = ()
    # Corfix: the mandatory rows a listed, trusted generation verifier attested violated. The
    # correction must carry each as a violated row of its plan or settle explicitly (no no-op).
    attested_violations: tuple[AttestedViolation, ...] = ()
    # Corfix (decision 943): the profile's removal route of an attested negative (None plans no
    # removal, and the gate then refuses the attested row as unplanned).
    attested_removal: AttestedRemovalRoute | None = None
    # Set only when the generation job's store proves that it generated SOURCE itself.
    generated_source: GeneratedSourceProof | None = None

    def __post_init__(self) -> None:
        if self.generated_source is not None and (
            type(self.generated_source) is not GeneratedSourceProof
        ):
            raise TypeError("prior generated source proof is invalid")
        if not isinstance(self.ledger, RequirementLedger):
            raise TypeError("prior generation ledger is invalid")
        if self.ledger.sha256 != self.ledger_sha256:
            raise ValueError("prior generation ledger digest does not match")
        if type(self.count_repair) is not tuple:
            raise TypeError("prior generation count repair is invalid")
        try:
            check_count_repair_facts(self.ledger, self.count_repair)
        except ObservationAuditError:
            raise ValueError("prior generation count repair does not match") from None
        if type(self.attested_violations) is not tuple:
            raise TypeError("prior generation attested violations are invalid")
        try:
            check_attested_violations(self.ledger, self.attested_violations)
        except ObservationAuditError:
            raise ValueError("prior generation attested violations do not match") from None
        if self.attested_removal not in (None, "sam_mask", "prompt_only"):
            raise ValueError("prior generation attested removal route is invalid")
        if not isinstance(self.frozen_bundle, FrozenBundleInput):
            raise TypeError("prior generation bundle is invalid")
        receipt = self.count_receipt
        if receipt is not None and (
            receipt.job_id != self.frozen_bundle.job_id
            or receipt.ledger_sha256 != self.ledger_sha256
            or any(
                item.prompt_sha256 != self.ledger.original_prompt_sha256
                for item in receipt.verdicts
            )
        ):
            raise ValueError("prior generation count receipt does not match")
        plan = self.edit_reference_plan
        retrieved = self.frozen_bundle.retrieved
        if plan is not None and (
            plan.ledger_sha256 != self.ledger_sha256
            or plan.bundle_sha256 != (None if retrieved is None else retrieved.bundle.bundle_sha256)
        ):
            raise ValueError("prior generation edit reference plan does not match")


@dataclass(frozen=True, slots=True)
class DispatchJobFacts:
    """The stored job facts a planning dispatch (decision 1048) is admitted against.

    Set by the runtime from the durable job it moved to PLANNING and its validated profile:
    whether path A is on (``correction.planning_dispatch.after_open_questions``), whether the job
    is frozen ``automatic``, and the job's request digest, which the dispatch record binds.
    Absent, no dispatch is admitted (fail closed).
    """

    after_open_questions: bool
    automatic: bool
    request_sha256: str
    # Path B (``correction.planning_dispatch.unplanned_with_user_scope``): with path A off, the
    # gate still names an open-question stop whose plan has no edit, the one form path B takes.
    unplanned_with_user_scope: bool = False

    def __post_init__(self) -> None:
        if (
            type(self.after_open_questions) is not bool
            or type(self.unplanned_with_user_scope) is not bool
            or type(self.automatic) is not bool
            or type(self.request_sha256) is not str
            or re.fullmatch(r"[0-9a-f]{64}", self.request_sha256) is None
        ):
            raise TypeError("gate dispatch job facts are invalid")


@dataclass(frozen=True, slots=True)
class CorrectionGateInvocation:
    """Inputs whose prompt and source identities must agree before planning."""

    request: CorrectionRequest
    planning: RequirementPlanningInvocation
    audit: AuditInvocation
    # R3-A3 (D17, T6): the job carries a curator ``reference_bundle`` (request schema
    # 0.6). Production strips the bundle from the planning request, so the gate learns
    # of it only through this flag; it counts as explicit references.
    curator_reference_bundle: bool = False
    # GEN-CORRECT: a generate-then-correct job brings its ledger and frozen bundle; None
    # keeps the standalone path (plan, then retrieve).
    prior: PriorGenerationMaterial | None = None
    # B4b: the monotonic instant the planning stage must end (set by the runtime from the
    # planning timeout and the job deadline); None means no region re-plan call is bounded here.
    deadline_monotonic: float | None = None
    # Decision 1048: the stored job facts a planning dispatch needs (set by the runtime); None
    # admits none.
    dispatch_job: DispatchJobFacts | None = None

    def __post_init__(self) -> None:
        if self.dispatch_job is not None and not isinstance(self.dispatch_job, DispatchJobFacts):
            raise TypeError("gate dispatch job facts are invalid")
        if self.deadline_monotonic is not None and (
            isinstance(self.deadline_monotonic, bool)
            or not isinstance(self.deadline_monotonic, (int, float))
            or not math.isfinite(self.deadline_monotonic)
        ):
            raise TypeError("gate planning deadline is invalid")
        if type(self.curator_reference_bundle) is not bool:
            raise TypeError("gate curator reference flag is invalid")
        if self.prior is not None and not isinstance(self.prior, PriorGenerationMaterial):
            raise TypeError("gate prior generation material is invalid")
        if not isinstance(self.request, CorrectionRequest):
            raise TypeError("gate request is invalid")
        plan = None if self.prior is None else self.prior.edit_reference_plan
        if (self.request.upstream_metadata or {}).get(EDIT_REFERENCE_PLAN_SHA256) != (
            None if plan is None else plan.sha256
        ) or (plan is not None and plan.source_sha256 != self.request.source_sha256):
            raise ValueError("gate edit reference plan does not match")
        if not isinstance(self.planning, RequirementPlanningInvocation):
            raise TypeError("gate planning invocation is invalid")
        if self.prior is not None and (
            not prior_edit_intent_matches(self.request, self.prior.ledger)
            or self.planning.edit_instruction is not self.request.edit_instruction
        ):
            raise ValueError("gate prior edit intent does not match")
        if not isinstance(self.audit, AuditInvocation):
            raise TypeError("gate audit invocation is invalid")
        if self.audit.request != self.request:
            raise ValueError("gate audit invocation belongs to another correction request")
        if self.audit.trusted_requirement_ledger is not None:
            raise ValueError("gate owns the audit requirement ledger binding")
        _validate_planning_identity(self.request, self.planning)


class AuditExecutor(Protocol):
    """Narrow synchronous seam; production Qwen service owns its lifecycle."""

    def audit(self, invocation: AuditInvocation) -> AuditExecution: ...


class RequirementAuditCoordinator:
    """Run planner then auditor while making every non-edit path terminal."""

    def __init__(
        self,
        *,
        planner: RequirementPlannerService,
        auditor: AuditExecutor,
        pre_review_check: Callable[
            [AuditPlan, CorrectionGateInvocation], bool | str | PromptPreflightEvidence
        ]
        | None = None,
        auto_references: AutoReferenceStage | None = None,
        merged: MergedEditPlanner | None = None,
        region_replan: RegionReplanHook | None = None,
        rewrite_fit_check: Callable[[AuditPlan, CorrectionGateInvocation, RewrittenIntent], bool]
        | None = None,
        clarification_max_characters: int | None = None,
        image_reader: NegationJudgeCallable | None = None,
        image_reader_settings: ImageReaderSettings | None = None,
        image_reader_identity: Mapping[str, Any] | None = None,
        transfer_window_check: Callable[[], None] | None = None,
        count_reader: NegationJudgeCallable | None = None,
        count_reader_identity: Mapping[str, Any] | None = None,
        count_reader_settings: RequirementPlannerSettings | None = None,
        count_reader_capture: CountReaderFailureCapture | None = None,
    ) -> None:
        self._transfer_window_check = transfer_window_check
        self._count_reader = count_reader
        self._count_reader_identity = count_reader_identity
        self._count_reader_settings = count_reader_settings
        self._count_reader_capture = count_reader_capture
        # Reader 2 of a model-stated image number (decision 589): ``None`` settings is the off
        # state (``language_fields.image_reader.mode`` off or ``language_fields`` off); with
        # settings in mode ``judge`` a missing ``image_reader`` sends a request with attached
        # images to review, never to a pass. The identity (``reader_identity_record``) goes into
        # the evidence of every reading.
        self._image_reader = image_reader
        self._image_reader_settings = image_reader_settings
        self._image_reader_identity = image_reader_identity
        # ``None`` is the off state (``correction.clarification.enabled`` false); otherwise the
        # profile's ``max_question_characters``. Production always passes the profile value.
        if clarification_max_characters is not None and (
            type(clarification_max_characters) is not int or clarification_max_characters < 1
        ):
            raise ValueError("gate clarification limit must be a positive integer")
        self._clarification_max_characters = clarification_max_characters
        if not isinstance(planner, RequirementPlannerService):
            raise TypeError("gate planner must be a RequirementPlannerService")
        if merged is not None and not isinstance(merged, MergedEditPlanner):
            raise TypeError("gate merged step must be a MergedEditPlanner")
        if rewrite_fit_check is not None and not callable(rewrite_fit_check):
            raise TypeError("gate rewrite fit check must be callable")
        self._merged = merged
        # Production passes the guarded routes of the chain; ``None`` means no route has a
        # prompt budget (each route's own guard still refuses an over-budget prompt).
        self._rewrite_fit_check = rewrite_fit_check
        if not hasattr(auditor, "audit") or not callable(auditor.audit):
            raise TypeError("gate auditor must expose a callable audit method")
        if region_replan is not None and not isinstance(region_replan, RegionReplanHook):
            raise TypeError("gate region re-plan hook is invalid")
        self._planner = planner
        self._auditor = auditor
        self._region_replan = region_replan
        self._pre_review_check = pre_review_check
        if auto_references is not None and not isinstance(auto_references, AutoReferenceStage):
            raise TypeError("gate automatic reference stage is invalid")
        self._auto_references = auto_references

    async def run(self, invocation: CorrectionGateInvocation) -> PreEditorOutcome:
        """Return a review bundle only after complete planning and EDIT reconciliation."""

        if not isinstance(invocation, CorrectionGateInvocation):
            raise TypeError("gate invocation is invalid")
        if self._transfer_window_check is not None:
            try:
                await run_non_abandonable_thread(self._transfer_window_check)
            except StoreTransferWindowError as error:
                return _with_first_stop(
                    _blocked(invocation.request.request_id, error.code), STAGE_PLANNER
                )
        trace = _MergedTrace()
        cancellation = threading.Event()
        with (
            collect_edit_provider_failures() as provider_failures,
            bound_model_text_job(
                request_id=invocation.request.request_id,
                request_sha256=hashlib.sha256(
                    invocation.request.original_prompt.encode("utf-8")
                ).hexdigest(),
                allow_cloud=invocation.request.policy.allow_cloud is True,
                cancelled=cancellation.is_set,
                remaining_seconds=lambda: (
                    0.0
                    if invocation.deadline_monotonic is None
                    else invocation.deadline_monotonic - time.monotonic()
                ),
                replay=invocation.prior is not None,
                mode="edit",
            ),
        ):
            try:
                outcome = await self._run(invocation, trace, cancelled=cancellation.is_set)
            except asyncio.CancelledError:
                cancellation.set()
                raise
        if (
            invocation.prior is not None
            and invocation.prior.edit_reference_plan is not None
            and outcome.placement_proposal is not None
        ):
            # A child would need its own plan tied to the new review and request.
            return _with_first_stop(
                _blocked(
                    invocation.request.request_id,
                    "edit_reference_plan_mismatch",
                    ledger=outcome.ledger,
                ),
                trace.first_stop_stage,
            )
        update: dict[str, object] = {}
        if provider_failures:
            update["provider_failures"] = tuple(provider_failures)
        honoured = (
            None
            if outcome.ledger is None
            else self._honoured_clarification(
                outcome.ledger, carried_out=invocation.prior is not None
            )
        )
        if honoured is not None:
            update["clarification"] = honoured
        result = trace.result
        if result is not None and result.pending is not None:
            # A path that ended before the rewrite tail (a blocked, no-op or review outcome) never
            # reaches the model check; a pending candidate must not leave the gate.
            result = withdraw_rewrite(result, CANDIDATE_CHECK_NOT_REACHED)
        if result is not None and outcome.merged_edit_rewrite is None:
            evidence = result.evidence
            bundle = outcome.review_bundle
            if (
                result.binding is not None
                and bundle is not None
                and bundle.edit_rewrite == result.binding
            ):
                # "bound" is only claimed where the bundle really carries the text; an admitted
                # rewrite of an outcome with no bundle (no-op, blocked) stays "admitted".
                evidence = evidence.model_copy(update={"status": BOUND})
            # Evidence only: the outcome's other fields (and so its digests) are untouched.
            update["merged_edit_rewrite"] = evidence
        if trace.seconds is not None:
            update["merged_seconds"] = trace.seconds
        if trace.image_reading is not None and outcome.review_bundle is None:
            # An outcome with a bundle already carries it (``_review_outcome``); every other exit
            # of a run that asked reader 2 (stopped, no-op, blocked later) records it here.
            update["image_reading"] = trace.image_reading
        return _with_first_stop(
            outcome.model_copy(update=update) if update else outcome, trace.first_stop_stage
        )

    def _honoured_clarification(
        self, ledger: RequirementLedger, *, carried_out: bool
    ) -> PlannerClarification | None:
        """The planner's question when the profile honours it, else ``None``.

        Honoured only when ``correction.clarification`` is on, the ledger is complete and
        trusted (an untrusted ledger never ends a job on a model claim), and the question
        fits ``max_question_characters`` (a longer one is ignored, never cut). ``carried_out``
        is true for a generate-then-correct job (``invocation.prior``): its generation job already
        carried out this very ledger's reading, so a ``none`` ("no reading can be carried out")
        contradicts the ledger and is ignored; a ``usable`` question is still carried. Structure
        only, the question text is never read.
        """

        limit = self._clarification_max_characters
        found = ledger.clarification
        if (
            limit is None
            or found is None
            or found.interpretation == CLARIFICATION_CLEAR
            or ledger.status is not LedgerStatus.COMPLETE
            or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
            or ledger.upgraded_from_version is not None
            or len(found.question) > limit
            or (carried_out and found.interpretation == CLARIFICATION_NONE)
        ):
            return None
        return found

    async def _read_image_numbers(
        self, invocation: CorrectionGateInvocation, ledger: RequirementLedger
    ) -> ImageReading | None:
        """Reader 2 of the request's image numbers (``None``: the profile has it off).

        The images a user can number are all the images of the request in the order they were
        sent: the source is image 1 and the references follow (the same order as the compiled
        editor prompt's tags and ``AuditInvocation.images``). One call in a worker thread,
        bounded by the profile timeout and what is left of the planning deadline.
        """

        settings = self._image_reader_settings
        if settings is None or settings.mode == "off":
            return None
        deadline = invocation.deadline_monotonic
        allow_cloud = invocation.request.policy.allow_cloud is True

        def read() -> ImageReading:
            # The request's own cloud veto binds inside the worker thread that makes the call.
            with bound_reader_request_policy(allow_cloud):
                return run_image_reader(
                    self._image_reader,
                    ledger=ledger,
                    request_text=invocation.planning.original_prompt.raw_content,
                    settings=settings,
                    attached_images=len(invocation.audit.images),
                    reader_identity=self._image_reader_identity,
                    reference_roster=tuple(
                        item.manifest.sha256 for item in invocation.audit.images
                    ),
                    max_envelope_bytes=self._planner.max_response_bytes,
                    owner_run_id=invocation.planning.request_id,
                    remaining_seconds=(
                        (lambda: settings.timeout_seconds)
                        if deadline is None
                        else (lambda: remaining_seconds(deadline, time.monotonic()) or 0.0)
                    ),
                )

        return await run_non_abandonable_thread(read)

    def _read_edit_counts(
        self,
        invocation: CorrectionGateInvocation,
        ledger: RequirementLedger,
        violated: tuple[int, ...],
        proposals: Mapping[int, EditProposal],
        placement_quantitative: bool,
    ) -> StagedCountReview | None:
        settings, judge, identity = (
            self._count_reader_settings,
            self._count_reader,
            self._count_reader_identity,
        )
        if settings is None or judge is None or identity is None:
            return None
        if ledger.planner_payload_version != CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
            return None
        original = invocation.planning.original_prompt
        obligated = frozenset(ledger.requirements[index].id for index in violated)
        if not placement_quantitative and not count_targets(ledger, obligated):
            return None
        targets = count_targets(
            ledger,
            obligated,
            placement_ids=frozenset(
                ledger.requirements[index].id
                for index, proposal in proposals.items()
                if proposal.scope == "add_missing_object"
            ),
            original=original,
        )
        if not targets or original.sha256 != ledger.original_prompt_sha256:
            return None
        if invocation.prior is not None:
            receipt = invocation.prior.count_receipt
            if receipt is not None:
                if receipt.model_id != identity["model_id"]:
                    return None
                if _prior_receipt_covers_targets(receipt, ledger, targets, original.sha256):
                    return StagedCountReview(
                        (),
                        None,
                        receipt.verdicts,
                        receipt.request_sha256,
                        receipt.reply_sha256,
                        receipt.model_id,
                    )
        request = invocation.request
        try:
            request.policy.extra_vlm_calls_limit()
        except ExtraVlmCallsUnresolvedError:
            return None
        timeout = settings.language_fields.reviewed_second_reader.timeout_seconds
        deadline = invocation.deadline_monotonic
        if timeout is None or deadline is None or deadline <= time.monotonic():
            return None
        removed = frozenset(
            ledger.requirements[index].id
            for index, item in proposals.items()
            if item.operation is EditOperationKind.REMOVE
        )
        stage = self._auto_references
        questions: tuple[NegationQuestion, ...] = ()
        if stage is not None and not (
            request.explicit_reference_ids
            or invocation.audit.has_reference_images
            or invocation.curator_reference_bundle
        ):
            questions = stage.count_review_questions(
                original=original, ledger=ledger, removed=removed
            )
        reader = CountReader(
            judge,
            prompt=original.raw_content,
            job_id=request.request_id,
            model=identity["model_id"],
            targets=targets,
            max_reply_bytes=settings.max_response_bytes,
        )
        with bound_reader_request_policy(request.policy.allow_cloud is True):
            result = run_negation_judgement(
                reader,
                questions=questions,
                request_text=original.raw_content,
                ledger=ledger,
                timeout_seconds=min(timeout, deadline - time.monotonic()),
                owner_run_id=f"{request.request_id}.auto-reference-negation"[:256],
                cancelled=lambda: deadline <= time.monotonic(),
                count_enabled=True,
            )
        if reader.user_sha256 is not None:
            result = replace(
                result,
                request_sha256=reader.user_sha256,
                template_id=COUNT_READER_REVISION,
                template_sha256=reader.template_sha256,
            )
        timed_out = deadline <= time.monotonic()
        codes = list(reader.rejection_codes)
        if result.failure is not None and result.failure not in codes:
            codes.append(result.failure)
        if timed_out and "deadline_exceeded" not in codes:
            codes.append("deadline_exceeded")
        capture_label: str | None = None
        capture_sha256: str | None = None
        failed_content = reader.failed_reply_content
        if (
            failed_content is None
            and (reader.rejection_codes or result.failure is not None)
            and result.replies
        ):
            failed_content = result.replies[-1].content
        if (
            self._count_reader_capture is not None
            and (reader.rejection_codes or result.failure is not None)
            and isinstance(failed_content, str)
        ):
            captured = self._count_reader_capture.save(
                FailedCountReaderReply(
                    content=failed_content,
                    model_id=identity["model_id"],
                    model_identity=(result.replies[-1].model_identity if result.replies else None),
                    prompt_revision=COUNT_READER_REVISION,
                    prompt_sha256=reader.user_sha256 or "",
                    rejection_codes=tuple(codes),
                    abstained_ids=reader.abstained_ids,
                ),
                output_directory=request.output_dir,
            )
            capture_label = captured.label
            capture_sha256 = captured.response_sha256
        succeeded = result.failure is None and not timed_out and not reader.rejection_codes
        return StagedCountReview(
            questions,
            result,
            reader.verdicts if succeeded else (),
            reader.request_sha256 if succeeded else None,
            reader.reply_sha256 if succeeded else None,
            identity["model_id"],
            rejection_codes=tuple(codes),
            abstained_ids=reader.abstained_ids,
            capture_label=capture_label,
            capture_sha256=capture_sha256,
        )

    async def _run(
        self,
        invocation: CorrectionGateInvocation,
        trace: _MergedTrace,
        *,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> PreEditorOutcome:
        merged_plan: MergedEditPlan | None = None
        if invocation.prior is not None:
            # GEN-CORRECT: the generation job's trusted ledger; the planner is never called.
            ledger = invocation.prior.ledger
            if (
                ledger.status is not LedgerStatus.COMPLETE
                or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
                or ledger.upgraded_from_version is not None
            ):
                return _blocked(
                    invocation.request.request_id, "prior_ledger_untrusted", ledger=ledger
                )
            if not _prior_ledger_matches_request(ledger, invocation.request):
                return _blocked(
                    invocation.request.request_id, "prior_ledger_prompt_mismatch", ledger=ledger
                )
        else:
            try:
                if self._merged is None:
                    planned = await self._planner.plan(invocation.planning)
                else:
                    merged_plan = await self._merged.plan(invocation.planning)
                    trace.seconds = merged_plan.outcome.seconds
                    planned = merged_plan.planning
            except Exception as error:
                if self._merged is None and not isinstance(
                    error, (PlannerBusyError, PlannerSourceImageMissingError)
                ):
                    _LOG.error(_UNEXPECTED_PLANNER_ERROR)
                return _blocked(
                    invocation.request.request_id,
                    "planner_execution_failed",
                    *(() if self._merged is None else (_merged_unavailable_detail(error),)),
                    planner_error_class=provider_failure_detail(error).partition(":")[0],
                )
            ledger = planned.ledger
            unbound = merged_plan is not None and merged_plan.concepts_unbound
            if (
                unbound
                or planned.decision is not PlannerServiceDecision.COMPLETE
                or ledger.status is not LedgerStatus.COMPLETE
                or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
                or ledger.upgraded_from_version is not None
            ):
                # Only a call that was asked for the plan can end here (a trusted structured
                # ledger never reaches this branch); the detail names the closed failure. A
                # concept answer without a complete identity is an untrusted plan whatever the
                # ledger says: nothing is edited on it.
                failure = (
                    IDENTITY_UNBOUND
                    if unbound
                    else None
                    if merged_plan is None
                    else merged_plan.outcome.failure
                )
                merged_detail = () if failure is None else (f"{MERGED_VLM_UNAVAILABLE}:{failure}",)
                # Decision 1083: a safety-blocked request keeps its own code, which no plan-less
                # route lists, so the provider's refusal is never bypassed by an edit.
                return _blocked(
                    invocation.request.request_id,
                    operation_issue_from_attempts(reversed(ledger.planner_attempts))
                    or (
                        PLANNER_SAFETY_BLOCKED
                        if safety_block_stands(ledger, trusted_plan_required=True)
                        else "planner_incomplete"
                    ),
                    *merged_detail,
                    ledger=ledger,
                )
            if not _ledger_matches_invocation(ledger, invocation):
                return _blocked(
                    invocation.request.request_id,
                    "planner_identity_mismatch",
                    ledger=ledger,
                )
            operation = operation_facts(
                ledger, edit_instruction=invocation.planning.edit_instruction
            )
            if operation.problems:
                return _blocked(
                    invocation.request.request_id, operation.problems[0].code, ledger=ledger
                )
            if not _retag_granted(invocation, ledger):
                return _blocked(
                    invocation.request.request_id, OPERATION_RETAG_GRANT_REFUSED, ledger=ledger
                )
            if merged_plan is not None and self._merged is not None:
                try:
                    trace.result = self._merged.rewrite(
                        merged_plan,
                        ledger,
                        original_text=invocation.planning.original_prompt.raw_content,
                        original_format=invocation.planning.original_prompt.declared_format,
                        policy=invocation.request.policy,
                    )
                except Exception as error:
                    # The rewrite is an addition; its check failing never hides the plan, and
                    # the compiled instruction stands. The closed class says what failed.
                    trace.result = MergedEditRewrite(
                        MergedEditRewriteEvidence(
                            status="not_admitted",
                            reason=f"rewrite_check_failed:{closed_error_class(error)}",
                        ),
                        None,
                    )
            # Once, on the final ledger (a planner repair has already settled), before any audit
            # call or reference work. A generate-then-correct job (``prior``) was read by its
            # generation job.
            reading = await self._read_image_numbers(invocation, ledger)
            if reading is not None:
                trace.image_reading = image_reading_evidence(
                    reading,
                    attached_images=len(invocation.audit.images),
                    reader=self._image_reader_identity,
                )
                if reading.review is not None:
                    return _blocked(invocation.request.request_id, reading.review, ledger=ledger)

        if invocation.prior is not None:
            operation = operation_facts(
                ledger, edit_instruction=invocation.planning.edit_instruction
            )
            if operation.problems:
                return _blocked(
                    invocation.request.request_id, operation.problems[0].code, ledger=ledger
                )
            if not _retag_granted(invocation, ledger):
                return _blocked(
                    invocation.request.request_id, OPERATION_RETAG_GRANT_REFUSED, ledger=ledger
                )
        ambiguous = self._honoured_clarification(ledger, carried_out=invocation.prior is not None)
        if ambiguous is not None and ambiguous.interpretation == CLARIFICATION_NONE:
            # R-260: no usable reading, so no audit call is spent and no edit is attempted;
            # the question is the result (the runtime settles it as ``request_ambiguous``).
            return _blocked(invocation.request.request_id, REASON_REQUEST_AMBIGUOUS, ledger=ledger)
        bound_audit = replace(
            invocation.audit,
            trusted_requirement_ledger=ledger,
            count_repair=() if invocation.prior is None else invocation.prior.count_repair,
            attested_violations=(
                () if invocation.prior is None else invocation.prior.attested_violations
            ),
            attested_removal=(
                None if invocation.prior is None else invocation.prior.attested_removal
            ),
            read_prompt_counts=lambda violated, proposals, placement_quantitative: (
                self._read_edit_counts(
                    invocation, ledger, violated, proposals, placement_quantitative
                )
            ),
        )
        # Decision 1048 (trace option 2): every stop from here on came at or after the audit call.
        trace.first_stop_stage = STAGE_AUDIT
        try:
            execution = await run_non_abandonable_thread(self._auditor.audit, bound_audit)
        except AuditExecutionError as error:
            # The code is a fixed redacted identifier, never model text; retaining it is
            # the only way to tell a transport failure from an invalid reply afterwards.
            detail = f"audit_error:{error.code}"
            # Decision 555: the closed ``category:code`` label of a refused reply, so the reason
            # says which validation failed (never model text or a value).
            reply_detail = (
                f"audit_reply:{error.detail.replace(',', '.')}" if error.detail is not None else ""
            )
            return _blocked(
                invocation.request.request_id,
                "audit_execution_failed",
                *(item for item in (detail, reply_detail) if _REASON_DETAIL.fullmatch(item)),
                ledger=ledger,
            )
        except Exception as error:
            return _blocked(
                invocation.request.request_id,
                "audit_execution_failed",
                f"audit_error_class:{closed_error_class(error)}",
                ledger=ledger,
            )
        if not isinstance(execution, AuditExecution):
            return _blocked(
                invocation.request.request_id,
                "audit_execution_invalid",
                ledger=ledger,
            )
        if not isinstance(execution.plan, AuditPlan):
            return _blocked(
                invocation.request.request_id,
                "audit_plan_invalid",
                ledger=ledger,
            )
        if execution.reconciliation is None:
            return _blocked(
                invocation.request.request_id,
                "reconciliation_missing",
                ledger=ledger,
            )
        plan_sha256 = canonical_plan_sha256(execution.plan)
        if not _comparison_bound(bound_audit, execution):
            return _blocked(
                invocation.request.request_id,
                "audit_comparison_binding_mismatch",
                ledger=ledger,
                audit_plan_sha256=plan_sha256,
            )
        reconciliation = reconcile_audit_plan(
            ledger, execution.plan, reference_comparison=bool(bound_audit.comparison_references)
        )
        if execution.reconciliation != reconciliation:
            return _blocked(
                invocation.request.request_id,
                "reconciliation_mismatch",
                ledger=ledger,
                audit_plan_sha256=plan_sha256,
            )
        if invocation.prior is not None and _unplanned_attested_violations(
            invocation.prior.attested_violations, execution.plan
        ):
            # Corfix (RCA corrca): the generation verifier attested a mandatory row violated, and
            # the local re-audit may add detail but never overrule it. A plan that does not carry
            # every such row as violated settles explicitly, never as a no-op or an edit.
            return _blocked(
                invocation.request.request_id,
                REASON_VERIFIER_VIOLATION_UNPLANNED,
                ledger=ledger,
                audit_plan_sha256=plan_sha256,
            )
        dispatch_evidence: PlanningDispatchEvidence | None = None
        if reconciliation.outcome is ReconciliationOutcome.NO_OP:
            auto = await self._run_auto_references(invocation, ledger, execution, merged_plan)
            if isinstance(auto, PreEditorOutcome):
                return auto
            if auto is not None and auto.placement_proposal is not None:
                return self._automatic_placement_review(invocation, ledger, execution, auto)
            if auto is not None and auto.plan is not execution.plan:
                # T1: the stage synthesized an edit into the audited no-op plan; the
                # frozen plan passes every gate an audited EDIT plan passes.
                return self._synthesized_review(
                    invocation, ledger, execution, auto, trace.image_reading
                )
            if auto is not None and auto.evidence.cap_reasons:
                # D13: an audited gap (mismatch without an edit, unavailable
                # retrieval, ...) turns the no-op into review, never a silent pass.
                return PreEditorOutcome(
                    status=PreEditorStatus.NEEDS_REVIEW,
                    reason_codes=tuple(
                        dict.fromkeys((*auto.evidence.cap_reasons, *reconciliation.reason_codes))
                    )[:_MAX_REASON_CODES],
                    request_id=invocation.request.request_id,
                    ledger_sha256=ledger.sha256,
                    ledger=ledger,
                    audit_plan_sha256=plan_sha256,
                    auto_references=auto.evidence,
                    auto_reference_payload=auto,
                )
            return PreEditorOutcome(
                status=PreEditorStatus.NO_OP,
                reason_codes=reconciliation.reason_codes,
                request_id=invocation.request.request_id,
                ledger_sha256=ledger.sha256,
                ledger=ledger,
                audit_plan_sha256=plan_sha256,
                auto_references=None if auto is None else auto.evidence,
                auto_reference_payload=auto,
            )
        if (
            reconciliation.outcome is not ReconciliationOutcome.EDIT
            or not reconciliation.edit_authorized
        ):
            if execution.placement_proposal is not None:
                placement_receipt = execution_audit_receipt(execution)
                if placement_receipt is None or type(self._auditor) is not QwenAuditService:
                    return _blocked(
                        invocation.request.request_id,
                        "placement_provenance_missing",
                        ledger=ledger,
                        audit_plan_sha256=plan_sha256,
                    )
                review = execution.count_review
                placement_counts = (
                    CountReaderReceipt(
                        invocation.request.request_id,
                        ledger.sha256,
                        review.count_request_sha256,
                        review.reply_sha256,
                        review.model_id,
                        review.verdicts,
                    )
                    if review is not None
                    and review.count_request_sha256 is not None
                    and review.reply_sha256 is not None
                    and review.verdicts
                    else None
                )
                pending_placement = PendingPlacementEvidence.from_execution(
                    execution.placement_proposal, prompt_counts=placement_counts
                )
                auto = await self._run_auto_references_for_placement(
                    invocation,
                    ledger,
                    execution,
                    pending_placement,
                    placement_receipt,
                    merged_plan,
                )
                if isinstance(auto, PreEditorOutcome):
                    return auto
                final_proposal = (
                    pending_placement
                    if auto is None or auto.placement_proposal is None
                    else auto.placement_proposal
                )
                answerers = (
                    execution.answerers
                    if auto is None or not auto.placement_answerers
                    else auto.placement_answerers
                )
                return PreEditorOutcome(
                    status=PreEditorStatus.NEEDS_REVIEW,
                    reason_codes=("placement_not_permitted",),
                    request_id=invocation.request.request_id,
                    ledger_sha256=ledger.sha256,
                    ledger=ledger,
                    audit_plan_sha256=plan_sha256,
                    placement_proposal=final_proposal,
                    placement_receipt=placement_receipt,
                    placement_answerers=answerers,
                    placement_prompt_sha256=hashlib.sha256(
                        (execution.prompt.system_text + "\0" + execution.prompt.user_text).encode()
                    ).hexdigest(),
                    placement_response_sha256s=tuple(
                        item.sha256 for item in execution.raw_response_artifacts
                    ),
                    placement_response_paths=tuple(
                        item.relative_path for item in execution.raw_response_artifacts
                    ),
                    auto_references=None if auto is None else auto.evidence,
                    auto_reference_payload=auto,
                    unchanged_placement_reference_sha256=(
                        unchanged_placement_reference_sha256(
                            placement_receipt, pending_placement, auto.evidence
                        )
                        if auto is not None and final_proposal == pending_placement
                        else None
                    ),
                )
            # Placement codes say which check stopped an added object; they are fixed
            # application identifiers, filtered again so no other text can pass.
            placement_codes = tuple(
                code
                for code in getattr(execution, "review_reason_codes", ())
                if isinstance(code, str) and _REASON_DETAIL.fullmatch(code)
            )
            stop_reasons = tuple(dict.fromkeys((*reconciliation.reason_codes, *placement_codes)))[
                :_MAX_REASON_CODES
            ]
            dispatch = self._open_question_dispatch(
                invocation,
                bound_audit,
                ledger,
                execution,
                reconciliation,
                placement_codes=placement_codes,
                stop_reasons=stop_reasons,
                cancelled=cancelled,
            )
            if not isinstance(dispatch, _AdmittedDispatch):
                stopped = _blocked(
                    invocation.request.request_id,
                    *stop_reasons,
                    ledger=ledger,
                    audit_plan_sha256=plan_sha256,
                )
                # The refusal is kept in process for the runtime's G01 record only; the stored
                # outcome bytes are those of the plain stop.
                return (
                    stopped
                    if dispatch is None
                    else stopped.model_copy(update={"dispatch_refusal": dispatch})
                )
            # Decision 1048 path A: the derived EDIT plan continues down the ordinary tail (prompt
            # budget, rewrite fit, bundle); the dispatch record rides on the bundle.
            execution = dispatch.execution
            reconciliation = dispatch.reconciliation
            dispatch_evidence = dispatch.evidence
        if dispatch_evidence is None:
            execution, reconciliation, region_replan = await self._replan_regions(
                invocation, bound_audit, ledger, execution, reconciliation
            )
        else:
            # A derived plan is never re-planned: a re-plan is a new model plan with its own
            # receipt, which the dispatch record does not bind. A derived plan outside the user's
            # mask is answered by the source at support assembly (decision 384).
            region_replan = None
        # Every outcome from here names the plan that is now in hand (the accepted re-plan, else
        # the first plan) and carries the attempt records, so a refusal of a re-planned plan is
        # never reported against the first plan.
        plan_sha256 = canonical_plan_sha256(execution.plan)
        if self._pre_review_check is not None:
            try:
                fits = self._pre_review_check(execution.plan, invocation)
            except (TypeError, ValueError, PromptCounterSetupError) as error:
                fits = _preflight_error_evidence(error)
            if fits is not True:
                reason, preflight = _pre_review_refusal(fits)
                return _blocked(
                    invocation.request.request_id,
                    reason,
                    ledger=ledger,
                    audit_plan_sha256=plan_sha256,
                    region_replan=region_replan,
                    prompt_preflight=preflight,
                )
        auto = await self._run_auto_references(invocation, ledger, execution, merged_plan)
        if isinstance(auto, PreEditorOutcome):
            return auto
        if auto is not None and auto.placement_proposal is not None:
            return self._automatic_placement_review(invocation, ledger, execution, auto)
        if trace.result is not None:
            if auto is not None:
                # An automatic-reference route sends references the rewrite does not name, and
                # its plan may be synthesized: the compiled instruction stands.
                trace.result = withdraw_rewrite(trace.result, REWRITE_AUTO_REFERENCE_ROUTE)
            elif _carries_references(invocation, execution.plan):
                # The route sends a rewrite only to a reference-free job (M3b deviation 1), so
                # the evidence must not say a rewrite will be sent; no model call is spent.
                trace.result = withdraw_rewrite(trace.result, REWRITE_REFERENCES_PRESENT)
            else:
                # The rewrite must fit every guarded route with the plan that is now final (the
                # accepted re-plan, else the first plan); a drop leaves the plan's own text.
                plan = execution.plan
                check = self._rewrite_fit_check
                trace.result = apply_rewrite_fit(
                    trace.result,
                    None if check is None else (lambda intent: check(plan, invocation, intent)),
                )
                if trace.result.pending is not None and self._merged is not None:
                    # Last, so that no model call is spent on a rewrite that will not be sent. The
                    # runtime awaits this whole gate under its planning deadline, so the check
                    # gets only what is left of it: a check that cannot finish inside it is
                    # withdrawn, never allowed to cost the job.
                    trace.result = await self._merged.check_rewrite(
                        trace.result,
                        ledger,
                        job_id=invocation.planning.request_id,
                        gate_remaining_seconds=remaining_seconds(
                            invocation.deadline_monotonic, time.monotonic()
                        ),
                    )
        if auto is not None and auto.plan is not execution.plan:
            return self._synthesized_review(
                invocation, ledger, execution, auto, trace.image_reading
            )
        try:
            return self._review_outcome(
                invocation,
                ledger,
                execution,
                reconciliation,
                plan=execution.plan,
                auto=auto,
                region_replan=region_replan,
                edit_rewrite=None if trace.result is None else trace.result.binding,
                image_reading=trace.image_reading,
                planning_dispatch=dispatch_evidence,
            )
        except ValueError as error:
            # A bundle the validators refuse never reaches the editor and never leaves the job
            # as an unnamed failure: it settles with the check that refused it (closed code).
            return _blocked(
                invocation.request.request_id,
                *_bundle_invalid_reasons(error),
                ledger=ledger,
                audit_plan_sha256=plan_sha256,
                region_replan=region_replan,
            )

    async def _check_region(
        self, hook: RegionReplanHook, plan: AuditPlan, job_id: str, deadline: float | None
    ) -> tuple[RegionVerdict | None, AttemptDetail | None, int]:
        """SAM-preview one plan in a worker thread: a verdict, or why none (and the ms spent)."""

        started = hook.clock()
        verdict: RegionVerdict | None = None
        detail: AttemptDetail | None = None
        try:
            verdict = await run_non_abandonable_thread(hook.check, plan, job_id, deadline)
        except RegionCheckError as error:
            detail = error.detail
        except Exception as error:
            # A SAM, store or mask failure cannot certify the plan: never "in region". The
            # evidence detail is a closed schema value; the closed class goes to the log.
            _LOG.warning("region_preview_failed:%s", closed_error_class(error))
            detail = "sam_preview_failed"
        if verdict is None and detail is None:
            detail = "mask_unavailable"
        return verdict, detail, _milliseconds(hook.clock() - started)

    async def _replan_regions(
        self,
        invocation: CorrectionGateInvocation,
        bound_audit: AuditInvocation,
        ledger: RequirementLedger,
        execution: AuditExecution,
        reconciliation: ObservationReconciliation,
    ) -> tuple[AuditExecution, ObservationReconciliation, RegionReplanEvidence | None]:
        """B4b (E6): re-plan inside the user's mask while every edit lies outside it.

        Runs only for a masked job whose first plan the pixel check finds wholly outside the
        mask; otherwise the first plan passes through untouched. At most ``max_attempts``
        re-plan calls; every attempt (a crash, a malformed reply, a SAM failure included) is
        recorded and counts. A re-plan is accepted only when it keeps every requirement's
        state and passes the same reply checks as a first plan, and the pixel check finds it
        inside the mask. When none is accepted the first plan is kept, so execution answers the
        source. Nothing here authorizes anything.
        """

        unchanged = (execution, reconciliation, None)
        hook = self._region_replan
        replan = getattr(self._auditor, "replan_region", None)
        if (
            hook is None
            or hook.max_attempts == 0
            or self._auto_references is not None
            or not callable(replan)
            or execution.observation is None
            or not plan_is_replannable(execution.plan)
        ):
            return unchanged
        job_id = invocation.request.request_id
        deadline = invocation.deadline_monotonic
        first, _, first_ms = await self._check_region(hook, execution.plan, job_id, deadline)
        if first is None or first.in_region:
            return unchanged
        mask_sha256 = first.user_mask_sha256
        first_sha256 = canonical_plan_sha256(execution.plan)
        attempts: list[RegionReplanAttempt] = [
            RegionReplanAttempt(
                index=0,
                plan_sha256=first_sha256,
                outcome="out_of_region",
                detail="empty_sam_support" if first.support_mask_sha256 is None else None,
                support_mask_sha256=first.support_mask_sha256,
                sam_response_sha256=first.sam_response_sha256,
                preview_ms=first_ms,
            )
        ]
        seen: list[AuditPlan] = [execution.plan]
        accepted: tuple[AuditExecution, ObservationReconciliation] | None = None
        for index in range(1, hook.max_attempts + 1):
            remaining = remaining_seconds(deadline, hook.clock())
            if remaining is not None and remaining <= 0:
                break
            started = hook.clock()
            try:
                hint = RegionHint(
                    box_percent_xyxy=first.box_percent_xyxy,
                    avoid_targets=avoid_targets(tuple(seen)),
                )
                candidate = await run_non_abandonable_thread(
                    replan,
                    bound_audit,
                    verdicts=execution.observation,
                    hint=hint,
                    attempt=index,
                    timeout_seconds=remaining,
                )
            except AuditExecutionError as error:
                malformed = error.code in MALFORMED_AUDIT_CODES
                attempts.append(
                    RegionReplanAttempt(
                        index=index,
                        plan_sha256=None,
                        outcome="malformed" if malformed else "crashed",
                        detail="reply_invalid" if malformed else "planner_unavailable",
                        plan_ms=_milliseconds(hook.clock() - started),
                    )
                )
                continue
            except Exception as error:
                # The evidence detail is a closed schema value; the closed class goes to the log.
                _LOG.warning("region_replan_failed:%s", closed_error_class(error))
                attempts.append(
                    RegionReplanAttempt(
                        index=index,
                        plan_sha256=None,
                        outcome="crashed",
                        detail="planner_unavailable",
                        plan_ms=_milliseconds(hook.clock() - started),
                    )
                )
                continue
            plan_ms = _milliseconds(hook.clock() - started)
            if (
                not isinstance(candidate, AuditExecution)
                or not isinstance(candidate.plan, AuditPlan)
                or candidate.reconciliation is None
                or not _comparison_bound(bound_audit, candidate, region_replan=True)
            ):
                attempts.append(
                    RegionReplanAttempt(
                        index=index,
                        plan_sha256=None,
                        outcome="malformed",
                        detail="reply_invalid",
                        plan_ms=plan_ms,
                    )
                )
                continue
            plan_sha256 = canonical_plan_sha256(candidate.plan)
            seen.append(candidate.plan)
            if not plan_is_replannable(candidate.plan):
                attempts.append(
                    RegionReplanAttempt(
                        index=index,
                        plan_sha256=plan_sha256,
                        outcome="out_of_region",
                        detail="unsupported_region_kind",
                        plan_ms=plan_ms,
                    )
                )
                continue
            recomputed = reconcile_audit_plan(
                ledger, candidate.plan, reference_comparison=bool(bound_audit.comparison_references)
            )
            if not same_requirement_state(execution.plan, candidate.plan):
                failure: AttemptDetail | None = "requirement_set_changed"
            elif (
                candidate.reconciliation != recomputed
                or recomputed.outcome is not ReconciliationOutcome.EDIT
                or not recomputed.edit_authorized
            ):
                failure = "reconcile_not_edit"
            else:
                failure = None
            if failure is not None:
                attempts.append(
                    RegionReplanAttempt(
                        index=index,
                        plan_sha256=plan_sha256,
                        outcome="malformed",
                        detail=failure,
                        plan_ms=plan_ms,
                    )
                )
                continue
            verdict, detail, preview_ms = await self._check_region(
                hook, candidate.plan, job_id, deadline
            )
            if verdict is None:
                attempts.append(
                    RegionReplanAttempt(
                        index=index,
                        plan_sha256=plan_sha256,
                        outcome="crashed",
                        detail=detail,
                        plan_ms=plan_ms,
                        preview_ms=preview_ms,
                    )
                )
                continue
            if verdict.user_mask_sha256 != mask_sha256:
                # The mask is read again for every check; a different one ends the loop and
                # nothing from it is accepted (the first plan stays).
                attempts.append(
                    RegionReplanAttempt(
                        index=index,
                        plan_sha256=plan_sha256,
                        outcome="crashed",
                        detail="mask_changed",
                        plan_ms=plan_ms,
                        preview_ms=preview_ms,
                    )
                )
                break
            attempts.append(
                RegionReplanAttempt(
                    index=index,
                    plan_sha256=plan_sha256,
                    outcome="in_region" if verdict.in_region else "out_of_region",
                    detail=(
                        None
                        if verdict.in_region or verdict.support_mask_sha256 is not None
                        else "empty_sam_support"
                    ),
                    support_mask_sha256=verdict.support_mask_sha256,
                    sam_response_sha256=verdict.sam_response_sha256,
                    plan_ms=plan_ms,
                    preview_ms=preview_ms,
                )
            )
            if verdict.in_region:
                accepted = (candidate, recomputed)
                break
        if len(attempts) == 1:
            # No re-plan call was admitted (the deadline had passed): nothing to record.
            return unchanged
        evidence = RegionReplanEvidence(
            schema_version="region-replan-evidence-v1",
            max_attempts=hook.max_attempts,
            user_mask_sha256=mask_sha256,
            attempts=tuple(attempts),
        )
        if accepted is None:
            return execution, reconciliation, evidence
        return accepted[0], accepted[1], evidence

    def _automatic_placement_review(
        self,
        invocation: CorrectionGateInvocation,
        ledger: RequirementLedger,
        execution: AuditExecution,
        auto: AutoReferenceStageResult,
    ) -> PreEditorOutcome:
        """Stop the parent; publication and F4 supply all subsequent ADD authority."""
        return PreEditorOutcome(
            status=PreEditorStatus.NEEDS_REVIEW,
            reason_codes=("placement_attestation_required",),
            request_id=invocation.request.request_id,
            ledger_sha256=ledger.sha256,
            ledger=ledger,
            audit_plan_sha256=canonical_plan_sha256(execution.plan),
            placement_proposal=auto.placement_proposal,
            placement_receipt=auto.placement_receipt,
            placement_answerers=auto.placement_answerers,
            placement_prompt_sha256=auto.placement_prompt_sha256,
            placement_response_sha256s=auto.evidence.placement_response_sha256s,
            auto_references=auto.evidence,
            auto_reference_payload=auto,
        )

    def _synthesized_review(
        self,
        invocation: CorrectionGateInvocation,
        ledger: RequirementLedger,
        execution: AuditExecution,
        auto: AutoReferenceStageResult,
        image_reading: ImageReadingEvidence | None = None,
    ) -> PreEditorOutcome:
        """Freeze a plan the stage changed only if it is an authorized, fitting EDIT plan.

        The changed plan is reconciled against the ledger and checked against the route
        prompt budget exactly like an audited plan; any refusal blocks the job with the
        evidence attached, never a silent fallback to another plan.
        """

        request_id = invocation.request.request_id
        plan = auto.plan
        plan_sha256 = canonical_plan_sha256(plan)
        reconciliation = reconcile_audit_plan(
            ledger, plan, reference_comparison=bool(invocation.audit.comparison_references)
        )
        reason: str | None = None
        refusal: str | None = None
        preflight: PromptPreflightEvidence | None = None
        if (
            reconciliation.outcome is not ReconciliationOutcome.EDIT
            or not reconciliation.edit_authorized
        ):
            reason = "auto_reference_synthesis_invalid"
        elif self._pre_review_check is not None:
            try:
                fits = self._pre_review_check(plan, invocation)
            except (TypeError, ValueError, PromptCounterSetupError) as error:
                fits = _preflight_error_evidence(error)
            if fits is not True:
                reason, preflight = _pre_review_refusal(fits)
        if reason is None:
            try:
                return self._review_outcome(
                    invocation,
                    ledger,
                    execution,
                    reconciliation,
                    plan=plan,
                    auto=auto,
                    image_reading=image_reading,
                )
            except ValueError as error:
                # The bundle validator re-verifies the synthesis record and every
                # composed instruction; a refusal there is a refused synthesis.
                reason = "auto_reference_synthesis_invalid"
                refusal = _bundle_invalid_reasons(error)[1]
        return PreEditorOutcome(
            status=PreEditorStatus.NEEDS_REVIEW,
            reason_codes=tuple(
                dict.fromkeys(
                    (reason, *(() if refusal is None else (refusal,)), *auto.evidence.cap_reasons)
                )
            )[:_MAX_REASON_CODES],
            request_id=request_id,
            ledger_sha256=ledger.sha256,
            ledger=ledger,
            audit_plan_sha256=plan_sha256,
            auto_references=auto.evidence,
            auto_reference_payload=auto,
            prompt_preflight=preflight,
        )

    def _review_outcome(
        self,
        invocation: CorrectionGateInvocation,
        ledger: RequirementLedger,
        execution: AuditExecution,
        reconciliation: ObservationReconciliation,
        *,
        plan: AuditPlan,
        auto: AutoReferenceStageResult | None,
        region_replan: RegionReplanEvidence | None = None,
        edit_rewrite: EditRewriteBinding | None = None,
        image_reading: ImageReadingEvidence | None = None,
        planning_dispatch: PlanningDispatchEvidence | None = None,
    ) -> PreEditorOutcome:
        plan_sha256 = canonical_plan_sha256(plan)
        bundle = CorrectionReviewBundle(
            request_id=invocation.request.request_id,
            original_prompt_sha256=hashlib.sha256(
                invocation.request.original_prompt.encode("utf-8")
            ).hexdigest(),
            # The bound ledger names its own prompt ids. On the planner path they equal the
            # planning envelope's (``_ledger_matches_invocation``); a prior (generation) ledger
            # carries the generation job's ids, which the correction job's envelope never has,
            # and its prompt bytes are bound by digest (``_prior_ledger_matches_request``).
            original_prompt_id=ledger.original_prompt_id,
            enhanced_prompt_id=ledger.enhanced_prompt_id,
            enhanced_prompt_sha256=(
                None
                if invocation.request.enhanced_prompt is None
                else hashlib.sha256(invocation.request.enhanced_prompt.encode("utf-8")).hexdigest()
            ),
            source_image_id=invocation.request.source_image_id,
            source_sha256=invocation.request.source_sha256,
            policy_sha256=policy_sha256(invocation.request.policy),
            ledger_sha256=ledger.sha256,
            ledger=ledger,
            audit_plan_sha256=plan_sha256,
            audit_plan=plan,
            reconciliation=reconciliation,
            prompt_count_authority=plan._prompt_count_authority,
            qwen_live_receipt=(
                execution.qwen_live_receipt if type(self._auditor) is QwenAuditService else None
            ),
            audit_receipt=(
                execution.audit_receipt if type(self._auditor) is QwenAuditService else None
            ),
            auto_references=None if auto is None else auto.evidence,
            region_replan=region_replan,
            edit_rewrite=edit_rewrite,
            image_reading=image_reading,
            edit_reference_plan=(
                None if invocation.prior is None else invocation.prior.edit_reference_plan
            ),
            planning_dispatch=planning_dispatch,
        )
        return PreEditorOutcome(
            status=PreEditorStatus.AWAITING_REVIEW,
            reason_codes=("reviewed_replay_required",),
            request_id=invocation.request.request_id,
            ledger_sha256=ledger.sha256,
            ledger=ledger,
            audit_plan_sha256=plan_sha256,
            review_bundle=bundle,
            auto_references=None if auto is None else auto.evidence,
            auto_reference_payload=auto,
            region_replan=region_replan,
            image_reading=image_reading,
            planning_dispatch=planning_dispatch,
        )

    def _open_question_dispatch(
        self,
        invocation: CorrectionGateInvocation,
        bound_audit: AuditInvocation,
        ledger: RequirementLedger,
        execution: AuditExecution,
        reconciliation: ObservationReconciliation,
        *,
        placement_codes: tuple[str, ...],
        stop_reasons: tuple[str, ...],
        cancelled: Callable[[], bool],
    ) -> _AdmittedDispatch | str | None:
        """Decision 1048 path A: the derived EDIT plan of an open-question stop, a refusal code,
        or ``None`` when both keys are off or the stop names no open question (unchanged stop).
        With path B's key on, an open-question stop whose plan has no edit is named for it.

        Every fact is read from the state in hand; ``admit_open_questions`` decides (fail
        closed), then ``derive_open_question_plan`` must re-validate the plan. Nothing here
        calls a model or the editor.
        """

        job = invocation.dispatch_job
        if (
            job is None
            or not (job.after_open_questions or job.unplanned_with_user_scope)
            or PLAN_OPEN_QUESTIONS_REASON not in stop_reasons
        ):
            return None
        plan = execution.plan
        report = reconciliation.report
        if report is None:
            # No observation report: the violated rows are an unknown fact.
            return REFUSED_FACT_MISSING if job.after_open_questions else None
        deadline = invocation.deadline_monotonic
        facts = OpenQuestionFacts(
            enabled=job.after_open_questions,
            automatic=job.automatic,
            # The runtime runs the gate only for a job it moved to PLANNING; its settle re-reads
            # the stored state before any transition.
            planning=True,
            cancel_requested=cancelled(),
            deadline_expired=deadline is not None and time.monotonic() >= deadline,
            ledger_trusted=(
                ledger.status is LedgerStatus.COMPLETE
                and ledger.coverage_verdict is CoverageVerdict.TRUSTED
                and ledger.upgraded_from_version is None
            ),
            ledger_bound=(
                _ledger_matches_invocation(ledger, invocation)
                if invocation.prior is None
                else _prior_ledger_matches_request(ledger, invocation.request)
            ),
            audit_bound=(
                execution.reconciliation == reconciliation
                and _comparison_bound(bound_audit, execution)
            ),
            reconciliation_edit=reconciliation.outcome is ReconciliationOutcome.EDIT,
            reason_codes=stop_reasons,
            violated_ids=frozenset(
                item.requirement_id
                for item in report.observations
                if item.status is RequirementStatus.VIOLATED
            ),
            edit_requirement_ids=frozenset(report.edit_requirement_ids),
            predicate_only_ids=predicate_only_participants(ledger),
            recommendation_edit=report.recommendation is Recommendation.EDIT,
            plan_review=plan.recommendation is Recommendation.REVIEW,
            plan_edit_count=len(plan.edits),
            retrieval_request_count=len(plan.retrieval_requests),
            unverifiable_requirement=any(
                item.status is RequirementStatus.UNVERIFIABLE for item in plan.requirements
            ),
            knowledge_unresolved=any(
                item.applicability is KnowledgeApplicability.UNRESOLVED
                for item in plan.knowledge_decisions
            ),
            placement_proposal=execution.placement_proposal is not None,
            placement_review_codes=placement_codes,
        )
        if job.unplanned_with_user_scope and open_questions_need_unplanned(facts):
            # Path B may take this one stop; path A alone keeps its own refusal code for it.
            return REFUSED_PLAN_WITHOUT_EDITS
        if not job.after_open_questions:
            return None
        decision = admit_open_questions(facts)
        if not decision.admitted:
            return decision.code
        if self._auto_references is not None:
            return REFUSED_AUTO_REFERENCES
        derived = derive_open_question_plan(
            plan,
            ledger,
            context=bound_audit.validation_context(),
            reference_comparison=bool(bound_audit.comparison_references),
        )
        if derived is None:
            return REFUSED_PLAN_INVALID
        derived_plan, derived_reconciliation = derived
        try:
            evidence = PlanningDispatchEvidence(
                path=PATH_OPEN_QUESTIONS,
                reason=REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
                first_stop_reasons=OPEN_QUESTION_TRIGGER,
                config_key=KEY_AFTER_OPEN_QUESTIONS,
                config_value=True,
                request_sha256=job.request_sha256,
                source_sha256=invocation.request.source_sha256,
                policy_sha256=policy_sha256(invocation.request.policy),
                ledger_sha256=ledger.sha256,
                audit_plan_sha256=canonical_plan_sha256(plan),
                dispatch_plan_sha256=canonical_plan_sha256(derived_plan),
                open_question_count=len(plan.open_questions),
                scope=None,
                user_mask_sha256=None,
                route_id=None,
                capability_id=None,
                # Written at planning time: no editor call has been made yet.
                editor_logical_calls=0,
                transport_attempts=0,
            )
        except ValueError:
            return REFUSED_FACT_MISSING
        return _AdmittedDispatch(
            execution=replace(execution, plan=derived_plan, reconciliation=derived_reconciliation),
            reconciliation=derived_reconciliation,
            evidence=evidence,
        )

    async def _run_auto_stage_call(
        self,
        *,
        invocation: CorrectionGateInvocation,
        ledger: RequirementLedger,
        plan: AuditPlan,
        merged_plan: MergedEditPlan | None,
        receipt: QwenAuditExecutionReceipt | AuditExecutionReceiptV2 | None,
        call: Callable[
            [
                AutoReferenceStage,
                ReaderIdentity | None,
                MergedConceptInput | None,
                Callable[[], bool],
            ],
            AutoReferenceStageResult,
        ],
        require_placement: bool = False,
    ) -> AutoReferenceStageResult | PreEditorOutcome | None:
        stage = self._auto_references
        if stage is None:
            return None
        request = invocation.request
        plan_sha256 = canonical_plan_sha256(plan)
        try:
            view = None if receipt is None else audit_receipt_view(receipt)
            writer = None if view is None else ReaderIdentity(view.provider_id, view.model_id)
        except Exception as error:
            return _blocked(
                request.request_id,
                "auto_reference_stage_failed",
                _auto_reference_failure_detail("stage_run", error),
                ledger=ledger,
                audit_plan_sha256=plan_sha256,
            )
        merged_input = None
        if merged_plan is not None and self._merged is not None:
            try:
                merged_input = self._merged.concept_input(merged_plan, ledger)
            except Exception as error:
                return _blocked(
                    request.request_id,
                    "auto_reference_stage_failed",
                    _auto_reference_failure_detail("concept_input", error),
                    ledger=ledger,
                    audit_plan_sha256=plan_sha256,
                )
        cancel = threading.Event()
        task = asyncio.create_task(
            asyncio.to_thread(call, stage, writer, merged_input, cancel.is_set)
        )
        try:
            result = await asyncio.shield(task)
        except asyncio.CancelledError:
            cancel.set()
            from image_correction.model_text_reader import invalidate_model_text_job

            invalidate_model_text_job("model_text_reader_cancelled")
            with contextlib.suppress(Exception):
                await wait_non_abandonable_task(task)
            raise
        except Exception as error:
            return _blocked(
                request.request_id,
                "auto_reference_stage_failed",
                _auto_reference_failure_detail("stage_run", error),
                ledger=ledger,
                audit_plan_sha256=plan_sha256,
            )
        if (
            not isinstance(result, AutoReferenceStageResult)
            or result.evidence.ledger_sha256 != ledger.sha256
            or not isinstance(result.plan, AuditPlan)
            or (result.plan is not plan) != (result.evidence.plan_synthesis is not None)
            or (
                require_placement
                and not isinstance(result.placement_proposal, PendingPlacementEvidence)
            )
        ):
            return _blocked(
                request.request_id,
                "auto_reference_stage_failed",
                _auto_reference_failure_detail("stage_result"),
                ledger=ledger,
                audit_plan_sha256=plan_sha256,
            )
        return result

    async def _run_auto_references(
        self,
        invocation: CorrectionGateInvocation,
        ledger: RequirementLedger,
        execution: AuditExecution,
        merged_plan: MergedEditPlan | None = None,
    ) -> AutoReferenceStageResult | PreEditorOutcome | None:
        """Run the R3-A3 stage in a worker thread; None when references are off.

        Caller cancellation sets the stage's cancel flag and waits for its thread, so
        no HTTP client or Qwen lease outlives the request. Any unexpected stage
        error blocks the job (``auto_reference_stage_failed``). A merged plan hands the
        stage its concept verdicts; building them is part of the guarded work.
        """

        plan = execution.plan
        request = invocation.request
        try:
            receipt = execution_audit_receipt(execution)
        except Exception as error:
            # The audit author is a stage input; a receipt that cannot be read stops the job
            # with its closed class instead of escaping the gate unnamed.
            return _blocked(
                request.request_id,
                "auto_reference_stage_failed",
                _auto_reference_failure_detail("stage_run", error),
                ledger=ledger,
                audit_plan_sha256=canonical_plan_sha256(plan),
            )
        explicit_references = bool(
            request.explicit_reference_ids
            or invocation.audit.has_reference_images
            or invocation.curator_reference_bundle
        )
        return await self._run_auto_stage_call(
            invocation=invocation,
            ledger=ledger,
            plan=plan,
            merged_plan=merged_plan,
            receipt=receipt,
            call=lambda stage, writer, merged_input, is_cancelled: stage.run(
                request=request,
                original=invocation.planning.original_prompt,
                source=invocation.audit.source_image,
                # D17 and T6: explicit ids, audited reference images or a curator
                # reference bundle each keep the explicit-reference path.
                explicit_references=explicit_references,
                ledger=ledger,
                plan=plan,
                context=invocation.audit.validation_context(),
                cancelled=is_cancelled,
                deadline_monotonic=invocation.deadline_monotonic,
                frozen=None if invocation.prior is None else invocation.prior.frozen_bundle,
                merged=merged_input,
                model_writer=writer,
                count_review=execution.count_review,
            ),
        )

    async def _run_auto_references_for_placement(
        self,
        invocation: CorrectionGateInvocation,
        ledger: RequirementLedger,
        execution: AuditExecution,
        pending_placement: PendingPlacementEvidence,
        placement_receipt: QwenAuditExecutionReceipt | AuditExecutionReceiptV2,
        merged_plan: MergedEditPlan | None = None,
    ) -> AutoReferenceStageResult | PreEditorOutcome | None:
        """Bind automatic references to an auditor-planned Path A placement proposal."""

        plan = execution.plan
        request = invocation.request
        explicit_references = bool(
            request.explicit_reference_ids
            or invocation.audit.has_reference_images
            or invocation.curator_reference_bundle
        )
        return await self._run_auto_stage_call(
            invocation=invocation,
            ledger=ledger,
            plan=plan,
            merged_plan=merged_plan,
            receipt=placement_receipt,
            require_placement=True,
            call=lambda stage, writer, merged_input, is_cancelled: stage.run_for_placement(
                request=request,
                original=invocation.planning.original_prompt,
                source=invocation.audit.source_image,
                explicit_references=explicit_references,
                ledger=ledger,
                stopped_plan=plan,
                placement_proposal=pending_placement,
                context=invocation.audit.validation_context(),
                cancelled=is_cancelled,
                deadline_monotonic=invocation.deadline_monotonic,
                frozen=None if invocation.prior is None else invocation.prior.frozen_bundle,
                merged=merged_input,
                model_writer=writer,
                placement_answerers=execution.answerers,
                count_review=execution.count_review,
            ),
        )


class GatedReviewedCorrectionComposer:
    """Permit support assembly only for the exact audit plan in a review bundle."""

    def __init__(self, composer: ReviewedCorrectionComposer) -> None:
        if not isinstance(composer, ReviewedCorrectionComposer):
            raise TypeError("gate composer must be a ReviewedCorrectionComposer")
        self._composer = composer

    def compose(
        self,
        execution_id: str,
        *,
        bundle: CorrectionReviewBundle,
        request: SupportAssemblyRequest,
    ) -> ReviewedCorrectionBinding:
        """Validate a human-reviewed replay before SAM or route resolution is reachable."""

        if not isinstance(bundle, CorrectionReviewBundle):
            raise TypeError("gate review bundle is invalid")
        if not isinstance(request, SupportAssemblyRequest):
            raise TypeError("gate support request is invalid")
        _validate_bundle_integrity(bundle)
        _validate_reviewed_request(bundle, request)
        if bundle.auto_references is not None or bundle.edit_reference_plan is not None:
            # R3-A3: automatic references are allocated, sent and judged only by a
            # registered route attempt; this direct path would skip all three.
            raise ValueError("automatic references execute only through a route attempt")
        return self._composer.compose(execution_id, request)


def _validate_planning_identity(
    request: CorrectionRequest,
    planning: RequirementPlanningInvocation,
) -> None:
    if planning.request_id != request.request_id:
        raise ValueError("planning invocation belongs to another correction request")
    if planning.allow_cloud != request.policy.allow_cloud:
        raise ValueError("planning cloud consent does not match correction request")
    if planning.original_prompt.raw_content != request.original_prompt:
        raise ValueError("planning original prompt does not match correction request")
    if (
        planning.original_prompt.sha256
        != hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest()
    ):
        raise ValueError("planning original prompt hash does not match correction request")
    if request.enhanced_prompt is None:
        if planning.enhanced_prompt is not None:
            raise ValueError("planning enhanced prompt is unexpected")
    elif (
        planning.enhanced_prompt is None
        or planning.enhanced_prompt.raw_content != request.enhanced_prompt
        or planning.enhanced_prompt.sha256
        != hashlib.sha256(request.enhanced_prompt.encode("utf-8")).hexdigest()
    ):
        raise ValueError("planning enhanced prompt does not match correction request")
    image = planning.source_image
    if image is None:
        # Correction is image-grounded; a text-only invocation belongs to generation.
        raise ValueError("planning image is missing for correction request")
    if (
        image.image_id != request.source_image_id
        or image.sha256 != request.source_sha256
        or image.width != request.source_size.width
        or image.height != request.source_size.height
    ):
        raise ValueError("planning image does not match correction request")


def _comparison_bound(
    audit: AuditInvocation, execution: AuditExecution, *, region_replan: bool = False
) -> bool:
    """Require evidence for every comparison before a no-op or edit can be trusted."""
    samples = audit.comparison_images[1:]
    if not samples:
        return True
    receipt = execution_audit_receipt(execution)
    try:
        bind_audit_receipt(
            audit_receipt_view(receipt),
            request_id=audit.request.request_id,
            source_sha256=audit.request.source_sha256,
            original_prompt_sha256=hashlib.sha256(
                audit.request.original_prompt.encode()
            ).hexdigest(),
            plan_sha256=canonical_plan_sha256(execution.plan),
        )
        bind_user_reference_audit(
            receipt,
            source_sha256=audit.request.source_sha256,
            user_reference_sha256s=tuple(item.manifest.sha256 for item in samples),
            region_replan=region_replan,
        )
    except AuditReceiptError:
        return False
    return True


def _retag_granted(invocation: CorrectionGateInvocation, ledger: RequirementLedger) -> bool:
    retag = ledger.operation_retag
    if retag is None:
        return True
    # A repair may resolve an ambiguous declaration. It cannot create permission to
    # reinterpret a kind that the request or deployment already refused. The removal-negative
    # form only makes a tag agree with its entity's object_replace, so it needs no more than that.
    required = {(ChangeKind.OBJECT_REPLACE, ChangeScope.TARGET)}
    if retag.form == "entity_attribute":
        required.add((ChangeKind.ATTRIBUTE, ChangeScope.TARGET))
    ceiling = invocation.audit.change_kind_ceiling
    return (
        invocation.planning.edit_instruction
        and required <= invocation.request.policy.effective_change_kinds()
        and (not isinstance(ceiling, tuple) or required <= grant_pairs(ceiling))
    )


def _prior_receipt_covers_targets(
    receipt: CountReaderReceipt,
    ledger: RequirementLedger,
    targets: tuple[CountTarget, ...],
    original_sha256: str,
) -> bool:
    """Return True when every target is covered by a receipt verdict or generation abstention."""

    gen_targets = count_targets(ledger)
    for target in targets:
        covered_by_verdict = any(
            verdict.matches(
                prompt_sha256=original_sha256,
                target_ids=target.target_ids,
                basis=verdict.basis,
                value=verdict.value,
                owner=target.owner,
            )
            for verdict in receipt.verdicts
        )
        if covered_by_verdict:
            continue
        covered_by_gen_abstention = any(
            gen_target.target_ids == target.target_ids
            and gen_target.owner[0] <= target.owner[0]
            and target.owner[1] <= gen_target.owner[1]
            for gen_target in gen_targets
        )
        if not covered_by_gen_abstention:
            return False
    return True


def prior_edit_intent_matches(
    request: CorrectionRequest | CorrectionRequestV06, ledger: RequirementLedger
) -> bool:
    """The prior ledger is of the request's own kind (an edit, or a picture prompt).

    The in-process submission and the gate both apply this one rule.

    Decision 1066: a generation-API edit whose planner gave no usable plan declares that in its
    digest-bound metadata and brings the empty ledger, which names no edit job. Only a ledger
    with no requirement that is not trusted passes that way, so it always ends
    ``prior_ledger_untrusted`` before anything reads it.
    """

    if generation_planner_stop(request.request_id, request.upstream_metadata or {}) is None:
        return request.edit_job == ledger.edit_job
    return (
        request.edit_job is not None
        and ledger.edit_job is None
        and not ledger.requirements
        and (
            ledger.status is not LedgerStatus.COMPLETE
            or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
        )
    )


def _prior_ledger_matches_request(ledger: RequirementLedger, request: CorrectionRequest) -> bool:
    """The prior ledger binds the request's exact original prompt bytes (UTF-8, no
    normalization) and no enhanced prompt: correction obligations come from the original."""

    return (
        ledger.original_prompt_sha256
        == hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest()
        and ledger.enhanced_prompt_id is None
        and ledger.enhanced_prompt_sha256 is None
        and request.enhanced_prompt is None
    )


def _ledger_matches_invocation(
    ledger: RequirementLedger,
    invocation: CorrectionGateInvocation,
) -> bool:
    request = invocation.request
    original_sha256 = hashlib.sha256(request.original_prompt.encode("utf-8")).hexdigest()
    enhanced_sha256 = (
        None
        if request.enhanced_prompt is None
        else hashlib.sha256(request.enhanced_prompt.encode("utf-8")).hexdigest()
    )
    return (
        ledger.original_prompt_id == invocation.planning.original_prompt.prompt_id
        and ledger.original_prompt_sha256 == original_sha256
        and ledger.enhanced_prompt_id
        == (
            None
            if invocation.planning.enhanced_prompt is None
            else invocation.planning.enhanced_prompt.prompt_id
        )
        and ledger.enhanced_prompt_sha256 == enhanced_sha256
    )


def _validate_reviewed_request(
    bundle: CorrectionReviewBundle,
    request: SupportAssemblyRequest,
) -> None:
    replay = request.reviewed_plan
    provenance = replay.provenance
    if request.job_id != bundle.request_id:
        raise ValueError("support request belongs to another correction request")
    if request.source_image_id != bundle.source_image_id:
        raise ValueError("support request source image identity does not match review bundle")
    source_sha256 = hashlib.sha256(request.source_bytes).hexdigest()
    if source_sha256 != bundle.source_sha256 or provenance.source_sha256 != bundle.source_sha256:
        raise ValueError("support request source image hash does not match review bundle")
    if provenance.prompt_sha256 != bundle.original_prompt_sha256:
        raise ValueError("reviewed replay prompt hash does not match review bundle")
    if policy_sha256(request.policy) != bundle.policy_sha256:
        raise ValueError("support request policy does not match review bundle")
    plan_sha256 = canonical_plan_sha256(replay.plan)
    if (
        plan_sha256 != bundle.audit_plan_sha256
        or provenance.plan_sha256 != bundle.audit_plan_sha256
    ):
        raise ValueError("reviewed replay plan hash does not match audited review bundle")


def _milliseconds(seconds: float) -> int:
    """Whole milliseconds of a non-negative duration (a stage time kept as evidence)."""

    return max(0, round(seconds * 1000))


def restore_stored_count_authority(
    value: object,
    *,
    plan: AuditPlan,
    ledger: RequirementLedger,
    job_id: str,
    resolved: object,
    allow_cloud: bool,
) -> None:
    """Restore an application-issued grant from a hash-verified, job-owned store record."""

    if value is None:
        return
    grant = TypeAdapter(AuditCountAuthority).validate_python(value)
    settings = resolved.settings if isinstance(resolved, ResolvedRuntimeSettings) else None
    planner = None if settings is None else settings.requirement_planner
    claude = None if settings is None else settings.claude
    if (
        ledger.planner_payload_version != CONTEXTUAL_PLANNER_PAYLOAD_VERSION
        or planner is None
        or planner.count_verdict.route != "reader"
        or not allow_cloud
        or claude is None
        or grant.reader_model_id != claude.model_id
        or grant.job_id != job_id
        or grant.ledger_sha256 != ledger.sha256
        or grant.plan_sha256 != canonical_plan_sha256(plan)
        or any(
            re.fullmatch(r"[0-9a-f]{64}", digest) is None
            for digest in (grant.reader_request_sha256, grant.reader_reply_sha256)
        )
    ):
        raise ValueError("stored prompt count authority binding changed")
    plan._prompt_count_authority = grant


def _validate_bundle_integrity(bundle: CorrectionReviewBundle) -> None:
    """Recompute every model-derived bundle claim before an edit path is reachable."""

    if not isinstance(bundle.ledger, RequirementLedger):
        raise BundleRefusalError(
            "ledger_incomplete", "review bundle requires a validated complete requirement ledger"
        )
    if bundle.ledger.status is not LedgerStatus.COMPLETE:
        raise BundleRefusalError(
            "ledger_incomplete", "review bundle requirement ledger is incomplete"
        )
    if (
        bundle.ledger.coverage_verdict is not CoverageVerdict.TRUSTED
        or bundle.ledger.upgraded_from_version is not None
    ):
        raise BundleRefusalError(
            "coverage_untrusted", "review bundle requirement coverage is untrusted"
        )
    if bundle.ledger.sha256 != bundle.ledger_sha256:
        raise BundleRefusalError("ledger_hash", "review bundle ledger hash does not match")
    plan = bundle.edit_reference_plan
    if plan is not None and (
        plan.source_sha256 != bundle.source_sha256
        or plan.ledger_sha256 != bundle.ledger_sha256
        or (
            bundle.auto_references is not None
            and bundle.auto_references.bundle_sha256 is not None
            and bundle.auto_references.bundle_sha256 != plan.bundle_sha256
        )
    ):
        raise BundleRefusalError(
            "edit_reference_plan", "review bundle edit reference plan does not match"
        )
    if (
        bundle.ledger.original_prompt_id != bundle.original_prompt_id
        or bundle.ledger.original_prompt_sha256 != bundle.original_prompt_sha256
        or bundle.ledger.enhanced_prompt_id != bundle.enhanced_prompt_id
        or bundle.ledger.enhanced_prompt_sha256 != bundle.enhanced_prompt_sha256
    ):
        raise BundleRefusalError(
            "prompt_provenance", "review bundle ledger prompt provenance does not match"
        )
    if not isinstance(bundle.audit_plan, AuditPlan):
        raise BundleRefusalError("audit_plan", "review bundle requires a validated audit plan")
    if canonical_plan_sha256(bundle.audit_plan) != bundle.audit_plan_sha256:
        raise BundleRefusalError("audit_plan", "review bundle audit plan hash does not match")
    grant = bundle.prompt_count_authority
    if grant != bundle.audit_plan._prompt_count_authority or (
        grant is not None and grant.job_id != bundle.request_id
    ):
        raise BundleRefusalError(
            "count_authority", "review bundle prompt count authority is not verified"
        )
    if not isinstance(bundle.reconciliation, ObservationReconciliation):
        raise BundleRefusalError(
            "reconciliation", "review bundle requires a deterministic reconciliation"
        )
    # The receipt below must also bind every user sample and the canonical plan.
    recomputed = reconcile_audit_plan(
        bundle.ledger,
        bundle.audit_plan,
        reference_comparison=plan is not None
        and any(not item.automatic for item in plan.references),
    )
    if bundle.reconciliation != recomputed:
        raise BundleRefusalError(
            "reconciliation", "review bundle reconciliation does not match ledger and audit plan"
        )
    if recomputed.outcome is not ReconciliationOutcome.EDIT or not recomputed.edit_authorized:
        raise BundleRefusalError(
            "reconciliation", "review bundle is only valid for an authorized edit reconciliation"
        )
    # The Qwen receipt binds the audited plan. Without automatic evidence that is the
    # frozen plan; with it, the plan its synthesis record reverses to (T1).
    audited_plan_sha256 = bundle.audit_plan_sha256
    dispatch = bundle.planning_dispatch
    if dispatch is not None:
        # Decision 1048 path A: the bundle plan is the derived EDIT plan; the receipt binds the
        # model's REVIEW plan, whose digest the record names. Everything the record restates is
        # bound to the bundle here; the derivation itself (only ``recommendation`` and
        # ``open_questions`` changed) is proved in process by the gate, because the
        # open-question text is never stored and the model plan cannot be rebuilt from storage.
        model_plan_sha256 = dispatch.audit_plan_sha256
        if (
            model_plan_sha256 is None
            or dispatch.path != PATH_OPEN_QUESTIONS
            or dispatch.ledger_sha256 != bundle.ledger_sha256
            or dispatch.source_sha256 != bundle.source_sha256
            or dispatch.policy_sha256 != bundle.policy_sha256
            or dispatch.dispatch_plan_sha256 != bundle.audit_plan_sha256
            or model_plan_sha256 == bundle.audit_plan_sha256
            or bundle.audit_plan.recommendation is not Recommendation.EDIT
            or bundle.audit_plan.open_questions
            or grant is not None
            or bundle.auto_references is not None
            or bundle.region_replan is not None
            or bundle.placement_receipt is not None
        ):
            raise BundleRefusalError(
                "planning_dispatch", "review bundle planning dispatch does not match the bundle"
            )
        audited_plan_sha256 = model_plan_sha256
    if bundle.auto_references is not None:
        audited_plan_sha256 = _validate_auto_reference_binding(
            bundle.auto_references, bundle.ledger, bundle.audit_plan
        )
    # B4b: the record must end at the plan the bundle carries, and no automatic reference
    # synthesis may sit beside a re-plan (the loop does not run with that stage).
    if bundle.region_replan is not None and (
        bundle.auto_references is not None
        or bundle.region_replan.final_plan_sha256() != bundle.audit_plan_sha256
    ):
        raise BundleRefusalError(
            "region_replan", "review bundle region re-plan evidence does not match the plan"
        )
    # B7b: a plan reaches a bundle only after reader 2 let the image numbers stand, and the numbers
    # it confirmed are the ledger's own checked ones.
    reading = bundle.image_reading
    if reading is not None and (
        reading.review is not None
        or (reading.calls > 0 and reading.stated != ledger_stated_numbers(bundle.ledger))
    ):
        raise BundleRefusalError(
            "image_reading", "review bundle image reading does not match the ledger"
        )
    # M3b: the rewrite restates this bundle's ledger and original prompt; a binding minted for
    # another ledger or prompt is refused (its text, digest and permissions are re-validated by
    # the binding model itself).
    rewrite = bundle.edit_rewrite
    if rewrite is not None and (
        rewrite.ledger_sha256 != bundle.ledger_sha256
        or rewrite.original_prompt_sha256 != bundle.original_prompt_sha256
        or bundle.auto_references is not None
    ):
        raise BundleRefusalError(
            "edit_rewrite", "review bundle edit rewrite does not match the bundle"
        )
    # M3c: an admission by the model check must have paired every requirement of this bundle's
    # trusted ledger exactly once, under the kind it has there (the replies are digests only).
    check = None if rewrite is None else rewrite.model_check
    if check is not None:
        from image_correction.merged_vlm_equivalence import EQUIVALENCE_TEMPLATE_ID

        rows = {item.id: item for item in bundle.ledger.requirements}
        partners = {pair.original_id: pair.candidate_id for pair in check.pairs}
        if len(check.pairs) != len(rows) or any(
            (row := rows.get(pair.original_id)) is None
            or row.kind is not pair.kind
            or (
                row.kind is RequirementKind.NEGATIVE
                and check.equivalence.prompt_revision != EQUIVALENCE_TEMPLATE_ID
            )
            or partners.get(row.negative_target or "", row.negative_target)
            != pair.candidate_negative_target
            for pair in check.pairs
        ):
            raise BundleRefusalError(
                "rewrite_model_check",
                "review bundle edit rewrite model check does not match the ledger",
            )
    if bundle.qwen_live_receipt is not None and bundle.audit_receipt is not None:
        raise BundleRefusalError("audit_receipt", "review bundle carries two audit receipts")
    receipt = bundle.qwen_live_receipt if bundle.audit_receipt is None else bundle.audit_receipt
    if plan is not None:
        try:
            bind_user_reference_audit(
                receipt,
                source_sha256=bundle.source_sha256,
                user_reference_sha256s=tuple(
                    item.original_sha256 for item in plan.references if not item.automatic
                ),
                region_replan=(
                    bundle.region_replan is not None
                    and bundle.region_replan.attempts[-1].outcome == "in_region"
                ),
            )
        except AuditReceiptError as error:
            raise BundleRefusalError(
                "audit_receipt", "comparison evidence differs from the edit reference plan"
            ) from error
    if receipt is not None and bundle.placement_receipt is not None:
        raise BundleRefusalError("audit_receipt", "review bundle carries two audit receipts")
    author_receipt = receipt if receipt is not None else bundle.placement_receipt
    proof = None if bundle.auto_references is None else bundle.auto_references.model_text_reading
    if proof is not None:
        if not proof.roster or proof.roster[0] != bundle.source_sha256:
            raise BundleRefusalError(
                "model_text_reading",
                "model-text reading source roster differs from the review bundle",
            )
        if author_receipt is not None:
            author = audit_receipt_view(author_receipt)
            if any(
                (item.provider_id, item.model_id) != (author.provider_id, author.model_id)
                for item in proof.writers
            ):
                raise BundleRefusalError(
                    "model_text_reading",
                    "model-text reading writer differs from the actual audit author",
                )
    if bundle.placement_receipt is not None:
        try:
            bind_placement_receipt(
                audit_receipt_view(bundle.placement_receipt),
                request_id=bundle.request_id,
                source_sha256=bundle.source_sha256,
                original_prompt_sha256=bundle.original_prompt_sha256,
                plan_sha256=None,
            )
        except AuditReceiptError as error:
            raise BundleRefusalError(
                "audit_receipt", "audit receipt does not match the frozen review bundle"
            ) from error
    if receipt is not None:
        try:
            bind_audit_receipt(
                audit_receipt_view(receipt),
                request_id=bundle.request_id,
                source_sha256=bundle.source_sha256,
                original_prompt_sha256=bundle.original_prompt_sha256,
                plan_sha256=audited_plan_sha256,
            )
        except AuditReceiptError as error:
            raise BundleRefusalError(
                "audit_receipt", "audit receipt does not match the frozen review bundle"
            ) from error


def unchanged_placement_reference_sha256(
    receipt: QwenAuditExecutionReceipt | AuditExecutionReceiptV2,
    proposal: PendingPlacementEvidence,
    references: AutoReferenceEvidence,
) -> str | None:
    """Bind a stage's source-only placement evidence to the original job audit."""

    if (
        proposal.anchor_observation_evidence is None
        or references.placement_response_sha256s
        or references.plan_synthesis is not None
        or references.model_text_reading is not None
        or any(keyword.decision == "reference_edit" for keyword in references.keywords)
    ):
        return None
    return canonical_sha256(
        (
            receipt.model_dump(mode="json"),
            proposal.model_dump(mode="json"),
            references.model_dump(mode="json"),
        )
    )


def bind_placement_receipt(
    receipt: AuditReceiptView,
    *,
    request_id: str,
    source_sha256: str,
    original_prompt_sha256: str,
    plan_sha256: str | None,
) -> None:
    """Bind a Path A (full audit) or Path B (auto-reference placement-only) receipt to the job."""
    if (
        receipt.stages
        and receipt.protocol == "observation_first_v1"
        and all(stage == STAGE_PLACEMENT for stage in receipt.stages)
        and receipt.artifacts
        and all(path.startswith("auto-reference-reply/") for path, _ in receipt.artifacts)
    ):
        if (
            receipt.request_id != request_id
            or receipt.source_sha256 != source_sha256
            or receipt.original_prompt_sha256 != original_prompt_sha256
            or (plan_sha256 is not None and receipt.plan_sha256 != plan_sha256)
            or len(receipt.answering_models) != len(receipt.stages)
            or any(model != receipt.model_id for model in receipt.answering_models)
        ):
            raise AuditReceiptError("placement receipt does not match the job binding")
        require_picture_evidence(receipt)
        return
    bind_audit_receipt(
        receipt,
        request_id=request_id,
        source_sha256=source_sha256,
        original_prompt_sha256=original_prompt_sha256,
        plan_sha256=plan_sha256,
    )


def _validate_auto_reference_binding(
    evidence: AutoReferenceEvidence, ledger: RequirementLedger, plan: AuditPlan
) -> str:
    """Bind automatic evidence to the ledger and the frozen plan; return the audited digest.

    Every keyword names an ENTITY requirement; every reference-carrying edit, composed
    instruction and synthesized item is re-verified (``verify_auto_plan``).
    """

    if evidence.ledger_sha256 != ledger.sha256:
        raise BundleRefusalError(
            "auto_ledger", "automatic reference evidence belongs to another ledger"
        )
    if (
        evidence.model_text_reading is not None
        and evidence.model_text_reading.receipt.request_sha256 != ledger.original_prompt_sha256
    ):
        raise BundleRefusalError(
            "model_text_reading", "model-text reading belongs to another original request"
        )
    entities = {item.id for item in ledger.requirements if item.kind is RequirementKind.ENTITY}
    # A sub-span keyword stands for its ledger requirement (C11 round 2).
    recorded = {item.ledger_id for item in evidence.keywords}
    recorded |= {item.requirement_id for item in evidence.excluded}
    if not recorded <= entities:
        raise BundleRefusalError(
            "auto_keywords", "automatic reference keywords must name ENTITY requirements"
        )
    try:
        return verify_auto_plan(evidence, plan)
    except (KeyError, TypeError, ValueError) as error:
        raise BundleRefusalError(
            "auto_edit_binding", "automatic reference edit binding is invalid"
        ) from error


class _MergedTrace:
    """Per-run scratch of the gate: the merged edit rewrite evidence, set once planning is done."""

    __slots__ = ("first_stop_stage", "image_reading", "result", "seconds")

    def __init__(self) -> None:
        self.result: MergedEditRewrite | None = None
        self.seconds: float | None = None
        self.image_reading: ImageReadingEvidence | None = None
        # Where a stop happened: before the audit call, else at or after it (decision 1048).
        self.first_stop_stage: FirstStopStage = STAGE_PLANNER


@dataclass(frozen=True, slots=True)
class _AdmittedDispatch:
    """A path A admission: the audit execution carrying the derived plan, and its record."""

    execution: AuditExecution
    reconciliation: ObservationReconciliation
    evidence: PlanningDispatchEvidence


def _with_first_stop(outcome: PreEditorOutcome, stage: FirstStopStage) -> PreEditorOutcome:
    """Record why a stopped outcome stopped (decision 1048, trace option 2); others are unchanged.

    The codes are the outcome's own closed reason codes (no model or user text, no open-question
    text); the record is evidence only and never changes the outcome a job settles with. A
    placement proposal is a handoff to the placement acceptor, not a stop, so it is not stamped.
    """

    if (
        outcome.status is not PreEditorStatus.NEEDS_REVIEW
        or outcome.placement_proposal is not None
        or outcome.first_stop is not None
    ):
        return outcome
    return outcome.model_copy(
        update={"first_stop": PlanningFirstStop(stage=stage, reasons=outcome.reason_codes)}
    )


def _carries_references(invocation: CorrectionGateInvocation, plan: AuditPlan) -> bool:
    """Whether the job sends any reference: the predicate of the route's rewrite seam.

    Explicit ids, audited reference images, a curator bundle and reference-carrying edits of the
    final plan; automatic references are handled by their own withdrawal.
    """

    return bool(
        invocation.request.explicit_reference_ids
        or invocation.audit.has_reference_images
        or invocation.curator_reference_bundle
        or any(edit.reference_ids for edit in plan.edits)
    )


def _auto_reference_failure_detail(site: str, error: BaseException | None = None) -> str:
    """The closed detail of a failed reference stage: ``<prefix>:<site>:<class>``.

    ``site`` is one of ``AUTO_REFERENCE_FAILURE_SITES`` and the class comes from the fixed
    vocabulary ``AUTO_REFERENCE_FAILURE_CLASSES``. Only an exception's type and, for the two
    knowledge clients, their grammar-bound code are read, never its message, so no URL,
    credential or input text can reach the evidence. An unknown type maps to ``other``.
    """

    if site not in AUTO_REFERENCE_FAILURE_SITES:
        raise ValueError("unknown reference stage failure site")
    if error is None:
        failure_class = "inconsistent_result"
    elif isinstance(error, AutoReferenceClientError | ConceptRetrievalClientError):
        failure_class = _client_failure_class(error.code, error.status)
    else:
        failure_class = closed_error_class(error)
    return f"{AUTO_REFERENCE_FAILURE_PREFIX}:{site}:{failure_class}"


# Protocol-bound: the reason code of a review bundle its own validators refuse. The check that
# refused it is named by the ``code`` of ``BundleRefusalError``, a snake_case label authored at each
# raise site in ``_validate_bundle_integrity`` and ``_validate_auto_reference_binding`` (never a
# message or a value); ``other`` is a refusal raised outside those checks (for example the
# outcome's own shape check).
REVIEW_BUNDLE_INVALID = "review_bundle_invalid"
_BUNDLE_REFUSAL_CODE = re.compile(r"^[a-z][a-z_]{0,31}$")


class BundleRefusalError(ValueError):
    """A bundle integrity refusal that names its check by a code-authored label."""

    def __init__(self, code: str, message: str) -> None:
        if not _BUNDLE_REFUSAL_CODE.fullmatch(code):
            raise ValueError("a bundle refusal code is a short snake_case label")
        super().__init__(message)
        self.code = code


def bundle_refusal_code(error: ValueError) -> str:
    """The closed code of the check that refused a bundle (``other`` when none is named)."""

    if isinstance(error, BundleRefusalError):
        return error.code
    errors = getattr(error, "errors", None)
    if callable(errors):
        try:
            details = errors(include_url=False, include_context=True, include_input=False)
        except (TypeError, ValueError):
            return "other"
        for item in details:
            original = (item.get("ctx") or {}).get("error")
            if isinstance(original, BundleRefusalError):
                return original.code
    return "other"


def _bundle_invalid_reasons(error: ValueError) -> tuple[str, str]:
    """The reason codes of a refused bundle: the main code and the named check."""

    return (REVIEW_BUNDLE_INVALID, f"{REVIEW_BUNDLE_INVALID}:{bundle_refusal_code(error)}")


def _client_failure_class(code: str, status: int | None = None) -> str:
    """Map a knowledge client's failure to the status or transport class it names.

    The carried HTTP ``status`` decides for a service answer, whatever specific code the
    service sent; a ``knowledge_http_<status>`` code is the fallback when no status rides.
    """

    if code == "service_identity_forbidden":
        return "http_403"
    match = _HTTP_STATUS_CODE.fullmatch(code)
    if status is None and match is not None:
        status = int(match.group(1))
    if status is not None and status >= 400:
        if status in (401, 403):
            return f"http_{status}"
        return "http_4xx" if status < 500 else "http_5xx"
    if code in _TIMEOUT_CLIENT_CODES:
        return "timeout"
    return "client_error"


def _merged_unavailable_detail(error: Exception) -> str:
    """The closed detail of a merged step that raised (never the exception text)."""

    if isinstance(error, PlannerBusyError):
        code = "busy"
    elif isinstance(error, ValueError):
        code = "request_refused"
    else:
        code = "execution_failed"
    return f"{MERGED_VLM_UNAVAILABLE}:{code}"


def _unplanned_attested_violations(
    facts: tuple[AttestedViolation, ...], plan: AuditPlan
) -> tuple[str, ...]:
    """Ids of attested-violated rows that ``plan`` does not carry as VIOLATED (structure only)."""

    statuses = {item.id: item.status for item in plan.requirements}
    return tuple(
        item.requirement_id
        for item in facts
        if statuses.get(item.requirement_id) is not RequirementStatus.VIOLATED
    )


def _preflight_error_evidence(error: Exception) -> PromptPreflightEvidence:
    """A compile or tokenizer error that escaped the check: its class only, never its text."""

    return PromptPreflightEvidence(
        outcome="compile_failed", error_class=provider_failure_detail(error).partition(":")[0]
    )


def _pre_review_refusal(
    fits: bool | str | PromptPreflightEvidence,
) -> tuple[str, PromptPreflightEvidence | None]:
    """The reason code and measurement of a refused pre-review check (``fits`` is not True)."""

    if isinstance(fits, PromptPreflightEvidence):
        return fits.reason_code, fits
    # A plain refusal keeps the generic budget code; a string is the check's own fixed code.
    return (fits if type(fits) is str else PROMPT_BUDGET_UNSUPPORTED), None


def _blocked(
    request_id: str,
    *reason_codes: str,
    ledger: RequirementLedger | None = None,
    audit_plan_sha256: str | None = None,
    region_replan: RegionReplanEvidence | None = None,
    planner_error_class: str | None = None,
    prompt_preflight: PromptPreflightEvidence | None = None,
) -> PreEditorOutcome:
    unique = tuple(dict.fromkeys(reason_codes)) or ("pre_editor_blocked",)
    return PreEditorOutcome(
        status=PreEditorStatus.NEEDS_REVIEW,
        reason_codes=unique,
        request_id=request_id,
        ledger_sha256=None if ledger is None else ledger.sha256,
        ledger=ledger,
        planner_error_class=planner_error_class,
        audit_plan_sha256=audit_plan_sha256,
        region_replan=region_replan,
        prompt_preflight=prompt_preflight,
    )
