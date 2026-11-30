"""Immutable knowledge records built on the existing reference semantics."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from enum import Enum, StrEnum
from itertools import pairwise
from pathlib import PurePosixPath, PureWindowsPath
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StrictFloat,
    StrictInt,
    field_validator,
    model_validator,
)

from image_correction.contracts import RegistryId, Sha256Digest
from image_correction.immutables import deep_freeze, deep_thaw
from image_correction.references import (
    EdgeType,
    ReferenceAssertion,
    ReferenceAsset,
    ReferenceConcept,
    ReferenceEdge,
    ReferenceRole,
    RightsPolicy,
    TransferPolicy,
)

KNOWLEDGE_SCHEMA_VERSION: Literal["knowledge-v1"] = "knowledge-v1"
# No source width or count ceiling on a knowledge-v1 record field (decision 315, ratchet 4E G05):
# the text and count limits of a curation request are the ``knowledge.api.curation_limits``
# profile values, checked where a record is created (``knowledge_api``); a width is not part of
# the payload hash, so a record written under an older width reads and hashes unchanged.
_NETWORK_LOCATOR = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")


class KnowledgeContractError(ValueError):
    """Raised when a set of otherwise typed records violates graph or revision rules."""


class KnowledgeModel(BaseModel):
    """Strict immutable base for knowledge-owned contracts."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class KnowledgeRecordKind(StrEnum):
    PUBLISHER = "publisher"
    SOURCE_DOCUMENT = "source_document"
    PROVENANCE_ACTIVITY = "provenance_activity"
    APPLICABILITY = "applicability"
    CONCEPT = "concept"
    EDGE = "edge"
    ASSERTION = "assertion"
    ASSET = "asset"
    RIGHTS_POLICY = "rights_policy"
    TRANSFER_POLICY = "transfer_policy"
    ASSET_REGION = "asset_region"
    CONFLICT = "conflict"


class KnowledgeDomain(StrEnum):
    VIETNAMESE_UNIFORM = "vietnamese_uniform"
    HANOI_LANDMARK = "hanoi_landmark"
    OTHER = "other"


class KnowledgeLifecycleState(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"


class ReviewState(StrEnum):
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class FacetState(StrEnum):
    KNOWN = "known"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class ReviewDecision(KnowledgeModel):
    state: ReviewState
    reviewed_by: RegistryId | None = None
    reviewed_at: datetime | None = None
    reason: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_review_evidence(self) -> ReviewDecision:
        reviewed = self.state in {ReviewState.APPROVED, ReviewState.REJECTED}
        if reviewed and (self.reviewed_by is None or self.reviewed_at is None):
            raise ValueError("completed review states require reviewer and review time")
        if not reviewed and (self.reviewed_by is not None or self.reviewed_at is not None):
            raise ValueError("unfinished review states may not carry review evidence")
        if self.state is ReviewState.REJECTED and self.reason is None:
            raise ValueError("a rejected review requires a reason")
        if self.reviewed_at is not None and not _is_aware(self.reviewed_at):
            raise ValueError("review time must include a timezone")
        return self


class FacetValue(KnowledgeModel):
    state: FacetState
    value: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_value_state(self) -> FacetValue:
        if (self.state is FacetState.KNOWN) != (self.value is not None):
            raise ValueError("known facets require a value and other facet states forbid one")
        return self


FrozenFacetMapping = Annotated[
    Mapping[str, FacetValue],
    AfterValidator(deep_freeze),
    PlainSerializer(deep_thaw, return_type=dict[str, FacetValue]),
]


class PublisherPayload(KnowledgeModel):
    kind: Literal[KnowledgeRecordKind.PUBLISHER] = KnowledgeRecordKind.PUBLISHER
    publisher_id: RegistryId
    name: str = Field(min_length=1)
    authority_tier: str = Field(min_length=1)
    jurisdiction: str | None = Field(default=None, min_length=1)


class SourceDocumentPayload(KnowledgeModel):
    kind: Literal[KnowledgeRecordKind.SOURCE_DOCUMENT] = KnowledgeRecordKind.SOURCE_DOCUMENT
    source_document_id: RegistryId
    title: str = Field(min_length=1)
    publisher_id: RegistryId
    asset_id: RegistryId
    source_locator: str = Field(min_length=1)
    selector: str = Field(min_length=1)
    languages: tuple[str, ...] = ()
    issued_at: datetime | None = None

    @field_validator("source_locator")
    @classmethod
    def validate_source_locator(cls, value: str) -> str:
        """Accept inert provenance identifiers without making them fetchable inputs."""

        parsed = urlsplit(value)
        if parsed.scheme == "https":
            if (
                not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.fragment
            ):
                raise ValueError(
                    "HTTPS source locators require a host and forbid credentials/fragments"
                )
            try:
                _ = parsed.port
            except ValueError as error:
                raise ValueError("HTTPS source locator port is invalid") from error
            return value
        if parsed.scheme == "urn" and parsed.path and not parsed.netloc:
            return value
        raise ValueError("source locators must be inert HTTPS or URN provenance identifiers")

    @field_validator("languages")
    @classmethod
    def validate_languages(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("source document languages must be unique")
        if any(not item or len(item) > 64 for item in value):
            raise ValueError("source document languages must be bounded non-empty tags")
        return value

    @field_validator("issued_at")
    @classmethod
    def validate_issued_at(cls, value: datetime | None) -> datetime | None:
        if value is not None and not _is_aware(value):
            raise ValueError("source document issue time must include a timezone")
        return value


class ProvenanceActivityPayload(KnowledgeModel):
    kind: Literal[KnowledgeRecordKind.PROVENANCE_ACTIVITY] = KnowledgeRecordKind.PROVENANCE_ACTIVITY
    activity_id: RegistryId
    activity_type: str = Field(min_length=1)
    agent_id: RegistryId
    input_version_ids: tuple[RegistryId, ...] = ()
    method: str = Field(min_length=1)

    @field_validator("input_version_ids")
    @classmethod
    def validate_inputs(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("provenance input versions must be unique")
        return value


class ApplicabilityPayload(KnowledgeModel):
    kind: Literal[KnowledgeRecordKind.APPLICABILITY] = KnowledgeRecordKind.APPLICABILITY
    applicability_id: RegistryId
    subject_id: RegistryId
    facets: FrozenFacetMapping

    @field_validator("facets")
    @classmethod
    def validate_facets(cls, value: Mapping[str, FacetValue]) -> Mapping[str, FacetValue]:
        if not value:
            raise ValueError("applicability records require at least one facet")
        for name in value:
            if not name or len(name) > 128:
                raise ValueError("applicability facet names must be bounded and non-empty")
        return value


class ConceptPayload(KnowledgeModel):
    kind: Literal[KnowledgeRecordKind.CONCEPT] = KnowledgeRecordKind.CONCEPT
    concept: ReferenceConcept


class EdgePayload(KnowledgeModel):
    kind: Literal[KnowledgeRecordKind.EDGE] = KnowledgeRecordKind.EDGE
    edge: ReferenceEdge


class AssertionPayload(KnowledgeModel):
    kind: Literal[KnowledgeRecordKind.ASSERTION] = KnowledgeRecordKind.ASSERTION
    assertion: ReferenceAssertion


class AssetPayload(KnowledgeModel):
    kind: Literal[KnowledgeRecordKind.ASSET] = KnowledgeRecordKind.ASSET
    asset: ReferenceAsset
    bundle_path: str = Field(min_length=1)
    applicability_id: RegistryId
    transfer_policy_id: RegistryId

    @field_validator("bundle_path")
    @classmethod
    def validate_bundle_path(cls, value: str) -> str:
        if _NETWORK_LOCATOR.match(value) or value.startswith(("//", "\\\\")):
            raise ValueError("asset bundle paths may not be network locators")
        if "\\" in value or PureWindowsPath(value).drive:
            raise ValueError("asset bundle paths must use portable relative POSIX syntax")
        path = PurePosixPath(value)
        if path.is_absolute() or not path.parts or ".." in path.parts or "." in path.parts:
            raise ValueError("asset bundle paths must be safe relative paths")
        return path.as_posix()


class RightsPolicyPayload(KnowledgeModel):
    kind: Literal[KnowledgeRecordKind.RIGHTS_POLICY] = KnowledgeRecordKind.RIGHTS_POLICY
    rights_policy: RightsPolicy


class TransferPolicyPayload(KnowledgeModel):
    kind: Literal[KnowledgeRecordKind.TRANSFER_POLICY] = KnowledgeRecordKind.TRANSFER_POLICY
    transfer_policy_id: RegistryId
    subject_id: RegistryId
    transfer_policy: TransferPolicy


class NormalizedRegionBox(KnowledgeModel):
    x0: StrictFloat = Field(ge=0.0, le=1.0)
    y0: StrictFloat = Field(ge=0.0, le=1.0)
    x1: StrictFloat = Field(ge=0.0, le=1.0)
    y1: StrictFloat = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_box(self) -> NormalizedRegionBox:
        if not all(math.isfinite(v) for v in (self.x0, self.y0, self.x1, self.y1)):
            raise ValueError("region coordinates must be finite")
        if self.x0 >= self.x1 or self.y0 >= self.y1:
            raise ValueError("region box must have positive width and height")
        return self

    @property
    def area(self) -> float:
        return (self.x1 - self.x0) * (self.y1 - self.y0)

    @property
    def selector(self) -> str:
        return "box:" + ",".join(str(v) for v in (self.x0, self.y0, self.x1, self.y1))


class AssetRegionPayload(KnowledgeModel):
    kind: Literal[KnowledgeRecordKind.ASSET_REGION] = KnowledgeRecordKind.ASSET_REGION
    region_id: RegistryId
    asset_id: RegistryId
    asset_version_id: RegistryId
    asset_sha256: Sha256Digest
    label: str = Field(min_length=1)
    role: ReferenceRole
    geometry: NormalizedRegionBox
    # Derived from the geometry (checked below), so its width is never a choice.
    selector: str = Field(min_length=1)
    assertion_ids: tuple[RegistryId, ...] = ()
    concept_ids: tuple[RegistryId, ...] = ()

    @model_validator(mode="after")
    def validate_region(self) -> AssetRegionPayload:
        if self.selector != self.geometry.selector:
            raise ValueError("region selector must be derived from geometry")
        links = (*self.assertion_ids, *self.concept_ids)
        if len(links) != len(set(links)):
            raise ValueError("region links must be unique")
        return self


class ConflictResolution(KnowledgeModel):
    winning_record_id: RegistryId
    reason: str = Field(min_length=1)


FrozenMemberPins = Annotated[
    Mapping[RegistryId, RegistryId],
    AfterValidator(deep_freeze),
    PlainSerializer(deep_thaw, return_type=dict[str, str]),
]


class ConflictPayload(KnowledgeModel):
    kind: Literal[KnowledgeRecordKind.CONFLICT] = KnowledgeRecordKind.CONFLICT
    conflict_id: RegistryId
    conflict_type: Literal[
        "version", "identity", "jurisdiction", "context", "negation", "provenance", "rights"
    ]
    # A conflict needs two members; the member, summary and payload-size limits are the
    # ``curation_limits`` profile values (``knowledge_api._check_conflict_limits``).
    member_record_ids: tuple[RegistryId, ...] = Field(min_length=2)
    member_version_ids: FrozenMemberPins = Field(min_length=2)
    summary: str = Field(min_length=1)
    resolution: ConflictResolution | None = None
    dismissal_reason: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def validate_members(self) -> ConflictPayload:
        if len(self.member_record_ids) != len(set(self.member_record_ids)):
            raise ValueError("conflict members must be unique")
        if set(self.member_version_ids) != set(self.member_record_ids):
            raise ValueError("conflict pins must cover exactly the members")
        if len(set(self.member_version_ids.values())) != len(self.member_record_ids):
            raise ValueError("conflict member versions must be unique")
        if self.conflict_id in self.member_record_ids:
            raise ValueError("a conflict cannot contain itself")
        if self.resolution is not None:
            if self.resolution.winning_record_id not in self.member_record_ids:
                raise ValueError("conflict winner must be a member")
            if self.dismissal_reason is not None:
                raise ValueError("a conflict cannot be resolved and dismissed")
        return self


KnowledgePayload = Annotated[
    PublisherPayload
    | SourceDocumentPayload
    | ProvenanceActivityPayload
    | ApplicabilityPayload
    | ConceptPayload
    | EdgePayload
    | AssertionPayload
    | AssetPayload
    | RightsPolicyPayload
    | TransferPolicyPayload
    | AssetRegionPayload
    | ConflictPayload,
    Field(discriminator="kind"),
]


class KnowledgeRecord(KnowledgeModel):
    """One immutable revision of a stable logical knowledge identity."""

    schema_version: Literal["knowledge-v1"] = KNOWLEDGE_SCHEMA_VERSION
    record_id: RegistryId
    version_id: RegistryId
    domain: KnowledgeDomain
    revision_number: StrictInt = Field(ge=1)
    revision_of: RegistryId | None
    created_at: datetime
    created_by: RegistryId
    lifecycle_state: KnowledgeLifecycleState
    review: ReviewDecision
    payload_sha256: Sha256Digest
    payload: KnowledgePayload

    @model_validator(mode="after")
    def validate_version(self) -> KnowledgeRecord:
        if not _is_aware(self.created_at):
            raise ValueError("knowledge record creation time must include a timezone")
        if (self.revision_number == 1) != (self.revision_of is None):
            raise ValueError("only revision one may omit revision_of")
        if self.revision_of == self.version_id:
            raise ValueError("a knowledge revision may not revise itself")
        if self.record_id != payload_identity(self.payload):
            raise ValueError("record_id must match the typed payload identity")
        if self.payload_sha256 != knowledge_payload_sha256(self.payload):
            raise ValueError("knowledge payload hash does not match canonical payload content")
        if self.lifecycle_state is KnowledgeLifecycleState.ACTIVE:
            if self.review.state is not ReviewState.APPROVED:
                raise ValueError("active knowledge must be explicitly approved")
        elif self.lifecycle_state is KnowledgeLifecycleState.REJECTED:
            if self.review.state is not ReviewState.REJECTED:
                raise ValueError("rejected lifecycle requires a rejected review")
        elif (
            self.lifecycle_state
            in {
                KnowledgeLifecycleState.SUPERSEDED,
                KnowledgeLifecycleState.WITHDRAWN,
            }
            and self.review.state is not ReviewState.APPROVED
        ):
            raise ValueError("terminal lifecycle changes require explicit approval")
        return self

    @property
    def kind(self) -> KnowledgeRecordKind:
        return KnowledgeRecordKind(self.payload.kind)

    @property
    def etag(self) -> str:
        return hashlib.sha256(canonical_json_bytes(self.model_dump(mode="python"))).hexdigest()


class AuditAction(StrEnum):
    CREATE = "create"
    REVISE = "revise"
    IMPORT = "import"
    MANIFEST_APPROVE = "manifest_approve"


class KnowledgeAuditEvent(KnowledgeModel):
    event_id: RegistryId
    occurred_at: datetime
    actor_id: RegistryId
    action: AuditAction
    record_id: RegistryId | None = None
    version_id: RegistryId | None = None
    idempotency_key_sha256: Sha256Digest
    record_etag: Sha256Digest | None = None
    manifest_id: RegistryId | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("occurred_at")
    @classmethod
    def validate_time(cls, value: datetime) -> datetime:
        if not _is_aware(value):
            raise ValueError("audit event time must include a timezone")
        return value


def canonical_json_bytes(value: object) -> bytes:
    """Serialize validated content deterministically for hashes and idempotency."""

    return json.dumps(
        _canonicalize_json_value(value),
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def knowledge_payload_sha256(payload: KnowledgePayload) -> str:
    """Return the canonical digest stored by a knowledge record."""

    return hashlib.sha256(canonical_json_bytes(payload.model_dump(mode="python"))).hexdigest()


def payload_identity(payload: KnowledgePayload) -> str:
    """Return the stable identity already owned by one typed payload."""

    if isinstance(payload, PublisherPayload):
        return payload.publisher_id
    if isinstance(payload, SourceDocumentPayload):
        return payload.source_document_id
    if isinstance(payload, ProvenanceActivityPayload):
        return payload.activity_id
    if isinstance(payload, ApplicabilityPayload):
        return payload.applicability_id
    if isinstance(payload, ConceptPayload):
        return payload.concept.concept_id
    if isinstance(payload, EdgePayload):
        return payload.edge.edge_id
    if isinstance(payload, AssertionPayload):
        return payload.assertion.assertion_id
    if isinstance(payload, AssetPayload):
        return payload.asset.asset_id
    if isinstance(payload, RightsPolicyPayload):
        return payload.rights_policy.policy_id
    if isinstance(payload, AssetRegionPayload):
        return payload.region_id
    if isinstance(payload, ConflictPayload):
        return payload.conflict_id
    return payload.transfer_policy_id


_ALLOWED_LIFECYCLE_TRANSITIONS: Mapping[
    KnowledgeLifecycleState, frozenset[KnowledgeLifecycleState]
] = {
    KnowledgeLifecycleState.DRAFT: frozenset(
        {
            KnowledgeLifecycleState.DRAFT,
            KnowledgeLifecycleState.ACTIVE,
            KnowledgeLifecycleState.REJECTED,
            KnowledgeLifecycleState.WITHDRAWN,
        }
    ),
    KnowledgeLifecycleState.ACTIVE: frozenset(
        {
            KnowledgeLifecycleState.ACTIVE,
            KnowledgeLifecycleState.SUPERSEDED,
            KnowledgeLifecycleState.WITHDRAWN,
        }
    ),
    KnowledgeLifecycleState.REJECTED: frozenset(
        {KnowledgeLifecycleState.DRAFT, KnowledgeLifecycleState.REJECTED}
    ),
    KnowledgeLifecycleState.SUPERSEDED: frozenset(),
    KnowledgeLifecycleState.WITHDRAWN: frozenset(),
}


def validate_revision_transition(previous: KnowledgeRecord, current: KnowledgeRecord) -> None:
    """Validate one append-only revision transition without changing either record."""

    if current.record_id != previous.record_id:
        raise KnowledgeContractError("a revision must retain its stable record identity")
    if current.kind is not previous.kind:
        raise KnowledgeContractError("a revision may not change its record kind")
    if current.domain is not previous.domain:
        raise KnowledgeContractError("a revision may not change its knowledge domain")
    if current.revision_number != previous.revision_number + 1:
        raise KnowledgeContractError("knowledge revision numbers must be contiguous")
    if current.revision_of != previous.version_id:
        raise KnowledgeContractError("revision_of must name the immediately preceding version")
    if current.version_id == previous.version_id:
        raise KnowledgeContractError("knowledge versions must have unique identities")
    if current.created_at < previous.created_at:
        raise KnowledgeContractError("knowledge revision times may not move backwards")
    previous_nested_version = _nested_version_id(previous.payload)
    current_nested_version = _nested_version_id(current.payload)
    if (
        current.payload_sha256 != previous.payload_sha256
        and previous_nested_version is not None
        and current_nested_version == previous_nested_version
    ):
        raise KnowledgeContractError(
            "changed reference payloads require a new nested version identity"
        )
    if current.lifecycle_state not in _ALLOWED_LIFECYCLE_TRANSITIONS[previous.lifecycle_state]:
        raise KnowledgeContractError("knowledge lifecycle transition is not permitted")


def validate_curation_record(record: KnowledgeRecord) -> None:
    """Enforce additive kind invariants without changing legacy record serialization."""
    payload = record.payload
    if not isinstance(payload, ConflictPayload):
        return
    if record.lifecycle_state is KnowledgeLifecycleState.DRAFT:
        if payload.resolution is not None or payload.dismissal_reason is not None:
            raise KnowledgeContractError("open conflicts may not carry a decision")
        if record.review.state is not ReviewState.DRAFT:
            raise KnowledgeContractError("conflicts use dedicated decision routes")
    elif record.lifecycle_state is KnowledgeLifecycleState.ACTIVE:
        if payload.resolution is None or record.review.state is not ReviewState.APPROVED:
            raise KnowledgeContractError("resolved conflicts require approved resolution evidence")
    elif record.lifecycle_state is KnowledgeLifecycleState.WITHDRAWN:
        if payload.dismissal_reason is None or record.review.state is not ReviewState.APPROVED:
            raise KnowledgeContractError("dismissed conflicts require approved dismissal evidence")
    else:
        raise KnowledgeContractError("conflicts support only open, resolved and dismissed states")


def _nested_version_id(payload: KnowledgePayload) -> str | None:
    if isinstance(payload, ConceptPayload):
        return payload.concept.version_id
    if isinstance(payload, EdgePayload):
        return payload.edge.version_id
    if isinstance(payload, AssertionPayload):
        return payload.assertion.version_id
    if isinstance(payload, AssetPayload):
        return payload.asset.version_id
    if isinstance(payload, RightsPolicyPayload):
        return payload.rights_policy.version_id
    return None


def validate_revision_chains(records: Sequence[KnowledgeRecord]) -> None:
    """Validate complete per-record chains and globally unique version identities."""

    if not records:
        raise KnowledgeContractError("a knowledge record collection may not be empty")
    version_ids = [record.version_id for record in records]
    if len(version_ids) != len(set(version_ids)):
        raise KnowledgeContractError("knowledge version identities must be unique")
    by_record: dict[str, list[KnowledgeRecord]] = {}
    for record in records:
        by_record.setdefault(record.record_id, []).append(record)
    for chain in by_record.values():
        chain.sort(key=lambda item: item.revision_number)
        if chain[0].revision_number != 1:
            raise KnowledgeContractError("imported knowledge chains must begin at revision one")
        for previous, current in pairwise(chain):
            validate_revision_transition(previous, current)


_HIERARCHY_RELATIONSHIPS = frozenset(
    {
        EdgeType.BROADER_THAN,
        EdgeType.NARROWER_THAN,
        EdgeType.VARIANT_OF,
        EdgeType.PART_OF,
        EdgeType.LOCATED_IN,
    }
)


def validate_hierarchy_acyclic(records: Sequence[KnowledgeRecord]) -> None:
    """Reject cycles across current hierarchy-bearing edge records."""

    graph: dict[str, set[str]] = {}
    for record in records:
        if not isinstance(record.payload, EdgePayload):
            continue
        edge = record.payload.edge
        if edge.relationship not in _HIERARCHY_RELATIONSHIPS:
            continue
        source, target = _normalized_hierarchy_arc(edge)
        graph.setdefault(source, set()).add(target)
        graph.setdefault(target, set())

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            raise KnowledgeContractError("knowledge hierarchy contains a cycle")
        if node in visited:
            return
        visiting.add(node)
        for target in graph.get(node, ()):
            visit(target)
        visiting.remove(node)
        visited.add(node)

    for node in graph:
        visit(node)


def validate_knowledge_links(
    records: Sequence[KnowledgeRecord],
    *,
    subjects: Sequence[KnowledgeRecord] | None = None,
) -> None:
    """Resolve every typed knowledge link without textual or filename inference.

    By default every record is validated. With ``subjects`` only those records' own
    links are validated, still resolved against ``records``; a subject that is absent
    from ``records`` cannot be resolved as a link target.
    """

    by_id, by_version_id = index_knowledge_links(records)
    validate_indexed_knowledge_links(
        by_id, by_version_id, records if subjects is None else subjects
    )


def index_knowledge_links(
    records: Iterable[KnowledgeRecord],
) -> tuple[dict[str, KnowledgeRecord], dict[str, KnowledgeRecord]]:
    """Index one immutable view of the current record and version identities."""
    by_id: dict[str, KnowledgeRecord] = {}
    by_version_id: dict[str, KnowledgeRecord] = {}
    for record in records:
        if record.record_id in by_id:
            raise KnowledgeContractError("knowledge link validation requires one current revision")
        if record.version_id in by_version_id:
            raise KnowledgeContractError(
                "knowledge link validation requires unique version identities"
            )
        by_id[record.record_id] = record
        by_version_id[record.version_id] = record
    return by_id, by_version_id


def validate_indexed_knowledge_links(
    by_id: Mapping[str, KnowledgeRecord],
    by_version_id: Mapping[str, KnowledgeRecord],
    subjects: Iterable[KnowledgeRecord],
) -> None:
    """Apply the link contract to subjects using an already indexed view."""
    semantic_subjects = frozenset(
        {
            KnowledgeRecordKind.CONCEPT,
            KnowledgeRecordKind.ASSERTION,
            KnowledgeRecordKind.ASSET,
        }
    )
    edge_endpoints = frozenset(
        {
            KnowledgeRecordKind.CONCEPT,
            KnowledgeRecordKind.ASSET,
        }
    )
    for record in subjects:
        payload = record.payload
        if isinstance(payload, AssetRegionPayload):
            _resolve_knowledge_link(
                by_id,
                payload.asset_id,
                owner=record,
                allowed_kinds=frozenset({KnowledgeRecordKind.ASSET}),
                label="region asset",
            )
            for link in payload.assertion_ids:
                _resolve_knowledge_link(
                    by_id,
                    link,
                    owner=record,
                    allowed_kinds=frozenset({KnowledgeRecordKind.ASSERTION}),
                    label="region assertion",
                )
            for link in payload.concept_ids:
                _resolve_knowledge_link(
                    by_id,
                    link,
                    owner=record,
                    allowed_kinds=frozenset({KnowledgeRecordKind.CONCEPT}),
                    label="region concept",
                )
        elif isinstance(payload, ConflictPayload):
            validate_curation_record(record)
            for member_id in payload.member_record_ids:
                member = by_id.get(member_id)
                if member is None or isinstance(
                    member.payload, (AssetRegionPayload, ConflictPayload)
                ):
                    raise KnowledgeContractError(
                        "conflict member is missing or has an invalid kind"
                    )
                if member.domain != record.domain:
                    raise KnowledgeContractError("conflict member crosses knowledge domains")
        elif isinstance(payload, SourceDocumentPayload):
            _resolve_knowledge_link(
                by_id,
                payload.publisher_id,
                owner=record,
                allowed_kinds=frozenset({KnowledgeRecordKind.PUBLISHER}),
                label="source document publisher",
                allow_shared_domain=True,
            )
            _resolve_knowledge_link(
                by_id,
                payload.asset_id,
                owner=record,
                allowed_kinds=frozenset({KnowledgeRecordKind.ASSET}),
                label="source document asset",
                allow_shared_domain=True,
            )
        elif isinstance(payload, ProvenanceActivityPayload):
            for version_id in payload.input_version_ids:
                input_record = by_version_id.get(version_id)
                if input_record is None:
                    raise KnowledgeContractError("provenance input version link is dangling")
                if input_record.record_id == record.record_id:
                    raise KnowledgeContractError("provenance activity may not consume itself")
                if not _knowledge_domains_compatible(
                    record.domain,
                    input_record.domain,
                    allow_shared=True,
                ):
                    raise KnowledgeContractError("provenance input link crosses knowledge domains")
        elif isinstance(payload, ApplicabilityPayload):
            _resolve_knowledge_link(
                by_id,
                payload.subject_id,
                owner=record,
                allowed_kinds=semantic_subjects,
                label="applicability subject",
            )
        elif isinstance(payload, TransferPolicyPayload):
            _resolve_knowledge_link(
                by_id,
                payload.subject_id,
                owner=record,
                allowed_kinds=frozenset({KnowledgeRecordKind.ASSET}),
                label="transfer policy subject",
            )
        elif isinstance(payload, EdgePayload):
            _resolve_knowledge_link(
                by_id,
                payload.edge.source_id,
                owner=record,
                allowed_kinds=edge_endpoints,
                label="edge source",
            )
            _resolve_knowledge_link(
                by_id,
                payload.edge.target_id,
                owner=record,
                allowed_kinds=edge_endpoints,
                label="edge target",
            )
        elif isinstance(payload, AssertionPayload):
            assertion = payload.assertion
            _resolve_knowledge_link(
                by_id,
                assertion.subject_id,
                owner=record,
                allowed_kinds=frozenset({KnowledgeRecordKind.CONCEPT, KnowledgeRecordKind.ASSET}),
                label="assertion subject",
            )
            source = _resolve_knowledge_link(
                by_id,
                assertion.source_document_id,
                owner=record,
                allowed_kinds=frozenset({KnowledgeRecordKind.SOURCE_DOCUMENT}),
                label="assertion source document",
                allow_shared_domain=True,
            )
            publisher = _resolve_knowledge_link(
                by_id,
                assertion.publisher_id,
                owner=record,
                allowed_kinds=frozenset({KnowledgeRecordKind.PUBLISHER}),
                label="assertion publisher",
                allow_shared_domain=True,
            )
            _resolve_knowledge_link(
                by_id,
                assertion.extraction_activity_id,
                owner=record,
                allowed_kinds=frozenset({KnowledgeRecordKind.PROVENANCE_ACTIVITY}),
                label="assertion provenance activity",
                allow_shared_domain=True,
            )
            if not isinstance(source.payload, SourceDocumentPayload):
                raise KnowledgeContractError("assertion source document kind is incompatible")
            if not isinstance(publisher.payload, PublisherPayload):
                raise KnowledgeContractError("assertion publisher kind is incompatible")
            if source.payload.publisher_id != assertion.publisher_id:
                raise KnowledgeContractError("assertion and source publisher identities conflict")
            if publisher.payload.authority_tier != assertion.authority_tier:
                raise KnowledgeContractError("assertion and publisher authority tiers conflict")
        elif isinstance(payload, AssetPayload):
            applicability = by_id.get(payload.applicability_id)
            transfer = by_id.get(payload.transfer_policy_id)
            rights = by_id.get(payload.asset.rights_policy_id)
            if applicability is None or transfer is None or rights is None:
                raise KnowledgeContractError("asset policy link is dangling")
            if not isinstance(applicability.payload, ApplicabilityPayload):
                raise KnowledgeContractError("asset applicability link has an incompatible kind")
            if not isinstance(transfer.payload, TransferPolicyPayload):
                raise KnowledgeContractError("asset transfer link has an incompatible kind")
            if not isinstance(rights.payload, RightsPolicyPayload):
                raise KnowledgeContractError("asset rights link has an incompatible kind")
            if applicability.domain is not record.domain or transfer.domain is not record.domain:
                raise KnowledgeContractError("asset policy link crosses knowledge domains")
            if applicability.payload.subject_id != payload.asset.asset_id:
                raise KnowledgeContractError("asset applicability link targets another subject")
            if transfer.payload.subject_id != payload.asset.asset_id:
                raise KnowledgeContractError("asset transfer link targets another subject")
            if rights.domain not in {record.domain, KnowledgeDomain.OTHER}:
                raise KnowledgeContractError("asset rights link crosses knowledge domains")
            if len(payload.asset.assertion_ids) != len(set(payload.asset.assertion_ids)):
                raise KnowledgeContractError("asset assertion identities must be unique")
            for assertion_id in payload.asset.assertion_ids:
                _resolve_knowledge_link(
                    by_id,
                    assertion_id,
                    owner=record,
                    allowed_kinds=frozenset({KnowledgeRecordKind.ASSERTION}),
                    label="asset assertion",
                )


def _resolve_knowledge_link(
    by_id: Mapping[str, KnowledgeRecord],
    linked_id: str,
    *,
    owner: KnowledgeRecord,
    allowed_kinds: frozenset[KnowledgeRecordKind],
    label: str,
    allow_shared_domain: bool = False,
) -> KnowledgeRecord:
    linked = by_id.get(linked_id)
    if linked is None:
        raise KnowledgeContractError(f"{label} link is dangling")
    if linked.kind not in allowed_kinds:
        raise KnowledgeContractError(f"{label} kind is incompatible")
    if not _knowledge_domains_compatible(
        owner.domain,
        linked.domain,
        allow_shared=allow_shared_domain,
    ):
        raise KnowledgeContractError(f"{label} link crosses knowledge domains")
    return linked


def _knowledge_domains_compatible(
    owner: KnowledgeDomain,
    linked: KnowledgeDomain,
    *,
    allow_shared: bool,
) -> bool:
    if owner is linked:
        return True
    return allow_shared and (owner is KnowledgeDomain.OTHER or linked is KnowledgeDomain.OTHER)


def _normalized_hierarchy_arc(edge: ReferenceEdge) -> tuple[str, str]:
    if edge.relationship is EdgeType.BROADER_THAN:
        return edge.target_id, edge.source_id
    return edge.source_id, edge.target_id


def _is_aware(value: datetime) -> bool:
    return value.tzinfo is not None and value.utcoffset() is not None


def _canonicalize_json_value(value: object) -> object:
    if isinstance(value, BaseModel):
        return _canonicalize_json_value(value.model_dump(mode="python"))
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {str(key): _canonicalize_json_value(item) for key, item in value.items()}
    if isinstance(value, (set, frozenset)):
        items = [_canonicalize_json_value(item) for item in value]
        return sorted(
            items,
            key=lambda item: json.dumps(
                item,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ),
        )
    if isinstance(value, (list, tuple)):
        return [_canonicalize_json_value(item) for item in value]
    return value


__all__ = [
    "ApplicabilityPayload",
    "AssertionPayload",
    "AssetPayload",
    "AuditAction",
    "ConceptPayload",
    "EdgePayload",
    "FacetState",
    "FacetValue",
    "KnowledgeAuditEvent",
    "KnowledgeContractError",
    "KnowledgeDomain",
    "KnowledgeLifecycleState",
    "KnowledgePayload",
    "KnowledgeRecord",
    "KnowledgeRecordKind",
    "ProvenanceActivityPayload",
    "PublisherPayload",
    "ReviewDecision",
    "ReviewState",
    "RightsPolicyPayload",
    "SourceDocumentPayload",
    "TransferPolicyPayload",
    "canonical_json_bytes",
    "knowledge_payload_sha256",
    "payload_identity",
    "validate_hierarchy_acyclic",
    "validate_knowledge_links",
    "validate_revision_chains",
    "validate_revision_transition",
]
