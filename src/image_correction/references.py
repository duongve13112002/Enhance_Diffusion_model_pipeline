"""Typed reference evidence and deterministic applicability decisions."""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    PlainSerializer,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_serializer,
    field_validator,
    model_validator,
)

from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.immutables import deep_freeze, deep_thaw

FrozenStringMapping = Annotated[
    Mapping[str, str],
    AfterValidator(deep_freeze),
    PlainSerializer(deep_thaw, return_type=dict[str, str]),
]
FrozenJsonMapping = Annotated[
    Mapping[str, JsonValue],
    AfterValidator(deep_freeze),
    PlainSerializer(deep_thaw, return_type=dict[str, JsonValue]),
]
FrozenScoreMapping = Annotated[
    Mapping[str, StrictFloat],
    AfterValidator(deep_freeze),
    PlainSerializer(deep_thaw, return_type=dict[str, float]),
]


class ReferenceModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,
        allow_inf_nan=False,
    )


class ConceptKind(StrEnum):
    CONCEPT = "concept"
    PLACE = "place"
    ORGANIZATION = "organization"
    ROLE = "role"
    UNIFORM = "uniform"
    COMPONENT = "component"
    INSIGNIA = "insignia"
    LANDMARK = "landmark"
    EVENT = "event"
    STYLE = "style"


class EdgeType(StrEnum):
    BROADER_THAN = "broader_than"
    NARROWER_THAN = "narrower_than"
    VARIANT_OF = "variant_of"
    PART_OF = "part_of"
    LOCATED_IN = "located_in"
    DEPICTS = "depicts"
    VIEW_OF = "view_of"
    APPLIES_TO = "applies_to"
    REQUIRES_COMPONENT = "requires_component"
    INCOMPATIBLE_WITH = "incompatible_with"
    SUPERSEDES = "supersedes"
    EXACT_MATCH = "exact_match"
    CLOSE_MATCH = "close_match"


class ReferenceRole(StrEnum):
    BINDING_STANDARD = "binding_standard"
    IDENTITY_REFERENCE = "identity_reference"
    COMPONENT_EVIDENCE = "component_evidence"
    CONTEXT_REFERENCE = "context_reference"
    ILLUSTRATION = "illustration"
    NEGATIVE_EXAMPLE = "negative_example"
    VERIFICATION_ONLY = "verification_only"
    PLACEMENT_GUIDE = "placement_guide"


EDITOR_INPUT_ROLES = frozenset(
    {
        ReferenceRole.BINDING_STANDARD,
        ReferenceRole.IDENTITY_REFERENCE,
        ReferenceRole.COMPONENT_EVIDENCE,
        ReferenceRole.ILLUSTRATION,
        ReferenceRole.PLACEMENT_GUIDE,
    }
)


class AssertionStatus(StrEnum):
    OFFICIAL = "official"
    EXPERT_CURATED = "expert_curated"
    USER_APPROVED = "user_approved"
    UNVERIFIED = "unverified"


class LifecycleState(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"


class GateName(StrEnum):
    APPROVED_SOURCE = "approved_source"
    RIGHTS_OK = "rights_ok"
    TARGET_IDENTITY_MATCH = "target_identity_match"
    JURISDICTION_MATCH = "jurisdiction_match"
    ORGANIZATION_MATCH = "organization_match"
    ROLE_RANK_MATCH = "role_rank_match"
    VERSION_TIME_MATCH = "version_time_match"
    SEASON_CONTEXT_MATCH = "season_context_match"
    NO_NEGATED_CONSTRAINT_CONFLICT = "no_negated_constraint_conflict"


class GateState(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"


class RightsAction(StrEnum):
    STORE = "store"
    INDEX_TEXT = "index_text"
    INDEX_IMAGE = "index_image"
    DISPLAY_TO_USER = "display_to_user"
    SEND_TO_CLOUD = "send_to_cloud"
    USE_AS_EDITOR_INPUT = "use_as_editor_input"
    CREATE_DERIVATIVE = "create_derivative"
    PUBLISH_OUTPUT = "publish_output"
    TRAIN_OR_FINETUNE = "train_or_finetune"


class RightsDecision(StrEnum):
    GRANTED = "granted"
    DENIED = "denied"
    UNKNOWN = "unknown"


class BindingStrength(StrEnum):
    MUST_MATCH = "MUST_MATCH"
    SHOULD_GUIDE = "SHOULD_GUIDE"
    CONTEXT_ONLY = "CONTEXT_ONLY"
    MUST_NOT_MATCH = "MUST_NOT_MATCH"
    VERIFY_ONLY = "VERIFY_ONLY"


class BindingDecision(StrEnum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    NEEDS_REVIEW = "needs_review"


# Protocol-bound sanity cap on a concept description (the semantic projection's own cap);
# the curator import profile sets the deployment limit below it.
MAX_CONCEPT_DESCRIPTION_CHARACTERS = 8_192
# Protocol-bound: the bound of a curator-confirmed variant tag (decision 357).
MAX_VARIANT_TAG_CHARACTERS = 128
# Protocol-bound: the concept contract's preferred-label bound.
MAX_CONCEPT_LABEL_CHARACTERS = 1_024


class ReferenceConcept(ReferenceModel):
    concept_id: RegistryId
    version_id: RegistryId
    kind: ConceptKind
    preferred_label: str = Field(min_length=1, max_length=MAX_CONCEPT_LABEL_CHARACTERS)
    labels: FrozenStringMapping = Field(default_factory=dict)
    lifecycle_state: LifecycleState = LifecycleState.ACTIVE
    # Curator prose kept verbatim (NFC). It is left out of the serialized form when absent,
    # so every concept stored before this field existed keeps its payload digest.
    description: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_CONCEPT_DESCRIPTION_CHARACTERS,
        exclude_if=lambda value: value is None,
    )

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if unicodedata.normalize("NFC", value) != value:
            raise ValueError("a concept description must be NFC text")
        if not value.strip() or value != value.strip():
            raise ValueError("a concept description may not be blank or padded")
        if any(
            unicodedata.category(character) in {"Cc", "Cf", "Cs"} and character != "\n"
            for character in value
        ):
            raise ValueError("a concept description may not contain control characters")
        return value


class ReferenceEdge(ReferenceModel):
    edge_id: RegistryId
    source_id: RegistryId
    relationship: EdgeType
    target_id: RegistryId
    version_id: RegistryId
    sha256: Sha256Digest

    @model_validator(mode="after")
    def reject_self_edge(self) -> ReferenceEdge:
        if self.source_id == self.target_id:
            raise ValueError("reference edges may not point to the same record")
        return self


class ReferenceAssertion(ReferenceModel):
    assertion_id: RegistryId
    subject_id: RegistryId
    predicate: str = Field(min_length=1, max_length=256)
    object_or_value: JsonValue
    qualifiers: FrozenJsonMapping = Field(default_factory=dict)
    source_document_id: RegistryId
    selector: str = Field(min_length=1, max_length=4_096)
    publisher_id: RegistryId
    authority_tier: str = Field(min_length=1, max_length=128)
    extraction_activity_id: RegistryId
    asserted_by: RegistryId
    reviewed_by: RegistryId | None = None
    reviewed_at: datetime | None = None
    status: AssertionStatus
    version_id: RegistryId
    sha256: Sha256Digest
    revision_of: RegistryId | None = None
    supersedes: tuple[RegistryId, ...] = ()
    withdrawn: StrictBool = False
    currentness_checked_at: datetime | None = None

    @model_validator(mode="after")
    def require_review_evidence(self) -> ReferenceAssertion:
        if (self.reviewed_by is None) != (self.reviewed_at is None):
            raise ValueError("reviewed_by and reviewed_at must be supplied together")
        object.__setattr__(self, "object_or_value", deep_freeze(self.object_or_value))
        return self

    @field_serializer("object_or_value")
    def serialize_object_or_value(self, value: object) -> object:
        return deep_thaw(value)


class RightsPolicy(ReferenceModel):
    policy_id: RegistryId
    version_id: RegistryId
    permissions: Mapping[RightsAction, RightsDecision] = Field(default_factory=dict)
    license_id: str | None = Field(default=None, max_length=512)
    rights_holder: str | None = Field(default=None, max_length=1_024)
    attribution_duties: tuple[str, ...] = ()
    territories: tuple[str, ...] = ()
    commercial_use_allowed: StrictBool | None = None
    expires_at: datetime | None = None
    privacy_or_biometric_restrictions: tuple[str, ...] = ()
    cloud_retention_allowed: StrictBool | None = None

    @model_validator(mode="after")
    def freeze_permissions(self) -> RightsPolicy:
        if self.territories:
            raise ValueError("rights policy territories require a supported territory authority")
        if self.privacy_or_biometric_restrictions:
            raise ValueError(
                "rights policy privacy_or_biometric_restrictions require a supported "
                "privacy authority"
            )
        object.__setattr__(self, "permissions", deep_freeze(self.permissions))
        return self

    @field_serializer("permissions")
    def serialize_permissions(self, value: object) -> object:
        return deep_thaw(value)

    def decision_for(self, action: RightsAction) -> RightsDecision:
        """Return an explicit decision, denying an omitted permission by default."""

        return self.permissions.get(action, RightsDecision.DENIED)


class ReferenceAsset(ReferenceModel):
    asset_id: RegistryId
    version_id: RegistryId
    sha256: Sha256Digest
    content_type: str = Field(min_length=1, max_length=256)
    roles: tuple[ReferenceRole, ...]
    assertion_ids: tuple[RegistryId, ...] = ()
    rights_policy_id: RegistryId
    lifecycle_state: LifecycleState = LifecycleState.ACTIVE
    # Decision 357: the curator-confirmed variant of the depicted concept, copied verbatim (NFC)
    # from the description. Left out of the serialized form when absent, so every asset stored
    # before this field existed keeps its payload digest.
    variant_tag: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_VARIANT_TAG_CHARACTERS,
        exclude_if=lambda value: value is None,
    )

    # Batch E1b (decision 351): the kind of the concept this asset depicts (place, landmark, ...),
    # stamped by an import whose profile asks for it. Left out of the serialized form when absent,
    # so every asset stored before this field existed keeps its payload digest.
    concept_kind: ConceptKind | None = Field(default=None, exclude_if=lambda value: value is None)
    # Curator-confirmed item-only composition of this exact asset. A singleton
    # description or assertion does not supply this fact.
    item_alone_concept_id: RegistryId | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @field_validator("variant_tag")
    @classmethod
    def validate_variant_tag(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = unicodedata.normalize("NFC", value)
        if not value.strip():
            raise ValueError("a variant tag may not be blank")
        if any(
            unicodedata.category(character) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for character in value
        ):
            raise ValueError("a variant tag may not hold control or invisible characters")
        return value

    @field_validator("roles")
    @classmethod
    def require_unique_roles(cls, value: tuple[ReferenceRole, ...]) -> tuple[ReferenceRole, ...]:
        if not value:
            raise ValueError("a reference asset needs at least one role")
        if len(value) != len(set(value)):
            raise ValueError("reference roles must be unique")
        return value


# Wire permission identifiers, compared only with structured transfer fields.
# These are never scanned in a prompt or used to recognize user intent.
STANDARD_PROHIBITED_TRANSFERS = frozenset(
    {
        "person_identity",
        "body_shape",
        "pose",
        "expression",
        "background",
        "layout",
        "lighting",
        "weather",
        "unbound_text",
        "watermark",
        "signature",
        "unbound_logo",
        "style",
        "color_palette",
    }
)


class TransferPolicy(ReferenceModel):
    """Explicit allowlist; every omitted property is prohibited."""

    allowed_properties: frozenset[str] = frozenset()
    prohibited_properties: frozenset[str] = STANDARD_PROHIBITED_TRANSFERS

    @field_validator("allowed_properties", "prohibited_properties")
    @classmethod
    def validate_property_names(cls, value: frozenset[str]) -> frozenset[str]:
        for item in value:
            if not item or item == "*" or len(item) > 128:
                raise ValueError("transfer properties must be explicit bounded names")
        return value

    @model_validator(mode="after")
    def reject_conflicting_rules(self) -> TransferPolicy:
        if not STANDARD_PROHIBITED_TRANSFERS.issubset(self.prohibited_properties):
            raise ValueError("standard prohibited transfer groups may not be removed")
        overlap = self.allowed_properties & self.prohibited_properties
        if overlap:
            raise ValueError("a transfer property cannot be both allowed and prohibited")
        return self

    def allows(self, property_name: str) -> bool:
        return (
            property_name in self.allowed_properties
            and property_name not in self.prohibited_properties
        )


class ApplicabilityGate(ReferenceModel):
    name: GateName
    state: GateState
    mandatory: StrictBool = True
    evidence_assertion_ids: tuple[RegistryId, ...] = ()
    reason_code: str | None = Field(default=None, max_length=128)


class StoreReaderPolicy(ReferenceModel):
    """Explicit reader profile and immutable protocol identity, usable without a client."""

    mode: StrictStr
    provider_id: StrictStr
    role: StrictStr
    require_different_model: StrictBool
    timeout_seconds: StrictFloat = Field(gt=0)
    max_calls: StrictInt = Field(gt=0)
    max_envelope_bytes: StrictInt = Field(gt=0)
    reader_model_id: StrictStr = Field(min_length=1)
    template_sha256: Sha256Digest
    allow_cloud: StrictBool


class StoreTransferSource(ReferenceModel):
    """The writer is a typed transfer-policy record, never an inferred author."""

    record_id: RegistryId
    payload_sha256: Sha256Digest
    transfer_role: Literal["allowed", "prohibited"]
    phrase_sha256: Sha256Digest


class StoreTransferBatch(ReferenceModel):
    # Protocol-bound: changes to the binding/response contract require a new wire version.
    contract_version: Literal["store-transfer-reading/1"]
    policy: StoreReaderPolicy
    sources: tuple[StoreTransferSource, ...]
    phrase_sha256: tuple[Sha256Digest, ...]
    request_sha256: Sha256Digest
    binding_sha256: Sha256Digest
    response_json: StrictStr
    response_sha256: Sha256Digest


class StoreTransferProof(ReferenceModel):
    record_id: RegistryId
    payload_sha256: Sha256Digest
    batches: tuple[StoreTransferBatch, ...]


class StoreTransferPhraseDrop(ReferenceModel):
    phrase_sha256: Sha256Digest
    transfer_role: Literal["allowed", "prohibited"]
    outcome: Literal["dropped_unsafe_transfer_text"]


class ReferenceBindingCandidate(ReferenceModel):
    binding_id: RegistryId
    requirement_id: RegistryId
    target_entity_id: RegistryId | None = None
    target_region_id: RegistryId | None = None
    reference_asset_id: RegistryId
    reference_version_id: RegistryId
    reference_sha256: Sha256Digest
    rights_policy_id: RegistryId
    reference_role: ReferenceRole
    binding_strength: BindingStrength
    source_assertion_id: RegistryId | None = None
    selector: str | None = Field(default=None, max_length=4_096)
    applicability_gates: tuple[ApplicabilityGate, ...]
    required_rights_actions: frozenset[RightsAction] = Field(min_length=1)
    requested_transfers: frozenset[str] = frozenset()
    transfer_policy: TransferPolicy = Field(default_factory=TransferPolicy)
    store_transfer_proof: StoreTransferProof | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    matched_facts: tuple[str, ...] = ()
    conflicting_facts: tuple[str, ...] = ()
    unknown_facts: tuple[str, ...] = ()
    retrieval_scores: FrozenScoreMapping = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_candidate_shape(self) -> ReferenceBindingCandidate:
        if self.target_entity_id is None and self.target_region_id is None:
            raise ValueError("a binding needs a target entity or target region")
        names = [gate.name for gate in self.applicability_gates]
        if len(names) != len(set(names)):
            raise ValueError("applicability gate names must be unique")
        for score in self.retrieval_scores.values():
            if not 0.0 <= score <= 1.0:
                raise ValueError("retrieval scores must be in the inclusive range [0, 1]")
        for item in self.requested_transfers:
            if not item or item == "*" or len(item) > 128:
                raise ValueError("requested transfers must be explicit bounded names")
        if (
            self.requested_transfers
            and RightsAction.USE_AS_EDITOR_INPUT not in self.required_rights_actions
        ):
            raise ValueError("requested transfers require use_as_editor_input rights")
        return self


class ReferenceBinding(ReferenceModel):
    binding_id: RegistryId
    requirement_id: RegistryId
    reference_asset_id: RegistryId
    reference_version_id: RegistryId
    reference_sha256: Sha256Digest
    reference_role: ReferenceRole
    binding_strength: BindingStrength
    decision: BindingDecision
    reason_codes: tuple[str, ...]
    matched_facts: tuple[str, ...]
    conflicting_facts: tuple[str, ...]
    unknown_facts: tuple[str, ...]
    allowed_transfers: frozenset[str]
    prohibited_transfers: frozenset[str]
    retrieval_scores: FrozenScoreMapping
    store_transfer_proof: StoreTransferProof | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


_ALLOWED_STRENGTHS: dict[ReferenceRole, frozenset[BindingStrength]] = {
    ReferenceRole.BINDING_STANDARD: frozenset(
        {BindingStrength.MUST_MATCH, BindingStrength.SHOULD_GUIDE}
    ),
    ReferenceRole.IDENTITY_REFERENCE: frozenset(
        {BindingStrength.MUST_MATCH, BindingStrength.SHOULD_GUIDE}
    ),
    ReferenceRole.COMPONENT_EVIDENCE: frozenset(
        {BindingStrength.MUST_MATCH, BindingStrength.SHOULD_GUIDE}
    ),
    ReferenceRole.CONTEXT_REFERENCE: frozenset({BindingStrength.CONTEXT_ONLY}),
    ReferenceRole.ILLUSTRATION: frozenset(
        {BindingStrength.SHOULD_GUIDE, BindingStrength.CONTEXT_ONLY}
    ),
    ReferenceRole.NEGATIVE_EXAMPLE: frozenset({BindingStrength.MUST_NOT_MATCH}),
    ReferenceRole.VERIFICATION_ONLY: frozenset({BindingStrength.VERIFY_ONLY}),
    ReferenceRole.PLACEMENT_GUIDE: frozenset({BindingStrength.SHOULD_GUIDE}),
}


def evaluate_reference_binding(
    candidate: ReferenceBindingCandidate,
    rights_policy: RightsPolicy,
    *,
    evaluated_at: datetime | None = None,
) -> ReferenceBinding:
    """Evaluate hard facts, rights, and transfers without using similarity as authority."""

    rejection_reasons: list[str] = []
    review_reasons: list[str] = []
    decision_time = evaluated_at or datetime.now(UTC)
    if decision_time.tzinfo is None or decision_time.utcoffset() is None:
        raise ValueError("reference evaluation time must include a timezone")

    if candidate.rights_policy_id != rights_policy.policy_id:
        rejection_reasons.append("rights_policy_mismatch")

    if rights_policy.expires_at is not None:
        expiry = rights_policy.expires_at
        if expiry.tzinfo is None or expiry.utcoffset() is None:
            review_reasons.append("rights_expiry_timezone_unknown")
        elif decision_time >= expiry:
            rejection_reasons.append("rights_policy_expired")

    gate_by_name = {gate.name: gate for gate in candidate.applicability_gates}
    for gate_name in GateName:
        gate = gate_by_name.get(gate_name)
        if gate is None:
            review_reasons.append(f"gate_missing:{gate_name.value}")
        elif gate.mandatory and gate.state is GateState.FAIL:
            rejection_reasons.append(f"gate_failed:{gate_name.value}")
        elif gate.mandatory and gate.state is GateState.UNKNOWN:
            review_reasons.append(f"gate_unknown:{gate_name.value}")

    if candidate.conflicting_facts:
        rejection_reasons.append("conflicting_mandatory_fact")
    if candidate.unknown_facts:
        review_reasons.append("unknown_mandatory_fact")

    if candidate.binding_strength not in _ALLOWED_STRENGTHS[candidate.reference_role]:
        rejection_reasons.append("role_strength_conflict")

    for action in sorted(candidate.required_rights_actions, key=lambda item: item.value):
        rights_decision = rights_policy.decision_for(action)
        if rights_decision is RightsDecision.DENIED:
            rejection_reasons.append(f"right_denied:{action.value}")
        elif rights_decision is RightsDecision.UNKNOWN:
            review_reasons.append(f"right_unknown:{action.value}")

    if RightsAction.SEND_TO_CLOUD in candidate.required_rights_actions:
        if rights_policy.cloud_retention_allowed is False:
            rejection_reasons.append("cloud_retention_denied")
        elif rights_policy.cloud_retention_allowed is None:
            review_reasons.append("cloud_retention_unknown")

    denied_transfers = sorted(
        property_name
        for property_name in candidate.requested_transfers
        if not candidate.transfer_policy.allows(property_name)
    )
    rejection_reasons.extend(f"transfer_denied:{name}" for name in denied_transfers)

    if rejection_reasons:
        decision = BindingDecision.REJECTED
        reasons = tuple(dict.fromkeys(rejection_reasons + review_reasons))
    elif review_reasons:
        decision = BindingDecision.NEEDS_REVIEW
        reasons = tuple(dict.fromkeys(review_reasons))
    else:
        decision = BindingDecision.ACCEPTED
        reasons = ("all_mandatory_gates_passed",)

    prohibited = set(candidate.transfer_policy.prohibited_properties)
    prohibited.update(
        name for name in candidate.requested_transfers if not candidate.transfer_policy.allows(name)
    )
    return ReferenceBinding(
        binding_id=candidate.binding_id,
        requirement_id=candidate.requirement_id,
        reference_asset_id=candidate.reference_asset_id,
        reference_version_id=candidate.reference_version_id,
        reference_sha256=candidate.reference_sha256,
        reference_role=candidate.reference_role,
        binding_strength=candidate.binding_strength,
        decision=decision,
        reason_codes=reasons,
        matched_facts=candidate.matched_facts,
        conflicting_facts=candidate.conflicting_facts,
        unknown_facts=candidate.unknown_facts,
        allowed_transfers=(
            frozenset(
                property_name
                for property_name in candidate.requested_transfers
                if candidate.transfer_policy.allows(property_name)
            )
            if decision is BindingDecision.ACCEPTED
            else frozenset()
        ),
        prohibited_transfers=frozenset(prohibited),
        retrieval_scores=candidate.retrieval_scores,
        store_transfer_proof=candidate.store_transfer_proof,
    )
