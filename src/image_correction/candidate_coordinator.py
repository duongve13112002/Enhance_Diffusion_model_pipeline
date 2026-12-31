"""Configured multi-candidate coordination above the atomic correction pipeline."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING, Any, cast

from pydantic import BaseModel, ConfigDict, StrictBool, model_validator

from image_correction import best_effort_edit as effort
from image_correction.audit_plan import RegionKind, RequirementStatus
from image_correction.automatic_review import (
    GLOBAL_STRUCTURE_CHECK_UNQUALIFIED,
    read_clarification,
    record_automatic_pass,
    settle_automatic_exit,
    write_disposition,
)
from image_correction.candidate_text import (
    TEXT_SCOPE_PLAN_SHA256,
    own_text_mark_shadow,
)
from image_correction.contracts import (
    CorrectionRequest,
    CorrectionRequestV06,
    require_supported_cloud_logical_calls,
)
from image_correction.correction_jobs import (
    PLACEMENT_REPLAN_REQUIRED,
    UNPLANNED_DISPATCH_QUEUED,
    AutoReferenceRevokedError,
    CandidateAttemptRecord,
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionJobStoreError,
    DurableCorrectionJob,
    correction_request_digest,
)
from image_correction.correction_pipeline import (
    REFERENCE_GEOMETRY_UNSUPPORTED,
    SOURCE_GEOMETRY_UNSUPPORTED,
    CorrectionPipelineResult,
    PipelineStage,
    PipelineStatus,
    _re_edited,
    attempt_stage_timings,
    editor_placed_settled,
)
from image_correction.deliverable_label import (
    REASON_INTERPRETATION_UNCONFIRMED,
    REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
)
from image_correction.deterministic_composite import (
    CANDIDATE_ROUTE_UNSUPPORTED,
    COMPOSITE_PRECALL_REFUSALS,
    COMPOSITE_VERIFICATION_SCHEMA,
    EDITOR_PLACED_ROUTE_MASK_BOUND,
    PIXEL_EXACT_UNSUPPORTED,
    ROUTE_ELIGIBILITY_REFUSALS,
    CompositeCode,
    CompositeInputs,
    CompositeMeasurements,
    CompositeOutcome,
    CompositeProvenance,
    PreservationStrategyName,
    RouteFacts,
    first_eligible_route_index,
    route_ineligibility,
    verify_composite_outcome,
)
from image_correction.edit_round_reasons import without_round_annotations
from image_correction.editor_contracts import EditorResultStatus, EditorSupportCode
from image_correction.global_structure_metrics import (
    GlobalStructureParameters,
    measure_global_structure,
)
from image_correction.json_depth import (
    MAX_STORED_JSON_DEPTH,
    JsonDepthError,
    loads_bounded,
    validate_json_bounded,
)
from image_correction.keep_unchanged import RESTORE_OFF_REFUSED, off_refused
from image_correction.masking import MaskValidationError, combine_masks
from image_correction.placement_verification import PLACEMENT_INDEPENDENTLY_VERIFIED
from image_correction.planning_dispatch import (
    CHANGE_KIND_ACCEPTED_UNPROVEN,
    EXTENSION_DISPATCH_KEYS,
    GENERATION_DISPATCH_KEYS,
    GENERATION_JOB_METADATA_KEY,
    GENERATION_PLANNER_STOP_KEY,
    IN_PROCESS_JOB_ID,
    KEY_AFTER_UNOBSERVED_TARGET,
    KEY_AFTER_UNPLANNED_VIOLATION,
    KEY_AFTER_UNUSABLE_PLANNER_REPLY,
    KEY_CARRY_UNSENT_INPUTS,
    KEY_IMPLIED_WHOLE_IMAGE_SCOPE,
    KEY_UNPLANNED_FROM_GENERATION,
    KEY_UNPLANNED_WITH_USER_SCOPE,
    OPEN_QUESTION_TRIGGER,
    PLANNING_DISPATCH_GATE,
    REFUSED_FACT_MISSING,
    REFUSED_RECORD_INVALID,
    REFUSED_SINGLE_DISPATCH_UNSUPPORTED,
    SCOPE_GLOBAL_EDIT,
    SCOPE_IMPLIED,
    SCOPE_USER_MASK,
    UnplannedDispatchRecord,
    UnplannedEditDispatch,
    UnplannedFacts,
    admit_unplanned,
    enabled_extension_keys,
    enabled_generation_keys,
    generation_planner_stop,
    generation_references,
    generation_scope,
    record_keys_enabled,
    unplanned_descriptor,
    unplanned_record,
    unplanned_record_matches,
    unplanned_trigger,
    unsent_request_inputs,
)
from image_correction.reference_dispatch import (
    EDIT_REFERENCE_PLAN_MISMATCH,
    EditReferencePlanMismatchError,
    unique_edit_dispatches,
)
from image_correction.reference_prompt_compiler import editor_prompt_record
from image_correction.requirement_ledger import CLARIFICATION_USABLE
from image_correction.resources import run_non_abandonable_thread
from image_correction.result_gate import EDITOR_PLACED_UNVERIFIED_REASON, FinalResultStatus
from image_correction.support_assembly import policy_sha256
from image_correction.technical_verifier import (
    TechnicalCheckId,
    TechnicalCheckStatus,
    TechnicalOutcome,
    is_editor_placed_shape,
    is_source_reuse_shape,
)
from image_correction.user_mask import (
    OUT_OF_REGION_DROPPED,
    SOURCE_DELIVERY_REASONS,
    USER_MASK_EDITOR_UNSUPPORTED,
    USER_MASK_SOFT_GUIDE,
    order_routes_for_user_mask,
)
from image_correction.user_supplied_references import UserSuppliedReference

if TYPE_CHECKING:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.count_observation import CountObservation
    from image_correction.count_qualification import QualifiedCountRoute
    from image_correction.count_removal import CountBinding
    from image_correction.count_route_reading import (
        CountRouteReader,
        CountRouteReadings,
        CountRouteRow,
    )
    from image_correction.count_source import ConceptBasis, SourceCounterIdentity
    from image_correction.language_fields import CountReading as FieldCountReading
    from image_correction.openai_count_route import OpenAICountRouteReader
    from image_correction.placement_verification import (
        PlacementJudgement,
        PlacementVerificationPolicy,
    )
    from image_correction.verification_contracts import VerificationReport

# Job reason for an empty reviewed support mask on a composite route (verified no-op).
COMPOSITE_EMPTY_MASK_JOB_REASON = "candidate_support_mask_empty"
# Protocol-bound refusal: missing or mismatched durable composite evidence.
COMPOSITE_EVIDENCE_UNBOUND = "composite_evidence_unbound"
# Protocol-bound refusal: a paused candidate no longer matches its live route.
CANDIDATE_REVIEW_ROUTE_MISMATCH = "candidate_review_route_mismatch"
# Protocol-bound reason: a placement child's candidate needs a human final count.
PLACEMENT_FINAL_COUNT_REQUIRED = "placement_final_count_required"
# Protocol-bound pass reason: a qualified verifier route attested the final count (295 F4).
FINAL_COUNT_VERIFIER_ATTESTED = "final_count_verifier_attested"
# Decision 317(1): an editor-placed ADD counted by the verifier's own status, not a route.
COUNT_BASIS_VERIFIER_STATUS = "count_basis_verifier_status_unqualified"
# R-256: why a final count could not be attested by a route (kept in the disposition).
COUNT_ROUTE_NONE = "count_route_none"
COUNT_ROUTE_UNQUALIFIED = "count_route_unqualified"
# Protocol-bound reason: a placement job (F4 child or automatic ADD) runs only the primary
# route its record binds; a configured fallback list is skipped by this name (RR1).
PLACEMENT_FALLBACK_NOT_APPLICABLE = "fallback_not_applicable_to_placement"
# Protocol-bound reason of a zero-call route skip and of a job no route can serve.
# Candidate records that prove no editor ran and no quality verdict exists.
_UNSUPPORTED_SKIP_CODES = frozenset({CANDIDATE_ROUTE_UNSUPPORTED}) | ROUTE_ELIGIBILITY_REFUSALS


# Protocol-bound: the stored artifacts a path B record is re-verified against (decision 1050).
_UNPLANNED_BOUND_KINDS = frozenset(
    {
        CorrectionArtifactKind.UNPLANNED_DISPATCH,
        CorrectionArtifactKind.REQUEST,
        CorrectionArtifactKind.SOURCE_IMAGE,
        CorrectionArtifactKind.REFERENCE_BUNDLE,
        CorrectionArtifactKind.USER_MASK,
        CorrectionArtifactKind.USER_REFERENCE_IMAGE,
    }
)


class CandidateCoordinatorError(RuntimeError):
    """A candidate sequence could not continue without changing its meaning."""


class CandidateAdmissionError(CandidateCoordinatorError):
    """The bounded coordinator admission queue is full."""


class CandidatePolicyMode(StrEnum):
    SINGLE = "single"
    ORDERED = "ordered"
    CAPABILITY_AWARE = "capability_aware"


class CandidateReviewMode(StrEnum):
    ALWAYS_REVIEW = "always_review"
    POLICY_SELECTABLE = "policy_selectable"
    AUTOMATIC = "automatic"


class CandidateReviewDecision(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"


# Protocol-bound job reasons for a reviewed relation envelope candidate (N055).
RELATION_CANDIDATE_REVIEW_REQUIRED = "relation_candidate_review_required"
RELATION_ATTESTATION_REQUIRED = "relation_candidate_attestation_required"
RELATION_ATTESTATION_UNEXPECTED = "relation_candidate_attestation_unexpected"
RELATION_ATTESTATION_INVALID = "relation_candidate_attestation_invalid"


class RelationCandidateAttestation(BaseModel):
    """A reviewer's explicit native-resolution check of one relation candidate.

    User decision 148 keeps the person's position, identity, view and clothes fixed,
    and a relocation must land on the approved footprint; nothing mechanical checks
    these inside the envelope (C07 attempt 2, Opus O1). Acceptance therefore needs
    every attestation as a strict ``True``; omission, ``False`` or a truthy string
    never accepts.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    holder_position_preserved: StrictBool
    holder_identity_preserved: StrictBool
    holder_view_preserved: StrictBool
    holder_clothing_preserved: StrictBool
    held_object_on_approved_footprint: StrictBool

    @model_validator(mode="after")
    def require_every_attestation(self) -> RelationCandidateAttestation:
        if not all(getattr(self, name) for name in type(self).model_fields):
            raise ValueError("a relation candidate needs every reviewer attestation")
        return self


def _revalidated_attestation(value: object) -> RelationCandidateAttestation:
    """Rebuild an attestation from its current content through full strict validation.

    ``model_copy(update=...)`` and ``model_construct`` produce the exact class without
    validation (C07 attempt 3, Sol R2-F1), so the type alone is never authority. The
    returned copy is owned by the gate, and every field must be strictly ``True``.
    """
    if type(value) is not RelationCandidateAttestation:
        raise CandidateCoordinatorError(RELATION_ATTESTATION_UNEXPECTED)
    try:
        rebuilt = validate_json_bounded(
            RelationCandidateAttestation,
            value.model_dump_json(warnings=False),
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    except (ValueError, TypeError, AttributeError):
        raise CandidateCoordinatorError(RELATION_ATTESTATION_INVALID) from None
    if rebuilt != value or not all(
        getattr(rebuilt, name) is True for name in RelationCandidateAttestation.model_fields
    ):
        raise CandidateCoordinatorError(RELATION_ATTESTATION_INVALID)
    return rebuilt


class CandidateRouteRefusalError(Exception):
    """A route refused the job before any provider call (MASKFREE N2).

    ``code`` must be a route-eligibility refusal (``ROUTE_ELIGIBILITY_REFUSALS``); the
    coordinator then settles the job under that name instead of an ambiguous outcome.
    """

    code: str


@dataclass(frozen=True, slots=True)
class CandidateExecutionContext:
    """Per-attempt control values; no provider choice is hidden in the context."""

    job_id: str
    ordinal: int
    service_id: str
    capability_id: str
    authorization_id: str
    support_deadline_monotonic: float
    deadline_monotonic: float
    max_logical_calls: int
    max_safe_transport_attempts: int
    retry_ambiguous_outcomes: bool
    gpu_ids: tuple[int, ...]
    max_gpu_workers: int
    cancel_requested: Callable[[], bool]
    # Safety-bound: unknown admission signal refuses cloud dispatch.
    dispatch_cancel_requested: Callable[[], bool] | None = None
    # Decision 1048 (Q5, safety-bound): a planning dispatch reaches the editor at most once in
    # this attempt: no reference passes, no same-editor rounds, and a second editor call is
    # refused before transport. Only a route with ``single_dispatch`` is given this context.
    single_editor_dispatch: bool = False
    # Decision 1050 path B: the job has no reviewed plan and no route authorization; the executor
    # must run its stored, re-verified dispatch record instead (``authorization_id`` is its plan
    # id). Always together with ``single_editor_dispatch``.
    unplanned_dispatch: bool = False


CandidateExecutor = Callable[[CandidateExecutionContext], CorrectionPipelineResult]
CandidateCompatibility = Callable[[str], bool]


@dataclass(frozen=True, slots=True)
class UnplannedInputs:
    """The verified stored inputs of one job, as the runtime's asset loader returned them."""

    request: CorrectionRequest | CorrectionRequestV06
    source: bytes
    user_mask: bytes | None
    # The mask passed ``validate_user_mask`` against the source geometry on this very load.
    mask_editable_pixels: int | None
    carries_user_references: bool
    # The same references as uploaded, in request order (hash-checked by the loader).
    user_references: tuple[UserSuppliedReference, ...] = ()


# Whether the whole instruction fits one route's prompt budget, decided without any editor call.
UnplannedPromptFit = Callable[[UnplannedEditDispatch, UnplannedInputs], bool]


@dataclass(frozen=True, slots=True)
class CandidateRoute:
    """One named service route with exact eligibility and lifecycle ownership."""

    service_id: str
    capability_id: str
    production_eligible: bool
    evaluation_only: bool
    resource_domain: str
    preservation_strategy: PreservationStrategyName
    supports: CandidateCompatibility
    execute: CandidateExecutor
    cancel_and_cleanup: Callable[[str], None]
    # Advertised capability of the route (editor capabilities, never a source default).
    supports_pixel_exact: bool = False
    # The qualified capability sends no mask (289a); absent means mask-bound (fail closed).
    mask_free: bool = False
    # Decision 300: a capacity-one Images Edit binding serves only editor-placed ADD jobs.
    # ``candidate_routes_from_runtime`` always sets it from the configuration.
    editor_placed_only: bool = False
    # Decision 384: the qualified capability sends the mask only as guidance
    # (``SOFT_MASK_TRANSPORTS``). Neither ``mask_free`` nor ``soft_mask`` means a hard
    # mask route (``NATIVE_MASK``), the fail-closed default.
    soft_mask: bool = False
    # Whether the endpoint is operated by a third party.
    cloud_boundary: bool = False
    # Decision 1048: the executor honours ``CandidateExecutionContext.single_editor_dispatch``
    # (one editor call per attempt). Absent means a planning dispatch never runs on this route.
    single_dispatch: bool = False
    # Decision 1050 path B: the route's zero-call prompt check. Absent means it never fits.
    unplanned_prompt_fits: UnplannedPromptFit | None = None
    # Decision 1052: the route's zero-call check that it sends the source, the mask and every user
    # reference exactly as uploaded within its limits. Absent means it does not.
    unplanned_references_fit: UnplannedPromptFit | None = None

    def __post_init__(self) -> None:
        if self.unplanned_prompt_fits is not None and not callable(self.unplanned_prompt_fits):
            raise TypeError("candidate route plan-less prompt check must be callable")
        if self.unplanned_references_fit is not None and not callable(
            self.unplanned_references_fit
        ):
            raise TypeError("candidate route plan-less reference check must be callable")
        if type(self.cloud_boundary) is not bool:
            raise TypeError("candidate route cloud boundary fact is invalid")
        if type(self.single_dispatch) is not bool:
            raise TypeError("candidate route single-dispatch fact is invalid")
        for label, value in (
            ("service_id", self.service_id),
            ("capability_id", self.capability_id),
            ("resource_domain", self.resource_domain),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"candidate {label} is invalid")
        if not isinstance(self.preservation_strategy, PreservationStrategyName):
            raise TypeError("candidate preservation strategy is invalid")
        if type(self.supports_pixel_exact) is not bool:
            raise TypeError("candidate pixel-exact capability is invalid")
        if type(self.mask_free) is not bool:
            raise TypeError("candidate mask transport capability is invalid")
        if type(self.editor_placed_only) is not bool:
            raise TypeError("candidate editor-placed-only fact is invalid")
        if type(self.soft_mask) is not bool or (self.soft_mask and self.mask_free):
            raise TypeError("candidate soft mask transport capability is invalid")
        if self.evaluation_only and self.production_eligible:
            raise ValueError("evaluation-only routes cannot be production eligible")
        if not callable(self.supports):
            raise TypeError("candidate route supports must be callable")
        if not callable(self.execute):
            raise TypeError("candidate route execute must be callable")
        if not callable(self.cancel_and_cleanup):
            raise TypeError("candidate route cancel_and_cleanup must be callable")


@dataclass(frozen=True, slots=True)
class CandidateRouteCallbacks:
    """Concrete service callbacks injected for one configured route identity."""

    capability_id: str
    supports: CandidateCompatibility
    execute: CandidateExecutor
    cancel_and_cleanup: Callable[[str], None]
    supports_pixel_exact: bool = False
    mask_free: bool = False
    soft_mask: bool = False
    # Decision 1048: the executor caps a planning dispatch at one editor call.
    single_dispatch: bool = False
    # Decision 1050 path B: see ``CandidateRoute.unplanned_prompt_fits``.
    unplanned_prompt_fits: UnplannedPromptFit | None = None
    # Decision 1052: see ``CandidateRoute.unplanned_references_fit``.
    unplanned_references_fit: UnplannedPromptFit | None = None

    def __post_init__(self) -> None:
        if self.unplanned_prompt_fits is not None and not callable(self.unplanned_prompt_fits):
            raise TypeError("candidate route callback plan-less prompt check must be callable")
        if self.unplanned_references_fit is not None and not callable(
            self.unplanned_references_fit
        ):
            raise TypeError("candidate route callback plan-less reference check must be callable")
        if not isinstance(self.capability_id, str) or not self.capability_id:
            raise ValueError("candidate route callback capability identity is invalid")
        if type(self.single_dispatch) is not bool:
            raise TypeError("candidate route callback single-dispatch fact is invalid")
        if type(self.supports_pixel_exact) is not bool:
            raise TypeError("candidate route callback pixel-exact capability is invalid")
        if type(self.mask_free) is not bool:
            raise TypeError("candidate route callback mask transport capability is invalid")
        if type(self.soft_mask) is not bool or (self.soft_mask and self.mask_free):
            raise TypeError("candidate route callback soft mask capability is invalid")
        if not callable(self.supports) or not callable(self.execute):
            raise TypeError("candidate route callbacks are invalid")
        if not callable(self.cancel_and_cleanup):
            raise TypeError("candidate route cleanup callback is invalid")


@dataclass(frozen=True, slots=True)
class CandidateCoordinatorSettings:
    """Operational policy injected from validated correction configuration."""

    policy_mode: CandidatePolicyMode
    # The whole route chain: configured order, then the editor fallback list (282c).
    ordered_service_ids: tuple[str, ...]
    review_mode: CandidateReviewMode
    max_concurrent_jobs: int
    max_queue_jobs: int
    support_timeout_seconds: float
    candidate_timeout_seconds: float
    shutdown_timeout_seconds: float
    max_editor_logical_calls: int
    max_safe_transport_attempts: int
    retry_ambiguous_outcomes: bool
    gpu_ids: tuple[int, ...]
    max_gpu_workers: int
    # R-255: both come from the validated profile; no source default (decisions 287a, 304).
    placement_fallback: str
    relative_count_method: str
    # G9b: the configured count route (``none`` skips count checks, decision 316(2)) and the
    # editor-placed ADD enforcement (decision 317(1)) come from the validated profile, no source
    # default; production wiring passes ``count_verification.route`` and ``.enforcement``.
    count_route: str
    editor_placed_count: str
    allow_global_edit: bool = False
    # B3b-2 (``correction.best_effort_edit.enabled``). Safety-bound: absent means a job with
    # no trusted plan keeps its refusal; production wiring always passes the profile value.
    best_effort_edit: bool = False
    # Decision 1048 (``correction.planning_dispatch``): paths A and B of the planning-incomplete
    # edit dispatch. Safety-bound: absent means a job stopped in planning keeps its stop;
    # production wiring always passes the profile values. Path A is admitted by the gate, path B
    # by ``dispatch_unplanned``.
    planning_dispatch_after_open_questions: bool = False
    planning_dispatch_unplanned_with_user_scope: bool = False
    # Decision 1052: the enabled generation-leg keys (``GENERATION_DISPATCH_KEYS``). Safety-bound:
    # absent means path B refuses every job of the generate-then-correct leg.
    planning_dispatch_generation_keys: frozenset[str] = frozenset()
    # Decisions 1065, 1066: the enabled path B extensions (``EXTENSION_DISPATCH_KEYS``).
    # Safety-bound: absent means each of those stops stands.
    planning_dispatch_extension_keys: frozenset[str] = frozenset()
    # Safety-bound: absent means a global edit is never passed automatically (rule 5).
    automatic_global_pass: str | None = None
    # Safety-bound: absent means a final count is never attested by the verifier (G17).
    # Mapped from ``count_verification``: ``count_verified`` exactly for ``use: attest``.
    automatic_count_pass: str | None = None
    # R-073: the verified, passing qualification report of the verifier route in use; it is
    # required by, and only allowed with, ``count_verified`` (R3-COUNT-VERIFIER-QUAL).
    count_qualification: QualifiedCountRoute | None = None
    # Decision 317(3): method B's configured vlm or claude SOURCE counter; a stored count
    # record serves F4 only when it names exactly this counter (``None`` for SAM).
    source_counter: SourceCounterIdentity | None = None
    # G2j: what method B's SAM source record holds its English concept to (the configured
    # translator and the planner's tag mode). Safety-bound: absent means no SAM record serves F4.
    source_concept_basis: ConceptBasis | None = None
    # Decision 502. Safety-bound: absent means an automatic ADD placement never passes (it ends
    # at G17 unverified); production wiring passes ``automatic_add.post_edit_verification``.
    placement_verification: PlacementVerificationPolicy | None = None
    # R-028 (decision 512). Safety-bound: absent means no pixel evidence can be re-gated, so a
    # global edit never auto-passes; production wiring passes ``correction.global_structure``.
    global_structure: GlobalStructureParameters | None = None

    def __post_init__(self) -> None:
        if type(self.allow_global_edit) is not bool:
            raise ValueError("deployment global permission must be boolean")
        if (
            type(self.planning_dispatch_after_open_questions) is not bool
            or type(self.planning_dispatch_unplanned_with_user_scope) is not bool
        ):
            raise ValueError("planning dispatch settings must be boolean")
        if (
            type(self.planning_dispatch_generation_keys) is not frozenset
            or not self.planning_dispatch_generation_keys <= GENERATION_DISPATCH_KEYS
        ):
            raise ValueError("planning dispatch generation keys are invalid")
        if (
            type(self.planning_dispatch_extension_keys) is not frozenset
            or not self.planning_dispatch_extension_keys <= EXTENSION_DISPATCH_KEYS
        ):
            raise ValueError("planning dispatch extension keys are invalid")
        if self.global_structure is not None and not isinstance(
            self.global_structure, GlobalStructureParameters
        ):
            raise TypeError("global structure parameters are invalid")
        if self.placement_verification is not None:
            from image_correction.placement_verification import PlacementVerificationPolicy

            if not isinstance(self.placement_verification, PlacementVerificationPolicy):
                raise TypeError("placement verification policy is invalid")
        if self.source_counter is not None:
            from image_correction.count_source import SourceCounterIdentity

            if not isinstance(self.source_counter, SourceCounterIdentity):
                raise TypeError("source counter identity is invalid")
        if self.source_concept_basis is not None:
            from image_correction.count_source import ConceptBasis

            if not isinstance(self.source_concept_basis, ConceptBasis):
                raise TypeError("source concept basis is invalid")
        if self.count_qualification is not None:
            from image_correction.count_qualification import QualifiedCountRoute

            if not isinstance(self.count_qualification, QualifiedCountRoute):
                raise TypeError("count qualification is invalid")
        if (self.automatic_count_pass == "count_verified") != (
            self.count_qualification is not None
        ):
            raise ValueError("count_verified requires a verified count qualification, and only it")
        from image_correction.count_source import RELATIVE_COUNT_METHODS

        if self.relative_count_method not in RELATIVE_COUNT_METHODS:
            raise ValueError("relative count method is invalid")
        if self.count_route not in (
            "vlm",
            "claude",
            "gemini",
            "openai",
            "sam",
            "agreement",
            "none",
        ):
            raise ValueError("count route is invalid")
        if self.automatic_count_pass == "count_verified" and self.count_route == "none":
            raise ValueError("count route none never attests")
        if self.editor_placed_count not in ("qualified_route", "verifier_status"):
            raise ValueError("editor-placed count enforcement is invalid")
        if self.placement_fallback not in ("primary_only", "replan"):
            raise ValueError("automatic ADD placement fallback policy is invalid")
        if self.automatic_global_pass not in (
            None,
            "completed_unverified_only",
            "structure_verified",
        ):
            raise ValueError("automatic global pass policy is invalid")
        if self.automatic_count_pass not in (None, "completed_unverified_only", "count_verified"):
            raise ValueError("automatic count pass policy is invalid")
        if not isinstance(self.policy_mode, CandidatePolicyMode):
            raise TypeError("candidate policy mode is invalid")
        if not isinstance(self.review_mode, CandidateReviewMode):
            raise TypeError("candidate review mode is invalid")
        if not self.ordered_service_ids or len(self.ordered_service_ids) != len(
            set(self.ordered_service_ids)
        ):
            raise ValueError("candidate route order must be non-empty and unique")
        if any(not isinstance(item, str) or not item for item in self.ordered_service_ids):
            raise ValueError("candidate route identity is invalid")
        if type(self.max_concurrent_jobs) is not int or self.max_concurrent_jobs < 2:
            raise ValueError("candidate concurrency must permit independent overlap")
        if type(self.max_queue_jobs) is not int or self.max_queue_jobs < 0:
            raise ValueError("candidate queue capacity is invalid")
        for label, value in (
            ("support_timeout_seconds", self.support_timeout_seconds),
            ("candidate_timeout_seconds", self.candidate_timeout_seconds),
            ("shutdown_timeout_seconds", self.shutdown_timeout_seconds),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError(f"{label} must be finite and positive")
        if self.shutdown_timeout_seconds >= self.candidate_timeout_seconds:
            raise ValueError("candidate shutdown timeout must fit inside its stage timeout")
        if self.support_timeout_seconds >= self.candidate_timeout_seconds:
            raise ValueError("support timeout must fit inside candidate timeout")
        require_supported_cloud_logical_calls("cloud editor", self.max_editor_logical_calls)
        # The count is the profile's 1 + transport_retries; the role call limit bounds spend.
        if (
            type(self.max_safe_transport_attempts) is not int
            or self.max_safe_transport_attempts < 1
        ):
            raise ValueError("safe transport-attempt count is invalid")
        if type(self.retry_ambiguous_outcomes) is not bool or self.retry_ambiguous_outcomes:
            raise ValueError("ambiguous provider outcomes cannot be retried")
        if len(self.gpu_ids) != len(set(self.gpu_ids)) or any(
            type(item) is not int or item < 0 for item in self.gpu_ids
        ):
            raise ValueError("candidate GPU identities are invalid")
        if (
            type(self.max_gpu_workers) is not int
            or self.max_gpu_workers < 0
            or self.max_gpu_workers != len(self.gpu_ids)
        ):
            raise ValueError("candidate GPU worker budget must match selected devices")


class _ResourceDomainGate:
    """Allow one service to overlap while excluding incompatible peer services."""

    def __init__(self) -> None:
        self._condition = asyncio.Condition()
        self._service_id: str | None = None
        self._leases = 0

    async def acquire(self, service_id: str) -> None:
        async with self._condition:
            await self._condition.wait_for(
                lambda: self._service_id is None or self._service_id == service_id
            )
            self._service_id = service_id
            self._leases += 1

    async def release(self, service_id: str) -> None:
        async with self._condition:
            if self._service_id != service_id or self._leases < 1:
                raise CandidateCoordinatorError("resource-domain lease accounting changed")
            self._leases -= 1
            if self._leases == 0:
                self._service_id = None
                self._condition.notify_all()


class CandidateCoordinator:
    """Progress configured routes without rerunning an immutable prior attempt."""

    def __init__(
        self,
        *,
        store: CorrectionJobStore,
        routes: tuple[CandidateRoute, ...],
        settings: CandidateCoordinatorSettings,
        count_reader: CountRouteReader | None = None,
        observe_source_marks: bool = False,
        resolved: ResolvedRuntimeSettings | None = None,
    ) -> None:
        if not isinstance(store, CorrectionJobStore):
            raise TypeError("candidate coordinator store is invalid")
        if not isinstance(settings, CandidateCoordinatorSettings):
            raise TypeError("candidate coordinator settings are invalid")
        # R-256: an attesting route that reads with its own calls (claude, sam, agreement)
        # needs its reader, else its count would silently never attest; a reader serves only
        # its own route; route vlm reads in the job's own verification and needs none.
        if (
            count_reader is None
            and settings.count_route not in ("vlm", "none")
            and settings.automatic_count_pass == "count_verified"
        ):
            raise ValueError(
                f"count route {settings.count_route} attests with a route reader, and none is "
                "composed: pass count_reader or configure count_verification without attest"
            )
        if count_reader is not None and count_reader.route_kind != settings.count_route:
            raise ValueError("candidate count route reader does not match the count route")
        route_by_id = {route.service_id: route for route in routes}
        if len(route_by_id) != len(routes):
            raise ValueError("candidate route service IDs must be unique")
        missing = set(settings.ordered_service_ids).difference(route_by_id)
        if missing:
            raise ValueError("candidate policy references an unavailable service route")
        if (
            settings.policy_mode is CandidatePolicyMode.SINGLE
            and len(settings.ordered_service_ids) != 1
        ):
            raise ValueError("single candidate policy requires exactly one route")
        self._store = store
        self._settings = settings
        self._routes = tuple(route_by_id[item] for item in settings.ordered_service_ids)
        self._slots = asyncio.Semaphore(settings.max_concurrent_jobs)
        self._domain_gates: dict[str, _ResourceDomainGate] = {}
        self._admission_lock = threading.Lock()
        self._admitted = 0
        self._max_admitted = settings.max_concurrent_jobs + settings.max_queue_jobs
        self._cancel_events: dict[str, threading.Event] = {}
        self._active_routes: dict[str, CandidateRoute] = {}
        self._count_reader = count_reader
        self._observe_source_marks = observe_source_marks
        self._resolved = resolved

    @property
    def review_mode(self) -> CandidateReviewMode:
        """Validated configured choice to freeze into newly admitted jobs."""
        return self._settings.review_mode

    @property
    def planning_dispatch_after_open_questions(self) -> bool:
        """``correction.planning_dispatch.after_open_questions``: the runtime hands it to the
        gate with the job facts (decision 1048 path A)."""
        return self._settings.planning_dispatch_after_open_questions

    @property
    def planning_dispatch_unplanned_with_user_scope(self) -> bool:
        """``correction.planning_dispatch.unplanned_with_user_scope``: the runtime reads it
        before it loads anything for ``dispatch_unplanned`` (decision 1050 path B)."""
        return self._settings.planning_dispatch_unplanned_with_user_scope

    @property
    def planning_dispatch_generation_keys(self) -> frozenset[str]:
        """The enabled generation-leg keys (decision 1052): the runtime reads them to try path B
        at the two stops that otherwise end the job before it."""
        return self._settings.planning_dispatch_generation_keys

    async def run_until_pause(self, job_id: str, *, expected_etag: str) -> DurableCorrectionJob:
        """Run safe-to-advance routes until review, terminal state, or ambiguity."""

        with self._admission_lock:
            if self._admitted >= self._max_admitted:
                raise CandidateAdmissionError("candidate coordinator admission is full")
            self._admitted += 1
        try:
            async with self._slots:
                if not self._observe_source_marks:
                    return await self._run_admitted(job_id, expected_etag=expected_etag)
                async with own_text_mark_shadow() as shadow:
                    result = await self._run_admitted(job_id, expected_etag=expected_etag)
                    if not result.cancel_requested and result.state in {
                        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
                        CorrectionJobState.COMPLETED,
                        CorrectionJobState.COMPLETED_UNVERIFIED,
                        CorrectionJobState.NEEDS_REVIEW,
                    }:
                        await shadow.finish_observations()
                    return result
        finally:
            with self._admission_lock:
                self._admitted -= 1
            current = self._store.get_job(job_id)
            if (
                current is None
                or current.state.is_terminal
                or (current.state.is_review_pause and current.candidate_review_mode != "automatic")
            ):
                self._cancel_events.pop(job_id, None)

    async def _run_admitted(
        self,
        job_id: str,
        *,
        expected_etag: str,
    ) -> DurableCorrectionJob:
        job = self._store.get_job(job_id)
        if job is None:
            raise CandidateCoordinatorError("candidate job does not exist")
        if job.etag != expected_etag:
            raise CorrectionJobConflictError("candidate job ETag is stale")
        if job.state is not CorrectionJobState.CANDIDATE_QUEUED:
            raise CandidateCoordinatorError("candidate job is not queued")
        try:
            parent_reference_refused = self._store.placement_parent_reference_revoked(job_id)
        except AutoReferenceRevokedError:
            parent_reference_refused = True
        if parent_reference_refused:
            return self._store.transition(
                job_id,
                CorrectionJobState.FAILED,
                expected_etag=job.etag,
                reason_code="auto_reference_authority_revoked",
            )
        review_mode = (
            CandidateReviewMode(job.candidate_review_mode)
            if job.candidate_review_mode is not None
            else self._settings.review_mode
        )
        # R3-AUTO-MODE: a job frozen as automatic never reaches a human-exit state; every
        # former exit settles through the allowlist in ``automatic_review``.
        automatic_exits = (
            review_mode is CandidateReviewMode.AUTOMATIC and job.candidate_review_mode is not None
        )
        if automatic_exits and job.reason_code == effort.BEST_EFFORT_QUEUED:
            # A queued fallback from an earlier version must never enter an editor route.
            choice = (
                self.best_effort_decision(job_id)
                if self._settings.best_effort_edit
                else effort.BestEffortChoice("none", effort.REFUSED_CHANGE_SCOPE)
            )
            return self._settle_best_effort(job, self._queued_trigger(job_id), choice)
        routes = self._eligible_routes(job_id)
        prior = self._store.candidates_for_job(job_id)
        if any(item.ordinal >= job.candidate_index for item in prior):
            raise CandidateCoordinatorError("candidate cursor would repeat stored evidence")
        if job.candidate_index >= len(routes):
            reason = (
                USER_MASK_EDITOR_UNSUPPORTED
                if not routes
                and self._has_user_mask(job_id)
                and IN_PROCESS_JOB_ID.fullmatch(job_id)
                else "candidate_routes_exhausted"
            )
            if automatic_exits:
                return self._automatic_exit(job_id, "G10", reason, expected_etag=job.etag)
            return self._store.transition(
                job_id,
                CorrectionJobState.NEEDS_REVIEW,
                expected_etag=job.etag,
                reason_code=reason,
            )

        cancel_event = self._cancel_events.setdefault(job_id, threading.Event())
        # Unknown scope facts never skip a route; the ``_may_advance`` backstop applies.
        stored_global, stored_mode, stored_editor_placed = self._stored_plan_facts(job_id)
        global_edit = stored_global is True
        editor_placed = stored_editor_placed is True
        global_removal = self._stored_global_removal(job_id)
        # Decision 1048: a planning dispatch runs on the first route that can serve it, once.
        dispatch_job = self._planning_dispatch_job(job_id)
        # Decision 1050 path B: no plan and no authorization; the stored record stands in for
        # both, and only after it re-verifies against the stored inputs.
        unplanned_job = self._holds_unplanned_record(job_id)
        unplanned = self._verified_unplanned_record(job) if unplanned_job else None
        if unplanned_job and (unplanned is None or not automatic_exits or prior):
            return self._refuse_unplanned(job, automatic_exits)
        if unplanned is not None:
            global_edit = unplanned.descriptor.scope != SCOPE_USER_MASK
        for ordinal in range(job.candidate_index, len(routes)):
            job = self._store.get_job(job_id)
            if job is None:
                raise CandidateCoordinatorError("candidate job disappeared")
            if job.cancel_requested or cancel_event.is_set():
                return self._store.transition(
                    job_id,
                    CorrectionJobState.CANCELLED,
                    expected_etag=job.etag,
                    reason_code="cancellation_acknowledged",
                )
            if job.deadline_expired:
                if automatic_exits:
                    # R-205: an earlier route's deliverable candidate is returned unverified.
                    return self._automatic_exit(
                        job_id, "G37", "job_deadline_exceeded", expected_etag=job.etag
                    )
                return self._store.transition(
                    job_id,
                    CorrectionJobState.TIMED_OUT,
                    expected_etag=job.etag,
                    reason_code="job_deadline_exceeded",
                )
            route = routes[ordinal]
            refusal = route_ineligibility(
                strategy=route.preservation_strategy,
                supports_pixel_exact=route.supports_pixel_exact,
                preservation_mode=job.effective_preservation_mode or stored_mode,
                global_edit=global_edit,
                editor_placed=editor_placed,
                mask_free=route.mask_free,
                editor_placed_only=route.editor_placed_only,
                global_removal=global_removal,
            )
            if refusal is not None:
                # Zero editor calls and no authorization: the route cannot serve this
                # job, so the chain moves on exactly as for a confirmed pre-call skip.
                ineligibility: dict[str, object] = {
                    "refusal": refusal,
                    "preservation_mode": job.effective_preservation_mode or stored_mode,
                    "global_edit": global_edit,
                    "preservation_strategy": route.preservation_strategy.value,
                    "supports_pixel_exact": route.supports_pixel_exact,
                }
                if global_removal:
                    # Decision 943: only a whole-image removal job records this fact.
                    ineligibility |= {"global_removal": True, "mask_free": route.mask_free}
                if editor_placed:
                    # Recorded only for an editor-placed job: other skip summaries keep
                    # their stored shape.
                    ineligibility |= {"editor_placed": True, "mask_free": route.mask_free}
                elif route.editor_placed_only and not global_removal:
                    # Decision 300: name the per-job refusal of the capacity-one route.
                    ineligibility |= {"editor_placed": False, "editor_placed_only": True}
                job = self._skip_ineligible_route(
                    job,
                    routes,
                    ordinal,
                    automatic_exits=automatic_exits,
                    ineligibility=ineligibility,
                    editor_placed=editor_placed,
                )
                if job.state is not CorrectionJobState.CANDIDATE_QUEUED:
                    return job
                continue
            authorization = self._store.authorization_for_job_route(
                job_id,
                route.service_id,
            )
            if unplanned is not None and (
                # The admitted route only: never the next one, never beside an authorization.
                authorization is not None or not _is_unplanned_route(route, unplanned)
            ):
                return self._refuse_unplanned(job, automatic_exits)
            if unplanned is None and (
                authorization is None
                or authorization.capability_id != route.capability_id
                or (
                    authorization.expires_at is not None
                    and datetime.now(UTC) >= authorization.expires_at
                )
            ):
                if automatic_exits and ordinal >= 1 and self._replans_placement(job_id):
                    # Decision 287a: the next route needs its own selection, so the job
                    # rests for the automatic re-plan (``authorize_automatically``).
                    return self._store.transition(
                        job_id,
                        CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
                        expected_etag=job.etag,
                        reason_code=PLACEMENT_REPLAN_REQUIRED,
                        candidate_index=ordinal,
                    )
                if automatic_exits:
                    return self._automatic_exit(
                        job_id,
                        "G09",
                        "candidate_route_authorization_required",
                        expected_etag=job.etag,
                    )
                return self._store.transition(
                    job_id,
                    CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
                    expected_etag=job.etag,
                    reason_code="candidate_route_authorization_required",
                    candidate_index=ordinal,
                )
            if dispatch_job and not route.single_dispatch:
                # Decision 1048 (Q5): no route that cannot cap its attempt at one editor call
                # ever receives a planning dispatch, and none after it is tried instead.
                if automatic_exits:
                    return self._automatic_exit(
                        job_id,
                        PLANNING_DISPATCH_GATE,
                        REFUSED_SINGLE_DISPATCH_UNSUPPORTED,
                        expected_etag=job.etag,
                    )
                return self._store.transition(
                    job_id,
                    CorrectionJobState.NEEDS_REVIEW,
                    expected_etag=job.etag,
                    reason_code=REFUSED_SINGLE_DISPATCH_UNSUPPORTED,
                )
            running = self._store.transition(
                job_id,
                CorrectionJobState.CANDIDATE_RUNNING,
                expected_etag=job.etag,
                reason_code=self._placement_route_note(job_id),
                candidate_index=ordinal,
            )
            try:
                # A route's own probe asks for a registry authorization, which a path B job never
                # has; its admission fixed the route and capability, re-checked above.
                supported = unplanned is not None or route.supports(job_id)
                if type(supported) is not bool:
                    raise TypeError("candidate capability predicate returned a non-boolean value")
            except Exception:
                if automatic_exits:
                    return self._automatic_exit(
                        job_id, "G11", "candidate_support_probe_failed", expected_etag=running.etag
                    )
                return self._store.transition(
                    job_id,
                    CorrectionJobState.NEEDS_REVIEW,
                    expected_etag=running.etag,
                    reason_code="candidate_support_probe_failed",
                )
            if not supported:
                self._persist_unsupported_skip(job_id, route, ordinal)
                current = self._store.get_job(job_id)
                if current is None:
                    raise CandidateCoordinatorError("candidate job disappeared")
                next_index = ordinal + 1
                if next_index >= len(routes):
                    refused = self._off_refused_exit(current, ordinal, automatic_exits)
                    if refused is not None:
                        return refused
                    if automatic_exits:
                        return self._automatic_exit(
                            job_id, "G12", "candidate_routes_exhausted", expected_etag=current.etag
                        )
                    return self._store.transition(
                        job_id,
                        CorrectionJobState.NEEDS_REVIEW,
                        expected_etag=current.etag,
                        reason_code="candidate_routes_exhausted",
                        candidate_index=(ordinal if self._is_placement_job(job_id) else next_index),
                    )
                job = self._store.transition(
                    job_id,
                    CorrectionJobState.CANDIDATE_QUEUED,
                    expected_etag=current.etag,
                    reason_code=CANDIDATE_ROUTE_UNSUPPORTED,
                    candidate_index=next_index,
                )
                continue
            remaining_job_seconds = (running.deadline_at - datetime.now(UTC)).total_seconds()
            timeout_seconds = min(
                self._settings.candidate_timeout_seconds,
                max(0.0, remaining_job_seconds),
            )
            if timeout_seconds <= self._settings.shutdown_timeout_seconds:
                if automatic_exits:
                    return self._automatic_exit(
                        job_id,
                        "G37",
                        "candidate_deadline_unavailable",
                        expected_etag=running.etag,
                    )
                return self._store.transition(
                    job_id,
                    CorrectionJobState.TIMED_OUT,
                    expected_etag=running.etag,
                    reason_code="candidate_deadline_unavailable",
                )
            work_deadline = time.monotonic() + (
                timeout_seconds - self._settings.shutdown_timeout_seconds
            )
            support_deadline = min(
                work_deadline,
                time.monotonic() + self._settings.support_timeout_seconds,
            )
            deadline_reached = threading.Event()

            def cancellation_requested(
                deadline_event: threading.Event = deadline_reached,
            ) -> bool:
                return (
                    cancel_event.is_set()
                    or deadline_event.is_set()
                    or self._cancelled_in_store(job_id)
                )

            def dispatch_cancellation_requested(
                deadline_event: threading.Event = deadline_reached,
            ) -> bool:
                # Final transport admission cannot read the durable job store.
                return cancel_event.is_set() or deadline_event.is_set()

            if unplanned is not None:
                authorization_id = unplanned.descriptor.plan_id
            elif authorization is not None:
                authorization_id = authorization.authorization_id
            else:  # pragma: no cover - the authorization check above already returned
                raise CandidateCoordinatorError("candidate route has no authorization")
            context = CandidateExecutionContext(
                job_id=job_id,
                ordinal=ordinal,
                service_id=route.service_id,
                capability_id=route.capability_id,
                authorization_id=authorization_id,
                support_deadline_monotonic=support_deadline,
                deadline_monotonic=work_deadline,
                max_logical_calls=self._settings.max_editor_logical_calls,
                max_safe_transport_attempts=self._settings.max_safe_transport_attempts,
                retry_ambiguous_outcomes=self._settings.retry_ambiguous_outcomes,
                gpu_ids=self._settings.gpu_ids,
                max_gpu_workers=self._settings.max_gpu_workers,
                cancel_requested=cancellation_requested,
                dispatch_cancel_requested=dispatch_cancellation_requested,
                single_editor_dispatch=dispatch_job,
                unplanned_dispatch=unplanned is not None,
            )
            result: CorrectionPipelineResult | None = None
            execution_error = False
            authority_refused = False
            route_refusal: str | None = None
            cleanup_ok = True
            domain_gate = self._domain_gates.setdefault(
                route.resource_domain,
                _ResourceDomainGate(),
            )
            acquired_domain = False
            try:
                await asyncio.wait_for(
                    domain_gate.acquire(route.service_id),
                    timeout=max(0.0, work_deadline - time.monotonic()),
                )
                acquired_domain = True
                try:
                    self._active_routes[job_id] = route
                    execution = asyncio.create_task(
                        run_non_abandonable_thread(route.execute, context)
                    )

                    async def cancel_at_deadline(
                        deadline: float = work_deadline,
                        deadline_event: threading.Event = deadline_reached,
                        cleanup: Callable[[str], None] = route.cancel_and_cleanup,
                        owned_job_id: str = job_id,
                    ) -> None:
                        await asyncio.sleep(max(0.0, deadline - time.monotonic()))
                        deadline_event.set()
                        await run_non_abandonable_thread(
                            cleanup,
                            owned_job_id,
                        )

                    watchdog = asyncio.create_task(cancel_at_deadline())
                    try:
                        result = await execution
                        if deadline_reached.is_set():
                            execution_error = True
                    finally:
                        watchdog.cancel()
                        await asyncio.gather(watchdog, return_exceptions=True)
                finally:
                    self._active_routes.pop(job_id, None)
                    await domain_gate.release(route.service_id)
                    acquired_domain = False
            except TimeoutError:
                deadline_reached.set()
                execution_error = True
            except asyncio.CancelledError:
                cancel_event.set()
                raise
            except AutoReferenceRevokedError:
                execution_error = True
                authority_refused = True
            except CandidateRouteRefusalError as error:
                execution_error = True
                # Only an allowlisted name is recorded; anything else stays ambiguous.
                if getattr(error, "code", None) in ROUTE_ELIGIBILITY_REFUSALS or (
                    # Path B: the route re-verified the record before any send and refused it.
                    unplanned is not None and getattr(error, "code", None) == REFUSED_RECORD_INVALID
                ):
                    route_refusal = error.code
            except EditReferencePlanMismatchError:
                execution_error = True
                route_refusal = EDIT_REFERENCE_PLAN_MISMATCH
            except Exception:
                execution_error = True
            finally:
                if acquired_domain:
                    await domain_gate.release(route.service_id)
                cleanup_ok = await self._cleanup_route(route, job_id)

            current = self._store.get_job(job_id)
            if current is None:
                raise CandidateCoordinatorError("candidate job disappeared")
            if (
                current.state.is_terminal
                and current.reason_code == "auto_reference_authority_revoked"
            ):
                return current
            if current.cancel_requested or cancel_event.is_set():
                return self._store.transition(
                    job_id,
                    CorrectionJobState.CANCELLED,
                    expected_etag=current.etag,
                    reason_code="cancellation_acknowledged",
                )
            if deadline_reached.is_set():
                if automatic_exits:
                    return self._automatic_exit(
                        job_id, "G37", "candidate_deadline_exceeded", expected_etag=current.etag
                    )
                return self._store.transition(
                    job_id,
                    CorrectionJobState.TIMED_OUT,
                    expected_etag=current.etag,
                    reason_code="candidate_deadline_exceeded",
                )
            if not cleanup_ok:
                if automatic_exits:
                    return self._automatic_exit(
                        job_id, "G13", "candidate_cleanup_failed", expected_etag=current.etag
                    )
                return self._store.transition(
                    job_id,
                    CorrectionJobState.NEEDS_REVIEW,
                    expected_etag=current.etag,
                    reason_code="candidate_cleanup_failed",
                )
            if execution_error or not isinstance(result, CorrectionPipelineResult):
                if authority_refused or self._store.auto_reference_purge_state(job_id) != "none":
                    return self._store.transition(
                        job_id,
                        CorrectionJobState.FAILED,
                        expected_etag=current.etag,
                        reason_code="auto_reference_authority_revoked",
                    )
                if route_refusal is not None:
                    # The route refused before any provider call, so the outcome is known.
                    if automatic_exits:
                        return self._automatic_exit(
                            job_id, "G34", route_refusal, expected_etag=current.etag
                        )
                    return self._store.transition(
                        job_id,
                        CorrectionJobState.NEEDS_REVIEW,
                        expected_etag=current.etag,
                        reason_code=route_refusal,
                    )
                if automatic_exits:
                    # Never retried: the provider may have been reached (PM rule 6).
                    return self._automatic_exit(
                        job_id, "G14", "candidate_outcome_ambiguous", expected_etag=current.etag
                    )
                return self._store.transition(
                    job_id,
                    CorrectionJobState.NEEDS_REVIEW,
                    expected_etag=current.etag,
                    reason_code="candidate_outcome_ambiguous",
                )
            if result.job_id != job_id:
                if automatic_exits:
                    # R-260: this attempt's result is untrusted, but an earlier route's
                    # retained candidate is still returned unverified (else FAILED).
                    return self._automatic_exit(
                        job_id,
                        "G14",
                        "candidate_job_identity_mismatch",
                        expected_etag=current.etag,
                    )
                return self._store.transition(
                    job_id,
                    CorrectionJobState.FAILED,
                    expected_etag=current.etag,
                    reason_code="candidate_job_identity_mismatch",
                )
            # The durable admission choice owns result provenance, never the callback. The
            # frozen registries are automatic-mode ranking input only; other modes drop them
            # (N7), as the stored summary already does.
            result = result.model_copy(
                update={
                    "effective_preservation_mode": current.effective_preservation_mode,
                    "preservation_mode_source": current.preservation_mode_source,
                    "candidate_review_mode": current.candidate_review_mode,
                    **(
                        {}
                        if current.candidate_review_mode == "automatic"
                        else {"frozen_registries": None}
                    ),
                }
            )
            best_effort_refusal: tuple[str, ...] = ()
            if (
                automatic_exits
                and self._settings.best_effort_edit
                and result.status in {PipelineStatus.NEEDS_REVIEW, PipelineStatus.UNSUPPORTED}
                and result.terminal_stage is PipelineStage.SUPPORT
                and result.editor_result is None
                and not self._store.candidates_for_job(job_id)
            ):
                # E7 support failed. E8 may serve the source; other cases keep the
                # original support disposition with the bounded fallback refusal.
                support_trigger = effort.support_trigger(result.reason_codes)
                if support_trigger is not None:
                    choice = self.best_effort_decision(job_id)
                    if choice.action == "source":
                        return self._settle_best_effort(current, support_trigger, choice)
                    best_effort_refusal = (choice.reason,)
            if (
                result.status is PipelineStatus.NEEDS_REVIEW
                and result.terminal_stage is PipelineStage.SUPPORT
                and len(result.reason_codes) == 1
                and result.reason_codes[0] in SOURCE_DELIVERY_REASONS
                and result.editor_result is None
                and not self._store.candidates_for_job(job_id)
            ):
                # Decision 384: the plan lies wholly outside the user's mask (or B4a cannot
                # narrow it safely). No editor ran, so the unedited source is the answer until
                # B4b re-plans inside the mask.
                return self._store.transition(
                    job_id,
                    CorrectionJobState.COMPLETED_UNVERIFIED,
                    expected_etag=current.etag,
                    reason_code=result.reason_codes[0],
                    source_deliverable_reasons=(result.reason_codes[0],),
                )
            composite_automation = (
                review_mode is CandidateReviewMode.AUTOMATIC
                and result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
                and (
                    route.preservation_strategy is PreservationStrategyName.DETERMINISTIC_COMPOSITE
                    or result.preservation_strategy
                    is PreservationStrategyName.DETERMINISTIC_COMPOSITE
                    or result.composite is not None
                )
            )
            try:
                self._persist_candidate(route, ordinal, result)
            except AutoReferenceRevokedError:
                return self._store.transition(
                    job_id,
                    CorrectionJobState.FAILED,
                    expected_etag=current.etag,
                    reason_code="auto_reference_authority_revoked",
                )
            except (CorrectionJobStoreError, ValueError, TypeError, OSError):
                if not composite_automation:
                    raise
                if automatic_exits:
                    # No candidate record could be written, so the store has no raw candidate
                    # to serve and this stays the refusal; the ordinal is named all the same
                    # so a retained raw candidate would be delivered, never silently dropped.
                    return self._automatic_exit(
                        job_id,
                        "G15",
                        COMPOSITE_EVIDENCE_UNBOUND,
                        expected_etag=current.etag,
                        raw_ordinal=ordinal,
                    )
                return self._store.transition(
                    job_id,
                    CorrectionJobState.NEEDS_REVIEW,
                    expected_etag=current.etag,
                    reason_code=COMPOSITE_EVIDENCE_UNBOUND,
                )
            current = self._store.get_job(job_id)
            if current is None:
                raise CandidateCoordinatorError("candidate job disappeared")
            if unplanned is not None:
                return self._unplanned_exit(current, ordinal, result, unplanned)
            # Decision 1048: a planning dispatch candidate goes through every check below like
            # any candidate (a stricter exit such as G19, G21 or G34 keeps its own outcome); it
            # is never passed (``_never_passes``), and where an ordinary job would ask for review
            # or try another route it ends at G40 instead (``_dispatch_exit``).
            # Relation and decision-148 count pauses precede every completion path,
            # including automatic unverified completion, in both modes.
            count_attested = False
            route_readings: CountRouteReadings | None = None
            count_unqualified = False
            placement_judgement: PlacementJudgement | None = None
            if _is_reviewable(result):
                if automatic_exits and result.relation_envelopes:
                    # No relation attestation is minted: the candidate is delivered as
                    # unverified, never passed (PM rule 1(b), R-163).
                    return self._automatic_exit(
                        job_id,
                        "G16",
                        RELATION_CANDIDATE_REVIEW_REQUIRED,
                        expected_etag=current.etag,
                    )
                # Automatic only: an editor-placed count lives in the result gate; a
                # manual reviewer still counts by hand. Under qualified_route (flaw 2,
                # decision 320(4)) a passing editor-placed result needs the route like any
                # ADD; one that cannot pass keeps its own unverified exit (G38).
                editor_placed = automatic_exits and self._is_editor_placed(job_id, result)
                count_unqualified = (
                    editor_placed and self._settings.editor_placed_count == "verifier_status"
                )
                gate_counted = count_unqualified or (
                    editor_placed and result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
                )
                # Decision 295 F4: a qualified count route attests the count itself;
                # the editor-placed policy above keeps its own count (no double count). A
                # reading route (R-256) reads first; its refusal reason joins G17.
                # Decision 502: an automatic placement attests only after the independent
                # post-edit verification. It is judged first, so a refused placement spends
                # no paid count reading.
                if automatic_exits and not gate_counted and self._holds_automatic_placement(job_id):
                    placement_judgement = self._placement_verification(
                        route, job_id, result, current
                    )
                if (
                    automatic_exits
                    and not gate_counted
                    and self._requires_final_count(job_id, route.service_id)
                    and (placement_judgement is None or placement_judgement.verified)
                ):
                    route_readings = await self._read_count_route(
                        route,
                        job_id,
                        result,
                        deadline_monotonic=work_deadline,
                        is_active=lambda: not cancellation_requested(),
                        dispatch_is_active=lambda: not dispatch_cancellation_requested(),
                    )
                    if self._settings.count_route != "openai" or not cancellation_requested():
                        count_attested = self._count_attested(route, job_id, result, route_readings)
                gate_counted = gate_counted or count_attested
                if (
                    automatic_exits
                    and self._requires_final_count(job_id, route.service_id)
                    and not gate_counted
                ):
                    return self._automatic_exit(
                        job_id,
                        "G17",
                        PLACEMENT_FINAL_COUNT_REQUIRED,
                        expected_etag=current.etag,
                        extra_reasons=(
                            *self._count_route_reasons(),
                            *(() if placement_judgement is None else placement_judgement.reasons),
                            *(
                                ()
                                if route_readings is None or route_readings.refusal is None
                                else (route_readings.refusal,)
                            ),
                        ),
                    )
                if result.relation_envelopes:
                    return self._store.transition(
                        job_id,
                        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
                        expected_etag=current.etag,
                        reason_code=RELATION_CANDIDATE_REVIEW_REQUIRED,
                    )
                if not gate_counted and self._requires_final_count(job_id, route.service_id):
                    return self._store.transition(
                        job_id,
                        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
                        expected_etag=current.etag,
                        reason_code=PLACEMENT_FINAL_COUNT_REQUIRED,
                    )
            if result.status is PipelineStatus.NEEDS_REVIEW and self._requires_global_structure(
                job_id, route.service_id
            ):
                if automatic_exits:
                    first_code = next(
                        (
                            code
                            for code in result.reason_codes
                            if code != "all_automated_checks_passed"
                        ),
                        result.reason_codes[0],
                    )
                    technical_passed = (
                        result.technical_report is not None
                        and result.technical_report.outcome is TechnicalOutcome.PASSED
                    )
                    if not technical_passed or (
                        route.production_eligible
                        and not route.evaluation_only
                        and self._has_automatic_global_evidence(
                            route, ordinal, result, allow_unverified=True
                        )
                    ):
                        return self._automatic_exit(
                            job_id, "G18", first_code, expected_etag=current.etag
                        )
                    return self._automatic_exit(
                        job_id,
                        "G19",
                        "global_structure_authorization_unbound",
                        exclude=frozenset({ordinal}),
                        expected_etag=current.etag,
                    )
                if review_mode is CandidateReviewMode.AUTOMATIC and (
                    result.technical_report is not None
                    and result.technical_report.outcome is TechnicalOutcome.PASSED
                ):
                    if (
                        route.production_eligible
                        and not route.evaluation_only
                        and self._has_automatic_global_evidence(
                            route, ordinal, result, allow_unverified=True
                        )
                    ):
                        return self._store.transition(
                            job_id,
                            CorrectionJobState.COMPLETED_UNVERIFIED,
                            expected_etag=current.etag,
                            reason_code=next(
                                (
                                    code
                                    for code in result.reason_codes
                                    if code != "all_automated_checks_passed"
                                ),
                                result.reason_codes[0],
                            ),
                        )
                    return self._store.transition(
                        job_id,
                        CorrectionJobState.NEEDS_REVIEW,
                        expected_etag=current.etag,
                        reason_code="global_structure_authorization_unbound",
                    )
                return self._store.transition(
                    job_id,
                    CorrectionJobState.NEEDS_REVIEW,
                    expected_etag=current.etag,
                    reason_code=next(
                        (
                            code
                            for code in result.reason_codes
                            if code != "all_automated_checks_passed"
                        ),
                        result.reason_codes[0],
                    ),
                )
            if (
                review_mode is CandidateReviewMode.AUTOMATIC
                and result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
                and self._requires_global_structure(job_id, route.service_id)
                and not self._requires_final_count(job_id, route.service_id)
                and not self._has_automatic_global_evidence(route, ordinal, result)
            ):
                if automatic_exits:
                    return self._automatic_exit(
                        job_id,
                        "G19",
                        "global_structure_evidence_unbound",
                        exclude=frozenset({ordinal}),
                        expected_etag=current.etag,
                    )
                return self._store.transition(
                    job_id,
                    CorrectionJobState.NEEDS_REVIEW,
                    expected_etag=current.etag,
                    reason_code="global_structure_evidence_unbound",
                )
            if (
                automatic_exits
                and result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
                and self._requires_global_structure(job_id, route.service_id)
                and not self._requires_final_count(job_id, route.service_id)
                and self._settings.automatic_global_pass != "structure_verified"
            ):
                # PM rule 5: no calibrated structural metric set is qualified, so a global
                # edit is delivered as unverified unless the deployment declares otherwise.
                return self._automatic_exit(
                    job_id, "G20", GLOBAL_STRUCTURE_CHECK_UNQUALIFIED, expected_etag=current.etag
                )
            if composite_automation and not (
                self._has_automatic_composite_evidence(route, ordinal, result)
                or self._has_automatic_global_evidence(route, ordinal, result)
            ):
                if automatic_exits:
                    # The raw editor candidate is delivered as unverified, never the composite.
                    return self._automatic_exit(
                        job_id,
                        "G21",
                        COMPOSITE_EVIDENCE_UNBOUND,
                        expected_etag=current.etag,
                        raw_ordinal=ordinal,
                    )
                records = [
                    item
                    for item in self._store.candidates_for_job(job_id)
                    if item.ordinal == ordinal
                ]
                # A persistence failure cannot advertise a candidate that nobody can review.
                reviewable = len(records) == 1 and records[0].reviewable
                return self._store.transition(
                    job_id,
                    (
                        CorrectionJobState.AWAITING_CANDIDATE_REVIEW
                        if reviewable
                        else CorrectionJobState.NEEDS_REVIEW
                    ),
                    expected_etag=current.etag,
                    reason_code=COMPOSITE_EVIDENCE_UNBOUND,
                    # The review view shows the raw candidate: its composite is unproven.
                    uncertified_composite=reviewable,
                )
            rejected_after_review_checks = False
            if _is_reviewable(result):
                if (
                    automatic_exits
                    and route.soft_mask
                    and route.production_eligible
                    and not route.evaluation_only
                    and self._has_user_mask(job_id)
                ):
                    # Decision 384: a soft-guide route only hints at the user's mask, so its
                    # result cannot attest the mask was kept; delivered unverified, never passed.
                    return self._automatic_exit(
                        job_id, "G22", USER_MASK_SOFT_GUIDE, expected_etag=current.etag
                    )
                if (
                    automatic_exits
                    and result.dropped_edit_ids
                    and result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
                ):
                    # B4a (decisions 375-378, 384): a reviewed edit lies outside the mask and
                    # was dropped, so no automatic check can pass the whole request; the kept
                    # edits are delivered unverified, naming the drop. The dropped requirement
                    # stays in the verification list (it normally reads violated first).
                    return self._automatic_exit(
                        job_id, "G22", OUT_OF_REGION_DROPPED, expected_etag=current.etag
                    )
                if (
                    automatic_exits
                    and result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
                    and (stored := read_clarification(self._store, job_id)) is not None
                    and stored["interpretation"] == CLARIFICATION_USABLE
                ):
                    # R-260: the planner chose a best reading of an unclear prompt, so even a
                    # clean result confirms only that reading; it is delivered unverified,
                    # next to the advisory question, never passed.
                    return self._automatic_exit(
                        job_id,
                        "G22",
                        REASON_INTERPRETATION_UNCONFIRMED,
                        expected_etag=current.etag,
                    )
                if (
                    review_mode is CandidateReviewMode.AUTOMATIC
                    and result.status is PipelineStatus.PASSED_AUTOMATED_CHECKS
                    and route.production_eligible
                    and not route.evaluation_only
                    # An unfrozen job (no automatic exits) must not accept what a frozen one
                    # delivers as unverified; it follows the review path below instead.
                    and not self._never_passes(route, job_id, result)
                    # Decision 502, defence in depth: G17 above already ended an unverified
                    # automatic placement, so this only repeats the same condition.
                    and not (
                        automatic_exits
                        and self._holds_automatic_placement(job_id)
                        and (placement_judgement is None or not placement_judgement.verified)
                    )
                    # T-PLACE-NA: the gate only covers an open row's not_applicable verdict; a
                    # pass that holds one needs the placement judge's acceptance, in either mode.
                    and not (
                        _answered_open_not_applicable(result)
                        and (placement_judgement is None or not placement_judgement.verified)
                    )
                ):
                    passed = self._store.transition(
                        job_id,
                        CorrectionJobState.COMPLETED,
                        expected_etag=current.etag,
                        reason_code="candidate_accepted_automatically",
                    )
                    if automatic_exits:
                        record_automatic_pass(
                            self._store,
                            passed,
                            ordinal=ordinal,
                            placement_verification=(
                                None
                                if placement_judgement is None
                                or placement_judgement.evidence is None
                                else placement_judgement.evidence.record()
                            ),
                            count_verification=(
                                self._openai_count_record(route_readings)
                                if count_attested
                                else None
                            ),
                            reason_codes=(
                                "candidate_accepted_automatically",
                                *(
                                    (PLACEMENT_INDEPENDENTLY_VERIFIED,)
                                    if placement_judgement is not None
                                    and placement_judgement.verified
                                    else ()
                                ),
                                *((FINAL_COUNT_VERIFIER_ATTESTED,) if count_attested else ()),
                                *((COUNT_BASIS_VERIFIER_STATUS,) if count_unqualified else ()),
                                *result.reason_codes,
                            ),
                        )
                    return passed
                if (
                    automatic_exits
                    and route.production_eligible
                    and not route.evaluation_only
                    and editor_placed_settled(result)
                ):
                    # Decision 291a: clean except for the exterior no mask can prove; the
                    # job ends delivered as unverified, never passed.
                    return self._automatic_exit(
                        job_id, "G38", EDITOR_PLACED_UNVERIFIED_REASON, expected_etag=current.etag
                    )
                if dispatch_job:
                    return self._dispatch_exit(job_id, current, result, automatic_exits)
                if automatic_exits:
                    if (
                        result.status is PipelineStatus.NOT_COMPLETED
                        and route.production_eligible
                        and not route.evaluation_only
                    ):
                        # The mode's equivalent of a reviewer reject: try the next route
                        # while one remains; the retained candidate is ranked at the end.
                        rejected_after_review_checks = True
                    else:
                        return self._automatic_exit(
                            job_id,
                            "G22",
                            (
                                "candidate_review_required"
                                if route.production_eligible and not route.evaluation_only
                                else "evaluation_candidate_not_production_eligible"
                            ),
                            expected_etag=current.etag,
                        )
                else:
                    return self._store.transition(
                        job_id,
                        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
                        expected_etag=current.etag,
                        reason_code="candidate_review_required",
                    )
            if not rejected_after_review_checks and not _may_advance(result, route):
                if automatic_exits and result.status is not PipelineStatus.CANCELLED:
                    if _is_composite_failed_raw(result, route):
                        # The composite could not be built or verified, but the raw editor
                        # candidate is a sound image of the request source: it is delivered
                        # as unverified (composite_not_certified), never the composite.
                        return self._automatic_exit(
                            job_id,
                            "G21",
                            COMPOSITE_EVIDENCE_UNBOUND,
                            expected_etag=current.etag,
                            extra_reasons=result.reason_codes,
                            raw_ordinal=ordinal,
                        )
                    if _is_empty_mask_no_op(result):
                        return self._automatic_exit(
                            job_id,
                            "G24",
                            COMPOSITE_EMPTY_MASK_JOB_REASON,
                            expected_etag=current.etag,
                        )
                    if result.status is PipelineStatus.UNSUPPORTED and result.reason_codes:
                        # A permission, capability or rights refusal stays a refusal.
                        return self._automatic_exit(
                            job_id,
                            "G34",
                            result.reason_codes[0],
                            expected_etag=current.etag,
                            extra_reasons=(*result.reason_codes, *best_effort_refusal),
                        )
                    # A reference or other support refusal never rests the job: it ends
                    # terminal here, with the stage's precise reasons in the disposition.
                    return self._automatic_exit(
                        job_id,
                        "G23",
                        "candidate_outcome_not_retry_safe",
                        expected_etag=current.etag,
                        extra_reasons=(*result.reason_codes, *best_effort_refusal),
                    )
                state = (
                    CorrectionJobState.CANCELLED
                    if result.status is PipelineStatus.CANCELLED
                    else CorrectionJobState.NEEDS_REVIEW
                )
                # An empty reviewed support mask is a verified no-op, not an unsafe
                # outcome; it still pauses for review (PM decision pending user review).
                reason_code = (
                    COMPOSITE_EMPTY_MASK_JOB_REASON
                    if _is_empty_mask_no_op(result)
                    else "candidate_outcome_not_retry_safe"
                )
                return self._store.transition(
                    job_id,
                    state,
                    expected_etag=current.etag,
                    reason_code=reason_code,
                )
            if dispatch_job:
                # One dispatch: no later route is tried after this attempt.
                return self._dispatch_exit(job_id, current, result, automatic_exits)
            next_index = ordinal + 1
            if next_index >= len(routes):
                refused = self._off_refused_exit(current, ordinal, automatic_exits)
                if refused is not None:
                    return refused
                unsupported = _is_eligibility_refusal(result) and self._only_unsupported_records(
                    job_id
                )
                # A chain no route could serve ends unsupported in either review mode (an
                # automatic job through its hard-refusal gate); only an exhausted chain of
                # real attempts takes the unverified exit.
                if automatic_exits:
                    return self._automatic_exit(
                        job_id,
                        "G34" if unsupported else "G25",
                        _automatic_unsupported_reason(editor_placed=editor_placed)
                        if unsupported
                        else "candidate_routes_exhausted",
                        expected_etag=current.etag,
                    )
                return self._store.transition(
                    job_id,
                    (CorrectionJobState.FAILED if unsupported else CorrectionJobState.NEEDS_REVIEW),
                    expected_etag=current.etag,
                    reason_code=(
                        CANDIDATE_ROUTE_UNSUPPORTED if unsupported else "candidate_routes_exhausted"
                    ),
                    candidate_index=(ordinal if self._is_placement_job(job_id) else next_index),
                )
            job = self._store.transition(
                job_id,
                CorrectionJobState.CANDIDATE_QUEUED,
                expected_etag=current.etag,
                reason_code="candidate_rejected_by_gate",
                candidate_index=next_index,
            )
        return job

    def review_candidate(
        self,
        job_id: str,
        *,
        decision: CandidateReviewDecision,
        expected_etag: str,
        relation_attestation: RelationCandidateAttestation | None = None,
    ) -> DurableCorrectionJob:
        """Accept or reject only the current reviewable immutable candidate.

        Accepting a candidate whose stored summary carries a relation envelope needs
        ``relation_attestation`` whose current content revalidates with every field
        strictly ``True``; any other use of an attestation is refused. Every refusal
        happens before the store changes.
        """

        if not isinstance(decision, CandidateReviewDecision):
            raise TypeError("candidate review decision is invalid")
        if relation_attestation is not None:
            if decision is not CandidateReviewDecision.ACCEPT:
                raise CandidateCoordinatorError(RELATION_ATTESTATION_UNEXPECTED)
            relation_attestation = _revalidated_attestation(relation_attestation)
        job = self._store.get_job(job_id)
        if job is None or job.etag != expected_etag:
            raise CorrectionJobConflictError("candidate review ETag is stale")
        if job.state is not CorrectionJobState.AWAITING_CANDIDATE_REVIEW:
            raise CandidateCoordinatorError("candidate job is not awaiting review")
        attempts = self._store.candidates_for_job(job_id)
        matching = [item for item in attempts if item.ordinal == job.candidate_index]
        if len(matching) != 1 or not matching[0].reviewable:
            raise CandidateCoordinatorError("current candidate is not human-reviewable")
        candidate = matching[0]
        if decision is CandidateReviewDecision.ACCEPT:
            try:
                report = self._store.read_artifact(candidate.result_artifact_id)
                if hashlib.sha256(report).hexdigest() != candidate.result_sha256:
                    raise ValueError("candidate report hash mismatch")
                summary = loads_bounded(report, max_depth=MAX_STORED_JSON_DEPTH)
                if not isinstance(summary, dict) or summary.get("job_id") != job_id:
                    raise ValueError("candidate report identity mismatch")
                stored_strategy = summary.get("preservation_strategy")
                # Pre-strategy native reports have no composite provenance.
                if "preservation_strategy" not in summary and summary.get("composite") is None:
                    stored_strategy = PreservationStrategyName.NATIVE_ONLY.value
                if not isinstance(stored_strategy, str):
                    raise ValueError("candidate report preservation strategy is missing or invalid")
                strategy = PreservationStrategyName(stored_strategy)
            except (CorrectionJobStoreError, ValueError, TypeError, OSError):
                raise CandidateCoordinatorError(COMPOSITE_EVIDENCE_UNBOUND) from None
            # The hash-bound summary, not the caller, says whether the candidate used a
            # relation envelope; a present key of any shape needs the attestations.
            if "relation_envelopes" in summary:
                if relation_attestation is None:
                    raise CandidateCoordinatorError(RELATION_ATTESTATION_REQUIRED)
            elif relation_attestation is not None:
                raise CandidateCoordinatorError(RELATION_ATTESTATION_UNEXPECTED)
            # Persisted evidence determines integrity obligations even after a route change.
            whole_picture = (
                summary.get("composite") is None
                and summary.get("keep_unchanged") is not None
                and job.reason_code != COMPOSITE_EVIDENCE_UNBOUND
            )
            if (
                strategy is PreservationStrategyName.DETERMINISTIC_COMPOSITE
                or summary.get("composite") is not None
                or job.reason_code == COMPOSITE_EVIDENCE_UNBOUND
            ) and not (
                self._candidate_integrity(candidate)
                if whole_picture
                else self._has_durable_composite_integrity(candidate)
            ):
                # A reviewer can resolve quality, but cannot waive durable artifact integrity.
                raise CandidateCoordinatorError(COMPOSITE_EVIDENCE_UNBOUND)
            routes = self._eligible_routes(job_id)
            if (
                job.candidate_index >= len(routes)
                or routes[job.candidate_index].service_id != candidate.service_id
                or routes[job.candidate_index].preservation_strategy is not strategy
            ):
                raise CandidateCoordinatorError(CANDIDATE_REVIEW_ROUTE_MISMATCH)
            if self._requires_final_count(job_id, candidate.service_id):
                from image_correction.reviewed_placement import require_placement_final_count

                try:
                    require_placement_final_count(self._store, candidate)
                except (CorrectionJobStoreError, ValueError, TypeError, OSError):
                    # A reviewer accepts quality, but cannot waive the final count.
                    raise CandidateCoordinatorError(PLACEMENT_FINAL_COUNT_REQUIRED) from None
            if candidate.production_eligible and not candidate.evaluation_only:
                return self._store.transition(
                    job_id,
                    CorrectionJobState.COMPLETED,
                    expected_etag=job.etag,
                    reason_code="candidate_accepted_by_review",
                )
            return self._store.transition(
                job_id,
                CorrectionJobState.NEEDS_REVIEW,
                expected_etag=job.etag,
                reason_code="evaluation_candidate_not_production_eligible",
            )
        if self._store.placement_for_child(job_id) is not None:
            return self._store.transition(
                job_id,
                CorrectionJobState.NEEDS_REVIEW,
                expected_etag=job.etag,
                reason_code="placement_candidate_rejected",
            )
        return self._store.transition(
            job_id,
            CorrectionJobState.CANDIDATE_QUEUED,
            expected_etag=job.etag,
            reason_code="candidate_rejected_by_review",
            candidate_index=job.candidate_index + 1,
        )

    def require_current_route_authorization(
        self,
        job_id: str,
        *,
        candidate_index: int,
        service_id: str,
        capability_id: str,
        authorization_id: str,
    ) -> None:
        """Reject an authorization that does not bind the exact current route."""

        routes = self._eligible_routes(job_id)
        if candidate_index >= len(routes):
            raise CandidateCoordinatorError("candidate route cursor is exhausted")
        # The authorized route is the first one that can serve the job: the operator
        # and this check share one eligibility function and cannot disagree.
        first = self.first_eligible_route_index(job_id, start=candidate_index)
        if first is None:
            raise CandidateCoordinatorError("no candidate route can serve the job")
        route = routes[first]
        if (route.service_id, route.capability_id) != (service_id, capability_id):
            raise CandidateCoordinatorError(
                "authorization does not match the current candidate route"
            )
        record = self._store.authorization_for_job_route(job_id, service_id)
        if (
            record is None
            or record.authorization_id != authorization_id
            or record.capability_id != capability_id
            or (record.expires_at is not None and datetime.now(UTC) >= record.expires_at)
        ):
            raise CandidateCoordinatorError("current candidate route authorization is stale")

    def request_cancel(self, job_id: str, *, expected_etag: str) -> DurableCorrectionJob:
        """Signal an active route and persist the cancellation request."""

        job = self._store.request_cancel(job_id, expected_etag=expected_etag)
        self._cancel_events.setdefault(job_id, threading.Event()).set()
        if job.state not in {
            CorrectionJobState.PLANNING,
            CorrectionJobState.CANDIDATE_RUNNING,
        }:
            job = self._store.transition(
                job_id,
                CorrectionJobState.CANCELLED,
                expected_etag=job.etag,
                reason_code="cancellation_acknowledged",
            )
            self._cancel_events.pop(job_id, None)
        return job

    async def request_cancel_and_interrupt(
        self,
        job_id: str,
        *,
        expected_etag: str,
    ) -> DurableCorrectionJob:
        """Persist cancellation, then interrupt active request-owned work off-loop."""

        job = self.request_cancel(job_id, expected_etag=expected_etag)
        active_route = self._active_routes.get(job_id)
        if active_route is not None:
            await run_non_abandonable_thread(active_route.cancel_and_cleanup, job_id)
        current = self._store.get_job(job_id)
        return job if current is None else current

    async def interrupt(self, job_id: str) -> None:
        """Interrupt only request-owned active route resources off the event loop."""

        active_route = self._active_routes.get(job_id)
        if active_route is not None:
            await run_non_abandonable_thread(active_route.cancel_and_cleanup, job_id)

    def _requires_final_count(self, job_id: str, service_id: str) -> bool:
        """R3 invariant I1: the final count keys on the shared content predicate.

        A placement child always needs it. Any other candidate needs it when its stored
        route authorization introduces content (a declared ADD or an edit touching an
        unobserved entity), uses a footprint the gates forbid, or cannot be read, so
        doubt pauses for a count that only an attested placement child can supply.
        """

        if self._is_placement_job(job_id):
            return True
        from image_correction.reviewed_placement import authorization_requires_final_count

        try:
            record = self._store.authorization_for_job_route(job_id, service_id)
            if record is None:
                return True
            payload = self._store.read_artifact(record.payload_artifact_id)
        except (CorrectionJobStoreError, ValueError, TypeError, OSError):
            return True
        return authorization_requires_final_count(payload)

    def _is_editor_placed(self, job_id: str, result: CorrectionPipelineResult) -> bool:
        """Decisions 291a, 295, 317(1): an editor-placed ADD result, counted in its gate.

        The count is a mandatory visual requirement inside the result gate, which passes
        only under ``visual`` with every requirement satisfied. The caller trusts that
        count only under ``enforcement.editor_placed_add: verifier_status`` (recorded as
        ``count_basis_verifier_status_unqualified``); under ``qualified_route`` (pre-mortem
        flaw 2) a passing result still needs the route's attestation (``_count_attested``).
        A box placement job keeps G17.
        """

        decision = result.final_decision
        technical = result.technical_report
        return (
            decision is not None
            and decision.editor_placed_policy is not None
            and technical is not None
            and technical.editor_placed
            and not self._is_placement_job(job_id)
        )

    def _count_route_reasons(self) -> tuple[str, ...]:
        """Why no route could attest the final count, when the route itself rules it out."""

        if self._settings.count_route == "none":
            return (COUNT_ROUTE_NONE,)
        if self._settings.automatic_count_pass != "count_verified":
            return (COUNT_ROUTE_UNQUALIFIED,)
        return ()

    async def _read_count_route(
        self,
        route: CandidateRoute,
        job_id: str,
        result: CorrectionPipelineResult,
        *,
        deadline_monotonic: float | None = None,
        is_active: Callable[[], bool] | None = None,
        dispatch_is_active: Callable[[], bool] | None = None,
    ) -> CountRouteReadings | None:
        """The reading route's readings of this result, or ``None`` (verifier route, no plan).

        Calls are made only for a result whose stored plan the route could attest
        (``_final_count_plan``); a plan with a row shape the route never measured (a T2
        removal, a row bound to several entities) refuses with
        ``count_route_row_unmeasured`` and makes no call. The source is the job's stored
        source the verifier compared, the candidate the retained one, the cloud permission
        the job's own ``policy.allow_cloud``, the planner ids the verifier's, and the job's
        original-prompt digest the stored request's (never the verifier's call-text hash,
        which no pinned job manifest holds).
        """

        from image_correction.count_route_reading import (
            COUNT_ROUTE_ROW_UNMEASURED,
            CountRouteReadings,
            candidate_payload,
            stored_route_inputs,
        )

        reader = self._count_reader
        plan = None if reader is None else self._final_count_plan(route, job_id, result)
        if reader is None or plan is None:
            return None
        rows = self._count_rows(plan)
        if not rows:
            return CountRouteReadings((), COUNT_ROUTE_ROW_UNMEASURED)
        if reader.route_kind == "openai":
            from image_correction.count_qualification import tag_languages

            qualification = self._settings.count_qualification
            if qualification is None or any(
                tag_languages(row.languages) not in qualification.language_sets
                or not any(kind.kind == row.kind for kind in qualification.kinds)
                for row in rows
            ):
                return CountRouteReadings((), COUNT_ROUTE_ROW_UNMEASURED)
        visual, retained = result.visual_report, result.final_candidate
        if (
            visual is None
            or retained is None
            or retained.descriptor.sha256 != plan.decision_candidate_sha256
        ):
            return CountRouteReadings((), COUNT_ROUTE_ROW_UNMEASURED)
        provenance = visual.provenance
        try:
            source, allow_cloud, original_prompt_sha256 = await asyncio.to_thread(
                stored_route_inputs, self._store, job_id, provenance.source_sha256
            )
            candidate = candidate_payload(retained)
        except (CorrectionJobStoreError, ValueError, TypeError, KeyError, OSError):
            return CountRouteReadings((), COUNT_ROUTE_ROW_UNMEASURED)
        read = reader.read
        if reader.route_kind == "openai":
            read = partial(
                cast("OpenAICountRouteReader", reader).read,
                expected_candidate_sha256=plan.decision_candidate_sha256,
                is_active=is_active,
                dispatch_is_active=dispatch_is_active,
            )
        return await read(
            job_id=job_id,
            service_id=route.service_id,
            rows=rows,
            source=source,
            candidate=candidate,
            planner_provider_id=provenance.planner_provider_id,
            planner_model_id=provenance.planner_model_id,
            allow_cloud=allow_cloud,
            deadline_monotonic=deadline_monotonic,
            original_prompt_sha256=original_prompt_sha256,
        )

    def _final_count_plan(
        self, route: CandidateRoute, job_id: str, result: CorrectionPipelineResult
    ) -> _FinalCountPlan | None:
        """The stored final-count obligations of a passing result, else ``None`` (G17).

        Decision 295 F4 (R-073): the deployment attests through its configured count route
        (``count_verification.use: attest``, mapped to ``count_verified``; never route
        ``none``) and holds the verified, passing qualification report of that route kind;
        the result passed with trusted, live, count-revision evidence bound to the retained
        candidate; the stored plan is not global (the G19/G20 structure checks skip
        final-count jobs); every edit that introduces content names a COUNT requirement; and
        every COUNT item is bound by id (``depends_on``) to recorded ENTITY texts (I3), its
        exact total read by the application from the stored text with the decision-278
        grammar (I1: the reply's form and number can only refuse). A relative COUNT ("add two
        more mugs") needs method B with the SAM source counter (decision 304): its reference
        is the SAM count the automatic grant stored for its one entity, this job and the
        verified source (``stored_count_source``). Decision 302c: a T2 counted removal names
        no total; every edit on a ``count`` region that names no COUNT item must be such a
        bound removal. Bindings come from plan ids (``stored_count_bindings``). Anything
        unread, untyped, unbound, lenient, comparative, negated or doubtful is ``None``. The
        ADD record stores no per-requirement total, so the application-read total is the one
        an ADD must reach.
        """

        from image_correction.audit_plan import RequirementKind
        from image_correction.automatic_review import AUTOMATIC_REVIEWER_ID
        from image_correction.count_observation import attested_total, count_participant_scope
        from image_correction.count_reading_carrier import stored_carrier
        from image_correction.count_removal import stored_count_bindings
        from image_correction.count_source import CROSS_CHECK_COUNTERS, stored_count_source
        from image_correction.observation_verify import COUNT_REVISIONS
        from image_correction.placement_authority import (
            edit_introduces_content,
            payload_edit_facts,
        )
        from image_correction.verification_contracts import VerificationEvidenceSource

        qualification = self._settings.count_qualification
        if (
            self._settings.automatic_count_pass != "count_verified"
            or qualification is None
            or self._settings.count_route == "none"
            or qualification.route_kind != self._settings.count_route
        ):
            return None
        decision, visual = result.final_decision, result.visual_report
        # EDIT-BATCHING N1: a pass-level result of a chain is a chain too, so it never
        # attests through the single-result path.
        chained = bool(
            result.multipass
            or result.multipass_final_verifications
            or result.chained_support is not None
        )
        if (
            result.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
            or decision is None
            or decision.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS
            or not decision.trusted_visual_evidence
            or visual is None
            or (chained and not _whole_verified_chain(result))
        ):
            return None
        provenance = visual.provenance
        if (
            not provenance.is_trusted_verifier
            or provenance.evidence_source is not VerificationEvidenceSource.LIVE_SERVICE
            or provenance.prompt_revision not in COUNT_REVISIONS
            or decision.candidate_retained_sha256 is None
            or provenance.candidate_sha256 != decision.candidate_retained_sha256
            or self._requires_global_structure(job_id, route.service_id)
        ):
            return None
        try:
            record = self._store.authorization_for_job_route(job_id, route.service_id)
            if record is None:
                return None
            raw = loads_bounded(
                self._store.read_artifact(record.payload_artifact_id),
                object_pairs_hook=_reject_duplicate_keys,
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            reviewed = raw["support_request"]["reviewed_plan"]
            plan = reviewed["plan"]
            evidence = raw["support_request"].get("evidence")
            facts = payload_edit_facts(plan)
            inapplicable = _frozen_count_inapplicable(result, visual, reviewed, chained=chained)
            if inapplicable is None:
                return None
            # T-LANG-MODEL-FIRST G2d: the checked readings and language tags come from the
            # authorization's evidence (digest-bound at mint time), never from the plan, which a
            # model replied with. Absent fields keep the word grammar until the cutover; fields
            # that do not match their digest or the plan's ids refuse the count.
            carrier = stored_carrier(
                evidence, {item["id"] for item in plan["requirements"] if isinstance(item, dict)}
            )
            if carrier is None:
                return None
            readings = carrier.by_requirement() if carrier.present else None
            bindings = stored_count_bindings(plan, readings)
            # Decision 295 F2 and 302c: a T2 counted removal names no total, so only its own
            # bound M - k reading attests it; an unrelated matched COUNT item never does.
            counted = {item["id"] for item in plan["regions"] if item.get("selection") == "count"}
            kinds = {item["id"]: item["kind"] for item in plan["requirements"]}
            removals: set[str] = set()
            for edit in plan["edits"]:
                named = edit["requirement_ids"]
                if not counted.intersection(edit["region_ids"]) or any(
                    kinds[item] == RequirementKind.COUNT.value for item in named
                ):
                    continue
                if not named or any(
                    item not in bindings or bindings[item].removed is None for item in named
                ):
                    return None
                removals.update(named)
            # I1: the exact total each COUNT requirement states, read by the application from
            # the stored plan's text; the reply's own form and number never decide a pass.
            requirements = plan["requirements"]
            if not isinstance(requirements, list):
                return None
            # I3: the counted noun must be the recorded text of an ENTITY the COUNT item is
            # bound to by id (``depends_on``); an unbound or unknown target never attests.
            entity_texts: dict[str, str] = {}
            for item in requirements:
                if item["kind"] == RequirementKind.ENTITY.value:
                    if not isinstance(item["id"], str) or not isinstance(item["text"], str):
                        return None
                    if item["id"] in entity_texts:
                        return None
                    entity_texts[item["id"]] = item["text"]
            texts: dict[str, str] = {}
            relatives: dict[str, str] = {}
            bound: dict[str, tuple[str, ...]] = {}
            for item in requirements:
                if item["kind"] == RequirementKind.COUNT.value and item["id"] not in inapplicable:
                    targets = item["depends_on"]
                    if not isinstance(item["id"], str) or not isinstance(item["text"], str):
                        return None
                    if item["id"] in bound or not isinstance(targets, list) or not targets:
                        return None
                    if not all(isinstance(t, str) and t in entity_texts for t in targets):
                        return None
                    bound[item["id"]] = count_participant_scope(
                        None if readings is None else readings.get(item["id"]),
                        tuple(entity_texts[t] for t in targets),
                    )
                    binding = bindings.get(item["id"])
                    if binding is None or binding.entities != bound[item["id"]]:
                        return None
                    # F-A4-1: a relative COUNT ("add two more mugs") reads the verifier's
                    # own M; only method B's stored independent M of its one entity can
                    # attest it (decisions 304, 317(3)). Method A never attests it.
                    if binding.source:
                        if self._settings.relative_count_method not in CROSS_CHECK_COUNTERS:
                            return None
                        relatives[item["id"]] = item["text"]
                        continue
                    if (
                        attested_total(
                            item["text"],
                            bound[item["id"]],
                            fields=readings is not None,
                            reading=None if readings is None else readings.get(item["id"]),
                        )
                        is None
                    ):
                        return None
                    texts[item["id"]] = item["text"]
            source_sha256 = ""
            references: dict[str, int | None] = {}
            if relatives:
                # The SAM records must name the reviewed source the verifier compared.
                source_sha256 = raw["support_request"]["reviewed_plan"]["provenance"][
                    "source_sha256"
                ]
                if (
                    not isinstance(source_sha256, str)
                    or visual.provenance.source_sha256 != source_sha256
                ):
                    return None
                # Decision 304: the stored SAM M of each relative item's entity.
                references = {
                    key: stored_count_source(
                        evidence,
                        key,
                        bindings[key],
                        job_id=job_id,
                        source_sha256=source_sha256,
                        automatic_reviewer_id=AUTOMATIC_REVIEWER_ID,
                        method=self._settings.relative_count_method,
                        counter=self._settings.source_counter,
                        basis=self._settings.source_concept_basis,
                    )
                    for key in relatives
                }
            count_ids = set(texts) | set(relatives)
            removal_texts = {
                item["id"]: item["text"] for item in requirements if item["id"] in removals
            }
            edits = plan["edits"]
            if not isinstance(edits, list) or len(edits) != len(facts):
                return None
            for edit, fact in zip(edits, facts, strict=True):
                named = edit["requirement_ids"]
                if not isinstance(named, list) or not all(isinstance(i, str) for i in named):
                    return None
                if edit_introduces_content(fact) and not count_ids.intersection(named):
                    return None
        except (CorrectionJobStoreError, ValueError, TypeError, KeyError, OSError, AttributeError):
            return None
        return _FinalCountPlan(
            decision_candidate_sha256=decision.candidate_retained_sha256,
            visual=visual,
            chained=chained,
            requirements=tuple(requirements),
            evidence=evidence,
            bindings=bindings,
            texts=texts,
            relatives=relatives,
            bound=bound,
            references=references,
            removals=frozenset(removals),
            removal_texts=removal_texts,
            readings=readings,
            languages=carrier.languages,
            inapplicable=inapplicable,
        )

    @staticmethod
    def _count_rows(plan: _FinalCountPlan) -> tuple[CountRouteRow, ...] | None:
        """The rows a reading route must read for ``plan``, else ``None`` (no call).

        Only shapes the qualification measured: a total or a method-B relative COUNT bound to
        exactly one ENTITY. A T2 removal or a row bound to several entities has no measured
        shape, so the result keeps G17 and no paid call is made.
        """

        from image_correction.count_route_reading import CountRouteRow

        if plan.removals or not (plan.texts or plan.relatives):
            return None
        rows: list[CountRouteRow] = []
        try:
            for item in plan.requirements:
                key = item["id"]
                if key in plan.texts:
                    if len(plan.bound[key]) != 1:
                        return None
                    rows.append(
                        CountRouteRow(
                            key,
                            "total",
                            plan.texts[key],
                            plan.bound[key][0],
                            languages=plan.languages,
                            reading=None if plan.readings is None else plan.readings.get(key),
                        )
                    )
                elif key in plan.relatives:
                    reference = plan.references.get(key)
                    if len(plan.bound[key]) != 1 or reference is None:
                        return None
                    rows.append(
                        CountRouteRow(
                            key,
                            "relative",
                            plan.relatives[key],
                            plan.bound[key][0],
                            reference,
                            languages=plan.languages,
                            reading=None if plan.readings is None else plan.readings.get(key),
                        )
                    )
        except (ValueError, TypeError, KeyError):
            return None
        return tuple(rows)

    def _count_attested(
        self,
        route: CandidateRoute,
        job_id: str,
        result: CorrectionPipelineResult,
        readings: CountRouteReadings | None = None,
    ) -> bool:
        """Decision 295 F4 (R-073, R-256): the final count is attested by the count route.

        The obligations come from ``_final_count_plan``. Route ``vlm`` reads every COUNT and
        T2 row inside the job's own verification (``readings`` must be ``None``); routes
        ``claude``, ``sam`` and ``agreement`` read each row with their own counters
        (``readings``, ``_route_readings_attest``; an agreement's ``vlm`` member reads in the
        job's verification). Either way each reading must attest the application-read total
        (``attested_match``), a relative item's stored independent M plus its change
        (``relative_attested``), or a T2 removal's stored M minus exactly its
        ``selection_count`` with at least one left (``removal_attested``,
        ``stored_removal_source``, F-A4-1, route ``vlm`` only), and the bound qualification
        must admit it (reader, kind revision, qualified maximum, the claim's language
        set). Decision 303a: a batched chain attests
        only through its whole verification against the original source
        (``_whole_verified_chain``), and only when every other stored requirement (the
        must-keep items) is satisfied or legitimately frozen inapplicable, and every
        preservation check passed there.
        """

        plan = self._final_count_plan(route, job_id, result)
        if plan is None:
            return False
        try:
            if self._settings.count_route == "vlm":
                attested = readings is None and self._verifier_checks_attest(plan, job_id)
            else:
                attested = self._route_readings_attest(plan, job_id, route, readings)
            return attested and self._must_keep_held(plan)
        except (CorrectionJobStoreError, ValueError, TypeError, KeyError, OSError, AttributeError):
            return False

    def _verifier_checks_attest(self, plan: _FinalCountPlan, job_id: str) -> bool:
        """Route ``vlm``: the job's own verification attests every COUNT and T2 row."""

        from image_correction.audit_plan import RequirementStatus
        from image_correction.count_observation import attested_match
        from image_correction.count_qualification import CountReading
        from image_correction.count_removal import removal_attested, stored_removal_source
        from image_correction.count_source import relative_attested
        from image_correction.observation_verify import SOURCE_REVISIONS

        qualification = self._settings.count_qualification
        if qualification is None:
            return False
        visual = plan.visual
        provenance = visual.provenance
        texts, relatives, removals = plan.texts, plan.relatives, plan.removals
        matched: set[str] = set()
        for check in visual.payload.checks:
            key = check.requirement_id
            if check.status is not RequirementStatus.SATISFIED:
                continue
            if key in removals:
                # F-A4-1: the verifier's M must be the stored SAM M of the selection.
                binding = plan.bindings[key]
                stored = stored_removal_source(plan.evidence, key, binding)
                if removal_attested(plan.removal_texts[key], check.count, binding, stored):
                    matched.add(key)
            elif key in relatives:
                # Decision 304: the verifier's M must be the stored SAM M of the entity.
                if relative_attested(
                    self._settings.relative_count_method,
                    relatives[key],
                    check.count,
                    plan.bindings[key],
                    plan.references.get(key),
                ):
                    matched.add(key)
            elif key in texts and attested_match(
                texts[key],
                check.count,
                plan.bound[key],
                fields=plan.readings is not None,
                reading=None if plan.readings is None else plan.readings.get(key),
            ):
                matched.add(key)
        # Only a call that asked the SOURCE count can carry a relative reading.
        if (removals or relatives) and provenance.prompt_revision not in SOURCE_REVISIONS:
            return False
        checked = {check.requirement_id for check in visual.payload.checks}
        required = set(texts) | set(relatives) | set(removals)
        # Every COUNT and T2 requirement is checked and matched; at least one exists.
        if not required or not required <= checked or matched != required:
            return False
        # R-073: every attested reading lies inside the bound, passing qualification of
        # the route in use: its provider and model, the kind's prompt revision (a total
        # at V04, a relative COUNT or T2 removal at V06) and qualified maximum.
        # Decision 317(2): each reading carries its stored text and bound entities, so the
        # claim's language set must be one the report measured.
        readings = [
            CountReading(
                kind="total" if key in texts else "relative",
                observed=None if check.count is None else check.count.observed,
                text=(
                    texts[key]
                    if key in texts
                    else relatives[key]
                    if key in relatives
                    else plan.removal_texts[key]
                ),
                entities=plan.bound[key] if key in plan.bound else plan.bindings[key].entities,
                languages=plan.languages,
            )
            for check in visual.payload.checks
            if (key := check.requirement_id) in matched
        ]
        return qualification.admits(provenance, readings)

    def _route_readings_attest(
        self,
        plan: _FinalCountPlan,
        job_id: str,
        route: CandidateRoute,
        readings: CountRouteReadings | None,
    ) -> bool:
        """Routes ``claude``, ``gemini``, ``sam`` and ``agreement``: every row attested.

        Each counter of the route (the route itself, or the agreement's two members) must
        give every COUNT row exactly one reading of its own (``_cloud_call_observations``,
        ``_sam_observations``, ``_vlm_observations``): bound to this job, row, candidate and
        source, SATISFIED, typed and from the qualified reader or SAM identity. An agreement
        row needs both members' observed counts (and, relative, SOURCE counts) to be equal
        (rule ``equal_typed_total_v1``). The reading must then attest the application-read
        total (``attested_match``) or the stored independent M plus the change
        (``relative_attested``), and lie inside the qualified kinds (``readings_admitted``).
        No T2 removal and no multi-entity row is read, so neither ever attests here.
        """

        from image_correction.count_observation import attested_match
        from image_correction.count_qualification import CountReading
        from image_correction.count_route_reading import CountRouteReadings
        from image_correction.count_source import relative_attested

        qualification = self._settings.count_qualification
        if (
            qualification is None
            or not isinstance(readings, CountRouteReadings)
            or readings.refusal is not None
            or plan.removals
        ):
            return False
        required = set(plan.texts) | set(plan.relatives)
        counters = qualification.counters()
        if not required or not counters:
            return False
        observed: list[dict[str, CountObservation]] = []
        for counter in counters:
            if counter in ("claude", "gemini", "openai"):
                found = self._cloud_call_observations(
                    counter, plan, job_id, route, readings, qualification
                )
            elif counter == "sam":
                found = self._sam_observations(plan, job_id, readings, qualification)
            elif counter == "vlm":
                found = self._vlm_observations(plan, qualification)
            else:
                return False
            if found is None or set(found) != required:
                return False
            observed.append(found)
        admitted: list[CountReading] = []
        for key in sorted(required):
            relative = key in plan.relatives
            first = observed[0][key]
            if any(
                other[key].observed != first.observed
                or (relative and other[key].source != first.source)
                for other in observed[1:]
            ):
                return False
            text = plan.relatives[key] if relative else plan.texts[key]
            if relative:
                if not relative_attested(
                    self._settings.relative_count_method,
                    text,
                    first,
                    plan.bindings[key],
                    plan.references.get(key),
                ):
                    return False
            elif not attested_match(
                text,
                first,
                plan.bound[key],
                fields=plan.readings is not None,
                reading=None if plan.readings is None else plan.readings.get(key),
            ):
                return False
            admitted.append(
                CountReading(
                    kind="relative" if relative else "total",
                    observed=first.observed,
                    text=text,
                    entities=plan.bound[key],
                    languages=plan.languages,
                )
            )
        return qualification.readings_admitted(admitted)

    @staticmethod
    def _row_bound(plan: _FinalCountPlan, row: CountRouteRow) -> str | None:
        """The row's stored text when ``row`` is exactly the plan's row, else ``None``."""

        key = row.requirement_id
        relative = key in plan.relatives
        text = plan.relatives.get(key) if relative else plan.texts.get(key)
        if (
            text is None
            or row.kind != ("relative" if relative else "total")
            or row.text != text
            or plan.bound.get(key) != (row.entity,)
            or row.source_total != (plan.references.get(key) if relative else None)
            or row.reading != (None if plan.readings is None else plan.readings.get(key))
        ):
            return None
        return text

    def _openai_count_record(
        self, readings: CountRouteReadings | None
    ) -> Mapping[str, object] | None:
        qualification = self._settings.count_qualification
        if qualification is None or qualification.route_kind != "openai" or readings is None:
            return None
        from image_correction.count_route_reading import CountRouteReading

        rows = [
            {
                "requirement_id": item.row.requirement_id,
                "prompt_sha256": item.report.provenance.prompt_sha256,
                "source_sha256": item.report.provenance.source_sha256,
                "candidate_sha256": item.report.provenance.candidate_sha256,
                **proof.model_dump(mode="json"),
            }
            for item in readings.readings
            if isinstance(item, CountRouteReading)
            and (proof := item.report.openai_count) is not None
        ]
        return {
            "provider_id": qualification.provider_id,
            "model_id": qualification.model_id,
            "report_sha256": qualification.report_sha256,
            "route_sha256": qualification.route_sha256,
            "rows": rows,
        }

    def _cloud_call_observations(
        self,
        counter: str,
        plan: _FinalCountPlan,
        job_id: str,
        route: CandidateRoute,
        readings: CountRouteReadings,
        qualification: QualifiedCountRoute,
    ) -> dict[str, CountObservation] | None:
        """One labelled cloud call per row (CR1-CR4) of the ``claude`` or ``gemini`` counter,
        else ``None``.

        The request is the qualified shape of exactly this row (``route_row_request``: the
        stored text, the one bound entity, the stored M of a relative row); the report
        answers that request's prompt for the retained candidate and the verified source,
        live and trusted, from the qualified reader of THIS counter (its provider and model,
        never the other cloud provider's), with one SATISFIED check.
        """

        from image_correction.audit_plan import RequirementStatus
        from image_correction.count_qualification import REQUIREMENT_ID
        from image_correction.count_route_reading import CountRouteReading, route_request_id
        from image_correction.verification_contracts import VerificationEvidenceSource
        from image_correction.visual_verifier import generation_prompt_sha256, observation_prompt

        candidate_sha256 = plan.decision_candidate_sha256
        source_sha256 = plan.visual.provenance.source_sha256
        found: dict[str, CountObservation] = {}
        original_sha256 = None
        if counter == "openai":
            from image_correction.count_route_reading import stored_route_inputs

            try:
                _, allow_cloud, original_sha256 = stored_route_inputs(
                    self._store, job_id, source_sha256
                )
            except (CorrectionJobStoreError, ValueError, TypeError, KeyError, OSError):
                return None
            if not allow_cloud:
                return None
        for reading in readings.readings:
            if not isinstance(reading, CountRouteReading):
                continue
            row, request, report = reading.row, reading.request, reading.report
            key = row.requirement_id
            text = self._row_bound(plan, row)
            if (
                text is None
                or key in found
                or request.request_id
                != route_request_id(job_id, route.service_id, candidate_sha256, key)
                or len(request.requirements) != 1
            ):
                return None
            relative = row.kind == "relative"
            asked = request.requirements[0]
            references = request.count_source_references
            if (
                asked.count_text != text
                or tuple(asked.count_entities) != (row.entity,)
                or asked.count_source is not relative
                or (relative and (len(references) != 1 or references[0].count != row.source_total))
                or (not relative and references)
                or request.candidate.descriptor.sha256 != candidate_sha256
                or request.source.descriptor.sha256 != source_sha256
            ):
                return None
            provenance = report.provenance
            if counter == "openai":
                from image_correction.openai_count_route import count_media_receipts

                proof = report.openai_count
                if (
                    proof is None
                    or proof.variant_sha256 != qualification.openai_variant_sha256
                    or proof.original_sha256 != original_sha256
                    or proof.trial_registration_sha256 is not None
                    or proof.claim_sha256 != generation_prompt_sha256(request.original_prompt)
                    or proof.request_id != request.request_id
                    or (proof.source_receipt, proof.candidate_receipt)
                    != count_media_receipts(request)
                ):
                    return None
            checks = report.payload.checks
            if (
                not provenance.is_trusted_verifier
                or provenance.evidence_source is not VerificationEvidenceSource.LIVE_SERVICE
                or provenance.candidate_sha256 != candidate_sha256
                or provenance.source_sha256 != source_sha256
                or provenance.prompt_sha256 != observation_prompt(request).prompt_sha256
                or not qualification.reader_admits(counter, provenance, row.kind)
                or len(checks) != 1
                or checks[0].requirement_id != REQUIREMENT_ID
                or checks[0].status is not RequirementStatus.SATISFIED
                or checks[0].count is None
            ):
                return None
            found[key] = checks[0].count
        return found

    def _sam_observations(
        self,
        plan: _FinalCountPlan,
        job_id: str,
        readings: CountRouteReadings,
        qualification: QualifiedCountRoute,
    ) -> dict[str, CountObservation] | None:
        """One SAM reading per row (design 4, 4a), else ``None``.

        The reader's SAM identity must be the qualified one; the concept record must be this
        job's, of the row's one entity read in the claim's language set, with an accepted
        phrase (verbatim only for a claim wholly in the qualified ``verbatim_languages``,
        otherwise converted by the qualified
        translator); the counts must be clean counts of that phrase on the retained
        candidate (and, relative, the verified source), re-judged under the qualified copy
        guard (``guarded_counts``). ``sam_reading`` builds the application's observation;
        only SATISFIED counts.
        """

        from image_correction.audit_plan import RequirementStatus
        from image_correction.count_qualification import tag_languages
        from image_correction.count_route_reading import SamRouteReading
        from image_correction.sam_count_route import (
            CLEAN_SAM_COUNTS,
            concept_source,
            sam_reading,
        )

        sam = qualification.sam
        if sam is None:
            return None
        candidate_sha256 = plan.decision_candidate_sha256
        source_sha256 = plan.visual.provenance.source_sha256
        found: dict[str, CountObservation] = {}
        for reading in readings.readings:
            if not isinstance(reading, SamRouteReading):
                continue
            row, concept = reading.row, reading.concept
            key = row.requirement_id
            text = self._row_bound(plan, row)
            relative = row.kind == "relative"
            # The planner's tags (digest-bound in the authorization), never a reading of the text.
            languages = tag_languages(plan.languages)
            converted = concept.concept_source == "vlm_english_v1"
            counted = (reading.candidate, reading.source) if relative else (reading.candidate,)
            if (
                text is None
                or key in found
                or row.languages != plan.languages
                or reading.identity != sam.identity
                or concept.job_id != job_id
                or concept.entity_text != row.entity
                or concept.languages != tuple(sorted(languages))
                or concept.concept_source != concept_source(languages, sam.verbatim_languages)
                or concept.phrase is None
                or (converted and concept.vlm_identity_sha256 != sam.translator_sha256)
                or (not relative and reading.source is not None)
                or any(
                    item is None
                    or item.phrase != concept.phrase
                    or item.status not in CLEAN_SAM_COUNTS
                    for item in counted
                )
                or reading.candidate is None
                or reading.candidate.image_sha256 != candidate_sha256
                or (
                    relative
                    and (reading.source is None or reading.source.image_sha256 != source_sha256)
                )
            ):
                return None
            # The copy guard: a concept that copies the claim's words never attests
            # absence, and never counts for a claim that cannot be English.
            candidate, source = (
                reading.candidate.count,
                None if reading.source is None else reading.source.count,
            )
            status, observation = sam_reading(
                text,
                row.entity,
                candidate,
                relative=relative,
                source=source,
                fields=plan.readings is not None,
                reading=None if plan.readings is None else plan.readings.get(key),
            )
            if status is not RequirementStatus.SATISFIED or observation is None:
                return None
            found[key] = observation
        return found

    def _vlm_observations(
        self, plan: _FinalCountPlan, qualification: QualifiedCountRoute
    ) -> dict[str, CountObservation] | None:
        """An agreement's ``vlm`` member: the job's own verification, from the qualified
        reader at each kind's F4 prompt revision, SATISFIED and typed, else ``None``."""

        from image_correction.audit_plan import RequirementStatus

        provenance = plan.visual.provenance
        found: dict[str, CountObservation] = {}
        for check in plan.visual.payload.checks:
            key = check.requirement_id
            if key not in plan.texts and key not in plan.relatives:
                continue
            kind = "relative" if key in plan.relatives else "total"
            if (
                key in found
                or check.status is not RequirementStatus.SATISFIED
                or check.count is None
                or not qualification.reader_admits("vlm", provenance, kind)
            ):
                return None
            found[key] = check.count
        return found

    def _must_keep_held(self, plan: _FinalCountPlan) -> bool:
        """Decision 303a: a chain's must-keep items hold in the same whole verification."""

        from image_correction.audit_plan import RequirementStatus
        from image_correction.verification_contracts import PreservationStatus

        if not plan.chained:
            return True
        visual = plan.visual
        satisfied = {
            check.requirement_id
            for check in visual.payload.checks
            if check.status is RequirementStatus.SATISFIED
        }
        return all(
            isinstance(item["id"], str)
            and (item["id"] in satisfied or item["id"] in plan.inapplicable)
            for item in plan.requirements
        ) and all(
            check.status is PreservationStatus.PASSED
            for check in visual.payload.preservation_checks
        )

    def first_eligible_route_index(self, job_id: str, *, start: int) -> int | None:
        """First route at or after ``start`` that can serve the job, else ``None``."""

        job = self._store.get_job(job_id)
        if job is None:
            raise CandidateCoordinatorError("candidate job does not exist")
        routes = self._eligible_routes(job_id)
        stored_global, stored_mode, stored_editor_placed = self._stored_plan_facts(job_id)
        return first_eligible_route_index(
            [
                RouteFacts(
                    route.preservation_strategy,
                    route.supports_pixel_exact,
                    route.mask_free,
                    route.editor_placed_only,
                )
                for route in routes
            ],
            start=start,
            preservation_mode=job.effective_preservation_mode or stored_mode,
            global_edit=stored_global is True,
            editor_placed=stored_editor_placed is True,
            global_removal=self._stored_global_removal(job_id),
        )

    def _stored_global_removal(self, job_id: str) -> bool:
        """Whether the stored plan holds a decision-943 whole-image removal edit.

        Needs both the plan shape (a global ``object_remove`` edit over negatives) and the
        stored request policy's ``attested_global_removal`` flag; unreadable means ``False``
        (the ``_may_advance`` backstop and the route executor's own plan check still apply).
        """

        try:
            support = self._stored_support_request(job_id)
            if support is None:
                return False
            policy = support.get("policy")
            if not isinstance(policy, dict) or policy.get("attested_global_removal") is not True:
                return False
            plan = support["reviewed_plan"]["plan"]
            kinds = {
                item["id"]: item["kind"] for item in plan["requirements"] if isinstance(item, dict)
            }
            return any(
                isinstance(edit, dict)
                and edit.get("operation") == "global"
                and edit.get("change_kind") == "object_remove"
                and bool(edit.get("requirement_ids"))
                and all(kinds.get(item) == "negative" for item in edit["requirement_ids"])
                for edit in plan["edits"]
            )
        except (CorrectionJobStoreError, ValueError, TypeError, KeyError, OSError):
            return False

    def _stored_support_request(self, job_id: str) -> dict[str, Any] | None:
        """The stored support request of the job's first stored route authorization, or ``None``.

        The plan is job-bound, so any stored route authorization of the job carries it. Store
        and parse failures raise to the caller, which treats them as unreadable.
        """

        for route in self._routes:
            record = self._store.authorization_for_job_route(job_id, route.service_id)
            if record is None:
                continue
            raw = loads_bounded(
                self._store.read_artifact(record.payload_artifact_id),
                object_pairs_hook=_reject_duplicate_keys,
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            support = raw["support_request"]
            if not isinstance(support, dict):
                raise TypeError("stored support request is invalid")
            return support
        return None

    def _stored_plan_facts(self, job_id: str) -> tuple[bool | None, str | None, bool | None]:
        """Global-region flag, request mode and editor-placed flag of the stored plan.

        ``None`` means unreadable. The mode only backs up a job admitted before the durable
        mode existed.
        """

        try:
            support = self._stored_support_request(job_id)
            if support is None:
                return None, None, None
            regions = support["reviewed_plan"]["plan"]["regions"]
            global_edit: bool | None = None
            editor_placed: bool | None = None
            if isinstance(regions, list):
                kinds = [item.get("kind") if isinstance(item, dict) else None for item in regions]
                global_edit = RegionKind.GLOBAL.value in kinds
                editor_placed = RegionKind.EDITOR_PLACED.value in kinds
            policy = support.get("policy")
            mode = policy.get("preservation_mode") if isinstance(policy, dict) else None
            return (
                global_edit,
                mode if mode in ("semantic", "pixel_exact") else None,
                editor_placed,
            )
        except (CorrectionJobStoreError, ValueError, TypeError, KeyError, OSError):
            return None, None, None

    def _off_refused_exit(
        self, job: DurableCorrectionJob, ordinal: int, automatic_exits: bool
    ) -> DurableCorrectionJob | None:
        """End a chain whose routes refused the request's Off by that name; None otherwise.

        The route recorded the answer of ``edit_delivery``; this reads it back. It applies when
        no route sent an edit and at least one refused Off: every other route refused before its
        editor too, so the choice is what the caller can change.
        """

        records = self._store.candidates_for_job(job.job_id)
        if not any(off_refused(item.reason_codes) for item in records) or any(
            item.pipeline_status != PipelineStatus.UNSUPPORTED.value
            or item.raw_candidate_artifact_id is not None
            for item in records
        ):
            return None
        if automatic_exits:
            return self._automatic_exit(
                job.job_id, "G34", RESTORE_OFF_REFUSED, expected_etag=job.etag
            )
        return self._store.transition(
            job.job_id,
            CorrectionJobState.FAILED,
            expected_etag=job.etag,
            reason_code=RESTORE_OFF_REFUSED,
            candidate_index=ordinal if self._is_placement_job(job.job_id) else ordinal + 1,
        )

    def _only_unsupported_records(self, job_id: str) -> bool:
        """True when every stored candidate is a zero-call unsupported skip or refusal."""

        records = self._store.candidates_for_job(job_id)
        return bool(records) and all(
            item.pipeline_status == PipelineStatus.UNSUPPORTED.value
            and set(item.reason_codes) <= _UNSUPPORTED_SKIP_CODES
            for item in records
        )

    def _skip_ineligible_route(
        self,
        job: DurableCorrectionJob,
        routes: tuple[CandidateRoute, ...],
        ordinal: int,
        *,
        automatic_exits: bool,
        ineligibility: Mapping[str, object],
        editor_placed: bool,
    ) -> DurableCorrectionJob:
        """Record a zero-call skip and advance; a chain with no eligible route fails."""

        job_id = job.job_id
        route = routes[ordinal]
        self._store.transition(
            job_id,
            CorrectionJobState.CANDIDATE_RUNNING,
            expected_etag=job.etag,
            reason_code=self._placement_route_note(job_id),
            candidate_index=ordinal,
        )
        self._persist_unsupported_skip(job_id, route, ordinal, ineligibility=ineligibility)
        current = self._store.get_job(job_id)
        if current is None:
            raise CandidateCoordinatorError("candidate job disappeared")
        next_index = ordinal + 1
        if next_index >= len(routes):
            refused = self._off_refused_exit(current, ordinal, automatic_exits)
            if refused is not None:
                return refused
            unsupported = self._only_unsupported_records(job_id)
            if automatic_exits:
                # An automatic job settles, never rests: earlier real attempts give the best
                # candidate (G25); a chain of eligibility refusals only is a hard refusal
                # (FAILED, G34) with its disposition recorded.
                if unsupported:
                    return self._automatic_exit(
                        job_id,
                        "G34",
                        _automatic_unsupported_reason(editor_placed=editor_placed),
                        expected_etag=current.etag,
                    )
                return self._automatic_exit(
                    job_id, "G25", "candidate_routes_exhausted", expected_etag=current.etag
                )
            return self._store.transition(
                job_id,
                CorrectionJobState.FAILED if unsupported else CorrectionJobState.NEEDS_REVIEW,
                expected_etag=current.etag,
                reason_code=(
                    CANDIDATE_ROUTE_UNSUPPORTED if unsupported else "candidate_routes_exhausted"
                ),
                candidate_index=(ordinal if self._is_placement_job(job_id) else next_index),
            )
        return self._store.transition(
            job_id,
            CorrectionJobState.CANDIDATE_QUEUED,
            expected_etag=current.etag,
            reason_code=CANDIDATE_ROUTE_UNSUPPORTED,
            candidate_index=next_index,
        )

    def _requires_global_structure(self, job_id: str, service_id: str) -> bool:
        """Read the stored plan; a callback cannot suppress global obligations."""
        from image_correction.placement_authority import payload_edit_facts

        def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            values: dict[str, Any] = {}
            for key, value in pairs:
                if key in values:
                    raise ValueError("duplicate authorization key")
                values[key] = value
            return values

        try:
            record = self._store.authorization_for_job_route(job_id, service_id)
            if record is None:
                return True
            raw = loads_bounded(
                self._store.read_artifact(record.payload_artifact_id),
                object_pairs_hook=unique,
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            facts = payload_edit_facts(raw["support_request"]["reviewed_plan"]["plan"])
            return not facts or any(
                item.operation == "global" or "global" in item.region_kinds for item in facts
            )
        except (CorrectionJobStoreError, ValueError, TypeError, KeyError, OSError):
            return True

    def _automatic_exit(
        self,
        job_id: str,
        gate_id: str,
        reason_code: str,
        *,
        exclude: frozenset[int] = frozenset(),
        expected_etag: str | None = None,
        extra_reasons: tuple[str, ...] = (),
        raw_ordinal: int | None = None,
        unplanned_ordinal: int | None = None,
    ) -> DurableCorrectionJob:
        """Settle one former human exit of an automatic job (PM rule 1).

        ``expected_etag`` is the snapshot the coordinator decided on: a concurrent
        change raises a conflict instead of being overwritten, as on the human path.
        ``extra_reasons`` are the precise stage reason codes kept in the disposition.
        ``raw_ordinal`` names the attempt whose raw candidate a composite gate delivers;
        ``unplanned_ordinal`` the one path B attempt G40 may deliver unranked. A path A dispatch
        that ends at a stricter gate also states that it was a dispatch; that adds a reason code
        only and changes no gate, state or label. A bundle that cannot be read names nothing.
        """
        note = self._placement_route_note(job_id)
        if note is not None:
            extra_reasons = (*extra_reasons, note)
        if (
            gate_id != PLANNING_DISPATCH_GATE
            and not self._holds_unplanned_record(job_id)
            and self._bundle_names_dispatch(job_id) is True
        ):
            extra_reasons = (*extra_reasons, REASON_PLANNING_DISPATCH_OPEN_QUESTIONS)
        return settle_automatic_exit(
            self._store,
            job_id,
            gate_id=gate_id,
            reason_code=reason_code,
            extra_reasons=extra_reasons,
            integrity_check=self._candidate_integrity,
            exclude_ordinals=exclude,
            expected_etag=expected_etag,
            raw_ordinal=raw_ordinal,
            unplanned_ordinal=unplanned_ordinal,
        )

    def _candidate_integrity(self, record: CandidateAttemptRecord) -> bool:
        """A transformed candidate requires intact durable evidence."""
        try:
            report_bytes = self._store.read_artifact(record.result_artifact_id)
            report = loads_bounded(report_bytes, max_depth=MAX_STORED_JSON_DEPTH)
            if not isinstance(report, dict):
                return False
            composite = report.get("composite")
            strategy = report.get("preservation_strategy")
            # A whole-picture edit on a composite route has no composite: its restoration record,
            # which a failed composite never carries, binds the delivered picture instead.
            if composite is None and (
                strategy != PreservationStrategyName.DETERMINISTIC_COMPOSITE
                or report.get("keep_unchanged") is not None
            ):
                replay = report.get("replay_key")
                if report.get("keep_unchanged") is None:
                    return not isinstance(replay, dict) or replay.get("keep_unchanged") is None
                if hashlib.sha256(report_bytes).hexdigest() != record.result_sha256:
                    return False
                artifacts = {
                    item.artifact_id: item for item in self._store.artifacts_for_job(record.job_id)
                }
                raw = artifacts.get(record.raw_candidate_artifact_id or "")
                return (
                    raw is not None
                    and self._store._bound_delivery(report, raw, artifacts, None) is not None
                )
            return self._has_durable_composite_integrity(record)
        except (CandidateCoordinatorError, CorrectionJobStoreError, ValueError, TypeError, OSError):
            return False

    def _is_placement_job(self, job_id: str) -> bool:
        """An F4 child or an automatic ADD job (R-193): both run one route."""

        return self._store.placement_for_child(job_id) is not None or any(
            item.kind is CorrectionArtifactKind.AUTOMATIC_PLACEMENT
            for item in self._store.artifacts_for_job(job_id)
        )

    def _holds_automatic_placement(self, job_id: str) -> bool:
        """Decision 502: a boxes-mode automatic ADD job (an AUTOMATIC_PLACEMENT record, no F4
        child). Editor-placed automatic jobs hold none and keep their own pass policy."""

        return self._store.placement_for_child(job_id) is None and any(
            item.kind is CorrectionArtifactKind.AUTOMATIC_PLACEMENT
            for item in self._store.artifacts_for_job(job_id)
        )

    def _placement_verification(
        self,
        route: CandidateRoute,
        job_id: str,
        result: CorrectionPipelineResult,
        job: DurableCorrectionJob,
    ) -> PlacementJudgement:
        """Decision 502: was the final image of this automatic placement verified independently?

        The profile policy, the set of models that answered the placement calls (frozen in the
        job's stored planning evidence, hash-bound to the stored record of the active route),
        the stored plan's requirements and edits, the ledger kinds and the retained candidate's
        report are fed to the pure judge. Any unreadable input is
        a refusal, never an exception that could pass; the count is not judged here.
        """

        from image_correction import placement_verification as pv
        from image_correction.automatic_placement import active_placement_route

        policy = self._settings.placement_verification
        if policy is None or policy.pass_policy != "independent":
            return pv.PlacementJudgement((pv.REASON_POLICY_UNVERIFIED,))
        decision, visual = result.final_decision, result.visual_report
        chained = bool(
            result.multipass
            or result.multipass_final_verifications
            or result.chained_support is not None
        )
        checks = None
        stored = None
        try:
            record = self._store.authorization_for_job_route(job_id, route.service_id)
            requirements: Any = None
            edits: Any = None
            if record is not None:
                raw = loads_bounded(
                    self._store.read_artifact(record.payload_artifact_id),
                    object_pairs_hook=_reject_duplicate_keys,
                    max_depth=MAX_STORED_JSON_DEPTH,
                )
                plan = raw["support_request"]["reviewed_plan"]["plan"]
                requirements, edits = plan["requirements"], plan["edits"]
            kinds = frozenset(item.kind for item in self._store.artifacts_for_job(job_id))
            stored = pv.stored_placer_identities(
                self._store,
                job_id,
                route_index=active_placement_route(
                    job, kinds, replan=self._replans_placement(job_id)
                ),
                service_id=route.service_id,
            )
            if (
                stored is not None
                and decision is not None
                and visual is not None
                and isinstance(requirements, list)
                and isinstance(edits, list)
                and (not chained or _whole_verified_chain(result))
            ):
                checks = pv.check_facts(
                    decision=decision,
                    visual=visual,
                    stored_requirements=requirements,
                    stored_edits=edits,
                    ledger_kinds=stored.ledger_kinds,
                    # The trusted frozen state of the attempt, never a field of the reply.
                    frozen_open=tuple(
                        item.requirement_id
                        for item in (
                            ()
                            if result.frozen_registries is None
                            else result.frozen_registries.requirements
                        )
                        if item.placer_not_applicable
                    ),
                    automatic_boxes=self._holds_automatic_placement(job_id),
                )
        except (CorrectionJobStoreError, ValueError, TypeError, KeyError, OSError, AttributeError):
            checks = None
        return pv.judge_placement_verification(
            policy=policy,
            placers=None if stored is None else stored.placers,
            verifier=None if visual is None else pv.verifier_facts(visual.provenance),
            checks=checks,
        )

    def _replans_placement(self, job_id: str) -> bool:
        """Decision 287a ``replan``: an automatic ADD job (never an F4 child) runs the chain,
        each later route with its own freshly planned, route-bound selection."""

        return (
            self._settings.placement_fallback == "replan"
            and self._store.placement_for_child(job_id) is None
            and any(
                item.kind is CorrectionArtifactKind.AUTOMATIC_PLACEMENT
                for item in self._store.artifacts_for_job(job_id)
            )
        )

    def _placement_route_note(self, job_id: str) -> str | None:
        """The named skip of a configured fallback list on a placement job (RR1), if any."""

        if (
            len(self._routes) > 1
            and self._is_placement_job(job_id)
            and not self._replans_placement(job_id)
        ):
            return PLACEMENT_FALLBACK_NOT_APPLICABLE
        return None

    def _has_user_mask(self, job_id: str) -> bool:
        return any(
            item.kind is CorrectionArtifactKind.USER_MASK
            for item in self._store.artifacts_for_job(job_id)
        )

    def _never_passes(
        self, route: CandidateRoute, job_id: str, result: CorrectionPipelineResult
    ) -> bool:
        """True when the result carries a defect no automatic check may accept as passed.

        The frozen automatic mode delivers these as unverified through its exits; this is
        the same rule for the unfrozen mode, which has no exits and would accept them.
        """

        return (
            bool(result.dropped_edit_ids)
            or any(
                attempt.keep_unchanged is not None and attempt.keep_unchanged.blocking_reasons
                for attempt in _result_attempts(result)
            )
            or (
                route.soft_mask
                and route.production_eligible
                and not route.evaluation_only
                and self._has_user_mask(job_id)
            )
            # Decision 1048: a planning dispatch is never passed.
            or self._planning_dispatch_job(job_id)
        )

    def _dispatch_exit(
        self,
        job_id: str,
        current: DurableCorrectionJob,
        result: CorrectionPipelineResult,
        automatic_exits: bool,
    ) -> DurableCorrectionJob:
        """Decision 1048: the default end of a planning dispatch attempt (G40 when automatic)."""

        if automatic_exits:
            return self._automatic_exit(
                job_id,
                PLANNING_DISPATCH_GATE,
                REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
                expected_etag=current.etag,
                extra_reasons=(*OPEN_QUESTION_TRIGGER, *result.reason_codes),
            )
        return self._store.transition(
            job_id,
            CorrectionJobState.NEEDS_REVIEW,
            expected_etag=current.etag,
            reason_code=REASON_PLANNING_DISPATCH_OPEN_QUESTIONS,
        )

    def _planning_dispatch_job(self, job_id: str) -> bool:
        """Whether the job's stored plan review bundle carries a planning dispatch record, or the
        job holds a path B record.

        Read from the stored bytes the authorization binds (decision 1048). A bundle that cannot
        be read or parsed counts as a dispatch (fail closed: one route, one call, never a pass);
        a job with no stored bundle is not one. A path B record counts by its presence alone,
        readable or not (decision 1050).
        """

        return (
            self._holds_unplanned_record(job_id) or self._bundle_names_dispatch(job_id) is not False
        )

    def _bundle_names_dispatch(self, job_id: str) -> bool | None:
        """Whether a stored plan review bundle names a planning dispatch; ``None`` if unreadable."""

        for item in self._store.artifacts_for_job(job_id):
            if item.kind is not CorrectionArtifactKind.PLAN_REVIEW_BUNDLE:
                continue
            try:
                raw = loads_bounded(
                    self._store.read_artifact(item.artifact_id), max_depth=MAX_STORED_JSON_DEPTH
                )
            except (CorrectionJobStoreError, OSError, ValueError):
                return None
            if not isinstance(raw, dict):
                return None
            if raw.get("planning_dispatch") is not None:
                return True
        return False

    def _holds_unplanned_record(self, job_id: str) -> bool:
        return any(
            item.kind is CorrectionArtifactKind.UNPLANNED_DISPATCH
            for item in self._store.artifacts_for_job(job_id)
        )

    def _verified_unplanned_record(
        self, job: DurableCorrectionJob
    ) -> UnplannedDispatchRecord | None:
        """The job's one path B record, re-verified against its stored inputs, else ``None``.

        The permissions that admitted it must still hold in the running profile: a job queued
        before a restart never runs under a key or a whole-image permission since turned off.
        """

        settings = self._settings
        if not settings.planning_dispatch_unplanned_with_user_scope:
            return None
        record = read_unplanned_record(self._store, job)
        if (
            record is None
            or (record.descriptor.scope != SCOPE_USER_MASK and not settings.allow_global_edit)
            or not record_keys_enabled(
                record,
                settings.planning_dispatch_generation_keys
                | settings.planning_dispatch_extension_keys
                | {KEY_UNPLANNED_WITH_USER_SCOPE},
            )
        ):
            return None
        return record

    def _refuse_unplanned(
        self, job: DurableCorrectionJob, automatic_exits: bool
    ) -> DurableCorrectionJob:
        """End a path B job whose record does not re-verify: zero editor calls, no image."""

        if automatic_exits:
            return self._automatic_exit(
                job.job_id,
                PLANNING_DISPATCH_GATE,
                REFUSED_RECORD_INVALID,
                expected_etag=job.etag,
            )
        return self._store.transition(
            job.job_id,
            CorrectionJobState.FAILED,
            expected_etag=job.etag,
            reason_code=REFUSED_RECORD_INVALID,
        )

    def _unplanned_exit(
        self,
        current: DurableCorrectionJob,
        ordinal: int,
        result: CorrectionPipelineResult,
        record: UnplannedDispatchRecord,
    ) -> DurableCorrectionJob:
        """Decision 1050: the single end of a path B attempt, delivered unverified or failed.

        A reviewable candidate goes to G40 under its path B token, never as a pass. Everything
        else ends with its own first reason and no image; the raw candidate of a failed composite
        is not delivered, because it may differ from the source outside the user's mask.
        """

        job_id = current.job_id
        reasons = (*record.evidence.first_stop_reasons, *result.reason_codes)
        if _is_reviewable(result):
            return self._automatic_exit(
                job_id,
                PLANNING_DISPATCH_GATE,
                record.evidence.reason,
                expected_etag=current.etag,
                extra_reasons=reasons,
                unplanned_ordinal=ordinal,
            )
        return self._automatic_exit(
            job_id,
            "G34" if result.status is PipelineStatus.UNSUPPORTED else PLANNING_DISPATCH_GATE,
            result.reason_codes[0] if result.reason_codes else "candidate_outcome_not_retry_safe",
            expected_etag=current.etag,
            exclude=frozenset({ordinal}),
            extra_reasons=(record.evidence.reason, *reasons),
        )

    def _unplanned_route(
        self, job_id: str, *, user_mask: bool, global_edit: bool, preservation_mode: str
    ) -> CandidateRoute | None:
        """The first route the run loop would reach for this scope (never a later one).

        The loop's own order and eligibility rule decide, so admission and the run agree. A
        masked job whose every route is mask-free names that route, which admission then refuses
        by its mask code.
        """

        routes = self._eligible_routes(job_id)
        for route in routes or (
            tuple(item for item in self._routes if item.mask_free) if user_mask else ()
        ):
            if (
                route_ineligibility(
                    strategy=route.preservation_strategy,
                    supports_pixel_exact=route.supports_pixel_exact,
                    preservation_mode=preservation_mode,
                    global_edit=global_edit,
                    editor_placed=False,
                    mask_free=route.mask_free,
                    editor_placed_only=route.editor_placed_only,
                )
                is None
            ):
                return route
        return None

    def dispatch_unplanned(
        self,
        job_id: str,
        *,
        reason_codes: tuple[str, ...],
        open_questions_without_edits: bool,
        generation_leg: bool,
        whole_image_ceiling_entry: bool,
        load_inputs: Callable[[], UnplannedInputs | None],
    ) -> tuple[DurableCorrectionJob | None, tuple[str, ...]]:
        """Decision 1050 path B: queue one plan-less editor request, or name why not.

        Returns the queued job, or ``None`` with the refusal code the caller keeps beside its
        unchanged outcome. With the key off nothing is read and no code is returned.
        ``admit_unplanned`` alone decides; every fact below comes from the stored job, its
        re-verified inputs and the validated configuration, and an unknown one refuses. The
        record is written before the job is queued, and nothing here calls an editor.
        """

        if not self._settings.planning_dispatch_unplanned_with_user_scope:
            return None, ()
        job = self._store.get_job(job_id)
        if job is None:
            return None, (REFUSED_FACT_MISSING,)
        keys = self._settings.planning_dispatch_generation_keys
        leg_enabled = generation_leg and KEY_UNPLANNED_FROM_GENERATION in keys
        violation_enabled = KEY_AFTER_UNPLANNED_VIOLATION in keys
        extensions = self._settings.planning_dispatch_extension_keys
        unobserved_enabled = KEY_AFTER_UNOBSERVED_TARGET in extensions
        trigger = unplanned_trigger(
            reason_codes,
            open_questions_without_edits=open_questions_without_edits,
            generation_stops=leg_enabled,
            violation_stop=violation_enabled,
            unobserved_stop=unobserved_enabled,
        )
        # Nothing is loaded for a stop path B never takes.
        inputs = None if trigger is None else load_inputs()
        request = None if inputs is None else inputs.request
        policy = None if request is None else request.policy
        source = b"" if inputs is None else inputs.source
        mask = None if inputs is None else inputs.user_mask
        editable = None if inputs is None else inputs.mask_editable_pixels
        # The leg is proven by the gate's generation material and the stored request together;
        # its scope then replaces the policy grant, which was copied from the profile.
        metadata = {} if request is None else request.upstream_metadata
        scope = generation_scope(job_id, metadata)
        proven = (
            generation_leg
            and scope is not None
            and (scope == SCOPE_USER_MASK) == (mask is not None)
        )
        leg = leg_enabled and proven
        leg_scope = scope if leg else None
        implied = leg_scope == SCOPE_IMPLIED and KEY_IMPLIED_WHOLE_IMAGE_SCOPE in keys
        requested = leg_scope == SCOPE_GLOBAL_EDIT
        user_references = inputs.user_references if inputs is not None and leg else ()
        grant = (implied or requested) if leg else policy is not None and policy.allow_global_edit
        unsent = (
            ()
            if request is None
            else unsent_request_inputs(request.enhanced_prompt, request.user_selections)
        )
        # User references outside a proven leg, and references only a plan can place.
        placed_by_plan = inputs is None or (
            _carries_plan_only_references(inputs)
            or (inputs.carries_user_references and not user_references)
        )
        route = (
            None
            if policy is None
            else self._unplanned_route(
                job_id,
                user_mask=mask is not None,
                global_edit=mask is None and grant,
                preservation_mode=policy.preservation_mode,
            )
        )
        descriptor: UnplannedEditDispatch | None = None
        if route is not None and request is not None and trigger is not None:
            try:
                descriptor = unplanned_descriptor(
                    trigger=trigger,
                    request_sha256=job.request_sha256,
                    source=source,
                    instruction=request.original_prompt,
                    user_mask=mask,
                    global_grant=grant,
                    policy_sha256=policy_sha256(request.policy),
                    route_id=route.service_id,
                    capability_id=route.capability_id,
                    leg_scope=leg_scope,
                    references=generation_references(job_id, metadata) if leg else (),
                    unsent_inputs=unsent,
                    planner_stop=generation_planner_stop(job_id, metadata),
                )
            except ValueError:
                descriptor = None
        decision = admit_unplanned(
            UnplannedFacts(
                enabled=self._settings.planning_dispatch_unplanned_with_user_scope,
                automatic=job.candidate_review_mode == "automatic",
                planning=job.state is CorrectionJobState.PLANNING,
                cancel_requested=job.cancel_requested,
                deadline_expired=job.deadline_expired,
                reason_codes=reason_codes,
                open_questions_without_edits=open_questions_without_edits,
                request_readable=request is not None,
                # A generation-leg request copies its global grant from the profile, so it is not
                # the user's; its stored metadata says so even after a restart.
                generation_leg=(
                    generation_leg
                    or request is None
                    or GENERATION_JOB_METADATA_KEY in request.upstream_metadata
                ),
                generation_enabled=leg_enabled,
                violation_enabled=violation_enabled,
                generation_proven=proven,
                generation_scope_requested=requested,
                generation_scope_implied=implied,
                user_reference_count=len(user_references),
                user_references_fit=(
                    # Nothing can be built: ``prompt_fits`` below refuses the job by name.
                    not user_references
                    if route is None or descriptor is None or inputs is None
                    else route.unplanned_references_fit is not None
                    and route.unplanned_references_fit(descriptor, inputs)
                ),
                unobserved_enabled=unobserved_enabled,
                unsent_inputs_enabled=KEY_CARRY_UNSENT_INPUTS in extensions,
                only_unsent_inputs=bool(unsent) and not placed_by_plan,
                unusable_reply_enabled=KEY_AFTER_UNUSABLE_PLANNER_REPLY in extensions,
                # The bare metadata key counts, so a value this build does not know refuses too.
                unusable_reply_stop=GENERATION_PLANNER_STOP_KEY in metadata,
                typed_edit_instruction=request is not None and request.edit_instruction,
                semantic_preservation=(
                    policy is not None
                    and policy.preservation_mode == "semantic"
                    and job.effective_preservation_mode in (None, "semantic")
                ),
                carries_references=placed_by_plan or bool(unsent),
                placement_job=self._is_placement_job(job_id),
                text_expectation=(
                    request is None or TEXT_SCOPE_PLAN_SHA256 in request.upstream_metadata
                ),
                user_mask_count=sum(
                    item.kind is CorrectionArtifactKind.USER_MASK
                    for item in self._store.artifacts_for_job(job_id)
                ),
                user_mask_reverified=mask is not None and editable is not None,
                user_mask_empty=mask is not None and not editable,
                user_mask_full_canvas=(
                    mask is not None
                    and request is not None
                    and editable == request.source_size.width * request.source_size.height
                ),
                request_global_grant=grant,
                deployment_global_grant=self._settings.allow_global_edit,
                whole_image_ceiling_entry=whole_image_ceiling_entry,
                change_kinds_proven=CHANGE_KIND_ACCEPTED_UNPROVEN,
                route_found=(
                    route is not None and route.production_eligible and not route.evaluation_only
                ),
                route_single_dispatch=route is not None and route.single_dispatch,
                route_mask_free=route is not None and route.mask_free,
                route_global_eligible=(
                    route is not None
                    and route.preservation_strategy
                    is not PreservationStrategyName.DETERMINISTIC_COMPOSITE
                ),
                route_cloud_boundary=route is None or route.cloud_boundary,
                allow_cloud=policy is not None and policy.allow_cloud,
                cloud_editor_calls_remaining=self._settings.max_editor_logical_calls,
                prompt_fits=(
                    route is not None
                    and route.unplanned_prompt_fits is not None
                    and descriptor is not None
                    and inputs is not None
                    and route.unplanned_prompt_fits(descriptor, inputs)
                ),
            )
        )
        if not decision.admitted:
            return None, (decision.code,)
        if descriptor is None:  # pragma: no cover - an admitted decision needs a fitting one
            return None, (REFUSED_FACT_MISSING,)
        record = unplanned_record(descriptor, first_stop_reasons=reason_codes, reason=decision.code)
        self._store.add_artifact(
            job_id,
            CorrectionArtifactKind.UNPLANNED_DISPATCH,
            "application/json",
            record.model_dump_json().encode("utf-8"),
        )
        return (
            self._store.transition(
                job_id,
                CorrectionJobState.CANDIDATE_QUEUED,
                expected_etag=job.etag,
                reason_code=UNPLANNED_DISPATCH_QUEUED,
            ),
            (),
        )

    def _eligible_routes(self, job_id: str) -> tuple[CandidateRoute, ...]:
        routes = self._routes
        if self._has_user_mask(job_id):
            # Decision 384: the one shared order (hard-mask, soft-guide, never mask-free).
            routes = order_routes_for_user_mask(
                routes, mask_free=lambda item: item.mask_free, soft_mask=lambda item: item.soft_mask
            )
            if IN_PROCESS_JOB_ID.fullmatch(job_id):
                routes = tuple(
                    route
                    for route in routes
                    if not route.soft_mask
                    or route.preservation_strategy
                    is PreservationStrategyName.DETERMINISTIC_COMPOSITE
                )
        if self._replans_placement(job_id):
            # Each route past the first runs only after its own re-plan has been minted.
            return routes
        if self._is_placement_job(job_id):
            # The placement record and its reviewed boxes bind route 0's service; the
            # configured fallbacks are skipped by name (``_placement_route_note``).
            return routes[:1]
        # Edit rounds are route-owned same-editor re-edits (282c), so every chained route
        # stays eligible; a route runs only after the earlier ones ended uncompleted.
        return routes

    def _artifact_bytes(self, job_id: str, kind: CorrectionArtifactKind) -> list[tuple[str, bytes]]:
        """Every stored artifact of one kind as ``(sha256, bytes)``; unreadable ones are absent."""

        found: list[tuple[str, bytes]] = []
        for item in self._store.artifacts_for_job(job_id):
            if item.kind is kind:
                try:
                    found.append((item.sha256, self._store.read_artifact(item.artifact_id)))
                except (CorrectionJobStoreError, OSError, ValueError):
                    continue
        return found

    def best_effort_decision(self, job_id: str) -> effort.BestEffortChoice:
        """Choose the source-only result or its bounded refusal from the stored request."""

        requests = self._artifact_bytes(job_id, CorrectionArtifactKind.REQUEST)
        facts = effort.request_facts(requests[0][1]) if len(requests) == 1 else None
        if facts is None:
            return effort.BestEffortChoice("none", reason=effort.REFUSED_REQUEST_UNREADABLE)
        if not facts.semantic:
            return effort.BestEffortChoice("none", reason=effort.REFUSED_NOT_SEMANTIC)
        if facts.has_references:
            return effort.BestEffortChoice("none", reason=effort.REFUSED_REFERENCES)
        if self._is_placement_job(job_id):
            return effort.BestEffortChoice("none", reason=effort.REFUSED_PLACEMENT)
        routes = self._eligible_routes(job_id)

        return effort.choose_route(
            tuple(
                effort.BestEffortRoute(
                    production=route.production_eligible and not route.evaluation_only,
                    editor_placed_only=route.editor_placed_only,
                    mask_free=route.mask_free,
                    cloud_boundary=route.cloud_boundary,
                )
                for route in routes
            ),
            user_mask=self._has_user_mask(job_id),
            allow_cloud=facts.allow_cloud,
            cloud_calls=self._settings.max_editor_logical_calls,
        )

    def settle_without_plan(
        self, job_id: str, reason_codes: tuple[str, ...]
    ) -> tuple[DurableCorrectionJob | None, tuple[str, ...]]:
        """Return the source for an eligible planning stop, or let G01 record the refusal.

        Returns the job when best-effort took it over, else ``None`` with the named refusal
        reasons the caller keeps in its own (unchanged) disposition record. A reason outside
        the allowlist, or the setting off, changes nothing.
        """

        trigger = effort.planning_trigger(reason_codes)
        if trigger is None or not self._settings.best_effort_edit:
            return None, ()
        job = self._store.get_job(job_id)
        if (
            job is None
            or job.candidate_review_mode != "automatic"
            or job.state is not CorrectionJobState.PLANNING
            or job.cancel_requested
        ):
            return None, ()
        choice = self.best_effort_decision(job_id)
        if choice.action == "source":
            detail = effort.provider_failure_detail(reason_codes)
            return self._best_effort_source(job, trigger=trigger, provider_detail=detail), ()
        return None, (choice.reason,)

    def _best_effort_source(
        self, job: DurableCorrectionJob, *, trigger: str, provider_detail: str | None = None
    ) -> DurableCorrectionJob:
        """E8: every route needs a mask and the request has none, so the source is the answer.

        When a provider call (or its slot or ledger) ended the planning step, that failure is the
        primary reason and the redacted detail names it; the missing mask was never requested.
        """

        if job.cancel_requested:
            return self._store.transition(
                job.job_id,
                CorrectionJobState.CANCELLED,
                expected_etag=job.etag,
                reason_code="cancellation_acknowledged",
            )
        source_reason = effort.source_reason(trigger)
        primary = source_reason if provider_detail is None else trigger
        settled = self._store.transition(
            job.job_id,
            CorrectionJobState.COMPLETED_UNVERIFIED,
            expected_etag=job.etag,
            reason_code=primary,
            source_deliverable_reasons=(primary,),
        )
        write_disposition(
            self._store,
            settled,
            gate_id=effort.BEST_EFFORT_GATE,
            outcome="completed_unverified",
            pool=None,
            delivered=None,
            reason_codes=(
                (source_reason, trigger) if provider_detail is None else (trigger, provider_detail)
            ),
            passed_automated_checks=False,
        )
        return settled

    def _queued_trigger(self, job_id: str) -> str | None:
        """The planning trigger a queued best-effort job was queued for (its own evidence)."""

        evidence = self._artifact_bytes(job_id, CorrectionArtifactKind.PLANNING_EVIDENCE)
        return effort.planning_evidence_trigger(evidence[-1][1]) if evidence else None

    def _settle_best_effort(
        self, job: DurableCorrectionJob, trigger: str | None, choice: effort.BestEffortChoice
    ) -> DurableCorrectionJob:
        """Settle a historical queue entry or deliver an eligible source after E7."""

        job_id = job.job_id
        cancel_event = self._cancel_events.get(job_id)
        if job.cancel_requested or (cancel_event is not None and cancel_event.is_set()):
            return self._store.transition(
                job_id,
                CorrectionJobState.CANCELLED,
                expected_etag=job.etag,
                reason_code="cancellation_acknowledged",
            )
        if job.deadline_expired:
            return self._automatic_exit(
                job_id, "G37", "job_deadline_exceeded", expected_etag=job.etag
            )
        if trigger is None:
            return self._automatic_exit(
                job_id, effort.BEST_EFFORT_GATE, effort.REFUSED_TRIGGER, expected_etag=job.etag
            )
        if choice.action == "source":
            return self._best_effort_source(job, trigger=trigger)
        return self._automatic_exit(
            job_id,
            effort.BEST_EFFORT_GATE,
            choice.reason,
            extra_reasons=(trigger,),
            expected_etag=job.etag,
        )

    def _unplanned_tokens(self, job_id: str) -> tuple[str, ...]:
        """The path B token of a job that holds a record (none for any other job)."""

        if not self._holds_unplanned_record(job_id):
            return ()
        job = self._store.get_job(job_id)
        record = None if job is None else self._verified_unplanned_record(job)
        if record is None:
            raise CandidateCoordinatorError("plan-less dispatch record is invalid")
        return (record.evidence.reason,)

    def _recorded_reason_codes(
        self, route: CandidateRoute, result: CorrectionPipelineResult
    ) -> tuple[str, ...]:
        """The candidate's reason codes, with the soft-guide fact when its route only hints.

        Decisions 384, 397: a masked job's result from a soft-guide route is recorded as such
        on the candidate itself; the label writer reads this record, not a caller's list, so
        no terminal path can name the result ``passed``. B4a: a result that left a reviewed
        edit out because it lies outside the mask records ``out_of_region_dropped`` the same way.
        """

        soft_guide = route.soft_mask and self._has_user_mask(result.job_id)
        facts = (
            # Decision 1050: a path B candidate names its token itself, so no exit, label or
            # accept can read it as a planned result.
            *self._unplanned_tokens(result.job_id),
            *((OUT_OF_REGION_DROPPED,) if result.dropped_edit_ids else ()),
            *((USER_MASK_SOFT_GUIDE,) if soft_guide else ()),
        )
        if not facts:
            return result.reason_codes
        rest = tuple(item for item in result.reason_codes if item not in facts)
        return (*facts, *rest[: 32 - len(facts)])

    def _persist_candidate(
        self,
        route: CandidateRoute,
        ordinal: int,
        result: CorrectionPipelineResult,
    ) -> None:
        # Missing composite evidence is an input failure, not a programming exception.
        if result.composite is not None and (
            result.composite.provenance is None or result.composite.raw_technical_report is None
        ):
            raise ValueError("composite persistence requires provenance and raw technical report")
        candidate = None if result.editor_result is None else result.editor_result.candidate
        raw_artifact_id: str | None = None
        if candidate is not None:
            raw_artifact, _ = self._store.add_artifact(
                result.job_id,
                CorrectionArtifactKind.RAW_CANDIDATE,
                candidate.descriptor.media_type.value,
                candidate.data,
            )
            raw_artifact_id = raw_artifact.artifact_id
        if result.restored_candidate is not None:
            restored = result.restored_candidate
            self._store.add_artifact(
                result.job_id,
                CorrectionArtifactKind.RESTORED_CANDIDATE,
                restored.descriptor.media_type.value,
                restored.data,
            )
        for pass_result in (*result.multipass, *result.edit_rounds):
            pass_candidate = pass_result.final_candidate
            raw = None if pass_result.editor_result is None else pass_result.editor_result.candidate
            if raw is not None:
                self._store.add_artifact(
                    result.job_id,
                    CorrectionArtifactKind.RAW_CANDIDATE,
                    raw.descriptor.media_type.value,
                    raw.data,
                )
            if pass_candidate is not None and pass_result.composite is not None:
                self._store.add_artifact(
                    result.job_id,
                    CorrectionArtifactKind.COMPOSITE_CANDIDATE,
                    pass_candidate.descriptor.media_type.value,
                    pass_candidate.data,
                )
                self._store.add_artifact(
                    result.job_id,
                    CorrectionArtifactKind.SUPPORT_MASK,
                    "image/png",
                    pass_result.composite.support_mask_png,
                )
            elif pass_result.restored_candidate is not None:
                restored = pass_result.restored_candidate
                self._store.add_artifact(
                    result.job_id,
                    CorrectionArtifactKind.RESTORED_CANDIDATE,
                    restored.descriptor.media_type.value,
                    restored.data,
                )
        composite_artifact_id: str | None = None
        support_mask_artifact_id: str | None = None
        reviewed_mask_artifact_id: str | None = None
        dilation_clip_artifact_id: str | None = None
        if result.composite is not None:
            # The composite final is a separate artifact; the raw candidate stays retained.
            composite_artifact, _ = self._store.add_artifact(
                result.job_id,
                CorrectionArtifactKind.COMPOSITE_CANDIDATE,
                result.composite.final.descriptor.media_type.value,
                result.composite.final.data,
            )
            composite_artifact_id = composite_artifact.artifact_id
            # The exact mask is kept so the final can be re-verified from the store alone.
            mask_artifact, _ = self._store.add_artifact(
                result.job_id,
                CorrectionArtifactKind.SUPPORT_MASK,
                "image/png",
                result.composite.support_mask_png,
            )
            support_mask_artifact_id = mask_artifact.artifact_id
            reviewed_mask = result.composite.reviewed_support_mask_png
            if reviewed_mask is not None:
                # Decision 30: the reviewed mask before dilation is kept beside it.
                reviewed_artifact, _ = self._store.add_artifact(
                    result.job_id,
                    CorrectionArtifactKind.SUPPORT_MASK,
                    "image/png",
                    reviewed_mask,
                )
                reviewed_mask_artifact_id = reviewed_artifact.artifact_id
            clip_mask = result.composite.dilation_clip_png
            clip_digest = result.composite.provenance.dilation_clip_sha256
            if clip_mask is not None and clip_digest is not None:
                has_matching_user_mask = any(
                    item.kind is CorrectionArtifactKind.USER_MASK and item.sha256 == clip_digest
                    for item in self._store.artifacts_for_job(result.job_id)
                )
                if not has_matching_user_mask:
                    # R-261: protected-clipped dilation masks are not stored as USER_MASK; keep
                    # them beside the composite support so durable re-verification reproduces it.
                    clip_artifact, _ = self._store.add_artifact(
                        result.job_id,
                        CorrectionArtifactKind.SUPPORT_MASK,
                        "image/png",
                        clip_mask,
                    )
                    dilation_clip_artifact_id = clip_artifact.artifact_id
        summary_bytes = _summary_bytes(
            _result_summary(
                result,
                composite_artifact_id=composite_artifact_id,
                support_mask_artifact_id=support_mask_artifact_id,
                reviewed_support_mask_artifact_id=reviewed_mask_artifact_id,
                dilation_clip_artifact_id=dilation_clip_artifact_id,
            )
        )
        digest = hashlib.sha256(summary_bytes).hexdigest()
        result_artifact, _ = self._store.add_artifact(
            result.job_id,
            CorrectionArtifactKind.FINAL_REPORT,
            "application/json",
            summary_bytes,
        )
        self._store.record_candidate(
            CandidateAttemptRecord(
                job_id=result.job_id,
                ordinal=ordinal,
                service_id=route.service_id,
                pipeline_status=result.status.value,
                result_sha256=digest,
                result_artifact_id=result_artifact.artifact_id,
                raw_candidate_artifact_id=raw_artifact_id,
                reason_codes=self._recorded_reason_codes(route, result),
                production_eligible=route.production_eligible,
                evaluation_only=route.evaluation_only,
                reviewable=_is_reviewable(result),
                created_at=datetime.now(UTC),
            )
        )

    def _has_automatic_global_evidence(
        self,
        route: CandidateRoute,
        ordinal: int,
        result: CorrectionPipelineResult,
        *,
        allow_unverified: bool = False,
    ) -> bool:
        """Allow raw semantic global output only through its durable registered plan."""
        from image_correction.global_edits import approved_global_regions
        from image_correction.reviewed_authorizations import (
            ReviewedAuthorizationError,
            ReviewedExecutionRegistry,
        )

        if (
            self._settings.allow_global_edit is not True
            or result.composite is not None
            or result.relation_envelopes
            or not _has_bound_raw_candidate(result)
            or result.terminal_stage is not PipelineStage.RESULT_GATE
            or result.replay_key.capability_id != route.capability_id
            or result.technical_report is None
            or (not allow_unverified and result.visual_report is None)
            or result.final_decision is None
        ):
            return False
        try:
            job = self._store.get_job(result.job_id)
            if job is None:
                return False
            # The profile rebuilds the stored editor text; without one, only the plain
            # checklist is admitted.
            registry = ReviewedExecutionRegistry(
                self._store,
                config_sha256=result.replay_key.config_sha256,
                resolved=self._resolved,
            )
            authorization = registry.for_job_route(result.job_id, route.service_id)
            if authorization is None or authorization.actor_id != job.actor_id:
                return False
            support = authorization.support_request
            plan = support.reviewed_plan
            evidence = support.evidence
            ids = approved_global_regions(
                plan.plan,
                request_permission=support.policy.allow_global_edit,
                deployment_permission=self._settings.allow_global_edit,
                attested_global_removal=support.policy.attested_global_removal,
                attested_requirement_ids=authorization.audit_context.attested_requirement_ids,
            )
            if (
                not ids
                or any(region.kind.value != "global" for region in plan.plan.regions)
                or support.policy.preservation_mode != "semantic"
                or evidence is None
                or evidence.approved_global_region_ids != ids
                or authorization.capability_id != route.capability_id
                or result.replay_key.plan_sha256 != plan.provenance.plan_sha256
                or result.replay_key.source_sha256 != plan.provenance.source_sha256
            ):
                return False
            technical = result.technical_report
            visual = result.visual_report
            decision = result.final_decision
            assert result.editor_result is not None and result.editor_result.candidate is not None
            raw_candidate = result.editor_result.candidate
            candidate = result.final_candidate
            assert candidate is not None
            if (
                technical.outcome is not TechnicalOutcome.PASSED
                or technical.source_sha256 != support.reviewed_plan.provenance.source_sha256
                or technical.candidate_sha256 != candidate.descriptor.sha256
                or (
                    visual is not None
                    and (
                        visual.provenance.source_sha256 != technical.source_sha256
                        or visual.provenance.candidate_sha256 != technical.candidate_sha256
                        or (not allow_unverified and not visual.provenance.is_trusted_verifier)
                    )
                )
                or decision.status
                is not (
                    FinalResultStatus.NEEDS_REVIEW
                    if allow_unverified
                    else FinalResultStatus.PASSED_AUTOMATED_CHECKS
                )
                or (not allow_unverified and not decision.trusted_visual_evidence)
                or decision.candidate_retained_sha256 != candidate.descriptor.sha256
            ):
                return False
            # Reapply the unchanged mandatory coverage/preservation gate to the
            # registry's frozen goals, rather than trusting a success-shaped status.
            from image_correction.result_gate import (
                BLOCK_OPTIONAL_CHECKS,
                CandidateExecutionStatus,
                ResultGateInput,
                apply_result_gate,
            )
            from image_correction.structural_verification import GlobalStructurePixelInput
            from image_correction.support_assembly import _preservation_bindings
            from image_correction.verification_contracts import FrozenRequirement

            _, goals, _ = _preservation_bindings(plan.plan)
            # R-028 (decision 512): the recorded pixel report is measured again from the stored
            # source and the stored raw candidate (a record is never trusted for its numbers) and
            # re-gated against the thresholds of THIS deployment, never against any carried by the
            # record. ``structure_verified`` passes nothing without a report; the unverified-only
            # policy replays one if present.
            recorded = decision.structural_verification
            pixel_report = None if recorded is None else recorded.pixel
            pixels = None
            if pixel_report is not None:
                if self._settings.global_structure is None:
                    return False
                sources = self._artifact_bytes(result.job_id, CorrectionArtifactKind.SOURCE_IMAGE)
                if (
                    len(sources) != 1
                    or sources[0][0] != technical.source_sha256
                    or measure_global_structure(
                        sources[0][1], candidate.data, self._settings.global_structure
                    )
                    != pixel_report
                ):
                    return False
                pixels = GlobalStructurePixelInput(
                    parameters=self._settings.global_structure,
                    report=pixel_report,
                    # The pipeline gated with the same profile mode; a different mode re-gates to
                    # a different decision and the replay refuses it.
                    decides=self._settings.automatic_global_pass == "structure_verified",
                )
            elif self._settings.automatic_global_pass == "structure_verified":
                return False
            fresh = apply_result_gate(
                ResultGateInput(
                    execution_status=CandidateExecutionStatus.READY,
                    requirements=tuple(
                        FrozenRequirement(requirement_id=item.id, mandatory=True)
                        for item in plan.plan.requirements
                    ),
                    preservation_goals=goals,
                    preservation_mode="semantic",
                    # Every production item is mandatory, so the policy cannot change this
                    # re-gate; an advisory pass therefore never re-gates equal (fail closed).
                    optional_policy=BLOCK_OPTIONAL_CHECKS,
                    require_global_structure=True,
                    global_structure_pixels=pixels,
                    technical_report=technical,
                    visual_report=visual,
                )
            )
            if fresh != decision:
                return False
            records = [
                item
                for item in self._store.candidates_for_job(result.job_id)
                if item.ordinal == ordinal
            ]
            if len(records) != 1:
                return False
            record = records[0]
            if record.raw_candidate_artifact_id is None:
                return False
            raw = self._store.read_artifact(record.raw_candidate_artifact_id)
            report = self._store.read_artifact(record.result_artifact_id)
            expected = json.dumps(
                _result_summary(result, composite_artifact_id=None),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
            return (
                raw == raw_candidate.data
                and (
                    result.restored_candidate is None
                    or (candidate.descriptor.sha256, candidate.data)
                    in self._artifact_bytes(
                        result.job_id, CorrectionArtifactKind.RESTORED_CANDIDATE
                    )
                )
                and report == expected
                and hashlib.sha256(report).hexdigest() == record.result_sha256
                and record.service_id == route.service_id
                and record.pipeline_status == result.status.value
                and record.reason_codes == result.reason_codes
                and record.production_eligible == route.production_eligible
                and record.evaluation_only == route.evaluation_only
                and record.reviewable
            )
        except (
            ReviewedAuthorizationError,
            CorrectionJobStoreError,
            ValueError,
            TypeError,
            OSError,
        ):
            return False

    def _has_automatic_composite_evidence(
        self, route: CandidateRoute, ordinal: int, result: CorrectionPipelineResult
    ) -> bool:
        """Bind existing decoded-pixel verification and final checks to durable artifacts."""

        composite = result.composite
        technical = result.technical_report
        visual = result.visual_report
        decision = result.final_decision
        if (
            composite is None
            or route.preservation_strategy is not PreservationStrategyName.DETERMINISTIC_COMPOSITE
            or result.preservation_strategy is not PreservationStrategyName.DETERMINISTIC_COMPOSITE
            or not _has_bound_raw_candidate(result)
            or result.replay_key.capability_id != route.capability_id
            or result.terminal_stage is not PipelineStage.RESULT_GATE
            or technical is None
            or visual is None
            or decision is None
        ):
            return False
        provenance = composite.provenance
        metrics = technical.pixel_metrics
        # Decision 301d: a chain's whole check measures the final against the original
        # source over the union of every pass support, and every pass composite is exact.
        chained = result.chained_support is not None
        support_pixels = _chain_support_pixels(result) if chained else provenance.support_pixels
        visual_source = result.replay_key.source_sha256 if chained else provenance.source_sha256
        # Safety-bound: legacy/defaulted zeros alone are not a measured verification record.
        if (
            (chained and result.chained_support != "whole")
            or support_pixels is None
            or provenance.outcome != "composited"
            or provenance.verification_schema != COMPOSITE_VERIFICATION_SCHEMA
            or provenance.outside_mismatch_pixels != 0
            or provenance.core_mismatch_pixels != 0
            or provenance.band_out_of_range_pixels != 0
            or provenance.editor_outside_preservation_claimed is not False
            or metrics is None
            or metrics.support_pixels != support_pixels
            or metrics.outside_support_changed_pixels != 0
            or technical.outcome is not TechnicalOutcome.PASSED
            or {check.check_id for check in technical.checks} != set(TechnicalCheckId)
            or any(
                check.status in {TechnicalCheckStatus.FAILED, TechnicalCheckStatus.UNVERIFIABLE}
                for check in technical.checks
            )
            or visual.provenance.source_sha256 != visual_source
            or visual.provenance.candidate_sha256 != provenance.final_sha256
            or not visual.provenance.is_trusted_verifier
            or not decision.trusted_visual_evidence
            or decision.status is not FinalResultStatus.PASSED_AUTOMATED_CHECKS
            or decision.independent_visual_evidence != visual.provenance.is_independent_from_planner
        ):
            return False
        try:
            records = [
                item
                for item in self._store.candidates_for_job(result.job_id)
                if item.ordinal == ordinal
            ]
            if len(records) != 1:
                return False
            record = records[0]
            if (
                record.service_id != route.service_id
                or record.pipeline_status != result.status.value
                or record.reason_codes != result.reason_codes
                or record.production_eligible != route.production_eligible
                or record.evaluation_only != route.evaluation_only
                or not record.reviewable
            ):
                return False
            return self._has_durable_composite_integrity(record, expected_result=result)
        except (CorrectionJobStoreError, ValueError, TypeError, OSError):
            return False

    def _has_durable_composite_integrity(
        self,
        record: CandidateAttemptRecord,
        *,
        expected_result: CorrectionPipelineResult | None = None,
    ) -> bool:
        """Require hash-bound persisted provenance and bytes, independently of visual quality."""

        try:
            artifacts = {
                item.artifact_id: item for item in self._store.artifacts_for_job(record.job_id)
            }

            def bound(artifact_id: object, kind: CorrectionArtifactKind, digest: str) -> bool:
                artifact = artifacts.get(artifact_id) if isinstance(artifact_id, str) else None
                return (
                    artifact is not None
                    and artifact.job_id == record.job_id
                    and artifact.kind is kind
                    and artifact.sha256 == digest
                    and hashlib.sha256(self._store.read_artifact(artifact.artifact_id)).hexdigest()
                    == digest
                )

            if not bound(
                record.result_artifact_id, CorrectionArtifactKind.FINAL_REPORT, record.result_sha256
            ):
                return False
            report = self._store.read_artifact(record.result_artifact_id)
            if hashlib.sha256(report).hexdigest() != record.result_sha256:
                return False
            summary = loads_bounded(report, max_depth=MAX_STORED_JSON_DEPTH)
            stored = summary.get("composite") if isinstance(summary, dict) else None
            if not isinstance(stored, dict):
                return False
            if (
                summary.get("job_id") != record.job_id
                or summary.get("preservation_strategy")
                != PreservationStrategyName.DETERMINISTIC_COMPOSITE.value
            ):
                return False
            provenance = CompositeProvenance.model_validate(stored.get("provenance"))
            final_id = stored.get("artifact_id")
            mask_id = stored.get("support_mask_artifact_id")
            reviewed_id = stored.get("reviewed_support_mask_artifact_id")
            clip_id = stored.get("dilation_clip_artifact_id")
            # The composite, its restore record, the replay and the request must agree.
            if (
                self._store._bound_delivery(
                    summary,
                    artifacts.get(record.raw_candidate_artifact_id or ""),
                    artifacts,
                    artifacts.get(final_id) if isinstance(final_id, str) else None,
                )
                is None
            ):
                return False
            # The stored bytes, not a parsed copy: a summary holds tuples (``asdict``) that
            # only the canonical JSON encoding makes comparable with the stored report.
            if expected_result is not None and report != _summary_bytes(
                _result_summary(
                    expected_result,
                    composite_artifact_id=final_id,
                    support_mask_artifact_id=mask_id,
                    reviewed_support_mask_artifact_id=reviewed_id,
                    dilation_clip_artifact_id=clip_id,
                )
            ):
                return False
            source_kind = CorrectionArtifactKind.SOURCE_IMAGE
            if "chained_support" in summary:
                # Decision 301d: the composite source is the previous pass's stored
                # composite final; the stored chain must link it back to the original.
                origin = _stored_chain_origin(summary, provenance)
                originals = [
                    item
                    for item in artifacts.values()
                    if item.kind is CorrectionArtifactKind.SOURCE_IMAGE and item.sha256 == origin
                ]
                if (
                    origin is None
                    or len(originals) != 1
                    or not bound(originals[0].artifact_id, source_kind, origin)
                ):
                    return False
                source_kind = CorrectionArtifactKind.COMPOSITE_CANDIDATE
            sources = [
                item
                for item in artifacts.values()
                if item.kind is source_kind and item.sha256 == provenance.source_sha256
            ]
            return (
                len(sources) == 1
                and bound(sources[0].artifact_id, source_kind, provenance.source_sha256)
                and bound(
                    record.raw_candidate_artifact_id,
                    CorrectionArtifactKind.RAW_CANDIDATE,
                    provenance.raw_candidate_sha256,
                )
                and bound(
                    final_id, CorrectionArtifactKind.COMPOSITE_CANDIDATE, provenance.final_sha256
                )
                and bound(
                    mask_id, CorrectionArtifactKind.SUPPORT_MASK, provenance.support_mask_sha256
                )
                and (
                    reviewed_id is None
                    if provenance.reviewed_support_mask_sha256 is None
                    else bound(
                        reviewed_id,
                        CorrectionArtifactKind.SUPPORT_MASK,
                        provenance.reviewed_support_mask_sha256,
                    )
                )
                and (
                    clip_id is None
                    if provenance.dilation_clip_sha256 is None
                    else (
                        bound(
                            clip_id,
                            CorrectionArtifactKind.SUPPORT_MASK,
                            provenance.dilation_clip_sha256,
                        )
                        if clip_id is not None
                        else any(
                            bound(
                                item.artifact_id,
                                CorrectionArtifactKind.USER_MASK,
                                provenance.dilation_clip_sha256,
                            )
                            for item in artifacts.values()
                        )
                    )
                )
            )
        except JsonDepthError:
            raise CandidateCoordinatorError(COMPOSITE_EVIDENCE_UNBOUND) from None
        except (CorrectionJobStoreError, ValueError, TypeError, OSError):
            return False

    def _persist_unsupported_skip(
        self,
        job_id: str,
        route: CandidateRoute,
        ordinal: int,
        *,
        ineligibility: Mapping[str, object] | None = None,
    ) -> None:
        """Record a confirmed pre-call skip with explicit zero-call accounting."""

        summary: dict[str, object] = {
            "job_id": job_id,
            "service_id": route.service_id,
            "capability_id": route.capability_id,
            "status": PipelineStatus.UNSUPPORTED.value,
            "reason_codes": ["candidate_route_unsupported"],
            "editor_logical_calls": 0,
            "editor_transport_attempts": 0,
            "candidate": None,
        }
        if ineligibility is not None:
            # The skip binds the facts it was decided from; it is recomputed, never read.
            summary["route_ineligibility"] = dict(ineligibility)
        summary_bytes = json.dumps(summary, sort_keys=True, separators=(",", ":")).encode("utf-8")
        artifact, _ = self._store.add_artifact(
            job_id,
            CorrectionArtifactKind.FINAL_REPORT,
            "application/json",
            summary_bytes,
        )
        self._store.record_candidate(
            CandidateAttemptRecord(
                job_id=job_id,
                ordinal=ordinal,
                service_id=route.service_id,
                pipeline_status=PipelineStatus.UNSUPPORTED.value,
                result_sha256=hashlib.sha256(summary_bytes).hexdigest(),
                result_artifact_id=artifact.artifact_id,
                raw_candidate_artifact_id=None,
                reason_codes=("candidate_route_unsupported",),
                production_eligible=route.production_eligible,
                evaluation_only=route.evaluation_only,
                reviewable=False,
                created_at=datetime.now(UTC),
            )
        )

    def _cancelled_in_store(self, job_id: str) -> bool:
        job = self._store.get_job(job_id)
        return job is None or job.cancel_requested or job.deadline_expired

    async def _cleanup_route(self, route: CandidateRoute, job_id: str) -> bool:
        started = time.monotonic()
        try:
            await run_non_abandonable_thread(
                route.cancel_and_cleanup,
                job_id,
            )
        except Exception:
            return False
        return time.monotonic() - started <= self._settings.shutdown_timeout_seconds


def candidate_settings_from_runtime(resolved: object) -> CandidateCoordinatorSettings:
    """Map the PM-owned validated runtime settings without hidden defaults."""

    from image_correction.config import ResolvedRuntimeSettings

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise TypeError("resolved settings are invalid")
    correction = resolved.settings.correction
    if correction is None:
        raise ValueError("correction runtime is not configured")
    service = correction.service
    cloud = correction.cloud_budget
    gemini_editor = resolved.settings.editor.gemini
    openai_image = (
        resolved.settings.openai_image
        if any(
            resolved.settings.editor.services[service_id].protocol == "openai_image_api"
            for service_id in correction.candidate_policy.route_chain
        )
        else None
    )
    from image_correction.count_source import relative_count_method
    from image_correction.count_source_counter import source_concept_basis

    block = resolved.settings.count_verification
    if block is None:
        raise ValueError("count_verification is not configured")
    attest = block.use == "attest"
    qualification = None
    source_counter = None
    if attest:
        # Verified again at composition: the report may have changed since load (R-073).
        from image_correction.count_qualification import CountQualificationError, verified_route
        from image_correction.count_source_counter import source_counter_identity

        try:
            qualification = verified_route(resolved.settings, resolved.project_paths)
            source_counter = source_counter_identity(resolved.settings)
        except CountQualificationError as error:
            raise ValueError(f"count_verified qualification is refused: {error}") from error
    return CandidateCoordinatorSettings(
        policy_mode=CandidatePolicyMode(correction.candidate_policy.mode),
        ordered_service_ids=correction.candidate_policy.route_chain,
        review_mode=CandidateReviewMode(correction.review.mode),
        max_concurrent_jobs=service.max_concurrent_jobs,
        max_queue_jobs=service.max_queue_jobs,
        support_timeout_seconds=service.support_timeout_seconds,
        candidate_timeout_seconds=service.candidate_timeout_seconds,
        shutdown_timeout_seconds=service.cleanup_timeout_seconds,
        max_editor_logical_calls=cloud.max_editor_logical_calls,
        # Counted attempts of the paid editor transport: 1 + the Gemini editor's
        # ``transport_retries``; routes without a counted retry mechanism only require >= 1.
        # An OpenAI image route is alone in its chain and counts its own retries.
        max_safe_transport_attempts=(
            1 + openai_image.max_retries
            if openai_image is not None
            else 1 + gemini_editor.transport_retries
            if gemini_editor is not None
            else 1
        ),
        # Safety-bound: an ambiguous paid call is never re-sent (it could pay twice).
        retry_ambiguous_outcomes=False,
        gpu_ids=resolved.settings.execution.gpu_ids,
        max_gpu_workers=resolved.settings.execution.max_gpu_workers,
        allow_global_edit=resolved.settings.policy.allow_global_edit,
        best_effort_edit=correction.best_effort_edit.enabled,
        planning_dispatch_after_open_questions=correction.planning_dispatch.after_open_questions,
        planning_dispatch_unplanned_with_user_scope=(
            correction.planning_dispatch.unplanned_with_user_scope
        ),
        planning_dispatch_generation_keys=enabled_generation_keys(correction.planning_dispatch),
        planning_dispatch_extension_keys=enabled_extension_keys(correction.planning_dispatch),
        automatic_global_pass=correction.review.automatic_global_pass,
        global_structure=correction.global_structure,
        automatic_count_pass="count_verified" if attest else None,
        count_route=block.route,
        editor_placed_count=block.enforcement.editor_placed_add,
        # Safety-bound: no automatic ADD configured means no replan (decision 287a).
        placement_fallback=(
            "primary_only"
            if correction.review.automatic_add is None
            else correction.review.automatic_add.placement_fallback
        ),
        relative_count_method=relative_count_method(block),
        count_qualification=qualification,
        source_counter=source_counter,
        source_concept_basis=source_concept_basis(resolved.settings),
        placement_verification=(
            None
            if correction.review.automatic_add is None
            else _placement_verification_policy(correction.review.automatic_add)
        ),
    )


def _placement_verification_policy(
    automatic_add: Any,
) -> PlacementVerificationPolicy:
    """The decision-502 profile value as the coordinator's frozen policy."""

    from image_correction.placement_verification import (
        ListedVerifier,
        PlacementVerificationPolicy,
    )

    block = automatic_add.post_edit_verification
    return PlacementVerificationPolicy(
        pass_policy=block.pass_policy,
        verifiers=tuple(
            ListedVerifier(provider_id=item.provider_id, model_id=item.model_id)
            for item in block.verifiers
        ),
        not_applicable_kinds=frozenset(block.not_applicable_kinds),
    )


def candidate_routes_from_runtime(
    resolved: object,
    callbacks: Mapping[str, CandidateRouteCallbacks],
) -> tuple[CandidateRoute, ...]:
    """Bind exact configured eligibility/resource domains to real callbacks."""

    from image_correction.config import (
        EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES,
        ResolvedRuntimeSettings,
    )

    if not isinstance(resolved, ResolvedRuntimeSettings):
        raise TypeError("resolved settings are invalid")
    correction = resolved.settings.correction
    if correction is None:
        raise ValueError("correction runtime is not configured")
    ordered = correction.candidate_policy.route_chain
    if set(callbacks) != set(ordered):
        raise ValueError("candidate callbacks must cover exactly the configured routes")
    routes: list[CandidateRoute] = []
    for service_id in ordered:
        selected = resolved.settings.editor.services[service_id]
        if selected.protocol not in {
            "project_editor_v1",
            "gemini_interactions",
            "openai_images_edit",
            "openai_image_api",
        }:
            raise ValueError("editor route lacks a destination-specific reviewed adapter")
        if selected.protocol == "gemini_interactions" and (
            selected.production_eligible or not selected.evaluation_only
        ):
            raise ValueError("Gemini candidate route is evaluation-only")
        if selected.protocol == "openai_image_api":
            block = resolved.settings.openai_image
            if block is None or not (block.mode == "qualified" or selected.evaluation_only):
                raise ValueError("an unqualified OpenAI image route is evaluation-only")
        if selected.protocol == "openai_images_edit":
            images = resolved.settings.editor.openai_images_for_route(service_id)
            if images is None:
                raise ValueError("Images Edit candidate route lacks its endpoint settings")
            if images.data_boundary in EVALUATION_ONLY_IMAGES_DATA_BOUNDARIES and (
                selected.production_eligible or not selected.evaluation_only
            ):
                raise ValueError("third-party Images Edit candidate route is evaluation-only")
            if selected.production_eligible and (
                images.production_qualification != "live_endpoint"
            ):
                raise ValueError("production Images Edit route lacks live qualification")
        callback = callbacks[service_id]
        routes.append(
            CandidateRoute(
                service_id=service_id,
                capability_id=callback.capability_id,
                production_eligible=selected.production_eligible,
                evaluation_only=selected.evaluation_only,
                resource_domain=selected.resource_domain,
                preservation_strategy=PreservationStrategyName(
                    correction.preservation[service_id].strategy
                ),
                supports=callback.supports,
                execute=callback.execute,
                cancel_and_cleanup=callback.cancel_and_cleanup,
                supports_pixel_exact=callback.supports_pixel_exact,
                mask_free=callback.mask_free,
                soft_mask=callback.soft_mask,
                cloud_boundary=resolved.settings.editor.route_uses_cloud_boundary(service_id),
                editor_placed_only=resolved.settings.route_serves_editor_placed_only(service_id),
                single_dispatch=callback.single_dispatch,
                unplanned_prompt_fits=callback.unplanned_prompt_fits,
                unplanned_references_fit=callback.unplanned_references_fit,
            )
        )
    return tuple(routes)


def _carries_plan_only_references(inputs: UnplannedInputs) -> bool:
    """Whether the request holds a reference only a plan can place (it is never dropped).

    Explicit and bundled references say nothing about their own use. The caller decides on user
    references, and on the two text inputs of ``unsent_request_inputs``, which stop the job
    unless ``carry_unsent_inputs`` is on.
    """

    request = inputs.request
    return (
        bool(request.explicit_reference_ids)
        or getattr(request, "reference_bundle", None) is not None
    )


def _is_unplanned_route(route: CandidateRoute, record: UnplannedDispatchRecord) -> bool:
    """Whether this is the admitted route, still able to run the record's scope."""

    descriptor = record.descriptor
    return (
        route.service_id == descriptor.route_id
        and route.capability_id == descriptor.capability_id
        and route.production_eligible
        and not route.evaluation_only
        and not route.editor_placed_only
        and (
            route.preservation_strategy is not PreservationStrategyName.DETERMINISTIC_COMPOSITE
            if descriptor.scope != SCOPE_USER_MASK
            else not route.mask_free
        )
    )


def read_unplanned_record(
    store: CorrectionJobStore, job: DurableCorrectionJob
) -> UnplannedDispatchRecord | None:
    """The job's one stored path B record when it re-verifies, else ``None`` (fail closed).

    Read afresh on every call: the coordinator calls it before the run, the route at its start and
    again right before sending. The stored request, source and mask must still hash to the job's
    own request digest, and the descriptor rebuilt from them must equal the recorded one, so a
    swapped, added, altered or unreadable input, or a second record, refuses. So does a request
    that is not a typed edit job (decision 1060), whichever build queued it.
    """

    found: dict[CorrectionArtifactKind, list[bytes]] = {}
    try:
        for item in store.artifacts_for_job(job.job_id):
            if item.kind in _UNPLANNED_BOUND_KINDS:
                found.setdefault(item.kind, []).append(store.read_artifact(item.artifact_id))
        (payload,) = found[CorrectionArtifactKind.UNPLANNED_DISPATCH]
        (request_bytes,) = found[CorrectionArtifactKind.REQUEST]
        (source,) = found[CorrectionArtifactKind.SOURCE_IMAGE]
        masks = found.get(CorrectionArtifactKind.USER_MASK, [])
        if len(masks) > 1 or CorrectionArtifactKind.REFERENCE_BUNDLE in found:
            return None
        mask = masks[0] if masks else None
        if (
            correction_request_digest(request_bytes, source, b"", b"" if mask is None else mask)
            != job.request_sha256
        ):
            return None
        record = validate_json_bounded(
            UnplannedDispatchRecord, payload, max_depth=MAX_STORED_JSON_DEPTH
        )
        raw = loads_bounded(request_bytes, max_depth=MAX_STORED_JSON_DEPTH)
        if not isinstance(raw, dict):
            return None
        request = (
            CorrectionRequestV06.model_validate(raw)
            if raw.get("schema_version") == "0.6"
            else CorrectionRequest.model_validate(raw)
        )
    except (CorrectionJobStoreError, KeyError, TypeError, ValueError, OSError):
        return None
    if not request.edit_instruction:
        return None
    # A generation leg's scope and references are read from its own digest-bound metadata again,
    # and its stored reference images must be exactly the declared ones.
    metadata = request.upstream_metadata
    leg_scope = generation_scope(job.job_id, metadata)
    if GENERATION_JOB_METADATA_KEY in metadata and (
        leg_scope is None or (leg_scope == SCOPE_USER_MASK) != (mask is not None)
    ):
        return None
    try:
        references = generation_references(job.job_id, metadata)
        planner_stop = generation_planner_stop(job.job_id, metadata)
    except ValueError:
        return None
    stored = sorted(
        hashlib.sha256(data).hexdigest()
        for data in found.get(CorrectionArtifactKind.USER_REFERENCE_IMAGE, [])
    )
    if stored != sorted(item.sha256 for item in references):
        return None
    matches = unplanned_record_matches(
        record,
        request_sha256=job.request_sha256,
        source=source,
        instruction=request.original_prompt,
        user_mask=mask,
        global_grant=request.policy.allow_global_edit,
        policy_sha256=policy_sha256(request.policy),
        # The caller compares the route and capability with the ones it is about to run.
        route_id=record.descriptor.route_id,
        capability_id=record.descriptor.capability_id,
        leg_scope=leg_scope,
        references=references,
        unsent_inputs=unsent_request_inputs(request.enhanced_prompt, request.user_selections),
        planner_stop=planner_stop,
    )
    return record if matches else None


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for key, value in pairs:
        if key in values:
            raise ValueError("duplicate authorization key")
        values[key] = value
    return values


def _automatic_unsupported_reason(*, editor_placed: bool) -> str:
    """The G34 reason of a chain no route can serve; the operator mint refuses the same."""

    return EDITOR_PLACED_ROUTE_MASK_BOUND if editor_placed else CANDIDATE_ROUTE_UNSUPPORTED


def _is_eligibility_refusal(result: CorrectionPipelineResult) -> bool:
    return (
        result.status is PipelineStatus.UNSUPPORTED
        and result.terminal_stage is PipelineStage.SUPPORT
        and result.editor_result is None
        and bool(result.reason_codes)
        and set(result.reason_codes) <= ROUTE_ELIGIBILITY_REFUSALS
    )


@dataclass(frozen=True, slots=True)
class _FinalCountPlan:
    """The stored final-count obligations of one passing result (``_final_count_plan``)."""

    decision_candidate_sha256: str
    visual: VerificationReport
    chained: bool
    requirements: tuple[Any, ...]
    evidence: Any
    bindings: Mapping[str, CountBinding]
    texts: Mapping[str, str]
    relatives: Mapping[str, str]
    bound: Mapping[str, tuple[str, ...]]
    references: Mapping[str, int | None]
    removals: frozenset[str]
    removal_texts: Mapping[str, str]
    # The digest-bound checked readings of the authorization (None: no carrier, so no count is
    # read from words) and the planner's language tags of the prompt they were read from.
    readings: Mapping[str, FieldCountReading] | None = None
    languages: tuple[str, ...] = ()
    inapplicable: frozenset[str] = frozenset()


def _frozen_count_inapplicable(
    result: CorrectionPipelineResult,
    visual: VerificationReport,
    reviewed: Mapping[str, Any],
    *,
    chained: bool,
) -> frozenset[str] | None:
    """Bind N/A answers to the same reviewed plan, source, and complete frozen coverage."""

    checks = {check.requirement_id: check for check in visual.payload.checks}
    answered_na = {
        key for key, check in checks.items() if check.status is RequirementStatus.NOT_APPLICABLE
    }
    if not answered_na:
        return frozenset()
    frozen = result.frozen_registries
    if frozen is None:
        return None
    plan, provenance = reviewed["plan"], reviewed["provenance"]
    plan_sha256 = hashlib.sha256(
        json.dumps(
            plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    ).hexdigest()
    key = result.replay_key
    planned = [item["id"] for item in plan["requirements"]]
    frozen_ids = {item.requirement_id for item in frozen.requirements}
    closed = {item.requirement_id for item in frozen.requirements if not item.applicable}
    open_ids = {item.requirement_id for item in frozen.requirements if item.placer_not_applicable}
    preservation_ids = {item.preservation_id for item in visual.payload.preservation_checks}
    if (
        provenance["reviewed"] is not True
        or provenance["frozen"] is not True
        or not plan_sha256 == provenance["plan_sha256"] == key.plan_sha256
        or not visual.provenance.source_sha256 == provenance["source_sha256"] == key.source_sha256
        or len(planned) != len(frozen_ids)
        or len(frozen.requirements) != len(frozen_ids)
        or len(visual.payload.checks) != len(checks)
        or set(planned) != frozen_ids
        or checks.keys() != frozen_ids
        or len(preservation_ids) != len(visual.payload.preservation_checks)
        or preservation_ids != {goal.preservation_id for goal in frozen.preservation_goals}
        or not closed <= answered_na
        or not answered_na <= closed | (set() if chained else open_ids)
        or any(checks[identifier].count is not None for identifier in closed)
    ):
        return None
    # An open placer answer never consumes the exemption; decision 502 handles it separately.
    return frozenset(closed)


def _answered_open_not_applicable(result: CorrectionPipelineResult) -> bool:
    """Whether the final report gave ``not_applicable`` to a row the placer left open.

    Such a verdict is coverage for the result gate, never an acceptance: only the placement
    judge (decision 502) may count it, so a pass holding one needs a verified judgement.
    """

    frozen, visual = result.frozen_registries, result.visual_report
    if frozen is None or visual is None:
        return False
    open_ids = {item.requirement_id for item in frozen.requirements if item.placer_not_applicable}
    return any(
        check.requirement_id in open_ids and check.status is RequirementStatus.NOT_APPLICABLE
        for check in visual.payload.checks
    )


def _whole_verified_chain(result: CorrectionPipelineResult) -> bool:
    """Decision 303a: whether a chain's count may be read from its own visual report.

    Only a batched chain qualifies, and only when that report is its final whole verification
    against the original source S0, every whole entry passed, and every pass passed (a failed
    pass only when the next round of its own pass re-edited it, 282c). A legacy multipass, a
    pass-level result and a partial chain never qualify, so a pass verification never counts.
    """

    finals = result.multipass_final_verifications
    visual = result.visual_report
    if (
        result.chained_support != "whole"
        or not result.multipass_whole_verified
        or not finals
        or len(finals) != len(result.multipass)
        or visual is None
        or visual != finals[-1].visual_report
        or visual.provenance.source_sha256 != result.replay_key.source_sha256
        or any(
            item.chained_support != "whole"
            or item.status is not PipelineStatus.PASSED_AUTOMATED_CHECKS
            for item in finals
        )
    ):
        return False
    return all(
        item.chained_support == "pass"
        and (item.status is PipelineStatus.PASSED_AUTOMATED_CHECKS or _re_edited(item, later))
        for item, later in zip(result.multipass, (*result.multipass[1:], None), strict=True)
    )


def _is_reviewable(result: CorrectionPipelineResult) -> bool:
    editor = result.editor_result
    technical = result.technical_report
    return (
        result.status
        in {
            PipelineStatus.PASSED_AUTOMATED_CHECKS,
            PipelineStatus.COMPLETED_UNVERIFIED,
            PipelineStatus.NEEDS_REVIEW,
            PipelineStatus.NOT_COMPLETED,
        }
        and editor is not None
        and editor.candidate is not None
        and technical is not None
        # Decision 291a: an editor-placed candidate is clean except for its exterior, which
        # no mask can prove; its result gate already decided how that limit ends.
        and (
            technical.outcome is TechnicalOutcome.PASSED
            or is_editor_placed_shape(technical)
            or (
                result.keep_unchanged is not None
                and result.keep_unchanged.edit_restored_away
                and is_source_reuse_shape(technical)
            )
        )
        and (result.status is not PipelineStatus.NOT_COMPLETED or _has_bound_raw_candidate(result))
    )


_SAFE_TECHNICAL_REJECTIONS = frozenset({TechnicalCheckId.SOURCE_REUSE})


def _has_bound_raw_candidate(result: CorrectionPipelineResult) -> bool:
    """Require the retained raw candidate and, if composited, the final bound to it."""

    editor = result.editor_result
    if editor is None or editor.status is not EditorResultStatus.COMPLETED:
        return False
    candidate = editor.candidate
    provenance = editor.provenance
    technical = result.technical_report
    decision = result.final_decision
    if candidate is None:
        return False
    composite = result.composite
    final = result.final_candidate
    if final is None:
        return False
    delivered_sha256 = final.descriptor.sha256
    # Decision 301d: a chained pass composites onto the previous candidate, its compiled
    # source; the chain validator binds that candidate back to the original source.
    composite_source = (
        result.replay_key.source_sha256
        if result.chained_support is None
        else None
        if result.compiled_instruction is None
        else result.compiled_instruction.images[0].descriptor.sha256
    )
    if composite is not None and (
        composite.provenance.raw_candidate_sha256 != candidate.descriptor.sha256
        or composite.provenance.source_sha256 != composite_source
        or composite.raw_technical_report.candidate_sha256 != candidate.descriptor.sha256
    ):
        return False
    return (
        candidate is not None
        and provenance is not None
        and technical is not None
        and decision is not None
        and result.replay_key.capability_id == editor.capability_id
        and provenance.capability_id == editor.capability_id
        and provenance.request_id == editor.request_id
        and provenance.raw_candidate_image_id == candidate.descriptor.image_id
        and provenance.raw_candidate_sha256 == candidate.descriptor.sha256
        and provenance.raw_candidate_byte_count == len(candidate.data)
        and provenance.raw_candidate_retained
        # A chained pass report compares with its pass source, so only a chain's whole
        # verification against the original source binds a chained candidate.
        and technical.source_sha256 == result.replay_key.source_sha256
        and technical.candidate_sha256 == delivered_sha256
        and decision.candidate_retained_sha256 == delivered_sha256
        # The round loop may append its named skip codes to the result after the gate decided;
        # they are annotations, not gate output, so only they are set aside (fail closed).
        and decision.reason_codes == without_round_annotations(result.reason_codes)
    )


def _is_composite_failed_raw(result: CorrectionPipelineResult, route: CandidateRoute) -> bool:
    """A composite route whose composite failed while its raw editor candidate verified.

    Safety-bound: only a single-attempt result qualifies (no chain or round carries a second
    candidate), the raw bytes must be retained and bound to the editor's provenance, and the
    raw technical report must not have failed (identity, size, digest, decoding) for exactly
    those bytes against the request source. Quality drift of the raw is expected on a
    composite route and is not a reason to withhold it. Anything else keeps its refusal.
    """

    editor = result.editor_result
    technical = result.technical_report
    if (
        result.status is not PipelineStatus.FAILED
        or result.terminal_stage is not PipelineStage.TECHNICAL_VERIFY
        or result.composite is not None
        or result.multipass
        or result.edit_rounds
        or not result.reason_codes
        or route.preservation_strategy is not PreservationStrategyName.DETERMINISTIC_COMPOSITE
        or editor is None
        or editor.status is not EditorResultStatus.COMPLETED
        or editor.capability_id != route.capability_id
        or editor.candidate is None
        or editor.provenance is None
        or technical is None
    ):
        return False
    candidate = editor.candidate
    provenance = editor.provenance
    return (
        technical.outcome is not TechnicalOutcome.FAILED
        and technical.source_sha256 == result.replay_key.source_sha256
        and technical.candidate_sha256 == candidate.descriptor.sha256
        and result.replay_key.capability_id == editor.capability_id
        and provenance.raw_candidate_retained
        and provenance.raw_candidate_sha256 == candidate.descriptor.sha256
        and provenance.raw_candidate_byte_count == len(candidate.data)
    )


def _chain_support_pixels(result: CorrectionPipelineResult) -> int | None:
    """The union support area of a chain's passes; None unless every pass is exact (301d)."""

    final = None if result.composite is None else result.composite.final
    masks: list[bytes] = []
    for item in result.multipass:
        composite = item.composite
        if (
            composite is None
            or composite.provenance.outcome != "composited"
            or composite.provenance.verification_schema != COMPOSITE_VERIFICATION_SCHEMA
            or composite.provenance.outside_mismatch_pixels != 0
            or composite.provenance.core_mismatch_pixels != 0
            or composite.provenance.band_out_of_range_pixels != 0
            or composite.provenance.editor_outside_preservation_claimed is not False
        ):
            return None
        masks.append(composite.support_mask_png)
    if final is None or not masks:
        return None
    size = final.descriptor.size
    try:
        return combine_masks(tuple(masks), width=size.width, height=size.height).area_pixels
    except MaskValidationError:
        return None


def _stored_chain_origin(
    summary: Mapping[str, object], provenance: CompositeProvenance
) -> str | None:
    """The original source digest when the stored chain links the composite back to it.

    Decision 301d: each stored pass sends the previous pass's final as its source, starting
    at the original source; the composite is the last pass's. None when a link differs.
    """

    replay = summary.get("replay_key")
    entries = summary.get("multipass")
    if not isinstance(replay, dict) or not isinstance(entries, list) or not entries:
        return None
    origin = replay.get("source_sha256")
    previous: object = origin
    source: object = None
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("chained_support") != "pass":
            return None
        source = _stored_pass_source(entry)
        if source is None or source != previous:
            return None
        previous = _stored_pass_final(entry)
        if previous is None:
            return None
    if (
        not isinstance(origin, str)
        or source != provenance.source_sha256
        or previous != provenance.final_sha256
    ):
        return None
    return origin


def _stored_pass_source(entry: Mapping[str, object]) -> str | None:
    """The stored compiled source digest of one pass (the first compiled image)."""

    inputs = entry.get("multipass_inputs")
    first = inputs[0] if isinstance(inputs, list) and inputs else None
    descriptor = first.get("descriptor") if isinstance(first, dict) else None
    digest = descriptor.get("sha256") if isinstance(descriptor, dict) else None
    return digest if isinstance(digest, str) else None


def _stored_pass_final(entry: Mapping[str, object]) -> str | None:
    """The stored delivered digest of one pass: its composite final, else its candidate."""

    restoration = entry.get("keep_unchanged")
    if isinstance(restoration, dict):
        final = restoration.get("final_sha256")
        return final if isinstance(final, str) else None
    composite = entry.get("composite")
    if composite is not None:
        stored = composite.get("provenance") if isinstance(composite, dict) else None
        digest = stored.get("final_sha256") if isinstance(stored, dict) else None
    else:
        candidate = entry.get("candidate")
        digest = candidate.get("sha256") if isinstance(candidate, dict) else None
    return digest if isinstance(digest, str) else None


def _is_empty_mask_no_op(result: CorrectionPipelineResult) -> bool:
    """Exactly the zero-call composite no-op for an empty reviewed support mask."""

    return (
        result.status is PipelineStatus.NO_OP
        and result.terminal_stage is PipelineStage.PREFLIGHT
        and result.editor_result is None
        and result.reason_codes == (CompositeCode.SUPPORT_MASK_EMPTY.value,)
    )


class StoredCompositeError(ValueError):
    """A stored composite cannot be re-verified from its bound artifacts."""


def verify_stored_composite(
    store: CorrectionJobStore,
    record: CandidateAttemptRecord,
    *,
    max_image_pixels: int,
) -> CompositeMeasurements:
    """Re-verify one stored composite final from the job store's artifacts alone.

    The hash-bound final report names the composite final and support-mask artifacts;
    the source and raw candidate are found by their bound digests. Every artifact read
    is hash-checked by the store, and the composite primitive re-measures the pixels.
    """

    report = store.read_artifact(record.result_artifact_id)
    if hashlib.sha256(report).hexdigest() != record.result_sha256:
        raise StoredCompositeError("candidate report hash mismatch")
    try:
        summary = loads_bounded(report, max_depth=MAX_STORED_JSON_DEPTH)
    except JsonDepthError:
        raise StoredCompositeError("candidate report nesting is invalid") from None
    composite = summary.get("composite") if isinstance(summary, dict) else None
    if not isinstance(composite, dict) or record.raw_candidate_artifact_id is None:
        raise StoredCompositeError("candidate has no stored composite")
    provenance = CompositeProvenance.model_validate(composite.get("provenance"))
    final_id = composite.get("artifact_id")
    mask_id = composite.get("support_mask_artifact_id")
    if not isinstance(final_id, str) or not isinstance(mask_id, str):
        raise StoredCompositeError("stored composite artifacts are not linked")
    artifacts = store.artifacts_for_job(record.job_id)
    source_kind = CorrectionArtifactKind.SOURCE_IMAGE
    if "chained_support" in summary:
        # Decision 301d: a chained pass composited onto the previous pass's final, and the
        # stored chain links it back to the job's one stored original source.
        origin = _stored_chain_origin(summary, provenance)
        originals = [
            item
            for item in artifacts
            if item.kind is CorrectionArtifactKind.SOURCE_IMAGE and item.sha256 == origin
        ]
        if origin is None or len(originals) != 1:
            raise StoredCompositeError("stored composite chain is not linked")
        source_kind = CorrectionArtifactKind.COMPOSITE_CANDIDATE
    sources = [
        item
        for item in artifacts
        if item.kind is source_kind and item.sha256 == provenance.source_sha256
    ]
    if len(sources) != 1:
        raise StoredCompositeError("stored composite source is not uniquely bound")
    reviewed_id = composite.get("reviewed_support_mask_artifact_id")
    if (reviewed_id is None) != (provenance.reviewed_support_mask_sha256 is None) or (
        reviewed_id is not None and not isinstance(reviewed_id, str)
    ):
        raise StoredCompositeError("stored composite reviewed mask is not linked")
    source = store.read_artifact(sources[0].artifact_id)
    raw = store.read_artifact(record.raw_candidate_artifact_id)
    mask = store.read_artifact(mask_id)
    final = store.read_artifact(final_id)
    # Decisions 30 and 35: the dilation and the resize are re-checked from provenance.
    reviewed = None if reviewed_id is None else store.read_artifact(reviewed_id)
    # Decision 384 / R-261: a dilated support clipped to user and/or protected masks is re-checked.
    clip = None
    if provenance.dilation_clip_sha256 is not None:
        clip_id = composite.get("dilation_clip_artifact_id")
        if clip_id is not None:
            if not isinstance(clip_id, str):
                raise StoredCompositeError("stored composite dilation clip is not uniquely bound")
            masks = [
                item
                for item in artifacts
                if item.artifact_id == clip_id
                and item.kind is CorrectionArtifactKind.SUPPORT_MASK
                and item.sha256 == provenance.dilation_clip_sha256
            ]
        else:
            masks = [
                item
                for item in artifacts
                if item.kind is CorrectionArtifactKind.USER_MASK
                and item.sha256 == provenance.dilation_clip_sha256
            ]
        if len(masks) != 1:
            raise StoredCompositeError("stored composite dilation clip is not uniquely bound")
        clip = store.read_artifact(masks[0].artifact_id)
    return verify_composite_outcome(
        CompositeInputs(
            source_bytes=source,
            raw_candidate_bytes=raw,
            support_mask_png=mask,
            expected_source_sha256=provenance.source_sha256,
            expected_raw_candidate_sha256=provenance.raw_candidate_sha256,
            expected_support_mask_sha256=provenance.support_mask_sha256,
            reviewed_support_mask_png=reviewed,
            dilation_clip_png=clip,
        ),
        CompositeOutcome(final_png=final, provenance=provenance),
        max_image_pixels=max_image_pixels,
    )


def _may_advance(result: CorrectionPipelineResult, route: CandidateRoute) -> bool:
    """Admit only a proven pre-call rejection or a retained quality failure."""

    if result.status is PipelineStatus.UNSUPPORTED:
        if result.terminal_stage is PipelineStage.SUPPORT:
            # Backstop for a route-fact refusal the pre-authorization skip could not
            # decide: only an editor-free result whose refusal the route's own facts
            # confirm (the durable pixel_exact mode, or a mask-bound editor-placed route).
            codes = set(result.reason_codes)
            return result.editor_result is None and (
                (
                    codes == {PIXEL_EXACT_UNSUPPORTED}
                    and result.effective_preservation_mode == "pixel_exact"
                    and not route.supports_pixel_exact
                )
                or (codes == {EDITOR_PLACED_ROUTE_MASK_BOUND} and not route.mask_free)
                or (
                    codes == {CompositeCode.KEEP_UNCHANGED_OFF_REFUSED.value}
                    and route.preservation_strategy
                    is PreservationStrategyName.DETERMINISTIC_COMPOSITE
                )
            )
        return (
            result.terminal_stage is PipelineStage.PREFLIGHT
            and result.editor_result is None
            and bool(result.reason_codes)
            and set(result.reason_codes).issubset(
                {item.value for item in EditorSupportCode}
                | {
                    SOURCE_GEOMETRY_UNSUPPORTED,
                    REFERENCE_GEOMETRY_UNSUPPORTED,
                    EDIT_REFERENCE_PLAN_MISMATCH,
                }
                | COMPOSITE_PRECALL_REFUSALS
            )
        )
    if result.status not in {PipelineStatus.FAILED, PipelineStatus.NOT_COMPLETED}:
        return False
    if not _has_bound_raw_candidate(result):
        return False
    editor = result.editor_result
    if editor is None or editor.capability_id != route.capability_id:
        return False
    technical = result.technical_report
    if technical is None:
        return False
    expected_technical_outcomes = {
        (PipelineStatus.FAILED, TechnicalOutcome.FAILED): ("technical_verification_failed",),
        (PipelineStatus.NOT_COMPLETED, TechnicalOutcome.NOT_COMPLETED): (
            "technical_candidate_rejected",
        ),
    }
    if (
        result.terminal_stage is not PipelineStage.RESULT_GATE
        or result.reason_codes
        != expected_technical_outcomes.get((result.status, technical.outcome))
    ):
        return False
    failed_checks = {
        check.check_id for check in technical.checks if check.status is TechnicalCheckStatus.FAILED
    }
    return (
        bool(failed_checks)
        and failed_checks.issubset(_SAFE_TECHNICAL_REJECTIONS)
        and all(check.status is not TechnicalCheckStatus.UNVERIFIABLE for check in technical.checks)
    )


def _summary_bytes(summary: Mapping[str, object]) -> bytes:
    """The canonical stored encoding of a candidate summary (the hash-bound final report)."""

    return json.dumps(
        summary,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _result_attempts(result: CorrectionPipelineResult) -> Iterator[CorrectionPipelineResult]:
    yield result
    for attempt in (*result.multipass, *result.edit_rounds):
        yield from _result_attempts(attempt)


def _result_summary(
    result: CorrectionPipelineResult,
    *,
    composite_artifact_id: str | None,
    support_mask_artifact_id: str | None = None,
    reviewed_support_mask_artifact_id: str | None = None,
    dilation_clip_artifact_id: str | None = None,
    nested: bool = False,
) -> dict[str, object]:
    editor = result.editor_result
    candidate = None if editor is None else editor.candidate
    compiled = result.compiled_instruction
    composite = result.composite
    composite_summary: dict[str, object] | None = None
    if composite is not None:
        composite_summary = {
            "artifact_id": composite_artifact_id,
            "support_mask_artifact_id": support_mask_artifact_id,
            "image_id": composite.final.descriptor.image_id,
            "provenance": composite.provenance.model_dump(mode="json"),
            "raw_technical_report": composite.raw_technical_report.model_dump(mode="json"),
        }
        if reviewed_support_mask_artifact_id is not None:
            # Present only for a dilated route, so earlier summaries keep their shape.
            composite_summary["reviewed_support_mask_artifact_id"] = (
                reviewed_support_mask_artifact_id
            )
        if dilation_clip_artifact_id is not None:
            # Present only when dilation clip differs from a stored USER_MASK artifact.
            composite_summary["dilation_clip_artifact_id"] = dilation_clip_artifact_id
    summary: dict[str, object] = {
        "job_id": result.job_id,
        "preservation_strategy": result.preservation_strategy.value,
        "support_envelopes": [item.model_dump(mode="json") for item in result.support_envelopes],
        # R3-OBJECT-FIT: present only for a fitted replacement, so earlier summaries keep shape.
        **(
            {"object_fit": [item.model_dump(mode="json") for item in result.object_fit]}
            if result.object_fit
            else {}
        ),
        # N055: present only for a reviewed relation, so earlier summaries keep shape.
        **(
            {
                "relation_envelopes": [
                    item.model_dump(mode="json") for item in result.relation_envelopes
                ]
            }
            if result.relation_envelopes
            else {}
        ),
        "status": result.status.value,
        "terminal_stage": result.terminal_stage.value,
        "reason_codes": list(result.reason_codes),
        "replay_key": result.replay_key.model_dump(mode="json"),
        "replay_disposition": result.replay_disposition.value,
        "compiled_instruction_sha256": None if compiled is None else compiled.sha256,
        "candidate": (
            None
            if candidate is None
            else {
                "image_id": candidate.descriptor.image_id,
                "sha256": candidate.descriptor.sha256,
                "media_type": candidate.descriptor.media_type.value,
                "width": candidate.descriptor.size.width,
                "height": candidate.descriptor.size.height,
            }
        ),
        "raw_candidate_provenance": (
            None
            if editor is None or editor.provenance is None
            else editor.provenance.model_dump(mode="json")
        ),
        "technical_report": (
            None
            if result.technical_report is None
            else result.technical_report.model_dump(mode="json")
        ),
        "visual_report": (
            None if result.visual_report is None else result.visual_report.model_dump(mode="json")
        ),
        "final_decision": (
            None if result.final_decision is None else result.final_decision.model_dump(mode="json")
        ),
        # ``technical_report`` above describes this composite final when one exists.
        "composite": composite_summary,
    }
    if result.sent_resize is not None:
        # QA P3-6: present only for a downscaling route, on success and failure alike,
        # so earlier summaries keep their shape.
        summary["sent_resize"] = asdict(result.sent_resize)
    if result.keep_unchanged is not None:
        summary["keep_unchanged"] = result.keep_unchanged.model_dump(mode="json")
    if result.text_scope is not None:
        summary["text_scope"] = result.text_scope.model_dump(mode="json")
    if result.sent_references:
        # R2 WP12-B2b decision 55: present only on a capped reference route, so earlier
        # summaries keep their shape.
        summary["sent_references"] = [
            record.model_dump(mode="json") for record in result.sent_references
        ]
    if result.reference_aspect_refusal is not None:
        summary["reference_aspect_refusal"] = result.reference_aspect_refusal.model_dump(
            mode="json"
        )
    if result.auto_references is not None:
        summary["auto_references"] = result.auto_references.model_dump(mode="json")
    attempts = tuple(_result_attempts(result))
    receipts = unique_edit_dispatches(
        result.job_id, (receipt for attempt in attempts for receipt in attempt.editor_receipts)
    )
    legacy = any(attempt.editor_dispatches and not attempt.editor_receipts for attempt in attempts)
    dispatched = {item.image_id for receipt in receipts for item in receipt.automatic}
    dispatched_users = {item.image_id for receipt in receipts for item in receipt.user}
    if receipts:
        rows = []
        for receipt in receipts:
            row = asdict(receipt) | {"event_id": receipt.event_id.hex}
            for binding in (*row["automatic"], *row["user"]):
                for field in ("sent_sha256", "original_sha256", "prepared_sha256"):
                    if binding[field] is None:
                        del binding[field]
            for field in ("source_sha256", "source_original_sha256"):
                if row[field] is None:
                    del row[field]
            rows.append(row)
        summary["reference_dispatch_receipts"] = rows
    if result.auto_references is not None or receipts or legacy:
        from image_correction.auto_references import edit_reference_payload

        payload = edit_reference_payload(
            result.auto_references,
            dispatched,
            dispatched_users,
            len(receipts),
            sent_bindings={
                (item.image_id, requirement_id, item.store_record_id, item.blob_sha256)
                for receipt in receipts
                for item in receipt.automatic
                if item.store_record_id is not None
                for requirement_id in item.requirement_ids
            },
        )
        if legacy:
            payload["dispatch_evidence"] = "legacy_unavailable"
            payload["dispatches"] = None
            if len(attempts) == 1 and not receipts:
                payload["legacy_dispatches"] = result.editor_dispatches
        summary["reference_payload"] = payload
    if result.reference_pass is not None:
        summary["reference_pass"] = asdict(result.reference_pass)
        summary["multipass_inputs"] = (
            []
            if compiled is None
            else [
                {"label": item.label, "descriptor": item.descriptor.model_dump(mode="json")}
                for item in compiled.images
            ]
        )
    if result.multipass:
        summary["multipass"] = [
            _result_summary(item, composite_artifact_id=None, nested=True)
            for item in result.multipass
        ]
        summary["multipass_final_verifications"] = [
            _result_summary(item, composite_artifact_id=None, nested=True)
            for item in result.multipass_final_verifications
        ]
        summary["multipass_whole_verified"] = result.multipass_whole_verified
    if result.chained_support is not None:
        # Decision 301d: present only for a batched chain, so earlier summaries keep shape.
        summary["chained_support"] = result.chained_support
    if result.edit_rounds:
        # Decision 282c: every same-editor round, the full first round first.
        summary["edit_rounds"] = [
            _result_summary(item, composite_artifact_id=None, nested=True)
            for item in result.edit_rounds
        ]
    timings = () if nested else attempt_stage_timings(result)
    if not nested and result.provider_failures:
        summary["provider_failures"] = [
            item.model_dump(mode="json", exclude_none=True) for item in result.provider_failures
        ]
    if timings:
        # Decision 305.1: the attempt's stage calls once each, scoped; observations for the
        # method comparison report, never a gate input. Present only when timed.
        summary["stage_timings"] = [
            {"scope": scope, **item.model_dump(mode="json")} for scope, item in timings
        ]
    if result.multipass_verification_reference_inputs:
        summary["multipass_verification_reference_inputs"] = [
            item.model_dump(mode="json") for item in result.multipass_verification_reference_inputs
        ]
    prompt_record = None if compiled is None else editor_prompt_record(compiled)
    if prompt_record is not None:
        # R3-A1: the exact sent text, its tag style and the ordered image hashes with the
        # positions the text names. SDXL_CLIP_V1 is also recorded; V06 and
        # FLUX_CORRECTION_COMPACT_V1 keep their earlier summary shape.
        summary["editor_prompt"] = prompt_record
    if result.effective_preservation_mode is not None:
        summary["effective_preservation_mode"] = result.effective_preservation_mode
        summary["preservation_mode_source"] = result.preservation_mode_source
    if result.candidate_review_mode is not None:
        summary["candidate_review_mode"] = result.candidate_review_mode
    if result.candidate_review_mode == "automatic" and result.frozen_registries is not None:
        # R3-AUTO-MODE: ranking reads the frozen mandatory flags from the hash-bound report;
        # other modes keep their earlier summary shape.
        summary["frozen_registries"] = result.frozen_registries.model_dump(mode="json")
    return summary


__all__ = [
    "CANDIDATE_REVIEW_ROUTE_MISMATCH",
    "COMPOSITE_EMPTY_MASK_JOB_REASON",
    "COMPOSITE_EVIDENCE_UNBOUND",
    "FINAL_COUNT_VERIFIER_ATTESTED",
    "PLACEMENT_FINAL_COUNT_REQUIRED",
    "PLACEMENT_REPLAN_REQUIRED",
    "RELATION_ATTESTATION_INVALID",
    "RELATION_ATTESTATION_REQUIRED",
    "RELATION_ATTESTATION_UNEXPECTED",
    "RELATION_CANDIDATE_REVIEW_REQUIRED",
    "CandidateAdmissionError",
    "CandidateCoordinator",
    "CandidateCoordinatorError",
    "CandidateCoordinatorSettings",
    "CandidateExecutionContext",
    "CandidatePolicyMode",
    "CandidateReviewDecision",
    "CandidateReviewMode",
    "CandidateRoute",
    "CandidateRouteCallbacks",
    "RelationCandidateAttestation",
    "StoredCompositeError",
    "candidate_routes_from_runtime",
    "candidate_settings_from_runtime",
    "verify_stored_composite",
]
