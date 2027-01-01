"""Durable trusted reviewed-execution authorizations for correction candidates."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import MISSING, dataclass, fields, replace
from dataclasses import field as dataclass_field
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, Any, Literal, Never, Self, get_type_hints
from weakref import WeakKeyDictionary

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded, validate_json_bounded
from image_correction.references import StoreReaderPolicy
from image_correction.vlm_provider_ids import same_stored_identity
from image_correction.vlm_selection import configured_planner_identity
from image_correction.wait_limits import bounded_offset

if TYPE_CHECKING:
    from image_correction.auto_reference_audit import JudgeReply
    from image_correction.auto_references import AutoReferenceMaterial, PreparedAutoReferences
    from image_correction.reviewed_plan_lineage import ReviewedPlanLineage

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    JsonValue,
    TypeAdapter,
    create_model,
    model_validator,
)

from image_correction.audit_plan import (
    PLURAL_SELECTIONS,
    AuditPlan,
    AuditPlanValidationContext,
    KnowledgeApplicability,
    RegionKind,
    RegionSelection,
)
from image_correction.audit_receipt import (
    AuditReceiptError,
    GeneratedSourceCheck,
    GeneratedSourceGuard,
    GeneratedSourceProof,
    LiveGeneratedSource,
    audit_receipt_view,
    parse_audit_receipt,
    receipt_planner_source,
    require_reviewed_plan_authority,
)
from image_correction.auto_reference_access import (
    AutomaticReferenceImage,
    AutoReferenceBlob,
    dispatch_scope,
)
from image_correction.auto_reference_artifacts import (
    StoredReplyError,
    verify_placement_pictures,
    verify_stored_replies,
)
from image_correction.auto_reference_evidence import AutoReferenceEvidence
from image_correction.automatic_placement import (
    AutomaticPlacementError,
    VerifiedAutomaticPlacement,
    _decode_planning_dict,
    _verify_auto_reference_placement_binding,
    active_placement_route,
    planning_inputs_with_references,
    replan_artifacts,
    verify_stored_record,
)
from image_correction.automatic_review import AUTOMATIC_REVIEWER_ID, automatic_grant_expiry
from image_correction.config import (
    CorrectionReferenceSettings,
    ResolvedRuntimeSettings,
    runtime_settings_identity_payload,
)
from image_correction.contracts import (
    CorrectionRequest,
    CorrectionRequestV06,
    RegistryId,
    Sha256Digest,
)
from image_correction.correction_composition import technical_profiles_from_runtime
from image_correction.correction_gate import CorrectionReviewBundle
from image_correction.correction_jobs import (
    _AUTO_REFERENCE_MINT,
    AutoReferenceRevokedError,
    AutoReferenceUse,
    CorrectionArtifactKind,
    CorrectionAuthorizationRecord,
    CorrectionJobConflictError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionJobStoreError,
    _validate_authorization,
    correction_request_digest,
)
from image_correction.correction_pipeline import SupportStatus
from image_correction.count_reading_carrier import CountReadingApproval
from image_correction.count_source import CountSourceRecord
from image_correction.editor_projection import editor_text_plan
from image_correction.evaluation_replay import (
    CLOUD_LIVE_SOURCES,
    PlannerEvidenceSource,
    ReviewedPlanProvenance,
    ReviewedPlanReplay,
    canonical_plan_sha256,
)
from image_correction.global_edits import AutomaticGlobalRegionApproval
from image_correction.image_headers import read_encoded_image_header, validate_encoded_image_header
from image_correction.immutables import deep_thaw
from image_correction.merged_vlm_edit import EditRewriteBinding
from image_correction.model_text_contract import StoreTransferSetupError
from image_correction.placement_authority import (
    _PLACEMENT_RESOLUTION_KEY,
    RegistryResolvedEditorPlacement,
    RegistryResolvedPlacement,
    authority_authorizes_plan,
    editor_placement_authorizes_plan,
    placement_authorizes_plan,
    plan_content,
    plan_edit_facts,
    plan_sha256_of,
)
from image_correction.planning_dispatch import IN_PROCESS_JOB_ID
from image_correction.prompt_contract import upgrade_legacy_prompt_contract_keys
from image_correction.reference_bundles import FrozenReferenceBundle
from image_correction.reference_bundles import _digest as reference_bundle_digest
from image_correction.reference_dispatch import EDIT_REFERENCE_PLAN_SHA256, EditReferencePlan
from image_correction.reference_pipeline import (
    BoundReferenceContext,
    bind_schema_05_request,
    bind_schema_06_request,
)
from image_correction.requirement_ledger import (
    LEDGER_CONTRACT_VERSION,
    CoverageVerdict,
    RequirementLedger,
)
from image_correction.requirement_reconciliation import (
    ObservationReconciliation,
    plan_inapplicable_requirement_ids,
)
from image_correction.support_assembly import (
    CandidateApproval,
    ReferenceImageEvidence,
    SupportAssemblyEvidence,
    SupportAssemblyRequest,
    assemble_correction_pipeline_input,
    policy_sha256,
)
from image_correction.support_preview import (
    PluralCandidateApproval,
    RelationEnvelopeApproval,
    load_stored_preview,
)
from image_correction.user_mask import USER_MASK_FORK_UNSUPPORTED
from image_correction.user_supplied_references import is_user_supplied_binding
from image_correction.visual_composition import ReviewedVisualContext, _ParsedVisualContext

_BYTES_MARKER = "$correction_bytes_v1"
_SUPPORT_ADAPTER = TypeAdapter(SupportAssemblyRequest)


class DestinationDispatchAdmission:
    """Opaque single-use registry witness; never durable or serializable authority."""

    __slots__ = ("__weakref__",)

    def __reduce__(self) -> Never:
        raise TypeError("dispatch admission cannot be serialized")


class ReviewedAuthorizationError(RuntimeError):
    """A trusted authorization is stale, mismatched, or cannot be reconstructed."""


# Protocol-bound: the named refusal when a frozen bundle's store receipts do not match the
# configured reader (reader off, or a re-stamped store); not a generic binding failure.
STORE_TRANSFER_STALE = "store transfer reader policy is stale: explicit re-stamp required"


@dataclass(frozen=True, slots=True)
class ReviewedExecutionAuthorization:
    """One versioned immutable authorization for one exact job and editor route."""

    authorization_id: str
    actor_id: str
    job_id: str
    request_sha256: str
    review_bundle_sha256: str
    config_sha256: str
    service_id: str
    capability_id: str
    expires_at: datetime | None
    support_request: SupportAssemblyRequest
    visual_context: ReviewedVisualContext
    audit_context: AuditPlanValidationContext
    created_at: datetime
    upgraded_from_version: Literal["1"] | None = None


class _AuthorizationWire(BaseModel):
    """Strict scalar envelope shared by both codec directions; grants no authority."""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)

    # v3 (N055) differs from v2 only by carrying reviewed relation approvals; the
    # codec writes v3 exactly when approvals exist and refuses them under v1/v2.
    schema_version: Literal[
        "reviewed-execution-authorization-v1",
        "reviewed-execution-authorization-v2",
        "reviewed-execution-authorization-v3",
    ]
    authorization_id: RegistryId
    actor_id: RegistryId
    job_id: RegistryId
    request_sha256: Sha256Digest
    review_bundle_sha256: Sha256Digest
    config_sha256: Sha256Digest
    service_id: RegistryId
    capability_id: RegistryId
    expires_at: AwareDatetime | None
    support_request: dict[str, JsonValue]
    visual_context: dict[str, JsonValue]
    audit_context: dict[str, JsonValue]
    created_at: AwareDatetime
    upgraded_from_version: Literal["1"] | None = None

    @model_validator(mode="after")
    def validate_version_and_times(self) -> Self:
        if (
            self.schema_version == "reviewed-execution-authorization-v1"
            and "upgraded_from_version" in self.model_fields_set
        ):
            raise ValueError("v1 authorization contains a v2 upgrade marker")
        if (
            self.schema_version == "reviewed-execution-authorization-v3"
            and self.upgraded_from_version is not None
        ):
            raise ValueError("a relation authorization is never an upgraded v1 record")
        if self.expires_at is not None and self.expires_at <= self.created_at:
            raise ValueError("authorization expiry must follow creation")
        return self


class _ReplayWire(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    plan: AuditPlan
    provenance: ReviewedPlanProvenance


def _wire_bytes(value: object) -> bytes:
    if (
        not isinstance(value, dict)
        or set(value) != {_BYTES_MARKER}
        or not isinstance(value[_BYTES_MARKER], str)
    ):
        raise ValueError("authorization byte field requires its exact wire marker")
    return base64.b64decode(value[_BYTES_MARKER], validate=True)


_WireBytes = Annotated[bytes, BeforeValidator(_wire_bytes)]


def _dataclass_wire(record_type: Any, **overrides: Any) -> type[BaseModel]:
    """Project all dataclass fields, retaining defaults and forbidding unknown fields."""
    hints = get_type_hints(record_type, include_extras=True)
    definitions: dict[str, Any] = {}
    for field in fields(record_type):
        default = ... if field.default is MISSING else field.default
        definitions[field.name] = (overrides.get(field.name, hints[field.name]), default)
    return create_model(
        f"_{record_type.__name__}Wire",
        __config__=ConfigDict(extra="forbid", strict=True, allow_inf_nan=False),
        **definitions,
    )


class _ReferenceImageWire(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reference_asset_id: RegistryId
    image_id: RegistryId
    data: _WireBytes


_EvidenceWire = _dataclass_wire(
    SupportAssemblyEvidence,
    evidence_id=RegistryId,
    source_image_id=RegistryId,
    reviewed_by=RegistryId,
    plan_sha256=Sha256Digest,
    source_sha256=Sha256Digest,
    config_sha256=Sha256Digest,
    policy_sha256=Sha256Digest,
    protected_masks=tuple[_WireBytes, ...],
    approved_placement_region_ids=frozenset[RegistryId],
    approved_global_region_ids=frozenset[RegistryId],
    accepted_candidates=dict[RegistryId, CandidateApproval],
    plural_candidates=dict[RegistryId, PluralCandidateApproval],
    preview_artifact_id=RegistryId | None,
    preview_sha256=Sha256Digest | None,
    reference_images=dict[RegistryId, _ReferenceImageWire],
    relation_envelopes=tuple[RelationEnvelopeApproval, ...],
    count_sources=tuple[CountSourceRecord, ...],
    count_readings=tuple[CountReadingApproval, ...],
    count_readings_sha256=Sha256Digest | None,
)
_SupportWire = _dataclass_wire(
    SupportAssemblyRequest,
    job_id=RegistryId,
    source_image_id=RegistryId,
    source_bytes=_WireBytes,
    frozen_support_preview=_WireBytes | None,
    reviewed_plan=_ReplayWire,
    evidence=_EvidenceWire | None,
    # R3-A3: a stored authorization never carries a route-attempt overlay.
    auto_references=None,
    auto_reference_use=None,
    # Decision 384: the user mask is attached per route attempt, never stored.
    user_mask=None,
    # B4a: the drop scope is derived per route attempt from the mask, never stored.
    dropped_edit_ids=None,
    # E1c: the user-supplied references are re-read from the job's artifacts per route attempt,
    # never stored in an authorization.
    user_references=None,
    # R3-MERGED-VLM M3b: the edit rewrite is read from the hash-bound bundle per route attempt,
    # never stored in an authorization.
    rewritten_intent=None,
    edit_reference_plan=None,
)


def _wire_values(value: BaseModel) -> dict[str, Any]:
    return {name: getattr(value, name) for name in type(value).model_fields}


def _authorization_index(
    authorization: ReviewedExecutionAuthorization, payload: bytes, artifact_id: str
) -> CorrectionAuthorizationRecord:
    # These are the original v1/v2 registration prefixes, over the exact stored bytes.
    version = loads_bounded(payload, max_depth=MAX_STORED_JSON_DEPTH)["schema_version"]
    prefix = {
        "reviewed-execution-authorization-v1": b"reviewed-authorization-v1\0",
        "reviewed-execution-authorization-v2": b"reviewed-authorization-v2\0",
        "reviewed-execution-authorization-v3": b"reviewed-authorization-v3\0",
    }[version]
    derived = {
        "payload_artifact_id": artifact_id,
        "etag": hashlib.sha256(prefix + hashlib.sha256(payload).digest()).hexdigest(),
    }
    values: dict[str, Any] = {
        field.name: (
            derived[field.name] if field.name in derived else getattr(authorization, field.name)
        )
        for field in fields(CorrectionAuthorizationRecord)
    }
    return CorrectionAuthorizationRecord(**values)


_REGISTRY_RESOLUTION_KEY = object()
# Protocol-bound: the evidence keys of the carried count readings (omitted while empty).
_READING_FIELDS = ("count_readings", "count_languages", "count_readings_sha256")


class RegistryResolvedReview:
    """In-process proof of a checked durable binding; never a wire/validation model."""

    __slots__ = (
        "actor_id",
        "audit_plan_sha256",
        "config_sha256",
        "generated_source",
        "job_id",
        "review_bundle_sha256",
    )

    job_id: str
    actor_id: str
    config_sha256: str
    review_bundle_sha256: str
    audit_plan_sha256: str
    # The stored proof that a generation made SOURCE, to be asked again before each send; None for
    # every other job.
    generated_source: LiveGeneratedSource | None

    def __init__(
        self,
        *,
        job_id: str,
        actor_id: str,
        config_sha256: str,
        review_bundle_sha256: str,
        audit_plan_sha256: str,
        generated_source: LiveGeneratedSource | None = None,
        _key: object = None,
    ) -> None:
        if _key is not _REGISTRY_RESOLUTION_KEY:
            raise TypeError("review authority can only be produced by registry resolution")
        object.__setattr__(self, "job_id", job_id)
        object.__setattr__(self, "actor_id", actor_id)
        object.__setattr__(self, "config_sha256", config_sha256)
        object.__setattr__(self, "review_bundle_sha256", review_bundle_sha256)
        object.__setattr__(self, "audit_plan_sha256", audit_plan_sha256)
        object.__setattr__(self, "generated_source", generated_source)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("registry-resolved review is immutable")


@dataclass(frozen=True, slots=True)
class _AutoReferenceGrant:
    authorization: ReviewedExecutionAuthorization
    bundle_sha256: str
    material: AutoReferenceMaterial
    settings: CorrectionReferenceSettings
    images: set[AutomaticReferenceImage] = dataclass_field(default_factory=set)
    allocation: list[PreparedAutoReferences] = dataclass_field(default_factory=list)
    active: threading.Lock = dataclass_field(default_factory=threading.Lock)
    dispatch_owner: list[object] = dataclass_field(default_factory=list)
    origin_pid: int = dataclass_field(default_factory=os.getpid)

    @property
    def reference_job_id(self) -> str:
        """Storage owner; consumer authority stays bound to authorization.job_id."""
        owner = self.material.storage_job_id
        assert owner is not None
        return owner


@dataclass(slots=True)
class _EvaluationScope:
    """Per-call memo of derivations whose inputs one automatic-reference check already read.

    A scope lives only inside one registry call (a check, a mint or a material
    resolution) and is dropped when that call returns, so no result is ever served to a
    later call. It holds only derivations; every revocation, purge and clock read stays
    live. Failures are never stored.
    """

    owner: ReviewedExecutionRegistry
    placements: dict[
        tuple[str, str], RegistryResolvedPlacement | RegistryResolvedEditorPlacement
    ] = dataclass_field(default_factory=dict)
    bindings: list[tuple[str, AuditPlanValidationContext, dict[str, Any]]] = dataclass_field(
        default_factory=list
    )
    loads: list[tuple[CorrectionAuthorizationRecord, ReviewedExecutionAuthorization]] = (
        dataclass_field(default_factory=list)
    )


_EVALUATION_SCOPE: ContextVar[_EvaluationScope | None] = ContextVar(
    "reviewed_authorization_evaluation_scope", default=None
)


def _configured_transfer_policy(resolved: object) -> StoreReaderPolicy | None:
    from image_correction.config import ResolvedRuntimeSettings
    from image_correction.requirement_runtime import configured_store_transfer_policy

    if not isinstance(resolved, ResolvedRuntimeSettings):
        return None
    return configured_store_transfer_policy(resolved, index=False)


class ReviewedExecutionRegistry:
    """Persist and reload typed authorizations without trusting SkipValidation JSON."""

    def __init__(
        self,
        store: CorrectionJobStore,
        *,
        config_sha256: str,
        now: Callable[[], datetime] | None = None,
        resolved: object | None = None,
        reference_settings: CorrectionReferenceSettings | None = None,
        generated_source_check: GeneratedSourceCheck | None = None,
        generated_source_guard: GeneratedSourceGuard | None = None,
    ) -> None:
        if not isinstance(store, CorrectionJobStore):
            raise TypeError("authorization registry store is invalid")
        self._generated_source_check = generated_source_check
        self._generated_source_guard = generated_source_guard
        _validate_sha256(config_sha256, "registry config_sha256")
        self._store = store
        self._config_sha256 = config_sha256
        self._resolved = resolved
        self._reference_settings = reference_settings
        if (
            isinstance(resolved, ResolvedRuntimeSettings)
            and resolved.settings.correction is not None
        ):
            if reference_settings is not None:
                raise ValueError("automatic reference settings require exactly one source")
            self._reference_settings = resolved.settings.correction.references
        self._now = now or (lambda: datetime.now(UTC))
        self._register_lock = threading.Lock()
        self._auto_reference_uses: WeakKeyDictionary[AutoReferenceUse, _AutoReferenceGrant] = (
            WeakKeyDictionary()
        )
        self._dispatch_lock = threading.Lock()
        self._dispatch_admissions: WeakKeyDictionary[
            DestinationDispatchAdmission, ReviewedExecutionAuthorization
        ] = WeakKeyDictionary()
        self._revoked_dispatch_authorizations: set[str] = set()

    @property
    def store(self) -> CorrectionJobStore:
        """The consuming store identity, carried independently of a reference use."""
        return self._store

    @contextmanager
    def _evaluation_scope(self) -> Iterator[None]:
        """Share derivations inside one call; never held across a consumer dispatch."""
        if self._active_scope() is not None:
            yield
            return
        token = _EVALUATION_SCOPE.set(_EvaluationScope(self))
        try:
            yield
        finally:
            _EVALUATION_SCOPE.reset(token)

    def _active_scope(self) -> _EvaluationScope | None:
        scope = _EVALUATION_SCOPE.get()
        return scope if scope is not None and scope.owner is self else None

    def register(
        self,
        authorization: ReviewedExecutionAuthorization,
        *,
        idempotency_key: str,
        destination_references: BoundReferenceContext,
    ) -> tuple[CorrectionAuthorizationRecord, bool]:
        with self._register_lock:
            self._validate(
                authorization,
                destination_references=destination_references,
            )
            prior_key = self._store.authorization_for_idempotency_key(idempotency_key)
            if prior_key is not None:
                if self._load(prior_key) != authorization:
                    raise CorrectionJobConflictError(
                        "authorization idempotency key is bound to different evidence"
                    )
                return prior_key, False
            if (
                self._store.authorization_for_job_route(
                    authorization.job_id,
                    authorization.service_id,
                )
                is not None
            ):
                raise CorrectionJobConflictError(
                    "correction route already has an immutable authorization"
                )
            payload = _encode_authorization(
                authorization,
                placement_authority=self.resolve_placement(
                    authorization.job_id, actor_id=authorization.actor_id
                ),
            )
            limit = self._placement_metadata_limit(authorization.job_id)
            if limit is not None and len(payload) > limit:
                raise ReviewedAuthorizationError(
                    "placement authorization metadata exceeds its bound"
                )
            relation = _has_relation_envelopes(authorization)
            artifact, _ = self._store.add_artifact(
                authorization.job_id,
                CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
                "application/vnd.image-correction.reviewed-authorization+json;version="
                + ("3" if relation else "2"),
                payload,
            )
            return self._store.register_authorization(
                _authorization_index(authorization, payload, artifact.artifact_id),
                idempotency_key=idempotency_key,
            )

    def import_manifest(
        self,
        payload: bytes,
        *,
        idempotency_key: str,
        destination_references: BoundReferenceContext,
    ) -> tuple[CorrectionAuthorizationRecord, bool]:
        """Import one trusted authenticated manifest through the strict typed codec."""

        if type(payload) is not bytes or not payload:
            raise ReviewedAuthorizationError("authorization manifest is empty")
        return self.register(
            _decode_authorization(payload),
            idempotency_key=idempotency_key,
            destination_references=destination_references,
        )

    def resolve(
        self,
        authorization_id: str,
        *,
        actor_id: str,
    ) -> ReviewedExecutionAuthorization | None:
        record = self._store.get_authorization(authorization_id)
        if record is None:
            return None
        if record.actor_id != actor_id:
            raise ReviewedAuthorizationError("authorization belongs to another actor")
        return self._load(record)

    def for_job_route(
        self,
        job_id: str,
        service_id: str,
    ) -> ReviewedExecutionAuthorization | None:
        record = self._store.authorization_for_job_route(job_id, service_id)
        return None if record is None else self._load(record)

    def resolve_review_bundle(
        self,
        job_id: str,
        *,
        actor_id: str,
        expected_bundle_sha256: str,
        audit_context: AuditPlanValidationContext,
    ) -> RegistryResolvedReview:
        """Resolve the persisted review used while trusted code creates an authorization."""
        job = self._store.get_job(job_id)
        if job is None or job.actor_id != actor_id:
            raise ReviewedAuthorizationError("review bundle job/actor binding changed")
        binding = self._stored_review_binding(job_id, audit_context)
        if binding["sha256"] != expected_bundle_sha256:
            raise ReviewedAuthorizationError("authorization review bundle hash changed")
        return RegistryResolvedReview(
            job_id=job_id,
            actor_id=actor_id,
            config_sha256=self._config_sha256,
            review_bundle_sha256=binding["sha256"],
            audit_plan_sha256=binding["audit_plan_sha256"],
            generated_source=self._generated_source(job_id, binding["source_sha256"]),
            _key=_REGISTRY_RESOLUTION_KEY,
        )

    def _generated_source(self, job_id: str, source_sha256: str) -> LiveGeneratedSource | None:
        """The proof this service stored with the job's planning evidence, or None.

        Only the generation service submits a job with an in-process id (the HTTP entry refuses
        one), so no other job is read. The stored proof alone sends nothing: the sender asks the
        generation service again.
        """

        if IN_PROCESS_JOB_ID.fullmatch(job_id) is None:
            return None
        payload, _ = self._artifact_bytes(
            job_id, CorrectionArtifactKind.PLANNING_EVIDENCE, required=False
        )
        raw = _strict_json(payload).get("generated_source") if payload else None
        if raw is None:
            return None
        try:
            proof = GeneratedSourceProof(**raw)
        except (TypeError, ValueError):
            raise ReviewedAuthorizationError("generated source proof is invalid") from None
        if not proof.binds(job_id=job_id, source_sha256=source_sha256):
            raise ReviewedAuthorizationError("generated source proof belongs to another job")
        return LiveGeneratedSource(
            proof, self._generated_source_check, self._generated_source_guard
        )

    def automatic_global_region_approval(
        self,
        job_id: str,
        *,
        actor_id: str,
        expected_bundle_sha256: str,
        audit_context: AuditPlanValidationContext,
    ) -> AutomaticGlobalRegionApproval:
        """Resolve the exact stored plan; grant global IDs without granting plan admission.

        AUTO-MODE calls after storing its review bundle and before registering route
        authorization. The returned recipe never supplies protection/placement evidence.
        """
        from image_correction.global_edits import approved_global_regions

        if not isinstance(self._resolved, ResolvedRuntimeSettings):
            raise ReviewedAuthorizationError(
                "global approval requires resolved deployment settings"
            )
        if self._config_sha256 != runtime_config_sha256(self._resolved):
            raise ReviewedAuthorizationError("global approval deployment configuration changed")
        self.resolve_review_bundle(
            job_id,
            actor_id=actor_id,
            expected_bundle_sha256=expected_bundle_sha256,
            audit_context=audit_context,
        )
        binding = self._stored_review_binding(job_id, audit_context)
        if binding["sha256"] != expected_bundle_sha256:
            raise ReviewedAuthorizationError("global approval review bundle changed")
        request = binding["request"]
        ids = approved_global_regions(
            binding["audit_plan"],
            request_permission=request.policy.allow_global_edit,
            deployment_permission=self._resolved.settings.policy.allow_global_edit,
            attested_global_removal=request.policy.attested_global_removal,
            attested_requirement_ids=audit_context.attested_requirement_ids,
        )
        if not ids:
            raise ReviewedAuthorizationError("global_edit_not_permitted: no global regions")
        return AutomaticGlobalRegionApproval(
            job_id=job_id,
            plan_sha256=binding["audit_plan_sha256"],
            config_sha256=self._config_sha256,
            policy_sha256=binding["policy_sha256"],
            source_image_id=binding["source_image_id"],
            source_sha256=binding["source_sha256"],
            approved_global_region_ids=ids,
        )

    def resolve_placement(
        self, child_job_id: str, *, actor_id: str
    ) -> RegistryResolvedPlacement | RegistryResolvedEditorPlacement | None:
        """Resolve only the one durable, accepted and claimed placement child.

        An automatic job of an ``editor_placed`` deployment resolves instead to the
        editor-placed authority of its one durable plan bundle (decisions 148, 289a).
        """
        scope = self._active_scope()
        if scope is None:
            return self._resolve_placement(child_job_id, actor_id=actor_id)
        key = (child_job_id, actor_id)
        resolved = scope.placements.get(key)
        if resolved is None:
            resolved = self._resolve_placement(child_job_id, actor_id=actor_id)
            if resolved is not None:
                scope.placements[key] = resolved
        return resolved

    def _resolve_placement(
        self, child_job_id: str, *, actor_id: str
    ) -> RegistryResolvedPlacement | RegistryResolvedEditorPlacement | None:
        from image_correction.audit_plan import PlacementPlanData

        publication = self._store.placement_for_child(child_job_id)
        if publication is None:
            automatic = self._resolve_automatic_placement(child_job_id, actor_id=actor_id)
            if automatic is not None:
                return automatic
            return self._resolve_editor_placement(child_job_id, actor_id=actor_id)
        from image_correction.config import ResolvedRuntimeSettings
        from image_correction.reviewed_placement import (
            resolve_attested_decision,
            validate_placement_child_lineage,
            validate_proposal_configuration,
            validate_stored_proposal,
        )

        if not isinstance(self._resolved, ResolvedRuntimeSettings):
            raise ReviewedAuthorizationError("placement resolution requires current settings")
        correction_settings = self._resolved.settings.correction
        if correction_settings is None:
            raise ReviewedAuthorizationError("placement resolution requires correction settings")

        claim = self._store.placement_claim(publication.proposal_id)
        decision = self._store.placement_decision(publication.proposal_id)
        child = self._store.get_job(child_job_id)
        now = self._now()
        if (
            child is None
            or child.actor_id != actor_id
            or child.cancel_requested
            or child.state
            not in {
                CorrectionJobState.SUBMITTED,
                CorrectionJobState.QUEUED,
                CorrectionJobState.PLANNING,
                CorrectionJobState.AWAITING_PLAN_REVIEW,
                CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
                CorrectionJobState.CANDIDATE_QUEUED,
                CorrectionJobState.CANDIDATE_RUNNING,
            }
            or publication.parent_actor_id != actor_id
            or claim is None
            or decision is None
            or decision.decision != "accept"
            or decision.proposal_sha256 != publication.proposal_sha256
            or claim.decision_id != decision.decision_id
            or claim.child_job_id != child_job_id
            or child.request_sha256 != publication.child_request_sha256
            or publication.config_sha256 != self._config_sha256
            or child.deadline_at != publication.deadline_at
            or now >= publication.deadline_at
        ):
            raise ReviewedAuthorizationError("placement acceptance/claim binding changed")
        try:
            proposal = validate_stored_proposal(
                self._store,
                publication.proposal_id,
                config_sha256=self._config_sha256,
                evaluated_at=now,
                max_metadata_bytes=correction_settings.service.max_metadata_bytes,
            )
            from image_correction.correction_production import job_route_chain

            validate_proposal_configuration(
                proposal,
                self._resolved,
                route_chain=job_route_chain(self._resolved, self._store, proposal.parent_job_id),
            )
            validate_placement_child_lineage(self._store, proposal)
            # R3 (decision 148): authority exists only for a proposal whose accept binds
            # one complete, valid human attestation; rechecked at every resolution.
            resolve_attested_decision(self._store, proposal, decision)
        except (TypeError, ValueError) as error:
            raise ReviewedAuthorizationError("placement proposal binding changed") from error
        request = proposal.child_request
        context = AuditPlanValidationContext(
            original_prompt=request.original_prompt,
            policy=request.policy,
        )
        plan = PlacementPlanData.validate_payload(proposal.plan_payload, context=context)
        return RegistryResolvedPlacement(
            job_id=child_job_id,
            actor_id=actor_id,
            proposal_id=publication.proposal_id,
            proposal_sha256=publication.proposal_sha256,
            config_sha256=self._config_sha256,
            policy_sha256=policy_sha256(request.policy),
            plan_sha256=proposal.plan_sha256,
            edit_ids=frozenset(edit.id for edit in plan.edits),
            region_ids=frozenset(
                region.id for region in plan.regions if region.kind is RegionKind.PLACEMENT
            ),
            deadline_at=publication.deadline_at,
            evaluated_at=self._now(),
            service_id=proposal.service_id,
            capability_id=proposal.capability_id,
            editor_seed=proposal.editor_seed,
            _key=_PLACEMENT_RESOLUTION_KEY,
        )

    def automatic_placement_facts(
        self, job_id: str, *, actor_id: str
    ) -> VerifiedAutomaticPlacement | None:
        """The re-derived automatic ADD selection of a job, or None when it holds none."""
        verified = self._verified_automatic(job_id, actor_id=actor_id)
        return None if verified is None else verified[0]

    def _verified_automatic(
        self, job_id: str, *, actor_id: str
    ) -> tuple[VerifiedAutomaticPlacement, CorrectionRequest | CorrectionRequestV06] | None:
        """Re-derive an automatic ADD selection (R-193) only from stored evidence.

        The same job holds one AUTOMATIC_PLACEMENT artifact and no F4 publication row. Its
        bytes are never trusted: the request, the stored planning evidence and the live
        configuration rebuild the expected record, which the stored bytes must equal.
        """
        from image_correction.automatic_placement import AUTOMATIC_PLACEMENT_MEDIA_TYPE

        kinds = frozenset(item.kind for item in self._store.artifacts_for_job(job_id))
        if CorrectionArtifactKind.AUTOMATIC_PLACEMENT not in kinds:
            return None
        if not isinstance(self._resolved, ResolvedRuntimeSettings):
            raise ReviewedAuthorizationError("placement resolution requires current settings")
        settings = self._resolved.settings
        correction = settings.correction
        automatic_add = None if correction is None else correction.review.automatic_add
        if (
            correction is None
            or correction.review.mode != "automatic"
            or automatic_add is None
            or not automatic_add.enabled
            or settings.placement_planning is None
        ):
            raise ReviewedAuthorizationError("automatic placement is not enabled")
        job = self._store.get_job(job_id)
        if (
            job is None
            or job.actor_id != actor_id
            or job.candidate_review_mode != "automatic"
            or job.cancel_requested
            or job.state
            not in {
                CorrectionJobState.SUBMITTED,
                CorrectionJobState.QUEUED,
                CorrectionJobState.PLANNING,
                CorrectionJobState.AWAITING_PLAN_REVIEW,
                CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
                CorrectionJobState.CANDIDATE_QUEUED,
                CorrectionJobState.CANDIDATE_RUNNING,
            }
            or self._now() >= job.deadline_at
        ):
            raise ReviewedAuthorizationError("automatic placement job binding changed")
        # Decision 287a: at fallback cursor k >= 1 under ``replan`` only route k's own
        # re-planned record and evidence bind the job; route 0's boxes are never reused.
        route_index = active_placement_route(
            job, kinds, replan=automatic_add.placement_fallback == "replan"
        )
        # The chain the job's cursor indexes: reordered for a masked job (decision 384).
        from image_correction.correction_production import job_route_chain

        route_chain = job_route_chain(self._resolved, self._store, job_id)
        if route_index >= len(route_chain):
            raise ReviewedAuthorizationError("automatic placement route binding changed")
        if route_index == 0:
            record_bytes, record_media_type = self._artifact_bytes(
                job_id, CorrectionArtifactKind.AUTOMATIC_PLACEMENT
            )
            planning_bytes, _ = self._artifact_bytes(
                job_id, CorrectionArtifactKind.PLANNING_EVIDENCE
            )
        else:
            try:
                planning_bytes, record_bytes = replan_artifacts(
                    self._store,
                    job_id,
                    route_index=route_index,
                    service_id=route_chain[route_index],
                )
            except AutomaticPlacementError as error:
                raise ReviewedAuthorizationError(
                    "automatic placement route binding changed"
                ) from error
            record_media_type = AUTOMATIC_PLACEMENT_MEDIA_TYPE
        request = self._stored_request_without_references(job_id)
        if record_media_type != AUTOMATIC_PLACEMENT_MEDIA_TYPE or (
            job.request_sha256 != self._request_digest(job_id)
        ):
            raise ReviewedAuthorizationError("automatic placement artifact binding changed")
        try:
            verified = verify_stored_record(
                record_bytes=record_bytes,
                planning_evidence=planning_bytes,
                request=request,
                job_id=job_id,
                job_actor_id=actor_id,
                request_sha256=job.request_sha256,
                planning=settings.placement_planning,
                guard=settings.placement_semantic_guard,
                limits=automatic_add,
                config_sha256=self._config_sha256,
                policy_sha256=policy_sha256(request.policy),
                resolved=self._resolved,
            )
            _, _, _, auto_references = planning_inputs_with_references(planning_bytes)
            if auto_references is not None and auto_references.placement_response_sha256s:
                verify_stored_replies(
                    self._store,
                    job_id,
                    {"placement": auto_references.placement_response_sha256s},
                )
                raw_planning = _decode_planning_dict(planning_bytes)
                verify_placement_pictures(
                    self._store,
                    job_id,
                    audit_receipt_view(parse_audit_receipt(raw_planning.get("placement_receipt"))),
                )
        except (AutomaticPlacementError, StoredReplyError, ValueError, TypeError) as error:
            raise ReviewedAuthorizationError("automatic placement binding changed") from error
        if (
            verified.record.service_id != route_chain[route_index]
            or verified.record.editor_seed != correction.review.placement_editor_seed
        ):
            raise ReviewedAuthorizationError("automatic placement route binding changed")
        return verified, request

    def _resolve_automatic_placement(
        self, job_id: str, *, actor_id: str
    ) -> RegistryResolvedPlacement | None:
        from image_correction.audit_plan import PlacementPlanData
        from image_correction.automatic_placement import proposal_id_for

        found = self._verified_automatic(job_id, actor_id=actor_id)
        if found is None:
            return None
        verified, request = found
        job = self._store.get_job(job_id)
        assert job is not None
        plan = PlacementPlanData.validate_payload(
            verified.derived.plan_payload,
            context=AuditPlanValidationContext(
                original_prompt=request.original_prompt, policy=request.policy
            ),
        )
        return RegistryResolvedPlacement(
            job_id=job_id,
            actor_id=actor_id,
            proposal_id=proposal_id_for(job_id, verified.record_sha256),
            proposal_sha256=verified.record_sha256,
            config_sha256=self._config_sha256,
            policy_sha256=policy_sha256(request.policy),
            plan_sha256=verified.derived.plan_sha256,
            edit_ids=frozenset(edit.id for edit in plan.edits),
            region_ids=frozenset(
                region.id for region in plan.regions if region.kind is RegionKind.PLACEMENT
            ),
            deadline_at=job.deadline_at,
            evaluated_at=self._now(),
            service_id=verified.record.service_id,
            capability_id=verified.record.capability_id,
            editor_seed=verified.record.editor_seed,
            automatic=True,
            _key=_PLACEMENT_RESOLUTION_KEY,
        )

    def _resolve_editor_placement(
        self, job_id: str, *, actor_id: str
    ) -> RegistryResolvedEditorPlacement | None:
        """Resolve the editor-placed ADD authority of an automatic job (decisions 148, 289a).

        Only a deployment whose automatic ADD mode is ``editor_placed`` and a job whose one
        durable review bundle holds a schema 0.6 plan qualify; any other job resolves to
        None. The stored bytes are untrusted: the stored request rebuilds the validation
        context, and the plan is re-validated and re-hashed at every resolution.
        """
        from image_correction.audit_plan import EDITOR_PLACED_SCHEMA_VERSION

        if not isinstance(self._resolved, ResolvedRuntimeSettings):
            return None
        correction = self._resolved.settings.correction
        automatic_add = None if correction is None else correction.review.automatic_add
        if (
            correction is None
            or correction.review.mode != "automatic"
            or automatic_add is None
            or not correction.editor_placed_mode
        ):
            return None
        records = [
            item
            for item in self._store.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
        ]
        if not records:
            return None
        if len(records) != 1:
            raise ReviewedAuthorizationError("editor-placed review evidence is ambiguous")
        try:
            payload = _review_bundle_payload(self._store.read_artifact(records[0].artifact_id))
        except (TypeError, ValueError) as error:
            raise ReviewedAuthorizationError("editor-placed review bundle is invalid") from error
        plan_payload = payload.get("audit_plan")
        if (
            not isinstance(plan_payload, dict)
            or plan_payload.get("schema_version") != EDITOR_PLACED_SCHEMA_VERSION
        ):
            return None
        job = self._store.get_job(job_id)
        if (
            job is None
            or job.actor_id != actor_id
            or job.candidate_review_mode != "automatic"
            or job.cancel_requested
            or job.state
            not in {
                CorrectionJobState.SUBMITTED,
                CorrectionJobState.QUEUED,
                CorrectionJobState.PLANNING,
                CorrectionJobState.AWAITING_PLAN_REVIEW,
                CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
                CorrectionJobState.CANDIDATE_QUEUED,
                CorrectionJobState.CANDIDATE_RUNNING,
            }
            or self._now() >= job.deadline_at
        ):
            raise ReviewedAuthorizationError("editor-placed job binding changed")
        request = self._stored_request_without_references(job_id)
        if job.request_sha256 != self._request_digest(job_id) or (
            payload.get("request_id") != job_id
            or payload.get("original_prompt_sha256")
            != hashlib.sha256(request.original_prompt.encode()).hexdigest()
            or payload.get("policy_sha256") != policy_sha256(request.policy)
        ):
            raise ReviewedAuthorizationError("editor-placed review binding changed")
        try:
            plan = AuditPlan.validate_payload(
                plan_payload,
                context=AuditPlanValidationContext(
                    original_prompt=request.original_prompt,
                    policy=request.policy,
                    editor_placed_permitted=True,
                ),
            )
        except (TypeError, ValueError) as error:
            raise ReviewedAuthorizationError("editor-placed plan is invalid") from error
        plan_sha256 = plan_sha256_of(plan)
        if plan_sha256 != payload.get("audit_plan_sha256"):
            raise ReviewedAuthorizationError("editor-placed plan canonical hash mismatch")
        return RegistryResolvedEditorPlacement(
            job_id=job_id,
            actor_id=actor_id,
            config_sha256=self._config_sha256,
            policy_sha256=policy_sha256(request.policy),
            plan_sha256=plan_sha256,
            edit_ids=frozenset(edit.id for edit in plan.edits),
            region_ids=frozenset(region.id for region in plan.regions),
            deadline_at=job.deadline_at,
            evaluated_at=self._now(),
            _key=_PLACEMENT_RESOLUTION_KEY,
        )

    def _require_plan_authority(self, source: PlannerEvidenceSource) -> None:
        """Refuse a source the profile gives no plan authority; no readable profile gives none."""

        require_reviewed_plan_authority(
            source,
            self._resolved.settings.verification.attesting_providers
            if isinstance(self._resolved, ResolvedRuntimeSettings)
            else (),
        )

    def _bind_cloud_provenance(
        self,
        authorization: ReviewedExecutionAuthorization,
        provenance: ReviewedPlanProvenance,
        authority: RegistryResolvedPlacement,
    ) -> None:
        """Decision 555: cloud provenance names the audit receipt of this authority.

        The bundle of a placement child holds no receipt, so the provider, model and evidence
        source the provenance claims are compared with the stored planning evidence of the
        authority itself: the proposal (human placement, whose stored receipt it already matched)
        or the planning evidence's receipt (automatic placement).
        """

        from image_correction.audit_receipt import (
            AUDIT_EVIDENCE_SOURCES,
            audit_receipt_view,
            parse_audit_receipt,
            require_picture_evidence,
        )
        from image_correction.automatic_placement import AUTOMATIC_PROPOSAL_PREFIX
        from image_correction.reviewed_placement import (
            strict_placement_json,
            validate_stored_proposal,
        )

        correction = (
            self._resolved.settings.correction
            if isinstance(self._resolved, ResolvedRuntimeSettings)
            else None
        )
        if correction is None:
            raise ReviewedAuthorizationError("authorization audit receipt binding changed")
        limit = correction.service.max_metadata_bytes
        source: str | None
        try:
            if authority.proposal_id.startswith(AUTOMATIC_PROPOSAL_PREFIX):
                found = self._verified_automatic(
                    authorization.job_id, actor_id=authorization.actor_id
                )
                if found is None:
                    raise ValueError("automatic placement evidence is unavailable")
                raw = strict_placement_json(
                    found[0].planning_evidence,
                    max_bytes=correction.service.max_stopped_placement_evidence_bytes,
                )
                view = audit_receipt_view(parse_audit_receipt(raw.get("placement_receipt")))
                require_picture_evidence(view)
                provider, model, source = view.provider_id, view.model_id, view.evidence_source
            else:
                proposal = validate_stored_proposal(
                    self._store,
                    authority.proposal_id,
                    config_sha256=self._config_sha256,
                    evaluated_at=self._now(),
                    max_metadata_bytes=limit,
                )
                provider, model = proposal.planner_provider_id, proposal.planner_model_id
                source = AUDIT_EVIDENCE_SOURCES.get(provider)
            expected_source = receipt_planner_source(source or "")
            self._require_plan_authority(expected_source)
        except (
            AuditReceiptError,
            ValueError,
            TypeError,
            KeyError,
            CorrectionJobStoreError,
        ) as error:
            raise ReviewedAuthorizationError(
                "authorization audit receipt binding changed"
            ) from error
        if (
            not same_stored_identity(provenance.planner_provider_id, provider)
            or provenance.planner_model_id != model
            or provenance.evidence_source is not expected_source
        ):
            raise ReviewedAuthorizationError("authorization audit receipt binding changed")

    def _validate_automatic_support(
        self,
        authorization: ReviewedExecutionAuthorization,
        evidence: SupportAssemblyEvidence | None,
    ) -> None:
        """Bind the support recipe of an automatic ADD to the re-derived selection."""
        from image_correction.automatic_placement import (
            AutomaticPlacementError,
            protected_mask_pngs,
        )

        found = self._verified_automatic(authorization.job_id, actor_id=authorization.actor_id)
        correction = (
            self._resolved.settings.correction
            if isinstance(self._resolved, ResolvedRuntimeSettings)
            else None
        )
        if found is None or correction is None or evidence is None:
            raise ReviewedAuthorizationError("authorization placement support recipe changed")
        verified, request = found
        try:
            masks = protected_mask_pngs(
                verified.derived.protected_boxes,
                width=request.source_size.width,
                height=request.source_size.height,
            )
        except (AutomaticPlacementError, ValueError, TypeError) as error:
            raise ReviewedAuthorizationError(
                "authorization placement support recipe changed"
            ) from error
        if (
            evidence.reviewed_by != AUTOMATIC_REVIEWER_ID
            or evidence.protected_masks != masks
            or not evidence.protected_evidence_complete
            or evidence.accepted_candidates
            or evidence.approved_global_region_ids
            or authorization.support_request.max_image_pixels != correction.service.max_image_pixels
        ):
            raise ReviewedAuthorizationError("authorization placement support recipe changed")

    def _request_digest(self, job_id: str) -> str:
        request_bytes, _ = self._artifact_bytes(job_id, CorrectionArtifactKind.REQUEST)
        source_bytes, _ = self._artifact_bytes(job_id, CorrectionArtifactKind.SOURCE_IMAGE)
        reference_bytes, _ = self._artifact_bytes(
            job_id, CorrectionArtifactKind.REFERENCE_BUNDLE, required=False
        )
        mask_bytes, _ = self._artifact_bytes(
            job_id, CorrectionArtifactKind.USER_MASK, required=False
        )
        return correction_request_digest(request_bytes, source_bytes, reference_bytes, mask_bytes)

    def _stored_request_without_references(
        self, job_id: str
    ) -> CorrectionRequest | CorrectionRequestV06:
        """Parse the stored request of an automatic ADD job; references are refused."""
        request_bytes, _ = self._artifact_bytes(job_id, CorrectionArtifactKind.REQUEST)
        source_bytes, source_media_type = self._artifact_bytes(
            job_id, CorrectionArtifactKind.SOURCE_IMAGE
        )
        reference_bytes, _ = self._artifact_bytes(
            job_id, CorrectionArtifactKind.REFERENCE_BUNDLE, required=False
        )
        try:
            if reference_bytes:
                raise ValueError("automatic placement does not accept reference images")
            raw = _strict_json(request_bytes)
            request_type: type[CorrectionRequest | CorrectionRequestV06] = (
                CorrectionRequestV06 if raw.get("schema_version") == "0.6" else CorrectionRequest
            )
            request = validate_json_bounded(
                request_type,
                request_bytes,
                strict=True,
                extra="forbid",
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            if request.request_id != job_id or request.explicit_reference_ids:
                raise ValueError("stored request differs from the job")
            validate_encoded_image_header(
                source_bytes,
                expected_sha256=request.source_sha256,
                expected_width=request.source_size.width,
                expected_height=request.source_size.height,
                expected_media_type=source_media_type,
                max_image_pixels=request.source_size.width * request.source_size.height,
            )
        except (ValueError, TypeError) as error:
            raise ReviewedAuthorizationError("stored automatic request is invalid") from error
        return request

    def _auto_reference_owner(
        self, authorization: ReviewedExecutionAuthorization, evidence: AutoReferenceEvidence | None
    ) -> str:
        """Resolve the parent only through the exact attested, claimed F4 child."""
        publication = self._store.placement_for_child(authorization.job_id)
        if publication is None:
            return authorization.job_id
        from image_correction.reviewed_placement import validate_stored_proposal

        if (
            not isinstance(self._resolved, ResolvedRuntimeSettings)
            or self._resolved.settings.correction is None
        ):
            raise AutoReferenceRevokedError("parent automatic references require resolved settings")
        proposal = validate_stored_proposal(
            self._store,
            publication.proposal_id,
            config_sha256=self._config_sha256,
            evaluated_at=self.auto_reference_now(),
            max_metadata_bytes=self._resolved.settings.correction.service.max_metadata_bytes,
        )
        if proposal.auto_references is None:
            return authorization.job_id
        if (
            proposal.auto_references != evidence
            or proposal.parent_actor_id != authorization.actor_id
            or proposal.child_request.request_id != authorization.job_id
            or self.resolve_placement(authorization.job_id, actor_id=authorization.actor_id) is None
        ):
            raise AutoReferenceRevokedError("parent automatic reference placement binding changed")
        return proposal.parent_job_id

    def edit_rewrite(
        self, authorization: ReviewedExecutionAuthorization
    ) -> EditRewriteBinding | None:
        """The job's admitted edit rewrite, re-read from its durable, hash-bound review bundle.

        R3-MERGED-VLM M3b. The stored bundle is the only source: it is re-resolved on every call
        (no cache beyond one evaluation scope), and its digest must equal the digest the
        authorization was minted against, so a rewrite swapped after minting changes the bytes
        and is refused here (``ReviewedAuthorizationError``), never replaced by the compiled
        text. ``None`` means the bundle carries no rewrite (merged step off, or refused).
        """

        binding = self._stored_review_binding(authorization.job_id, authorization.audit_context)
        if binding["sha256"] != authorization.review_bundle_sha256:
            raise ReviewedAuthorizationError("authorization review bundle hash changed")
        rewrite = binding["edit_rewrite"]
        if rewrite is not None and not isinstance(rewrite, EditRewriteBinding):
            raise ReviewedAuthorizationError("stored edit rewrite is invalid")
        return rewrite

    def auto_reference_material(
        self, authorization: ReviewedExecutionAuthorization
    ) -> AutoReferenceMaterial | None:
        """Resolve automatic evidence, frozen metadata and image locators (R3-A3).

        The evidence comes only from the hash-bound review bundle; the bundle, every
        member locator and every audit and placement reply the evidence names come
        from this job's stored artifacts, or the attested F4 parent's artifacts (190c).
        Parent identity, immutable proposal and child claim are re-resolved each time;
        there is no alternate bundle source or text-only fallback. Metadata is rechecked
        (self-hash, owner,
        ledger, member set, sizes and media types; T9). Actual image bytes are read and
        hash-checked only inside dispatch. None means the job has no automatic evidence
        (references off). Purged images (T11) fail closed, and a bundle whose rights
        have expired is purged now and fails closed.

        Derivations repeated inside this one call share a single evaluation; the
        purge state, rights expiry and registry reads stay live.
        """
        with self._evaluation_scope():
            return self._auto_reference_material(authorization)

    def _auto_reference_material(
        self, authorization: ReviewedExecutionAuthorization
    ) -> AutoReferenceMaterial | None:
        from image_correction.auto_reference_artifacts import (
            StoredReplyError,
            bundle_belongs_to_job,
            purge_and_report,
            verify_stored_judge_replies,
            verify_stored_replies,
        )
        from image_correction.auto_reference_client import (
            AutoReferenceClientError,
            parse_stored_bundle,
        )
        from image_correction.auto_references import AutoReferenceMaterial

        authorization = self._fresh_auto_reference_authorization(authorization)
        job_id = authorization.job_id
        binding = self._stored_review_binding(job_id, authorization.audit_context)
        if binding["sha256"] != authorization.review_bundle_sha256:
            raise ReviewedAuthorizationError("authorization review bundle hash changed")
        evidence = binding["auto_references"]
        job_id = self._auto_reference_owner(authorization, evidence)
        if evidence is None:
            return None
        try:
            verify_stored_judge_replies(self._store, job_id, evidence.judge_receipt)
            negation = evidence.negation_judgement
            if negation is not None:
                # Option 4: the VLM negation reply binds a stored reply even without a bundle.
                verify_stored_replies(
                    self._store, job_id, {"negation_judgement": negation.reply_sha256s}
                )
            merged = evidence.merged_concepts
            if merged is not None:
                # R3-MERGED-VLM: the concept verdicts bind their stored replies, bundle or not.
                verify_stored_replies(self._store, job_id, {"merged_vlm": merged.reply_sha256s})
            if evidence.bundle_sha256 is None:
                return AutoReferenceMaterial(evidence=evidence, bundle=None)
            if self._store.auto_reference_purge_state(job_id) != "none":
                raise ReviewedAuthorizationError("automatic reference images were purged")
            verify_stored_replies(
                self._store,
                job_id,
                {
                    "reference_audit": evidence.audit_response_sha256s,
                    "placement": evidence.placement_response_sha256s,
                },
            )
            bundle_bytes, media_type = self._artifact_bytes(
                job_id, CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE
            )
            if media_type != "application/json":
                raise ValueError("stored automatic bundle media type changed")
            bundle = parse_stored_bundle(bundle_bytes)
            if (
                not bundle_belongs_to_job(self._store, job_id, bundle)
                or bundle.ledger_sha256 != binding["ledger_sha256"]
            ):
                raise ValueError("stored automatic bundle belongs to another job")
            if bundle.expires_at <= self._now():
                # T11: rights expiry purges the images before anything else reads them.
                purge_and_report(self._store, job_id, reason="rights_expired")
                raise ReviewedAuthorizationError("automatic reference rights have expired")
            members = {
                entry.blob.blob_id: entry.blob
                for keyword in bundle.keywords
                for entry in keyword.entries
            }
            blobs: dict[str, AutoReferenceBlob] = {}
            for record in self._store.artifacts_for_job(job_id):
                if record.kind is not CorrectionArtifactKind.AUTO_REFERENCE_IMAGE:
                    continue
                blob = members.get(record.sha256)
                if (
                    record.job_id != job_id
                    or record.sha256 in blobs
                    or blob is None
                    or record.media_type != blob.media_type
                    or record.size_bytes != blob.byte_size
                ):
                    raise ValueError("stored automatic reference image changed")
                blobs[record.sha256] = AutoReferenceBlob(
                    job_id,
                    bundle.bundle_id,
                    record.artifact_id,
                    record.sha256,
                    record.media_type,
                    blob.width,
                    blob.height,
                    record.size_bytes,
                    authorization.authorization_id,
                    authorization.service_id,
                )
            # The material rechecks the evidence identity and the exact member set.
            return AutoReferenceMaterial(
                evidence=evidence,
                bundle=bundle,
                blobs=MappingProxyType(blobs),
                owner_job_id=job_id,
            )
        except (
            AutoReferenceClientError,
            CorrectionJobConflictError,
            CorrectionJobStoreError,
            StoredReplyError,
            ValueError,
        ) as error:
            raise ReviewedAuthorizationError("automatic reference material changed") from error

    def _fresh_auto_reference_authorization(
        self,
        claim: ReviewedExecutionAuthorization,
    ) -> ReviewedExecutionAuthorization:
        if type(claim) is not ReviewedExecutionAuthorization:
            raise AutoReferenceRevokedError("automatic reference authorization is not registered")
        try:
            self.auto_reference_now()
            current = self.resolve(claim.authorization_id, actor_id=claim.actor_id)
            if current is None or current != claim:
                raise ValueError("authorization differs")
            return current
        except (ReviewedAuthorizationError, CorrectionJobStoreError, ValueError, TypeError):
            raise AutoReferenceRevokedError(
                "automatic reference authorization is stale or unregistered"
            ) from None

    def auto_reference_now(self) -> datetime:
        value = self._now()
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise AutoReferenceRevokedError("automatic reference clock is invalid")
        return value

    def require_auto_reference_current(self, job_id: str) -> None:
        """Recheck the irreversible token before a subcall inside an admitted use."""
        from image_correction.correction_jobs import AutoReferenceRevokedError

        if self._store.auto_reference_purge_state(job_id) != "none":
            raise AutoReferenceRevokedError("automatic reference authority revoked")

    def auto_reference_use(
        self,
        authorization: ReviewedExecutionAuthorization,
        material: AutoReferenceMaterial,
    ) -> AutoReferenceUse | None:
        """Mint the use authority bound to the exact job bundle and its purge token."""
        if material.bundle is None:
            return None
        authorization = self._fresh_auto_reference_authorization(authorization)
        settings = self._reference_settings
        if settings is None or settings.mode != "auto":
            raise AutoReferenceRevokedError(
                "automatic reference use requires explicit lease settings"
            )
        current = self.auto_reference_material(authorization)
        if current is None or current != material:
            raise AutoReferenceRevokedError("automatic reference mint evidence differs")
        owner_job_id = current.storage_job_id
        assert owner_job_id is not None
        records = [
            item
            for item in self._store.artifacts_for_job(owner_job_id)
            if item.kind is CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE
        ]
        if len(records) != 1:
            raise ReviewedAuthorizationError("automatic reference bundle binding changed")
        use = AutoReferenceUse(self, _key=_AUTO_REFERENCE_MINT)
        self._auto_reference_uses[use] = _AutoReferenceGrant(
            authorization,
            records[0].sha256,
            material,
            settings,
        )
        self._check_auto_reference_grant(use)
        return use

    def _auto_reference_grant(self, use: AutoReferenceUse) -> _AutoReferenceGrant:
        if type(use) is not AutoReferenceUse or use not in self._auto_reference_uses:
            raise AutoReferenceRevokedError("automatic reference use is not registered")
        grant = self._auto_reference_uses[use]
        if grant.origin_pid != os.getpid():
            raise AutoReferenceRevokedError(
                "automatic reference authority belongs to another process"
            )
        return grant

    def _check_auto_reference_grant(self, use: AutoReferenceUse) -> datetime:
        """Read lifetime and digest from verified registry evidence on every check."""
        grant = self._auto_reference_grant(use)
        with self._evaluation_scope():
            return self._check_auto_reference_grant_scoped(grant)

    def _check_auto_reference_grant_scoped(self, grant: _AutoReferenceGrant) -> datetime:
        from image_correction.auto_reference_client import AutoReferenceClientError

        authorization = self._fresh_auto_reference_authorization(grant.authorization)
        try:
            self.require_auto_reference_current(authorization.job_id)
            current = self.auto_reference_material(authorization)
            if current is None or current != grant.material or current.bundle is None:
                raise ValueError("automatic reference material or parent binding changed")
            data, media_type = self._artifact_bytes(
                grant.reference_job_id, CorrectionArtifactKind.AUTO_REFERENCE_BUNDLE
            )
            bundle = current.bundle
            if (
                media_type != "application/json"
                or hashlib.sha256(data).hexdigest() != grant.bundle_sha256
                or bundle.expires_at <= self.auto_reference_now()
            ):
                raise ValueError("automatic reference evidence changed or expired")
            expiry = bundle.expires_at
            if authorization.expires_at is not None:
                expiry = min(expiry, authorization.expires_at)
            expiry -= timedelta(seconds=bounded_offset(grant.settings.expiry_safety_margin_seconds))
            if expiry <= self.auto_reference_now():
                raise ValueError("automatic reference expiry safety margin reached")
            return expiry
        except (
            ReviewedAuthorizationError,
            CorrectionJobStoreError,
            AutoReferenceClientError,
            ValueError,
        ) as error:
            raise AutoReferenceRevokedError(
                "automatic reference authority revoked or expired"
            ) from error

    @contextmanager
    def _dispatch_auto_reference_grant(
        self,
        use: AutoReferenceUse,
        consumer: Callable[..., object],
    ) -> Iterator[None]:
        grant = self._auto_reference_grant(use)
        expires_at = self._check_auto_reference_grant(use)
        deadline = min(
            expires_at,
            self.auto_reference_now()
            + timedelta(
                seconds=bounded_offset(
                    grant.settings.use_lease_ttl_seconds
                    - grant.settings.expiry_safety_margin_seconds
                ),
            ),
        )
        assert grant.material.bundle is not None
        with (
            self._store.bound_auto_reference_lease(
                use=use,
                job_id=grant.reference_job_id,
                bundle_id=grant.material.bundle.bundle_id,
                blob_sha256s=frozenset(grant.material.blobs),
                consumer=consumer,
                route=grant.authorization.service_id,
                authorization_id=grant.authorization.authorization_id,
                bundle_artifact_sha256=grant.bundle_sha256,
                deadline=deadline,
            ) as lease,
            dispatch_scope(self, use, lease, consumer),
        ):
            yield

    def bind_auto_reference_allocation(
        self, use: AutoReferenceUse, prepared: PreparedAutoReferences
    ) -> None:
        grant = self._auto_reference_grant(use)
        self._check_auto_reference_grant(use)
        if grant.allocation or prepared.overlay.service_id != grant.authorization.service_id:
            raise AutoReferenceRevokedError("automatic reference allocation route differs")
        images = [value.image for value in prepared.images.values()]
        images.extend(value.image for value in prepared.identity_items)
        for image in images:
            if image.blob != grant.material.blobs.get(image.blob.sha256) or image.transforms:
                raise AutoReferenceRevokedError("automatic reference allocation material differs")
        grant.images.update(images)
        # A value in a WeakKeyDictionary must not strongly retain its own weak key.
        grant.allocation.append(replace(prepared, use=None))

    def validate_auto_reference_image(
        self, use: AutoReferenceUse, image: AutomaticReferenceImage
    ) -> None:
        grant = self._auto_reference_grant(use)
        self._check_auto_reference_grant(use)
        try:
            admitted = type(image) is AutomaticReferenceImage and image in grant.images
        except (TypeError, ValueError):
            admitted = False
        if not admitted:
            raise AutoReferenceRevokedError("automatic reference image is outside the allocation")

    def register_auto_reference_transform(
        self,
        use: AutoReferenceUse,
        original: AutomaticReferenceImage,
        transformed: AutomaticReferenceImage,
    ) -> None:
        self.validate_auto_reference_image(use, original)
        if transformed.blob != original.blob or transformed.transforms[:-1] != original.transforms:
            raise AutoReferenceRevokedError("automatic reference transform source differs")
        self._auto_reference_grant(use).images.add(transformed)

    def validate_auto_reference_request(self, use: AutoReferenceUse, request: object) -> None:
        from image_correction.editor_contracts import EditRequest, ImagePayload

        grant = self._auto_reference_grant(use)
        if not isinstance(request, EditRequest) or not grant.allocation:
            raise AutoReferenceRevokedError("automatic reference request allocation is missing")
        prepared = grant.allocation[0]
        # E1c: a user-supplied reference is a plain payload whose id and role derive from its
        # own digest; it never carries automatic authority and is checked by its attach seam.
        automatic = tuple(
            item
            for item in request.references
            if not (
                type(item.image) is ImagePayload
                and is_user_supplied_binding(
                    item.reference_id, item.role, item.image.descriptor.sha256
                )
            )
        )
        if request.capabilities.capability_id != grant.authorization.capability_id or set(
            prepared.images
        ) != {item.reference_id for item in automatic}:
            raise AutoReferenceRevokedError("automatic reference request scope differs")
        for item in automatic:
            if (
                type(item.image) is not AutomaticReferenceImage
                or item.image.blob != prepared.images[item.reference_id].image.blob
            ):
                raise AutoReferenceRevokedError("automatic reference request material differs")
            self.validate_auto_reference_image(use, item.image)

    def validate_auto_reference_prepared(
        self, use: AutoReferenceUse, prepared: PreparedAutoReferences
    ) -> None:
        grant = self._auto_reference_grant(use)
        self._check_auto_reference_grant(use)
        if grant.allocation != [replace(prepared, use=None)]:
            raise AutoReferenceRevokedError("automatic reference prepared allocation differs")

    def bind_auto_reference_whole_verification(
        self, use: AutoReferenceUse, prepared_sets: tuple[PreparedAutoReferences, ...]
    ) -> None:
        """Admit prior pass carriers for verification under the same current authority.

        Editor request validation stays exact to its allocation. No new editor inputs
        or rights are granted; all carriers already belong to validated pass grants.
        """
        target = self._auto_reference_grant(use)
        self._check_auto_reference_grant(use)
        images: list[AutomaticReferenceImage] = []
        for prepared in prepared_sets:
            if prepared.use is None:
                raise AutoReferenceRevokedError("whole verification reference authority missing")
            self.validate_auto_reference_prepared(prepared.use, prepared)
            source = self._auto_reference_grant(prepared.use)
            if source.authorization != target.authorization or source.material != target.material:
                raise AutoReferenceRevokedError("whole verification reference authority differs")
            images.extend(item.image for item in prepared.images.values())
        target.images.update(images)

    def store_auto_reference_replies(
        self,
        authorization: ReviewedExecutionAuthorization,
        replies: Sequence[JudgeReply],
    ) -> None:
        """Store every received identity reply with the authorization's job (T9).

        Called before the route record names the digests; a storage failure propagates
        and fails the attempt rather than leave a digest without its reply.
        """
        from image_correction.auto_reference_artifacts import StoredReply, store_replies

        store_replies(
            self._store,
            authorization.job_id,
            tuple(
                StoredReply(stage="reference_identity", sha256=item.sha256, content=item.content)
                for item in replies
            ),
        )

    def resolve_authority(
        self, authorization: ReviewedExecutionAuthorization
    ) -> RegistryResolvedReview:
        """Resolve again before promoting parsed or stored data to visual authority."""
        stored = self.resolve(authorization.authorization_id, actor_id=authorization.actor_id)
        if stored is None:
            raise ReviewedAuthorizationError("authorization is not registered")
        if stored != authorization:
            raise ReviewedAuthorizationError("authorization manifest differs from registry payload")
        return self.resolve_review_bundle(
            stored.job_id,
            actor_id=stored.actor_id,
            expected_bundle_sha256=stored.review_bundle_sha256,
            audit_context=stored.audit_context,
        )

    def resolve_manifest(self, payload: bytes) -> ReviewedExecutionAuthorization:
        """Parse external bytes and require the exact revalidated registry authorization."""
        wire = validate_json_bounded(
            _AuthorizationWire,
            _canonical_json(_strict_json(payload)),
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        parsed = _decode_authorization(
            payload,
            placement_authority=self.resolve_placement(wire.job_id, actor_id=wire.actor_id),
        )
        self.resolve_authority(parsed)
        return parsed

    def validate_destination_now(
        self,
        authorization: ReviewedExecutionAuthorization,
        *,
        destination_references: BoundReferenceContext,
    ) -> None:
        """Recheck persisted review and current destination rights before transport."""

        record = self._store.authorization_for_job_route(
            authorization.job_id, authorization.service_id
        )
        if record is None or self._load(record) != authorization:
            raise ReviewedAuthorizationError("reviewed route authorization changed")
        placement = self.resolve_placement(authorization.job_id, actor_id=authorization.actor_id)
        if type(placement) is RegistryResolvedEditorPlacement:
            # Decision 289a: no proposal, dispatch row or route binding exists; the claim
            # is the job itself (the mask-free route is checked at assembly preflight).
            job = self._store.get_job(authorization.job_id)
            if (
                job is None
                or job.state is not CorrectionJobState.CANDIDATE_RUNNING
                or job.cancel_requested
                or self._now() >= job.deadline_at
            ):
                raise ReviewedAuthorizationError("placement dispatch claim is not current")
        elif placement is not None:
            assert isinstance(placement, RegistryResolvedPlacement)
            job = self._store.get_job(authorization.job_id)
            # An automatic selection has no F4 dispatch row; its claim is the job itself,
            # which the re-derived authority already binds to this actor and request.
            from image_correction.automatic_placement import AUTOMATIC_PROPOSAL_PREFIX

            automatic = placement.proposal_id.startswith(AUTOMATIC_PROPOSAL_PREFIX)
            dispatch = None if automatic else self._store.placement_dispatch(placement.proposal_id)
            if (
                job is None
                or job.state is not CorrectionJobState.CANDIDATE_RUNNING
                or job.cancel_requested
                or self._now() >= job.deadline_at
                or (
                    not automatic
                    and (
                        dispatch is None
                        or dispatch.child_job_id != authorization.job_id
                        or dispatch.authorization_id != authorization.authorization_id
                    )
                )
                or placement.service_id != authorization.service_id
                or placement.capability_id != authorization.capability_id
            ):
                raise ReviewedAuthorizationError("placement dispatch claim is not current")
        self._validate(authorization, destination_references=destination_references)

    def prepare_destination_dispatch(
        self,
        authorization: ReviewedExecutionAuthorization,
        *,
        destination_references: BoundReferenceContext,
    ) -> DestinationDispatchAdmission:
        """Perform blocking durable checks before minting one dispatch witness."""

        self.validate_destination_now(authorization, destination_references=destination_references)
        with self._dispatch_lock:
            if authorization.authorization_id in self._revoked_dispatch_authorizations:
                raise ReviewedAuthorizationError("destination dispatch authorization revoked")
            admission = DestinationDispatchAdmission()
            self._dispatch_admissions[admission] = authorization
            return admission

    def revoke_destination_dispatch(self, authorization_id: str) -> None:
        """Permanently refuse future admissions in this registry (decision 176a).

        Revocation observed at final synchronous admission refuses dispatch.
        Consumed authority is already handed off and is not recalled: revocation
        completing on another thread after admission may precede that one SDK
        invocation. The route also refuses cancellation/deadlines observed by its
        final guard; store-only cancellation from another process is read during
        preparation. This method adds no durable cross-process revocation.
        """

        with self._dispatch_lock:
            self._revoked_dispatch_authorizations.add(authorization_id)

    def admit_destination_dispatch(
        self,
        admission: DestinationDispatchAdmission,
        authorization: ReviewedExecutionAuthorization,
    ) -> None:
        """Consume exact registry authority with live checks and no durable I/O."""

        with self._dispatch_lock:
            if type(admission) is not DestinationDispatchAdmission:
                raise ReviewedAuthorizationError("destination dispatch admission invalid")
            stored = self._dispatch_admissions.pop(admission, None)
            if (
                stored is not authorization
                or authorization.config_sha256 != self._config_sha256
                or authorization.authorization_id in self._revoked_dispatch_authorizations
                or (
                    authorization.expires_at is not None and self._now() >= authorization.expires_at
                )
            ):
                raise ReviewedAuthorizationError("destination dispatch admission refused")

    def _load(self, record: CorrectionAuthorizationRecord) -> ReviewedExecutionAuthorization:
        scope = self._active_scope()
        if scope is None:
            return self._load_uncached(record)
        # The record is read live by the caller; an unchanged record in the same call
        # shares one validation, a changed or replaced record is validated afresh.
        for known, loaded in scope.loads:
            if known == record:
                return loaded
        loaded = self._load_uncached(record)
        scope.loads.append((record, loaded))
        return loaded

    def _load_uncached(
        self, record: CorrectionAuthorizationRecord
    ) -> ReviewedExecutionAuthorization:
        try:
            _validate_authorization(record)
        except (TypeError, ValueError) as error:
            raise ReviewedAuthorizationError("authorization index is invalid") from error
        if record.config_sha256 != self._config_sha256:
            raise ReviewedAuthorizationError("authorization is stale for current configuration")
        limit = self._placement_metadata_limit(record.job_id)
        if limit is not None:
            metadata = [
                item
                for item in self._store.artifacts_for_job(record.job_id)
                if item.artifact_id == record.payload_artifact_id
            ]
            if len(metadata) != 1 or metadata[0].size_bytes > limit:
                raise ReviewedAuthorizationError(
                    "placement authorization metadata exceeds its bound"
                )
        payload = self._store.read_artifact(record.payload_artifact_id)
        authorization = _decode_authorization(
            payload,
            placement_authority=self.resolve_placement(record.job_id, actor_id=record.actor_id),
        )
        artifacts = [
            item
            for item in self._store.artifacts_for_job(authorization.job_id)
            if item.artifact_id == record.payload_artifact_id
        ]
        if len(artifacts) != 1 or (
            artifacts[0].job_id != authorization.job_id
            or artifacts[0].kind is not CorrectionArtifactKind.REVIEWED_AUTHORIZATION
            or artifacts[0].sha256 != hashlib.sha256(payload).hexdigest()
            or artifacts[0].size_bytes != len(payload)
        ):
            raise ReviewedAuthorizationError("authorization payload artifact binding changed")
        expected = _authorization_index(authorization, payload, artifacts[0].artifact_id)
        if record != expected:
            raise ReviewedAuthorizationError("authorization index and payload do not match")
        job = self._store.get_job(record.job_id)
        if (
            job is None
            or job.actor_id != record.actor_id
            or job.request_sha256 != record.request_sha256
        ):
            raise ReviewedAuthorizationError("authorization job binding is stale")
        if record.expires_at is not None and self._now() >= record.expires_at:
            raise ReviewedAuthorizationError("authorization destination rights have expired")
        plan = self._validate_review_binding(authorization)
        if plan is None:
            return authorization
        return replace(
            authorization,
            support_request=replace(authorization.support_request, edit_reference_plan=plan),
        )

    def _validate(
        self,
        authorization: ReviewedExecutionAuthorization,
        *,
        destination_references: BoundReferenceContext,
    ) -> None:
        if not isinstance(authorization, ReviewedExecutionAuthorization):
            raise TypeError("reviewed authorization is invalid")
        if not isinstance(destination_references, BoundReferenceContext):
            raise TypeError("destination references are invalid")
        _validate_sha256(authorization.config_sha256, "authorization config_sha256")
        if authorization.config_sha256 != self._config_sha256:
            raise ReviewedAuthorizationError("authorization config hash is stale")
        job = self._store.get_job(authorization.job_id)
        if job is None:
            raise ReviewedAuthorizationError("authorization job does not exist")
        expected_expiry = destination_references.expires_at
        if job.candidate_review_mode == "automatic":
            # R3-AUTO-MODE (D-A1): an automatic grant is bounded by the job deadline as
            # well as by destination rights; the stored record carries the earlier of both.
            expected_expiry = automatic_grant_expiry(expected_expiry, job.deadline_at)
        if authorization.expires_at != expected_expiry:
            raise ReviewedAuthorizationError("authorization destination expiry changed")
        if authorization.expires_at is not None:
            if authorization.expires_at.tzinfo is None:
                raise ReviewedAuthorizationError("authorization expiry lacks a timezone")
            if self._now() >= authorization.expires_at:
                raise ReviewedAuthorizationError("authorization destination rights have expired")
        if (
            job.actor_id != authorization.actor_id
            or job.request_sha256 != authorization.request_sha256
            or destination_references.correction_request.request_id != authorization.job_id
        ):
            raise ReviewedAuthorizationError("authorization job/request/actor binding changed")
        self._validate_review_binding(authorization)
        support = authorization.support_request
        plan = support.reviewed_plan.plan
        visual = authorization.visual_context
        audit_context = authorization.audit_context
        expected_reference_requirements = _validate_reference_requirement_scope(
            plan,
            destination_references,
            audit_context,
        )
        reference_ids = frozenset(expected_reference_requirements)
        if (
            audit_context.original_prompt != visual.original_prompt
            or audit_context.policy != support.policy
            or audit_context.reference_ids != reference_ids
            or set(audit_context.reference_requirement_allowlist) != reference_ids
        ):
            raise ReviewedAuthorizationError("authorization audit context binding changed")
        _validate_destination_references(support, destination_references)

    def _validate_review_binding(
        self, authorization: ReviewedExecutionAuthorization
    ) -> EditReferencePlan | None:
        """Check persisted authority on every load, independently of destination transport."""
        review_binding = self._stored_review_binding(
            authorization.job_id, authorization.audit_context
        )
        if review_binding["sha256"] != authorization.review_bundle_sha256:
            raise ReviewedAuthorizationError("authorization review bundle hash changed")
        support = authorization.support_request
        replay = support.reviewed_plan
        provenance = replay.provenance
        # R3 invariant I1 (decision 148): an edit that introduces content (a declared ADD,
        # or any edit touching an entity SOURCE does not show) is executable only under the
        # registry authority of an attested v2 F4 decision, whatever its label or region
        # family. A placement footprint or host subregion is otherwise allowed only for a
        # spatial edit of observed content. This runs at registration (operator, CLI and
        # jobs API all register here) and on every load, so an older stored authorization
        # without that authority refuses instead of being silently upgraded.
        content = plan_content(plan_edit_facts(replay.plan))
        if content == "forbidden":
            raise ReviewedAuthorizationError(
                "placement or host support requires an attested addition or an observed "
                "spatial edit"
            )
        if content == "introduces":
            addition_authority = self.resolve_placement(
                authorization.job_id, actor_id=authorization.actor_id
            )
            # Decision 289a adds the one other authority: the registry-resolved
            # editor-placed plan of an automatic job of an editor_placed deployment.
            if addition_authority is None or not authority_authorizes_plan(
                addition_authority, replay.plan, support.policy
            ):
                raise ReviewedAuthorizationError("addition requires attested placement authority")
        ledger_lineage = review_binding.get("ledger_lineage")
        if ledger_lineage is not None and (
            provenance.planner_provider_id != ledger_lineage.planner_provider_id
            or provenance.planner_model_id != ledger_lineage.planner_model_id
            or provenance.evidence_source is not ledger_lineage.evidence_source
            or provenance.reviewed_by != ledger_lineage.reviewer_id
            or authorization.service_id != ledger_lineage.child.service_id
            or authorization.capability_id != ledger_lineage.child.capability_id
            or authorization.expires_at != ledger_lineage.child.expires_at
            or authorization.created_at < ledger_lineage.reviewed_at
        ):
            raise ReviewedAuthorizationError("authorization ledger replay lineage changed")
        capabilities = support.capabilities
        if capabilities is None:
            raise ReviewedAuthorizationError("authorization requires an editor capability")
        try:
            self._require_plan_authority(provenance.evidence_source)
        except AuditReceiptError as error:
            raise ReviewedAuthorizationError(str(error)) from error
        receipt = review_binding["qwen_live_receipt"]
        cloud_receipt = review_binding.get("cloud_audit_receipt")
        if receipt is not None and cloud_receipt is not None:
            raise ReviewedAuthorizationError("authorization audit receipt binding changed")
        if receipt is not None and (
            provenance.planner_model_id != receipt.model_id
            or provenance.evidence_source is not PlannerEvidenceSource.QWEN_LIVE
        ):
            raise ReviewedAuthorizationError("authorization audit receipt binding changed")
        if cloud_receipt is not None and (
            provenance.planner_model_id != cloud_receipt.model_id
            or provenance.planner_provider_id != cloud_receipt.provider_id
            or provenance.evidence_source
            is not receipt_planner_source(cloud_receipt.evidence_source)
        ):
            raise ReviewedAuthorizationError("authorization audit receipt binding changed")
        if (
            receipt is None
            and cloud_receipt is None
            and provenance.evidence_source in CLOUD_LIVE_SOURCES
            and ledger_lineage is None
            and type(self.resolve_placement(authorization.job_id, actor_id=authorization.actor_id))
            is not RegistryResolvedPlacement
        ):
            # A cloud-audited plan with no receipt in its bundle is executable only under the
            # registry placement authority whose own evidence holds the receipt (decision 555),
            # and ``_bind_cloud_provenance`` ties the provenance to that receipt. The editor-placed
            # authority holds none (its receipt is the bundle's), so a stripped bundle never keeps
            # the live provenance.
            raise ReviewedAuthorizationError("authorization audit receipt binding changed")
        if (
            support.job_id != authorization.job_id
            or hashlib.sha256(support.source_bytes).hexdigest() != review_binding["source_sha256"]
            or support.source_image_id != review_binding["source_image_id"]
            or capabilities.capability_id != authorization.capability_id
            or provenance.plan_sha256 != review_binding["audit_plan_sha256"]
            or provenance.source_sha256 != review_binding["source_sha256"]
            or provenance.prompt_sha256 != review_binding["original_prompt_sha256"]
            or provenance.config_sha256 != authorization.config_sha256
            or policy_sha256(support.policy) != review_binding["policy_sha256"]
        ):
            raise ReviewedAuthorizationError("authorization support binding changed")
        visual = authorization.visual_context
        plan = replay.plan
        expected_kinds = tuple((item.id, item.kind) for item in plan.requirements)
        if (
            visual.requirement_kinds != expected_kinds
            or visual.reviewed_requirement_kinds != expected_kinds
            or review_binding["requirement_kinds"] != expected_kinds
        ):
            raise ReviewedAuthorizationError(
                "authorization requirement kinds differ from reviewed plan or ledger"
            )
        expected_inapplicable = plan_inapplicable_requirement_ids(plan)
        expected_knowledge = {
            item.record_id: {
                "applicability": item.applicability.value,
                "reason": item.reason,
            }
            for item in plan.knowledge_decisions
            if item.applicability is KnowledgeApplicability.APPLIED
        }
        if (
            visual.plan_id != provenance.plan_id
            or visual.plan_sha256 != provenance.plan_sha256
            or visual.source_sha256 != provenance.source_sha256
            or visual.config_sha256 != provenance.config_sha256
            or visual.original_prompt_sha256 != provenance.prompt_sha256
            or visual.prompt_revision != provenance.prompt_revision
            or visual.planner_provider_id != provenance.planner_provider_id
            or visual.planner_model_id != provenance.planner_model_id
            or visual.inapplicable_requirement_ids != expected_inapplicable
            or deep_thaw(visual.applicable_knowledge) != expected_knowledge
        ):
            raise ReviewedAuthorizationError("authorization visual binding changed")
        self._validate_editor_text(authorization, review_binding)
        self._validate_support_evidence(authorization, review_binding)
        plan = review_binding["edit_reference_plan"]
        if plan is not None and not isinstance(plan, EditReferencePlan):
            raise ReviewedAuthorizationError("stored edit reference plan is invalid")
        return plan

    def _validate_editor_text(
        self, authorization: ReviewedExecutionAuthorization, binding: dict[str, Any]
    ) -> None:
        """Rebuild the editor text plan from the profile and the stored request, and compare.

        A stored sentence is never trusted: a changed, added or removed one refuses here.
        """

        support = authorization.support_request
        if not isinstance(self._resolved, ResolvedRuntimeSettings):
            # Without the profile nothing can be rebuilt, so only the plain checklist is admitted.
            if support.editor_text is not None:
                raise ReviewedAuthorizationError("editor text configuration is unavailable")
            return
        try:
            expected = editor_text_plan(
                self._resolved.settings,
                service_id=authorization.service_id,
                plan=support.reviewed_plan.plan,
                request=binding["request"],
            )
        except ValueError as error:
            raise ReviewedAuthorizationError("authorization editor text changed") from error
        if support.editor_text != expected:
            raise ReviewedAuthorizationError("authorization editor text changed")

    def _validate_support_evidence(
        self, authorization: ReviewedExecutionAuthorization, binding: dict[str, Any]
    ) -> None:
        support = authorization.support_request
        provenance = support.reviewed_plan.provenance
        plan = support.reviewed_plan.plan
        evidence = support.evidence
        if any(r.selection in PLURAL_SELECTIONS for r in plan.regions) and (
            evidence is None or evidence.preview_artifact_id is None
        ):
            raise ReviewedAuthorizationError("authorization frozen support preview is missing")
        counted = any(r.selection is RegionSelection.COUNT for r in plan.regions)
        if (
            counted
            or (
                evidence is not None
                and any(
                    item.count_selection is not None for item in evidence.plural_candidates.values()
                )
            )
        ) and (evidence is None or evidence.reviewed_by != AUTOMATIC_REVIEWER_ID):
            # F2 (decision 295): only the automatic count selection binds a counted removal.
            raise ReviewedAuthorizationError("authorization count selection is automatic only")
        if evidence is not None and evidence.relation_envelopes:
            self._validate_relation_negative_scope(plan, evidence, binding)
        if evidence is not None and evidence.preview_artifact_id is not None:
            try:
                payload = load_stored_preview(self._store, support)
                if payload != support.frozen_support_preview:
                    raise ValueError("frozen support bytes differ from the sealed artifact")
                if (
                    not isinstance(self._resolved, ResolvedRuntimeSettings)
                    or self._resolved.settings.correction is None
                ):
                    raise ValueError("preview configuration is unavailable")
                correction = self._resolved.settings.correction
                if support.support_preview_settings != correction.support_preview:
                    raise ValueError("preview settings differ from selected configuration")
                strategy = technical_profiles_from_runtime(self._resolved)[
                    authorization.service_id
                ].preservation
                assembled = assemble_correction_pipeline_input(
                    support,
                    preservation_strategy=strategy,
                    placement_authority=self.resolve_placement(
                        authorization.job_id, actor_id=authorization.actor_id
                    ),
                    min_host_contact_fraction=(
                        None
                        if self._resolved.settings.placement_planning is None
                        else self._resolved.settings.placement_planning.min_host_contact_fraction
                    ),
                    host_contact_base_fraction=(
                        1.0
                        if self._resolved.settings.placement_planning is None
                        else self._resolved.settings.placement_planning.host_contact_base_fraction
                    ),
                )
                if assembled.support_status is not SupportStatus.READY:
                    raise ValueError("frozen support preflight refused")
            except (ValueError, TypeError, CorrectionJobStoreError) as error:
                raise ReviewedAuthorizationError("authorization frozen support changed") from error
        placement_authority = self.resolve_placement(
            authorization.job_id, actor_id=authorization.actor_id
        )
        if type(placement_authority) is RegistryResolvedEditorPlacement:
            # Decision 289a: the editor places the content, so the recipe carries exactly
            # the plan's editor_placed regions and nothing that could widen it.
            if (
                not editor_placement_authorizes_plan(placement_authority, plan, support.policy)
                or placement_authority.config_sha256 != self._config_sha256
                or evidence is None
                or evidence.approved_placement_region_ids != placement_authority.region_ids
                or evidence.accepted_candidates
                or evidence.approved_global_region_ids
                or evidence.preview_artifact_id is not None
                or evidence.relation_envelopes
            ):
                raise ReviewedAuthorizationError("authorization editor-placed scope changed")
            placement_authority = None
        elif placement_authority is not None and type(placement_authority) is not (
            RegistryResolvedPlacement
        ):
            raise ReviewedAuthorizationError("authorization placement scope changed")
        if placement_authority is not None and (
            not placement_authorizes_plan(placement_authority, plan, support.policy)
            or placement_authority.service_id != authorization.service_id
            or placement_authority.capability_id != authorization.capability_id
            or placement_authority.editor_seed != support.editor_seed
            or evidence is None
            or evidence.approved_placement_region_ids != placement_authority.region_ids
        ):
            raise ReviewedAuthorizationError("authorization placement scope changed")
        from image_correction.automatic_placement import AUTOMATIC_PROPOSAL_PREFIX

        if placement_authority is not None and provenance.evidence_source in CLOUD_LIVE_SOURCES:
            # The QWEN_LIVE tolerance is unchanged (no receipt tie for a local audit here).
            self._bind_cloud_provenance(authorization, provenance, placement_authority)
        if placement_authority is not None and placement_authority.proposal_id.startswith(
            AUTOMATIC_PROPOSAL_PREFIX
        ):
            self._validate_automatic_support(authorization, evidence)
        elif placement_authority is not None:
            from image_correction.reviewed_placement import (
                placement_support_masks,
                validate_stored_proposal,
            )

            proposal = validate_stored_proposal(
                self._store,
                placement_authority.proposal_id,
                config_sha256=self._config_sha256,
                evaluated_at=self._now(),
            )
            if (
                evidence is None
                or evidence.protected_masks != placement_support_masks(proposal)
                or not evidence.protected_evidence_complete
                or evidence.accepted_candidates
                or evidence.approved_global_region_ids
                or support.expected_sam_provenance != proposal.expected_sam_provenance
                or support.max_image_pixels != proposal.max_image_pixels
            ):
                raise ReviewedAuthorizationError("authorization placement support recipe changed")
        if evidence is not None:
            if (
                evidence.plan_sha256 != binding["audit_plan_sha256"]
                or evidence.source_image_id != support.source_image_id
                or evidence.source_sha256 != binding["source_sha256"]
                or evidence.config_sha256 != authorization.config_sha256
                or evidence.policy_sha256 != binding["policy_sha256"]
                or evidence.reviewed_by != provenance.reviewed_by
            ):
                raise ReviewedAuthorizationError("authorization support evidence binding changed")
            # Editor-placed regions (289a) ride the same approved-placement slot.
            placement = {
                item.id
                for item in plan.regions
                if item.kind in {RegionKind.PLACEMENT, RegionKind.EDITOR_PLACED}
            }
            global_regions = {item.id for item in plan.regions if item.kind is RegionKind.GLOBAL}
            candidate_regions = {
                item.id
                for item in plan.regions
                if item.kind is RegionKind.EXISTING
                and item.selection in {RegionSelection.ONE, RegionSelection.ROI}
            }
            if (
                evidence.approved_placement_region_ids != placement
                or evidence.approved_global_region_ids != global_regions
                or not set(evidence.accepted_candidates).issubset(candidate_regions)
            ):
                raise ReviewedAuthorizationError("authorization support region binding changed")
        request = binding["request"]
        try:
            header = read_encoded_image_header(
                support.source_bytes, max_image_pixels=support.max_image_pixels
            )
            if (header.width, header.height, header.media_type) != (
                request.source_size.width,
                request.source_size.height,
                binding["source_media_type"],
            ):
                raise ValueError("support source dimensions/media type changed")
            # Resolution establishes local destination rights. Cloud-specific rights
            # are checked again by validate_destination_now at the actual route.
            destination = (
                bind_schema_06_request(
                    request,
                    binding["reference_bundle"],
                    cloud_editor=False,
                    evaluated_at=self._now(),
                    transfer_reader_policy=_configured_transfer_policy(self._resolved),
                )
                if isinstance(request, CorrectionRequestV06)
                else bind_schema_05_request(request)
            )
        except StoreTransferSetupError as error:
            raise ReviewedAuthorizationError(STORE_TRANSFER_STALE) from error
        except ValueError as error:
            raise ReviewedAuthorizationError(
                "authorization request assets binding changed"
            ) from error
        if destination.expires_at is not None and (
            authorization.expires_at is None or authorization.expires_at > destination.expires_at
        ):
            raise ReviewedAuthorizationError("authorization exceeds stored destination expiry")
        expected = _validate_reference_requirement_scope(
            plan, destination, authorization.audit_context
        )
        if authorization.audit_context.reference_ids != frozenset(expected):
            raise ReviewedAuthorizationError("authorization reference identities changed")
        _validate_destination_references(support, destination)

    def _validate_relation_negative_scope(
        self, plan: AuditPlan, evidence: SupportAssemblyEvidence, binding: dict[str, Any]
    ) -> None:
        """Recompute the relation negative gates from stored evidence on every load."""
        from image_correction.reviewed_ledger import (
            ReviewedLedgerError,
            relation_reader_authority,
            request_prompt_envelopes,
            require_affirmative_relation_group,
        )
        from image_correction.reviewed_plan_lineage import reviewed_authority_from_lineage

        if not isinstance(self._resolved, ResolvedRuntimeSettings):
            raise ReviewedAuthorizationError("relation negative-scope settings are unavailable")
        planner = self._resolved.settings.requirement_planner
        if planner is None or not planner.enabled:
            raise ReviewedAuthorizationError("relation negative-scope settings are unavailable")
        if canonical_plan_sha256(plan) != canonical_plan_sha256(binding["audit_plan"]):
            raise ReviewedAuthorizationError("relation plan differs from the stored review")
        try:
            # Stored prompt evidence that no longer verifies refuses here too.
            original, _ = request_prompt_envelopes(binding["request"])
            stored = binding.get("ledger_lineage")
            lineage_authority = reviewed_authority_from_lineage(
                None if stored is None else stored.ledger_review
            )
            # A planner-made ledger has no lineage authority: only the second reader's verdict the
            # application stamped on the approval (bound to this ledger's digest) counts, and a
            # stored approval without one stays removal-only.
            authority = relation_reader_authority(
                binding["ledger"],
                lineage_authority,
                tuple(item.second_reader_ledger_sha256 for item in evidence.relation_envelopes),
            )
            for approval in evidence.relation_envelopes:
                require_affirmative_relation_group(
                    binding["ledger"],
                    plan,
                    approval.group_requirement_ids(),
                    original=original,
                    settings=planner,
                    authority=authority,
                )
        except (ReviewedLedgerError, ValueError) as error:
            raise ReviewedAuthorizationError("relation envelope negative scope refused") from error

    def _artifact_bytes(
        self, job_id: str, kind: CorrectionArtifactKind, *, required: bool = True
    ) -> tuple[bytes, str]:
        records = [item for item in self._store.artifacts_for_job(job_id) if item.kind is kind]
        if not records and not required:
            return b"", ""
        if len(records) != 1:
            raise ReviewedAuthorizationError("stored request artifacts are missing or ambiguous")
        record = records[0]
        data = self._store.read_artifact(record.artifact_id)
        if (
            record.job_id != job_id
            or record.sha256 != hashlib.sha256(data).hexdigest()
            or record.size_bytes != len(data)
        ):
            raise ReviewedAuthorizationError("stored request artifact integrity changed")
        return data, record.media_type

    def _bind_stored_request(self, job_id: str, binding: dict[str, Any]) -> None:
        request_bytes, _ = self._artifact_bytes(job_id, CorrectionArtifactKind.REQUEST)
        source_bytes, source_media_type = self._artifact_bytes(
            job_id, CorrectionArtifactKind.SOURCE_IMAGE
        )
        reference_bytes, _ = self._artifact_bytes(
            job_id, CorrectionArtifactKind.REFERENCE_BUNDLE, required=False
        )
        mask_bytes, _ = self._artifact_bytes(
            job_id, CorrectionArtifactKind.USER_MASK, required=False
        )
        # The original submission protocol hashes exact bytes, not reserialized JSON.
        request_sha256 = correction_request_digest(
            request_bytes, source_bytes, reference_bytes, mask_bytes
        )
        job = self._store.get_job(job_id)
        if job is None or job.request_sha256 != request_sha256:
            raise ReviewedAuthorizationError("stored request digest binding changed")
        try:
            raw = _strict_json(request_bytes)
            request_type: type[CorrectionRequest | CorrectionRequestV06] = (
                CorrectionRequestV06 if raw.get("schema_version") == "0.6" else CorrectionRequest
            )
            request = validate_json_bounded(
                request_type,
                request_bytes,
                strict=True,
                extra="forbid",
                max_depth=MAX_STORED_JSON_DEPTH,
            )
            if reference_bytes:
                _strict_json(reference_bytes)
            reference_bundle = (
                validate_json_bounded(
                    FrozenReferenceBundle,
                    reference_bytes,
                    strict=True,
                    extra="forbid",
                    max_depth=MAX_STORED_JSON_DEPTH,
                )
                if reference_bytes
                else None
            )
            if (
                request.request_id != job_id
                or request.source_image_id != binding["source_image_id"]
                or request.source_sha256 != binding["source_sha256"]
                or hashlib.sha256(request.original_prompt.encode()).hexdigest()
                != binding["original_prompt_sha256"]
                or policy_sha256(request.policy) != binding["policy_sha256"]
            ):
                raise ValueError("request and review differ")
            validate_encoded_image_header(
                source_bytes,
                expected_sha256=request.source_sha256,
                expected_width=request.source_size.width,
                expected_height=request.source_size.height,
                expected_media_type=source_media_type,
                max_image_pixels=request.source_size.width * request.source_size.height,
            )
            if isinstance(request, CorrectionRequest):
                if reference_bundle is not None or request.explicit_reference_ids:
                    raise ValueError("legacy request lacks durable reference rights")
            else:
                if request.prompt_evidence.original.prompt_id != binding["original_prompt_id"]:
                    raise ValueError("original prompt identity changed")
                if reference_bundle is not None and (
                    reference_bundle.ledger_id != binding["ledger_id"]
                    or reference_bundle.ledger_sha256 != binding["reference_ledger_sha256"]
                ):
                    raise ValueError("reference bundle reviewed ledger changed")
                bind_schema_06_request(
                    request,
                    reference_bundle,
                    cloud_editor=False,
                    evaluated_at=self._now(),
                    transfer_reader_policy=_configured_transfer_policy(self._resolved),
                )
        except StoreTransferSetupError as error:
            raise ReviewedAuthorizationError(STORE_TRANSFER_STALE) from error
        except (TypeError, ValueError) as error:
            raise ReviewedAuthorizationError("stored request/review binding changed") from error
        binding.update(
            request=request, reference_bundle=reference_bundle, source_media_type=source_media_type
        )

    def _stored_review_binding(
        self, job_id: str, audit_context: AuditPlanValidationContext
    ) -> dict[str, Any]:
        scope = self._active_scope()
        if scope is None:
            return self._stored_review_binding_uncached(job_id, audit_context)
        for known_job, known_context, known in scope.bindings:
            if known_job == job_id and known_context == audit_context:
                return dict(known)
        binding = self._stored_review_binding_uncached(job_id, audit_context)
        scope.bindings.append((job_id, audit_context, binding))
        return dict(binding)

    def _review_bundle_records(self, job_id: str) -> list[Any]:
        """The review bundle(s) binding the job now: route k's own one while re-planning."""
        from image_correction.automatic_placement import (
            AutomaticPlacementError,
            active_placement_route,
            replan_bundle_artifact,
        )

        artifacts = self._store.artifacts_for_job(job_id)
        job = self._store.get_job(job_id)
        correction = (
            self._resolved.settings.correction
            if isinstance(self._resolved, ResolvedRuntimeSettings)
            else None
        )
        automatic_add = None if correction is None else correction.review.automatic_add
        if (
            job is None
            or automatic_add is None
            or active_placement_route(
                job,
                frozenset(item.kind for item in artifacts),
                replan=automatic_add.placement_fallback == "replan",
            )
            == 0
        ):
            return [
                item for item in artifacts if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
            ]
        verified = self._verified_automatic(job_id, actor_id=job.actor_id)
        if verified is None:
            raise ReviewedAuthorizationError("planning review evidence is unavailable")
        try:
            return [
                replan_bundle_artifact(
                    self._store, job_id, plan_sha256=verified[0].derived.plan_sha256
                )
            ]
        except AutomaticPlacementError as error:
            raise ReviewedAuthorizationError("automatic placement route binding changed") from error

    def _stored_review_binding_uncached(
        self, job_id: str, audit_context: AuditPlanValidationContext
    ) -> dict[str, Any]:
        records = self._review_bundle_records(job_id)
        if len(records) != 1:
            raise ReviewedAuthorizationError("planning review evidence is unavailable")
        record = records[0]
        limit = self._placement_metadata_limit(job_id)
        if limit is not None and record.size_bytes > limit:
            raise ReviewedAuthorizationError("placement review metadata exceeds its bound")

        try:
            payload = _review_bundle_payload(self._store.read_artifact(record.artifact_id))
            # Durable bytes are untrusted, including fields marked SkipValidation by
            # the in-process bundle. Decode each before running the gate validator.
            ledger = RequirementLedger.model_validate(payload["ledger"])
            if (
                ledger.upgraded_from_version is not None
                or ledger.contract_version != LEDGER_CONTRACT_VERSION
            ):
                raise ReviewedAuthorizationError(
                    "stored review ledger version requires needs_review"
                )
            if ledger.coverage_verdict is not CoverageVerdict.TRUSTED:
                raise ReviewedAuthorizationError(
                    "stored review coverage verdict requires needs_review"
                )
            if (
                hashlib.sha256(audit_context.original_prompt.encode()).hexdigest()
                != payload["original_prompt_sha256"]
                or policy_sha256(audit_context.policy) != payload["policy_sha256"]
            ):
                raise ReviewedAuthorizationError("stored review audit context binding changed")
            job = self._store.get_job(job_id)
            if job is None:
                raise ReviewedAuthorizationError("review bundle job is unavailable")
            plan = AuditPlan.validate_payload(
                payload["audit_plan"],
                context=audit_context,
                placement_authority=self.resolve_placement(job_id, actor_id=job.actor_id),
            )
            plan_sha256 = canonical_plan_sha256(plan)
            if plan_sha256 != payload["audit_plan_sha256"]:
                raise ReviewedAuthorizationError("stored review audit plan canonical hash mismatch")
            from image_correction.correction_gate import restore_stored_count_authority

            restore_stored_count_authority(
                payload.get("prompt_count_authority"),
                plan=plan,
                ledger=ledger,
                job_id=job_id,
                resolved=self._resolved,
                allow_cloud=audit_context.policy.allow_cloud is True,
            )
            placement_receipt = None
            kinds = frozenset(item.kind for item in self._store.artifacts_for_job(job_id))
            if CorrectionArtifactKind.AUTOMATIC_PLACEMENT in kinds:
                correction = (
                    self._resolved.settings.correction
                    if isinstance(self._resolved, ResolvedRuntimeSettings)
                    else None
                )
                automatic_add = None if correction is None else correction.review.automatic_add
                route_index = (
                    0
                    if automatic_add is None
                    else active_placement_route(
                        job,
                        kinds,
                        replan=automatic_add.placement_fallback == "replan",
                    )
                )
                if route_index == 0:
                    planning_bytes, _ = self._artifact_bytes(
                        job_id, CorrectionArtifactKind.PLANNING_EVIDENCE
                    )
                else:
                    verified = self._verified_automatic(job_id, actor_id=job.actor_id)
                    if verified is None:
                        raise ReviewedAuthorizationError("automatic placement binding changed")
                    planning_bytes = verified[0].planning_evidence
                raw_planning = _decode_planning_dict(planning_bytes)
                placement_receipt = parse_audit_receipt(raw_planning["placement_receipt"])
                _, _, stopped_plan_sha256, expected_auto = planning_inputs_with_references(
                    planning_bytes
                )
                payload_auto = (
                    None
                    if payload.get("auto_references") is None
                    else AutoReferenceEvidence.model_validate(payload["auto_references"])
                )
                if payload_auto != expected_auto:
                    raise ReviewedAuthorizationError(
                        "automatic reference evidence differs from planning evidence"
                    )
                if expected_auto is not None:
                    _verify_auto_reference_placement_binding(
                        planning_bytes=planning_bytes,
                        request=self._stored_request_without_references(job_id),
                        ledger=ledger,
                        stopped_plan_sha256=stopped_plan_sha256,
                        auto_references=expected_auto,
                    )
            bundle = CorrectionReviewBundle.model_validate(
                {
                    **payload,
                    "ledger": ledger,
                    "audit_plan": plan,
                    "reconciliation": ObservationReconciliation.model_validate(
                        payload["reconciliation"]
                    ),
                    "placement_receipt": placement_receipt,
                }
            )
            if (
                bundle.auto_references is not None
                and bundle.auto_references.model_text_reading is not None
            ):
                from image_correction.model_text_contract import plan_reading_matches_profile

                if not plan_reading_matches_profile(
                    bundle.auto_references.model_text_reading,
                    self._resolved,
                    allow_cloud=audit_context.policy.allow_cloud,
                ):
                    raise ReviewedAuthorizationError(
                        "model-text reading differs from the current profile"
                    )
            if bundle.auto_references is not None:
                # C11 fix round (F1): a split repair and its sub-span keywords bind only when the
                # stored prompt, ledger, stored split / re-judge replies and the stored call
                # records (the call list, Codex delta 2) reproduce them. Round 4 (F2): replayed
                # for every automatic-reference job, also one without a repair block, under the
                # record format the store wrote at job creation (never chosen by absence).
                from image_correction.auto_reference_artifacts import stored_records
                from image_correction.auto_reference_split_replay import replay_split_repair
                from image_correction.mixed_span_repair import SplitLimits, ledger_planner_identity

                # A profile without a requirement planner (or no resolved profile) declares no
                # split bound: a job that recorded a split repair then fails the replay instead
                # of raising here.
                planner = (
                    self._resolved.settings.requirement_planner
                    if isinstance(self._resolved, ResolvedRuntimeSettings)
                    else None
                )
                if planner is not None and any(
                    max(len(item.stated_attributes), len(item.stated_facets))
                    > planner.max_stated_items
                    for item in bundle.auto_references.keywords
                ):
                    # The record models carry no static count bound (decision 735): the reader
                    # that holds the planner settings checks the stored count against them.
                    raise ReviewedAuthorizationError(
                        "a stored keyword states more items than the profile's max_stated_items"
                    )
                replay_split_repair(
                    bundle.auto_references,
                    prompt=audit_context.original_prompt,
                    ledger=bundle.ledger,
                    replies=stored_records(self._store, job_id),
                    identity=ledger_planner_identity(bundle.ledger),
                    records_format=job.auto_reference_records,
                    limits=(
                        None
                        if planner is None
                        else SplitLimits.optional(
                            planner.language_fields.mixed_span_repair_max_split_items,
                            planner.max_stated_items,
                        )
                    ),
                )
            result: dict[str, Any] = {
                "sha256": record.sha256,
                "request_id": bundle.request_id,
                "original_prompt_id": bundle.original_prompt_id,
                "original_prompt_sha256": bundle.original_prompt_sha256,
                "source_sha256": bundle.source_sha256,
                "source_image_id": bundle.source_image_id,
                "policy_sha256": bundle.policy_sha256,
                "audit_plan_sha256": plan_sha256,
                "ledger_id": bundle.ledger.ledger_id,
                "ledger_sha256": bundle.ledger.sha256,
                # reference_bundle_v1 hashes the complete ledger, including attempts;
                # the review ledger's own sha256 deliberately excludes attempts.
                "reference_ledger_sha256": reference_bundle_digest(
                    bundle.ledger.model_dump(mode="python")
                ),
                "requirement_kinds": tuple(
                    (item.id, item.kind) for item in bundle.ledger.requirements
                ),
            }
            if result["request_id"] != job_id:
                raise ValueError("review bundle job changed")
            for key, value in result.items():
                if key not in {
                    "request_id",
                    "source_image_id",
                    "requirement_kinds",
                    "original_prompt_id",
                    "ledger_id",
                }:
                    _validate_sha256(value, key)
            self._bind_stored_request(job_id, result)
            self._verify_attested_removal_binding(
                plan, bundle.ledger, result["request"], audit_context
            )
            ledger_lineage = self._verify_stored_ledger_lineage(job_id, bundle, result["request"])
            result["ledger_lineage"] = ledger_lineage
            request = result["request"]
            plan_binding = bundle.edit_reference_plan
            metadata = request.upstream_metadata or {}
            if metadata.get(EDIT_REFERENCE_PLAN_SHA256) != (
                None if plan_binding is None else plan_binding.sha256
            ) or (
                plan_binding is not None
                and plan_binding.bundle_sha256 != metadata.get("bundle_sha256")
            ):
                raise ValueError("review bundle edit reference plan changed")
            result["edit_reference_plan"] = plan_binding
            destination = (
                bind_schema_06_request(
                    request,
                    result["reference_bundle"],
                    cloud_editor=False,
                    evaluated_at=self._now(),
                    transfer_reader_policy=_configured_transfer_policy(self._resolved),
                )
                if isinstance(request, CorrectionRequestV06)
                else bind_schema_05_request(request)
            )
            expected_references = _validate_reference_requirement_scope(
                plan, destination, audit_context
            )
            if ledger_lineage is not None:
                from image_correction.correction_review_operator import _lineage_references

                if (
                    ledger_lineage.child.reference_bundle_sha256 != destination.bundle_sha256
                    or ledger_lineage.child.expires_at != destination.expires_at
                    or ledger_lineage.references != _lineage_references(destination)
                ):
                    raise ReviewedAuthorizationError("ledger lineage reference binding changed")
            if audit_context.reference_ids != frozenset(expected_references):
                raise ReviewedAuthorizationError("authorization reference identities changed")
            result["qwen_live_receipt"] = bundle.qwen_live_receipt
            if bundle.audit_receipt is not None:
                # Decision 555: the key exists only for a Claude or Gemini audit.
                result["cloud_audit_receipt"] = bundle.audit_receipt
            # The admitted ledger, for the relation negative-scope gate (N055 gate 2).
            result["ledger"] = bundle.ledger
            result["audit_plan"] = plan
            # R3-A3: durable bytes are untrusted. The bundle model validator above
            # already rebound any automatic evidence to this ledger's ENTITY ids and
            # the reviewed edits (correction_gate._validate_auto_reference_binding).
            result["auto_references"] = bundle.auto_references
            # R3-MERGED-VLM M3b: the bundle validator already rebound the rewrite to this
            # ledger and prompt; the route reads it only through ``edit_rewrite``.
            result["edit_rewrite"] = bundle.edit_rewrite
            return result
        except StoreTransferSetupError as error:
            raise ReviewedAuthorizationError(STORE_TRANSFER_STALE) from error
        except (KeyError, TypeError, ValueError, RecursionError) as error:
            raise ReviewedAuthorizationError("planning review evidence is invalid") from error

    @staticmethod
    def _verify_attested_removal_binding(
        plan: AuditPlan,
        ledger: RequirementLedger,
        request: CorrectionRequest | CorrectionRequestV06,
        audit_context: AuditPlanValidationContext,
    ) -> None:
        """Decision 943: a whole-image removal rests on the request's own bound attestation.

        The context a caller passes may carry exactly the attested ids the stored request digest
        binds (none unless the request's policy asks for the route), and every removal edit must
        name only attested ordinary negatives of the stored ledger. Anything else is refused, so
        neither a caller's context nor the policy flag alone can admit the shape.
        """

        from image_correction.global_edits import attested_global_removal_edit
        from image_correction.observation_audit import (
            ObservationAuditError,
            attested_removal_ids,
            bound_attested_violations,
        )

        try:
            facts = (
                bound_attested_violations(request.upstream_metadata)
                if request.policy.attested_global_removal
                else ()
            )
            bound = frozenset(item.requirement_id for item in facts)
            removable = attested_removal_ids(ledger, facts)
        except ObservationAuditError as error:
            raise ReviewedAuthorizationError("attested violations binding changed") from error
        if audit_context.attested_requirement_ids != bound:
            raise ReviewedAuthorizationError("attested violations binding changed")
        requirements = {item.id: item for item in plan.requirements}
        if any(
            attested_global_removal_edit(edit, requirements)
            and not set(edit.requirement_ids) <= removable
            for edit in plan.edits
        ):
            raise ReviewedAuthorizationError(
                "global removal names a requirement that is not attested"
            )

    def _verify_stored_ledger_lineage(
        self,
        job_id: str,
        bundle: CorrectionReviewBundle,
        request: CorrectionRequest | CorrectionRequestV06,
    ) -> ReviewedPlanLineage | None:
        """Recompute replacement evidence before every authority promotion/execution."""
        from image_correction.config import ResolvedRuntimeSettings
        from image_correction.correction_gate import PreEditorOutcome, PreEditorStatus
        from image_correction.correction_review_operator import _PARENT_NEEDS_REVIEW_REASON
        from image_correction.requirement_ledger import ExtractionMethod
        from image_correction.reviewed_ledger import (
            ReviewedLedgerError,
            construct_reviewed_ledger,
            request_prompt_envelopes,
            require_qwen_failure_proof,
            require_reviewed_negative_operations,
            reviewed_child_matches,
        )
        from image_correction.reviewed_plan_lineage import (
            LEDGER_LINEAGE_MEDIA_TYPE,
            decode_lineage,
            encode_lineage,
            reviewed_authority_from_lineage,
            semantic_content_sha256,
        )

        records = tuple(
            item
            for item in self._store.artifacts_for_job(job_id)
            if item.kind is CorrectionArtifactKind.PLANNING_EVIDENCE
        )
        replacements = tuple(
            item for item in records if item.media_type == LEDGER_LINEAGE_MEDIA_TYPE
        )
        replay_ledger = bundle.ledger.reviewed_proposal_sha256 is not None or any(
            item.source.extraction_method is ExtractionMethod.REVIEWED_REPLAY
            for item in bundle.ledger.requirements
        )
        if not replacements and not replay_ledger:
            return None
        if (
            len(records) != 1
            or len(replacements) != 1
            or not isinstance(self._resolved, ResolvedRuntimeSettings)
        ):
            raise ReviewedAuthorizationError("ledger lineage or current settings are unavailable")
        if (
            self._resolved.settings.correction is None
            or replacements[0].size_bytes
            > self._resolved.settings.correction.service.max_metadata_bytes
        ):
            raise ReviewedAuthorizationError("ledger lineage metadata exceeds its bound")
        payload, media_type = self._artifact_bytes(job_id, CorrectionArtifactKind.PLANNING_EVIDENCE)
        if media_type != LEDGER_LINEAGE_MEDIA_TYPE:
            raise ReviewedAuthorizationError("ledger lineage media type changed")
        lineage = decode_lineage(payload)
        review = lineage.ledger_review
        job = self._store.get_job(job_id)
        if (
            review is None
            or job is None
            or encode_lineage(lineage) != payload
            or lineage.child.job_id != job_id
            or lineage.child.actor_id != job.actor_id
            or lineage.child.request_sha256 != job.request_sha256
            or lineage.child.config_sha256 != self._config_sha256
            or lineage.child.policy_sha256 != bundle.policy_sha256
            or lineage.plan_sha256 != bundle.audit_plan_sha256
            or lineage.semantic_content_sha256 != semantic_content_sha256(bundle.audit_plan)
            or lineage.admitted_ledger_sha256 != bundle.ledger.sha256
            or lineage.admitted_ledger_id != bundle.ledger.ledger_id
        ):
            raise ReviewedAuthorizationError("ledger lineage child binding changed")
        parent = self._store.get_job(lineage.parent.job_id)
        if (
            parent is None
            or parent.etag != review.parent_expected_etag
            or parent.actor_id != job.actor_id
            or parent.state is not CorrectionJobState.NEEDS_REVIEW
            or parent.reason_code != _PARENT_NEEDS_REVIEW_REASON
            or parent.cancel_requested
        ):
            raise ReviewedAuthorizationError("ledger lineage parent binding changed")
        parent_bytes, _ = self._artifact_bytes(parent.job_id, CorrectionArtifactKind.REQUEST)
        source_bytes, _ = self._artifact_bytes(parent.job_id, CorrectionArtifactKind.SOURCE_IMAGE)
        references, _ = self._artifact_bytes(
            parent.job_id, CorrectionArtifactKind.REFERENCE_BUNDLE, required=False
        )
        parent_mask, _ = self._artifact_bytes(
            parent.job_id, CorrectionArtifactKind.USER_MASK, required=False
        )
        if parent_mask:
            # Decision 384: a masked parent is never forked; the mask is refused by name.
            raise ReviewedAuthorizationError(USER_MASK_FORK_UNSUPPORTED)
        request_digest = correction_request_digest(parent_bytes, source_bytes, references)
        if (
            references
            or request_digest != parent.request_sha256
            or request_digest != lineage.parent.request_sha256
        ):
            raise ReviewedAuthorizationError("ledger lineage parent request changed")
        raw_request = _strict_json(parent_bytes)
        request_type = (
            CorrectionRequestV06
            if raw_request.get("schema_version") == "0.6"
            else CorrectionRequest
        )
        parent_request = validate_json_bounded(
            request_type, parent_bytes, strict=True, max_depth=MAX_STORED_JSON_DEPTH
        )
        inherited_fields = {
            "request_id",
            "output_dir",
            "explicit_reference_ids",
            "reference_bundle",
        }
        if (
            parent_request.model_dump(mode="json", exclude=inherited_fields)
            != request.model_dump(mode="json", exclude=inherited_fields)
            or parent_request.output_dir != lineage.parent.output_dir
        ):
            raise ReviewedAuthorizationError("ledger lineage inherited request changed")
        original, enhanced = request_prompt_envelopes(parent_request)
        child_original, child_enhanced = request_prompt_envelopes(request)
        if (
            original.raw_content != child_original.raw_content
            or original.sha256 != child_original.sha256
            or parent_request.enhanced_prompt != request.enhanced_prompt
            or (
                isinstance(parent_request, CorrectionRequestV06)
                and (
                    not isinstance(request, CorrectionRequestV06)
                    or original != child_original
                    or enhanced != child_enhanced
                )
            )
            or parent_request.policy != request.policy
            or (
                bool(review.proposal.payload.source_selectors)
                and parent_request.edit_instruction != request.edit_instruction
            )
        ):
            raise ReviewedAuthorizationError("ledger lineage prompt or permission changed")
        evidence_bytes, media_type = self._artifact_bytes(
            parent.job_id, CorrectionArtifactKind.PLANNING_EVIDENCE
        )
        if (
            media_type != "application/json"
            or hashlib.sha256(evidence_bytes).hexdigest() != lineage.parent.evidence_sha256
        ):
            raise ReviewedAuthorizationError("ledger lineage parent evidence changed")
        raw = _strict_json(evidence_bytes)
        ledger = (
            None if raw.get("ledger") is None else RequirementLedger.model_validate(raw["ledger"])
        )
        outcome = PreEditorOutcome.model_validate({**raw, "ledger": ledger})
        attempts = outcome.planner_attempts if ledger is None else ledger.planner_attempts
        if (
            outcome.status is not PreEditorStatus.NEEDS_REVIEW
            or outcome.request_id != parent.job_id
            or outcome.review_bundle is not None
            or outcome.placement_proposal is not None
            or attempts != review.parent_attempts
            or outcome.reason_codes != lineage.parent.failure_codes
            or outcome.audit_plan_sha256 != lineage.parent.plan_sha256
            or (None if ledger is None else ledger.sha256) != lineage.parent.ledger_sha256
            or (None if ledger is None else ledger.ledger_id) != lineage.parent.ledger_id
        ):
            raise ReviewedAuthorizationError("ledger lineage parent proof changed")
        planner = self._resolved.settings.requirement_planner
        if planner is None or not planner.enabled:
            raise ReviewedAuthorizationError("ledger planner settings are unavailable")
        require_qwen_failure_proof(
            reason_codes=outcome.reason_codes,
            ledger=ledger,
            attempts=attempts,
            qwen_provider=configured_planner_identity(self._resolved)[0],
            qwen_model=configured_planner_identity(self._resolved)[1],
        )
        computed = construct_reviewed_ledger(
            review.proposal,
            original=original,
            enhanced=enhanced,
            settings=planner,
            policy=parent_request.policy,
            provider_id=review.planner_provider_id,
            edit_instruction=parent_request.edit_instruction,
        )
        legacy = review.authority_basis is None
        if not reviewed_child_matches(
            computed,
            bundle.ledger,
            legacy=legacy,
            child_sha256=review.child_ledger_sha256,
        ):
            raise ReviewedAuthorizationError("ledger lineage recomputation changed")
        try:
            require_reviewed_negative_operations(
                computed,
                bundle.audit_plan,
                original=original,
                settings=planner,
                authority=reviewed_authority_from_lineage(review),
            )
        except ReviewedLedgerError as error:
            if legacy and str(error) == "ledger_negative_operation_not_allowed":
                raise ReviewedAuthorizationError(
                    "legacy_bundle_authority_retired: re-review with fields_v1"
                ) from error
            raise
        return lineage

    def _placement_metadata_limit(self, job_id: str) -> int | None:
        from image_correction.config import ResolvedRuntimeSettings

        if self._store.placement_for_child(job_id) is None:
            return None
        if (
            not isinstance(self._resolved, ResolvedRuntimeSettings)
            or self._resolved.settings.correction is None
        ):
            raise ReviewedAuthorizationError("placement resolution requires current settings")
        return self._resolved.settings.correction.service.max_metadata_bytes


def _review_bundle_payload(stored_bytes: bytes) -> dict[str, Any]:
    """Parse untrusted review bundle bytes: bounded depth, unique keys, finite numbers."""

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate review bundle key")
            value[key] = item
        return value

    from .prompts import require_stored_json_depth

    require_stored_json_depth(stored_bytes)
    payload = loads_bounded(
        stored_bytes,
        parse_constant=lambda _: (_ for _ in ()).throw(
            ValueError("non-finite review bundle value")
        ),
        object_pairs_hook=unique_object,
        max_depth=MAX_STORED_JSON_DEPTH,
    )
    if not isinstance(payload, dict):
        raise ValueError("review bundle is not an object")
    return payload


def _validate_reference_requirement_scope(
    plan: Any,
    destination_references: BoundReferenceContext,
    audit_context: AuditPlanValidationContext,
) -> dict[str, set[str]]:
    expected: dict[str, set[str]] = {}
    for edit in plan.edits:
        for reference_id in edit.reference_ids:
            expected.setdefault(reference_id, set()).update(edit.requirement_ids)
    destination: dict[str, set[str]] = {}
    for binding in destination_references.destination_bindings:
        destination.setdefault(binding.reference_asset_id, set()).add(binding.requirement_id)
    audited = {
        reference_id: set(requirement_ids)
        for reference_id, requirement_ids in audit_context.reference_requirement_allowlist.items()
    }
    if destination != expected or audited != expected:
        raise ReviewedAuthorizationError("authorization reference requirement scope changed")
    return expected


def _validate_destination_references(
    support: SupportAssemblyRequest,
    destination_references: BoundReferenceContext,
) -> None:
    evidence = support.evidence
    actual_bindings = () if evidence is None else evidence.reference_bindings
    expected_entries = {
        (item.binding_id, item.requirement_id): item
        for item in destination_references.editor_references
    }
    expected_full = {
        (item.binding_id, item.requirement_id): item
        for item in destination_references.destination_bindings
    }
    actual_by_key = {(item.binding_id, item.requirement_id): item for item in actual_bindings}
    if (
        len(actual_by_key) != len(actual_bindings)
        or set(actual_by_key) != set(expected_entries)
        or set(actual_by_key) != set(expected_full)
        or (set() if evidence is None else set(evidence.reference_images))
        != {item.reference_asset_id for item in destination_references.editor_references}
    ):
        raise ReviewedAuthorizationError(
            "authorization references do not match destination transfer rights"
        )
    for key, actual in actual_by_key.items():
        entry = expected_entries[key]
        full = expected_full[key]
        entry_identity = (
            entry.reference_asset_id,
            entry.reference_version_id,
            entry.reference_sha256,
            entry.reference_role,
            entry.binding_strength,
            entry.allowed_transfers,
        )
        actual_entry_identity = (
            actual.reference_asset_id,
            actual.reference_version_id,
            actual.reference_sha256,
            actual.reference_role,
            actual.binding_strength,
            actual.allowed_transfers,
        )
        if actual_entry_identity != entry_identity or (
            actual.decision != full.decision
            or actual.prohibited_transfers != full.prohibited_transfers
            or actual.reason_codes != full.reason_codes
            or actual.matched_facts != full.matched_facts
            or actual.conflicting_facts != full.conflicting_facts
            or actual.unknown_facts != full.unknown_facts
            or dict(actual.retrieval_scores) != dict(full.retrieval_scores)
            or actual.store_transfer_proof != full.store_transfer_proof
        ):
            raise ReviewedAuthorizationError(
                "authorization reference binding changed destination rights"
            )
        if evidence is None:
            raise ReviewedAuthorizationError("authorization reference evidence is missing")
        image = evidence.reference_images.get(actual.reference_asset_id)
        if (
            not isinstance(image, ReferenceImageEvidence)
            or hashlib.sha256(image.data).hexdigest() != entry.reference_sha256
        ):
            raise ReviewedAuthorizationError(
                "authorization reference image does not match its frozen hash"
            )


def reviewed_authorization_bundle_sha256(bundle: CorrectionReviewBundle) -> str:
    return hashlib.sha256(bundle.model_dump_json().encode()).hexdigest()


def runtime_config_sha256(resolved: object) -> str:
    settings = getattr(resolved, "settings", None)
    if settings is None or not hasattr(settings, "model_dump"):
        raise TypeError("resolved runtime settings are invalid")
    return hashlib.sha256(_canonical_json(runtime_settings_identity_payload(settings))).hexdigest()


def _support_with_current_capability_keys(support: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """Read a stored bundle whose capabilities spell the retired per-family prompt keys.

    A strict JSON model validator cannot do this (a Python before-validator turns the strict
    JSON parse into a strict Python one), so the stored mapping is upgraded before it parses.
    """

    capabilities = support.get("capabilities")
    upgraded = upgrade_legacy_prompt_contract_keys(capabilities)
    if upgraded is capabilities or not isinstance(upgraded, dict):
        return support
    return {**support, "capabilities": upgraded}


def _object_fit_enabled(support: SupportAssemblyRequest) -> bool:
    return support.object_fit_settings is not None and support.object_fit_settings.enabled


def _encode_authorization(
    authorization: ReviewedExecutionAuthorization, *, placement_authority: object = None
) -> bytes:
    if (
        authorization.support_request.auto_references is not None
        or authorization.support_request.auto_reference_use is not None
        or authorization.support_request.user_mask is not None
        or authorization.support_request.dropped_edit_ids is not None
        or authorization.support_request.user_references is not None
        or authorization.support_request.rewritten_intent is not None
        or authorization.support_request.edit_reference_plan is not None
    ):
        raise ReviewedAuthorizationError("an authorization cannot carry a route overlay")
    support = _SUPPORT_ADAPTER.dump_python(
        authorization.support_request,
        mode="python",
        warnings=False,
    )
    relation = _has_relation_envelopes(authorization)
    evidence = support.get("evidence")
    if isinstance(evidence, dict) and not relation:
        # Without relation approvals the payload stays byte-identical to v2.
        evidence.pop("relation_envelopes", None)
    if isinstance(evidence, dict) and not evidence.get("count_sources"):
        # Decision 304: without SAM source counts the payload bytes are unchanged.
        evidence.pop("count_sources", None)
    if isinstance(evidence, dict) and not (
        evidence.get("count_readings") or evidence.get("count_languages")
    ):
        # T-LANG-MODEL-FIRST G2d: without a carried reading the payload bytes are unchanged.
        for name in ("count_readings", "count_languages", "count_readings_sha256"):
            evidence.pop(name, None)
    # R3-A3: the route-attempt field is never stored, so authorization bytes are
    # unchanged by it.
    support.pop("auto_references", None)
    support.pop("auto_reference_use", None)
    support.pop("user_mask", None)
    support.pop("dropped_edit_ids", None)
    support.pop("user_references", None)
    support.pop("rewritten_intent", None)
    support.pop("edit_reference_plan", None)
    if not _object_fit_enabled(authorization.support_request):
        # R3-OBJECT-FIT: an off profile leaves the stored bytes unchanged.
        support.pop("object_fit_settings", None)
    if support.get("count_removal_tie_break_policy") is None:
        # T19: absent policy leaves legacy v2/v3 authorization bytes unchanged.
        support.pop("count_removal_tie_break_policy", None)
    if support.get("editor_text") is None:
        # EDITTEXT: today's checklist leaves the stored bytes unchanged.
        support.pop("editor_text", None)
    encoded_support = _encode_bytes(support)
    encoded_evidence = encoded_support.get("evidence")
    if isinstance(encoded_evidence, dict) and relation:
        # An approval no reader stamped keeps its pre-stamp bytes (the key is never null).
        for approval in encoded_evidence.get("relation_envelopes", ()):
            if approval.get("second_reader_ledger_sha256", 0) is None:
                del approval["second_reader_ledger_sha256"]
    payload = {
        "schema_version": (
            "reviewed-execution-authorization-v3"
            if relation
            else "reviewed-execution-authorization-v2"
        ),
        "upgraded_from_version": authorization.upgraded_from_version,
        "authorization_id": authorization.authorization_id,
        "actor_id": authorization.actor_id,
        "job_id": authorization.job_id,
        "request_sha256": authorization.request_sha256,
        "review_bundle_sha256": authorization.review_bundle_sha256,
        "config_sha256": authorization.config_sha256,
        "service_id": authorization.service_id,
        "capability_id": authorization.capability_id,
        "expires_at": (
            None if authorization.expires_at is None else authorization.expires_at.isoformat()
        ),
        "support_request": encoded_support,
        "visual_context": authorization.visual_context.model_dump(mode="json"),
        "audit_context": authorization.audit_context.model_dump(mode="json"),
        "created_at": authorization.created_at.isoformat(),
    }
    encoded = _canonical_json(payload)
    _decode_authorization(encoded, placement_authority=placement_authority)
    return encoded


def _has_relation_envelopes(authorization: ReviewedExecutionAuthorization) -> bool:
    evidence = authorization.support_request.evidence
    return evidence is not None and bool(evidence.relation_envelopes)


def _decode_authorization(
    payload: bytes, *, placement_authority: object = None
) -> ReviewedExecutionAuthorization:
    from .prompts import require_stored_json_depth

    def reject_constant(_: str) -> None:
        raise ValueError("non-finite authorization value")

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        value: dict[str, Any] = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate authorization key")
            value[key] = item
        return value

    try:
        require_stored_json_depth(payload)
        raw = loads_bounded(
            payload,
            parse_constant=reject_constant,
            object_pairs_hook=unique_object,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        wire = validate_json_bounded(
            _AuthorizationWire, _canonical_json(raw), strict=True, max_depth=MAX_STORED_JSON_DEPTH
        )
        legacy = wire.schema_version == "reviewed-execution-authorization-v1"
        raw_evidence = wire.support_request.get("evidence")
        relation_field = (
            raw_evidence.get("relation_envelopes", None) if isinstance(raw_evidence, dict) else None
        )
        has_relation_field = isinstance(raw_evidence, dict) and "relation_envelopes" in raw_evidence
        if wire.schema_version == "reviewed-execution-authorization-v3":
            if not has_relation_field or not relation_field:
                raise ValueError("a v3 authorization requires relation envelope approvals")
            # ``relation_field`` is truthy here; a non-list holds no stored envelope to check.
            for stored in relation_field if isinstance(relation_field, list) else ():
                if (
                    isinstance(stored, dict)
                    and stored.get("second_reader_ledger_sha256", 0) is None
                ):
                    # Written only when stamped; a null is a second byte form of "no stamp".
                    raise ValueError("a null reader stamp is not canonical")
        elif has_relation_field:
            # Older versions never carried the field, not even empty or null.
            raise ValueError("relation envelope approvals require the v3 authorization")
        if (
            isinstance(raw_evidence, dict)
            and "count_sources" in raw_evidence
            and (legacy or not raw_evidence["count_sources"])
        ):
            # Written only when non-empty, and never by a v1 grant.
            raise ValueError("count source records are invalid")
        evidence_fields = raw_evidence if isinstance(raw_evidence, dict) else {}
        carried = [name for name in _READING_FIELDS if name in evidence_fields]
        if carried and (
            legacy
            or not (evidence_fields.get("count_readings") or evidence_fields.get("count_languages"))
            or not evidence_fields.get("count_readings_sha256")
        ):
            # Written only with a reading or a tag and its digest, never by a v1 grant.
            raise ValueError("count readings are invalid")
        audit_context = validate_json_bounded(
            AuditPlanValidationContext,
            _canonical_json(wire.audit_context),
            strict=True,
            extra="forbid",
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        support_wire = validate_json_bounded(
            _SupportWire,
            _canonical_json(_support_with_current_capability_keys(wire.support_request)),
            strict=True,
            extra="forbid",
            context={
                "audit_plan_validation_context": audit_context,
                "placement_authority": placement_authority,
            },
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        support_values = _wire_values(support_wire)
        replay_wire = support_values["reviewed_plan"]
        replay = ReviewedPlanReplay(**_wire_values(replay_wire))
        if (
            hashlib.sha256(audit_context.original_prompt.encode()).hexdigest()
            != replay.provenance.prompt_sha256
        ):
            raise ValueError("trusted prompt text does not match the expected prompt hash")
        support_values["reviewed_plan"] = replay
        evidence_wire = support_values["evidence"]
        if evidence_wire is not None:
            evidence_values = _wire_values(evidence_wire)
            evidence_values["reference_images"] = {
                key: ReferenceImageEvidence(**_wire_values(value))
                for key, value in evidence_values["reference_images"].items()
            }
            built = SupportAssemblyEvidence(**evidence_values)
            if not {item.requirement_id for item in built.count_readings} <= {
                item.id for item in replay.plan.requirements
            }:
                raise ValueError("a count reading names a requirement the plan lacks")
            support_values["evidence"] = built
        support = SupportAssemblyRequest(**support_values)
        visual_raw = raw["visual_context"]
        if not isinstance(visual_raw, dict):
            raise ValueError("visual context is invalid")
        if legacy:
            v1_visual_fields = set(ReviewedVisualContext.model_fields) - {
                "reviewed_requirement_kinds"
            }
            if set(visual_raw) - v1_visual_fields:
                raise ValueError("v1 visual context contains fields outside the v1 schema")
            expected_kinds = [[item.id, item.kind.value] for item in replay.plan.requirements]
            if (
                "requirement_kinds" in visual_raw
                and visual_raw["requirement_kinds"] != expected_kinds
            ):
                raise ValueError("legacy authorization requirement kinds changed")
            visual_raw = {
                **visual_raw,
                "requirement_kinds": expected_kinds,
                "reviewed_requirement_kinds": expected_kinds,
            }
        # Parsing validates data only; it cannot produce registry authority.
        parsed_visual = validate_json_bounded(
            _ParsedVisualContext,
            _canonical_json(visual_raw),
            strict=True,
            extra="forbid",
            context=replay,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
        authorization = ReviewedExecutionAuthorization(
            **{
                field.name: getattr(wire, field.name)
                for field in fields(ReviewedExecutionAuthorization)
                if field.name
                not in {
                    "support_request",
                    "visual_context",
                    "audit_context",
                    "upgraded_from_version",
                }
            },
            support_request=support,
            visual_context=ReviewedVisualContext.model_construct(
                **parsed_visual.model_dump(mode="python")
            ),
            audit_context=audit_context,
            upgraded_from_version="1" if legacy else wire.upgraded_from_version,
        )
        return authorization
    except (KeyError, TypeError, ValueError, RecursionError) as error:
        raise ReviewedAuthorizationError("authorization payload is invalid") from error


def _encode_bytes(value: Any) -> Any:
    if isinstance(value, bytes):
        return {_BYTES_MARKER: base64.b64encode(value).decode("ascii")}
    if isinstance(value, BaseModel):
        return _encode_bytes(value.model_dump(mode="json"))
    if isinstance(value, ReferenceImageEvidence):
        return {field.name: _encode_bytes(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, CandidateApproval):
        return {
            "candidate_id": value.candidate_id,
            "sam_response_sha256": value.sam_response_sha256,
        }
    if isinstance(value, Mapping):
        if _BYTES_MARKER in value:
            raise ReviewedAuthorizationError("authorization contains a reserved key")
        return {str(key): _encode_bytes(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_encode_bytes(item) for item in value]
    return value


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def _strict_json(payload: bytes) -> dict[str, Any]:
    from .prompts import require_stored_json_depth

    require_stored_json_depth(payload)

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate stored request key")
            result[key] = value
        return result

    def reject_constant(_: str) -> None:
        raise ValueError("non-finite stored request value")

    try:
        value = loads_bounded(
            payload,
            object_pairs_hook=unique,
            parse_constant=reject_constant,
            max_depth=MAX_STORED_JSON_DEPTH,
        )
    except RecursionError as error:
        # Excessive nesting is refused as invalid input instead of crashing the caller.
        raise ValueError("stored request nesting is too deep") from error
    if not isinstance(value, dict):
        raise ValueError("stored request is not an object")
    return value


def _validate_sha256(value: str, label: str) -> None:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise ValueError(f"{label} is invalid")


def decode_reviewed_execution_authorization(
    payload: bytes,
) -> ReviewedExecutionAuthorization:
    """Decode the strict versioned manifest before route qualification checks."""

    if type(payload) is not bytes or not payload:
        raise ReviewedAuthorizationError("authorization manifest is empty")
    return _decode_authorization(payload)


def encode_reviewed_execution_authorization(
    authorization: ReviewedExecutionAuthorization,
) -> bytes:
    """Encode one typed trusted review decision for the HTTP import boundary."""

    if not isinstance(authorization, ReviewedExecutionAuthorization):
        raise TypeError("reviewed authorization is invalid")
    return _encode_authorization(authorization)


__all__ = [
    "ReviewedAuthorizationError",
    "ReviewedExecutionAuthorization",
    "ReviewedExecutionRegistry",
    "decode_reviewed_execution_authorization",
    "encode_reviewed_execution_authorization",
    "reviewed_authorization_bundle_sha256",
    "runtime_config_sha256",
]
