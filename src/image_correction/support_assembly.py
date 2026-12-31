"""Deterministic support assembly between reviewed plans and editor requests."""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import math
import re
import time
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, Protocol

from PIL import Image
from pydantic import InstanceOf

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, validate_json_bounded

from .audit_plan import (
    PLURAL_SELECTIONS,
    AuditPlan,
    EditOperationKind,
    Recommendation,
    RegionKind,
    RegionProposal,
    RegionSelection,
    RequirementKind,
    RequirementStatus,
)
from .auto_reference_access import AutomaticReferenceEvidence
from .auto_reference_evidence import AutoItemPart, AutoReferenceOverlay
from .automatic_review import AUTOMATIC_REVIEWER_ID
from .candidate_text import Box, TextMarkShadow
from .config import ObjectFitSettings, SupportPreviewSettings
from .contracts import (
    COUNT_REMOVAL_TIE_BREAK_POLICIES,
    CorrectionPolicy,
    CountRemovalTieBreakPolicy,
    ImageSize,
)
from .correction_jobs import AutoReferenceUse
from .correction_pipeline import CorrectionPipelineInput, SupportStatus
from .count_reading_carrier import CountReadingApproval, check_carrier
from .count_source import CountSourceRecord
from .deterministic_composite import (
    PreservationStrategy,
    effective_mask_dilation_px,
    route_ineligibility,
)
from .editor_contracts import (
    CanvasMode,
    CanvasRequest,
    EditBinding,
    EditorCapabilities,
    EditorItemPart,
    EditorReferenceBinding,
    EditRequest,
    ImageDescriptor,
    ImageMediaType,
    ImagePayload,
    ImageRole,
    MaskTransport,
    NativeMaskBinding,
    PreservationBinding,
    PreservationMode,
    ReferenceSupport,
    RegionBinding,
    RegionGuideBinding,
    RegionSupportKind,
    RewrittenIntent,
    SoftMaskBinding,
)
from .editor_projection import (
    SENTENCE_TOO_LONG,
    EditorTextPlan,
    UnboundPreservationError,
    bound_requirement_ids,
    direct_sentence,
    editor_preservation,
    editor_requirements,
    membership_excluded_ids,
    membership_targets,
    preservation_bindings,
    sentence_problem,
)
from .evaluation_replay import ReviewedPlanReplay
from .image_headers import read_encoded_image_header
from .masking import (
    CandidateMaskSelection,
    EditSupportResult,
    MaskCandidate,
    PlacementGuide,
    ValidatedMask,
    build_edit_support,
    combine_masks,
    encode_binary_mask,
    intersect_masks,
    masks_overlap,
    normalized_box_to_pixels,
    select_candidate_masks,
    validate_mask_png,
)
from .object_fit import (
    OBJECT_FIT_DILATION_FORBIDDEN,
    OBJECT_FIT_MASK_UNSUPPORTED,
    OBJECT_FIT_MIXED_OPERATIONS,
    OBJECT_FIT_SCOPE_UNSUPPORTED,
    ObjectFitEvidence,
    fit_object,
)
from .reference_dispatch import EDIT_REFERENCE_PLAN_MISMATCH, EditReferencePlan
from .reference_multipass import ReferencePass
from .reference_prompt_compiler import plan_reference_subject
from .references import EDITOR_INPUT_ROLES, BindingDecision, ReferenceBinding
from .region_scope import (
    edit_has_support_in_mask,
    narrowed_plan,
    validated_drop,
    withheld_requirement_ids,
)
from .requirement_reconciliation import plan_negative_carrier_ids, plan_replaced_entity_ids
from .sam3_contracts import (
    SAM_REQUEST_MAX_QUERIES,
    NormalizedBox,
    SamCandidate,
    SamProvenance,
    SamQuery,
    SamRequest,
    SamResponse,
    SamWorkItem,
)
from .support_preview import (
    LAYOUT_CHANGING_OPERATIONS,
    EnvelopeSupportEvidence,
    PluralCandidateApproval,
    RelationEnvelopeApproval,
    RelationEnvelopeEvidence,
    RelationEnvelopeGeometry,
    RelationEnvelopeSelection,
    SupportPreviewError,
    interaction_envelope,
    relation_envelope_geometry,
    validate_frozen_preview,
)
from .user_mask import (
    OUT_OF_REGION_SCOPE_MISMATCH,
    OUT_OF_REGION_UNSUPPORTED,
    USER_MASK_EDITOR_UNSUPPORTED,
    USER_MASK_EXCLUDES_PLAN,
    UserMaskError,
)
from .user_supplied_references import (
    USER_REFERENCE_ROLE,
    USER_REFERENCE_ROLE_DESCRIPTION,
    UserSuppliedReference,
)
from .verification_contracts import (
    MAX_VERIFICATION_ITEMS,
    FrozenPreservationGoal,
    FrozenRequirement,
)

_DEFAULT_DENY_TRANSFER = "all properties not explicitly allowed"
_REGISTRY_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
# Protocol-bound ceiling shared by SamQuery and SamQueryResult wire validation.
_SAM_CANDIDATE_PROTOCOL_MAX = 128
# Safety-bound v1 relation scope (user decision 148): one reviewed group per job.
_MAX_RELATION_GROUPS = 1
# Safety-bound closed allowlist: participant dependencies a relation group may bind.
# Counts, negatives, events, attributes and global obligations never join a group.
_RELATION_DEPENDENCY_KINDS = frozenset({RequirementKind.ENTITY, RequirementKind.IDENTITY})


class SamSupportExecutor(Protocol):
    """Bounded concurrency-compatible SAM boundary used only for visible regions."""

    def segment(
        self,
        work_item: SamWorkItem,
        *,
        timeout_seconds: float,
    ) -> SamResponse: ...


@dataclass(frozen=True, slots=True)
class CandidateApproval:
    """Explicit reviewed selection bound to one exact SAM response."""

    candidate_id: str
    sam_response_sha256: str

    def __post_init__(self) -> None:
        if _REGISTRY_ID.fullmatch(self.candidate_id) is None:
            raise ValueError("candidate approval identity is invalid")
        if len(self.sam_response_sha256) != 64 or any(
            character not in "0123456789abcdef" for character in self.sam_response_sha256
        ):
            raise ValueError("candidate approval response hash is invalid")


@dataclass(frozen=True, slots=True)
class ReferenceImageEvidence:
    """Opaque bytes for one already evaluated reference asset."""

    reference_asset_id: str
    image_id: str
    data: bytes

    def __post_init__(self) -> None:
        if not self.reference_asset_id or not self.image_id:
            raise ValueError("reference image identities must not be empty")
        if type(self.data) is not bytes or not self.data:
            raise ValueError("reference image evidence must contain bytes")


def _owned_approval[
    ApprovalT: (PluralCandidateApproval, RelationEnvelopeApproval, CountSourceRecord)
](item: object, kind: type[ApprovalT], message: str) -> ApprovalT:
    """Return an evidence-owned, strictly revalidated snapshot of one approval.

    ``model_copy(update=...)`` and ``model_construct`` build the exact class without
    validation (C07 attempt 3), and a caller keeps its own reference after validation
    (C07 attempt 4, Sol R3-F1 / Opus R3-1). The evidence therefore stores only this
    rebuilt copy, built from the current content with plain ``str`` values, never the
    caller's object; a false confirmation, coerced token or hostile ``str`` subclass
    refuses here or loses its behaviour in the copy.
    """
    if type(item) is not kind:
        raise ValueError(message)
    try:
        rebuilt = validate_json_bounded(
            kind, item.model_dump_json(warnings=False), max_depth=MAX_STORED_JSON_DEPTH
        )
    except (ValueError, TypeError, AttributeError):
        raise ValueError(message) from None
    if rebuilt != item:
        raise ValueError(message)
    return rebuilt


@dataclass(frozen=True, slots=True)
class SupportAssemblyEvidence:
    """Reviewed non-model decisions needed to turn geometry into edit permission."""

    evidence_id: str
    plan_sha256: str
    source_image_id: str
    source_sha256: str
    config_sha256: str
    policy_sha256: str
    reviewed_by: str
    reviewed: bool
    frozen: bool
    accepted_candidates: Mapping[str, CandidateApproval] = MappingProxyType({})
    approved_placement_region_ids: frozenset[str] = frozenset()
    approved_global_region_ids: frozenset[str] = frozenset()
    protected_masks: tuple[bytes, ...] = ()
    protected_evidence_complete: bool = False
    reference_bindings: tuple[ReferenceBinding, ...] = ()
    reference_images: Mapping[
        str, ReferenceImageEvidence | InstanceOf[AutomaticReferenceEvidence]
    ] = MappingProxyType({})
    plural_candidates: Mapping[str, PluralCandidateApproval] = MappingProxyType({})
    preview_artifact_id: str | None = None
    preview_sha256: str | None = None
    # N055 v4 relation certificates; empty keeps every earlier meaning unchanged.
    relation_envelopes: tuple[RelationEnvelopeApproval, ...] = ()
    # Decision 304 method B: the automatic grant's SAM source counts of relative COUNT
    # requirements, one per requirement; empty keeps the stored bytes unchanged.
    count_sources: tuple[CountSourceRecord, ...] = ()
    # T-LANG-MODEL-FIRST G2d: the ledger's checked count readings and the planner's language tags,
    # derived at authorization time and bound by their digest (never carried by the plan, which a
    # model replies with); empty and omitted keeps every stored byte unchanged.
    count_readings: tuple[CountReadingApproval, ...] = ()
    count_languages: tuple[str, ...] = ()
    count_readings_sha256: str | None = None

    def __post_init__(self) -> None:
        # A digest that does not match, a malformed reading or tag refuses (ValueError subclass).
        check_carrier(self.count_readings, self.count_languages, self.count_readings_sha256)
        if type(self.count_sources) is not tuple:
            raise ValueError("count source records are invalid")
        sources = tuple(
            _owned_approval(item, CountSourceRecord, "count source records are invalid")
            for item in self.count_sources
        )
        object.__setattr__(self, "count_sources", sources)
        if len({item.requirement_id for item in sources}) != len(sources):
            raise ValueError("count source records must name each requirement once")
        if sources and (
            self.reviewed_by != AUTOMATIC_REVIEWER_ID
            or any(item.source_sha256 != self.source_sha256 for item in sources)
        ):
            # A person's evidence never carries a count record; each binds this source.
            raise ValueError("count source records are invalid")
        accepted = dict(self.accepted_candidates)
        images = dict(self.reference_images)
        if type(self.relation_envelopes) is not tuple:
            raise ValueError("relation envelope approvals are invalid")
        relations = tuple(
            _owned_approval(
                item, RelationEnvelopeApproval, "relation envelope approvals are invalid"
            )
            for item in self.relation_envelopes
        )
        # Only the owned snapshots are stored and read by assembly (C07 attempt 4).
        object.__setattr__(self, "relation_envelopes", relations)
        if len({item.group_id for item in relations}) != len(relations):
            raise ValueError("relation envelope groups must be unique")
        if relations and self.preview_artifact_id is None:
            raise ValueError("relation approvals require a frozen preview")
        plural: dict[str, PluralCandidateApproval] = {}
        for key, value in dict(self.plural_candidates).items():
            owned = _owned_approval(
                value, PluralCandidateApproval, "plural approval region binding is invalid"
            )
            # The key must be a plain ``str`` equal to the owned region ID; the stored
            # mapping is re-keyed by that owned ID so no caller key object survives.
            if type(key) is not str or key != owned.region_id or owned.region_id in plural:
                raise ValueError("plural approval region binding is invalid")
            plural[owned.region_id] = owned
        if (self.preview_artifact_id is None) != (self.preview_sha256 is None):
            raise ValueError("preview identity and digest must be supplied together")
        if self.preview_artifact_id is not None and (
            _REGISTRY_ID.fullmatch(self.preview_artifact_id) is None
            or re.fullmatch(r"[0-9a-f]{64}", self.preview_sha256 or "") is None
        ):
            raise ValueError("preview identity or digest is invalid")
        if plural and self.preview_artifact_id is None:
            raise ValueError("plural approvals require a frozen preview")
        object.__setattr__(self, "plural_candidates", MappingProxyType(plural))
        if any(
            not key or not isinstance(value, CandidateApproval) for key, value in accepted.items()
        ):
            raise ValueError("accepted SAM candidate evidence is invalid")
        if any(key != value.reference_asset_id for key, value in images.items()):
            raise ValueError("reference image evidence key does not match its asset")
        if type(self.protected_evidence_complete) is not bool:
            raise ValueError("protected evidence completeness must be boolean")
        if (
            not self.reviewed
            or not self.frozen
            or _REGISTRY_ID.fullmatch(self.evidence_id) is None
            or _REGISTRY_ID.fullmatch(self.reviewed_by) is None
            or _REGISTRY_ID.fullmatch(self.source_image_id) is None
        ):
            raise ValueError("support evidence must be explicitly reviewed and frozen")
        for digest in (
            self.plan_sha256,
            self.source_sha256,
            self.config_sha256,
            self.policy_sha256,
        ):
            if len(digest) != 64 or any(
                character not in "0123456789abcdef" for character in digest
            ):
                raise ValueError("support evidence binding digest is invalid")
        if any(type(mask) is not bytes for mask in self.protected_masks):
            raise ValueError("protected masks must be bytes")
        if any(
            not isinstance(value, frozenset)
            for value in (
                self.approved_placement_region_ids,
                self.approved_global_region_ids,
            )
        ):
            raise ValueError("support approval registries must be immutable sets")
        object.__setattr__(self, "accepted_candidates", MappingProxyType(accepted))
        object.__setattr__(self, "reference_images", MappingProxyType(images))


@dataclass(frozen=True, slots=True)
class SupportAssemblyRequest:
    """Trusted application inputs whose identities are bound into the result."""

    job_id: str
    source_image_id: str
    source_bytes: bytes
    reviewed_plan: ReviewedPlanReplay
    capabilities: EditorCapabilities | None
    policy: CorrectionPolicy
    evidence: SupportAssemblyEvidence | None
    expected_sam_provenance: SamProvenance | None
    max_image_pixels: int
    # Set by the caller from ``correction.service.support_timeout_seconds``; no source default.
    sam_timeout_seconds: float
    sam_max_candidates: int
    editor_seed: int | None = None
    deadline_monotonic: float | None = None
    support_preview_settings: SupportPreviewSettings | None = None
    frozen_support_preview: bytes | None = None
    # R3-A3: set only on a route attempt (never in a stored authorization); its
    # assignments append automatic reference ids after each edit's reviewed ones.
    auto_references: AutoReferenceOverlay | None = None
    # Registry-minted, never serialized: the only authority that dispatches the
    # automatic reference bytes this request carries (``AutoReferenceUse``).
    # ``InstanceOf`` lets the authorization adapter build a schema for an opaque object;
    # the encoder refuses any request that carries one.
    auto_reference_use: InstanceOf[AutoReferenceUse] | None = None
    # Decision 384: the job's verified user edit mask (255 = editable), set only on a route
    # attempt from the re-verified request assets and never stored in an authorization. It
    # clips the planned support (``union AND mask``); it never widens it.
    user_mask: bytes | None = None
    # B4a (decisions 375-378, 384): the reviewed edits left out because their own support lies
    # wholly outside the user mask. ``None`` asks assembly to discover them; a tuple is a
    # declaration that assembly checks against the geometry (a difference is refused, never
    # trusted). Set only on a route attempt, in plan order, and never stored in an authorization.
    dropped_edit_ids: tuple[str, ...] | None = None
    # E1c (decision 497): the job's user-supplied references, re-read and re-hashed per route
    # attempt from the job's own artifacts and never stored in an authorization. Each is sent
    # first to every kept edit as a plain payload, before any reviewed or automatic reference.
    user_references: tuple[UserSuppliedReference, ...] | None = None
    # R3-MERGED-VLM M3b: the bound edit rewrite of the first full-plan pass, read by the route
    # from the hash-bound durable bundle. Set only on a route attempt, never stored in an
    # authorization; it is added to the editor request and changes no support or mask.
    rewritten_intent: RewrittenIntent | None = None
    # Resolved from the durable review bundle when a route loads its authorization.
    edit_reference_plan: EditReferencePlan | None = None
    # R3-OBJECT-FIT (decisions 473, 474): the profile's ``correction.object_fit``, set by the
    # review operator. ``None`` and a disabled block both leave every support untouched.
    object_fit_settings: ObjectFitSettings | None = None
    # RC-5 (decision 315): ``correction.review.automatic_count_removal.tie_break_policy``.
    # ``None`` when automatic count removal is disabled/manual; refused when a count region runs.
    count_removal_tie_break_policy: CountRemovalTieBreakPolicy | None = None
    # EDITTEXT (decision 1064): the profile's ``correction.editor_text`` for this job and route,
    # set by the review operator and re-derived by the registry. ``None`` is today's checklist.
    editor_text: EditorTextPlan | None = None

    def __post_init__(self) -> None:
        if not self.job_id or not self.source_image_id:
            raise ValueError("support assembly identities must not be empty")
        if self.editor_text is not None and not isinstance(self.editor_text, EditorTextPlan):
            raise ValueError("support assembly editor text plan is invalid")
        if (
            self.count_removal_tie_break_policy is not None
            and self.count_removal_tie_break_policy not in COUNT_REMOVAL_TIE_BREAK_POLICIES
        ):
            raise ValueError("support assembly count removal tie-break policy is invalid")
        # A disabled block is the same request as none, so an authorization that omits it
        # (off keeps today's stored bytes) reloads equal to the request that was stored.
        if self.object_fit_settings is not None and not self.object_fit_settings.enabled:
            object.__setattr__(self, "object_fit_settings", None)
        if self.rewritten_intent is not None and not isinstance(
            self.rewritten_intent, RewrittenIntent
        ):
            raise ValueError("support assembly rewritten intent is invalid")
        if self.dropped_edit_ids is not None:
            if (
                type(self.dropped_edit_ids) is not tuple
                or not isinstance(self.reviewed_plan, ReviewedPlanReplay)
                or validated_drop(self.reviewed_plan.plan, self.dropped_edit_ids)
                != self.dropped_edit_ids
            ):
                raise ValueError("support assembly dropped edits must be reviewed edits in order")
            if self.dropped_edit_ids and self.user_mask is None:
                raise ValueError("support assembly drops an edit only for a masked job")
        if self.user_mask is not None and (type(self.user_mask) is not bytes or not self.user_mask):
            raise ValueError("support assembly user mask must contain immutable bytes")
        if self.user_references is not None and (
            type(self.user_references) is not tuple
            or not self.user_references
            or any(type(item) is not UserSuppliedReference for item in self.user_references)
            or len({item.sha256 for item in self.user_references}) != len(self.user_references)
        ):
            raise ValueError("support assembly user references are invalid")
        if self.user_references is not None and isinstance(self.reviewed_plan, ReviewedPlanReplay):
            # A user id is derived from its digest; an id a reviewed edit already names would
            # make two references one.
            named = {
                value for edit in self.reviewed_plan.plan.edits for value in edit.reference_ids
            }
            if named & {item.reference_id for item in self.user_references}:
                raise ValueError("support assembly user references are invalid")
        if self.auto_reference_use is not None and not isinstance(
            self.auto_reference_use, AutoReferenceUse
        ):
            raise ValueError("support automatic reference use authority is invalid")
        # Exact identity/subject admission belongs to the accessor, not InstanceOf.
        if self.auto_references is not None:
            if not isinstance(self.auto_references, AutoReferenceOverlay):
                raise ValueError("support automatic references are invalid")
            if isinstance(self.reviewed_plan, ReviewedPlanReplay):
                planned = {edit.id: edit for edit in self.reviewed_plan.plan.edits}
                if any(
                    item.edit_id not in planned
                    or set(item.reference_asset_ids) & set(planned[item.edit_id].reference_ids)
                    for item in self.auto_references.assignments
                ):
                    raise ValueError("automatic reference assignments must extend reviewed edits")
        if self.support_preview_settings is not None and not isinstance(
            self.support_preview_settings, SupportPreviewSettings
        ):
            raise ValueError("support preview settings are invalid")
        if (
            self.frozen_support_preview is not None
            and type(self.frozen_support_preview) is not bytes
        ):
            raise ValueError("frozen support preview must contain immutable bytes")
        if type(self.source_bytes) is not bytes or not self.source_bytes:
            raise ValueError("support assembly source bytes are missing")
        if not isinstance(self.reviewed_plan, ReviewedPlanReplay):
            raise ValueError("support assembly requires a reviewed plan replay")
        if self.capabilities is not None and not isinstance(self.capabilities, EditorCapabilities):
            raise ValueError("support assembly capabilities are invalid")
        if not isinstance(self.policy, CorrectionPolicy):
            raise ValueError("support assembly policy is invalid")
        if self.evidence is not None and not isinstance(self.evidence, SupportAssemblyEvidence):
            raise ValueError("support assembly evidence is invalid")
        if type(self.max_image_pixels) is not int or self.max_image_pixels < 1:
            raise ValueError("support assembly pixel bound is invalid")
        if self.editor_seed is not None and (
            type(self.editor_seed) is not int or not 0 <= self.editor_seed <= 0x7FFF_FFFF_FFFF_FFFF
        ):
            raise ValueError("support assembly editor seed is invalid")
        if (
            isinstance(self.sam_timeout_seconds, bool)
            or not isinstance(self.sam_timeout_seconds, (int, float))
            or not (math.isfinite(self.sam_timeout_seconds) and self.sam_timeout_seconds > 0)
        ):
            raise ValueError("support assembly SAM timeout is invalid")
        if (
            isinstance(self.sam_max_candidates, bool)
            or not isinstance(self.sam_max_candidates, int)
            or not 1 <= self.sam_max_candidates <= _SAM_CANDIDATE_PROTOCOL_MAX
        ):
            raise ValueError("support assembly SAM candidate budget is invalid")
        if self.deadline_monotonic is not None and not math.isfinite(self.deadline_monotonic):
            raise ValueError("support assembly deadline is invalid")


@dataclass(frozen=True, slots=True)
class _SupportFailure:
    status: SupportStatus
    reason: str


def assemble_correction_pipeline_input(
    request: SupportAssemblyRequest,
    *,
    preservation_strategy: PreservationStrategy,
    sam_executor: SamSupportExecutor | None = None,
    cancel_requested: Callable[[], bool] = lambda: False,
    monotonic: Callable[[], float] = time.monotonic,
    min_host_contact_fraction: float | None = None,
    host_contact_base_fraction: float,
    placement_authority: object = None,
    reference_pass: ReferencePass | None = None,
    text_plan_sha256: str | None = None,
    text_mark_shadow: TextMarkShadow | None = None,
) -> CorrectionPipelineInput:
    """Create one pipeline input, stopping conservatively on missing support.

    ``preservation_strategy`` is the selected route's explicit strategy. Under
    ``deterministic_composite`` the editor is asked for semantic preservation and the
    policy's pixel-exact requirement is enforced later on the verified composite final.

    ``host_contact_base_fraction`` is required: it is the profile's
    ``placement_planning.host_contact_base_fraction`` (``1.0`` is the explicit neutral value a
    caller passes when placement is not configured), never a default of this function.

    ``min_host_contact_fraction`` is the configured
    ``placement_planning.min_host_contact_fraction`` (see
    ``placement_host_contact_fraction``). An added object located on a visible host
    needs that share of its footprint on the host mask SAM found. None means placement
    is not configured, so such an object routes to review instead of being checked
    against an assumed threshold.

    The request deadline bounds support assembly only. No pipeline input leaves this
    function as READY with an edit request once ``monotonic()`` is at or past that
    deadline, so a late assembly tail cannot be carried onto a later stage's budget.
    """

    work = _assemble_support(
        request,
        preservation_strategy=preservation_strategy,
        sam_executor=sam_executor,
        cancel_requested=cancel_requested,
        monotonic=monotonic,
        min_host_contact_fraction=min_host_contact_fraction,
        host_contact_base_fraction=host_contact_base_fraction,
        placement_authority=placement_authority,
        reference_pass=reference_pass,
        text_plan_sha256=text_plan_sha256,
        text_mark_shadow=text_mark_shadow,
    )
    # The single completion guard: every READY return of ``_assemble_support`` (visible,
    # host subregion, approved placement, global, frozen preview and plural) passes here.
    if (
        work.support_status is SupportStatus.READY
        and work.edit_request is not None
        and request.deadline_monotonic is not None
        and monotonic() >= request.deadline_monotonic
    ):
        return _expired_support_input(work)
    return work


def _expired_support_input(work: CorrectionPipelineInput) -> CorrectionPipelineInput:
    """Rebuild READY work as a support refusal, dropping every edit-bound artifact."""

    fields = {name: getattr(work, name) for name in CorrectionPipelineInput.model_fields}
    fields.update(
        support_status=SupportStatus.NEEDS_REVIEW,
        support_reason_code="support_deadline_expired",
        edit_request=None,
        diagnostic_support_mask_png=None,
        support_envelopes=(),
    )
    return CorrectionPipelineInput(**fields)


def frozen_requirements(plan: AuditPlan, *, automatic_boxes: bool) -> tuple[FrozenRequirement, ...]:
    """The post-edit applicability of every plan requirement, frozen at support assembly.

    Decision 562: the object a violated negative removes or replaces is gone after a faithful
    edit, so its own entity row is frozen inapplicable (the verifier reads it not_applicable)
    while the negative stays mandatory and carries the check.
    """

    replaced = plan_replaced_entity_ids(plan)
    carriers = plan_negative_carrier_ids(plan)
    return tuple(
        FrozenRequirement(
            requirement_id=item.id,
            mandatory=True,
            applicable=item.id not in replaced
            and item.id not in carriers
            and (automatic_boxes or item.status is not RequirementStatus.NOT_APPLICABLE),
            placer_not_applicable=automatic_boxes
            and item.id not in carriers
            and item.status is RequirementStatus.NOT_APPLICABLE,
        )
        for item in plan.requirements
    )


def _assemble_support(
    request: SupportAssemblyRequest,
    *,
    preservation_strategy: PreservationStrategy,
    sam_executor: SamSupportExecutor | None,
    cancel_requested: Callable[[], bool],
    monotonic: Callable[[], float],
    min_host_contact_fraction: float | None,
    host_contact_base_fraction: float,
    placement_authority: object,
    reference_pass: ReferencePass | None,
    text_plan_sha256: str | None,
    text_mark_shadow: TextMarkShadow | None,
) -> CorrectionPipelineInput:
    """Build the pipeline input; the public wrapper enforces the completion deadline."""

    if not isinstance(preservation_strategy, PreservationStrategy):
        raise TypeError("support assembly requires an explicit preservation strategy")
    if min_host_contact_fraction is not None and (
        isinstance(min_host_contact_fraction, bool)
        or not isinstance(min_host_contact_fraction, (int, float))
        or not 0.0 < min_host_contact_fraction <= 1.0
    ):
        raise ValueError("support assembly host contact fraction is invalid")
    if (
        isinstance(host_contact_base_fraction, bool)
        or not isinstance(host_contact_base_fraction, (int, float))
        or not math.isfinite(host_contact_base_fraction)
        or not 0.0 < host_contact_base_fraction <= 1.0
    ):
        raise ValueError("support assembly host contact base fraction is invalid")
    strategy = preservation_strategy
    plan = request.reviewed_plan.plan
    if hashlib.sha256(request.source_bytes).hexdigest() != (
        request.reviewed_plan.provenance.source_sha256
    ):
        raise ValueError("source bytes do not match reviewed plan provenance")
    # T-PLACE-NA: only the registry-minted authority of an automatic boxes placement (never an
    # F4 child, editor-placed job or missing authority) keeps a placer-not_applicable row open
    # for the independent verifier; every other job freezes it inapplicable as planned.
    from .placement_authority import RegistryResolvedPlacement

    automatic_boxes = (
        type(placement_authority) is RegistryResolvedPlacement
        and placement_authority.automatic is True
    )
    requirements = frozen_requirements(plan, automatic_boxes=automatic_boxes)
    preservation, frozen_preservation, preservation_by_text = _preservation_bindings(plan)
    if plan.recommendation is Recommendation.UNCHANGED:
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            SupportStatus.READY,
            None,
            None,
        )
    if plan.recommendation is Recommendation.REVIEW:
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            SupportStatus.NEEDS_REVIEW,
            "reviewed_plan_requires_review",
            None,
        )
    if cancel_requested():
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            SupportStatus.NEEDS_REVIEW,
            "support_cancelled",
            None,
        )
    source = _source_payload(request)
    preflight = _preflight(request, strategy, placement_authority=placement_authority)
    if preflight is not None:
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            preflight.status,
            preflight.reason,
            None,
        )
    references = _reference_bindings(request, source.descriptor.size, reference_pass)
    if isinstance(references, _SupportFailure):
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            references.status,
            references.reason,
            None,
        )
    shadow_source = None if text_mark_shadow is None else text_mark_shadow.start(source, None)
    resolved_support = _resolve_regions(
        request,
        source,
        sam_executor,
        cancel_requested=cancel_requested,
        monotonic=monotonic,
        min_host_contact_fraction=min_host_contact_fraction,
        host_contact_base_fraction=host_contact_base_fraction,
    )
    if isinstance(resolved_support, _SupportFailure):
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            resolved_support.status,
            resolved_support.reason,
            None,
        )
    region_masks, frozen_response = resolved_support
    relation = _relation_support(request, source.descriptor.size, region_masks, frozen_response)
    if isinstance(relation, _SupportFailure):
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            relation.status,
            relation.reason,
            None,
        )
    relation_masks = tuple(mask.png for _, mask in relation)
    scope = _out_of_region_scope(request, source, region_masks, relation, reference_pass)
    if isinstance(scope, _SupportFailure):
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            scope.status,
            scope.reason,
            None,
        )
    dropped = scope
    fitted = _apply_object_fit(
        request, strategy, source, region_masks, relation_masks, narrowed_plan(plan, dropped)
    )
    if isinstance(fitted, _SupportFailure):
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            fitted.status,
            fitted.reason,
            None,
        )
    region_masks, object_fit = fitted
    box_margin_fraction, min_mask_inside_fraction = _selector_scope_thresholds(
        request.support_preview_settings
    )
    if any(
        region.source_selector_box_xyxy_norm is not None
        and region.id in region_masks
        and not _within_selector_box(
            region_masks[region.id],
            region.source_selector_box_xyxy_norm,
            box_margin_fraction=box_margin_fraction,
            min_mask_inside_fraction=min_mask_inside_fraction,
        )
        for region in plan.regions
    ):
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            SupportStatus.NEEDS_REVIEW,
            "source_selector_mask_scope",
            None,
        )
    dropped_requirements = withheld_requirement_ids(plan, dropped)
    if dropped:
        # Narrow after full-plan admission (evidence, approvals and SAM bind the full plan):
        # the editor sees the kept edits only, and the dropped requirements stay verified.
        references = _reference_bindings(request, source.descriptor.size, reference_pass, dropped)
        if isinstance(references, _SupportFailure):
            return _pipeline_input(
                request,
                strategy,
                requirements,
                frozen_preservation,
                references.status,
                references.reason,
                None,
            )
        preservation, frozen_preservation, preservation_by_text = _preservation_bindings(
            narrowed_plan(plan, dropped)
        )
    try:
        edit_request = _edit_request(
            request,
            strategy,
            source,
            preservation,
            preservation_by_text,
            references,
            region_masks,
            relation_masks=relation_masks,
            reference_pass=reference_pass,
            dropped=dropped,
        )
        support_view = narrowed_plan(plan, dropped)
        diagnostic_support = combine_masks(
            (
                *(
                    region_masks[region_id].png
                    for region_id in _effective_region_ids(
                        support_view
                        if reference_pass is None
                        else support_view.model_copy(
                            update={
                                "edits": tuple(
                                    edit
                                    for edit in support_view.edits
                                    if edit.id in reference_pass.edit_ids
                                )
                            }
                        )
                    )
                ),
                *relation_masks,
            ),
            width=source.descriptor.size.width,
            height=source.descriptor.size.height,
        )
        diagnostic_support = _clip_to_user_mask(request, diagnostic_support)
        # Decision 289a: an editor-placed region is a full-canvas stand-in, never support
        # evidence; without a diagnostic mask the leakage check stays unverifiable.
        diagnostic_support_mask_png = (
            None
            if any(region.kind is RegionKind.EDITOR_PLACED for region in plan.regions)
            else diagnostic_support.png
        )
    except UserMaskError as error:
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            SupportStatus.NEEDS_REVIEW,
            error.code,
            None,
        )
    except UnboundPreservationError:
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            SupportStatus.NEEDS_REVIEW,
            "editor_preservation_provenance_unbound",
            None,
        )
    except ValueError:
        return _pipeline_input(
            request,
            strategy,
            requirements,
            frozen_preservation,
            SupportStatus.NEEDS_REVIEW,
            "edit_request_binding_invalid",
            None,
        )
    if relation:
        # Decision 148: the configured cap also bounds the final combined support, so
        # small relation and ordinary masks cannot launder a large edit together.
        assert request.support_preview_settings is not None
        size = source.descriptor.size
        if diagnostic_support.area_pixels > (
            request.support_preview_settings.max_envelope_fraction * size.width * size.height
        ):
            return _pipeline_input(
                request,
                strategy,
                requirements,
                frozen_preservation,
                SupportStatus.NEEDS_REVIEW,
                "relation_support_area_exceeded",
                None,
            )
    protected_mask = (
        None
        if request.evidence is None
        else _protected_mask(request.evidence.protected_masks, source.descriptor.size)
    )
    work = _pipeline_input(
        request,
        strategy,
        requirements,
        frozen_preservation,
        SupportStatus.READY,
        None,
        edit_request,
        diagnostic_support_mask_png=diagnostic_support_mask_png,
        protected_mask_png=None if protected_mask is None else protected_mask.png,
        dropped_edit_ids=dropped,
        dropped_requirement_ids=dropped_requirements,
        object_fit=object_fit,
        relation_envelopes=tuple(evidence for evidence, _ in relation),
        support_envelopes=tuple(
            EnvelopeSupportEvidence(
                region_id=region_id,
                envelope_sha256=region_masks[region_id].sha256,
                area_pixels=region_masks[region_id].area_pixels,
                box_xyxy=(
                    region_masks[region_id].box.x0,
                    region_masks[region_id].box.y0,
                    region_masks[region_id].box.x1,
                    region_masks[region_id].box.y1,
                ),
            )
            for region_id, approval in (
                request.evidence.plural_candidates.items() if request.evidence is not None else ()
            )
            if approval.approve_envelope and len(approval.candidate_ids) > 1
        ),
    )
    work._text_shadow_source = shadow_source
    if text_plan_sha256 and diagnostic_support_mask_png is not None and not relation:
        work._text_plan_sha256 = text_plan_sha256
        work._text_regions = _reviewed_text_regions(
            request, support_view, edit_request, region_masks
        )
    return work


def _reviewed_text_regions(
    request: SupportAssemblyRequest,
    plan: AuditPlan,
    editor: EditRequest,
    masks: Mapping[str, ValidatedMask],
) -> dict[str, Box]:
    """Bind exact rectangular rendered support through admitted edit/region assignments."""
    plan_edits = {edit.id: edit for edit in plan.edits}
    bindings = {region.region_id: region for region in editor.regions}
    size = editor.source.descriptor.size
    by_requirement: dict[str, set[Box | None]] = {}
    for edit in editor.edits:
        effective = set(
            _effective_region_ids(plan.model_copy(update={"edits": (plan_edits[edit.edit_id],)}))
        )
        for requirement_id in edit.requirement_ids:
            boxes = by_requirement.setdefault(requirement_id, set())
            regions = [
                bindings[region_id]
                for region_id in edit.region_ids
                if region_id in effective and requirement_id in bindings[region_id].requirement_ids
            ]
            if not regions or any(
                item.support_kind in {RegionSupportKind.EDITOR_PLACED, RegionSupportKind.GLOBAL}
                for item in regions
            ):
                boxes.add(None)
                continue
            try:
                support = _clip_to_user_mask(
                    request,
                    combine_masks(
                        tuple(masks[item.region_id].png for item in regions),
                        width=size.width,
                        height=size.height,
                    ),
                )
            except (ValueError, UserMaskError):
                boxes.add(None)
                continue
            box = support.box
            boxes.add(
                (box.x0, box.y0, box.x1, box.y1)
                if 0 < support.area_pixels == (box.x1 - box.x0) * (box.y1 - box.y0)
                else None
            )
    return {
        key: exact
        for key, boxes in by_requirement.items()
        if len(boxes) == 1 and (exact := next(iter(boxes))) is not None
    }


def _preflight(
    request: SupportAssemblyRequest,
    strategy: PreservationStrategy,
    *,
    placement_authority: object = None,
) -> _SupportFailure | None:
    plan = request.reviewed_plan.plan
    capabilities = request.capabilities
    evidence = request.evidence
    if capabilities is None:
        return _SupportFailure(SupportStatus.UNSUPPORTED, "editor_capabilities_unavailable")
    if request.user_mask is not None and capabilities.mask_transport is MaskTransport.NONE:
        # A mask-free editor would drop the user's mask; the job is never served by it.
        return _SupportFailure(SupportStatus.UNSUPPORTED, USER_MASK_EDITOR_UNSUPPORTED)
    if evidence is None:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "support_evidence_missing")
    provenance = request.reviewed_plan.provenance
    if (
        evidence.plan_sha256 != provenance.plan_sha256
        or evidence.source_image_id != request.source_image_id
        or evidence.source_sha256 != provenance.source_sha256
        or evidence.config_sha256 != provenance.config_sha256
        or evidence.policy_sha256 != policy_sha256(request.policy)
        or evidence.reviewed_by != provenance.reviewed_by
    ):
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "support_evidence_stale")
    refused = sentence_problem(request.editor_text, provenance.prompt_sha256)
    if refused is not None:
        # A sentence that is not the bound prompt is never replaced, and a long one never cut.
        return _SupportFailure(
            SupportStatus.UNSUPPORTED
            if refused == SENTENCE_TOO_LONG
            else SupportStatus.NEEDS_REVIEW,
            refused,
        )
    if not evidence.protected_evidence_complete:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "protected_evidence_incomplete")
    if not request.policy.allow_layout_change and any(
        edit.operation in LAYOUT_CHANGING_OPERATIONS for edit in plan.edits
    ):
        return _SupportFailure(SupportStatus.UNSUPPORTED, "layout_change_not_permitted")
    object_fit_active = (
        request.object_fit_settings is not None
        and request.object_fit_settings.enabled
        and any(edit.operation is EditOperationKind.REPLACE for edit in plan.edits)
    )
    effective_dilation = effective_mask_dilation_px(
        strategy,
        plan,
        evidence,
        object_fit_active=object_fit_active,
    )
    if (
        any(approval.approve_envelope for approval in evidence.plural_candidates.values())
        and effective_dilation
    ):
        # A second downstream dilation is outside the approved envelope boundary.
        return _SupportFailure(SupportStatus.UNSUPPORTED, "envelope_transform_unqualified")
    relation_problem = _relation_preflight(request, strategy)
    if relation_problem is not None:
        return relation_problem
    if (
        any(item.selection in PLURAL_SELECTIONS for item in plan.regions)
        and evidence.preview_artifact_id is None
    ):
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_frozen_preview_missing")
    if capabilities.mask_transport not in {
        MaskTransport.NONE,
        MaskTransport.NATIVE_MASK,
        MaskTransport.VISUAL_HINT,
        MaskTransport.SOFT_ALPHA_MASK,
    }:
        return _SupportFailure(SupportStatus.UNSUPPORTED, "mask_transport_unavailable")
    if any(item.source_selector_box_xyxy_norm is not None for item in plan.regions) and (
        capabilities.mask_transport is not MaskTransport.NATIVE_MASK
        or (strategy.mask_dilation_scope == "all" and effective_dilation != 0)
    ):
        return _SupportFailure(SupportStatus.UNSUPPORTED, "source_selector_mask_transform")
    if any(item.selection is RegionSelection.COUNT for item in plan.regions):
        # F2, safety-bound: only a hard mask keeps the kept instances out of the edit; a
        # mask-free or hint route would remove an unapproved instance or none, and a
        # dilation band could reach a kept instance beside a removed one.
        if capabilities.mask_transport is not MaskTransport.NATIVE_MASK:
            return _SupportFailure(SupportStatus.UNSUPPORTED, "count_removal_mask_unsupported")
        if effective_dilation:
            return _SupportFailure(SupportStatus.UNSUPPORTED, "count_removal_dilation_forbidden")
        # Decision 302b: the removal is one plan edit and may share its editor request with
        # other edits (an overlapping region included); the pass and whole verifications
        # check the count and every kept instance, so no mixed-plan refusal applies here.
    placement_ids = {item.id for item in plan.regions if item.kind is RegionKind.PLACEMENT}
    global_ids = {item.id for item in plan.regions if item.kind is RegionKind.GLOBAL}
    editor_ids = {item.id for item in plan.regions if item.kind is RegionKind.EDITOR_PLACED}
    # The shared eligibility rule (coordinator skip, operator authorization and this
    # refusal can never disagree): a composite delivers exact outside pixels only for a
    # local edit; a global edit keeps the raw candidate, which only a certified native
    # backend could make exact. Decision 289a: with no box there is no mask to send, so
    # a mask-bound route would edit an unapproved area or none; only a route that sends
    # no mask may place content (``editor_placed_route_mask_bound``).
    from image_correction.global_edits import plan_has_global_removal

    ineligible = route_ineligibility(
        strategy=strategy.name,
        supports_pixel_exact=capabilities.supports_pixel_exact,
        preservation_mode=request.policy.preservation_mode,
        global_edit=bool(global_ids),
        editor_placed=bool(editor_ids),
        mask_free=capabilities.mask_transport is MaskTransport.NONE,
        # The capacity-one, editor-placed-only fact (decision 300) is a route binding, not
        # a capability (Gemini also advertises capacity one); the coordinator, the
        # operator mint and the route executor that hold the binding enforce it.
        editor_placed_only=False,
        # Decision 943: an attested whole-image removal is one maskless edit; a mask-bound
        # route refuses it here instead of running it as a masked edit.
        global_removal=request.policy.attested_global_removal and plan_has_global_removal(plan),
    )
    if ineligible is not None:
        return _SupportFailure(SupportStatus.UNSUPPORTED, ineligible)
    if placement_ids | editor_ids != evidence.approved_placement_region_ids:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "placement_evidence_missing")
    if global_ids:
        from image_correction.global_edits import approved_global_regions

        try:
            approved_global_regions(
                plan,
                request_permission=request.policy.allow_global_edit,
                deployment_permission=True,
                attested_global_removal=request.policy.attested_global_removal,
            )
        except ValueError:
            return _SupportFailure(SupportStatus.UNSUPPORTED, "global_edit_not_permitted")
    if global_ids != evidence.approved_global_region_ids:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "global_evidence_missing")
    # R3 invariant I1 (user decision 148): an edit that introduces content (a declared ADD,
    # or any edit touching an entity that SOURCE does not show) executes only under the
    # registry authority that an attested v2 F4 decision mints, whatever its label or
    # region family; ``approved_scope`` never exempts it. A placement footprint or host
    # subregion is otherwise usable only by a spatial edit (reshape_pose, relation,
    # interaction) of observed content, which keeps its pre-R3 ``approved_scope`` route.
    from .placement_authority import plan_content, plan_edit_facts

    content = plan_content(plan_edit_facts(plan))
    if content == "forbidden":
        return _SupportFailure(SupportStatus.UNSUPPORTED, "placement_not_permitted")
    if editor_ids:
        # Decision 289a: the registry-resolved editor-placed authority is the only one;
        # it binds no box, capability or seed because the editor places the content.
        from .placement_authority import (
            RegistryResolvedEditorPlacement,
            editor_placement_authorizes_plan,
        )

        if not editor_placement_authorizes_plan(placement_authority, plan, request.policy):
            return _SupportFailure(SupportStatus.UNSUPPORTED, "placement_not_permitted")
        assert isinstance(placement_authority, RegistryResolvedEditorPlacement)
        if (
            placement_authority.job_id != request.job_id
            or placement_authority.config_sha256 != provenance.config_sha256
            or placement_authority.region_ids != evidence.approved_placement_region_ids
        ):
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "placement_authority_stale")
    elif content == "introduces" or (
        placement_ids and request.policy.placement_approval != "approved_scope"
    ):
        from .placement_authority import RegistryResolvedPlacement, placement_authorizes_plan

        if not placement_authorizes_plan(placement_authority, plan, request.policy):
            return _SupportFailure(SupportStatus.UNSUPPORTED, "placement_not_permitted")
        assert isinstance(placement_authority, RegistryResolvedPlacement)
        # Safety-bound: an accepted box cannot authorize an expanded mask band.
        if effective_dilation != 0:
            return _SupportFailure(
                SupportStatus.UNSUPPORTED, "placement_support_dilation_forbidden"
            )
        if (
            placement_authority.job_id != request.job_id
            or placement_authority.config_sha256 != provenance.config_sha256
            or placement_authority.region_ids != evidence.approved_placement_region_ids
            or placement_authority.capability_id != capabilities.capability_id
            or placement_authority.editor_seed != request.editor_seed
        ):
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "placement_authority_stale")
    if global_ids and not request.policy.allow_global_edit:
        return _SupportFailure(SupportStatus.UNSUPPORTED, "global_edit_not_permitted")
    if any(item.kind is RegionKind.EXISTING for item in plan.regions) and (
        request.expected_sam_provenance is None
    ):
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_provenance_unavailable")
    # Wire-bound: the SAM request carries at most SAM_REQUEST_MAX_QUERIES queries.
    if sum(item.kind is RegionKind.EXISTING for item in plan.regions) > SAM_REQUEST_MAX_QUERIES:
        return _SupportFailure(SupportStatus.UNSUPPORTED, "sam_query_limit_exceeded")
    for region in plan.regions:
        if region.kind is not RegionKind.EXISTING:
            continue
        has_selector = region.selector_box_xyxy_norm is not None
        if (region.selection is RegionSelection.ROI) != has_selector:
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "region_selection_undefined")
    return None


def _count_selection_problem(
    request: SupportAssemblyRequest,
    region_id: str,
    candidates: tuple[SamCandidate, ...],
    *,
    width: int,
    height: int,
) -> _SupportFailure | None:
    """F2: re-derive the bound counted removal from the plan and the frozen SAM response.

    The task (trigger, k, labels, request digest) and the binding (mask and union digests)
    are recomputed here, so an approval minted for another plan,
    request, SAM set or selection never edits.
    """

    from .count_removal import CountRemovalError, bind_selection, removal_task

    assert request.evidence is not None
    approval = request.evidence.plural_candidates[region_id].count_selection
    assert approval is not None
    if request.count_removal_tie_break_policy is None:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "count_removal_unconfigured")
    try:
        # The carried readings were bound to the authorization at mint time (never from the plan);
        # absent ones leave the removal count untyped (nothing is read from the words).
        carried = request.evidence.count_readings
        task = removal_task(
            request.reviewed_plan.plan,
            region_id,
            candidates,
            width=width,
            height=height,
            readings=(
                {item.requirement_id: item.reading() for item in carried}
                if carried or request.evidence.count_languages
                else None
            ),
            tie_break_policy=request.count_removal_tie_break_policy,
        )
        if task.request_sha256 != approval.request_sha256:
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "count_selection_request_mismatch")
        binding = bind_selection(
            task,
            approval.selected_candidate_ids,
            candidates,
            width=width,
            height=height,
            selection_evidence_sha256=approval.selection_evidence_sha256,
        )
    except CountRemovalError as error:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, error.code)
    if (binding.requirement_id, binding.selection_count) != (
        approval.requirement_id,
        approval.selection_count,
    ):
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "count_selection_requirement_mismatch")
    if binding.selected_mask_sha256s != approval.selected_mask_sha256s:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "count_selection_mask_mismatch")
    if binding.union_mask_sha256 != approval.union_mask_sha256:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "count_selection_union_mismatch")
    return None


def _resolve_regions(
    request: SupportAssemblyRequest,
    source: ImagePayload,
    sam_executor: SamSupportExecutor | None,
    *,
    cancel_requested: Callable[[], bool],
    monotonic: Callable[[], float],
    min_host_contact_fraction: float | None,
    host_contact_base_fraction: float,
) -> tuple[dict[str, ValidatedMask], SamResponse | None] | _SupportFailure:
    """Resolve every region; also return the frozen response when one is bound."""
    plan = request.reviewed_plan.plan
    size = source.descriptor.size
    assert request.evidence is not None
    frozen_response: SamResponse | None = None
    region_by_id = {item.id: item for item in plan.regions}
    hosted_placements = {
        region_id
        for edit in plan.edits
        for region_id in edit.region_ids
        if _is_hosted_placement(region_by_id, region_by_id[region_id], edit.operation)
    }
    # Checked before any SAM call: without the configured contact fraction a hosted
    # placement cannot be verified, and no fixed threshold stands in for it.
    if hosted_placements and min_host_contact_fraction is None:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "placement_host_contact_unconfigured")
    try:
        protected = _protected_mask(request.evidence.protected_masks, size)
    except ValueError:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "protected_evidence_invalid")
    existing = tuple(item for item in plan.regions if item.kind is RegionKind.EXISTING)
    expected_candidate_regions = {
        item.id for item in existing if item.selection in {RegionSelection.ONE, RegionSelection.ROI}
    }
    if set(request.evidence.accepted_candidates) != expected_candidate_regions:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "candidate_approval_incomplete")
    plural_regions = {item.id for item in existing if item.selection in PLURAL_SELECTIONS}
    preview_bound = request.evidence.preview_artifact_id is not None
    if set(request.evidence.plural_candidates) != (plural_regions if preview_bound else set()):
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "plural_candidate_approval_incomplete")
    sam_results: dict[str, EditSupportResult] = {}
    if existing:
        if sam_executor is None and not preview_bound:
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_executor_unavailable")
        work_item = _sam_work_item(request, source, existing)
        remaining = request.sam_timeout_seconds
        if request.deadline_monotonic is not None:
            remaining = min(remaining, request.deadline_monotonic - monotonic())
        if cancel_requested():
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "support_cancelled")
        if remaining <= 0:
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "support_deadline_expired")
        try:
            if preview_bound:
                payload = request.frozen_support_preview
                if payload is None:
                    return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_frozen_preview_missing")
                if hashlib.sha256(payload).hexdigest() != request.evidence.preview_sha256:
                    return _SupportFailure(
                        SupportStatus.NEEDS_REVIEW, "sam_frozen_preview_mismatch"
                    )
                response = validate_frozen_preview(
                    payload, request, max_bytes=len(payload)
                ).response
                if response is None:
                    return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_frozen_preview_missing")
                frozen_response = response
            else:
                # Legacy ONE/ROI retain the live, exact single-candidate approval path.
                assert sam_executor is not None
                response = sam_executor.segment(work_item, timeout_seconds=float(remaining))
        except Exception as error:
            # A cold worker that missed its startup budget is reported separately from
            # an inference failure or deadline, so operators can tell them apart.
            if getattr(error, "code", None) == "startup_timed_out":
                return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_startup_timed_out")
            return _SupportFailure(
                SupportStatus.NEEDS_REVIEW,
                "sam_frozen_preview_invalid" if preview_bound else "sam_execution_failed",
            )
        response_problem = _validate_sam_response(work_item, response)
        if response_problem is not None:
            return response_problem
        if (
            request.expected_sam_provenance is None
            or response.provenance != request.expected_sam_provenance
        ):
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_provenance_mismatch")
        if cancel_requested():
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "support_cancelled")
        response_sha256 = _sam_response_sha256(response)
        if request.deadline_monotonic is not None and monotonic() >= request.deadline_monotonic:
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "support_deadline_expired")
        result_by_id = {item.query_id: item for item in response.results}
        count_sets: dict[str, tuple[SamCandidate, ...]] = {}
        box_margin_fraction, min_mask_inside_fraction = _selector_scope_thresholds(
            request.support_preview_settings
        )
        for region in existing:
            result = result_by_id[region.id]
            plural_approval = request.evidence.plural_candidates.get(region.id)
            if plural_approval is not None:
                settings = request.support_preview_settings
                if settings is None:
                    return _SupportFailure(
                        SupportStatus.NEEDS_REVIEW, "support_preview_unconfigured"
                    )
                ids = tuple(candidate.candidate_id for candidate in result.candidates)
                if not ids:
                    return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_no_candidates")
                if len(ids) > settings.max_plural_candidates:
                    return _SupportFailure(
                        SupportStatus.UNSUPPORTED, "plural_candidate_limit_exceeded"
                    )
                if (
                    len(ids) != len(set(ids))
                    or len(plural_approval.candidate_ids) != len(set(plural_approval.candidate_ids))
                    or set(plural_approval.candidate_ids) != set(ids)
                    or plural_approval.sam_response_sha256 != response_sha256
                ):
                    return _SupportFailure(
                        SupportStatus.NEEDS_REVIEW, "plural_candidate_set_mismatch"
                    )
            if result.status == "resource_limited":
                return _SupportFailure(SupportStatus.UNSUPPORTED, "sam_resource_limited")
            if result.status == "review_required" and (
                not preview_bound or region.selection in PLURAL_SELECTIONS
            ):
                return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_review_required")
            candidates: list[MaskCandidate] = []
            for candidate in result.candidates:
                try:
                    mask_bytes = base64.b64decode(candidate.mask_png_base64, validate=True)
                    validated = validate_mask_png(mask_bytes, width=size.width, height=size.height)
                except (ValueError, binascii.Error):
                    return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_candidate_invalid")
                selector_box = region.source_selector_box_xyxy_norm
                if (
                    selector_box is not None
                    and region.selection is RegionSelection.ROI
                    and not _within_selector_box(
                        validated,
                        selector_box,
                        box_margin_fraction=box_margin_fraction,
                        min_mask_inside_fraction=min_mask_inside_fraction,
                    )
                ):
                    continue
                # The mask bytes are the edit authority and are bound by digest and area.
                # ``candidate.box`` is the detector box that the SAM 3 contract carries for
                # ordering and parity evidence; post-processing makes it differ from the
                # mask's tight bounds by a few pixels, so it is not compared here.
                if (
                    validated.sha256 != candidate.mask_sha256
                    or validated.area_pixels != candidate.area_pixels
                ):
                    return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_candidate_invalid")
                assert request.evidence is not None
                approval = request.evidence.accepted_candidates.get(region.id)
                trusted = (
                    approval is not None
                    and approval.sam_response_sha256 == response_sha256
                    and approval.candidate_id == candidate.candidate_id
                )
                candidates.append(
                    MaskCandidate(candidate.candidate_id, mask_bytes, trusted=trusted)
                )
            if (region.selection is RegionSelection.COUNT) != (
                plural_approval is not None and plural_approval.count_selection is not None
            ):
                # F2: a count region needs its bound selection; no other region carries one.
                return _SupportFailure(
                    SupportStatus.NEEDS_REVIEW, "count_selection_approval_mismatch"
                )
            if (
                region.source_selector_box_xyxy_norm is not None
                and region.selection is RegionSelection.ROI
                and not candidates
            ):
                return _SupportFailure(SupportStatus.NEEDS_REVIEW, "source_selector_mask_scope")
            if region.selection is RegionSelection.COUNT:
                count_problem = _count_selection_problem(
                    request, region.id, result.candidates, width=size.width, height=size.height
                )
                if count_problem is not None:
                    return count_problem
                assert plural_approval is not None and plural_approval.count_selection is not None
                # Only the k approved masks are unioned; the kept instances stay unedited.
                chosen = set(plural_approval.count_selection.selected_candidate_ids)
                candidates = [item for item in candidates if item.candidate_id in chosen]
                count_sets[region.id] = tuple(
                    item for item in result.candidates if item.candidate_id in chosen
                )
            selection: Literal["one", "all"] = (
                "all" if region.selection in PLURAL_SELECTIONS else "one"
            )
            if selection == "all" and len(candidates) > 1 and plural_approval is None:
                # The audit wire does not carry a source-bound plural authorization.
                # Candidate count is known here; avoid expanding a singular target.
                return _SupportFailure(SupportStatus.NEEDS_REVIEW, "all_instances_not_authorized")
            try:
                selected = select_candidate_masks(
                    tuple(candidates), selection=selection, width=size.width, height=size.height
                )
                if (box := region.source_selector_box_xyxy_norm) is not None:
                    if selected.mask is None:
                        return _SupportFailure(
                            SupportStatus.NEEDS_REVIEW, "source_selector_unverified"
                        )
                    if not _within_selector_box(
                        selected.mask,
                        box,
                        box_margin_fraction=box_margin_fraction,
                        min_mask_inside_fraction=min_mask_inside_fraction,
                    ):
                        return _SupportFailure(
                            SupportStatus.NEEDS_REVIEW, "source_selector_mask_scope"
                        )
                sam_results[region.id] = build_edit_support(
                    selected,
                    width=size.width,
                    height=size.height,
                )
                if plural_approval is not None:
                    operations = {
                        edit.operation for edit in plan.edits if region.id in edit.region_ids
                    }
                    layout = bool(operations) and operations.issubset(LAYOUT_CHANGING_OPERATIONS)
                    if (
                        len(candidates) > 1
                        and operations & LAYOUT_CHANGING_OPERATIONS
                        and not layout
                    ):
                        return _SupportFailure(
                            SupportStatus.NEEDS_REVIEW, "envelope_operation_scope_mixed"
                        )
                    if plural_approval.approve_envelope and not layout:
                        return _SupportFailure(
                            SupportStatus.NEEDS_REVIEW, "envelope_not_permitted_for_operation"
                        )
                    if plural_approval.approve_envelope and not request.policy.allow_layout_change:
                        return _SupportFailure(
                            SupportStatus.UNSUPPORTED, "layout_change_not_permitted"
                        )
                    if len(candidates) > 1 and layout and not plural_approval.approve_envelope:
                        return _SupportFailure(
                            SupportStatus.NEEDS_REVIEW, "interaction_envelope_not_approved"
                        )
                    if len(candidates) > 1 and plural_approval.approve_envelope:
                        assert (
                            selected.mask is not None
                            and request.support_preview_settings is not None
                        )
                        try:
                            envelope = interaction_envelope(
                                selected.mask,
                                dilation_px=request.support_preview_settings.envelope_dilation_px,
                                max_fraction=request.support_preview_settings.max_envelope_fraction,
                            )
                        except ValueError as error:
                            return _SupportFailure(SupportStatus.NEEDS_REVIEW, str(error))
                        if plural_approval.envelope_sha256 != envelope.sha256:
                            return _SupportFailure(
                                SupportStatus.NEEDS_REVIEW, "envelope_digest_mismatch"
                            )
                        sam_results[region.id] = EditSupportResult(
                            "ready", envelope, "visible", "ready"
                        )
            except ValueError:
                return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_candidate_invalid")
        if len(count_sets) > 1:
            # R3-COUNT-SAME-TARGET, re-checked here so a minted pair that breaks it never
            # edits: no physical instance is selected by two removals (decision 306b: one
            # removal's selection may still touch another's kept instance).
            from .count_removal import CountRemovalError, check_removals_distinct

            settings = request.support_preview_settings
            if settings is None:
                return _SupportFailure(SupportStatus.NEEDS_REVIEW, "support_preview_unconfigured")
            try:
                check_removals_distinct(
                    count_sets,
                    width=size.width,
                    height=size.height,
                    min_overlap=settings.same_instance_min_overlap,
                )
            except CountRemovalError as error:
                return _SupportFailure(SupportStatus.NEEDS_REVIEW, error.code)

    resolved: dict[str, ValidatedMask] = {}

    def resolve(region_id: str) -> EditSupportResult:
        if region_id in resolved:
            return EditSupportResult("ready", resolved[region_id], "visible", "ready")
        region = region_by_id[region_id]
        if region.kind is RegionKind.EXISTING:
            result = sam_results[region_id]
        elif region.kind is RegionKind.HOST_SUBREGION:
            assert region.parent_region_id is not None and region.box_xyxy_norm is not None
            parent = resolve(region.parent_region_id)
            if parent.status != "ready":
                return parent
            box_support = build_edit_support(
                CandidateMaskSelection("review_required", None, (), "no_candidates"),
                width=size.width,
                height=size.height,
                placement=PlacementGuide(_normalized_box(region.box_xyxy_norm), True),
            )
            assert box_support.mask is not None and parent.mask is not None
            selected = CandidateMaskSelection(
                "ready", box_support.mask, (f"box-{region.id}",), "selected"
            )
            result = build_edit_support(
                selected,
                width=size.width,
                height=size.height,
                host_mask=parent.mask.png,
            )
        elif region.kind is RegionKind.PLACEMENT:
            assert region.box_xyxy_norm is not None
            result = build_edit_support(
                CandidateMaskSelection("review_required", None, (), "no_candidates"),
                width=size.width,
                height=size.height,
                placement=PlacementGuide(_normalized_box(region.box_xyxy_norm), True),
            )
            if region_id in hosted_placements and result.status == "ready":
                assert region.parent_region_id is not None and result.mask is not None
                host = resolve(region.parent_region_id)
                if host.status != "ready":
                    return host
                assert host.mask is not None
                # The added object must rest on the host that SAM found, not float near
                # it or graze it: the configured share of its footprint lies on the
                # host mask. The outcome surfaces as a ``support_`` reason code.
                assert min_host_contact_fraction is not None
                contact = intersect_masks(
                    (result.mask.png, host.mask.png), width=size.width, height=size.height
                )
                if contact is None:
                    return EditSupportResult(
                        "review_required", None, "placement", "empty_host_intersection"
                    )
                check_mask = (
                    _bottom_base_strip_mask(result.mask, base_fraction=host_contact_base_fraction)
                    if region.host_relation == "on" and host_contact_base_fraction < 1.0
                    else result.mask
                )
                base_contact = (
                    contact
                    if check_mask is result.mask
                    else intersect_masks(
                        (check_mask.png, host.mask.png), width=size.width, height=size.height
                    )
                )
                if (
                    base_contact is None
                    or base_contact.area_pixels < min_host_contact_fraction * check_mask.area_pixels
                ):
                    return EditSupportResult(
                        "review_required", None, "placement", "insufficient_host_contact"
                    )
        else:
            # GLOBAL, or EDITOR_PLACED (289a): the editor may touch the whole canvas, so
            # outside-support preservation is unverifiable downstream, never a vacuous pass.
            assert region.kind in {RegionKind.GLOBAL, RegionKind.EDITOR_PLACED}
            result = build_edit_support(
                CandidateMaskSelection("review_required", None, (), "no_candidates"),
                width=size.width,
                height=size.height,
                allow_global=True,
            )
        if result.status == "ready":
            assert result.mask is not None
            resolved[region_id] = result.mask
        return result

    for region in plan.regions:
        support_result = resolve(region.id)
        if support_result.status == "conflict":
            return _SupportFailure(SupportStatus.CONFLICT, "protected_support_conflict")
        if support_result.status != "ready":
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, f"support_{support_result.reason}")
    effective = _effective_region_ids(plan)
    effective_union = combine_masks(
        tuple(resolved[region_id].png for region_id in effective),
        width=size.width,
        height=size.height,
    )
    if protected is not None and masks_overlap(
        effective_union.png,
        protected.png,
        width=size.width,
        height=size.height,
    ):
        return _SupportFailure(SupportStatus.CONFLICT, "protected_support_conflict")
    return resolved, frozen_response


def _relation_preflight(
    request: SupportAssemblyRequest, strategy: PreservationStrategy
) -> _SupportFailure | None:
    """Policy, mode, scope and identity gates for v4 relation approvals (N055 gates 1-3).

    Runs before any segmentation. Geometry, exclusion and digest gates follow in
    ``_relation_support`` once the frozen response and every region are resolved.
    """
    evidence = request.evidence
    assert evidence is not None
    approvals = evidence.relation_envelopes
    if not approvals:
        return None
    settings = request.support_preview_settings
    if settings is None:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "support_preview_unconfigured")
    if settings.relation_envelope_mode != "reviewed_hull":
        return _SupportFailure(SupportStatus.UNSUPPORTED, "relation_envelope_mode_disabled")
    if not 0 < settings.max_envelope_fraction <= settings.relation_envelope_fraction_ceiling:
        # Settings validation already refuses this; an unvalidated copy cannot widen it.
        return _SupportFailure(SupportStatus.UNSUPPORTED, "relation_envelope_cap_exceeded")
    if len(approvals) > _MAX_RELATION_GROUPS:
        return _SupportFailure(SupportStatus.UNSUPPORTED, "relation_envelope_group_limit_exceeded")
    approval = approvals[0]
    if approval.decision != "approve":
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "relation_envelope_declined")
    if evidence.preview_artifact_id is None:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_frozen_preview_missing")
    if approval.certifier_id != evidence.reviewed_by:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "relation_envelope_certifier_mismatch")
    return relation_selection_preflight(request, approval, strategy)


def relation_selection_preflight(
    request: SupportAssemblyRequest,
    selection: RelationEnvelopeSelection,
    strategy: PreservationStrategy | None,
) -> _SupportFailure | None:
    """Policy, scope and identity gates shared by proposal and approval.

    ``strategy`` is None only for the non-authoritative proposal, which has no route
    yet; registration and every registry resolution pass the selected route.
    """
    evidence = request.evidence
    assert evidence is not None
    policy = request.policy
    # N055 gate 3: relation support always needs both layout and pose permission.
    if not (policy.allow_layout_change and policy.allow_pose_change):
        return _SupportFailure(SupportStatus.UNSUPPORTED, "relation_envelope_permission_missing")
    if strategy is not None and effective_mask_dilation_px(
        strategy, request.reviewed_plan.plan, request.evidence
    ):
        # A downstream dilation would add pixels outside the approved envelope.
        return _SupportFailure(SupportStatus.UNSUPPORTED, "relation_envelope_transform_unqualified")
    plan = request.reviewed_plan.plan
    if any(region.kind is RegionKind.GLOBAL for region in plan.regions) or any(
        edit.operation is EditOperationKind.GLOBAL for edit in plan.edits
    ):
        return _SupportFailure(SupportStatus.UNSUPPORTED, "relation_envelope_global_mixed")
    if selection.held_object_motion != "relocate":
        # C07 attempt 2 (Opus O1): nothing downstream checks that a held object stays on
        # its footprint, so a ``fixed_footprint`` label would grant the same envelope as
        # an unapproved relocation. v1 refuses every motion claim it cannot enforce.
        return _SupportFailure(SupportStatus.UNSUPPORTED, "relation_motion_unverifiable")
    if policy.placement_approval != "approved_scope":
        # Registry F4 placement authorizes single additions only; it is never
        # relocation authority for an existing object (N055 gate 3).
        return _SupportFailure(SupportStatus.UNSUPPORTED, "relation_relocation_unsupported")
    if evidence.plural_candidates or evidence.approved_global_region_ids:
        # N055 gate 3: the envelope is never shared with another support kind.
        return _SupportFailure(SupportStatus.UNSUPPORTED, "relation_envelope_mixed_edit")
    if len(plan.edits) != 1:
        # N055 gate 3 (Opus O2): the editor binds one native mask to every edit, so an
        # unrelated edit would share the envelope. v1 refuses a mixed job instead.
        return _SupportFailure(SupportStatus.UNSUPPORTED, "relation_envelope_mixed_edit")
    problem = relation_binding_problem(plan, selection)
    if problem is not None:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, problem)
    for region_id, candidate_id in (
        (selection.holder_region_id, selection.holder_candidate_id),
        (selection.held_object_region_id, selection.held_object_candidate_id),
    ):
        accepted = evidence.accepted_candidates.get(region_id)
        if (
            accepted is None
            or accepted.candidate_id != candidate_id
            or accepted.sam_response_sha256 != selection.sam_response_sha256
        ):
            return _SupportFailure(
                SupportStatus.NEEDS_REVIEW, "relation_envelope_candidate_mismatch"
            )
    return None


def relation_binding_problem(plan: AuditPlan, selection: RelationEnvelopeSelection) -> str | None:
    """Mechanical identity and ledger-kind gates for one relation group (N055 gate 2).

    The operator certificate supplies the ``manual_hold`` meaning and directed roles;
    this check only allows the exact closed shape of user decision 148: one edit over
    exactly the two existing participant regions (plus the footprint of a relocation),
    relation requirements only, and entity or identity participant dependencies.
    """
    edits = [edit for edit in plan.edits if edit.id == selection.edit_id]
    if len(edits) != 1:
        return "relation_envelope_edit_mismatch"
    edit = edits[0]
    if edit.operation not in LAYOUT_CHANGING_OPERATIONS:
        return "relation_envelope_operation_unsupported"
    region_by_id = {region.id: region for region in plan.regions}
    members = {selection.holder_region_id, selection.held_object_region_id}
    expected = members | (
        set()
        if selection.future_footprint_region_id is None
        else {selection.future_footprint_region_id}
    )
    if set(edit.region_ids) != expected:
        return "relation_envelope_region_mismatch"
    if any(
        set(other.region_ids) & expected or set(other.requirement_ids) & set(edit.requirement_ids)
        for other in plan.edits
        if other.id != edit.id
    ):
        return "relation_envelope_region_shared"
    if any(
        region.parent_region_id in expected for region in plan.regions if region.id not in expected
    ):
        return "relation_envelope_region_shared"
    for region_id, entity_id in (
        (selection.holder_region_id, selection.holder_entity_id),
        (selection.held_object_region_id, selection.held_object_entity_id),
    ):
        region = region_by_id.get(region_id)
        if (
            region is None
            or region.kind is not RegionKind.EXISTING
            or region.selection not in {RegionSelection.ONE, RegionSelection.ROI}
            or region.target_entity_ids != (entity_id,)
        ):
            return "relation_envelope_participant_mismatch"
    if sorted(edit.target_entity_ids) != sorted(
        (selection.holder_entity_id, selection.held_object_entity_id)
    ):
        return "relation_envelope_participant_mismatch"
    if selection.future_footprint_region_id is not None:
        footprint = region_by_id.get(selection.future_footprint_region_id)
        if (
            footprint is None
            or footprint.kind is not RegionKind.PLACEMENT
            or footprint.target_entity_ids != (selection.held_object_entity_id,)
            or footprint.parent_region_id is not None
        ):
            return "relation_envelope_footprint_mismatch"
    requirement_by_id = {item.id: item for item in plan.requirements}
    relation_ids = set(selection.relation_requirement_ids)
    if len(edit.requirement_ids) != len(relation_ids) or set(edit.requirement_ids) != relation_ids:
        return "relation_envelope_requirement_mismatch"
    if any(requirement_by_id[item].kind is not RequirementKind.RELATION for item in relation_ids):
        return "relation_envelope_requirement_kind"
    closure: set[str] = set()
    stack = [
        dependency for item in relation_ids for dependency in requirement_by_id[item].depends_on
    ]
    while stack:
        dependency = stack.pop()
        if dependency in closure:
            continue
        closure.add(dependency)
        stack.extend(requirement_by_id[dependency].depends_on)
    bound = {item.requirement_id for item in selection.role_requirement_bindings}
    if closure - relation_ids != bound:
        return "relation_envelope_dependency_mismatch"
    if any(requirement_by_id[item].kind not in _RELATION_DEPENDENCY_KINDS for item in bound):
        return "relation_envelope_requirement_kind"
    return None


def relation_exclusion_masks(
    plan: AuditPlan,
    selection: RelationEnvelopeSelection,
    response: SamResponse,
    resolved: Mapping[str, ValidatedMask],
) -> tuple[tuple[str, bytes], ...]:
    """Complete inventory of masks outside the group (N055 gate 4, user decision 148).

    Every frozen candidate except the two accepted participant candidates, and the
    resolved support of every region outside the group. Unknown detections are not
    claimed protected: the operator still reviews unqueried objects at native size.
    """
    members = {
        (selection.holder_region_id, selection.holder_candidate_id),
        (selection.held_object_region_id, selection.held_object_candidate_id),
    }
    items: list[tuple[str, bytes]] = []
    for result in response.results:
        for candidate in result.candidates:
            if (result.query_id, candidate.candidate_id) in members:
                continue
            items.append(
                (
                    f"candidate:{result.query_id}/{candidate.candidate_id}",
                    base64.b64decode(candidate.mask_png_base64, validate=True),
                )
            )
    group = {
        selection.holder_region_id,
        selection.held_object_region_id,
        selection.future_footprint_region_id,
    }
    items.extend(
        (f"region:{region.id}", resolved[region.id].png)
        for region in plan.regions
        if region.id not in group
    )
    return tuple(items)


def relation_geometry(
    plan: AuditPlan,
    selection: RelationEnvelopeSelection,
    response: SamResponse,
    resolved: Mapping[str, ValidatedMask],
    settings: SupportPreviewSettings,
) -> RelationEnvelopeGeometry:
    """Recompute the deterministic hull proposal from frozen evidence only."""
    if (
        _sam_response_sha256(response) != selection.sam_response_sha256
        or resolved.get(selection.holder_region_id) is None
        or resolved.get(selection.held_object_region_id) is None
    ):
        raise SupportPreviewError("relation_envelope_binding_invalid")
    return relation_envelope_geometry(
        resolved[selection.holder_region_id],
        resolved[selection.held_object_region_id],
        relation_exclusion_masks(plan, selection, response, resolved),
        dilation_px=settings.envelope_dilation_px,
        max_fraction=settings.max_envelope_fraction,
    )


def _relation_support(
    request: SupportAssemblyRequest,
    size: ImageSize,
    resolved: Mapping[str, ValidatedMask],
    response: SamResponse | None,
) -> tuple[tuple[RelationEnvelopeEvidence, ValidatedMask], ...] | _SupportFailure:
    """Rebuild and check the approved relation envelope (N055 gates 4-5)."""
    evidence = request.evidence
    assert evidence is not None
    if not evidence.relation_envelopes:
        return ()
    approval = evidence.relation_envelopes[0]
    settings = request.support_preview_settings
    assert settings is not None
    if response is None:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_frozen_preview_missing")
    try:
        geometry = relation_geometry(
            request.reviewed_plan.plan, approval, response, resolved, settings
        )
    except SupportPreviewError as error:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, error.code)
    except ValueError:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "relation_envelope_binding_invalid")
    if geometry.overlapping:
        # Hard protection: never subtract, never promote an excluded candidate.
        return _SupportFailure(SupportStatus.CONFLICT, "relation_envelope_exclusion_overlap")
    envelope = geometry.envelope
    if (
        envelope.sha256 != approval.envelope_sha256
        or envelope.area_pixels != approval.envelope_area_pixels
        or geometry.added_area_pixels != approval.added_area_pixels
        or geometry.exclusion_set_sha256 != approval.exclusion_set_sha256
    ):
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "relation_envelope_digest_mismatch")
    protected = _protected_mask(evidence.protected_masks, size)
    if protected is not None and masks_overlap(
        envelope.png, protected.png, width=size.width, height=size.height
    ):
        return _SupportFailure(SupportStatus.CONFLICT, "protected_support_conflict")
    if approval.future_footprint_region_id is not None:
        footprint = resolved[approval.future_footprint_region_id]
        inside = intersect_masks(
            (footprint.png, envelope.png), width=size.width, height=size.height
        )
        if inside is None or inside.area_pixels != footprint.area_pixels:
            return _SupportFailure(
                SupportStatus.NEEDS_REVIEW, "relation_footprint_outside_envelope"
            )
    record = RelationEnvelopeEvidence(
        schema_version="correction-relation-envelope-evidence-v1",
        group_id=approval.group_id,
        relation_type=approval.relation_type,
        method=approval.method,
        edit_id=approval.edit_id,
        holder_region_id=approval.holder_region_id,
        holder_candidate_id=approval.holder_candidate_id,
        held_object_region_id=approval.held_object_region_id,
        held_object_candidate_id=approval.held_object_candidate_id,
        relation_requirement_ids=approval.relation_requirement_ids,
        held_object_motion=approval.held_object_motion,
        future_footprint_region_id=approval.future_footprint_region_id,
        envelope_sha256=envelope.sha256,
        area_pixels=envelope.area_pixels,
        added_area_pixels=geometry.added_area_pixels,
        box_xyxy=(envelope.box.x0, envelope.box.y0, envelope.box.x1, envelope.box.y1),
        exclusion_set_sha256=geometry.exclusion_set_sha256,
        certifier_id=approval.certifier_id,
    )
    return ((record, envelope),)


def _sam_work_item(
    request: SupportAssemblyRequest,
    source: ImagePayload,
    regions: tuple[RegionProposal, ...],
) -> SamWorkItem:
    queries: list[SamQuery] = []
    for region in regions:
        retrieval: dict[str, int] = {"max_candidates": request.sam_max_candidates}
        # F2: a ``count`` region retrieves every instance like ``all``; the approval narrows it.
        plural = region.selection in PLURAL_SELECTIONS
        if plural and request.support_preview_settings is not None:
            # Protocol-bound response ceiling; one extra detection proves cap overflow.
            # At the ceiling the SAM parser's review_required flag proves truncation.
            retrieval["max_candidates"] = min(
                request.support_preview_settings.max_plural_candidates + 1,
                _SAM_CANDIDATE_PROTOCOL_MAX,
            )
        boxes = (
            (_normalized_box(region.selector_box_xyxy_norm),)
            if region.selector_box_xyxy_norm is not None
            else ()
        )
        queries.append(
            SamQuery(
                query_id=region.id,
                text=region.sam_text,
                boxes=boxes,
                box_labels=(1,) if boxes else (),
                selection="all" if plural else "one",
                **retrieval,
            )
        )
    metadata = SamRequest(
        request_id=f"support-{request.reviewed_plan.provenance.plan_sha256[:24]}",
        image_id=source.descriptor.image_id,
        image_sha256=source.descriptor.sha256,
        image_width=source.descriptor.size.width,
        image_height=source.descriptor.size.height,
        queries=tuple(queries),
        timeout_seconds=float(request.sam_timeout_seconds),
    )
    return SamWorkItem(metadata, request.source_bytes, request.deadline_monotonic)


def _validate_sam_response(work_item: SamWorkItem, response: SamResponse) -> _SupportFailure | None:
    if not isinstance(response, SamResponse):
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_response_invalid")
    expected = tuple(item.query_id for item in work_item.request.queries)
    actual = tuple(item.query_id for item in response.results)
    if (
        response.request_id != work_item.request.request_id
        or response.image_id != work_item.request.image_id
        or actual != expected
        or len(actual) != len(set(actual))
    ):
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "sam_response_invalid")
    return None


def effective_reference_ids(request: SupportAssemblyRequest) -> dict[str, tuple[str, ...]]:
    """Each edit's reference ids: the job's user-supplied ones first (E1c), then its reviewed
    ones, then its automatic ones (R3-A3)."""

    assigned = (
        {}
        if request.auto_references is None
        else {
            item.edit_id: item.reference_asset_ids for item in request.auto_references.assignments
        }
    )
    user_ids = tuple(item.reference_id for item in request.user_references or ())
    return {
        edit.id: (*user_ids, *edit.reference_ids, *assigned.get(edit.id, ()))
        for edit in request.reviewed_plan.plan.edits
    }


def _reference_bindings(
    request: SupportAssemblyRequest,
    _source_size: ImageSize,
    reference_pass: ReferencePass | None = None,
    dropped: tuple[str, ...] = (),
) -> tuple[EditorReferenceBinding, ...] | _SupportFailure:
    full_plan = request.reviewed_plan.plan
    # B4a: a dropped edit contributes no asset, edit or requirement; the evidence already
    # matched the full plan on the first (undropped) call, so a subset is expected here.
    plan = narrowed_plan(full_plan, dropped)
    effective_plan = plan
    withheld = set(withheld_requirement_ids(full_plan, dropped))
    effective = effective_reference_ids(request)
    ordered_assets = tuple(
        dict.fromkeys(reference_id for edit in plan.edits for reference_id in effective[edit.id])
    )
    if reference_pass is not None:
        ordered_assets = reference_pass.reference_ids
        plan = plan.model_copy(
            update={
                "edits": tuple(edit for edit in plan.edits if edit.id in reference_pass.edit_ids)
            }
        )
    if request.edit_reference_plan is not None:
        selected = set(ordered_assets)
        # Allocation decides membership; replay and transport share the frozen plan's order.
        ordered_assets = tuple(
            row.reference_id
            for row in request.edit_reference_plan.references
            if row.reference_id in selected
        )
        if len(ordered_assets) != len(selected):
            return _SupportFailure(SupportStatus.UNSUPPORTED, EDIT_REFERENCE_PLAN_MISMATCH)
    if not ordered_assets:
        if (
            reference_pass is None
            and not dropped
            and request.evidence is not None
            and (request.evidence.reference_bindings or request.evidence.reference_images)
        ):
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "unreferenced_reference_evidence")
        return ()
    # The reference rows name requirements the editor request binds, so they use the same
    # excluded set as `_edit_request` (the withheld ids plus every replaced or inapplicable id).
    try:
        _, excluded = editor_requirements(
            effective_plan,
            plan.edits,
            withheld=withheld,
            exclude_changed=request.editor_text is not None,
        )
    except ValueError:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "edit_request_binding_invalid")
    # The edited object has no keep row in the cleaned checklist, but it still names its image.
    unnameable = membership_excluded_ids(effective_plan, plan.edits, withheld=withheld)
    assert request.capabilities is not None
    capabilities = request.capabilities
    if capabilities.reference_support is ReferenceSupport.NONE:
        return _SupportFailure(SupportStatus.UNSUPPORTED, "references_unsupported")
    if len(ordered_assets) > request.policy.reference_budget(capabilities.max_reference_images):
        return _SupportFailure(SupportStatus.UNSUPPORTED, "reference_limit_exceeded")
    # E1c: the user-supplied class has no rights binding or evidence row; every other asset is
    # checked against the reviewed evidence exactly as before.
    user_references = {item.reference_id: item for item in request.user_references or ()}
    external_assets = tuple(value for value in ordered_assets if value not in user_references)
    evidence = request.evidence
    bindings_by_asset: dict[str, list[ReferenceBinding]] = {}
    if external_assets or evidence is not None:
        if evidence is None:
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "reference_evidence_scope_mismatch")
        for binding in evidence.reference_bindings:
            bindings_by_asset.setdefault(binding.reference_asset_id, []).append(binding)
        if (
            (
                reference_pass is None
                and not dropped
                and (
                    set(bindings_by_asset) != set(external_assets)
                    or set(evidence.reference_images) != set(external_assets)
                )
            )
            or not set(external_assets).issubset(bindings_by_asset)
            or not set(external_assets).issubset(evidence.reference_images)
        ):
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "reference_evidence_scope_mismatch")
    result: list[EditorReferenceBinding] = []
    for asset_id in ordered_assets:
        user = user_references.get(asset_id)
        if user is not None:
            bound = _user_reference_binding(user, request, plan, effective, excluded)
            if isinstance(bound, _SupportFailure):
                return bound
            result.append(bound)
            continue
        assert evidence is not None
        candidates = bindings_by_asset.get(asset_id, [])
        if not candidates or len({item.requirement_id for item in candidates}) != len(candidates):
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "reference_binding_ambiguous")
        if any(item.decision is BindingDecision.REJECTED for item in candidates):
            return _SupportFailure(SupportStatus.UNSUPPORTED, "reference_rights_rejected")
        if any(item.decision is not BindingDecision.ACCEPTED for item in candidates):
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "reference_rights_review")
        if any(item.reference_role not in EDITOR_INPUT_ROLES for item in candidates):
            return _SupportFailure(SupportStatus.UNSUPPORTED, "reference_role_unsupported")
        binding = candidates[0]
        shared_identity = {
            (
                item.reference_version_id,
                item.reference_sha256,
                item.reference_role,
                item.binding_strength,
                item.allowed_transfers,
                item.prohibited_transfers,
            )
            for item in candidates
        }
        if len(shared_identity) != 1:
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "reference_binding_conflict")
        from image_correction.model_text_contract import certified_prompt_binding

        projected = certified_prompt_binding(binding)
        if projected is None:
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "reference_transfer_unsafe")
        binding = projected
        image_evidence = evidence.reference_images.get(asset_id)
        if image_evidence is None:
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "reference_bytes_missing")
        image_digest = (
            image_evidence.image.blob.sha256
            if isinstance(image_evidence, AutomaticReferenceEvidence)
            else hashlib.sha256(image_evidence.data).hexdigest()
        )
        if image_digest != binding.reference_sha256:
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "reference_hash_mismatch")
        edit_ids = tuple(edit.id for edit in plan.edits if asset_id in effective[edit.id])
        accepted_requirement_ids = {item.requirement_id for item in candidates}
        if any(
            not (
                accepted_requirement_ids
                & set(bound_requirement_ids(edit.requirement_ids, excluded))
            )
            for edit in plan.edits
            if asset_id in effective[edit.id]
        ):
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "reference_assignment_mismatch")
        region_ids = tuple(
            dict.fromkeys(
                region_id
                for edit in plan.edits
                if asset_id in effective[edit.id]
                for region_id in edit.region_ids
            )
        )
        try:
            if isinstance(image_evidence, AutomaticReferenceEvidence):
                size = image_evidence.image.descriptor.size
                if size.width * size.height > request.max_image_pixels:
                    raise ValueError("automatic reference exceeds the configured image bound")
            payload = (
                image_evidence.image
                if isinstance(image_evidence, AutomaticReferenceEvidence)
                else _image_payload(
                    image_evidence.image_id,
                    ImageRole.REFERENCE,
                    image_evidence.data,
                    request.max_image_pixels,
                )
            )
        except ValueError:
            return _SupportFailure(SupportStatus.NEEDS_REVIEW, "reference_image_invalid")
        do_not_transfer = tuple(
            dict.fromkeys((*sorted(binding.prohibited_transfers), _DEFAULT_DENY_TRANSFER))
        )
        requirement_ids = tuple(
            item.id
            for item in plan.requirements
            if item.id in accepted_requirement_ids and item.id not in excluded
        )
        result.append(
            EditorReferenceBinding(
                reference_id=asset_id,
                image=payload,
                role=binding.reference_role,
                role_description=f"Approved {binding.reference_role.value.replace('_', ' ')}.",
                requirement_ids=requirement_ids,
                edit_ids=edit_ids,
                region_ids=region_ids,
                allowed_transfers=tuple(sorted(binding.allowed_transfers)),
                store_transfer_proof=binding.store_transfer_proof,
                do_not_transfer=do_not_transfer,
                # R3-A1: the plan's ENTITY noun, or None; an indexed editor prompt then
                # refuses the reference at compilation rather than invent a noun. C11 round 2:
                # a sub-span reference carries its own proven subject (the parent is mixed).
                subject=(
                    _kept_picture_subject(request, plan, asset_id) or image_evidence.subject
                    if isinstance(image_evidence, AutomaticReferenceEvidence)
                    and image_evidence.subject is not None
                    else plan_reference_subject(
                        plan.requirements,
                        tuple(
                            item.id
                            for item in plan.requirements
                            if item.id in accepted_requirement_ids and item.id not in unnameable
                        ),
                    )
                ),
            )
        )
    return tuple(result)


def _kept_item_parts(request: SupportAssemblyRequest, plan: AuditPlan) -> tuple[AutoItemPart, ...]:
    """The stored-picture items of the edits still in ``plan`` (a user mask can drop some)."""

    if request.auto_references is None:
        return ()
    edits = {edit.id for edit in plan.edits}
    return tuple(
        item for item in request.auto_references.item_parts if edits.intersection(item.edit_ids)
    )


def _kept_picture_subject(
    request: SupportAssemblyRequest, plan: AuditPlan, asset_id: str
) -> str | None:
    """The names of a picture's items that are still edited, as the S6 roster joins them."""

    names = dict.fromkeys(
        item.subject
        for item in _kept_item_parts(request, plan)
        if item.reference_asset_id == asset_id
    )
    return ", ".join(names) or None


def _editor_item_parts(
    request: SupportAssemblyRequest,
    plan: AuditPlan,
    references: tuple[EditorReferenceBinding, ...],
) -> tuple[EditorItemPart, ...] | None:
    """The items whose wording the prompt must state, by the rule generation uses."""

    kept = _kept_item_parts(request, plan)
    if not kept:
        return None
    from image_correction.generation_references import picture_needs_part_text

    stated: list[AutoItemPart] = []
    for reference in references:
        items = [item for item in kept if item.reference_asset_id == reference.reference_id]
        if items and picture_needs_part_text(
            {item.concept_id for item in items},
            {concept_id for item in items for concept_id in item.other_concept_ids},
            alone_unproven=items[0].alone_unproven,
        ):
            stated.extend(items)
    stated.extend(item for item in kept if item.reference_asset_id is None)
    return (
        tuple(
            EditorItemPart(
                reference_id=item.reference_asset_id,
                subject=item.subject,
                concept=item.concept_name,
                description=item.description,
            )
            for item in stated
        )
        or None
    )


def _user_reference_binding(
    user: UserSuppliedReference,
    request: SupportAssemblyRequest,
    plan: AuditPlan,
    effective: Mapping[str, tuple[str, ...]],
    excluded: Collection[str],
) -> EditorReferenceBinding | _SupportFailure:
    """The editor binding of one user-supplied reference (E1c, decision 497).

    The class is bound to the whole job: it rides on every kept edit that carries it and names
    the requirements of those edits, with no rights record, no transfer allowance and the
    default-deny transfer scope. It is a plain payload, never an automatic-reference carrier."""

    carrying = [edit for edit in plan.edits if user.reference_id in effective[edit.id]]
    carried = {
        value
        for edit in carrying
        for value in bound_requirement_ids(edit.requirement_ids, excluded)
    }
    requirement_ids = tuple(item.id for item in plan.requirements if item.id in carried)
    if not carrying or not requirement_ids:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "reference_assignment_mismatch")
    region_ids = tuple(
        dict.fromkeys(region_id for edit in carrying for region_id in edit.region_ids)
    )
    try:
        payload = _image_payload(
            user.image_id, ImageRole.REFERENCE, user.data, request.max_image_pixels
        )
    except ValueError:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "reference_image_invalid")
    return EditorReferenceBinding(
        reference_id=user.reference_id,
        image=payload,
        role=USER_REFERENCE_ROLE,
        role_description=USER_REFERENCE_ROLE_DESCRIPTION,
        requirement_ids=requirement_ids,
        edit_ids=tuple(edit.id for edit in carrying),
        region_ids=region_ids,
        allowed_transfers=(),
        do_not_transfer=(_DEFAULT_DENY_TRANSFER,),
        subject=user.subject,
    )


def _edit_request(
    request: SupportAssemblyRequest,
    strategy: PreservationStrategy,
    source: ImagePayload,
    preservation: tuple[PreservationBinding, ...],
    preservation_by_text: Mapping[str, str],
    references: tuple[EditorReferenceBinding, ...],
    region_masks: Mapping[str, ValidatedMask],
    *,
    relation_masks: tuple[bytes, ...] = (),
    reference_pass: ReferencePass | None = None,
    dropped: tuple[str, ...] = (),
) -> EditRequest:
    full_plan = request.reviewed_plan.plan
    # B4a: the request is built from the kept edits; a dropped edit's instruction, regions
    # and requirements are structurally absent, so no editor compiler can print them.
    effective_plan = narrowed_plan(full_plan, dropped)
    plan = effective_plan
    withheld = set(withheld_requirement_ids(full_plan, dropped))
    if reference_pass is not None:
        # A derivation after full-plan support/placement admission, never a new authority.
        selected_edits = tuple(edit for edit in plan.edits if edit.id in reference_pass.edit_ids)
        selected_regions = {value for edit in selected_edits for value in edit.region_ids}
        plan = plan.model_copy(
            update={
                "edits": selected_edits,
                "regions": tuple(
                    region for region in plan.regions if region.id in selected_regions
                ),
            }
        )
    assert request.capabilities is not None
    exclude_changed = request.editor_text is not None
    requirements, excluded = editor_requirements(
        effective_plan, plan.edits, withheld=withheld, exclude_changed=exclude_changed
    )
    # The editor gets the property-scoped subject instruction. The frozen plan still
    # supplies the raw goal to final verification, where SOURCE and CANDIDATE are compared.
    preservation = editor_preservation(
        preservation, excluded, effective_plan, plan.edits, exclude_changed=exclude_changed
    )
    sentence = direct_sentence(
        request.editor_text,
        full_plan,
        whole_plan=reference_pass is None and not dropped,
        sent_reference_ids=tuple(item.reference_id for item in references),
    )
    retained_preservation = {item.preservation_id for item in preservation}
    regions = tuple(
        RegionBinding(
            region_id=region.id,
            support_kind={
                RegionKind.EXISTING: RegionSupportKind.VISIBLE,
                RegionKind.HOST_SUBREGION: RegionSupportKind.HOST_SUBREGION,
                RegionKind.PLACEMENT: RegionSupportKind.PLACEMENT,
                RegionKind.GLOBAL: RegionSupportKind.GLOBAL,
                RegionKind.EDITOR_PLACED: RegionSupportKind.EDITOR_PLACED,
            }[region.kind],
            requirement_ids=tuple(
                dict.fromkeys(
                    requirement_id
                    for edit in plan.edits
                    if region.id in edit.region_ids
                    for requirement_id in bound_requirement_ids(edit.requirement_ids, excluded)
                )
            ),
            edit_ids=tuple(edit.id for edit in plan.edits if region.id in edit.region_ids),
            source_sha256=source.descriptor.sha256,
            description=region.purpose,
        )
        for region in plan.regions
    )
    effective = effective_reference_ids(request)
    edits = tuple(
        EditBinding(
            edit_id=edit.id,
            requirement_ids=bound_requirement_ids(edit.requirement_ids, excluded),
            region_ids=edit.region_ids,
            reference_ids=tuple(
                value
                for value in effective[edit.id]
                if reference_pass is None or value in reference_pass.reference_ids
            ),
            preservation_ids=tuple(
                identifier
                for identifier in (
                    preservation_by_text.values()
                    if reference_pass is not None
                    else (preservation_by_text[item] for item in edit.preserve_content)
                )
                if identifier in retained_preservation
            ),
            change_instruction=edit.change_instruction,
            membership_target_ids=membership_targets(edit),
        )
        for edit in plan.edits
    )
    native_mask = None
    region_guide = None
    soft_mask = None
    if request.capabilities.mask_transport is not MaskTransport.NONE:
        effective_region_ids = _effective_region_ids(plan)
        # An approved relation envelope adds support for its own edit's regions; the
        # per-region masks stay unchanged for every other caller.
        union = combine_masks(
            (
                *(region_masks[region_id].png for region_id in effective_region_ids),
                *relation_masks,
            ),
            width=source.descriptor.size.width,
            height=source.descriptor.size.height,
        )
        union = _clip_to_user_mask(request, union)
        image_role = {
            MaskTransport.NATIVE_MASK: ImageRole.NATIVE_MASK,
            MaskTransport.VISUAL_HINT: ImageRole.REGION_GUIDE,
            MaskTransport.SOFT_ALPHA_MASK: ImageRole.SOFT_MASK,
        }[request.capabilities.mask_transport]
        support_payload = _image_payload(
            f"support-{union.sha256[:24]}",
            image_role,
            union.png,
            request.max_image_pixels,
        )
        region_ids = effective_region_ids
        edit_ids = tuple(item.edit_id for item in edits)
        native_mask = (
            NativeMaskBinding(image=support_payload, region_ids=region_ids, edit_ids=edit_ids)
            if image_role is ImageRole.NATIVE_MASK
            else None
        )
        region_guide = (
            RegionGuideBinding(image=support_payload, region_ids=region_ids, edit_ids=edit_ids)
            if image_role is ImageRole.REGION_GUIDE
            else None
        )
        soft_mask = (
            SoftMaskBinding(image=support_payload, region_ids=region_ids, edit_ids=edit_ids)
            if image_role is ImageRole.SOFT_MASK
            else None
        )
    return EditRequest(
        schema_version="0.2" if references else "0.1",
        request_id=f"edit-{request.reviewed_plan.provenance.plan_sha256[:24]}",
        plan_id=request.reviewed_plan.provenance.plan_id,
        plan_sha256=request.reviewed_plan.provenance.plan_sha256,
        source=source,
        requirements=requirements,
        preservation=preservation,
        regions=regions,
        edits=edits,
        references=references,
        selected_mask_transport=request.capabilities.mask_transport,
        region_guide=region_guide,
        native_mask=native_mask,
        soft_mask=soft_mask,
        # A composite route never asks the editor to certify outside preservation.
        preservation_mode=(
            PreservationMode.SEMANTIC
            if strategy.is_composite
            else PreservationMode(request.policy.preservation_mode)
        ),
        canvas=_canvas_request(request.capabilities, source.descriptor.size),
        capabilities=request.capabilities,
        seed=request.editor_seed,
        # The user's own words replace the model-written rewrite; both would say the edit twice.
        rewritten_intent=request.rewritten_intent if sentence is None else None,
        user_sentence=sentence,
        item_parts=_editor_item_parts(request, plan, references),
    )


def _apply_object_fit(
    request: SupportAssemblyRequest,
    strategy: PreservationStrategy,
    source: ImagePayload,
    region_masks: dict[str, ValidatedMask],
    relation_masks: tuple[bytes, ...],
    plan: AuditPlan,
) -> tuple[dict[str, ValidatedMask], tuple[ObjectFitEvidence, ...]] | _SupportFailure:
    """Give each replaced object's support its configured margin (R3-OBJECT-FIT).

    Off (no settings or ``enabled: false``) returns the masks unchanged, the same mapping
    object. On, only a region whose every edit is a replacement of a singular visible or
    host-bound object is widened; any other shape that a replacement touches is refused by
    name, never skipped. The margin stays inside the frame and the user mask and outside every
    protected mask and the supports of all other regions.
    """

    settings = request.object_fit_settings
    if settings is None or not settings.enabled:
        return region_masks, ()
    replaced = {
        region_id
        for edit in plan.edits
        if edit.operation is EditOperationKind.REPLACE
        for region_id in edit.region_ids
    }
    # A hosted sub-region's parent is only its host, never an edit target of its own.
    targets = tuple(region_id for region_id in _effective_region_ids(plan) if region_id in replaced)
    if not targets:
        return region_masks, ()
    capabilities = request.capabilities
    assert capabilities is not None
    if capabilities.mask_transport is not MaskTransport.NATIVE_MASK:
        # A hint or mask-free route cannot hold the margin as a hard edit boundary.
        return _SupportFailure(SupportStatus.UNSUPPORTED, OBJECT_FIT_MASK_UNSUPPORTED)
    if effective_mask_dilation_px(
        strategy,
        request.reviewed_plan.plan,
        request.evidence,
        object_fit_active=True,
    ):
        # A second downstream dilation would widen the margin past what is recorded.
        return _SupportFailure(SupportStatus.UNSUPPORTED, OBJECT_FIT_DILATION_FORBIDDEN)
    region_by_id = {region.id: region for region in plan.regions}
    for region_id in targets:
        region = region_by_id[region_id]
        if (
            region.kind not in {RegionKind.EXISTING, RegionKind.HOST_SUBREGION}
            or region.selection in PLURAL_SELECTIONS
            or region.selection is RegionSelection.COUNT
            or relation_masks
        ):
            return _SupportFailure(SupportStatus.UNSUPPORTED, OBJECT_FIT_SCOPE_UNSUPPORTED)
        if any(
            edit.operation is not EditOperationKind.REPLACE
            for edit in plan.edits
            if region_id in edit.region_ids
        ):
            return _SupportFailure(SupportStatus.UNSUPPORTED, OBJECT_FIT_MIXED_OPERATIONS)
    assert request.evidence is not None
    size = source.descriptor.size
    protected = _protected_mask(request.evidence.protected_masks, size)
    fitted = dict(region_masks)
    records: list[ObjectFitEvidence] = []
    for region_id in targets:
        parent_id = region_by_id[region_id].parent_region_id
        # Per target: only this target and its own host are free to the margin; every other
        # region, another target and another target's host included, keeps its pixels.
        others = tuple(
            mask.png
            for other_id, mask in region_masks.items()
            if other_id not in {region_id, parent_id}
        )
        others_png = (
            None if not others else combine_masks(others, width=size.width, height=size.height).png
        )
        result = fit_object(
            region_masks[region_id],
            region_id=region_id,
            settings=settings,
            allowed_png=request.user_mask,
            host_png=None if parent_id is None else region_masks[parent_id].png,
            protected_png=None if protected is None else protected.png,
            others_png=others_png,
        )
        fitted[region_id] = result.mask
        records.append(result.evidence)
    return fitted, tuple(records)


def _clip_to_user_mask(request: SupportAssemblyRequest, support: ValidatedMask) -> ValidatedMask:
    """Clip the planned support to the user's mask (``AND``); an empty clip is refused.

    The user mask only narrows the edit: pixels outside it stay the source's. An empty result
    means the plan lies wholly outside the mask, which is named, never widened to fit.
    """

    if request.user_mask is None:
        return support
    clipped = intersect_masks(
        (support.png, request.user_mask), width=support.width, height=support.height
    )
    if clipped is None:
        raise UserMaskError(USER_MASK_EXCLUDES_PLAN)
    return clipped


# Safety-bound allowlist (B4a): only regions whose support is a plain observed or host-bound
# area may sit beside a drop; every other kind, including a future one, is refused by name.
_DROP_NARROWABLE_REGION_KINDS = frozenset({RegionKind.EXISTING, RegionKind.HOST_SUBREGION})


def _references_narrow_to(request: SupportAssemblyRequest, plan: AuditPlan) -> bool:
    """Whether the automatic pictures of this attempt can follow the edits left in ``plan``.

    Only a representative freeze says which item each picture serves. Every allocated picture
    must still serve a kept edit: the use authority admits exactly the allocated set, so a
    picture of the dropped edit alone can be neither sent nor silently left out.
    """

    overlay = request.auto_references
    if overlay is None:
        return True
    if not isinstance(overlay, AutoReferenceOverlay) or not overlay.item_parts:
        return False
    allocated = {asset for row in overlay.assignments for asset in row.reference_asset_ids}
    return allocated == {
        item.reference_asset_id
        for item in _kept_item_parts(request, plan)
        if item.reference_asset_id is not None
    }


def _out_of_region_scope(
    request: SupportAssemblyRequest,
    source: ImagePayload,
    region_masks: Mapping[str, ValidatedMask],
    relation: tuple[tuple[RelationEnvelopeEvidence, ValidatedMask], ...],
    reference_pass: ReferencePass | None,
) -> tuple[str, ...] | _SupportFailure:
    """The reviewed edits whose own support lies wholly outside the user mask (B4a).

    Decisions 375-378, 384: such an edit is a planner error; it is dropped, never edited and
    never widened to fit. The geometry decides: a declared scope (``dropped_edit_ids``) must
    equal the computed one over the edits in scope, or the attempt is refused. Narrowing is
    refused by name beside evidence it cannot narrow safely (relation envelopes, automatic
    references that do not state their items, placement or editor-placed regions) and when no
    edit is left.
    """

    plan = request.reviewed_plan.plan
    declared = request.dropped_edit_ids
    if request.user_mask is None:
        return ()
    in_scope = tuple(
        edit for edit in plan.edits if reference_pass is None or edit.id in reference_pass.edit_ids
    )
    width, height = source.descriptor.size.width, source.descriptor.size.height
    try:
        computed = tuple(
            edit.id
            for edit in in_scope
            if not edit_has_support_in_mask(
                [
                    region_masks[region_id].png
                    for region_id in _effective_region_ids(
                        plan.model_copy(update={"edits": (edit,)})
                    )
                ],
                request.user_mask,
                width=width,
                height=height,
            )
        )
    except ValueError:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, "edit_request_binding_invalid")
    scope_ids = {edit.id for edit in in_scope}
    if declared is not None and tuple(item for item in declared if item in scope_ids) != computed:
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, OUT_OF_REGION_SCOPE_MISMATCH)
    dropped = computed if declared is None else declared
    if not dropped:
        return ()
    if relation:
        # A relation envelope adds support the per-edit check does not see.
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, OUT_OF_REGION_UNSUPPORTED)
    if len(computed) == len(in_scope):
        # Nothing left to edit in scope: the existing, named refusal (the source is answered).
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, USER_MASK_EXCLUDES_PLAN)
    if not _references_narrow_to(request, narrowed_plan(plan, dropped)) or any(
        region.kind not in _DROP_NARROWABLE_REGION_KINDS for region in plan.regions
    ):
        return _SupportFailure(SupportStatus.NEEDS_REVIEW, OUT_OF_REGION_UNSUPPORTED)
    return dropped


def _canvas_request(capabilities: EditorCapabilities, source_size: ImageSize) -> CanvasRequest:
    """Choose one deterministic canvas contract without changing support geometry."""

    if CanvasMode.SOURCE_SIZE in capabilities.canvas_modes:
        return CanvasRequest(mode=CanvasMode.SOURCE_SIZE)
    if CanvasMode.FIXED_SIZE in capabilities.canvas_modes:
        return CanvasRequest(mode=CanvasMode.FIXED_SIZE)
    if CanvasMode.EXPLICIT_SIZE in capabilities.canvas_modes:
        return CanvasRequest(mode=CanvasMode.EXPLICIT_SIZE, size=source_size)
    raise ValueError("editor has no supported canvas mode")


def _preservation_bindings(
    plan: AuditPlan,
) -> tuple[
    tuple[PreservationBinding, ...],
    tuple[FrozenPreservationGoal, ...],
    Mapping[str, str],
]:
    bindings, by_text = preservation_bindings(plan.edits)
    # Protocol-bound: the union is frozen into the verifier request, the gate and the editor
    # request (512 goals each), so a plan beyond it is refused here, by name, before any of them.
    if len(bindings) > MAX_VERIFICATION_ITEMS:
        raise ValueError("the plan's distinct preservation texts exceed the verifier's goal bound")
    frozen = tuple(
        FrozenPreservationGoal(preservation_id=item.preservation_id, mandatory=True)
        for item in bindings
    )
    return bindings, frozen, MappingProxyType(by_text)


def _effective_region_ids(plan: AuditPlan) -> tuple[str, ...]:
    region_by_id = {region.id: region for region in plan.regions}
    effective: list[str] = []
    for edit in plan.edits:
        # A host sub-region narrows its parent, and the visible host of an added object
        # only locates it: neither parent is edit support for that edit.
        parent_ids = {
            region_by_id[region_id].parent_region_id
            for region_id in edit.region_ids
            if region_by_id[region_id].kind is RegionKind.HOST_SUBREGION
            or _is_hosted_placement(region_by_id, region_by_id[region_id], edit.operation)
        }
        for region_id in edit.region_ids:
            if region_id not in parent_ids and region_id not in effective:
                effective.append(region_id)
    return tuple(effective)


def _bottom_base_strip_mask(mask: ValidatedMask, *, base_fraction: float) -> ValidatedMask:
    """Return the bottom ``base_fraction`` strip of ``mask`` (or ``mask`` when ``1.0``)."""

    if base_fraction >= 1.0:
        return mask
    box = mask.box
    strip_height = max(1, math.ceil(base_fraction * (box.y1 - box.y0)))
    strip_y0 = max(box.y0, box.y1 - strip_height)
    with Image.new("L", (mask.width, mask.height), 0) as band:
        band.paste(255, (0, strip_y0, mask.width, box.y1))
        stripped = intersect_masks(
            (mask.png, encode_binary_mask(band)), width=mask.width, height=mask.height
        )
    assert stripped is not None
    return stripped


def _is_hosted_placement(
    region_by_id: Mapping[str, RegionProposal],
    region: RegionProposal,
    operation: EditOperationKind,
) -> bool:
    """Whether ``region`` is an added object's footprint located on a visible host."""

    return (
        operation is EditOperationKind.ADD
        and region.kind is RegionKind.PLACEMENT
        and region.parent_region_id is not None
        and region_by_id[region.parent_region_id].kind is RegionKind.EXISTING
    )


def policy_sha256(policy: CorrectionPolicy) -> str:
    """Return the canonical policy identity used across reviewed support boundaries."""

    if not isinstance(policy, CorrectionPolicy):
        raise TypeError("policy hash requires a CorrectionPolicy")
    encoded = json.dumps(
        policy.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _sam_response_sha256(response: SamResponse) -> str:
    encoded = json.dumps(
        response.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _source_payload(request: SupportAssemblyRequest) -> ImagePayload:
    digest = hashlib.sha256(request.source_bytes).hexdigest()
    if digest != request.reviewed_plan.provenance.source_sha256:
        raise ValueError("source bytes do not match reviewed plan provenance")
    return _image_payload(
        request.source_image_id,
        ImageRole.SOURCE,
        request.source_bytes,
        request.max_image_pixels,
    )


def _image_payload(
    image_id: str,
    role: ImageRole,
    data: bytes,
    max_image_pixels: int,
) -> ImagePayload:
    header = read_encoded_image_header(data, max_image_pixels=max_image_pixels)
    return ImagePayload(
        descriptor=ImageDescriptor(
            image_id=image_id,
            role=role,
            sha256=hashlib.sha256(data).hexdigest(),
            media_type=ImageMediaType(header.media_type),
            size=ImageSize(width=header.width, height=header.height),
            byte_count=len(data),
        ),
        data=data,
    )


def _protected_mask(masks: tuple[bytes, ...], size: ImageSize) -> ValidatedMask | None:
    if not masks:
        return None
    return combine_masks(masks, width=size.width, height=size.height)


def _selector_scope_thresholds(settings: SupportPreviewSettings | None) -> tuple[float, float]:
    """Return configured ROI selector tolerances, or strict unpadded bounds."""
    if settings is None:
        return 0.0, 1.0
    return (
        settings.source_selector_box_margin_fraction,
        settings.source_selector_min_mask_inside_fraction,
    )


def _within_selector_box(
    mask: ValidatedMask,
    box: tuple[float, float, float, float],
    *,
    box_margin_fraction: float = 0.0,
    min_mask_inside_fraction: float = 1.0,
) -> bool:
    if (
        isinstance(box_margin_fraction, bool)
        or not isinstance(box_margin_fraction, (int, float))
        or not math.isfinite(box_margin_fraction)
        or not 0.0 <= box_margin_fraction <= 1.0
    ):
        raise ValueError("source selector box margin fraction is invalid")
    if (
        isinstance(min_mask_inside_fraction, bool)
        or not isinstance(min_mask_inside_fraction, (int, float))
        or not math.isfinite(min_mask_inside_fraction)
        or not 0.0 < min_mask_inside_fraction <= 1.0
    ):
        raise ValueError("source selector minimum inside fraction is invalid")
    normalized = _normalized_box(box)
    strict_box = normalized_box_to_pixels(normalized, mask.width, mask.height)
    actual = mask.box
    strict_contained = (
        strict_box.x0 <= actual.x0 < actual.x1 <= strict_box.x1
        and strict_box.y0 <= actual.y0 < actual.y1 <= strict_box.y1
    )
    if strict_contained:
        return True
    if box_margin_fraction == 0.0 or min_mask_inside_fraction >= 1.0:
        return False
    margin_x = (normalized.x1 - normalized.x0) * box_margin_fraction
    margin_y = (normalized.y1 - normalized.y0) * box_margin_fraction
    allowed = normalized_box_to_pixels(
        NormalizedBox(
            x0=max(0.0, normalized.x0 - margin_x),
            y0=max(0.0, normalized.y0 - margin_y),
            x1=min(1.0, normalized.x1 + margin_x),
            y1=min(1.0, normalized.y1 + margin_y),
        ),
        mask.width,
        mask.height,
    )
    if not (
        allowed.x0 <= actual.x0 < actual.x1 <= allowed.x1
        and allowed.y0 <= actual.y0 < actual.y1 <= allowed.y1
    ):
        return False
    intersection = (
        max(strict_box.x0, actual.x0),
        max(strict_box.y0, actual.y0),
        min(strict_box.x1, actual.x1),
        min(strict_box.y1, actual.y1),
    )
    if intersection[0] >= intersection[2] or intersection[1] >= intersection[3]:
        return False
    with Image.open(io.BytesIO(mask.png)) as image:
        inside_pixels = image.convert("L").crop(intersection).histogram()[255]
    return mask.area_pixels > 0 and (inside_pixels / mask.area_pixels) >= min_mask_inside_fraction


def _normalized_box(value: tuple[float, float, float, float]) -> NormalizedBox:
    return NormalizedBox(x0=value[0], y0=value[1], x1=value[2], y1=value[3])


def _pipeline_input(
    request: SupportAssemblyRequest,
    strategy: PreservationStrategy,
    requirements: tuple[FrozenRequirement, ...],
    preservation: tuple[FrozenPreservationGoal, ...],
    status: SupportStatus,
    reason: str | None,
    edit_request: EditRequest | None,
    *,
    diagnostic_support_mask_png: bytes | None = None,
    protected_mask_png: bytes | None = None,
    support_envelopes: tuple[EnvelopeSupportEvidence, ...] = (),
    relation_envelopes: tuple[RelationEnvelopeEvidence, ...] = (),
    dropped_edit_ids: tuple[str, ...] = (),
    dropped_requirement_ids: tuple[str, ...] = (),
    object_fit: tuple[ObjectFitEvidence, ...] = (),
) -> CorrectionPipelineInput:
    work = CorrectionPipelineInput(
        job_id=request.job_id,
        reviewed_plan=request.reviewed_plan,
        config_sha256=request.reviewed_plan.provenance.config_sha256,
        support_status=status,
        support_reason_code=reason,
        edit_request=edit_request,
        diagnostic_support_mask_png=diagnostic_support_mask_png,
        protected_mask_png=protected_mask_png,
        user_mask_png=request.user_mask,
        keep_unchanged_requested=request.policy.keep_unchanged,
        support_envelopes=support_envelopes,
        relation_envelopes=relation_envelopes,
        support_preview_sha256=(
            request.evidence.preview_sha256 if request.evidence is not None else None
        ),
        requirements=requirements,
        preservation_goals=preservation,
        requested_preservation_mode=request.policy.preservation_mode,
        preservation_strategy=strategy.name,
        deadline_monotonic=request.deadline_monotonic,
        auto_reference_assignments=(
            () if request.auto_references is None else request.auto_references.assignments
        ),
        user_reference_ids=tuple(item.reference_id for item in request.user_references or ()),
        dropped_edit_ids=dropped_edit_ids,
        dropped_requirement_ids=dropped_requirement_ids,
        object_fit=object_fit,
        # Only ``_assemble`` flags a row, and only from an automatic boxes authority.
        automatic_placement=any(item.placer_not_applicable for item in requirements),
    )
    work._auto_reference_use = request.auto_reference_use
    work._edit_reference_plan = request.edit_reference_plan
    work._editor_text = request.editor_text
    return work
