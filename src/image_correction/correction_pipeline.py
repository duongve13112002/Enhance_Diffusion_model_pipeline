"""Dependency-injected one-round correction state machine."""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Annotated, Literal, Protocol, Self, TypedDict

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    SkipValidation,
    StrictBool,
    StrictBytes,
    StrictFloat,
    field_validator,
    model_validator,
)

from image_correction.audit_plan import Recommendation, RequirementStatus
from image_correction.auto_reference_access import AutomaticReferenceImage
from image_correction.auto_reference_evidence import (
    AutoEditAssignment,
    AutoReferenceRecord,
)
from image_correction.candidate_text import Box, ReviewedTextScope, ShadowSource, TextMarkShadow
from image_correction.composite_transport import SentEdit, plan_sent_edit
from image_correction.contracts import (
    ImageSize,
    RegistryId,
    Sha256Digest,
)
from image_correction.correction_jobs import (
    AutoReferenceHandoffBusyError,
    AutoReferenceRevokedError,
    AutoReferenceUse,
    CorrectionJobStore,
    dispatch_auto_reference_use,
    validate_auto_reference_subject,
)
from image_correction.deterministic_composite import (
    COMPOSITE_PRECALL_REFUSALS,
    CompositeCode,
    CompositeInputs,
    CompositeInterruptedError,
    CompositeProvenance,
    CompositeRefusalError,
    CompositeResize,
    PreservationStrategy,
    PreservationStrategyName,
    composite_source_facts,
    deterministic_composite,
    effective_preservation_strategy,
    feather_budget_refusal,
    route_output_color_refusal,
)
from image_correction.edit_compiler import CompiledEditorInstruction, compile_edit_instruction
from image_correction.editor_contracts import (
    MAX_MASK_IMAGE_BYTES,
    CanvasMode,
    EditorReferenceBinding,
    EditorResult,
    EditorResultStatus,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    NativeMaskBinding,
    PreservationMode,
    ReferenceInputProvenance,
    RegionBinding,
    RegionGuideBinding,
    RegionSupportKind,
    SoftMaskBinding,
    editor_support_issues,
    reference_input_manifest,
)
from image_correction.editor_placed_exterior import (
    EditorPlacedExteriorRecord,
    EditorPlacedVerification,
    is_editor_placed_request,
    judge_exterior,
)
from image_correction.editor_projection import (
    EditorTextPlan,
    UnboundPreservationError,
    bound_requirement_ids,
    direct_sentence,
    editor_preservation,
    editor_requirements,
    membership_targets,
    preservation_bindings,
    scope_preservation,
    sentence_problem,
)
from image_correction.evaluation_replay import ReviewedPlanReplay
from image_correction.global_structure_metrics import (
    GlobalStructureParameters,
    measure_global_structure,
)
from image_correction.keep_unchanged import (
    SKIP_COMPOSITE,
    SKIP_GLOBAL_EDIT,
    SKIP_REQUESTED_OFF,
    KeepUnchangedEvidence,
    KeepUnchangedLimits,
    KeepUnchangedSettings,
    StoredKeepUnchangedSettings,
    edit_delivery,
    evidence_for,
    require_opencv,
    restoration_enabled,
    restore_candidate,
)
from image_correction.masking import combine_masks
from image_correction.object_fit import ObjectFitEvidence
from image_correction.planner_attribution import (
    MAX_EDIT_PROVIDER_FAILURES,
    EditProviderFailure,
    collect_edit_provider_failures,
)
from image_correction.planning_dispatch import (
    UnplannedEditDispatch,
    unplanned_request_is_bound,
)
from image_correction.reference_dispatch import (
    EDIT_DISPATCH,
    EDIT_REFERENCE_PLAN,
    EDIT_REFERENCE_PLAN_MISMATCH,
    EditDispatch,
    EditReferencePlan,
    EditReferencePlanMismatchError,
    PlannedEditReference,
    bind_edit_media,
    validate_edit_reference_plan,
)
from image_correction.reference_downscale import (
    REFERENCE_ASPECT_DISTORTED,
    ReferenceAspectDistortedError,
    ReferenceAspectRefusalRecord,
    ReferenceCap,
    ReferenceDownscaleError,
    SentReferenceRecord,
    cap_request_references,
)
from image_correction.reference_multipass import (
    ReferencePass,
    ReferencePassExecution,
    retarget_pass_source,
)
from image_correction.reference_prompt_compiler import ROUTE_PROMPT_IDS, ReferencePromptError
from image_correction.region_scope import narrowed_plan, validated_drop, withheld_requirement_ids
from image_correction.requirement_reconciliation import (
    plan_negative_carrier_ids,
    plan_replaced_entity_ids,
)
from image_correction.result_gate import (
    BLOCK_OPTIONAL_CHECKS,
    EDITOR_PLACED_EXTERIOR_MISSING_REASON,
    EDITOR_PLACED_UNVERIFIED_REASON,
    CandidateExecutionStatus,
    EditorPlacedGateInput,
    FinalResultDecision,
    FinalResultStatus,
    OptionalCheckPolicy,
    ResultGateInput,
    apply_result_gate,
)
from image_correction.source_mark_evidence import SourceMarkGateInput, source_mark_job_sha256
from image_correction.structural_verification import GlobalStructurePixelInput
from image_correction.support_preview import EnvelopeSupportEvidence, RelationEnvelopeEvidence
from image_correction.technical_verifier import (
    TechnicalOutcome,
    TechnicalVerificationReport,
    is_editor_placed_shape,
    is_source_reuse_shape,
)
from image_correction.verification_contracts import (
    FrozenPreservationGoal,
    FrozenRequirement,
    VerificationReport,
    VerificationValidationContext,
)
from image_correction.visual_verifier import VisualVerificationUnverifiedError

_REASON_CODE = re.compile(r"^[a-z][a-z0-9_.:-]{0,127}$")
MAX_PIPELINE_REASONS = 128
# Pre-call rejection when a request's source canvas lies outside the selected route's
# configured, qualified source envelope. It is route-local, not a wire support code.
SOURCE_GEOMETRY_UNSUPPORTED = "source_geometry_unsupported"
# Pre-call rejection when a reference image exceeds the route's per-reference pixel
# budget. Like the source rule, it is route-local and lets the candidate policy advance.
REFERENCE_GEOMETRY_UNSUPPORTED = "reference_geometry_unsupported"
# Protocol-bound reason when automatic-reference authority was revoked, expired or is
# missing before, during or after a consumer call; the attempt's evidence is dropped.
AUTO_REFERENCE_AUTHORITY_REVOKED = "auto_reference_authority_revoked"


class PipelineModel(BaseModel):
    """Immutable orchestration record with no executable configuration fields."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


class SupportStatus(StrEnum):
    READY = "ready"
    NEEDS_REVIEW = "needs_review"
    CONFLICT = "conflict"
    UNSUPPORTED = "unsupported"


class PipelineStatus(StrEnum):
    NO_OP = "no_op"
    NEEDS_REVIEW = "needs_review"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    NOT_COMPLETED = "not_completed"
    PASSED_AUTOMATED_CHECKS = "passed_automated_checks"
    COMPLETED_UNVERIFIED = "completed_unverified"


class PipelineStage(StrEnum):
    PLAN = "plan"
    SUPPORT = "support"
    PREFLIGHT = "preflight"
    COMPILE = "compile"
    EDIT = "edit"
    TECHNICAL_VERIFY = "technical_verify"
    VISUAL_VERIFY = "visual_verify"
    RESULT_GATE = "result_gate"


class ReplayDisposition(StrEnum):
    NOT_PROVIDED = "not_provided"
    HIT = "hit"
    INVALIDATED = "invalidated"


# Wire names of the timed stage calls (decision 305.1).
TimedStage = Literal[
    "editor",
    "technical_verify",
    "composite_verify",
    "visual_verify",
    "whole_technical_verify",
    "whole_visual_verify",
    # The automatic reference identity judge calls of one finalization, summed.
    "identity_verify",
    # B4a: the SAM probe that finds the edits the user's mask leaves out (a masked chain).
    "region_drop",
]


class StageTiming(PipelineModel):
    """Decision 305.1: monotonic seconds of one stage call of this attempt.

    An observation for the method comparison report, bound by the result digest; it is
    never a gate input. ``outcome`` describes the call (it returned, raised, or raised a
    timeout), not the verdict.
    """

    stage: TimedStage
    seconds: StrictFloat = Field(ge=0, allow_inf_nan=False)
    outcome: Literal["completed", "failed", "timed_out"]


# The running attempt's timings; set by ``run`` and ``verify_multipass_whole`` only.
_STAGE_TIMINGS: ContextVar[list[StageTiming] | None] = ContextVar(
    "correction_stage_timings", default=None
)


class CorrectionPipelineInput(PipelineModel):
    """Trusted one-round input after plan review and support construction."""

    # Registry-minted process authority: never serialized, parsed, or replayed. Only
    # ``CorrectionPipeline._use`` reads it (a tracked structural test enforces this).
    _auto_reference_use: AutoReferenceUse | None = PrivateAttr(None)
    _reference_pass: ReferencePassExecution | None = PrivateAttr(None)
    _edit_reference_plan: EditReferencePlan | None = PrivateAttr(None)
    # EDITTEXT: the editor text plan of the authorization, or of the profile for a plan-less
    # dispatch; the request binding is rebuilt from it.
    _editor_text: EditorTextPlan | None = PrivateAttr(None)
    _text_shadow_source: ShadowSource | None = PrivateAttr(None)
    # Decision 840: the edit-time source-mark source (exact editor bytes and support mask) the
    # enforced gate reads; never serialized.
    _source_mark_source: ShadowSource | None = PrivateAttr(None)
    _text_plan_sha256: str | None = PrivateAttr(None)
    _text_regions: dict[str, Box] = PrivateAttr(default_factory=dict)

    job_id: RegistryId
    # Exactly one of the reviewed plan and the plan-less dispatch (decision 1050 path B), which
    # carries the user's own instruction and scope and is never presented as a reviewed plan.
    reviewed_plan: SkipValidation[ReviewedPlanReplay] | None
    unplanned_dispatch: SkipValidation[UnplannedEditDispatch] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    config_sha256: Sha256Digest
    support_status: SupportStatus
    support_reason_code: RegistryId | None = None
    edit_request: SkipValidation[EditRequest] | None = None
    diagnostic_support_mask_png: StrictBytes | None = Field(default=None, repr=False)
    # Decision 384: the person's edit mask, kept so a dilated composite support is clipped
    # back to it. Omitted from dumps when the job has none.
    user_mask_png: StrictBytes | None = Field(
        default=None, repr=False, exclude_if=lambda value: value is None
    )
    # R-261: combined binary protected-region mask (255 = protected), kept so dilated
    # composite supports clip against it and technical verification enforces it. Omitted
    # from dumps when the job has none so unprotected inputs keep identical digests.
    protected_mask_png: StrictBytes | None = Field(
        default=None, repr=False, exclude_if=lambda value: value is None
    )
    requirements: Annotated[tuple[FrozenRequirement, ...], Field(min_length=1, max_length=512)]
    # Protocol-bound: the goals are the distinct ``preserve_content`` texts of every edit and
    # travel into the verifier wire schema (``VerificationValidationContext``, ``ResultGateInput``,
    # ``VisualVerifierRequest``: 512 items each). A wider intake would admit a job whose terminal
    # result cannot even be constructed, so the pipeline keeps the verifier's bound.
    preservation_goals: Annotated[tuple[FrozenPreservationGoal, ...], Field(max_length=512)] = ()
    # The job policy's preservation mode and the route strategy that support assembly
    # applied; the pipeline refuses to run when either differs from its own binding.
    requested_preservation_mode: Literal["semantic", "pixel_exact"]
    keep_unchanged_requested: StrictBool | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    preservation_strategy: PreservationStrategyName
    deadline_monotonic: StrictFloat | None = None
    support_envelopes: tuple[EnvelopeSupportEvidence, ...] = ()
    support_preview_sha256: Sha256Digest | None = None
    # R3-OBJECT-FIT: one record per fitted replacement region (requested box, applied box, clip
    # reasons); omitted from dumps when empty, so an off profile keeps its bytes and digest.
    object_fit: tuple[ObjectFitEvidence, ...] = Field(
        default=(), max_length=512, exclude_if=lambda value: not value
    )
    # N055: versioned reviewed relation envelopes; omitted from dumps when empty.
    relation_envelopes: tuple[RelationEnvelopeEvidence, ...] = Field(
        default=(), max_length=1, exclude_if=lambda value: not value
    )
    # R3-A3: this route attempt's automatic references per reviewed edit, appended
    # after the edit's reviewed reference ids. Empty (and omitted) when off.
    auto_reference_assignments: tuple[AutoEditAssignment, ...] = Field(
        default=(), max_length=512, exclude_if=lambda value: not value
    )
    # E1c (decision 497): the job's user-supplied reference ids, in send order. Each is carried
    # by every kept edit ahead of its reviewed and automatic ids; omitted from dumps when the
    # job has none, so a job without them keeps its bytes and digest. No count ceiling: the job
    # intake and the route's reference limit bound it, so it follows the deployment profile.
    user_reference_ids: tuple[RegistryId, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    # B4a (decisions 375-378, 384): the reviewed edits whose own support lies wholly outside
    # the user mask, and the requirements only they served. The edit request omits both; the
    # requirements stay in ``requirements`` so the result gate cannot pass without them.
    dropped_edit_ids: tuple[RegistryId, ...] = Field(
        default=(), max_length=512, exclude_if=lambda value: not value
    )
    dropped_requirement_ids: tuple[RegistryId, ...] = Field(
        default=(), max_length=512, exclude_if=lambda value: not value
    )
    # Decision 502 (T-PLACE-NA): the job is an automatic boxes placement, minted by the
    # registry (``RegistryResolvedPlacement.automatic``). The only frozen state in which a
    # placer-not_applicable row may stay open. Off the wire when False.
    automatic_placement: StrictBool = Field(default=False, exclude_if=lambda value: not value)

    @field_validator("deadline_monotonic")
    @classmethod
    def deadline_is_finite(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("deadline must be finite")
        return value

    def _validate_unplanned_shape(self, descriptor: object) -> Self:
        """A plan-less input: ready support, the descriptor's own request and nothing else."""

        request = self.edit_request
        support = self.diagnostic_support_mask_png
        if (
            not isinstance(descriptor, UnplannedEditDispatch)
            or not isinstance(request, EditRequest)
            or support is None
            or self.support_status is not SupportStatus.READY
            or self.support_reason_code is not None
            or self.requested_preservation_mode != "semantic"
        ):
            raise ValueError("a plan-less input needs its descriptor, request and ready support")
        if (
            self.support_envelopes
            or self.support_preview_sha256 is not None
            or self.object_fit
            or self.relation_envelopes
            or self.auto_reference_assignments
            or self.dropped_edit_ids
            or self.dropped_requirement_ids
            or self.automatic_placement
        ):
            raise ValueError("a plan-less input carries no planned evidence")
        if self.user_reference_ids != tuple(item.reference_id for item in request.references):
            raise ValueError("a plan-less input names exactly the user references it sends")
        mask = self.user_mask_png
        if (None if mask is None else hashlib.sha256(mask).hexdigest()) != (
            descriptor.user_mask_sha256
        ) or (mask is not None and mask != support):
            raise ValueError("a plan-less input is limited to exactly the user's own mask")
        if self.requirements != tuple(
            FrozenRequirement(requirement_id=item.requirement_id, mandatory=True)
            for item in request.requirements
        ) or self.preservation_goals != tuple(
            FrozenPreservationGoal(preservation_id=item.preservation_id, mandatory=True)
            for item in request.preservation
        ):
            raise ValueError("a plan-less input freezes every obligation it sends")
        return self

    @model_validator(mode="after")
    def validate_frozen_input_shape(self) -> Self:
        if self.reviewed_plan is None:
            return self._validate_unplanned_shape(self.unplanned_dispatch)
        if self.unplanned_dispatch is not None:
            raise ValueError("a pipeline input holds a reviewed plan or a plan-less dispatch")
        if not isinstance(self.reviewed_plan, ReviewedPlanReplay):
            raise ValueError("reviewed_plan must be an imported ReviewedPlanReplay")
        if self.edit_request is not None and not isinstance(self.edit_request, EditRequest):
            raise ValueError("edit_request must already be validated")
        if self.config_sha256 != self.reviewed_plan.provenance.config_sha256:
            raise ValueError("pipeline config does not match reviewed replay provenance")
        if (self.support_status is SupportStatus.READY) == (self.support_reason_code is not None):
            raise ValueError("only non-ready support requires a reason code")
        requirement_ids = [item.requirement_id for item in self.requirements]
        preservation_ids = [item.preservation_id for item in self.preservation_goals]
        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("pipeline frozen requirement IDs must be unique")
        if len(preservation_ids) != len(set(preservation_ids)):
            raise ValueError("pipeline frozen preservation IDs must be unique")
        plan_requirement_ids = {item.id for item in self.reviewed_plan.plan.requirements}
        if set(requirement_ids) != plan_requirement_ids:
            raise ValueError("pipeline requirements must match the complete reviewed plan")
        plan_requirement_by_id = {item.id: item for item in self.reviewed_plan.plan.requirements}
        # T-PLACE-NA: a plan-not_applicable row may stay open (applicable, flagged) only in an
        # automatic boxes placement job; any other job freezes applicability exactly as planned.
        # Decision 562: the entity a violated negative replaces is frozen inapplicable too.
        replaced_ids = plan_replaced_entity_ids(self.reviewed_plan.plan)
        carrier_ids = plan_negative_carrier_ids(self.reviewed_plan.plan)
        if any(
            item.applicable
            != (
                (
                    plan_requirement_by_id[item.requirement_id].status
                    is not RequirementStatus.NOT_APPLICABLE
                    and item.requirement_id not in replaced_ids
                    and item.requirement_id not in carrier_ids
                )
                or item.placer_not_applicable
            )
            or (
                item.placer_not_applicable
                and (
                    not self.automatic_placement
                    or item.requirement_id in carrier_ids
                    or plan_requirement_by_id[item.requirement_id].status
                    is not RequirementStatus.NOT_APPLICABLE
                )
            )
            for item in self.requirements
        ):
            raise ValueError("pipeline applicability must match the reviewed plan")
        planned_edits = {item.id: item for item in self.reviewed_plan.plan.edits}
        assigned = [item.edit_id for item in self.auto_reference_assignments]
        if len(assigned) != len(set(assigned)) or any(
            item.edit_id not in planned_edits
            or set(item.reference_asset_ids) & set(planned_edits[item.edit_id].reference_ids)
            for item in self.auto_reference_assignments
        ):
            raise ValueError("automatic reference assignments must extend reviewed edits")
        if self.dropped_edit_ids or self.dropped_requirement_ids:
            plan = self.reviewed_plan.plan
            # The scope is a pure function of the reviewed plan: a narrowing, never an edit
            # that is not planned, and at least one planned edit stays.
            if (
                validated_drop(plan, self.dropped_edit_ids) != self.dropped_edit_ids
                or len(self.dropped_edit_ids) >= len(plan.edits)
                or withheld_requirement_ids(plan, self.dropped_edit_ids)
                != self.dropped_requirement_ids
            ):
                raise ValueError("dropped edit scope differs from the reviewed plan")
        return self


class PipelineReplayKey(PipelineModel):
    """Every identity whose change invalidates correction replay."""

    job_id: RegistryId
    prompt_sha256: Sha256Digest
    source_sha256: Sha256Digest
    plan_sha256: Sha256Digest
    prompt_revision: str = Field(min_length=1, max_length=32)
    config_sha256: Sha256Digest
    capability_id: RegistryId | None
    compiler_template_sha256: Sha256Digest | None
    support_preview_sha256: Sha256Digest | None = None
    # C07 attempt 2 (Sol F1): the support that authorized the edit. Required, so a key
    # built without it can never equal a current key and a replay cannot borrow support.
    support_identity_sha256: Sha256Digest
    keep_unchanged: StoredKeepUnchangedSettings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    keep_unchanged_global_edit: StrictBool | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    keep_unchanged_requested: StrictBool | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class CompositeRecord(PipelineModel):
    """A transparent composite final beside the immutable raw candidate it came from.

    ``raw_technical_report`` is the verifier's report on the raw editor candidate; the
    result's ``technical_report`` then describes ``final``. The provenance never claims
    that the editor preserved the outside pixels.
    """

    final: ImagePayload
    provenance: CompositeProvenance
    raw_technical_report: TechnicalVerificationReport
    # The exact support mask the final was composited through (the dilated mask when the
    # route sets ``mask_dilation_px``); it is stored as a ``support_mask`` artifact so the
    # composite can be re-verified from the store.
    support_mask_png: StrictBytes = Field(min_length=1, max_length=MAX_MASK_IMAGE_BYTES, repr=False)
    # Decision 30: the reviewed mask before dilation, stored beside the dilated one.
    reviewed_support_mask_png: StrictBytes | None = Field(
        default=None, min_length=1, max_length=MAX_MASK_IMAGE_BYTES, repr=False
    )
    # R-261: allowed dilation clip mask (user mask and/or inverted protected masks) kept so
    # durable storage can bind and re-verify protected-clipped dilated composites.
    dilation_clip_png: StrictBytes | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_MASK_IMAGE_BYTES,
        repr=False,
        exclude_if=lambda value: value is None,
    )

    @model_validator(mode="after")
    def final_matches_provenance(self) -> Self:
        if hashlib.sha256(self.support_mask_png).hexdigest() != self.provenance.support_mask_sha256:
            raise ValueError("composite support mask does not match its provenance")
        reviewed = self.reviewed_support_mask_png
        if (None if reviewed is None else hashlib.sha256(reviewed).hexdigest()) != (
            self.provenance.reviewed_support_mask_sha256
        ):
            raise ValueError("composite reviewed mask does not match its provenance")
        clip = self.dilation_clip_png
        if (None if clip is None else hashlib.sha256(clip).hexdigest()) != (
            self.provenance.dilation_clip_sha256
        ):
            raise ValueError("composite dilation clip does not match its provenance")
        descriptor = self.final.descriptor
        if (
            descriptor.role is not ImageRole.CANDIDATE
            or descriptor.media_type is not ImageMediaType.PNG
            or descriptor.sha256 != self.provenance.final_sha256
            or descriptor.byte_count != self.provenance.final_byte_count
            or (descriptor.size.width, descriptor.size.height)
            != (self.provenance.width, self.provenance.height)
        ):
            raise ValueError("composite final does not match its provenance")
        # Decision 35: a downscaled route verified the raw candidate against the sent
        # source, whose digest the provenance binds beside the reviewed source.
        raw_source_sha256 = self.provenance.sent_source_sha256 or self.provenance.source_sha256
        if (
            self.raw_technical_report.candidate_sha256 != self.provenance.raw_candidate_sha256
            or self.raw_technical_report.source_sha256 != raw_source_sha256
        ):
            raise ValueError("raw technical evidence belongs to another composite")
        return self


class CorrectionPipelineResult(PipelineModel):
    """One terminal outcome with retained raw evidence and no candidate rewriting."""

    job_id: RegistryId
    status: PipelineStatus
    terminal_stage: PipelineStage
    reason_codes: Annotated[
        tuple[RegistryId, ...], Field(min_length=1, max_length=MAX_PIPELINE_REASONS)
    ]
    replay_key: PipelineReplayKey
    replay_disposition: ReplayDisposition
    preservation_strategy: PreservationStrategyName
    effective_preservation_mode: Literal["semantic", "pixel_exact"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    preservation_mode_source: Literal["request", "deployment_default"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    candidate_review_mode: Literal["automatic", "always_review", "policy_selectable"] | None = (
        Field(default=None, exclude_if=lambda value: value is None)
    )
    # R3-AUTO-MODE: the trusted frozen registries (mandatory and applicability flags) this
    # attempt was gated against; automatic ranking reads them from the stored report.
    frozen_registries: VerificationValidationContext | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    support_envelopes: tuple[EnvelopeSupportEvidence, ...] = ()
    object_fit: tuple[ObjectFitEvidence, ...] = Field(
        default=(), max_length=512, exclude_if=lambda value: not value
    )
    relation_envelopes: tuple[RelationEnvelopeEvidence, ...] = Field(
        default=(), max_length=1, exclude_if=lambda value: not value
    )
    compiled_instruction: SkipValidation[CompiledEditorInstruction] | None = None
    editor_result: EditorResult | None = None
    # Under ``deterministic_composite`` this describes the composite final, never the raw.
    technical_report: TechnicalVerificationReport | None = None
    visual_report: VerificationReport | None = None
    final_decision: FinalResultDecision | None = None
    composite: CompositeRecord | None = None
    keep_unchanged: KeepUnchangedEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    restored_candidate: ImagePayload | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    text_scope: ReviewedTextScope | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 35 / QA P3-6: the downscaled canvas this attempt sent (or would have
    # sent), on every terminal result after the plan, not only on a composite.
    sent_resize: CompositeResize | None = None
    # R2 WP12-B2b decision 55: on a route with a reference cap, one record per reference
    # (original and sent size and digest), on every terminal result after the cap ran.
    sent_references: tuple[SentReferenceRecord, ...] = ()
    dispatched_reference_ids: tuple[RegistryId, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    dispatched_user_reference_ids: tuple[RegistryId, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    editor_dispatches: int = Field(default=0, ge=0, exclude_if=lambda value: not value)
    editor_receipts: tuple[EditDispatch, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    reference_aspect_refusal: ReferenceAspectRefusalRecord | None = None
    # R3-A3: what this route attempt did with the job's automatic references; absent
    # (and omitted) when references are off or the job has no automatic evidence.
    auto_references: AutoReferenceRecord | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # B4a: the reviewed edits left unedited because their support lies wholly outside the
    # user mask; the job can never pass while this is set. Omitted when empty.
    dropped_edit_ids: tuple[RegistryId, ...] = Field(
        default=(), max_length=512, exclude_if=lambda value: not value
    )
    # No count ceiling on the pass, verification, reference-input and round lists below: passes
    # follow the plan's edits and reference closures, and rounds the profile's
    # ``execution.max_edit_rounds`` (the request schema checks it), so the result follows them.
    multipass: tuple[CorrectionPipelineResult, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    multipass_whole_verified: bool = Field(default=False, exclude_if=lambda value: not value)
    multipass_final_verifications: tuple[CorrectionPipelineResult, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    reference_pass: ReferencePass | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    multipass_verification_reference_inputs: tuple[ReferenceInputProvenance, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    # Decision 282c: every same-editor round of this candidate, the full first round first;
    # bounded by the profile's ``execution.max_edit_rounds``, not by a source constant.
    edit_rounds: tuple[CorrectionPipelineResult, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    # Decision 301d: a batched chain pass ("pass") is composited and verified against the
    # previous candidate through its own support; the chain's whole check ("whole")
    # verifies the final against the original source over the union of every support.
    chained_support: Literal["pass", "whole"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Decision 305.1: this attempt's own stage calls (a pass, a round and the whole check
    # keep theirs in their own results); observations only, never read by a gate.
    stage_timings: tuple[StageTiming, ...] = Field(
        default=(), max_length=32, exclude_if=lambda value: not value
    )
    provider_failures: tuple[EditProviderFailure, ...] = Field(
        default=(), max_length=MAX_EDIT_PROVIDER_FAILURES, exclude_if=lambda value: not value
    )

    @model_validator(mode="after")
    def edit_rounds_are_chained(self) -> Self:
        if not self.edit_rounds:
            return self
        source = self.replay_key.source_sha256
        if self.multipass or len(self.edit_rounds) < 2:
            raise ValueError("edit rounds need two or more rounds and exclude multipass")
        previous = source
        last_index = len(self.edit_rounds) - 1
        for index, item in enumerate(self.edit_rounds):
            if item.edit_rounds or item.multipass or item.job_id != self.job_id:
                raise ValueError("edit-round evidence must be flat and job-bound")
            if item.replay_key.source_sha256 != source:
                raise ValueError("edit-round preservation source differs")
            scope = item.reference_pass
            if (scope is None) != (index == 0) or (
                scope is not None and scope.object_id != f"edit-round-{index + 1}"
            ):
                raise ValueError("edit-round scope differs from its ordinal")
            compiled = item.compiled_instruction
            if compiled is None:
                if index == 0 or item.editor_result is not None:
                    raise ValueError("edit-round compiled source is missing")
            elif compiled.images[0].descriptor.sha256 != previous:
                raise ValueError("edit-round source chain differs")
            if item.technical_report is not None and item.technical_report.source_sha256 != source:
                raise ValueError("edit-round technical preservation source differs")
            candidate = item.final_candidate
            if index < last_index:
                if candidate is None or item.status is not PipelineStatus.NOT_COMPLETED:
                    raise ValueError("an edit round continued after a terminal outcome")
                previous = candidate.descriptor.sha256
        last = self.edit_rounds[-1].final_candidate
        final = self.final_candidate
        if (final is None) != (last is None) or (
            final is not None
            and last is not None
            and final.descriptor.sha256 != last.descriptor.sha256
        ):
            raise ValueError("edit-round terminal candidate differs")
        if self.status is PipelineStatus.PASSED_AUTOMATED_CHECKS and (
            self.edit_rounds[-1].status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
            or final is None
            or self.final_decision is None
            or self.visual_report is None
            or self.visual_report.provenance.source_sha256 != source
            or self.visual_report.provenance.candidate_sha256 != final.descriptor.sha256
        ):
            raise ValueError("edit rounds cannot pass without whole-request verification")
        return self

    @model_validator(mode="after")
    def preservation_provenance_is_paired(self) -> Self:
        if (self.effective_preservation_mode is None) != (self.preservation_mode_source is None):
            raise ValueError("effective preservation mode and source must be paired")
        return self

    @field_validator("reason_codes")
    @classmethod
    def reason_codes_are_valid(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("pipeline reason codes must be unique")
        if any(not _REASON_CODE.fullmatch(item) for item in value):
            raise ValueError("pipeline reason code is invalid")
        return value

    def validate_restoration_binding(self) -> None:
        restoration = self.keep_unchanged
        if self.restored_candidate is not None and restoration is None:
            raise ValueError("restored candidate requires its evidence")
        if restoration is not None:
            raw = None if self.editor_result is None else self.editor_result.candidate
            final = self.final_candidate
            source_sha256 = (
                self.composite.provenance.source_sha256
                if self.composite is not None
                else self.replay_key.source_sha256
                if self.compiled_instruction is None
                else self.compiled_instruction.images[0].descriptor.sha256
            )
            if (
                raw is None
                or final is None
                or restoration.raw_sha256 != raw.descriptor.sha256
                or restoration.final_sha256 != final.descriptor.sha256
                or restoration.source_sha256 != source_sha256
                or hashlib.sha256(raw.data).hexdigest() != restoration.raw_sha256
                or hashlib.sha256(final.data).hexdigest() != restoration.final_sha256
                or restoration.raw_technical_report.candidate_sha256 != restoration.raw_sha256
                or restoration.settings != self.replay_key.keep_unchanged
                or restoration.global_edit != self.replay_key.keep_unchanged_global_edit
                or restoration.requested != self.replay_key.keep_unchanged_requested
                or (
                    self.technical_report is not None
                    and self.technical_report.candidate_sha256 != restoration.final_sha256
                )
                or (self.restored_candidate is not None and self.composite is not None)
                or (
                    # The record names the composite exactly when one was delivered.
                    (restoration.skip_reason == SKIP_COMPOSITE) != (self.composite is not None)
                )
                or edit_delivery(
                    composite_route=self.preservation_strategy
                    is PreservationStrategyName.DETERMINISTIC_COMPOSITE,
                    has_user_mask=restoration.user_mask_sha256 is not None,
                    whole_picture=self.composite is None,
                    requested=restoration.requested,
                ).refusal
                is not None
                or (
                    restoration.blocking_reasons
                    and self.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
                )
            ):
                raise ValueError("restoration evidence differs from candidate or verdict")

    @model_validator(mode="after")
    def terminal_evidence_is_consistent(self) -> Self:
        self.validate_restoration_binding()
        if self.chained_support == "whole" and (
            self.technical_report is None
            or self.technical_report.source_sha256 != self.replay_key.source_sha256
        ):
            raise ValueError("whole chain verification must compare with the original source")
        if self.multipass:
            previous = self.replay_key.source_sha256
            # All passes of one chain share one support mode; the chain result names it.
            chained = {result.chained_support for result in self.multipass}
            if chained == {None}:
                if self.chained_support is not None:
                    raise ValueError("multipass chained support differs between passes")
            elif chained != {"pass"} or self.chained_support is None:
                raise ValueError("multipass chained support differs between passes")
            original_reference_hashes: list[tuple[str, str]] = []
            for result in self.multipass:
                pass_source = previous
                if result.multipass or result.job_id != self.job_id:
                    raise ValueError("multipass evidence must be flat and job-bound")
                if result.replay_key.source_sha256 != self.replay_key.source_sha256:
                    raise ValueError("multipass preservation source differs")
                compiled = result.compiled_instruction
                originals = {
                    item.reference_id: item.original_sha256 for item in result.sent_references
                }
                if compiled is not None:
                    original_reference_hashes.extend(
                        (
                            item.label.removeprefix("REFERENCE:"),
                            originals.get(
                                item.label.removeprefix("REFERENCE:"), item.descriptor.sha256
                            ),
                        )
                        for item in compiled.images
                        if item.label.startswith("REFERENCE:")
                    )
                if compiled is not None and compiled.images[0].descriptor.sha256 != previous:
                    raise ValueError("multipass source chain differs")
                if result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS and (
                    result.reference_pass is None
                    or result.editor_result is None
                    or result.editor_result.provenance is None
                    or compiled is None
                ):
                    raise ValueError("multipass raw provenance or object scope missing")
                if (
                    result.reference_pass is not None
                    and result.editor_result is not None
                    and (
                        result.editor_result.provenance is not None
                        and bool(result.editor_result.provenance.reference_inputs)
                        and tuple(
                            item.reference_id
                            for item in result.editor_result.provenance.reference_inputs
                        )
                        != result.reference_pass.reference_ids
                    )
                ):
                    raise ValueError("multipass reference manifest differs from its object scope")
                if (
                    result.reference_pass is not None
                    and compiled is not None
                    and tuple(
                        item.label.removeprefix("REFERENCE:")
                        for item in compiled.images
                        if item.label.startswith("REFERENCE:")
                    )
                    != result.reference_pass.reference_ids
                ):
                    raise ValueError("multipass compiled reference scope differs")
                raw_provenance = (
                    None if result.editor_result is None else result.editor_result.provenance
                )
                if (
                    raw_provenance is not None
                    and raw_provenance.source_sha256 is not None
                    and raw_provenance.source_sha256 != previous
                ):
                    raise ValueError("multipass raw source provenance differs")
                candidate = result.final_candidate
                if candidate is not None:
                    previous = candidate.descriptor.sha256
                if result.technical_report is not None and (
                    result.technical_report.source_sha256
                    != (
                        pass_source
                        if result.chained_support == "pass"
                        else self.replay_key.source_sha256
                    )
                ):
                    raise ValueError("multipass technical preservation source differs")
            if (
                self.final_candidate is not None
                and self.final_candidate.descriptor.sha256 != previous
            ):
                raise ValueError("multipass terminal candidate differs")
            if self.status is PipelineStatus.PASSED_AUTOMATED_CHECKS and (
                not self.multipass_whole_verified
                or len(self.multipass_final_verifications) != len(self.multipass)
                or (
                    self.chained_support is not None
                    and (
                        self.chained_support != "whole"
                        or any(
                            item.chained_support != "whole"
                            for item in self.multipass_final_verifications
                        )
                    )
                )
                or any(
                    item.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
                    and not _re_edited(item, later)
                    for item, later in zip(self.multipass, (*self.multipass[1:], None), strict=True)
                )
                or any(
                    item.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
                    or item.final_candidate is None
                    or item.final_candidate.descriptor.sha256 != previous
                    or item.visual_report is None
                    or item.visual_report.provenance.source_sha256 != self.replay_key.source_sha256
                    for item in self.multipass_final_verifications
                )
                or any(
                    tuple(
                        (item.reference_id, item.sha256)
                        for item in checked.multipass_verification_reference_inputs
                    )
                    != tuple(dict(original_reference_hashes).items())
                    for checked in self.multipass_final_verifications
                )
            ):
                raise ValueError("multipass cannot pass without every pass and whole verification")
        if self.compiled_instruction is not None and not isinstance(
            self.compiled_instruction, CompiledEditorInstruction
        ):
            raise ValueError("compiled instruction has an invalid type")
        raw_candidate = None if self.editor_result is None else self.editor_result.candidate
        if self.composite is not None:
            if self.preservation_strategy is not PreservationStrategyName.DETERMINISTIC_COMPOSITE:
                raise ValueError("a composite final requires the deterministic_composite strategy")
            # A chained pass composites onto the previous candidate, its compiled source.
            composite_source = (
                self.replay_key.source_sha256
                if self.chained_support is None
                else None
                if self.compiled_instruction is None
                else self.compiled_instruction.images[0].descriptor.sha256
            )
            if (
                raw_candidate is None
                or raw_candidate.descriptor.sha256 != self.composite.provenance.raw_candidate_sha256
                or self.composite.provenance.source_sha256 != composite_source
            ):
                raise ValueError("composite provenance belongs to another candidate")
            if (
                self.technical_report is None
                or self.technical_report.candidate_sha256 != self.composite.provenance.final_sha256
            ):
                raise ValueError("technical evidence belongs to another candidate")
        elif (
            self.final_candidate is not None
            and self.technical_report is not None
            and self.technical_report.candidate_sha256 != self.final_candidate.descriptor.sha256
        ):
            raise ValueError("technical evidence belongs to another candidate")
        if self.final_decision is not None and self.technical_report is None:
            raise ValueError("a final gate decision requires technical evidence")
        if self.sent_resize is not None:
            if self.preservation_strategy is not PreservationStrategyName.DETERMINISTIC_COMPOSITE:
                raise ValueError("a sent resize requires the deterministic_composite strategy")
            provenance = None if self.composite is None else self.composite.provenance
            if provenance is not None and (
                provenance.sent_source_sha256 != self.sent_resize.sent_source_sha256
                or provenance.sent_width != self.sent_resize.sent_width
                or provenance.sent_height != self.sent_resize.sent_height
                or provenance.source_resample != self.sent_resize.source_resample
            ):
                raise ValueError("the sent resize belongs to another composite")
        if self.sent_references and self.compiled_instruction is not None:
            compiled_references = [
                entry.descriptor.sha256
                for entry in self.compiled_instruction.images
                if entry.label.startswith("REFERENCE:")
            ]
            if compiled_references != [item.sent_sha256 for item in self.sent_references]:
                raise ValueError("sent references belong to another compiled request")
        if (REFERENCE_ASPECT_DISTORTED in self.reason_codes) != (
            self.reference_aspect_refusal is not None
        ):
            raise ValueError("reference aspect refusal does not match the reason code")
        if self.reference_aspect_refusal is not None and (
            self.status is not PipelineStatus.UNSUPPORTED
            or self.terminal_stage is not PipelineStage.PREFLIGHT
            or REFERENCE_ASPECT_DISTORTED not in self.reason_codes
            or self.sent_references
        ):
            raise ValueError("reference aspect refusal does not match the preflight outcome")
        record = self.auto_references
        if record is not None and record.cap_reasons:
            # A recorded automatic-reference gap never passes (ATK-FAIL-01/04, ID-09).
            if self.status is PipelineStatus.PASSED_AUTOMATED_CHECKS:
                raise ValueError("an automatic-reference gap cannot pass")
            if self.status is PipelineStatus.NEEDS_REVIEW and not set(record.cap_reasons).issubset(
                self.reason_codes
            ):
                raise ValueError("an automatic-reference cap must name its reason")
        return self

    @property
    def final_candidate(self) -> ImagePayload | None:
        if self.composite is not None:
            return self.composite.final
        if self.restored_candidate is not None:
            return self.restored_candidate
        candidate = None if self.editor_result is None else self.editor_result.candidate
        if candidate is None and self.multipass:
            return next(
                (
                    item.final_candidate
                    for item in reversed(self.multipass)
                    if item.final_candidate is not None
                ),
                None,
            )
        return candidate


def _re_edited(item: CorrectionPipelineResult, later: CorrectionPipelineResult | None) -> bool:
    """Whether a failed pass (either multipass mode) was re-edited by the next entry (282c).

    The chain validator already binds the next entry's source to this candidate; the last
    entry of each object scope must still pass on its own.
    """

    return (
        later is not None
        and item.status is PipelineStatus.NOT_COMPLETED
        and item.final_candidate is not None
        and item.reference_pass is not None
        and later.reference_pass is not None
        and later.reference_pass.object_id == item.reference_pass.object_id
    )


def _with_sent_references(
    result: CorrectionPipelineResult,
    records: tuple[SentReferenceRecord, ...],
    dispatched: Sequence[EditDispatch] = (),
) -> CorrectionPipelineResult:
    """Attach the reference-cap records to a terminal result that lacks them."""

    if (not records or result.sent_references) and not dispatched:
        return result
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    # Construction re-runs every validator, including the compiled-manifest binding.
    return CorrectionPipelineResult(
        **{
            **fields,
            "sent_references": result.sent_references or records,
            "dispatched_reference_ids": (
                tuple(
                    dict.fromkeys(item.image_id for call in dispatched for item in call.automatic)
                )
                or result.dispatched_reference_ids
            ),
            "dispatched_user_reference_ids": (
                tuple(dict.fromkeys(item.image_id for call in dispatched for item in call.user))
                or result.dispatched_user_reference_ids
            ),
            "editor_dispatches": len(dispatched) or result.editor_dispatches,
            "editor_receipts": tuple(dispatched) or result.editor_receipts,
        }
    )


def _with_sent_resize(
    result: CorrectionPipelineResult, sent: SentEdit | None
) -> CorrectionPipelineResult:
    """Attach the planned resize record to a terminal result that lacks it."""

    if sent is None or sent.resize is None or result.sent_resize is not None:
        return result
    fields = {name: getattr(result, name) for name in CorrectionPipelineResult.model_fields}
    # Construction re-runs every validator, including the composite binding above.
    return CorrectionPipelineResult(**{**fields, "sent_resize": sent.resize})


_WHOLE_STAGES = frozenset({"whole_technical_verify", "whole_visual_verify"})


def attempt_stage_timings(
    result: CorrectionPipelineResult,
) -> tuple[tuple[str, StageTiming], ...]:
    """Every stage call of one candidate attempt exactly once, with its scope.

    Scopes: ``attempt`` (single run), ``pass-N`` / ``round-N`` (a batched pass or an edit
    round, nested with ``/``), ``whole`` (the chain's whole check) and ``final-N`` (the
    identity judgement of pass N against the chain's final). A chain's own result copies
    its terminal pass, round, whole check or final verification, so it contributes only the
    whole-check stages, which no pass or round run makes; each final verification copies
    the whole check, so only its own ``identity_verify`` stage is read. The B4a region-drop
    probe runs once before the chain and is read from the chain's result with scope ``probe``.
    """

    probe = tuple(("probe", item) for item in result.stage_timings if item.stage == "region_drop")
    return (*probe, *_attempt_stage_timings(result))


def _attempt_stage_timings(
    result: CorrectionPipelineResult,
) -> tuple[tuple[str, StageTiming], ...]:
    if result.multipass:
        name, children = "pass", result.multipass
    elif result.edit_rounds:
        name, children = "round", result.edit_rounds
    else:
        return tuple(
            ("attempt", item) for item in result.stage_timings if item.stage != "region_drop"
        )
    nested = (
        (f"{name}-{index}" if scope == "attempt" else f"{name}-{index}/{scope}", item)
        for index, child in enumerate(children, start=1)
        for scope, item in _attempt_stage_timings(child)
    )
    whole = (("whole", item) for item in result.stage_timings if item.stage in _WHOLE_STAGES)
    finals = (
        (f"final-{index}", item)
        for index, checked in enumerate(result.multipass_final_verifications, start=1)
        for item in checked.stage_timings
        if item.stage == "identity_verify"
    )
    return (*nested, *whole, *finals)


class PipelineReplayRecord(PipelineModel):
    key: PipelineReplayKey
    result: SkipValidation[CorrectionPipelineResult]

    @model_validator(mode="after")
    def record_matches_result(self) -> Self:
        if not isinstance(self.result, CorrectionPipelineResult):
            raise ValueError("replay result must be a CorrectionPipelineResult")
        if self.result.replay_key != self.key or self.result.job_id != self.key.job_id:
            raise ValueError("replay record key does not match its result")
        if self.key.keep_unchanged is not None:
            self.result.validate_restoration_binding()
            if self.result.final_decision is not None and self.result.keep_unchanged is None:
                raise ValueError("replay lacks its restoration evidence")
        return self


class EditorExecutor(Protocol):
    def __call__(
        self,
        request: EditRequest,
        instruction: CompiledEditorInstruction,
    ) -> EditorResult: ...


class CapabilityPreflight(Protocol):
    def __call__(self, request: EditRequest) -> tuple[str, ...]: ...


@dataclass(frozen=True, slots=True)
class SourceGeometryBounds:
    """One route's configured source-canvas envelope, checked before any editor call.

    ``max_reference_pixels`` optionally bounds each reference image's pixel count for
    routes whose transport refuses larger inputs; ``None`` leaves references unchecked.
    """

    min_side: int
    max_side: int
    max_pixels: int
    size_multiple: int
    max_reference_pixels: int | None = None

    def __post_init__(self) -> None:
        values = (self.min_side, self.max_side, self.max_pixels, self.size_multiple)
        if any(type(value) is not int or value < 1 for value in values):
            raise ValueError("route source geometry bounds must be positive integers")
        if self.min_side > self.max_side or self.max_pixels < self.min_side**2:
            raise ValueError("route source geometry bounds are contradictory")
        if self.max_reference_pixels is not None and (
            type(self.max_reference_pixels) is not int or self.max_reference_pixels < 1
        ):
            raise ValueError("route reference pixel bound must be a positive integer")

    def admits_reference(self, width: int, height: int) -> bool:
        return self.max_reference_pixels is None or width * height <= self.max_reference_pixels

    def admits(self, width: int, height: int) -> bool:
        return (
            min(width, height) >= self.min_side
            and max(width, height) <= self.max_side
            and width * height <= self.max_pixels
            and width % self.size_multiple == 0
            and height % self.size_multiple == 0
        )


def route_size_multiple(bounds: SourceGeometryBounds | None) -> int:
    """Return the route's source size multiple; a route without an envelope has none.

    Without a configured source envelope every size is admissible, so the multiple is
    the identity 1 (protocol-bound). Every route derives it here, never from a literal.
    """

    if bounds is None:
        return 1
    if not isinstance(bounds, SourceGeometryBounds):
        raise TypeError("route source geometry bounds are invalid")
    return bounds.size_multiple


@dataclass(frozen=True, slots=True)
class _RouteCapabilityPreflight:
    source_geometry: SourceGeometryBounds | None

    def __call__(self, request: EditRequest) -> tuple[str, ...]:
        issues = _contract_preflight(request)
        size = request.source.descriptor.size
        if self.source_geometry is not None and not self.source_geometry.admits(
            size.width, size.height
        ):
            issues = (*issues, SOURCE_GEOMETRY_UNSUPPORTED)
        if self.source_geometry is not None and any(
            not self.source_geometry.admits_reference(
                reference.image.descriptor.size.width,
                reference.image.descriptor.size.height,
            )
            for reference in request.references
        ):
            issues = (*issues, REFERENCE_GEOMETRY_UNSUPPORTED)
        return issues


def route_capability_preflight(bounds: SourceGeometryBounds | None) -> CapabilityPreflight:
    """Return the contract preflight plus the route's source-geometry envelope, if known."""

    if bounds is not None and not isinstance(bounds, SourceGeometryBounds):
        raise TypeError("route source geometry bounds are invalid")
    return _RouteCapabilityPreflight(bounds)


class TechnicalVerifier(Protocol):
    """Verify the raw candidate, or with ``final_candidate`` a composite final.

    Composite-final keywords apply only under ``deterministic_composite``; the final
    is then checked against ``composite_support_mask_png`` with zero outside tolerance.
    ``raw_support_mask_png`` is passed only when the route dilated the mask or
    downscaled the canvas (decisions 30 and 35): the raw candidate is then checked
    against that sent-canvas mask instead of the reviewed one.
    Native multi-pass routes receive ``diagnostic_support_mask_png`` for the cumulative
    edit footprint; it does not assert composite preservation.
    """

    def __call__(
        self,
        request: EditRequest,
        result: EditorResult,
        *,
        final_candidate: ImagePayload | None = None,
        composite_support_mask_png: bytes | None = None,
        raw_support_mask_png: bytes | None = None,
        diagnostic_support_mask_png: bytes | None = None,
        postprocessed_candidate: ImagePayload | None = None,
    ) -> TechnicalVerificationReport: ...


class VisualVerifier(Protocol):
    """Judge the raw candidate, or with ``final_candidate`` the composite final."""

    def __call__(
        self,
        request: EditRequest,
        result: EditorResult,
        technical: TechnicalVerificationReport,
        *,
        final_candidate: ImagePayload | None = None,
        pending_requirement_ids: frozenset[str] = frozenset(),
        verification_suffix: str = "",
        verification_reference_inputs: tuple[EditorReferenceBinding, ...] | None = None,
        verification_region_inputs: tuple[RegionBinding, ...] | None = None,
        deadline_monotonic: float | None = None,
        withheld_requirement_ids: tuple[str, ...] = (),
        withheld_preservation_ids: tuple[str, ...] = (),
        placer_not_applicable_ids: frozenset[str] = frozenset(),
    ) -> VerificationReport | None: ...


class ResultGate(Protocol):
    def __call__(self, gate_input: ResultGateInput) -> FinalResultDecision: ...


class InstructionCompiler(Protocol):
    def __call__(self, request: EditRequest) -> CompiledEditorInstruction: ...


class CorrectionPipeline:
    """Execute at most one editor call and preserve every explicit stop path."""

    def __init__(
        self,
        *,
        editor: EditorExecutor,
        technical_verifier: TechnicalVerifier,
        visual_verifier: VisualVerifier,
        preservation: PreservationStrategy,
        capability_preflight: CapabilityPreflight | None = None,
        compiler: InstructionCompiler = compile_edit_instruction,
        result_gate: ResultGate = apply_result_gate,
        monotonic: Callable[[], float] = time.monotonic,
        cancel_requested: Callable[[], bool] = lambda: False,
        size_multiple: int = 1,
        reference_cap: ReferenceCap | None = None,
        reference_transfer_at_editor: bool = False,
        auto_reference_store: CorrectionJobStore | None = None,
        editor_placed: EditorPlacedVerification | None = None,
        optional_policy: OptionalCheckPolicy = BLOCK_OPTIONAL_CHECKS,
        global_structure: GlobalStructureParameters | None = None,
        global_structure_decides: bool = False,
        timing_clock: Callable[[], float] = time.monotonic,
        text_mark_shadow: TextMarkShadow | None = None,
        source_geometry: SourceGeometryBounds | None = None,
        keep_unchanged: KeepUnchangedLimits | None = None,
    ) -> None:
        if not isinstance(preservation, PreservationStrategy):
            raise TypeError("preservation must be an explicit PreservationStrategy")
        if editor_placed is not None and not isinstance(editor_placed, EditorPlacedVerification):
            raise TypeError("editor-placed verification must be an EditorPlacedVerification")
        if type(optional_policy) is not OptionalCheckPolicy:
            raise TypeError("optional check policy must be an OptionalCheckPolicy")
        if global_structure is not None and type(global_structure) is not GlobalStructureParameters:
            raise TypeError("global structure parameters must be GlobalStructureParameters")
        if type(global_structure_decides) is not bool:
            raise TypeError("global structure decides flag must be a bool")
        if global_structure_decides and global_structure is None:
            raise ValueError("a deciding pixel check needs its global structure parameters")
        if type(size_multiple) is not int or size_multiple < 1:
            raise ValueError("route size multiple must be a positive integer")
        if reference_cap is not None and not isinstance(reference_cap, ReferenceCap):
            raise TypeError("reference cap must be a ReferenceCap")
        if auto_reference_store is not None and not isinstance(
            auto_reference_store, CorrectionJobStore
        ):
            raise TypeError("automatic reference consuming store is invalid")
        if source_geometry is not None and not isinstance(source_geometry, SourceGeometryBounds):
            raise TypeError("route source geometry bounds are invalid")
        preflight_geometry = getattr(capability_preflight, "source_geometry", None)
        if preflight_geometry is not None and not isinstance(
            preflight_geometry, SourceGeometryBounds
        ):
            raise TypeError("route source geometry bounds are invalid")
        if (
            source_geometry is not None
            and preflight_geometry is not None
            and source_geometry != preflight_geometry
        ):
            raise ValueError("route source geometry bounds conflict")
        resolved_source_geometry = (
            source_geometry if source_geometry is not None else preflight_geometry
        )
        self._preservation = preservation
        if keep_unchanged is not None:
            require_opencv(keep_unchanged.settings, setting_path="keep_unchanged.enabled")
        self._keep_unchanged = keep_unchanged
        # Decision 55: the route's per-reference pixel cap, applied before transport.
        self._reference_cap = reference_cap
        self._reference_transfer_at_editor = reference_transfer_at_editor
        self._source_geometry: SourceGeometryBounds | None = resolved_source_geometry
        # The route's source size multiple; a downscale rounds to it.
        self._size_multiple = (
            resolved_source_geometry.size_multiple
            if resolved_source_geometry is not None and size_multiple == 1
            else size_multiple
        )
        self._editor = editor
        self._technical_verifier = technical_verifier
        self._visual_verifier = visual_verifier
        self._preflight = capability_preflight or _contract_preflight
        self._compiler = compiler
        self._result_gate = result_gate
        self._monotonic = monotonic
        self._cancel_requested = cancel_requested
        # Trusted route dependency, independent of replaceable request/token fields.
        self._auto_reference_store = auto_reference_store
        # Decision 291a: the route's editor-placed pass policy; None refuses such plans.
        self._editor_placed = editor_placed
        # Decision 319(3): how an optional check that did not come out clean weighs.
        self._optional_policy = optional_policy
        # R-028 (decision 512): the profile's pixel structure thresholds. Absent means a global
        # edit gathers no pixel evidence, so the coordinator can never auto-pass it.
        self._global_structure = global_structure
        # True only when the profile selects ``structure_verified``: then a pixel verdict joins the
        # structural verdict; otherwise it is recorded in the receipt and changes no outcome.
        self._global_structure_decides = global_structure_decides
        # Decision 305.1: stage durations only; separate from the deadline clock above.
        self._timing_clock = timing_clock
        self._text_mark_shadow = text_mark_shadow

    @contextmanager
    def _timed(self, stage: TimedStage) -> Iterator[None]:
        """Record one stage call's duration and outcome; never changes the call's result.

        A clock reading that gives no finite non-negative duration records nothing.
        """

        timings = _STAGE_TIMINGS.get()
        started = self._timing_clock()
        outcome: Literal["completed", "failed", "timed_out"] = "failed"
        try:
            yield
            outcome = "completed"
        except TimeoutError:
            outcome = "timed_out"
            raise
        finally:
            seconds = _stage_seconds(started, self._timing_clock())
            if timings is not None and seconds is not None:
                timings.append(StageTiming(stage=stage, seconds=seconds, outcome=outcome))

    def _use[**P, T](
        self,
        work: CorrectionPipelineInput,
        consumer: Callable[P, T],
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> T:
        """The only path by which a request that may carry reference bytes reaches a call.

        Every injected consumer and every library function that reads reference bytes
        runs here: with automatic references, under the registry-minted use lease with
        authority checked before and after the call (``AutoReferenceUse.dispatch``);
        without them, unchanged. ``AutoReferenceRevokedError`` reaches the caller, which
        drops that stage's evidence and reports ``auto_reference_authority_revoked``.
        """

        if work.auto_reference_assignments or work._auto_reference_use is not None:
            validate_auto_reference_subject(
                work._auto_reference_use, work.job_id, self._auto_reference_store
            )
            assert work._auto_reference_use is not None
            issuer = work._auto_reference_use._registry()
            for value in (*args, *kwargs.values()):
                if isinstance(value, EditRequest):
                    issuer.validate_auto_reference_request(work._auto_reference_use, value)
        return dispatch_auto_reference_use(
            work._auto_reference_use,
            bool(work.auto_reference_assignments),
            consumer,
            *args,
            **kwargs,
        )

    def run(
        self,
        work: CorrectionPipelineInput,
        *,
        replay: PipelineReplayRecord | None = None,
    ) -> CorrectionPipelineResult:
        """Run a reviewed request synchronously with checks between every stage."""

        token = _STAGE_TIMINGS.set([])
        try:
            with collect_edit_provider_failures() as failures:
                result = self._run(work, replay=replay)
            if failures:
                return result.model_copy(update={"provider_failures": tuple(failures)})
            return result
        finally:
            _STAGE_TIMINGS.reset(token)

    def _run(
        self,
        work: CorrectionPipelineInput,
        *,
        replay: PipelineReplayRecord | None,
    ) -> CorrectionPipelineResult:
        if not isinstance(work, CorrectionPipelineInput):
            raise TypeError("work must be a CorrectionPipelineInput")
        if replay is not None and not isinstance(replay, PipelineReplayRecord):
            raise TypeError("replay must be a PipelineReplayRecord")
        disposition = (
            ReplayDisposition.NOT_PROVIDED if replay is None else ReplayDisposition.INVALIDATED
        )
        base_key = _replay_key(work)
        stop = self._stop_result(work, base_key, PipelineStage.PLAN, disposition)
        if stop is not None:
            return stop

        # A plan-less dispatch has no recommendation; its one request is all it can run.
        recommendation = (
            None if work.reviewed_plan is None else work.reviewed_plan.plan.recommendation
        )
        if recommendation is Recommendation.UNCHANGED:
            hit = _replay_hit(replay, base_key)
            if hit is not None:
                return hit
            return _result(
                work,
                PipelineStatus.NO_OP,
                PipelineStage.PLAN,
                ("reviewed_plan_no_op",),
                base_key,
                disposition,
            )
        if recommendation is Recommendation.REVIEW:
            return _result(
                work,
                PipelineStatus.NEEDS_REVIEW,
                PipelineStage.PLAN,
                ("reviewed_plan_requires_review",),
                base_key,
                disposition,
            )
        if work.support_status is not SupportStatus.READY:
            status = (
                PipelineStatus.UNSUPPORTED
                if work.support_status is SupportStatus.UNSUPPORTED
                else PipelineStatus.NEEDS_REVIEW
            )
            assert work.support_reason_code is not None
            return _result(
                work,
                status,
                PipelineStage.SUPPORT,
                (work.support_reason_code,),
                base_key,
                disposition,
            )
        request = work.edit_request
        if request is None:
            return _result(
                work,
                PipelineStatus.NEEDS_REVIEW,
                PipelineStage.SUPPORT,
                ("edit_support_missing",),
                base_key,
                disposition,
            )
        binding_problem = _request_binding_problem(
            work, request
        ) or self._preservation_binding_problem(work, request)
        if binding_problem is not None:
            return _result(
                work,
                PipelineStatus.FAILED,
                PipelineStage.PREFLIGHT,
                (binding_problem,),
                base_key,
                disposition,
            )
        editor_placed_refusal = self._editor_placed_refusal(work, request)
        if editor_placed_refusal is not None:
            status, reason = editor_placed_refusal
            return _result(work, status, PipelineStage.PREFLIGHT, (reason,), base_key, disposition)
        # A global edit changes the whole canvas, so it keeps the raw candidate and its
        # semantic preservation even on a composite route (user decision, WP11).
        composite_route, choice_refusal = edit_delivery(
            composite_route=self._preservation.is_composite,
            has_user_mask=work.user_mask_png is not None,
            whole_picture=_is_global_edit(request),
            requested=work.keep_unchanged_requested,
            override_refused=self._keep_unchanged is not None
            and self._keep_unchanged.settings.request_override != "allow",
        )
        if choice_refusal is not None:
            return _result(
                work,
                PipelineStatus.UNSUPPORTED,
                PipelineStage.PREFLIGHT,
                (choice_refusal,),
                base_key,
                disposition,
            )
        if (
            self._preservation.is_composite
            and not composite_route
            and _exceeds_resolution(request, self._preservation.max_resolution)
        ):
            # A raw global candidate cannot be restored to the source canvas exactly.
            return _result(
                work,
                PipelineStatus.UNSUPPORTED,
                PipelineStage.PREFLIGHT,
                (CompositeCode.RESOLUTION_UNSUPPORTED.value,),
                base_key,
                disposition,
            )
        # Decision 35: a downscaling route is preflighted on the canvas it actually sends.
        defer_preflight = composite_route and (
            self._preservation.max_resolution is not None
            or (
                self._source_geometry is not None
                and self._preservation.source_resample is not None
                and self._preservation.restore_resample is not None
            )
        )
        if not defer_preflight and work._edit_reference_plan is None:
            refused = self._preflight_result(work, request, base_key, disposition)
            if refused is not None:
                return refused
        composite_mask: bytes | None = None
        sent: SentEdit | None = None
        if composite_route:
            precall = self._composite_precall(work, request)
            if isinstance(precall, tuple):
                status, reason = precall
                return _result(
                    work,
                    status,
                    PipelineStage.PREFLIGHT,
                    (reason,),
                    base_key,
                    disposition,
                )
            composite_mask = precall
            planned = self._plan_sent_edit(work, request, composite_mask, base_key, disposition)
            if isinstance(planned, CorrectionPipelineResult):
                return planned
            sent = planned
        return _with_sent_resize(
            self._run_sent(
                work,
                request,
                sent,
                composite_mask,
                base_key,
                disposition,
                replay,
                defer_preflight=defer_preflight,
            ),
            sent,
        )

    def _run_sent(
        self,
        work: CorrectionPipelineInput,
        request: EditRequest,
        sent: SentEdit | None,
        composite_mask: bytes | None,
        base_key: PipelineReplayKey,
        disposition: ReplayDisposition,
        replay: PipelineReplayRecord | None,
        *,
        defer_preflight: bool,
    ) -> CorrectionPipelineResult:
        """Run the planned request: deferred preflight, reference cap, then the edit."""

        reviewed_request = request
        if sent is not None:
            request = sent.request
        if defer_preflight and work._edit_reference_plan is None:
            refused = self._preflight_result(work, request, base_key, disposition)
            if refused is not None:
                return refused
        execution = work._reference_pass
        if execution is not None:
            if sent is not None and sent.resize is not None:
                return _result(
                    work,
                    PipelineStatus.UNSUPPORTED,
                    PipelineStage.PREFLIGHT,
                    ("multipass_resize_unqualified",),
                    base_key,
                    disposition,
                )
            actual_request = retarget_pass_source(request, execution.previous_source, execution)
            capped = self._cap_references(work, actual_request, base_key, disposition)
            if execution.own_support:
                # Decision 301d: the pass is composited and verified against the previous
                # candidate through its own support only, never a cumulative mask; every
                # requirement stays for the gate, where pending ones are not applicable.
                request = retarget_pass_source(request, execution.previous_source)
                reviewed_request = retarget_pass_source(reviewed_request, execution.previous_source)
            masks = (
                ()
                if execution.own_support
                else (
                    *execution.prior_support_masks,
                    *(
                        (composite_mask,)
                        if composite_mask is not None
                        else (work.diagnostic_support_mask_png,)
                        if work.diagnostic_support_mask_png
                        else ()
                    ),
                )
            )
            if masks:
                size = reviewed_request.source.descriptor.size
                cumulative = combine_masks(masks, width=size.width, height=size.height).png
                composite_mask = cumulative
                if sent is not None:
                    sent = replace(
                        sent, support_mask_png=cumulative, sent_support_mask_png=cumulative
                    )
        else:
            actual_request = request
            capped = self._cap_references(work, request, base_key, disposition)
        if isinstance(capped, CorrectionPipelineResult):
            return capped
        edit_request, sent_references, matched_references = capped
        if work._edit_reference_plan is not None:
            refused = self._preflight_result(work, edit_request, base_key, disposition)
            if refused is not None:
                return refused
        dispatched: list[EditDispatch] = []
        shadow = self._text_mark_shadow if replay is None else None
        source = work._text_shadow_source
        if shadow is not None and not self._cancel_requested():
            # Use only a support mask in the actual editor source frame. An absent or
            # unproven transform stays a scope refusal rather than a whole-image claim.
            mask = (
                work.diagnostic_support_mask_png
                if (sent is None or not sent.transformed) and execution is None
                else None
            )
            try:
                if source is None or source.source_sha256 != edit_request.source.descriptor.sha256:
                    source = shadow.start(edit_request.source, mask)
                else:
                    source = replace(source, mask=mask)
                if source is not None:
                    # Decision 840: the non-text inventory runs beside the editor call.
                    source = shadow.with_marks(
                        work.job_id,
                        source,
                        edit_request.source,
                        deadline_monotonic=work.deadline_monotonic,
                    )
            except Exception:
                source = None
        work._source_mark_source = source if shadow is not None else None
        shadow_submitted = False

        def shadow_candidate(
            candidate: ImagePayload | None, technical: TechnicalVerificationReport | None
        ) -> None:
            nonlocal shadow_submitted
            if shadow is not None and source is not None and not shadow_submitted:
                shadow_submitted = True
                with suppress(Exception):
                    shadow.observe(
                        work.job_id,
                        source,
                        None if self._cancel_requested() else candidate,
                        None if technical is None else technical.source_sha256,
                        None if technical is None else technical.candidate_sha256,
                    )

        result = self._run_edit(
            work,
            reviewed_request,
            request,
            edit_request,
            sent,
            composite_mask,
            base_key,
            disposition,
            replay,
            dispatched,
            matched_references,
            shadow_candidate if source is not None else None,
        )
        shadow_candidate(result.final_candidate, result.technical_report)
        final = result.final_candidate
        technical = result.technical_report
        source_descriptor = reviewed_request.source.descriptor
        if (
            replay is None
            and work._text_plan_sha256 is not None
            and work._text_regions
            and (sent is None or not sent.transformed)
            and technical is not None
            and technical.outcome is TechnicalOutcome.PASSED
            and technical.source_sha256 == source_descriptor.sha256
            and final is not None
            and final.descriptor.sha256 == technical.candidate_sha256
            and final.descriptor.size == source_descriptor.size
        ):
            result = result.model_copy(
                update={
                    "text_scope": ReviewedTextScope(
                        plan_sha256=work._text_plan_sha256,
                        source_sha256=source_descriptor.sha256,
                        candidate_sha256=final.descriptor.sha256,
                        size=source_descriptor.size,
                        regions=work._text_regions,
                    )
                }
            )
        original_source_sha256 = (
            reviewed_request.source.descriptor.sha256
            if sent is not None and sent.resize is not None
            else actual_request.source.descriptor.sha256
        )
        bound_dispatches = tuple(
            bind_edit_media(
                receipt,
                original=actual_request,
                sent=edit_request,
                reviewed=reviewed_request,
                source_original_sha256=original_source_sha256,
                records=sent_references,
            )
            for receipt in dispatched
        )
        return _with_sent_references(result, sent_references, bound_dispatches)

    def _cap_references(
        self,
        work: CorrectionPipelineInput,
        request: EditRequest,
        key: PipelineReplayKey,
        disposition: ReplayDisposition,
    ) -> (
        tuple[EditRequest, tuple[SentReferenceRecord, ...], tuple[PlannedEditReference, ...] | None]
        | CorrectionPipelineResult
    ):
        """Bring every reference under the route's cap, or stop before the editor call."""

        plan = work._edit_reference_plan
        references = None if plan is None else plan.references
        try:
            if references is None and self._reference_transfer_at_editor:
                # The provider adapter fits only after release authorizes this exact roster.
                references = tuple(
                    PlannedEditReference(
                        reference_id=reference.reference_id,
                        automatic=isinstance(reference.image, AutomaticReferenceImage),
                        original_sha256=reference.image.descriptor.sha256,
                        requirement_ids=reference.requirement_ids,
                        sent_sha256=reference.image.descriptor.sha256,
                        sent_width=reference.image.descriptor.size.width,
                        sent_height=reference.image.descriptor.size.height,
                        sent_byte_count=reference.image.descriptor.byte_count,
                    )
                    for reference in request.references
                )
            required_ids = frozenset(
                reference_id for edit in request.edits for reference_id in edit.reference_ids
            )
            matched = validate_edit_reference_plan(
                request.references, references, original=True, required_ids=required_ids
            )
            result: tuple[EditRequest, tuple[SentReferenceRecord, ...]] = (request, ())
            if (
                self._reference_cap is not None
                and request.references
                and not self._reference_transfer_at_editor
            ):
                if matched is None:
                    result = self._use(work, cap_request_references, request, self._reference_cap)
                else:
                    result = self._use(
                        work,
                        cap_request_references,
                        request,
                        self._reference_cap,
                        planned=matched,
                    )
            validate_edit_reference_plan(result[0].references, matched, exact=True)
            return (*result, matched)
        except EditReferencePlanMismatchError:
            return _result(
                work,
                PipelineStatus.UNSUPPORTED,
                PipelineStage.PREFLIGHT,
                (EDIT_REFERENCE_PLAN_MISMATCH,),
                key,
                disposition,
            )
        except AutoReferenceRevokedError as error:
            return _revoked(work, PipelineStage.PREFLIGHT, key, disposition, error=error)
        except ReferenceDownscaleError as error:
            return _result(
                work,
                PipelineStatus.UNSUPPORTED,
                PipelineStage.PREFLIGHT,
                (error.code,),
                key,
                disposition,
                reference_aspect_refusal=(
                    error.provenance if isinstance(error, ReferenceAspectDistortedError) else None
                ),
            )
        except Exception as error:
            return _result(
                work,
                PipelineStatus.FAILED,
                PipelineStage.PREFLIGHT,
                ("reference_downscale_failed", *_failure_details("reference_error", error)),
                key,
                disposition,
            )

    def _run_edit(
        self,
        work: CorrectionPipelineInput,
        reviewed_request: EditRequest,
        request: EditRequest,
        edit_request: EditRequest,
        sent: SentEdit | None,
        composite_mask: bytes | None,
        base_key: PipelineReplayKey,
        disposition: ReplayDisposition,
        replay: PipelineReplayRecord | None,
        dispatched: list[EditDispatch],
        matched_references: tuple[PlannedEditReference, ...] | None,
        shadow_candidate: Callable[[ImagePayload | None, TechnicalVerificationReport | None], None]
        | None,
    ) -> CorrectionPipelineResult:
        """Run the planned request from compilation to the result gate.

        ``edit_request`` is what the editor receives: ``request`` with every reference
        under the route's cap. Compilation, the replay key, the editor call and its
        result binding use it; verification uses ``request``, whose source is the same.
        """

        if work._reference_pass is not None:
            # Verification keeps the original source/full obligations and this call's identity.
            request = request.model_copy(update={"request_id": edit_request.request_id})
            reviewed_request = reviewed_request.model_copy(
                update={"request_id": edit_request.request_id}
            )
        try:
            compiled = self._use(work, self._compiler, edit_request)
        except AutoReferenceRevokedError as error:
            return _revoked(work, PipelineStage.COMPILE, base_key, disposition, error=error)
        except Exception as error:
            # R3-A1: a prompt the compiler refuses (for example a reference without a
            # truthful subject noun) keeps its fixed reason code beside the stage code.
            reasons: tuple[RegistryId, ...] = ("instruction_compile_failed",)
            if isinstance(error, ReferencePromptError):
                reasons = (*reasons, error.code)
            return _result(
                work,
                PipelineStatus.FAILED,
                PipelineStage.COMPILE,
                reasons,
                base_key,
                disposition,
            )
        if _compiled_instruction_problem(edit_request, compiled) is not None:
            return _result(
                work,
                PipelineStatus.FAILED,
                PipelineStage.COMPILE,
                ("compiled_instruction_invalid",),
                base_key,
                disposition,
            )
        key = _replay_key(
            work,
            request=edit_request,
            compiled=compiled,
            keep_unchanged=None if self._keep_unchanged is None else self._keep_unchanged.settings,
        )
        hit = _replay_hit(replay, key)
        if hit is not None:
            return hit
        stop = self._stop_result(work, key, PipelineStage.EDIT, disposition, compiled=compiled)
        if stop is not None:
            return stop

        if (
            key.keep_unchanged_requested is True
            and self._keep_unchanged is not None
            and sent is None
        ):
            require_opencv(
                self._keep_unchanged.settings,
                setting_path="request.policy.keep_unchanged",
                requested=True,
            )

        token = EDIT_DISPATCH.set((work.job_id, dispatched.append))
        reference_token = EDIT_REFERENCE_PLAN.set(matched_references)
        try:
            with self._timed("editor"):
                editor_result = self._use(work, self._editor, edit_request, compiled)
        except AutoReferenceRevokedError as error:
            return _revoked(
                work, PipelineStage.EDIT, key, disposition, compiled=compiled, error=error
            )
        except TimeoutError:
            return _result(
                work,
                PipelineStatus.TIMED_OUT,
                PipelineStage.EDIT,
                ("editor_timed_out",),
                key,
                disposition,
                compiled=compiled,
            )
        except Exception as error:
            return _result(
                work,
                PipelineStatus.FAILED,
                PipelineStage.EDIT,
                ("editor_execution_failed", *_failure_details("editor_error", error)),
                key,
                disposition,
                compiled=compiled,
            )
        finally:
            EDIT_REFERENCE_PLAN.reset(reference_token)
            EDIT_DISPATCH.reset(token)
        if not isinstance(editor_result, EditorResult):
            return _result(
                work,
                PipelineStatus.FAILED,
                PipelineStage.EDIT,
                ("editor_result_invalid",),
                key,
                disposition,
                compiled=compiled,
            )
        result_problem = _editor_result_problem(edit_request, editor_result)
        if result_problem is not None:
            return _result(
                work,
                PipelineStatus.FAILED,
                PipelineStage.EDIT,
                (result_problem,),
                key,
                disposition,
                compiled=compiled,
                editor_result=editor_result,
            )
        mapped = _map_editor_terminal(editor_result)
        if mapped is not None:
            status, reason = mapped
            return _result(
                work,
                status,
                PipelineStage.EDIT,
                (reason, *editor_result.reason_codes),
                key,
                disposition,
                compiled=compiled,
                editor_result=editor_result,
            )
        stop = self._stop_result(
            work,
            key,
            PipelineStage.TECHNICAL_VERIFY,
            disposition,
            compiled=compiled,
            editor_result=editor_result,
        )
        if stop is not None:
            return stop
        try:
            with self._timed("technical_verify"):
                if sent is not None and sent.transformed:
                    technical = self._use(
                        work,
                        self._technical_verifier,
                        request,
                        editor_result,
                        raw_support_mask_png=sent.sent_support_mask_png,
                    )
                elif work._reference_pass is not None and composite_mask is not None:
                    technical = self._use(
                        work,
                        self._technical_verifier,
                        request,
                        editor_result,
                        raw_support_mask_png=composite_mask
                        if self._preservation.is_composite
                        else None,
                        diagnostic_support_mask_png=None
                        if self._preservation.is_composite
                        else composite_mask,
                    )
                else:
                    technical = self._use(work, self._technical_verifier, request, editor_result)
        except AutoReferenceRevokedError as error:
            return _revoked(
                work,
                PipelineStage.TECHNICAL_VERIFY,
                key,
                disposition,
                compiled=compiled,
                error=error,
            )
        except Exception:
            return _result(
                work,
                PipelineStatus.FAILED,
                PipelineStage.TECHNICAL_VERIFY,
                ("technical_verifier_failed",),
                key,
                disposition,
                compiled=compiled,
                editor_result=editor_result,
            )
        if not isinstance(technical, TechnicalVerificationReport) or (
            technical.source_sha256 != request.source.descriptor.sha256
            or editor_result.candidate is None
            or technical.candidate_sha256 != editor_result.candidate.descriptor.sha256
            # Decision 289a: an editor-placed request needs the unverifiable-exterior report.
            or technical.editor_placed != is_editor_placed_request(request)
        ):
            return _result(
                work,
                PipelineStatus.FAILED,
                PipelineStage.TECHNICAL_VERIFY,
                ("technical_provenance_mismatch",),
                key,
                disposition,
                compiled=compiled,
                editor_result=editor_result,
            )

        raw_technical = technical
        composite: CompositeRecord | None = None
        if sent is not None:
            # The composite and every later check use the reviewed source canvas.
            request = reviewed_request
            composite_mask = sent.support_mask_png
            composed = self._build_composite(
                request,
                editor_result,
                technical,
                sent,
                work.deadline_monotonic,
                preservation=self._effective_preservation(work),
            )
            if composed == (_COMPOSITE_INTERRUPTED,):
                # Cancellation or the deadline stopped the CPU composite; report which.
                stop = self._stop_result(
                    work,
                    key,
                    PipelineStage.TECHNICAL_VERIFY,
                    disposition,
                    compiled=compiled,
                    editor_result=editor_result,
                    technical=technical,
                )
                if stop is not None:
                    return stop
            if isinstance(composed, CompositeRecord):
                stop = self._stop_result(
                    work,
                    key,
                    PipelineStage.TECHNICAL_VERIFY,
                    disposition,
                    compiled=compiled,
                    editor_result=editor_result,
                    technical=technical,
                )
                if stop is not None:
                    return stop
                assert composite_mask is not None
                try:
                    verified = self._verify_composite_final(
                        work, request, editor_result, composed, composite_mask
                    )
                except AutoReferenceRevokedError as error:
                    return _revoked(
                        work,
                        PipelineStage.TECHNICAL_VERIFY,
                        key,
                        disposition,
                        compiled=compiled,
                        error=error,
                    )
                if isinstance(verified, TechnicalVerificationReport):
                    technical, composite = verified, composed
                else:
                    composed = verified
            if composite is None:
                assert isinstance(composed, tuple)
                return _result(
                    work,
                    PipelineStatus.FAILED,
                    PipelineStage.TECHNICAL_VERIFY,
                    composed,
                    key,
                    disposition,
                    compiled=compiled,
                    editor_result=editor_result,
                    technical=technical,
                )

        raw = editor_result.candidate
        assert raw is not None
        restored: ImagePayload | None = None
        restoration: KeepUnchangedEvidence | None = None
        limits = self._keep_unchanged
        if limits is not None:
            source = edit_request.source if sent is None else reviewed_request.source
            settings = limits.settings
            pixels = None
            skip: str | None
            global_edit = bool(key.keep_unchanged_global_edit)
            requested = key.keep_unchanged_requested
            enabled = restoration_enabled(
                settings,
                requested,
                global_edit=global_edit,
                has_user_mask=work.user_mask_png is not None,
            )
            if composite is not None:
                # Only a composite that was built for this edit replaces the restoration: a
                # whole-picture edit on a composite route has none.
                skip = SKIP_COMPOSITE
            elif requested is False:
                skip = SKIP_REQUESTED_OFF
            elif requested is None and not settings.enabled:
                skip = "disabled"
            elif not enabled:
                skip = SKIP_GLOBAL_EDIT
            elif raw_technical.outcome is TechnicalOutcome.FAILED:
                skip = "raw_technical_failed"
            else:
                active_settings = (
                    settings if settings.enabled else settings.model_copy(update={"enabled": True})
                )
                try:
                    data, pixels, skip = restore_candidate(
                        source,
                        raw,
                        active_settings,
                        max_image_pixels=limits.max_image_pixels,
                        max_candidate_bytes=limits.max_candidate_bytes,
                        user_mask_png=work.user_mask_png,
                    )
                except Exception:
                    data, skip = raw.data, "restore_failed"
                if data != raw.data:
                    restored = ImagePayload(
                        descriptor=ImageDescriptor(
                            image_id=raw.descriptor.image_id,
                            role=ImageRole.CANDIDATE,
                            media_type=ImageMediaType.PNG,
                            sha256=hashlib.sha256(data).hexdigest(),
                            byte_count=len(data),
                            size=raw.descriptor.size,
                        ),
                        data=data,
                    )
            restoration = evidence_for(
                source,
                raw,
                restored or (raw if composite is None else composite.final),
                settings,
                raw_technical,
                work.user_mask_png,
                pixels,
                skip,
                global_edit=global_edit,
                requested=requested,
            )
            if skip == "restore_failed":
                return _result(
                    work,
                    PipelineStatus.FAILED,
                    PipelineStage.TECHNICAL_VERIFY,
                    (f"keep_unchanged_{skip}",),
                    key,
                    disposition,
                    compiled=compiled,
                    editor_result=editor_result,
                    technical=raw_technical,
                    restoration=restoration,
                )
        final_override = restored if composite is None else composite.final
        restored_away = restoration is not None and restoration.edit_restored_away
        visual_candidate = (final_override or raw) if restored_away else final_override
        if restored is not None:
            stop = self._stop_result(
                work,
                key,
                PipelineStage.TECHNICAL_VERIFY,
                disposition,
                compiled=compiled,
                editor_result=editor_result,
                restoration=restoration,
                restored=restored,
            )
            if stop is not None:
                return stop
            final_technical: TechnicalVerificationReport | None
            try:
                with self._timed("technical_verify"):
                    final_technical = self._use(
                        work,
                        self._technical_verifier,
                        request,
                        editor_result,
                        postprocessed_candidate=restored,
                        diagnostic_support_mask_png=(
                            composite_mask if work._reference_pass is not None else None
                        ),
                    )
            except AutoReferenceRevokedError as error:
                return _revoked(
                    work,
                    PipelineStage.TECHNICAL_VERIFY,
                    key,
                    disposition,
                    compiled=compiled,
                    error=error,
                )
            except Exception:
                final_technical = None
            if (
                not isinstance(final_technical, TechnicalVerificationReport)
                or final_technical.source_sha256 != request.source.descriptor.sha256
                or final_technical.candidate_sha256 != restored.descriptor.sha256
                or final_technical.editor_placed != raw_technical.editor_placed
            ):
                return _result(
                    work,
                    PipelineStatus.FAILED,
                    PipelineStage.TECHNICAL_VERIFY,
                    ("keep_unchanged_final_verification_failed",),
                    key,
                    disposition,
                    compiled=compiled,
                    editor_result=editor_result,
                    restoration=restoration,
                    restored=restored,
                )
            technical = final_technical
        if shadow_candidate is not None:
            shadow_candidate(final_override or raw, technical)
        visual: VerificationReport | None = None
        unverified_reason: str | None = None
        # An editor-placed report is NEEDS_REVIEW only for its unverifiable exterior; the
        # visual requirement check still runs and the result gate settles it (decision 291a).
        if (
            technical.outcome is TechnicalOutcome.PASSED
            or is_editor_placed_shape(technical)
            or (restored_away and is_source_reuse_shape(technical))
        ):
            stop = self._stop_result(
                work,
                key,
                PipelineStage.VISUAL_VERIFY,
                disposition,
                compiled=compiled,
                editor_result=editor_result,
                technical=technical,
                composite=composite,
                restoration=restoration,
                restored=restored,
            )
            if stop is not None:
                return stop
            try:
                if work._reference_pass is not None:
                    if work._reference_pass.claim_vlm_call is not None:
                        work._reference_pass.claim_vlm_call("visual-pass")
                    with self._timed("visual_verify"):
                        visual = self._use(
                            work,
                            self._visual_verifier,
                            request,
                            editor_result,
                            technical,
                            final_candidate=visual_candidate,
                            pending_requirement_ids=_pending_requirement_ids(work),
                            verification_suffix=f"pass-{work._reference_pass.ordinal}",
                            deadline_monotonic=work.deadline_monotonic,
                            **_withheld_kwargs(work),
                        )
                else:
                    verify_kwargs = _single_pass_verify_kwargs(
                        work,
                        final_candidate=visual_candidate,
                    )
                    with self._timed("visual_verify"):
                        visual = self._use(
                            work,
                            self._visual_verifier,
                            request,
                            editor_result,
                            technical,
                            **verify_kwargs,
                        )
            except AutoReferenceRevokedError as error:
                return _revoked(
                    work,
                    PipelineStage.VISUAL_VERIFY,
                    key,
                    disposition,
                    compiled=compiled,
                    error=error,
                )
            except VisualVerificationUnverifiedError as unverified:
                # Decision 527: an arm window that did not admit the verification leaves the
                # result unverified with the closed reason; never a pass, never a fallback.
                visual = None
                unverified_reason = unverified.reason
            except Exception as error:
                return _result(
                    work,
                    PipelineStatus.FAILED,
                    PipelineStage.VISUAL_VERIFY,
                    ("visual_verifier_failed", *_failure_details("visual_error", error)),
                    key,
                    disposition,
                    compiled=compiled,
                    editor_result=editor_result,
                    technical=technical,
                    composite=composite,
                    restoration=restoration,
                    restored=restored,
                )
            if visual is not None and not isinstance(visual, VerificationReport):
                return _result(
                    work,
                    PipelineStatus.FAILED,
                    PipelineStage.VISUAL_VERIFY,
                    ("visual_report_invalid",),
                    key,
                    disposition,
                    compiled=compiled,
                    editor_result=editor_result,
                    technical=technical,
                    composite=composite,
                    restoration=restoration,
                    restored=restored,
                )
        stop = self._stop_result(
            work,
            key,
            PipelineStage.RESULT_GATE,
            disposition,
            compiled=compiled,
            editor_result=editor_result,
            technical=technical,
            visual=visual,
            composite=composite,
            restoration=restoration,
            restored=restored,
        )
        if stop is not None:
            return stop
        # Exact evidence describes the delivered image: a verified composite final, or a
        # raw candidate from a backend that certifies native pixel-exact preservation.
        exact_evidence = work.requested_preservation_mode == "pixel_exact" and (
            composite is not None
            if self._preservation.is_composite
            else request.capabilities.supports_pixel_exact
        )
        try:
            decision = self._gate(
                work,
                ResultGateInput(
                    execution_status=CandidateExecutionStatus.READY,
                    requirements=tuple(
                        item.model_copy(update={"applicable": False})
                        if work._reference_pass is not None
                        and item.requirement_id in _pending_requirement_ids(work)
                        else item
                        for item in work.requirements
                    ),
                    preservation_goals=work.preservation_goals,
                    preservation_mode=work.requested_preservation_mode,
                    optional_policy=self._optional_policy,
                    exact_pixel_evidence=exact_evidence,
                    require_global_structure=_is_global_edit(request),
                    global_structure_pixels=self._global_structure_pixels(
                        _is_global_edit(request),
                        request.source,
                        final_override or raw,
                    ),
                    technical_report=technical,
                    visual_report=visual,
                    editor_placed=self._editor_placed_gate(technical),
                ),
                request,
                editor_result,
                final_override or raw,
            )
        except AutoReferenceRevokedError as error:
            return _revoked(
                work,
                PipelineStage.RESULT_GATE,
                key,
                disposition,
                compiled=compiled,
                error=error,
            )
        except Exception:
            return _result(
                work,
                PipelineStatus.FAILED,
                PipelineStage.RESULT_GATE,
                ("result_gate_failed",),
                key,
                disposition,
                compiled=compiled,
                editor_result=editor_result,
                technical=technical,
                visual=visual,
                composite=composite,
                restoration=restoration,
                restored=restored,
            )
        if not isinstance(decision, FinalResultDecision):
            return _result(
                work,
                PipelineStatus.FAILED,
                PipelineStage.RESULT_GATE,
                ("result_gate_output_invalid",),
                key,
                disposition,
                compiled=compiled,
                editor_result=editor_result,
                technical=technical,
                visual=visual,
                composite=composite,
                restoration=restoration,
                restored=restored,
            )
        # A returned source is already rejected by the technical report, which never passes. The
        # restoration's reasons would only hide that rejection and keep the job from its next
        # route.
        returned_source = is_source_reuse_shape(technical) and not restored_away
        blocking = () if restoration is None or returned_source else restoration.blocking_reasons
        decision = _guard_restoration_decision(decision, blocking)
        reasons = decision.reason_codes
        return _result(
            work,
            _map_final_status(decision.status),
            PipelineStage.RESULT_GATE,
            reasons if unverified_reason is None else (*reasons, unverified_reason),
            key,
            disposition,
            compiled=compiled,
            editor_result=editor_result,
            technical=technical,
            visual=visual,
            decision=decision,
            composite=composite,
            restoration=restoration,
            restored=restored,
        )

    def verify_multipass_whole(
        self,
        work: CorrectionPipelineInput,
        result: CorrectionPipelineResult,
        references: tuple[EditorReferenceBinding, ...],
    ) -> CorrectionPipelineResult:
        """Re-evaluate the delivered final against every original obligation and reference.

        The returned result carries only the whole check's own stage timings; the pass or
        round that made ``result`` keeps its own (``attempt_stage_timings``).
        """

        timings: list[StageTiming] = []
        token = _STAGE_TIMINGS.set(timings)
        try:
            whole = self._verify_multipass_whole(work, result, references)
        finally:
            _STAGE_TIMINGS.reset(token)
        return whole.model_copy(update={"stage_timings": tuple(timings)})

    def _verify_multipass_whole(
        self,
        work: CorrectionPipelineInput,
        result: CorrectionPipelineResult,
        references: tuple[EditorReferenceBinding, ...],
    ) -> CorrectionPipelineResult:
        request, editor, technical = (
            work.edit_request,
            result.editor_result,
            result.technical_report,
        )
        if request is None or editor is None or technical is None:
            raise ValueError("whole-request verification requires a verified terminal candidate")
        request = request.model_copy(update={"request_id": editor.request_id})
        reference_manifest = tuple(
            ReferenceInputProvenance(
                order_index=index,
                reference_id=item.reference_id,
                image_id=item.image.descriptor.image_id,
                role=item.role,
                sha256=item.image.descriptor.sha256,
            )
            for index, item in enumerate(references)
        )
        stop = self._stop_result(
            work,
            result.replay_key,
            PipelineStage.VISUAL_VERIFY,
            result.replay_disposition,
            editor_result=editor,
            technical=technical,
            composite=result.composite,
            compiled=result.compiled_instruction,
            restoration=result.keep_unchanged,
            restored=result.restored_candidate,
        )
        if stop is not None:
            return stop
        own_support = work._reference_pass is not None and work._reference_pass.own_support
        if own_support:
            assert work._reference_pass is not None
            whole_technical = self._verify_chain_whole_technical(
                work, request, result, work._reference_pass.whole_support_masks
            )
            if whole_technical is None:
                return result.model_copy(
                    update={
                        "status": PipelineStatus.FAILED,
                        "reason_codes": ("multipass_whole_technical_failed",),
                        "final_decision": None,
                        "visual_report": None,
                        "multipass_verification_reference_inputs": reference_manifest,
                    }
                )
            technical = whole_technical
        try:
            visual: VerificationReport | None = None
            # A chained final that fails its whole technical check gets no visual call; the
            # gate settles it, as in a single pass.
            if not own_support or technical.outcome is TechnicalOutcome.PASSED:
                if (
                    work._reference_pass is not None
                    and work._reference_pass.claim_vlm_call is not None
                ):
                    work._reference_pass.claim_vlm_call("visual-whole")
                with self._timed("whole_visual_verify"):
                    visual = self._use(
                        work,
                        self._visual_verifier,
                        request,
                        editor,
                        technical,
                        final_candidate=(
                            result.final_candidate
                            if result.composite is not None or result.restored_candidate is not None
                            else None
                        ),
                        verification_suffix=(
                            f"whole-{work._reference_pass.ordinal if work._reference_pass else 0}"
                        ),
                        verification_reference_inputs=references,
                        verification_region_inputs=work._reference_pass.whole_regions
                        if work._reference_pass
                        else None,
                        deadline_monotonic=work.deadline_monotonic,
                        **_withheld_kwargs(work),
                    )
            stop = self._stop_result(
                work,
                result.replay_key,
                PipelineStage.RESULT_GATE,
                result.replay_disposition,
                compiled=result.compiled_instruction,
                editor_result=editor,
                technical=technical,
                visual=visual,
                composite=result.composite,
                restoration=result.keep_unchanged,
                restored=result.restored_candidate,
            )
            if stop is not None:
                return stop
            decision = self._gate(
                work,
                ResultGateInput(
                    execution_status=CandidateExecutionStatus.READY,
                    requirements=work.requirements,
                    preservation_goals=work.preservation_goals,
                    preservation_mode=work.requested_preservation_mode,
                    optional_policy=self._optional_policy,
                    exact_pixel_evidence=work.requested_preservation_mode == "pixel_exact"
                    and (result.composite is not None or request.capabilities.supports_pixel_exact),
                    # The gate demands structure exactly when the verifier was asked for it.
                    require_global_structure=_requires_global_structure(
                        request,
                        None
                        if work._reference_pass is None
                        else work._reference_pass.whole_regions,
                    ),
                    global_structure_pixels=self._global_structure_pixels(
                        _requires_global_structure(
                            request,
                            None
                            if work._reference_pass is None
                            else work._reference_pass.whole_regions,
                        ),
                        request.source,
                        result.final_candidate,
                    ),
                    technical_report=technical,
                    visual_report=visual,
                    editor_placed=self._editor_placed_gate(technical),
                ),
                request,
                editor,
                result.final_candidate,
            )
        except AutoReferenceRevokedError:
            raise
        except Exception:
            # A verifier that stopped because the job was cancelled leaves nothing to review.
            stop = self._stop_result(
                work,
                result.replay_key,
                PipelineStage.RESULT_GATE,
                result.replay_disposition,
                compiled=result.compiled_instruction,
                editor_result=editor,
                technical=technical,
                composite=result.composite,
                restoration=result.keep_unchanged,
                restored=result.restored_candidate,
            )
            if stop is not None and stop.status is PipelineStatus.CANCELLED:
                return stop
            return result.model_copy(
                update={
                    "status": PipelineStatus.NEEDS_REVIEW,
                    "reason_codes": ("multipass_whole_verification_failed",),
                    "final_decision": None,
                    "visual_report": None,
                    "multipass_verification_reference_inputs": reference_manifest,
                }
            )
        whole: dict[str, object] = (
            {"technical_report": technical, "chained_support": "whole"} if own_support else {}
        )
        if result.keep_unchanged is not None:
            decision = _guard_restoration_decision(decision, result.keep_unchanged.blocking_reasons)
        return result.model_copy(
            update={
                "status": _map_final_status(decision.status),
                "reason_codes": decision.reason_codes,
                "visual_report": visual,
                "final_decision": decision,
                "multipass_verification_reference_inputs": reference_manifest,
                **whole,
            }
        )

    def _verify_chain_whole_technical(
        self,
        work: CorrectionPipelineInput,
        request: EditRequest,
        result: CorrectionPipelineResult,
        masks: tuple[bytes, ...],
    ) -> TechnicalVerificationReport | None:
        """Check a chained final against the original source over every pass support.

        Each pass changed only its own support of the previous candidate, so the final may
        differ from the original only inside their union: a composite final with zero
        outside tolerance, a raw final through the route's own leakage rule. None (fail
        closed) for a missing support, a verifier error or evidence of another image.
        ``AutoReferenceRevokedError`` propagates.
        """

        editor = result.editor_result
        if not masks or editor is None or editor.candidate is None:
            return None
        size = request.source.descriptor.size
        try:
            union = combine_masks(masks, width=size.width, height=size.height).png
            with self._timed("whole_technical_verify"):
                if result.composite is not None:
                    report = self._use(
                        work,
                        self._technical_verifier,
                        request,
                        editor,
                        final_candidate=result.composite.final,
                        composite_support_mask_png=union,
                    )
                else:
                    postprocess: _PostprocessedVerifyKwargs = (
                        {}
                        if result.restored_candidate is None
                        else {"postprocessed_candidate": result.restored_candidate}
                    )
                    report = self._use(
                        work,
                        self._technical_verifier,
                        request,
                        editor,
                        diagnostic_support_mask_png=union,
                        **postprocess,
                    )
        except AutoReferenceRevokedError:
            raise
        except Exception:
            return None
        final = result.final_candidate
        if (
            not isinstance(report, TechnicalVerificationReport)
            or final is None
            or report.source_sha256 != request.source.descriptor.sha256
            or report.candidate_sha256 != final.descriptor.sha256
        ):
            return None
        if result.composite is not None and (
            report.pixel_metrics is None or report.pixel_metrics.outside_support_changed_pixels != 0
        ):
            return None
        return report

    def _editor_placed_refusal(
        self, work: CorrectionPipelineInput, request: EditRequest
    ) -> tuple[PipelineStatus, RegistryId] | None:
        """Refuse an editor-placed request this route cannot verify (decision 289a).

        It has no support mask, so it runs only on a route with a configured pass policy,
        never through a composite (no mask to composite through). A same-route round
        (decision 282c) re-edits against every requirement; a partial reference pass,
        which defers requirements to later passes, is refused, since its unresolved
        result could otherwise end the job unverified with objects still missing.
        """

        if not is_editor_placed_request(request):
            return None
        if self._editor_placed is None:
            return PipelineStatus.FAILED, "editor_placed_policy_unavailable"
        if self._preservation.is_composite:
            return PipelineStatus.UNSUPPORTED, "editor_placed_composite_unsupported"
        if work._reference_pass is not None and (
            work._reference_pass.pending_requirement_ids
            or work._reference_pass.prior_support_masks
            # Decision 301d: an editor-placed ADD stays isolated, never one pass of a chain.
            or work._reference_pass.own_support
        ):
            return PipelineStatus.UNSUPPORTED, "editor_placed_multipass_unsupported"
        return None

    def _editor_placed_gate(
        self,
        technical: TechnicalVerificationReport,
        exterior: EditorPlacedExteriorRecord | None = None,
    ) -> EditorPlacedGateInput | None:
        if not technical.editor_placed:
            return None
        assert self._editor_placed is not None
        return EditorPlacedGateInput(policy=self._editor_placed.policy, exterior=exterior)

    def _global_structure_pixels(
        self, required: bool, source: ImagePayload, candidate: ImagePayload | None
    ) -> GlobalStructurePixelInput | None:
        """R-028: measure the verified pair of a global edit; None without a configured block."""

        if not required or self._global_structure is None:
            return None
        report = (
            None
            if candidate is None
            else measure_global_structure(source.data, candidate.data, self._global_structure)
        )
        return GlobalStructurePixelInput(
            parameters=self._global_structure,
            report=report,
            decides=self._global_structure_decides,
        )

    def _gate(
        self,
        work: CorrectionPipelineInput,
        gate_input: ResultGateInput,
        request: EditRequest,
        editor_result: EditorResult,
        candidate: ImagePayload | None = None,
    ) -> FinalResultDecision:
        """Gate the candidate, running the single exterior judgement the gate asks for.

        The gate alone decides that the reading is needed (``visual`` policy, every
        mandatory requirement SATISFIED); a second request for it is not honoured. Under
        ``source_marks.mode: enforce`` (decision 840) a pass or a review is gated once more with
        the source-mark record of ``candidate`` (the gated bytes); other statuses make no call.
        """

        decision = self._result_gate(gate_input)
        if (
            isinstance(decision, FinalResultDecision)
            and gate_input.editor_placed is not None
            and EDITOR_PLACED_EXTERIOR_MISSING_REASON in decision.reason_codes
        ):
            assert self._editor_placed is not None and editor_result.candidate is not None
            exterior = self._use(
                work,
                judge_exterior,
                self._editor_placed,
                request,
                candidate or editor_result.candidate,
                deadline_monotonic=work.deadline_monotonic,
                monotonic=self._monotonic,
            )
            technical = gate_input.technical_report
            assert technical is not None
            gate_input = gate_input.model_copy(
                update={"editor_placed": self._editor_placed_gate(technical, exterior)}
            )
            decision = self._result_gate(gate_input)
        shadow = self._text_mark_shadow
        technical = gate_input.technical_report
        if (
            shadow is None
            or not shadow.enforce
            or technical is None
            or not isinstance(decision, FinalResultDecision)
            or decision.status
            not in {FinalResultStatus.PASSED_AUTOMATED_CHECKS, FinalResultStatus.NEEDS_REVIEW}
        ):
            return decision
        record = shadow.enforce_record(
            work.job_id,
            work._source_mark_source,
            candidate,
            source_sha256=technical.source_sha256,
            candidate_sha256=technical.candidate_sha256,
            deadline_monotonic=work.deadline_monotonic,
        )
        marks = SourceMarkGateInput(
            record=record, cloud_job_sha256=source_mark_job_sha256(work.job_id)
        )
        return self._result_gate(gate_input.model_copy(update={"source_marks": marks}))

    def _preservation_binding_problem(
        self,
        work: CorrectionPipelineInput,
        request: EditRequest,
    ) -> RegistryId | None:
        """Bind the assembled request to this pipeline's explicit route strategy."""

        if work.preservation_strategy is not self._preservation.name:
            return "preservation_strategy_mismatch"
        # Under a composite the editor is asked for semantic preservation only; the job's
        # requested mode is enforced on the composite final by the result gate.
        expected = (
            PreservationMode.SEMANTIC
            if self._preservation.is_composite
            else PreservationMode(work.requested_preservation_mode)
        )
        if request.preservation_mode is not expected:
            return "edit_request_preservation_mode_mismatch"
        return None

    def _composite_precall(
        self,
        work: CorrectionPipelineInput,
        request: EditRequest,
    ) -> bytes | tuple[PipelineStatus, RegistryId]:
        """Return the bound support mask, or the terminal status before any editor call."""

        assert self._preservation.max_image_pixels is not None
        size = request.source.descriptor.size
        canvas = request.canvas
        if canvas.mode is CanvasMode.FIXED_SIZE or (
            canvas.mode is CanvasMode.EXPLICIT_SIZE and canvas.size != size
        ):
            return PipelineStatus.UNSUPPORTED, CompositeCode.CANVAS_UNSUPPORTED.value
        mask = work.diagnostic_support_mask_png
        # A route that sends a mask must composite through exactly the mask the editor received.
        sent_mask = request.native_mask or request.soft_mask
        if sent_mask is not None and (mask is None or sent_mask.image.data != mask):
            return PipelineStatus.FAILED, CompositeCode.SUPPORT_MASK_MISMATCH.value
        try:
            source, support = composite_source_facts(
                request.source.data,
                mask,
                max_image_pixels=self._preservation.max_image_pixels,
            )
        except CompositeRefusalError as refusal:
            status = (
                PipelineStatus.UNSUPPORTED
                if refusal.code.value in COMPOSITE_PRECALL_REFUSALS
                else PipelineStatus.FAILED
            )
            return status, refusal.code.value
        if support.support_pixels == 0:
            return PipelineStatus.NO_OP, CompositeCode.SUPPORT_MASK_EMPTY.value
        width, height = source.size
        effective_preservation = self._effective_preservation(work)
        budget_refusal = feather_budget_refusal(effective_preservation, width * height)
        if budget_refusal is not None:
            return PipelineStatus.UNSUPPORTED, budget_refusal.value
        # A certain colour mismatch is refused before the editor call (and cost) instead
        # of after it; the post-call comparison of the actual candidate still runs.
        color_refusal = route_output_color_refusal(effective_preservation, source.color)
        if color_refusal is not None:
            return PipelineStatus.UNSUPPORTED, color_refusal.value
        assert mask is not None
        return mask

    def _effective_preservation(self, work: CorrectionPipelineInput) -> PreservationStrategy:
        return effective_preservation_strategy(
            self._preservation,
            # No plan: a selective dilation scope then gives 0, and an ``all`` scope is clipped
            # back to the user's own mask (``plan_sent_edit``).
            None if work.reviewed_plan is None else work.reviewed_plan.plan,
            work,
            object_fit_active=bool(work.object_fit),
        )

    def _build_composite(
        self,
        request: EditRequest,
        editor_result: EditorResult,
        raw_technical: TechnicalVerificationReport,
        sent: SentEdit,
        work_deadline: float | None,
        *,
        preservation: PreservationStrategy | None = None,
    ) -> CompositeRecord | tuple[RegistryId, ...]:
        """Build the composite final beside the raw candidate, or return failure reasons."""

        candidate = editor_result.candidate
        assert candidate is not None
        mask = sent.support_mask_png
        if raw_technical.outcome is TechnicalOutcome.FAILED:
            # Identity, size or decoding failed: there is no trustworthy raw to composite.
            return ("technical_verification_failed",)
        strategy = preservation or self._preservation
        try:
            outcome = deterministic_composite(
                CompositeInputs(
                    source_bytes=request.source.data,
                    raw_candidate_bytes=candidate.data,
                    support_mask_png=mask,
                    expected_source_sha256=request.source.descriptor.sha256,
                    expected_raw_candidate_sha256=candidate.descriptor.sha256,
                    expected_support_mask_sha256=hashlib.sha256(mask).hexdigest(),
                    reviewed_support_mask_png=sent.reviewed_support_mask_png,
                    dilation_clip_png=sent.dilation_clip_png,
                    resize=sent.resize,
                ),
                strategy,
                should_stop=lambda: self._composite_should_stop(work_deadline),
            )
        except CompositeInterruptedError:
            return (_COMPOSITE_INTERRUPTED,)
        except CompositeRefusalError as refusal:
            return ("composite_refused", refusal.code.value)
        except Exception as error:
            return ("composite_failed", *_failure_details("composite_error", error))
        provenance = outcome.provenance
        try:
            final = ImagePayload(
                descriptor=ImageDescriptor(
                    image_id=_composite_image_id(candidate.descriptor.image_id),
                    role=ImageRole.CANDIDATE,
                    sha256=provenance.final_sha256,
                    media_type=ImageMediaType.PNG,
                    size=ImageSize(width=provenance.width, height=provenance.height),
                    byte_count=provenance.final_byte_count,
                ),
                data=outcome.final_png,
            )
        except ValueError:
            # The final exceeds the contract's candidate role bound.
            return ("composite_refused", CompositeCode.FINAL_TOO_LARGE.value)
        return CompositeRecord(
            final=final,
            provenance=provenance,
            raw_technical_report=raw_technical,
            support_mask_png=mask,
            reviewed_support_mask_png=sent.reviewed_support_mask_png,
            dilation_clip_png=sent.dilation_clip_png,
        )

    def _preflight_result(
        self,
        work: CorrectionPipelineInput,
        request: EditRequest,
        key: PipelineReplayKey,
        disposition: ReplayDisposition,
    ) -> CorrectionPipelineResult | None:
        """Return the terminal pre-call result, or None when the route admits ``request``."""

        try:
            issues = _validate_reason_codes(self._use(work, self._preflight, request))
        except AutoReferenceRevokedError as error:
            return _revoked(work, PipelineStage.PREFLIGHT, key, disposition, error=error)
        except Exception:
            return _result(
                work,
                PipelineStatus.FAILED,
                PipelineStage.PREFLIGHT,
                ("capability_preflight_failed",),
                key,
                disposition,
            )
        if issues:
            return _result(
                work, PipelineStatus.UNSUPPORTED, PipelineStage.PREFLIGHT, issues, key, disposition
            )
        return None

    def _plan_sent_edit(
        self,
        work: CorrectionPipelineInput,
        request: EditRequest,
        mask: bytes,
        key: PipelineReplayKey,
        disposition: ReplayDisposition,
    ) -> SentEdit | CorrectionPipelineResult:
        """Derive the dilated and/or downscaled request, or stop before the editor call."""

        try:
            source_geometry = self._source_geometry
            return self._use(
                work,
                plan_sent_edit,
                request,
                mask,
                self._effective_preservation(work),
                size_multiple=self._size_multiple,
                max_resolution=None if source_geometry is None else source_geometry.max_side,
                max_pixels=None if source_geometry is None else source_geometry.max_pixels,
                should_stop=lambda: self._composite_should_stop(work.deadline_monotonic),
                user_mask_png=work.user_mask_png,
                protected_masks=(
                    () if work.protected_mask_png is None else (work.protected_mask_png,)
                ),
            )
        except AutoReferenceRevokedError as error:
            return _revoked(work, PipelineStage.PREFLIGHT, key, disposition, error=error)
        except CompositeInterruptedError:
            stop = self._stop_result(work, key, PipelineStage.PREFLIGHT, disposition)
            reasons: tuple[RegistryId, ...] = (_COMPOSITE_INTERRUPTED,)
            if stop is not None:
                return stop
        except CompositeRefusalError as refusal:
            status = (
                PipelineStatus.UNSUPPORTED
                if refusal.code.value in COMPOSITE_PRECALL_REFUSALS
                else PipelineStatus.FAILED
            )
            return _result(
                work, status, PipelineStage.PREFLIGHT, (refusal.code.value,), key, disposition
            )
        except Exception as error:
            reasons = (
                "composite_sent_request_invalid",
                *_failure_details("composite_error", error),
            )
        return _result(
            work, PipelineStatus.FAILED, PipelineStage.PREFLIGHT, reasons, key, disposition
        )

    def _composite_should_stop(self, deadline_monotonic: float | None) -> bool:
        """Cancellation or deadline check for the CPU composite; any error stops it."""

        try:
            cancelled = self._cancel_requested()
            if type(cancelled) is not bool:
                return True
            if cancelled:
                return True
            if deadline_monotonic is None:
                return False
            now = self._monotonic()
            if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
                return True
            return now >= deadline_monotonic
        except Exception:
            return True

    def _verify_composite_final(
        self,
        work: CorrectionPipelineInput,
        request: EditRequest,
        editor_result: EditorResult,
        composite: CompositeRecord,
        mask: bytes,
    ) -> TechnicalVerificationReport | tuple[RegistryId, ...]:
        """Re-verify the final through the technical verifier with zero outside tolerance.

        ``AutoReferenceRevokedError`` propagates so the caller can drop the evidence.
        """

        try:
            with self._timed("composite_verify"):
                report = self._use(
                    work,
                    self._technical_verifier,
                    request,
                    editor_result,
                    final_candidate=composite.final,
                    composite_support_mask_png=mask,
                )
        except AutoReferenceRevokedError:
            raise
        except Exception:
            return ("composite_final_verifier_failed",)
        if not isinstance(report, TechnicalVerificationReport):
            return (CompositeCode.VERIFICATION_FAILED.value,)
        metrics = report.pixel_metrics
        provenance = composite.provenance
        if (
            metrics is None
            or report.source_sha256 != request.source.descriptor.sha256
            or report.candidate_sha256 != provenance.final_sha256
            or metrics.support_pixels != provenance.support_pixels
            or metrics.outside_support_changed_pixels != 0
        ):
            return (CompositeCode.VERIFICATION_FAILED.value,)
        return report

    def _stop_result(
        self,
        work: CorrectionPipelineInput,
        key: PipelineReplayKey,
        stage: PipelineStage,
        disposition: ReplayDisposition,
        *,
        compiled: CompiledEditorInstruction | None = None,
        editor_result: EditorResult | None = None,
        technical: TechnicalVerificationReport | None = None,
        visual: VerificationReport | None = None,
        composite: CompositeRecord | None = None,
        restoration: KeepUnchangedEvidence | None = None,
        restored: ImagePayload | None = None,
    ) -> CorrectionPipelineResult | None:
        try:
            cancelled = self._cancel_requested()
            if type(cancelled) is not bool:
                raise ValueError("cancellation predicate must return a boolean")
            now = self._monotonic()
            if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
                raise ValueError("monotonic clock must return a finite number")
            timed_out = work.deadline_monotonic is not None and now >= work.deadline_monotonic
        except Exception:
            return _result(
                work,
                PipelineStatus.FAILED,
                stage,
                ("execution_control_failed",),
                key,
                disposition,
                compiled=compiled,
                editor_result=editor_result,
                technical=technical,
                visual=visual,
                composite=composite,
                restoration=restoration,
                restored=restored,
            )
        if cancelled:
            return _result(
                work,
                PipelineStatus.CANCELLED,
                stage,
                ("cancellation_requested",),
                key,
                disposition,
                compiled=compiled,
                editor_result=editor_result,
                technical=technical,
                visual=visual,
                composite=composite,
                restoration=restoration,
                restored=restored,
            )
        if timed_out:
            return _result(
                work,
                PipelineStatus.TIMED_OUT,
                stage,
                ("deadline_exceeded",),
                key,
                disposition,
                compiled=compiled,
                editor_result=editor_result,
                technical=technical,
                visual=visual,
                composite=composite,
                restoration=restoration,
                restored=restored,
            )
        return None


def _is_global_edit(request: EditRequest) -> bool:
    return any(region.support_kind is RegionSupportKind.GLOBAL for region in request.regions)


def _requires_global_structure(
    request: EditRequest, whole_regions: tuple[RegionBinding, ...] | None
) -> bool:
    """Mirror the region scope the verification request carries (whole regions override)."""

    regions = request.regions if whole_regions is None else whole_regions
    return any(region.support_kind is RegionSupportKind.GLOBAL for region in regions)


def _exceeds_resolution(request: EditRequest, max_resolution: int | None) -> bool:
    """True when the source or a reference is larger than the route sends (decision 35)."""

    if max_resolution is None:
        return False
    sizes = (
        request.source.descriptor.size,
        *(item.image.descriptor.size for item in request.references),
    )
    return any(max(size.width, size.height) > max_resolution for size in sizes)


def _contract_preflight(request: EditRequest) -> tuple[str, ...]:
    return tuple(item.value for item in editor_support_issues(request))


def _failure_details(prefix: str, error: BaseException) -> tuple[RegistryId, ...]:
    """Name a swallowed failure by its fixed code or class, never by its message.

    Codes and class names are source-defined identifiers, so they carry no request
    data; without them a live failure cannot be told apart from another afterwards.
    The direct cause is included because wrappers often hide the transport code.
    """

    details: list[str] = []
    for item in (error, error.__cause__):
        if item is None:
            continue
        code = getattr(item, "code", None)
        token = code if isinstance(code, str) else type(item).__name__
        detail = f"{prefix}:{token.lower()}"
        if _REASON_CODE.fullmatch(detail) and detail not in details:
            details.append(detail)
    return tuple(details)


def _validate_reason_codes(values: object) -> tuple[RegistryId, ...]:
    if not isinstance(values, tuple) or len(values) > MAX_PIPELINE_REASONS:
        raise ValueError("preflight reason codes must be a bounded tuple")
    if len(values) != len(set(values)) or any(
        not isinstance(item, str) or not _REASON_CODE.fullmatch(item) for item in values
    ):
        raise ValueError("preflight reason codes are invalid")
    return values


class _WithheldKwargs(TypedDict, total=False):
    withheld_requirement_ids: tuple[str, ...]
    withheld_preservation_ids: tuple[str, ...]
    placer_not_applicable_ids: frozenset[str]


class _PostprocessedVerifyKwargs(TypedDict, total=False):
    postprocessed_candidate: ImagePayload


class _SinglePassVerifyKwargs(_WithheldKwargs, total=False):
    final_candidate: ImagePayload
    deadline_monotonic: float


def _single_pass_verify_kwargs(
    work: CorrectionPipelineInput,
    *,
    final_candidate: ImagePayload | None,
) -> _SinglePassVerifyKwargs:
    values: _SinglePassVerifyKwargs = dict(_withheld_kwargs(work))  # type: ignore[assignment]
    if final_candidate is not None:
        values["final_candidate"] = final_candidate
    if work.deadline_monotonic is not None:
        values["deadline_monotonic"] = work.deadline_monotonic
    return values


def _withheld_kwargs(work: CorrectionPipelineInput) -> _WithheldKwargs:
    """Carry frozen obligations that the approved editor projection omitted."""
    request = work.edit_request
    assert request is not None
    shown_requirements = {item.requirement_id for item in request.requirements}
    shown_preservation = {item.preservation_id for item in request.preservation}
    omitted_requirements = tuple(
        item.requirement_id
        for item in work.requirements
        if item.requirement_id not in shown_requirements
    )
    omitted_preservation = tuple(
        item.preservation_id
        for item in work.preservation_goals
        if item.preservation_id not in shown_preservation
    )
    values: _WithheldKwargs = {}
    if omitted_requirements:
        values["withheld_requirement_ids"] = omitted_requirements
    if omitted_preservation:
        values["withheld_preservation_ids"] = omitted_preservation
    # T-PLACE-NA: the rows the placer left open, so the verifier can offer its own
    # not_applicable answer; absent (and the verifier called as before) otherwise.
    open_ids = frozenset(
        item.requirement_id for item in work.requirements if item.placer_not_applicable
    )
    if open_ids:
        values["placer_not_applicable_ids"] = open_ids
    return values


def _pending_requirement_ids(work: CorrectionPipelineInput) -> frozenset[str]:
    """Requirements an intermediate pass defers: the pass's own and the dropped ones.

    A dropped requirement is judged only by the whole check, never by a partial pass.
    """

    execution = work._reference_pass
    pending = frozenset() if execution is None else execution.pending_requirement_ids
    return pending | frozenset(work.dropped_requirement_ids)


def _request_binding_problem(
    work: CorrectionPipelineInput,
    request: EditRequest,
) -> RegistryId | None:
    if work.reviewed_plan is None:
        descriptor, support = work.unplanned_dispatch, work.diagnostic_support_mask_png
        if (
            descriptor is None
            or support is None
            or work._reference_pass is not None
            or work._edit_reference_plan is not None
            # EDITTEXT: the route set the text record from the profile, as assembly does for a plan.
            or not unplanned_request_is_bound(
                descriptor, request, support_mask_png=support, editor_text=work._editor_text
            )
        ):
            return "edit_request_plan_mismatch"
        return None
    provenance = work.reviewed_plan.provenance
    if request.plan_id != provenance.plan_id or request.plan_sha256 != provenance.plan_sha256:
        return "edit_request_plan_mismatch"
    if request.source.descriptor.sha256 != provenance.source_sha256:
        return "edit_request_source_mismatch"
    if request.prompt_revision != provenance.prompt_revision:
        return "edit_request_prompt_revision_mismatch"
    plan = work.reviewed_plan.plan
    execution = work._reference_pass
    # B4a: an edit dropped for lying outside the user mask is never part of the request.
    effective_plan = narrowed_plan(plan, work.dropped_edit_ids)
    kept_edits = effective_plan.edits
    selected_edits = tuple(
        edit for edit in kept_edits if execution is None or edit.id in execution.scope.edit_ids
    )
    if execution is not None and set(execution.scope.edit_ids) != {
        edit.id for edit in selected_edits
    }:
        return "multipass_edit_scope_invalid"
    # EDITTEXT: only the bound prompt itself, for the whole job, may lead the editor text.
    if sentence_problem(work._editor_text, provenance.prompt_sha256) is not None:
        return "edit_request_user_sentence_mismatch"
    if request.user_sentence != direct_sentence(
        work._editor_text,
        plan,
        whole_plan=execution is None and not work.dropped_edit_ids,
        sent_reference_ids=tuple(item.reference_id for item in request.references),
    ):
        return "edit_request_user_sentence_mismatch"
    exclude_changed = work._editor_text is not None
    try:
        requirements, excluded = editor_requirements(
            effective_plan,
            selected_edits,
            withheld=work.dropped_requirement_ids,
            exclude_changed=exclude_changed,
        )
        all_preservation, preservation_by_text = preservation_bindings(kept_edits)
        preservation = editor_preservation(
            all_preservation,
            excluded,
            effective_plan,
            selected_edits,
            exclude_changed=exclude_changed,
        )
        if execution is not None:
            scope_preservation(preservation, execution.pending_requirement_ids)
    except UnboundPreservationError:
        return "editor_preservation_provenance_unbound"
    except ValueError:
        return "edit_request_binding_mismatch"
    expected_requirements = {item.requirement_id: item for item in requirements}
    if {item.requirement_id for item in request.requirements} != expected_requirements.keys():
        return "edit_request_requirement_mismatch"
    expected_preservation = {item.preservation_id: item for item in preservation}
    # The cleaned checklist refuses an unbound goal, so it never takes the legacy comparison.
    legacy_preservation = not exclude_changed and all(
        item.bound_requirement_ids is None for item in all_preservation
    )
    expected_preservation_ids = (
        {item.preservation_id for item in work.preservation_goals}
        if legacy_preservation
        else expected_preservation.keys()
    )
    if {item.preservation_id for item in request.preservation} != expected_preservation_ids:
        return "edit_request_preservation_mismatch"
    if {item.edit_id for item in request.edits} != {item.id for item in selected_edits}:
        return "edit_request_edit_mismatch"
    selected_regions = (
        {item.id for item in plan.regions}
        if execution is None and not work.dropped_edit_ids
        else {value for edit in selected_edits for value in edit.region_ids}
    )
    if {item.region_id for item in request.regions} != selected_regions:
        return "edit_request_region_mismatch"
    if any(
        expected_requirements[item.requirement_id].text != item.text
        for item in request.requirements
    ):
        return "edit_request_requirement_text_mismatch"
    if any(expected_requirements[item.requirement_id] != item for item in request.requirements):
        return "edit_request_binding_mismatch"
    plan_edits = {item.id: item for item in plan.edits}
    assigned = {item.edit_id: item.reference_asset_ids for item in work.auto_reference_assignments}
    for item in request.edits:
        planned = plan_edits[item.edit_id]
        if (
            item.requirement_ids != bound_requirement_ids(planned.requirement_ids, excluded)
            or item.region_ids != planned.region_ids
            or item.reference_ids
            != tuple(
                value
                for value in (
                    *work.user_reference_ids,
                    *planned.reference_ids,
                    *assigned.get(item.edit_id, ()),
                )
                if execution is None or value in execution.scope.reference_ids
            )
            or item.change_instruction != planned.change_instruction
            or item.membership_target_ids != membership_targets(planned)
            or (
                not legacy_preservation
                and set(item.preservation_ids)
                != (
                    expected_preservation.keys()
                    if execution is not None
                    else {
                        preservation_by_text[text]
                        for text in planned.preserve_content
                        if preservation_by_text[text] in expected_preservation
                    }
                )
            )
        ):
            return "edit_request_binding_mismatch"
    if {item.text for item in request.preservation} != {item.text for item in preservation}:
        return "edit_request_preservation_text_mismatch"
    if legacy_preservation:
        if any(item.bound_requirement_ids is not None for item in request.preservation):
            return "edit_request_binding_mismatch"
    elif any(expected_preservation[item.preservation_id] != item for item in request.preservation):
        return "edit_request_binding_mismatch"
    return None


def _editor_result_problem(request: EditRequest, result: EditorResult) -> RegistryId | None:
    if result.request_id != request.request_id:
        return "editor_result_request_mismatch"
    if result.capability_id != request.capabilities.capability_id:
        return "editor_result_capability_mismatch"
    binds_manifest = request.capabilities.reference_manifest_required or (
        result.provenance is not None and bool(result.provenance.reference_inputs)
    )
    if (
        result.status is EditorResultStatus.COMPLETED
        and binds_manifest
        and (
            result.provenance is None
            or result.provenance.reference_inputs != reference_input_manifest(request)
        )
    ):
        return "editor_result_reference_manifest_mismatch"
    return None


def _compiled_instruction_problem(
    request: EditRequest,
    compiled: object,
) -> RegistryId | None:
    if not isinstance(compiled, CompiledEditorInstruction):
        return "compiled_instruction_type_invalid"
    encoded = compiled.text.encode("utf-8")
    if (
        compiled.prompt_id not in ROUTE_PROMPT_IDS
        or compiled.revision != request.prompt_revision
        or compiled.utf8_bytes != len(encoded)
        or compiled.sha256 != hashlib.sha256(encoded).hexdigest()
        or not re.fullmatch(r"[0-9a-f]{64}", compiled.template_sha256)
    ):
        return "compiled_instruction_provenance_invalid"
    if not compiled.images or compiled.images[0].descriptor != request.source.descriptor:
        return "compiled_instruction_source_invalid"
    return None


def _map_editor_terminal(
    result: EditorResult,
) -> tuple[PipelineStatus, RegistryId] | None:
    mapping = {
        EditorResultStatus.UNSUPPORTED: (
            PipelineStatus.UNSUPPORTED,
            "editor_unsupported",
        ),
        EditorResultStatus.FAILED: (PipelineStatus.FAILED, "editor_failed"),
        EditorResultStatus.PROVIDER_BLOCKED: (
            PipelineStatus.FAILED,
            "editor_provider_blocked",
        ),
        EditorResultStatus.CANCELLED: (
            PipelineStatus.CANCELLED,
            "editor_cancelled",
        ),
        EditorResultStatus.TIMED_OUT: (
            PipelineStatus.TIMED_OUT,
            "editor_timed_out",
        ),
    }
    return mapping.get(result.status)


def _map_final_status(status: FinalResultStatus) -> PipelineStatus:
    return {
        FinalResultStatus.PASSED_AUTOMATED_CHECKS: PipelineStatus.PASSED_AUTOMATED_CHECKS,
        FinalResultStatus.NEEDS_REVIEW: PipelineStatus.NEEDS_REVIEW,
        FinalResultStatus.COMPLETED_UNVERIFIED: PipelineStatus.COMPLETED_UNVERIFIED,
        FinalResultStatus.NOT_COMPLETED: PipelineStatus.NOT_COMPLETED,
        FinalResultStatus.UNSUPPORTED: PipelineStatus.UNSUPPORTED,
        FinalResultStatus.FAILED: PipelineStatus.FAILED,
    }[status]


def _guard_restoration_decision(
    decision: FinalResultDecision, blocking: tuple[str, ...]
) -> FinalResultDecision:
    if not blocking:
        return decision
    passed = decision.status is FinalResultStatus.PASSED_AUTOMATED_CHECKS
    return decision.model_copy(
        update={
            "status": FinalResultStatus.COMPLETED_UNVERIFIED if passed else decision.status,
            "reason_codes": blocking
            if passed
            else tuple(dict.fromkeys((*decision.reason_codes, *blocking))),
            "advisory_check_ids": (),
        }
    )


def _replay_key(
    work: CorrectionPipelineInput,
    *,
    request: EditRequest | None = None,
    compiled: CompiledEditorInstruction | None = None,
    keep_unchanged: KeepUnchangedSettings | None = None,
) -> PipelineReplayKey:
    if work.reviewed_plan is not None:
        provenance = work.reviewed_plan.provenance
        prompt_sha256, source_sha256 = provenance.prompt_sha256, provenance.source_sha256
        plan_sha256, prompt_revision = provenance.plan_sha256, provenance.prompt_revision
    else:
        descriptor, own_request = work.unplanned_dispatch, work.edit_request
        if descriptor is None or own_request is None:
            raise ValueError("a pipeline input has neither a plan nor a plan-less dispatch")
        prompt_sha256, source_sha256 = descriptor.instruction_sha256, descriptor.source_sha256
        plan_sha256, prompt_revision = descriptor.plan_sha256, own_request.prompt_revision
    return PipelineReplayKey(
        job_id=work.job_id,
        prompt_sha256=prompt_sha256,
        source_sha256=source_sha256,
        plan_sha256=plan_sha256,
        prompt_revision=prompt_revision,
        config_sha256=work.config_sha256,
        capability_id=None if request is None else request.capabilities.capability_id,
        compiler_template_sha256=(None if compiled is None else compiled.template_sha256),
        support_preview_sha256=work.support_preview_sha256,
        support_identity_sha256=_support_identity_sha256(work),
        keep_unchanged=keep_unchanged,
        keep_unchanged_requested=work.keep_unchanged_requested,
        keep_unchanged_global_edit=(
            None
            if keep_unchanged is None or request is None
            else _is_global_edit(request)
            or (
                work._reference_pass is not None
                and _requires_global_structure(request, work._reference_pass.whole_regions)
            )
        ),
    )


# Protocol-bound domain separator of the replay support identity digest.
_SUPPORT_IDENTITY_DOMAIN = b"correction-replay-support-identity-v1\0"


def _support_identity_sha256(work: CorrectionPipelineInput) -> str:
    """Digest every reviewed support fact that decides which pixels may change.

    Inputs swept (C07 attempt 3, Opus R2-1): the transported native mask and region
    guide (actual bytes, not only descriptors), the diagnostic support mask that the
    composite and the technical verifier use on every transport (the only support on
    ``none``), the region bindings, canvas and preservation modes the composite and
    result gate read, and the envelope records naming the approvals. Dilated or
    downscaled sent masks derive from these plus the bound config. Any change misses
    the replay rather than reusing an old final.
    """
    request = work.edit_request

    def digest(data: bytes | None) -> str | None:
        return None if data is None else hashlib.sha256(data).hexdigest()

    def binding(value: NativeMaskBinding | RegionGuideBinding | SoftMaskBinding | None) -> object:
        if value is None:
            return None
        return {
            "image_sha256": value.image.descriptor.sha256,
            "data_sha256": digest(value.image.data),
            "region_ids": list(value.region_ids),
            "edit_ids": list(value.edit_ids),
        }

    document = {
        "support_status": work.support_status.value,
        "support_reason_code": work.support_reason_code,
        "support_envelopes": [item.model_dump(mode="json") for item in work.support_envelopes],
        "relation_envelopes": [item.model_dump(mode="json") for item in work.relation_envelopes],
        "diagnostic_support_sha256": digest(work.diagnostic_support_mask_png),
        "requested_preservation_mode": work.requested_preservation_mode,
        "preservation_strategy": work.preservation_strategy.value,
        "regions": (
            None if request is None else [item.model_dump(mode="json") for item in request.regions]
        ),
        "mask_transport": None if request is None else request.selected_mask_transport.value,
        "native_mask": None if request is None else binding(request.native_mask),
        "region_guide": None if request is None else binding(request.region_guide),
        "canvas": None if request is None else request.canvas.model_dump(mode="json"),
        "preservation_mode": None if request is None else request.preservation_mode.value,
    }
    if request is not None and request.soft_mask is not None:
        # Only a soft-mask route carries the key, so every other identity stays unchanged.
        document["soft_mask"] = binding(request.soft_mask)
    if work.object_fit:
        # Only a fitted job carries the key, so every off identity stays unchanged.
        document["object_fit"] = [item.model_dump(mode="json") for item in work.object_fit]
    if work.user_mask_png is not None:
        # Only a masked job carries the key, so every mask-free identity stays unchanged.
        document["user_mask_sha256"] = digest(work.user_mask_png)
    if work.protected_mask_png is not None:
        # Only a protected-mask job carries the key, so every unprotected identity stays unchanged.
        document["protected_mask_sha256"] = digest(work.protected_mask_png)
    if work.dropped_edit_ids:
        # A dropped scope changes the request and the verification list: never replayed across.
        document["dropped_edit_ids"] = list(work.dropped_edit_ids)
        document["dropped_requirement_ids"] = list(work.dropped_requirement_ids)
    encoded = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(_SUPPORT_IDENTITY_DOMAIN + encoded.encode("utf-8")).hexdigest()


def editor_placed_settled(result: CorrectionPipelineResult) -> bool:
    """An editor-placed result whose only open item is its unverifiable exterior.

    Every other check passed: the gate's exact single reason, its policy stamp and the
    technical editor-placed flag must all agree (decision 291a).
    """

    decision = result.final_decision
    technical = result.technical_report
    return (
        result.status is PipelineStatus.NEEDS_REVIEW
        and result.reason_codes == (EDITOR_PLACED_UNVERIFIED_REASON,)
        and decision is not None
        and decision.editor_placed_policy is not None
        and decision.reason_codes == result.reason_codes
        and technical is not None
        and technical.editor_placed
    )


def _replay_hit(
    record: PipelineReplayRecord | None,
    key: PipelineReplayKey,
) -> CorrectionPipelineResult | None:
    if record is None or record.key != key:
        return None
    return record.result.model_copy(update={"replay_disposition": ReplayDisposition.HIT})


def _result(
    work: CorrectionPipelineInput,
    status: PipelineStatus,
    stage: PipelineStage,
    reasons: tuple[RegistryId, ...],
    key: PipelineReplayKey,
    disposition: ReplayDisposition,
    *,
    compiled: CompiledEditorInstruction | None = None,
    editor_result: EditorResult | None = None,
    technical: TechnicalVerificationReport | None = None,
    visual: VerificationReport | None = None,
    decision: FinalResultDecision | None = None,
    composite: CompositeRecord | None = None,
    restoration: KeepUnchangedEvidence | None = None,
    restored: ImagePayload | None = None,
    reference_aspect_refusal: ReferenceAspectRefusalRecord | None = None,
) -> CorrectionPipelineResult:
    return CorrectionPipelineResult(
        job_id=work.job_id,
        status=status,
        terminal_stage=stage,
        reason_codes=tuple(dict.fromkeys(reasons)),
        replay_key=key,
        replay_disposition=disposition,
        preservation_strategy=work.preservation_strategy,
        frozen_registries=VerificationValidationContext(
            requirements=work.requirements, preservation_goals=work.preservation_goals
        ),
        support_envelopes=work.support_envelopes,
        object_fit=work.object_fit,
        relation_envelopes=work.relation_envelopes,
        compiled_instruction=compiled,
        editor_result=editor_result,
        technical_report=technical,
        visual_report=visual,
        final_decision=decision,
        composite=composite,
        keep_unchanged=restoration,
        restored_candidate=restored,
        reference_aspect_refusal=reference_aspect_refusal,
        dropped_edit_ids=work.dropped_edit_ids,
        reference_pass=None if work._reference_pass is None else work._reference_pass.scope,
        chained_support="pass"
        if work._reference_pass is not None and work._reference_pass.own_support
        else None,
        stage_timings=tuple(_STAGE_TIMINGS.get() or ()),
    )


def _stage_seconds(started: float, ended: float) -> float | None:
    """Elapsed seconds between two clock readings, or None when they give none."""

    try:
        seconds = float(ended) - float(started)
    except (TypeError, ValueError, OverflowError):
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def _revoked(
    work: CorrectionPipelineInput,
    stage: PipelineStage,
    key: PipelineReplayKey,
    disposition: ReplayDisposition,
    *,
    compiled: CompiledEditorInstruction | None = None,
    error: AutoReferenceRevokedError | None = None,
) -> CorrectionPipelineResult:
    """FAILED after a revocation: no candidate, report or composite made with the bytes.

    The compiled instruction holds descriptors and text only, never reference bytes.
    """

    return _result(
        work,
        PipelineStatus.FAILED,
        stage,
        (
            error.reason_code
            if isinstance(error, AutoReferenceHandoffBusyError)
            else AUTO_REFERENCE_AUTHORITY_REVOKED,
        ),
        key,
        disposition,
        compiled=compiled,
    )


# Suffix of the composite final's image ID; the raw candidate keeps its own ID.
_COMPOSITE_IMAGE_SUFFIX = ".composite"
# Failure reason when the composite stopped but no stop condition is observed afterwards.
_COMPOSITE_INTERRUPTED = "composite_interrupted"


def _composite_image_id(raw_image_id: str) -> str:
    """Derive a distinct, bounded registry ID for the composite final image."""

    limit = 128 - len(_COMPOSITE_IMAGE_SUFFIX)
    if len(raw_image_id) <= limit:
        return raw_image_id + _COMPOSITE_IMAGE_SUFFIX
    digest = hashlib.sha256(raw_image_id.encode("utf-8")).hexdigest()[:16]
    return raw_image_id[: limit - 17] + "-" + digest + _COMPOSITE_IMAGE_SUFFIX
