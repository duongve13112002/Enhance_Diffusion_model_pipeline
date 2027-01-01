"""Application-owned Qwen audit orchestration and private response artifacts."""

from __future__ import annotations

import hashlib
import math
import os
import re
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext, suppress
from contextvars import ContextVar
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path, PurePosixPath
from threading import Lock
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, cast
from uuid import uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictStr,
    ValidationError,
    field_validator,
    model_validator,
)

from image_correction.add_counts import (
    EDIT_COUNT_VERDICT_REQUIRED,
    AuditCountAuthority,
    CountForm,
    PromptCountVerdict,
)
from image_correction.audit_plan import (
    AuditPlan,
    AuditPlanValidationContext,
    EditOperationKind,
    Recommendation,
    RequirementKind,
)
from image_correction.audit_receipt import (
    AUDIT_EVIDENCE_SOURCES,
    AUDIT_UNSUPPORTED,
    STAGE_COUNT_SELECTION,
    STAGE_EDIT_PROPOSALS,
    STAGE_FULL_AUDIT,
    STAGE_OBSERVATIONS,
    STAGE_PLACEMENT,
    AuditAnchorObservationCall,
    AuditAnchorPlacementCall,
    AuditCallRecord,
    AuditExecutionReceiptV2,
    AuditImageCall,
    AuditImageTransfer,
    AuditReceiptError,
    CloudAuditEvidenceSource,
    CloudAuditProvider,
    LiveGeneratedSource,
    audit_artifact_name,
    audit_picture_record,
    audit_picture_record_name,
    audit_receipt_view,
    bind_image_transfers,
    longest_audit_artifact_name,
    stage_sequence_valid,
)
from image_correction.audit_reply_failure import (
    AuditReplyCapture,
    FailedAuditReply,
    classify_audit_reply_error,
)
from image_correction.change_kinds import (
    ChangeKindGate,
    ChangeKindGrant,
    ChangeScope,
    grants_from_pairs,
)
from image_correction.contracts import (
    EXTRA_VLM_CALLS_UNRESOLVED,
    CorrectionPolicy,
    CorrectionRequest,
    ExtraVlmCallsUnresolvedError,
    RegistryId,
    Sha256Digest,
)
from image_correction.count_reader import StagedCountReview
from image_correction.count_removal import (
    CountRemovalLimits,
    CountRemovalTask,
    CountSelectionOutcome,
    parse_selection,
    render_selection_prompt,
)
from image_correction.evaluation_replay import canonical_plan_sha256
from image_correction.immutables import deep_freeze
from image_correction.named_edit_verification import bind_edit_audit_slot, current_edit_audit_slot
from image_correction.observation_audit import (
    REFERENCE_AMBIGUOUS_REASON,
    AnchorObservation,
    AttestedRemovalRoute,
    AttestedViolation,
    AuditAddedQuantity,
    AuditComparisonReference,
    CountRepairFact,
    EditProposal,
    ObservationAuditError,
    ObservationVerdict,
    PlacementCall,
    PlacementCode,
    PlacementDecision,
    PlacementLimits,
    PlacementOutcome,
    PlacementProposalEvidence,
    PlacementReply,
    PlacementSession,
    apply_attested_violations,
    apply_count_repair,
    assemble_audit_plan,
    attested_removal_ids,
    attested_removal_scopes,
    capture_anchor_observation_evidence,
    check_attested_violations,
    observation_anchor_ids,
    openai_added_quantities,
    parse_edit_proposals,
    parse_observations,
    placement_groups,
    placement_prompt_revision,
    placement_proposal_groups,
    render_edit_prompt,
    render_observation_prompt,
    render_placement_call,
    verify_anchor_observation_evidence,
    violated_indices,
)
from image_correction.orchestration import (
    ArtifactKind,
    ArtifactRecord,
    ArtifactRegistrationError,
    ArtifactRegistry,
)
from image_correction.paths import ProjectPaths
from image_correction.planner_attribution import record_edit_provider_failure
from image_correction.qwen_client import (
    LocalImageAttachment,
    ManagedClientContextBuilder,
    ManagedQwenClientPool,
    OwnedRawResponse,
    QwenClient,
    QwenClientError,
)
from image_correction.region_replan import RegionHint
from image_correction.requirement_ledger import (
    CoverageVerdict,
    LedgerStatus,
    RequirementLedger,
    replacement_sources,
)
from image_correction.requirement_reconciliation import (
    ObservationReconciliation,
    reconcile_audit_plan,
)
from image_correction.safe_artifact_io import publish_no_clobber
from image_correction.user_supplied_references import (
    USER_REFERENCE_MODE_KEY,
    USER_REFERENCE_MODE_OPTIONAL,
    USER_REFERENCES_CLOUD_NOT_ALLOWED,
    declared_user_references,
    user_reference_cloud_allowed,
    user_reference_id,
)
from image_correction.vlm_backends import VlmBackendDefinition, backend_image_refusal, bound_backend
from image_correction.vlm_prompts import RenderedVlmPrompt, VlmPromptRenderer
from image_correction.vlm_provider_ids import PROVIDER_CLAUDE, PROVIDER_LOCAL, PROVIDER_OPENAI

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.qwen_service import QwenSupervisorPool


class AuditExecutionError(RuntimeError):
    """Redacted audit failure with any safely retained raw-response artifacts."""

    def __init__(
        self,
        code: str,
        artifacts: Sequence[ArtifactRecord] = (),
        *,
        detail: str | None = None,
    ) -> None:
        super().__init__("The audit did not produce a validated plan.")
        self.code = code
        self.artifacts = tuple(artifacts)
        # Decision 555: the closed ``category:code`` line of a reply the contract refused.
        self.detail = detail


class QwenAuditExecutionReceipt(BaseModel):
    """A validated Qwen response artifact bound to one completed audit plan."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    schema_version: Literal["qwen-audit-execution-v1"] = "qwen-audit-execution-v1"
    request_id: RegistryId
    source_sha256: Sha256Digest
    original_prompt_sha256: Sha256Digest
    plan_sha256: Sha256Digest
    model_id: StrictStr = Field(min_length=1, max_length=256)
    response_stage: Literal["audit_plan", "schema_repair"]
    response_sha256: Sha256Digest
    response_artifact_relative_path: str = Field(min_length=1, max_length=2_048)
    image_calls: tuple[AuditImageCall, ...] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    anchor_observation: AuditAnchorObservationCall | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("model_id")
    @classmethod
    def validate_model_id(cls, value: str) -> str:
        if any(character in value for character in "\r\n\x00"):
            raise ValueError("Qwen response model identity contains a control character")
        return value

    @model_validator(mode="after")
    def validate_image_calls(self) -> QwenAuditExecutionReceipt:
        calls = self.image_calls
        if calls is not None and (
            not calls
            or calls[-1].response_sha256 != self.response_sha256
            or calls[-1].response_artifact_relative_path != self.response_artifact_relative_path
            or len({item.response_artifact_relative_path for item in calls}) != len(calls)
            or any(
                PurePosixPath(item.response_artifact_relative_path).name
                != audit_artifact_name(
                    "schema_repair" if item.stage == "schema_repair" else "audit_plan",
                    index,
                    item.response_sha256,
                )
                for index, item in enumerate(calls, start=1)
            )
        ):
            raise ValueError("local audit image-call attribution does not bind the reply")
        anchor = self.anchor_observation
        if anchor is not None and (
            anchor.response_artifact_relative_path == self.response_artifact_relative_path
            or PurePosixPath(anchor.response_artifact_relative_path).name
            != audit_artifact_name("audit_plan", 1, anchor.response_sha256)
            or anchor.placement_calls[-1].response_sha256 != self.response_sha256
            or anchor.placement_calls[-1].response_artifact_relative_path
            != self.response_artifact_relative_path
            or any(
                PurePosixPath(item.response_artifact_relative_path).name
                not in {
                    audit_artifact_name(stage, item.response_call_index, item.response_sha256)
                    for stage in ("audit_plan", "schema_repair")
                }
                for item in anchor.placement_calls
            )
            or (
                calls is not None
                and (
                    calls[0].stage != STAGE_OBSERVATIONS
                    or calls[0].response_sha256 != anchor.response_sha256
                    or calls[0].response_artifact_relative_path
                    != anchor.response_artifact_relative_path
                )
            )
        ):
            raise ValueError("anchor observation does not bind the first audit call")
        return self


class UngatedChangeKinds(Enum):
    """The one named value that builds an invocation without the R-259 deployment ceiling."""

    HARNESS_WITHOUT_DEPLOYMENT = "harness_without_deployment"


# For a harness that runs no deployment profile (the Sprint 4 evaluation cases). Production
# builders never pass it: they pass the profile's ``policy.change_kind_ceiling``.
UNGATED_CHANGE_KINDS = UngatedChangeKinds.HARNESS_WITHOUT_DEPLOYMENT


@dataclass(frozen=True, slots=True)
class AuditInvocation:
    """Trusted application inputs for one audit without filesystem locations in prompts."""

    request: CorrectionRequest
    source_image: LocalImageAttachment
    # R-259: the deployment ceiling, required so no caller gets the gate switched off by omission.
    # The production builders pass the profile's ``policy.change_kind_ceiling``; a harness that
    # never runs a deployment passes ``UNGATED_CHANGE_KINDS`` explicitly.
    change_kind_ceiling: tuple[ChangeKindGrant, ...] | UngatedChangeKinds
    reference_images: tuple[LocalImageAttachment, ...] = ()
    # User samples are job-scoped originals, not explicit knowledge/reference bindings.
    user_reference_images: tuple[LocalImageAttachment, ...] = ()
    user_reference_subjects: Mapping[str, str] = MappingProxyType({})
    knowledge_candidates: tuple[Mapping[str, Any], ...] = ()
    knowledge_candidate_ids: frozenset[str] = frozenset()
    user_selection_sources: Mapping[str, str] = MappingProxyType({})
    approved_standard_sources: Mapping[str, str] = MappingProxyType({})
    system_default_sources: Mapping[str, str] = MappingProxyType({})
    reference_requirement_allowlist: Mapping[str, frozenset[str]] = MappingProxyType({})
    trusted_requirement_ledger: RequirementLedger | None = None
    read_prompt_counts: (
        Callable[[tuple[int, ...], Mapping[int, EditProposal], bool], StagedCountReview | None]
        | None
    ) = None
    # Decision 930: verified wrong counts a generation job hands to its count repair (none for
    # every other audit).
    count_repair: tuple[CountRepairFact, ...] = ()
    # Corfix: the rows a listed, trusted generation verifier attested violated (empty for every
    # other audit); the audit never settles them as satisfied.
    attested_violations: tuple[AttestedViolation, ...] = ()
    # Corfix (decision 943): the profile's removal route of an attested ordinary negative:
    # ``sam_mask`` plans a masked object removal, ``prompt_only`` one mask-free whole-image
    # removal edit. None (no route) plans none and the gate then refuses the attested row as
    # unplanned.
    attested_removal: AttestedRemovalRoute | None = None
    # The generation service's proof that it generated SOURCE (None for every other source).
    generated_source: LiveGeneratedSource | None = None

    def __post_init__(self) -> None:
        origin = self.generated_source
        if origin is not None and (
            type(origin) is not LiveGeneratedSource
            or not origin.proof.binds(
                job_id=self.request.request_id, source_sha256=self.request.source_sha256
            )
        ):
            raise ValueError("generated source proof belongs to another job or picture")
        ceiling = self.change_kind_ceiling
        if not isinstance(ceiling, UngatedChangeKinds) and (
            not isinstance(ceiling, tuple)
            or not all(isinstance(item, ChangeKindGrant) for item in ceiling)
        ):
            raise TypeError(
                "change_kind_ceiling must be a tuple of ChangeKindGrant or UNGATED_CHANGE_KINDS"
            )
        if self.source_image.manifest.label != "SOURCE":
            raise ValueError("audit source image must use the SOURCE label")
        generated = self.request.generated_image
        source = self.source_image.manifest
        if (
            source.image_id != generated.source_image_id
            or source.sha256 != generated.source_sha256
            or source.width != generated.source_size.width
            or source.height != generated.source_size.height
        ):
            raise ValueError("audit source image does not match the correction request")
        reference_ids = [item.manifest.image_id for item in self.reference_images]
        if len(reference_ids) != len(set(reference_ids)):
            raise ValueError("audit reference image identifiers must be unique")
        if any(
            item.manifest.label != f"REFERENCE:{item.manifest.image_id}"
            for item in self.reference_images
        ):
            raise ValueError("audit reference image labels must bind their registry IDs")
        if not set(reference_ids).issubset(self.request.explicit_reference_ids):
            raise ValueError("audit contains an image outside the explicit reference allowlist")
        if set(self.reference_requirement_allowlist) != set(reference_ids):
            raise ValueError("every audit reference requires an explicit requirement scope")
        declared = declared_user_references(self.request.upstream_metadata)
        expected = tuple(
            (digest, user_reference_id(digest), subject) for digest, subject in declared
        )
        mode = self.request.upstream_metadata.get(USER_REFERENCE_MODE_KEY)
        if mode is not None and (mode != USER_REFERENCE_MODE_OPTIONAL or not expected):
            raise ValueError("audit user reference mode differs from the request")
        if (
            type(self.user_reference_images) is not tuple
            or not all(type(item) is LocalImageAttachment for item in self.user_reference_images)
            or not isinstance(self.user_reference_subjects, Mapping)
            or len(expected) != len(self.user_reference_images)
            or {reference_id: subject for _, reference_id, subject in expected}
            != dict(self.user_reference_subjects)
        ):
            raise ValueError("audit user reference roster differs from the request")
        for item, (digest, reference_id, _) in zip(
            self.user_reference_images, expected, strict=True
        ):
            manifest = item.manifest
            if (
                manifest.sha256 != digest
                or manifest.image_id != f"{reference_id}-image"
                or manifest.label != f"REFERENCE:{reference_id}"
                or manifest.crop_mapping is not None
            ):
                raise ValueError("audit user reference identity or order differs from the request")
        images = tuple(item.manifest for item in self.images)
        if len({item.image_id for item in images}) != len(images) or len(
            {item.label for item in images}
        ) != len(images):
            raise ValueError("audit source and reference identities must be unique")
        candidate_ids = {
            item.get("record_id") for item in self.knowledge_candidates if isinstance(item, Mapping)
        }
        if candidate_ids != set(self.knowledge_candidate_ids):
            raise ValueError("knowledge candidate records do not match their trusted ID set")
        if self.trusted_requirement_ledger is not None:
            ledger = self.trusted_requirement_ledger
            if (
                ledger.status is not LedgerStatus.COMPLETE
                or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
                or ledger.upgraded_from_version is not None
            ):
                raise ValueError("Qwen observation requires a complete trusted requirement ledger")
            if (
                ledger.original_prompt_sha256
                != hashlib.sha256(self.request.original_prompt.encode("utf-8")).hexdigest()
            ):
                raise ValueError("trusted requirement ledger belongs to another original prompt")
            requirement_ids = {item.id for item in ledger.requirements}
            if any(
                not set(allowed).issubset(requirement_ids)
                for allowed in self.reference_requirement_allowlist.values()
            ):
                raise ValueError("reference scope names a requirement outside the trusted ledger")
            try:
                check_attested_violations(ledger, self.attested_violations)
            except ObservationAuditError:
                raise ValueError("attested violations do not match the trusted ledger") from None
        elif self.attested_violations:
            raise ValueError("attested violations need the trusted requirement ledger")
        object.__setattr__(self, "knowledge_candidates", deep_freeze(self.knowledge_candidates))
        for field_name in (
            "user_selection_sources",
            "approved_standard_sources",
            "system_default_sources",
            "reference_requirement_allowlist",
            "user_reference_subjects",
        ):
            object.__setattr__(self, field_name, deep_freeze(getattr(self, field_name)))

    @property
    def images(self) -> tuple[LocalImageAttachment, ...]:
        return (self.source_image, *self.user_reference_images, *self.reference_images)

    @property
    def has_reference_images(self) -> bool:
        return bool(self.user_reference_images or self.reference_images)

    @property
    def comparison_images(self) -> tuple[LocalImageAttachment, ...]:
        # Optional generation-flow samples already conditioned the generator and were not
        # admitted for this new visual comparison. Keep them in the job roster only.
        user = (
            ()
            if self.request.upstream_metadata.get(USER_REFERENCE_MODE_KEY)
            == USER_REFERENCE_MODE_OPTIONAL
            else self.user_reference_images
        )
        return (self.source_image, *user)

    @property
    def comparison_references(self) -> tuple[AuditComparisonReference, ...]:
        return tuple(
            AuditComparisonReference(
                image=item.manifest,
                subject=self.user_reference_subjects[user_reference_id(item.manifest.sha256)],
            )
            for item in self.comparison_images[1:]
        )

    def change_kind_gate(self) -> ChangeKindGate | None:
        """The R-259 gate: request grants and ceiling over the trusted ledger's tags."""

        if isinstance(self.change_kind_ceiling, UngatedChangeKinds):
            return None
        ledger = self.trusted_requirement_ledger
        items = () if ledger is None else ledger.requirements
        return ChangeKindGate(
            requested=grants_from_pairs(self.request.policy.effective_change_kinds()),
            ceiling=self.change_kind_ceiling,
            requirement_kinds={item.id: item.change_kind for item in items},
            negative_requirement_ids=frozenset(
                item.id for item in items if item.kind is RequirementKind.NEGATIVE
            ),
            requested_edit_requirement_ids=frozenset(
                item.id for item in items if item.requested_edit
            ),
            attested_violation_requirement_ids=(
                frozenset()
                if ledger is None or self.attested_removal is None
                else attested_removal_ids(ledger, self.attested_violations)
            ),
            attested_global_removal=(
                self.attested_removal == "prompt_only"
                and ledger is not None
                and bool(attested_removal_ids(ledger, self.attested_violations))
            ),
            replacement_source_ids=(
                {}
                if ledger is None
                else {
                    member: source
                    for member, source in replacement_sources(ledger).items()
                    if source is not None
                }
            ),
        )

    def validation_context(self) -> AuditPlanValidationContext:
        removed_count_ids: frozenset[str] = frozenset()
        if self.trusted_requirement_ledger is not None:
            from image_correction.language_fields import ledger_count_readings

            readings = ledger_count_readings(self.trusted_requirement_ledger)
            removed_count_ids = frozenset(
                row.id
                for row in self.trusted_requirement_ledger.requirements
                if row.kind is RequirementKind.COUNT
                and row.id in readings
                and readings[row.id].basis == "removed"
            )
        return AuditPlanValidationContext(
            original_prompt=self.request.original_prompt,
            user_selection_sources=self.user_selection_sources,
            approved_standard_sources=self.approved_standard_sources,
            system_default_sources=self.system_default_sources,
            knowledge_candidate_ids=self.knowledge_candidate_ids,
            reference_ids=frozenset(item.manifest.image_id for item in self.reference_images),
            reference_requirement_allowlist=self.reference_requirement_allowlist,
            policy=self.request.policy,
            change_kind_gate=self.change_kind_gate(),
            removed_count_requirement_ids=removed_count_ids,
        )


@dataclass(frozen=True, slots=True)
class AuditExecution:
    """A validated AuditPlan and its application-owned response provenance."""

    plan: AuditPlan
    raw_response_artifacts: tuple[ArtifactRecord, ...]
    prompt: RenderedVlmPrompt
    repaired: bool
    reconciliation: ObservationReconciliation | None = None
    qwen_live_receipt: QwenAuditExecutionReceipt | None = None
    # Decision 555: a Claude or Gemini audit's receipt (every call bound); exactly one of the
    # two receipt fields is set on a completed live audit.
    audit_receipt: AuditExecutionReceiptV2 | None = None
    # Non-sensitive placement reason codes that explain a REVIEW plan to the gate.
    review_reason_codes: tuple[str, ...] = ()
    placement_proposal: PlacementProposalEvidence | None = None
    # B4b: the observation verdicts of an observation-first audit, kept so a region re-plan can
    # re-run only the edit call on the same readings. None for any other protocol.
    observation: tuple[ObservationVerdict, ...] | None = None
    # Decision 502: the model identity that answered each call of this audit (audit, placement
    # and repair calls), in first-seen order without repeats. The receipt names only the last.
    answerers: tuple[str, ...] = ()
    # Normalized proposals remain available to audit-only evidence consumers on review exits.
    proposals: Mapping[int, EditProposal] | None = None
    count_review: StagedCountReview | None = None


def _attested_removals(
    invocation: AuditInvocation, ledger: RequirementLedger
) -> Mapping[str, ChangeScope]:
    """Attested ordinary negatives the profile's route lets this audit plan as a removal, each
    with the scope that route removes it at."""

    return attested_removal_scopes(
        ledger, invocation.attested_violations, invocation.attested_removal
    )


def execution_audit_receipt(
    execution: AuditExecution,
) -> QwenAuditExecutionReceipt | AuditExecutionReceiptV2 | None:
    """The one receipt of an execution; none (or two, which no service writes) is no proof."""

    local, cloud = execution.qwen_live_receipt, execution.audit_receipt
    if (local is None) == (cloud is None):
        return None
    return local if cloud is None else cloud


def _policy_limit(policy: CorrectionPolicy) -> int | None:
    """The admitted call limit; an unresolved policy refuses instead of passing as unlimited."""

    try:
        return policy.extra_vlm_calls_limit()
    except ExtraVlmCallsUnresolvedError:
        raise AuditExecutionError(EXTRA_VLM_CALLS_UNRESOLVED) from None


def _repair_budget(policy: CorrectionPolicy) -> int:
    """The ``extra_call_budget`` of a client call: the policy limit, or 1 when it is unlimited.

    The client spends at most one structural repair per call and only asks whether the budget
    is at least one, so an unlimited limit admits that one repair; the call is still counted.
    """

    limit = _policy_limit(policy)
    return 1 if limit is None else limit


def _change_kind_ceiling(invocation: AuditInvocation) -> tuple[ChangeKindGrant, ...] | None:
    if isinstance(invocation.change_kind_ceiling, UngatedChangeKinds):
        return None
    return invocation.change_kind_ceiling


# Qwen client failures that judge the reply rather than the endpoint. A placement reply
# that fails them routes the object to review; transport failures still fail the audit.
_PLACEMENT_REPLY_FAILURES = frozenset(
    {
        "response_validation_failed",
        "repair_validation_failed",
        "repair_prompt_failed",
        "unrepairable_response",
        "invalid_repair_response",
    }
)
# Protocol-bound: the application-generated raw-response namespace of one F2 selection call.
_NAMESPACE = re.compile(r"^count-removal-[0-9a-f]{32}$")


# Set by ``_admit`` in the calling thread, read by ``_ask`` in the same thread (never shared).
_ORIGINAL_PROMPT_SHA256: ContextVar[str | None] = ContextVar(
    "audit_original_prompt_sha256", default=None
)

_ALLOW_CLOUD: ContextVar[bool] = ContextVar("audit_allow_cloud", default=False)
_USER_REFERENCE_CLOUD_ROSTER: ContextVar[tuple[str, ...]] = ContextVar(
    "audit_user_reference_cloud_roster", default=()
)
_GENERATED_SOURCE: ContextVar[LiveGeneratedSource | None] = ContextVar(
    "audit_generated_source", default=None
)
# Per admitted audit on its own worker thread. Only hashes, dimensions and call kinds are kept.
_IMAGE_CALL_TRANSFERS: ContextVar[list[tuple[str, str, tuple[AuditImageTransfer, ...]]] | None] = (
    ContextVar("audit_image_call_transfers", default=None)
)

ClientContextFactory = Callable[[], AbstractContextManager[QwenClient]]
ServiceContextFactory = Callable[[], AbstractContextManager[object]]
AuditProtocol = Literal["observation_first_v1", "full_audit_plan_v06"]


def audit_image_admission_refusal(
    *,
    provider_id: str,
    protocol: AuditProtocol,
    backend: VlmBackendDefinition | None,
    policy: CorrectionPolicy,
    comparison_count: int,
    comparison_cloud_allowed: bool,
    legacy_reference_count: int,
    typed_or_unproven_edit: bool,
) -> str | None:
    """Pure admission for the actual audit image scope, before any provider call."""

    if provider_id == PROVIDER_OPENAI and (
        protocol != "observation_first_v1" or legacy_reference_count
    ):
        return AUDIT_UNSUPPORTED
    if comparison_count and legacy_reference_count and protocol == "observation_first_v1":
        return "audit-mixed-reference-protocol-unsupported"
    if provider_id != PROVIDER_LOCAL:
        if not policy.allow_cloud:
            return "audit-cloud-not-allowed"
        if comparison_count and not comparison_cloud_allowed:
            return USER_REFERENCES_CLOUD_NOT_ALLOWED
        try:
            policy.extra_vlm_calls_limit()
        except ExtraVlmCallsUnresolvedError:
            return EXTRA_VLM_CALLS_UNRESOLVED
    # The comparison includes SOURCE and all required samples; the legacy full-plan
    # protocol also carries scoped explicit references. Spatial-only calls carry SOURCE.
    count = 1 + comparison_count
    if protocol == "full_audit_plan_v06":
        count += legacy_reference_count
    budget = policy.max_reference_images
    if comparison_count and budget is not None and count - 1 > budget:
        return "audit-user-reference-limit-exceeded"
    refusal = backend_image_refusal(backend, count)
    if refusal is not None:
        return refusal
    if comparison_count and protocol == "full_audit_plan_v06" and typed_or_unproven_edit:
        # The legacy reply cannot establish the application's typed edit marker.
        return "audit-user-reference-full-edit-unsupported"
    return None


class QwenAuditService:
    """Render, call, validate and retain one audit under owned lifecycles.

    Provider-neutral since decision 555 despite the historical name: ``provider_id`` selects what
    the ``client_context`` factory yields (a Qwen/OpenAI-compatible client, or a Claude or Gemini
    adapter with the same ``request_validated`` shape). Every feature (placement, counted
    removal, region re-plan, editor-placed ADD) is the same code for every provider; only the
    receipt differs: ``local`` writes the v1 Qwen receipt, a cloud provider the v2 receipt that
    binds every call. Required user comparisons also bind the actual image transfers of each
    call on either route.
    """

    def __init__(
        self,
        *,
        paths: ProjectPaths,
        renderer: VlmPromptRenderer,
        client_context: ClientContextFactory,
        protocol: AuditProtocol,
        service_context: ServiceContextFactory | None = None,
        artifact_registry: ArtifactRegistry | None = None,
        placement: PlacementLimits | None = None,
        editor_placed: bool = False,
        count_removal: CountRemovalLimits | None = None,
        provider_id: str = PROVIDER_LOCAL,
        configured_model_id: str | None = None,
        failure_capture: AuditReplyCapture | None = None,
        not_applicable_kinds: tuple[str, ...] | None = None,
        backend: VlmBackendDefinition | None = None,
    ) -> None:
        if provider_id not in AUDIT_EVIDENCE_SOURCES:
            raise ValueError("audit provider is unsupported")
        # Decision 930 (M2): the observation-first verdict call needs the profile's
        # ``requirement_planner.audit_not_applicable_kinds``; it is never assumed.
        if (protocol == "observation_first_v1") != (not_applicable_kinds is not None):
            raise ValueError("audit not_applicable_kinds goes with the observation-first protocol")
        if not_applicable_kinds is not None and (
            type(not_applicable_kinds) is not tuple
            or not all(type(item) is str for item in not_applicable_kinds)
        ):
            raise ValueError("audit not_applicable_kinds must be a tuple of kinds")
        if (provider_id == PROVIDER_LOCAL) != (configured_model_id is None):
            # A cloud receipt names the configured model; the local one reads the answering alias.
            raise ValueError("a cloud audit names its configured model, a local audit does not")
        if failure_capture is not None and not isinstance(failure_capture, AuditReplyCapture):
            raise ValueError("audit failure capture has the wrong type")
        if protocol not in {"observation_first_v1", "full_audit_plan_v06"}:
            raise ValueError("Qwen audit protocol is unsupported")
        if type(editor_placed) is not bool:
            raise ValueError("editor_placed must be a bool")
        if count_removal is not None and (
            protocol != "observation_first_v1" or not isinstance(count_removal, CountRemovalLimits)
        ):
            # F2: the counted-removal field lives in the observation-first edit call only.
            raise ValueError("count removal requires the observation-first protocol")
        if editor_placed and (protocol != "observation_first_v1" or placement is not None):
            # Decision 289a: the editor places the object, so no placement call is spent.
            raise ValueError("editor-placed ADD requires the observation-first protocol only")
        if placement is not None and (
            protocol != "observation_first_v1" or not isinstance(placement, PlacementLimits)
        ):
            raise ValueError("placement planning requires the observation-first protocol")
        if (
            placement is not None
            and placement.automatic
            and (placement.planning_budget_seconds is None)
        ):
            # Q4: several placement calls must be bounded by the configured planning budget.
            raise ValueError("automatic placement requires a planning budget")
        self._provider_id = provider_id
        self._configured_model_id = configured_model_id
        self._failure_capture = failure_capture
        self._protocol = protocol
        self._placement = placement
        self._editor_placed = editor_placed
        self._count_removal = count_removal
        self._not_applicable_kinds: tuple[str, ...] = not_applicable_kinds or ()
        self._backend = backend
        self._paths = paths
        self._renderer = renderer
        self._client_context = client_context
        self._service_context = service_context or (lambda: nullcontext())
        self._artifacts = artifact_registry or ArtifactRegistry()
        self._active_lock = Lock()
        self._active_clients: dict[str, QwenClient] = {}

    @property
    def protocol(self) -> AuditProtocol:
        return self._protocol

    @property
    def provider_id(self) -> str:
        return self._provider_id

    def _admit(
        self, invocation: AuditInvocation, *, comparison: bool = True
    ) -> tuple[AuditAddedQuantity, ...]:
        """Safety-bound: a cloud audit sends the prompt and images to a third party, so the
        request's policy must allow the cloud before any client, credential or ledger is touched."""

        quantities: tuple[AuditAddedQuantity, ...] = ()
        if self._provider_id == PROVIDER_OPENAI:
            ledger = invocation.trusted_requirement_ledger
            source = invocation.source_image.manifest
            if (
                not comparison
                or invocation.reference_images
                or invocation.count_repair
                or source.label != "SOURCE"
                or source.sha256 != invocation.request.source_sha256
            ):
                raise AuditExecutionError(AUDIT_UNSUPPORTED)
            if ledger is not None:
                admitted = openai_added_quantities(ledger, invocation.request.original_prompt)
                if admitted is None:
                    raise AuditExecutionError(AUDIT_UNSUPPORTED)
                quantities = admitted
        if not comparison:
            # Source-only spatial calls always need exactly one image. A text-only
            # backend cannot read that source, regardless of the request.
            refusal = backend_image_refusal(self._backend, 1)
            if refusal is not None:
                raise AuditExecutionError(refusal)
        # A cloud picture can be a turned or smaller derivative, so its receipt always binds the
        # stored original and the sent bytes.
        _IMAGE_CALL_TRANSFERS.set(
            [] if invocation.comparison_references or self._provider_id != PROVIDER_LOCAL else None
        )
        _USER_REFERENCE_CLOUD_ROSTER.set(())
        _GENERATED_SOURCE.set(invocation.generated_source)
        comparisons = invocation.comparison_images[1:] if comparison else ()
        policy = invocation.request.policy
        user_roster = tuple(item.manifest.sha256 for item in comparisons)
        cloud_allowed = False
        if self._provider_id != PROVIDER_LOCAL:
            # The client re-checks the same value on every call (fail closed: its default refuses).
            _ALLOW_CLOUD.set(policy.allow_cloud is True)
            if comparisons and policy.allow_cloud:
                cloud_allowed = user_reference_cloud_allowed(
                    invocation.request.upstream_metadata, user_roster
                )
        ledger = invocation.trusted_requirement_ledger
        refusal = audit_image_admission_refusal(
            provider_id=self._provider_id,
            protocol=self._protocol,
            backend=self._backend,
            policy=policy,
            comparison_count=len(comparisons),
            comparison_cloud_allowed=cloud_allowed,
            legacy_reference_count=len(invocation.reference_images) if comparison else 0,
            typed_or_unproven_edit=ledger is None or ledger.edit_job is not None,
        )
        if refusal is not None:
            raise AuditExecutionError(refusal)
        if self._provider_id != PROVIDER_LOCAL:
            if comparisons:
                _USER_REFERENCE_CLOUD_ROSTER.set(user_roster)
            # The Gemini window admits a job by its original prompt's digest; the same thread asks.
            _ORIGINAL_PROMPT_SHA256.set(
                hashlib.sha256(invocation.request.original_prompt.encode("utf-8")).hexdigest()
            )
        return quantities

    def audit(self, invocation: AuditInvocation) -> AuditExecution:
        """Execute one bounded audit and stop its owned service on every path."""

        quantities = self._admit(invocation)
        if self._protocol == "observation_first_v1":
            return self._audit_observation_first(invocation, quantities)
        context = invocation.validation_context()
        images = (*invocation.comparison_images, *invocation.reference_images)
        prompt = self._renderer.render_audit(
            original_prompt=invocation.request.original_prompt,
            source_metadata={
                "source_image_id": invocation.request.source_image_id,
                "source_sha256": invocation.request.source_sha256,
                "source_size": invocation.request.source_size.model_dump(mode="json"),
            },
            user_selections=invocation.request.user_selections,
            knowledge_candidates=invocation.knowledge_candidates,
            images=tuple(item.manifest for item in images),
            policy_summary=invocation.request.policy.model_dump(mode="json"),
            audit_plan_json_schema=AuditPlan.model_json_schema(),
            enhanced_prompt=invocation.request.enhanced_prompt,
            reference_requirement_scope=invocation.reference_requirement_allowlist,
            user_reference_comparisons=tuple(
                item.as_json_value(order)
                for order, item in enumerate(invocation.comparison_references, start=1)
            ),
            trusted_requirement_ledger=(
                None
                if invocation.trusted_requirement_ledger is None
                else invocation.trusted_requirement_ledger.model_dump(
                    mode="json",
                    exclude={"planner_attempts"},
                )
            ),
        )
        self._require_storable_replies(invocation.request)
        try:
            with self._service_context(), self._client_context() as client:
                request_id = invocation.request.request_id
                with self._active_lock:
                    if request_id in self._active_clients:
                        raise AuditExecutionError("duplicate-active-audit")
                    self._active_clients[request_id] = client
                try:
                    with bind_edit_audit_slot(0):
                        result = self._ask(
                            client,
                            STAGE_FULL_AUDIT,
                            prompt=prompt,
                            images=images,
                            owner_run_id=request_id,
                            validator=lambda payload: AuditPlan.validate_model_reply(
                                payload,
                                context=context,
                            ),
                            repair_renderer=self._renderer,
                            expected_schema=AuditPlan.model_json_schema(),
                            extra_call_budget=_repair_budget(invocation.request.policy),
                        )
                finally:
                    with self._active_lock:
                        self._active_clients.pop(request_id, None)
        except QwenClientError as error:
            raise self._client_failure(invocation.request, error, ()) from error
        return self._finish(
            invocation,
            plan=result.value,
            prompt=prompt,
            raw_responses=result.raw_responses,
            repaired=result.repaired,
        )

    def _audit_observation_first(
        self, invocation: AuditInvocation, quantities: tuple[AuditAddedQuantity, ...]
    ) -> AuditExecution:
        """Run the verdict call, then the edit call only if something is violated."""

        ledger = invocation.trusted_requirement_ledger
        if (
            ledger is None
            or ledger.status is not LedgerStatus.COMPLETE
            or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
            or ledger.upgraded_from_version is not None
        ):
            raise AuditExecutionError("observation-audit-requires-ledger")
        request = invocation.request
        # An unresolved call limit refuses here, before the first Qwen call.
        _policy_limit(request.policy)
        context = invocation.validation_context()
        if self._editor_placed:
            # The configured mode is the only grant of ``editor_placed`` regions.
            context = context.model_copy(update={"editor_placed_permitted": True})
        source = invocation.source_image.manifest
        ceiling = _change_kind_ceiling(invocation)
        responses: list[OwnedRawResponse] = []
        proposals: dict[int, EditProposal] | None = None
        count_review = None
        count_verdicts: tuple[PromptCountVerdict, ...] = ()

        def read_counts(
            draft: Mapping[int, EditProposal], indices: tuple[int, ...], *, placement: bool
        ) -> tuple[PromptCountVerdict, ...]:
            nonlocal count_review, count_verdicts
            if count_review is None and invocation.read_prompt_counts is not None:
                count_review = invocation.read_prompt_counts(indices, draft, placement)
                if count_review is not None:
                    count_verdicts = count_review.verdicts
            return count_verdicts

        self._require_storable_replies(request)
        # Q4: placement calls are refused by name once their worst case would end past the
        # planning budget, counted from here (time before the audit is the stage timeout's).
        started = time.monotonic()
        try:
            with self._service_context(), self._client_context() as client:
                with self._active_lock:
                    if request.request_id in self._active_clients:
                        raise AuditExecutionError("duplicate-active-audit")
                    self._active_clients[request.request_id] = client
                try:
                    kinds = self._not_applicable_kinds
                    prompt, schema = render_observation_prompt(
                        ledger=ledger,
                        original_prompt=request.original_prompt,
                        source=source,
                        not_applicable_kinds=kinds,
                        comparisons=invocation.comparison_references,
                    )
                    with bind_edit_audit_slot(0):
                        observed = self._ask(
                            client,
                            STAGE_OBSERVATIONS,
                            prompt=prompt,
                            images=invocation.comparison_images,
                            owner_run_id=request.request_id,
                            validator=lambda payload: parse_observations(
                                ledger,
                                payload,
                                not_applicable_kinds=kinds,
                                reference_comparison=bool(invocation.comparison_references),
                                anchor_source_sha256=source.sha256,
                            ),
                            expected_schema=schema,
                        )
                    responses.extend(observed.raw_responses)
                    # Decision 930: a COUNT row the qualified route measured wrong is violated.
                    verdicts = apply_count_repair(ledger, observed.value, invocation.count_repair)
                    # Corfix: a row the generation verifier attested violated stays violated
                    # whatever this local reading answered.
                    verdicts = apply_attested_violations(
                        ledger, verdicts, invocation.attested_violations
                    )
                    removals = _attested_removals(invocation, ledger)
                    violated = violated_indices(verdicts)
                    count_removal = self._count_removal is not None
                    if violated and not any(item.reference_ambiguous for item in verdicts):
                        prompt, schema = render_edit_prompt(
                            ledger=ledger,
                            verdicts=verdicts,
                            violated_indices=violated,
                            original_prompt=request.original_prompt,
                            policy=request.policy,
                            source=source,
                            count_removal=count_removal,
                            count_repair=invocation.count_repair,
                            attested_removals=removals,
                            change_kind_ceiling=ceiling,
                            comparisons=invocation.comparison_references,
                        )
                        with bind_edit_audit_slot(1):
                            planned = self._ask(
                                client,
                                STAGE_EDIT_PROPOSALS,
                                prompt=prompt,
                                images=invocation.comparison_images,
                                owner_run_id=request.request_id,
                                validator=lambda payload: parse_edit_proposals(
                                    ledger,
                                    payload,
                                    violated,
                                    request.policy,
                                    reference_comparison=bool(invocation.comparison_references),
                                    count_removal=count_removal,
                                    attested_removals=removals,
                                    change_kind_ceiling=ceiling,
                                ),
                                expected_schema=schema,
                            )
                        responses.extend(planned.raw_responses)
                        proposals = planned.value
                        read_counts(proposals, violated, placement=False)
                        if self._editor_placed or any(
                            item.remove_count is not None for item in proposals.values()
                        ):
                            # Decision 289a: no placement call; the editor places it. F2: a
                            # counted removal never rides with a placement (the plan routes
                            # an added object beside it to review), so none is spent or stored.
                            placements, placement_proposal = None, None
                        else:
                            placements, prompt, placement_proposal = self._place_missing_objects(
                                client,
                                invocation,
                                ledger=ledger,
                                verdicts=verdicts,
                                proposals=proposals,
                                responses=responses,
                                prompt=prompt,
                                started=started,
                                extra_call_budget=_policy_limit(request.policy),
                                count_verdicts=count_verdicts,
                                added_quantities=quantities,
                                read_placement_counts=lambda: read_counts(
                                    planned.value, violated, placement=True
                                ),
                                placement_slot_base=2,
                                anchor_observations=(
                                    tuple(
                                        item.anchor_observation
                                        for item in verdicts
                                        if item.anchor_observation is not None
                                        and item.source_target is None
                                    )
                                    if len(observed.raw_responses) == 1
                                    and self._placement is not None
                                    and self._placement.automatic
                                    else ()
                                ),
                            )
                    else:
                        placements = None
                        placement_proposal = None
                finally:
                    with self._active_lock:
                        self._active_clients.pop(request.request_id, None)
            assembly_codes: list[str] = []
            assembled = assemble_audit_plan(
                ledger=ledger,
                verdicts=verdicts,
                proposals=proposals,
                placements=placements,
                editor_placed=self._editor_placed,
                original_prompt=request.original_prompt,
                count_verdicts=count_verdicts,
                added_quantities=quantities,
                attested_removals=removals,
                policy=None if context.change_kind_gate is None else request.policy,
                change_kind_ceiling=ceiling,
                review_codes=assembly_codes,
            )
            if (
                self._provider_id == PROVIDER_OPENAI
                and assembled["recommendation"] == Recommendation.UNCHANGED.value
            ):
                # The audit can report an observation but cannot independently attest a no-op.
                assembled["recommendation"] = Recommendation.REVIEW.value
                assembled["open_questions"] = ["Confirm the source already meets the request."]
                assembly_codes.append("openai-audit-observation-requires-review")
            plan = AuditPlan.validate_payload(assembled, context=context)
            self._save_audit_diagnostics(request, ledger, plan)
            if (
                count_review is not None
                and count_verdicts
                and plan.recommendation is Recommendation.EDIT
                and count_review.count_request_sha256 is not None
                and count_review.reply_sha256 is not None
            ):
                plan._prompt_count_authority = AuditCountAuthority(
                    request.request_id,
                    ledger.sha256,
                    canonical_plan_sha256(plan),
                    count_review.model_id,
                    count_review.reply_sha256,
                    count_review.count_request_sha256,
                )
        except QwenClientError as error:
            raise self._client_failure(request, error, responses) from error
        except (ObservationAuditError, ValidationError) as error:
            raise self._plan_failure(request, error, responses) from error
        return self._finish(
            invocation,
            plan=plan,
            prompt=prompt,
            raw_responses=tuple(responses),
            repaired=False,
            review_reason_codes=tuple(
                dict.fromkeys(
                    (
                        *assembly_codes,
                        *(() if placements is None else placements.review_reason_codes()),
                        *(
                            (EDIT_COUNT_VERDICT_REQUIRED,)
                            if EDIT_COUNT_VERDICT_REQUIRED in plan.open_questions
                            else ()
                        ),
                        *self._count_review_diagnostic_codes(count_review),
                    )
                )
            ),
            placement_proposal=placement_proposal,
            anchor_observation_reply=(
                observed.raw_responses[0]
                if placement_proposal is not None
                and len(observed.raw_responses) == 1
                and observation_anchor_ids(ledger)
                else None
            ),
            observation=verdicts,
            proposals=proposals,
            count_review=count_review,
        )

    def replan_region(
        self,
        invocation: AuditInvocation,
        *,
        verdicts: tuple[ObservationVerdict, ...],
        hint: RegionHint,
        attempt: int,
        timeout_seconds: float | None,
    ) -> AuditExecution:
        """B4b: re-run only the edit call, told where the user allows a change.

        The ledger and the verdicts are the first audit's, so the same requirements are
        violated and the reply passes the same parser and plan validator as a first plan. Only
        the targets may differ; the caller decides acceptance by pixels, never by this reply.
        One call, no repair, bounded by ``timeout_seconds``; the replies are stored under
        their own ``replan-region-<attempt>`` namespace.
        """

        if self._provider_id == PROVIDER_OPENAI:
            raise AuditExecutionError(AUDIT_UNSUPPORTED)
        ledger = invocation.trusted_requirement_ledger
        if (
            self._protocol != "observation_first_v1"
            or ledger is None
            or ledger.status is not LedgerStatus.COMPLETE
            or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
            or ledger.upgraded_from_version is not None
            or not isinstance(hint, RegionHint)
            or type(attempt) is not int
            or attempt < 1
            or len(verdicts) != len(ledger.requirements)
            or (
                timeout_seconds is not None
                and (not math.isfinite(timeout_seconds) or timeout_seconds <= 0)
            )
        ):
            raise AuditExecutionError("region-replan-unsupported")
        violated = violated_indices(verdicts)
        if not violated:
            raise AuditExecutionError("region-replan-unsupported")
        if any(item.reference_ambiguous for item in verdicts):
            raise AuditExecutionError(REFERENCE_AMBIGUOUS_REASON)
        self._admit(invocation)
        removals = _attested_removals(invocation, ledger)
        request = invocation.request
        context = invocation.validation_context()
        ceiling = _change_kind_ceiling(invocation)
        source = invocation.source_image.manifest
        responses: list[OwnedRawResponse] = []
        self._require_storable_replies(request, region_attempt=attempt)
        try:
            with self._service_context(), self._client_context() as client:
                with self._active_lock:
                    if request.request_id in self._active_clients:
                        raise AuditExecutionError("duplicate-active-audit")
                    self._active_clients[request.request_id] = client
                try:
                    prompt, schema = render_edit_prompt(
                        ledger=ledger,
                        verdicts=verdicts,
                        violated_indices=violated,
                        original_prompt=request.original_prompt,
                        policy=request.policy,
                        source=source,
                        region_hint=hint,
                        count_repair=invocation.count_repair,
                        attested_removals=removals,
                        change_kind_ceiling=ceiling,
                        comparisons=invocation.comparison_references,
                    )
                    with bind_edit_audit_slot(1 + attempt):
                        planned = self._ask(
                            client,
                            STAGE_EDIT_PROPOSALS,
                            prompt=prompt,
                            images=invocation.comparison_images,
                            owner_run_id=request.request_id,
                            validator=lambda payload: parse_edit_proposals(
                                ledger,
                                payload,
                                violated,
                                request.policy,
                                reference_comparison=bool(invocation.comparison_references),
                                attested_removals=removals,
                                change_kind_ceiling=ceiling,
                            ),
                            expected_schema=schema,
                            timeout_seconds=timeout_seconds,
                        )
                    responses.extend(planned.raw_responses)
                finally:
                    with self._active_lock:
                        self._active_clients.pop(request.request_id, None)
            assembly_codes: list[str] = []
            plan = AuditPlan.validate_payload(
                assemble_audit_plan(
                    ledger=ledger,
                    verdicts=verdicts,
                    proposals=planned.value,
                    attested_removals=removals,
                    policy=None if context.change_kind_gate is None else request.policy,
                    change_kind_ceiling=ceiling,
                    review_codes=assembly_codes,
                ),
                context=context,
            )
        except QwenClientError as error:
            raise self._client_failure(request, error, responses, region_attempt=attempt) from error
        except (ObservationAuditError, ValidationError) as error:
            raise self._plan_failure(request, error, responses, region_attempt=attempt) from error
        return self._finish(
            invocation,
            plan=plan,
            prompt=prompt,
            raw_responses=tuple(responses),
            repaired=False,
            review_reason_codes=tuple(dict.fromkeys(assembly_codes)),
            region_attempt=attempt,
            observation=verdicts,
            proposals=planned.value,
        )

    def replan_placement(
        self,
        invocation: AuditInvocation,
        *,
        verdicts: tuple[ObservationVerdict, ...],
        proposals: Mapping[int, EditProposal],
        route_index: int,
        budget_seconds: float,
        extra_call_budget: int | None,
    ) -> AuditExecution:
        """Decision 287a: spend fresh placement calls for fallback route ``route_index``.

        The observation and edit readings are route 0's stored, validated ones (the request
        and SOURCE are unchanged); only the placement replies are new. The result has the
        shape of a first plan, so the caller stores it as route-k planning evidence. No
        admitted call, or a reply that fails any check, leaves ``placement_proposal`` empty.
        """

        if self._provider_id == PROVIDER_OPENAI:
            raise AuditExecutionError(AUDIT_UNSUPPORTED)
        ledger = invocation.trusted_requirement_ledger
        if (
            self._protocol != "observation_first_v1"
            or self._placement is None
            or ledger is None
            or ledger.status is not LedgerStatus.COMPLETE
            or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
            or ledger.upgraded_from_version is not None
        ):
            raise AuditExecutionError("placement-replan-unsupported")
        violated = violated_indices(verdicts)
        if (
            type(route_index) is not int
            or route_index < 1
            or not violated
            or not math.isfinite(budget_seconds)
            or budget_seconds <= 0
            or not (
                extra_call_budget is None
                or (type(extra_call_budget) is int and extra_call_budget >= 0)
            )
        ):
            raise AuditExecutionError("placement-replan-unsupported")
        if any(item.reference_ambiguous for item in verdicts):
            raise AuditExecutionError(REFERENCE_AMBIGUOUS_REASON)
        self._admit(invocation, comparison=False)
        request = invocation.request
        ceiling = _change_kind_ceiling(invocation)
        responses: list[OwnedRawResponse] = []
        self._require_storable_replies(request, route_index=route_index)
        started = time.monotonic()
        prompt, _ = render_edit_prompt(
            ledger=ledger,
            verdicts=verdicts,
            violated_indices=violated,
            original_prompt=request.original_prompt,
            policy=request.policy,
            source=invocation.source_image.manifest,
            count_repair=invocation.count_repair,
            attested_removals=_attested_removals(invocation, ledger),
            change_kind_ceiling=ceiling,
        )
        try:
            with self._service_context(), self._client_context() as client:
                with self._active_lock:
                    if request.request_id in self._active_clients:
                        raise AuditExecutionError("duplicate-active-audit")
                    self._active_clients[request.request_id] = client
                try:
                    placements, prompt, placement_proposal = self._place_missing_objects(
                        client,
                        invocation,
                        ledger=ledger,
                        verdicts=verdicts,
                        proposals=proposals,
                        responses=responses,
                        prompt=prompt,
                        started=started,
                        budget_seconds=budget_seconds,
                        extra_call_budget=extra_call_budget,
                    )
                finally:
                    with self._active_lock:
                        self._active_clients.pop(request.request_id, None)
            context = invocation.validation_context()
            assembly_codes: list[str] = []
            plan = AuditPlan.validate_payload(
                assemble_audit_plan(
                    ledger=ledger,
                    verdicts=verdicts,
                    proposals=proposals,
                    placements=placements,
                    attested_removals=_attested_removals(invocation, ledger),
                    policy=None if context.change_kind_gate is None else request.policy,
                    change_kind_ceiling=ceiling,
                    review_codes=assembly_codes,
                ),
                context=context,
            )
        except QwenClientError as error:
            raise self._client_failure(
                request, error, responses, route_index=route_index
            ) from error
        except (ObservationAuditError, ValidationError) as error:
            raise self._plan_failure(request, error, responses, route_index=route_index) from error
        if not responses:
            # No placement call was spent (none fitted the remaining budget, or the plan
            # has nothing placeable): a named refusal without evidence.
            raise AuditExecutionError(
                "placement-replan-deadline-exceeded"
                if PlacementCode.DEADLINE_EXCEEDED.value in placements.review_reason_codes()
                else "placement-replan-not-admitted"
            )
        return self._finish(
            invocation,
            plan=plan,
            prompt=prompt,
            raw_responses=tuple(responses),
            repaired=False,
            review_reason_codes=tuple(
                dict.fromkeys((*assembly_codes, *placements.review_reason_codes()))
            ),
            placement_proposal=placement_proposal,
            route_index=route_index,
        )

    def select_count_removal(
        self,
        invocation: AuditInvocation,
        task: CountRemovalTask,
        *,
        deadline_seconds: float,
    ) -> tuple[CountSelectionOutcome, str | None]:
        """F2: ask the auditor VLM which k of the SAM instances a counted removal removes.

        Returns the parsed outcome and the digest of the reply it was read from. A reply the
        client cannot validate is a refusal (``count_removal_reply_invalid``), never a
        retry beyond the configured repair. Every reply is kept as audit evidence in a
        per-call namespace (a resumed authorization may repeat the same bytes).

        Budget (review F5): like each placement call, this is one primary call (a count
        plan has one count region) outside ``max_extra_vlm_calls``, which counts repairs
        only; its repairs are capped by that policy value, and the call by the configured
        timeout and the job deadline. A resume holding every route grant skips it.
        """

        if self._provider_id == PROVIDER_OPENAI:
            raise AuditExecutionError(AUDIT_UNSUPPORTED)
        ledger = invocation.trusted_requirement_ledger
        limits = self._count_removal
        if (
            self._protocol != "observation_first_v1"
            or limits is None
            or not isinstance(task, CountRemovalTask)
            or task.tie_break_policy != limits.tie_break_policy
            or ledger is None
            or ledger.status is not LedgerStatus.COMPLETE
            or ledger.coverage_verdict is not CoverageVerdict.TRUSTED
        ):
            raise AuditExecutionError("count-removal-unsupported")
        if (
            isinstance(deadline_seconds, bool)
            or not isinstance(deadline_seconds, (int, float))
            or not math.isfinite(deadline_seconds)
        ):
            raise AuditExecutionError("count-removal-unsupported")
        self._admit(invocation, comparison=False)
        if deadline_seconds <= 0:
            return CountSelectionOutcome(None, "count_removal_deadline_exceeded"), None
        request = invocation.request
        # The request policy may lower, never raise, the configured repair.
        limit = _policy_limit(request.policy)
        repairs = (
            limits.max_schema_repairs if limit is None else min(limits.max_schema_repairs, limit)
        )
        timeout = min(limits.request_timeout_seconds, deadline_seconds / (1 + repairs))
        prompt, schema = render_selection_prompt(task, invocation.source_image.manifest)
        namespace = f"count-removal-{uuid4().hex}"
        self._require_storable_replies(request, namespace=namespace)
        try:
            with self._service_context(), self._client_context() as client:
                with self._active_lock:
                    if request.request_id in self._active_clients:
                        raise AuditExecutionError("duplicate-active-audit")
                    self._active_clients[request.request_id] = client
                try:
                    slot_ctx = (
                        bind_edit_audit_slot(2)
                        if current_edit_audit_slot() is None
                        else nullcontext()
                    )
                    with slot_ctx:
                        selected = self._ask(
                            client,
                            STAGE_COUNT_SELECTION,
                            prompt=prompt,
                            images=(invocation.source_image,),
                            owner_run_id=request.request_id,
                            validator=lambda payload: parse_selection(task, payload),
                            repair_renderer=self._renderer,
                            expected_schema=schema,
                            extra_call_budget=repairs,
                            timeout_seconds=timeout,
                        )
                finally:
                    with self._active_lock:
                        self._active_clients.pop(request.request_id, None)
        except QwenClientError as error:
            if error.raw_responses:
                self._persist_raw_responses_redacted(
                    request, error.raw_responses, namespace=namespace
                )
                self._capture_failure(request, error)
            # A reply that fails validation is judged; an endpoint failure is not, but
            # either way no instance is chosen, so the authorization refuses by name.
            code = (
                "count_removal_reply_invalid"
                if error.code in _PLACEMENT_REPLY_FAILURES
                else "count_removal_selection_failed"
            )
            return CountSelectionOutcome(None, code), None
        records = self._persist_raw_responses_redacted(
            request, selected.raw_responses, namespace=namespace
        )
        # Review F7: the bound evidence digest names the persisted reply the selection was
        # read from, resolved and re-hashed here, the only stage with the run directory.
        try:
            stored = (self._paths.root / records[-1].relative_path).read_bytes()
        except (IndexError, OSError):
            return CountSelectionOutcome(None, "count_removal_selection_failed"), None
        digest = selected.raw_responses[-1].sha256
        if records[-1].sha256 != digest or hashlib.sha256(stored).hexdigest() != digest:
            return CountSelectionOutcome(None, "count_removal_selection_failed"), None
        return selected.value, digest

    def _place_missing_objects(
        self,
        client: QwenClient,
        invocation: AuditInvocation,
        *,
        ledger: RequirementLedger,
        verdicts: tuple[ObservationVerdict, ...],
        proposals: Mapping[int, EditProposal],
        responses: list[OwnedRawResponse],
        prompt: RenderedVlmPrompt,
        started: float,
        extra_call_budget: int | None,
        budget_seconds: float | None = None,
        count_verdicts: tuple[PromptCountVerdict, ...] = (),
        added_quantities: tuple[AuditAddedQuantity, ...] = (),
        read_placement_counts: Callable[[], tuple[PromptCountVerdict, ...]] | None = None,
        placement_slot_base: int | None = None,
        anchor_observations: tuple[AnchorObservation, ...] = (),
    ) -> tuple[PlacementOutcome, RenderedVlmPrompt, PlacementProposalEvidence | None]:
        """Spend the placement calls of the plan, each with at most the configured repair.

        Only ``review_required`` requests reach the calls; their accepted replies become a
        frozen, non-executable proposal. Every other policy routes to review. A human F4 plan
        spends one call; an automatic plan spends the calls of its ``PlacementSession`` (kinds
        batched by context, D4 chunks), each admitted only while its worst case fits the
        planning budget.

        ``extra_call_budget`` is the optional calls left for repairs (``None``: unlimited, still
        counted); a re-plan (decision 287a) also passes ``budget_seconds`` (planning budget
        capped by the remaining job deadline).
        """

        request = invocation.request
        limits = self._placement
        proposal_only = request.policy.placement_approval == "review_required"
        grouper = placement_proposal_groups if proposal_only else placement_groups
        plan = grouper(
            ledger=ledger,
            verdicts=verdicts,
            proposals=proposals,
            policy=request.policy,
            limits=limits,
        )
        if not proposal_only or limits is None or not plan.groups:
            # R3 (user decision 148): every addition, including an implicit total of one,
            # needs a human SOURCE-count and clause attestation that only a versioned F4
            # decision carries. No request policy places autonomously, so ``approved_scope``
            # spends no placement call and routes each bindable addition to review.
            blocked = dict(plan.failures)
            for group in plan.groups:
                blocked.update(dict.fromkeys(group.indices, PlacementCode.NOT_PERMITTED))
            return PlacementOutcome(failures=blocked, details=plan.details), prompt, None
        session = PlacementSession(
            ledger=ledger,
            plan=plan,
            limits=limits,
            original_prompt=request.original_prompt,
            count_verdicts=count_verdicts,
            added_quantities=added_quantities,
            anchor_observations=anchor_observations,
            source_sha256=request.source_sha256,
        )
        reply_payloads: list[Mapping[str, Any]] = []
        placement_calls: list[tuple[int, str]] = []
        # Repairs share the request's extra-call budget across every placement call.
        remaining_extra_calls = extra_call_budget
        budget = limits.planning_budget_seconds if budget_seconds is None else budget_seconds
        slot_offset = 0
        while (call := session.next_call()) is not None:
            # The request policy may lower, never raise, the configured repairs.
            repairs = (
                limits.max_schema_repairs
                if remaining_extra_calls is None
                else min(limits.max_schema_repairs, remaining_extra_calls)
            )
            if budget is not None:
                elapsed = time.monotonic() - started
                worst = (1 + repairs) * limits.request_timeout_seconds
                if elapsed + worst > budget:
                    session.refuse(
                        call,
                        PlacementCode.DEADLINE_EXCEEDED,
                        f"{elapsed:.1f} s spent; the next placement call may take {worst:g} s; "
                        f"planning budget {budget:g} s",
                    )
                    break
            prompt, schema = render_placement_call(
                ledger=ledger,
                verdicts=verdicts,
                proposals=proposals,
                call=call,
                limits=limits,
                original_prompt=request.original_prompt,
                source=invocation.source_image.manifest,
            )
            captured_payload: Mapping[str, Any] | None = None

            def capture_reply(
                payload: Mapping[str, Any], *, _call: PlacementCall = call
            ) -> tuple[PlacementReply, ...]:
                nonlocal captured_payload
                replies = session.parse(_call, payload)
                # Capture only a reply that passed the strict wire parser, including
                # the repaired payload when the configured repair budget is used.
                captured_payload = deep_freeze(payload)
                return replies

            slot_ctx = (
                bind_edit_audit_slot(placement_slot_base + slot_offset)
                if placement_slot_base is not None
                else nullcontext()
            )
            slot_offset += 1
            try:
                with slot_ctx:
                    placed = self._ask(
                        client,
                        STAGE_PLACEMENT,
                        prompt=prompt,
                        images=(invocation.source_image,),
                        owner_run_id=request.request_id,
                        validator=capture_reply,
                        repair_renderer=self._renderer,
                        expected_schema=schema,
                        extra_call_budget=repairs,
                        timeout_seconds=limits.request_timeout_seconds,
                    )
            except QwenClientError as error:
                if error.code not in _PLACEMENT_REPLY_FAILURES:
                    raise
                if (
                    not error.raw_responses
                    and self._provider_id in (PROVIDER_CLAUDE, PROVIDER_OPENAI)
                ) or not self._attribute_calls(STAGE_PLACEMENT, prompt, error.raw_responses):
                    # A refused reply whose pictures are not proven cannot complete a receipt
                    # that records them, and a paid Claude or OpenAI call without a reply would go
                    # unrecorded. Preserve the actual reply refusal code.
                    raise
                responses.extend(error.raw_responses)
                self._capture_failure(request, error)
                if remaining_extra_calls is not None:
                    remaining_extra_calls -= max(0, len(error.raw_responses) - 1)
                session.refuse(call, PlacementCode.RESPONSE_INVALID)
                continue
            responses.extend(placed.raw_responses)
            if remaining_extra_calls is not None:
                remaining_extra_calls -= len(placed.raw_responses) - 1
            if read_placement_counts is not None and any(
                item.status == "proposed" and item.reading.form is not CountForm.UNQUANTIFIED
                for item in placed.value
            ):
                count_verdicts = read_placement_counts()
                session.bind_prompt_count_verdicts(count_verdicts)
            session.record(call, placed.value)
            assert captured_payload is not None
            reply_payloads.append(captured_payload)
            placement_calls.append(
                (len(responses) - 1, placement_prompt_revision(ledger, call.groups))
            )
        outcome = session.outcome()
        evidence = None
        # Safety-bound admission: no partially resolved audit becomes a reviewable exact
        # proposal, and no non-ADD operation inherits its acceptance. Only an automatic plan
        # carries more than one group (decision 282b), and then every group must pass; every
        # call it spent left exactly one stored reply, in call order.
        if (
            (len(plan.groups) == 1 or limits.automatic)
            and not outcome.failures
            and len(outcome.accepted()) == len(plan.groups)
            and len(reply_payloads) == session.calls
        ):
            ceiling = _change_kind_ceiling(invocation)
            candidate = assemble_audit_plan(
                ledger=ledger,
                verdicts=verdicts,
                proposals=proposals,
                placements=outcome,
                original_prompt=request.original_prompt,
                count_verdicts=count_verdicts,
                attested_removals=_attested_removals(invocation, ledger),
                policy=None if ceiling is None else invocation.request.policy,
                change_kind_ceiling=ceiling,
            )
            if (
                candidate["recommendation"] == Recommendation.EDIT.value
                and candidate["edits"]
                and all(
                    edit["operation"] == EditOperationKind.ADD.value for edit in candidate["edits"]
                )
            ):
                evidence = PlacementProposalEvidence(
                    verdicts=verdicts,
                    proposals=proposals,
                    placement_reply_payloads=tuple(reply_payloads),
                    candidate_plan_payload=candidate,
                    placement_calls=tuple(placement_calls),
                )
        # The ordinary AuditPlan always stops at REVIEW under review_required. Retain
        # validation failures when there is no candidate, so refusal reasons stay useful.
        stopped = PlacementOutcome(
            decisions=tuple(
                PlacementDecision(item.group, PlacementCode.NOT_PERMITTED)
                if item.code is None
                else item
                for item in outcome.decisions
            ),
            failures=outcome.failures,
            details=outcome.details,
        )
        return stopped, prompt, evidence

    @staticmethod
    def _count_review_diagnostic_codes(
        count_review: StagedCountReview | None,
    ) -> tuple[str, ...]:
        if count_review is None:
            return ()
        codes: list[str] = [f"count_reader:{code}" for code in count_review.rejection_codes]
        if count_review.run is not None and count_review.run.failure is not None:
            codes.append(f"count_reader:{count_review.run.failure}")
        if count_review.capture_label is not None:
            codes.append(f"count_reader_capture:{count_review.capture_label}")
        return tuple(
            dict.fromkeys(
                code
                for code in codes
                if isinstance(code, str)
                and re.fullmatch(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$", code)
            )
        )

    def _finish(
        self,
        invocation: AuditInvocation,
        *,
        plan: AuditPlan,
        prompt: RenderedVlmPrompt,
        raw_responses: tuple[OwnedRawResponse, ...],
        repaired: bool,
        review_reason_codes: tuple[str, ...] = (),
        placement_proposal: PlacementProposalEvidence | None = None,
        route_index: int | None = None,
        region_attempt: int | None = None,
        observation: tuple[ObservationVerdict, ...] | None = None,
        proposals: Mapping[int, EditProposal] | None = None,
        count_review: StagedCountReview | None = None,
        anchor_observation_reply: OwnedRawResponse | None = None,
    ) -> AuditExecution:
        picture_records = self._picture_records(raw_responses)
        artifacts = self._persist_raw_responses_redacted(
            invocation.request,
            raw_responses,
            route_index=route_index,
            region_attempt=region_attempt,
            picture_records=picture_records,
        )
        if not artifacts or len(artifacts) != len(raw_responses):
            raise AuditExecutionError("qwen-audit-response-artifact-missing")
        final_response = raw_responses[-1]
        final_artifact = artifacts[-1]
        anchor_evidence = None
        anchor_call = None
        ledger = invocation.trusted_requirement_ledger
        if (
            anchor_observation_reply is not None
            and placement_proposal is not None
            and ledger is not None
        ):
            observation_artifact = artifacts[0]
            if (
                anchor_observation_reply is not raw_responses[0]
                or anchor_observation_reply.owner_run_id != invocation.request.request_id
                or observation_artifact.owner_job_id != invocation.request.request_id
                or observation_artifact.run_directory != invocation.request.output_dir
                or observation_artifact.sha256 != anchor_observation_reply.sha256
            ):
                raise AuditExecutionError("anchor-observation-artifact-mismatch", artifacts)
            anchor_evidence = capture_anchor_observation_evidence(
                placement_proposal.verdicts,
                source_sha256=invocation.request.source_sha256,
                ledger_sha256=ledger.sha256,
                observation_reply_sha256=observation_artifact.sha256,
            )
            if anchor_evidence is not None:
                if len(placement_proposal.placement_calls) != len(
                    placement_proposal.placement_reply_payloads
                ):
                    raise AuditExecutionError("anchor-placement-artifact-mismatch", artifacts)
                placement_proposal = replace(
                    placement_proposal, anchor_observation_evidence=anchor_evidence
                )
                anchor_call = AuditAnchorObservationCall(
                    prompt_revision=anchor_evidence.observation_prompt_revision,
                    ledger_sha256=ledger.sha256,
                    response_sha256=observation_artifact.sha256,
                    response_artifact_relative_path=observation_artifact.relative_path,
                    placement_calls=tuple(
                        AuditAnchorPlacementCall(
                            prompt_revision=cast(
                                Literal["PLACEMENT_REFINE_V12", "PLACEMENT_REFINE_V13"], revision
                            ),
                            response_call_index=index + 1,
                            response_sha256=artifacts[index].sha256,
                            response_artifact_relative_path=artifacts[index].relative_path,
                        )
                        for index, revision in placement_proposal.placement_calls
                    ),
                )
        original_prompt_sha256 = hashlib.sha256(
            invocation.request.original_prompt.encode("utf-8")
        ).hexdigest()
        transfer_calls = _IMAGE_CALL_TRANSFERS.get()
        image_calls: tuple[AuditImageCall, ...] | None = None
        if transfer_calls is not None:
            if len(transfer_calls) != len(raw_responses) or any(
                digest != response.sha256
                for (_, digest, _), response in zip(transfer_calls, raw_responses, strict=True)
            ):
                raise AuditExecutionError("audit-image-attribution-mismatch", artifacts)
            stages = tuple(kind for kind, _, _ in transfer_calls if kind != "schema_repair")
            if not stage_sequence_valid(
                self._protocol,
                stages,
                replan_route=0 if route_index is None else route_index,
                region_attempt=region_attempt,
            ):
                raise AuditExecutionError("audit-call-sequence-invalid", artifacts)
            image_calls = tuple(
                AuditImageCall(
                    stage=kind,
                    response_sha256=digest,
                    response_artifact_relative_path=artifact.relative_path,
                    image_transfers=transfers,
                )
                for (kind, digest, transfers), artifact in zip(
                    transfer_calls, artifacts, strict=True
                )
            )
        receipt: QwenAuditExecutionReceipt | None = None
        cloud_receipt: AuditExecutionReceiptV2 | None = None
        if self._provider_id == PROVIDER_LOCAL:
            if (
                final_response.owner_run_id != invocation.request.request_id
                or final_response.sha256 != final_artifact.sha256
                or final_artifact.owner_job_id != invocation.request.request_id
                or final_artifact.run_directory != invocation.request.output_dir
                or final_response.stage not in {"audit_plan", "schema_repair"}
            ):
                raise AuditExecutionError("qwen-audit-response-artifact-mismatch")
            receipt = QwenAuditExecutionReceipt(
                request_id=invocation.request.request_id,
                source_sha256=invocation.request.source_sha256,
                original_prompt_sha256=original_prompt_sha256,
                plan_sha256=canonical_plan_sha256(plan),
                model_id=final_response.model_identity or final_response.model,
                response_stage=cast(Literal["audit_plan", "schema_repair"], final_response.stage),
                response_sha256=final_artifact.sha256,
                response_artifact_relative_path=final_artifact.relative_path,
                image_calls=image_calls,
                anchor_observation=anchor_call,
            )
        else:
            cloud_receipt = self._cloud_receipt(
                invocation,
                plan=plan,
                original_prompt_sha256=original_prompt_sha256,
                raw_responses=raw_responses,
                artifacts=artifacts,
                picture_records=picture_records,
                image_calls=image_calls,
                route_index=route_index,
                region_attempt=region_attempt,
                anchor_observation=anchor_call,
            )
        if anchor_evidence is not None:
            assert ledger is not None and anchor_observation_reply is not None
            reply_bytes = anchor_observation_reply.content.encode("utf-8")
            verify_anchor_observation_evidence(
                anchor_evidence,
                ledger,
                audit_receipt_view(receipt if receipt is not None else cloud_receipt),
                reply_bytes,
                not_applicable_kinds=self._not_applicable_kinds,
                reference_comparison=bool(invocation.comparison_references),
                max_response_bytes=anchor_observation_reply.utf8_bytes,
            )
        reconciliation = (
            None
            if invocation.trusted_requirement_ledger is None
            else reconcile_audit_plan(
                invocation.trusted_requirement_ledger,
                plan,
                reference_comparison=bool(invocation.comparison_references),
            )
        )
        return AuditExecution(
            plan=plan,
            raw_response_artifacts=artifacts,
            prompt=prompt,
            repaired=repaired,
            reconciliation=reconciliation,
            qwen_live_receipt=receipt,
            audit_receipt=cloud_receipt,
            review_reason_codes=review_reason_codes,
            placement_proposal=placement_proposal,
            observation=observation,
            proposals=None if proposals is None else MappingProxyType(dict(proposals)),
            count_review=count_review,
            answerers=tuple(
                dict.fromkeys(item.model_identity or item.model for item in raw_responses)
            ),
        )

    def _picture_records(self, responses: Sequence[OwnedRawResponse]) -> tuple[bytes | None, ...]:
        """Each cloud call's picture record. Without one the cloud receipt is refused below."""

        seen = _IMAGE_CALL_TRANSFERS.get()
        if self._provider_id == PROVIDER_LOCAL or seen is None or len(seen) != len(responses):
            return (None,) * len(responses)
        return tuple(
            None
            if response.call_id_sha256 is None or response.request_sha256 is None
            else audit_picture_record(
                provider_id=self._provider_id,
                stage=response.stage,
                index=index,
                call_id_sha256=response.call_id_sha256,
                request_sha256=response.request_sha256,
                response_sha256=response.sha256,
                image_transfers=transfers,
            )
            for index, (response, (_, _, transfers)) in enumerate(
                zip(responses, seen, strict=True), start=1
            )
        )

    def _cloud_receipt(
        self,
        invocation: AuditInvocation,
        *,
        plan: AuditPlan,
        original_prompt_sha256: str,
        raw_responses: tuple[OwnedRawResponse, ...],
        artifacts: tuple[ArtifactRecord, ...],
        picture_records: tuple[bytes | None, ...],
        image_calls: tuple[AuditImageCall, ...] | None,
        route_index: int | None,
        region_attempt: int | None,
        anchor_observation: AuditAnchorObservationCall | None,
    ) -> AuditExecutionReceiptV2:
        """The v2 receipt: every call of the audit, bound to its stored reply and ledger row."""

        request = invocation.request
        model_id = self._configured_model_id
        if model_id is None or len(raw_responses) != len(artifacts):
            raise AuditExecutionError("audit-response-artifact-mismatch")
        calls: list[AuditCallRecord] = []
        for index, (response, artifact, pictures) in enumerate(
            zip(raw_responses, artifacts, picture_records, strict=True), start=1
        ):
            answering = response.model_identity or response.model
            if (
                response.owner_run_id != request.request_id
                or response.sha256 != artifact.sha256
                or artifact.owner_job_id != request.request_id
                or artifact.run_directory != request.output_dir
                or response.provider_id != self._provider_id
                or response.request_sha256 is None
                or response.call_id_sha256 is None
                or response.prompt_revision is None
                or response.identity_verified is not True
                or answering != model_id
                or (image_calls is not None and image_calls[index - 1].stage != response.stage)
            ):
                raise AuditExecutionError("audit-response-artifact-mismatch")
            calls.append(
                AuditCallRecord(
                    stage=response.stage,
                    prompt_revision=response.prompt_revision,
                    call_id_sha256=response.call_id_sha256,
                    request_sha256=response.request_sha256,
                    response_sha256=artifact.sha256,
                    response_artifact_relative_path=artifact.relative_path,
                    answering_model_id=answering,
                    identity_verified=True,
                    image_transfers=(
                        None if image_calls is None else image_calls[index - 1].image_transfers
                    ),
                    picture_proof=(
                        None if pictures is None else hashlib.sha256(pictures).hexdigest()
                    ),
                )
            )
        if not stage_sequence_valid(
            self._protocol,
            tuple(item.stage for item in calls),
            replan_route=0 if route_index is None else route_index,
            region_attempt=region_attempt,
        ):
            raise AuditExecutionError("audit-call-sequence-invalid")
        receipt = AuditExecutionReceiptV2(
            provider_id=cast(CloudAuditProvider, self._provider_id),
            evidence_source=cast(
                CloudAuditEvidenceSource, AUDIT_EVIDENCE_SOURCES[self._provider_id]
            ),
            request_id=request.request_id,
            source_sha256=request.source_sha256,
            original_prompt_sha256=original_prompt_sha256,
            plan_sha256=canonical_plan_sha256(plan),
            model_id=model_id,
            protocol=self._protocol,
            calls=tuple(calls),
            anchor_observation=anchor_observation,
        )
        # The receipt must say what the records stored at dispatch say, and every reply name must
        # bind its stage and position.
        if audit_receipt_view(receipt).picture_evidence != "bound":
            raise AuditExecutionError("audit-response-artifact-mismatch")
        return receipt

    def _ask(self, client: QwenClient, kind: str, **arguments: Any) -> Any:
        """One validated call; a cloud adapter is also told which call of the audit this is."""

        try:
            if self._provider_id == PROVIDER_LOCAL:
                result = client.request_validated(**arguments)
            else:
                roster = _USER_REFERENCE_CLOUD_ROSTER.get()
                if roster and kind in {STAGE_OBSERVATIONS, STAGE_EDIT_PROPOSALS, STAGE_FULL_AUDIT}:
                    arguments["user_reference_cloud_sha256s"] = roster
                if self._provider_id == PROVIDER_OPENAI:
                    arguments["generated_source"] = _GENERATED_SOURCE.get()
                result = cast(Any, client).request_validated(
                    call_kind=kind,
                    original_prompt_sha256=_ORIGINAL_PROMPT_SHA256.get(),
                    allow_cloud=_ALLOW_CLOUD.get(),
                    **arguments,
                )
            if not self._attribute_calls(kind, arguments["prompt"], result.raw_responses):
                raise QwenClientError(
                    "audit-image-attribution-mismatch",
                    "Audit image evidence is invalid.",
                    raw_responses=result.raw_responses,
                )
            return result
        except QwenClientError as error:
            if kind == STAGE_PLACEMENT and error.code not in _PLACEMENT_REPLY_FAILURES:
                record_edit_provider_failure(
                    provider=self._provider_id,
                    role="placement",
                    phase="placement",
                    reason="placement_transport_refused",
                    error=error,
                )
            raise

    def _attribute_calls(
        self, kind: str, prompt: RenderedVlmPrompt, responses: Sequence[OwnedRawResponse]
    ) -> bool:
        """Record which pictures each reply of one step saw, all of them or none.

        ``False`` when a reply does not prove its stage or its pictures. An audit that keeps no
        picture records has nothing to prove.
        """

        transfer_calls = _IMAGE_CALL_TRANSFERS.get()
        if transfer_calls is None:
            return True
        native_stage = prompt.stage if self._provider_id == PROVIDER_LOCAL else kind
        found: list[tuple[str, str, tuple[AuditImageTransfer, ...]]] = []
        for index, response in enumerate(responses):
            if response.stage != (native_stage if index == 0 else "schema_repair"):
                return False
            try:
                transfers = bind_image_transfers(
                    prompt.images if index == 0 else (), response.image_transfers
                )
            except AuditReceiptError:
                return False
            found.append((kind if index == 0 else response.stage, response.sha256, transfers))
        transfer_calls.extend(found)
        return True

    def _client_failure(
        self,
        request: CorrectionRequest,
        error: QwenClientError,
        responses: Sequence[OwnedRawResponse],
        *,
        route_index: int | None = None,
        region_attempt: int | None = None,
    ) -> AuditExecutionError:
        """Persist what was retained, capture a refused reply, and name the failure."""

        artifacts = self._persist_raw_responses_redacted(
            request,
            (*responses, *error.raw_responses),
            route_index=route_index,
            region_attempt=region_attempt,
        )
        self._capture_failure(request, error)
        validation = error.validation
        detail = (
            validation.summary()
            if error.code in _PLACEMENT_REPLY_FAILURES and hasattr(validation, "summary")
            else None
        )
        return AuditExecutionError(error.code, artifacts, detail=detail)

    def _plan_failure(
        self,
        request: CorrectionRequest,
        error: ObservationAuditError | ValidationError,
        responses: Sequence[OwnedRawResponse],
        *,
        route_index: int | None = None,
        region_attempt: int | None = None,
    ) -> AuditExecutionError:
        """The replies parsed but did not assemble into a valid plan (decision 555 capture)."""

        artifacts = self._persist_raw_responses_redacted(
            request, responses, route_index=route_index, region_attempt=region_attempt
        )
        classification = classify_audit_reply_error(error)
        if responses:
            self._save_capture(
                request, responses[-1], "observation-audit-plan-invalid", classification
            )
        return AuditExecutionError(
            "observation-audit-plan-invalid", artifacts, detail=classification.summary()
        )

    def _capture_failure(self, request: CorrectionRequest, error: QwenClientError) -> None:
        if error.code in _PLACEMENT_REPLY_FAILURES and error.raw_responses:
            validation = error.validation
            self._save_capture(
                request,
                error.raw_responses[-1],
                error.code,
                validation if hasattr(validation, "summary") else None,
            )

    def _save_capture(
        self,
        request: CorrectionRequest,
        response: OwnedRawResponse,
        failure_code: str,
        classification: Any,
    ) -> None:
        if self._failure_capture is None:
            return
        self._failure_capture.save(
            FailedAuditReply(
                content=response.content,
                sha256=response.sha256,
                provider_id=self._provider_id,
                model_id=response.model_identity or response.model,
                request_id=request.request_id,
                call_id_sha256=response.call_id_sha256,
                stage=response.stage,
                failure_code=failure_code,
                classification=classification,
            ),
            output_directory=request.output_dir,
        )

    def cancel(self, request_id: str) -> None:
        """Interrupt only the HTTP client owned by one active audit request."""

        with self._active_lock:
            client = self._active_clients.get(request_id)
        if client is not None:
            client.close()

    def _persist_raw_responses_redacted(
        self,
        request: CorrectionRequest,
        responses: Sequence[OwnedRawResponse],
        *,
        route_index: int | None = None,
        namespace: str | None = None,
        region_attempt: int | None = None,
        picture_records: Sequence[bytes | None] = (),
    ) -> tuple[ArtifactRecord, ...]:
        try:
            return self._persist_raw_responses(
                request,
                responses,
                route_index=route_index,
                namespace=namespace,
                region_attempt=region_attempt,
                picture_records=picture_records,
            )
        except AuditExecutionError:
            raise
        except (ArtifactRegistrationError, OSError, ValueError) as error:
            raise AuditExecutionError("raw-response-persistence-failed") from error

    def _require_storable_replies(
        self,
        request: CorrectionRequest,
        *,
        route_index: int | None = None,
        namespace: str | None = None,
        region_attempt: int | None = None,
    ) -> None:
        """Refuse a cloud audit before its client opens when its replies could not be stored.

        Check the receipt path bound and exercise staging and no-clobber publication at maximum
        name width in the actual response directory.
        """

        if self._provider_id == PROVIDER_LOCAL:
            return
        try:
            directory, id_prefix = self._response_namespace(
                request,
                route_index=route_index,
                namespace=namespace,
                region_attempt=region_attempt,
            )
            target = directory / longest_audit_artifact_name()
            unknown = "0" * 64
            artifact = self._reply_artifact(request, id_prefix, target, 1, unknown)
            AuditCallRecord(
                stage=STAGE_OBSERVATIONS,
                prompt_revision=STAGE_OBSERVATIONS,
                call_id_sha256=unknown,
                request_sha256=unknown,
                response_sha256=unknown,
                response_artifact_relative_path=artifact.relative_path,
                answering_model_id=self._configured_model_id or "",
                identity_verified=True,
            )
            # Preserve the checked width and extension. A leading dot is outside the reply grammar.
            probe = target.with_name(f".{target.name[1:]}")
            with self._artifacts.publication():
                created: list[Path] = []
                try:
                    self._create_response_directory(directory, created)
                    self._write_private_file_once(probe, probe.name.encode("ascii"), probe=True)
                finally:
                    for owned_directory in reversed(created):
                        with suppress(OSError):
                            owned_directory.rmdir()
        except AuditExecutionError:
            raise
        except (ArtifactRegistrationError, OSError, ValueError) as error:
            raise AuditExecutionError("raw-response-path-unavailable") from error

    def _response_namespace(
        self,
        request: CorrectionRequest,
        *,
        route_index: int | None,
        namespace: str | None,
        region_attempt: int | None,
    ) -> tuple[Path, str]:
        """The directory (not created here) and the identifier prefix of one reply namespace."""

        run_directory = self._paths.resolve(
            request.output_dir,
            approved_directories={"runs"},
        )
        response_directory = run_directory / "vlm"
        id_prefix = "vlm"
        if namespace is not None:
            # F2: one directory and identifier namespace per selection call
            # (``count-removal-<uuid hex>``, application-generated, never caller text).
            if route_index is not None or not _NAMESPACE.fullmatch(namespace):
                raise AuditExecutionError("raw-response-namespace-invalid")
            response_directory = response_directory / namespace
            id_prefix = f"vlm-c{namespace.removeprefix('count-removal-')[:16]}"
        elif region_attempt is not None:
            # B4b: a region re-plan's reply may repeat the first plan's bytes (greedy decoding),
            # so each attempt keeps its own directory and identifier namespace.
            if route_index is not None or type(region_attempt) is not int or region_attempt < 1:
                raise AuditExecutionError("raw-response-namespace-invalid")
            response_directory = response_directory / f"replan-region-{region_attempt:02d}"
            id_prefix = f"vlm-g{region_attempt}"
        elif route_index is not None:
            # Decision 287a: a re-plan's replies may repeat route 0's bytes (greedy decoding),
            # so each route keeps its own directory and identifier namespace.
            response_directory = response_directory / f"replan-{route_index:02d}"
            id_prefix = f"vlm-r{route_index}"
        return response_directory, id_prefix

    def _create_response_directory(self, response_directory: Path, created: list[Path]) -> None:
        if self._paths.resolve(response_directory, approved_directories={"runs"}) != (
            response_directory
        ):
            raise AuditExecutionError("raw-response-path-conflict")
        missing: list[Path] = []
        directory = response_directory
        while not directory.exists():
            missing.append(directory)
            directory = directory.parent
        if not directory.is_dir():
            raise NotADirectoryError(directory)
        for directory in reversed(missing):
            try:
                directory.mkdir()
            except FileExistsError:
                if not directory.is_dir():
                    raise
            else:
                created.append(directory)
        # Decision 551: check containment again after creation and before writing any files.
        if self._paths.resolve(response_directory, approved_directories={"runs"}) != (
            response_directory
        ):
            raise AuditExecutionError("raw-response-path-conflict")

    def _reply_artifact(
        self, request: CorrectionRequest, id_prefix: str, target: Path, index: int, digest: str
    ) -> ArtifactRecord:
        """The ownership record of reply ``index`` of a namespace."""

        # The registry is shared by all jobs and greedy decoding can reproduce an
        # identical reply for another job, so the ID binds the owner as well.
        owned_digest = hashlib.sha256(
            request.request_id.encode("utf-8") + b"\x00" + digest.encode("ascii")
        ).hexdigest()
        return ArtifactRecord(
            artifact_id=f"{id_prefix}-{owned_digest[:24]}-{index}",
            owner_job_id=request.request_id,
            kind=ArtifactKind.AUDIT_RECORD,
            run_directory=request.output_dir,
            relative_path=target.relative_to(self._paths.root).as_posix(),
            sha256=digest,
        )

    def _persist_raw_responses(
        self,
        request: CorrectionRequest,
        responses: Sequence[OwnedRawResponse],
        *,
        route_index: int | None = None,
        namespace: str | None = None,
        region_attempt: int | None = None,
        picture_records: Sequence[bytes | None] = (),
    ) -> tuple[ArtifactRecord, ...]:
        response_directory, id_prefix = self._response_namespace(
            request, route_index=route_index, namespace=namespace, region_attempt=region_attempt
        )
        artifacts: list[ArtifactRecord] = []
        for index, response in enumerate(responses, start=1):
            if response.owner_run_id != request.request_id:
                raise AuditExecutionError("raw-response-owner-mismatch")
            digest = hashlib.sha256(response.content.encode("utf-8")).hexdigest()
            if digest != response.sha256:
                raise AuditExecutionError("raw-response-hash-mismatch")
            target = response_directory / audit_artifact_name(response.stage, index, digest)
            artifacts.append(self._reply_artifact(request, id_prefix, target, index, digest))
        # Serialize publication across audit instances sharing the registry. Provider calls run
        # outside this section. An overlapping repeat must verify both the owner and the bytes.
        with self._artifacts.publication():
            held = {item.artifact_id: item for item in self._artifacts.for_job(request.request_id)}
            for artifact in artifacts:
                if held.get(artifact.artifact_id, artifact) != artifact:
                    raise AuditExecutionError("raw-response-path-conflict")
            self._create_response_directory(response_directory, [])
            for artifact, response in zip(artifacts, responses, strict=True):
                self._write_private_file_once(
                    self._paths.root / artifact.relative_path, response.content.encode("utf-8")
                )
                if artifact.artifact_id not in held:
                    self._artifacts.register(artifact)
            for record in picture_records:
                if record is not None:
                    name = audit_picture_record_name(hashlib.sha256(record).hexdigest())
                    self._write_private_file_once(response_directory / name, record)
        return tuple(artifacts)

    def _save_audit_diagnostics(
        self, request: CorrectionRequest, ledger: RequirementLedger, plan: AuditPlan
    ) -> None:
        """Keep the trusted ledger and the assembled plan beside the first audit's raw replies.

        Replay aids only (decision 1012-B): the replies alone cannot show which gate routed a plan
        to review. They are no receipt artifact and bind nothing, so a failed write is dropped and
        never changes the audit outcome.
        """

        try:
            directory = (
                self._paths.resolve(request.output_dir, approved_directories={"runs"}) / "vlm"
            )
            with self._artifacts.publication():
                self._create_response_directory(directory, [])
                for stem, text in (
                    ("requirement_ledger", ledger.model_dump_json()),
                    ("audit_plan", plan.model_dump_json()),
                ):
                    content = text.encode("utf-8")
                    digest = hashlib.sha256(content).hexdigest()[:16]
                    self._write_private_file_once(directory / f"{stem}-{digest}.json", content)
        except (AuditExecutionError, OSError, ValueError):
            return

    @staticmethod
    def _write_private_file_once(target: Path, content: bytes, *, probe: bool = False) -> None:
        def require_same_content() -> None:
            if (
                target.is_symlink()
                or not target.is_file()
                or hashlib.sha256(target.read_bytes()).digest() != hashlib.sha256(content).digest()
            ):
                raise AuditExecutionError("raw-response-path-conflict")

        if not probe and (target.is_symlink() or target.exists()):
            require_same_content()
            return
        partial = _staging_path(target)
        # Cleanup owns this name only after the exclusive open succeeds.
        descriptor = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            try:
                with os.fdopen(descriptor, "wb", closefd=False) as handle:
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
            finally:
                os.close(descriptor)
            # No-clobber publication (R3-STORE-1): a concurrent writer of the same name
            # may win; identical bytes are then the same response, anything else conflicts.
            if publish_no_clobber(partial, target):
                if probe:
                    target.unlink()
            elif probe:
                raise FileExistsError(target)
            else:
                require_same_content()
        finally:
            partial.unlink(missing_ok=True)


def _staging_path(target: Path) -> Path:
    """A private name beside ``target`` for the bytes that are published under it."""

    return target.with_name(f".{target.name}.{uuid4().hex}.part")


def managed_qwen_audit_service(
    resolved: ResolvedRuntimeSettings,
    *,
    renderer: VlmPromptRenderer | None = None,
    pool: QwenSupervisorPool | None = None,
    client_context_builder: ManagedClientContextBuilder | None = None,
    artifact_registry: ArtifactRegistry | None = None,
) -> QwenAuditService:
    """Compose audits with a client bound to the dynamically leased replica."""

    clients = ManagedQwenClientPool(
        resolved,
        pool=pool,
        client_context_builder=client_context_builder,
    )
    return QwenAuditService(
        paths=resolved.project_paths,
        renderer=renderer or VlmPromptRenderer(resolved.project_paths.root),
        client_context=clients.lease_factory("audit"),
        # Sprint 2 audits have no trusted ledger, so only the full-plan protocol applies.
        protocol="full_audit_plan_v06",
        artifact_registry=artifact_registry,
        backend=bound_backend(resolved.settings, "audit"),
    )
