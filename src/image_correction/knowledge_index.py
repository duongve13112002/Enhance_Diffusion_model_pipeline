"""Authoritative projection from one knowledge snapshot into hybrid retrieval."""

from __future__ import annotations

import hashlib
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from image_correction.embedding_families import EmbeddingRunIdentity
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssertionPayload,
    AssetPayload,
    AssetRegionPayload,
    ConceptPayload,
    ConflictPayload,
    EdgePayload,
    FacetState,
    FacetValue,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    ProvenanceActivityPayload,
    PublisherPayload,
    ReviewState,
    RightsPolicyPayload,
    SourceDocumentPayload,
    TransferPolicyPayload,
    canonical_json_bytes,
    knowledge_payload_sha256,
    validate_hierarchy_acyclic,
    validate_knowledge_links,
)
from image_correction.knowledge_store import KnowledgeSnapshot, KnowledgeStore
from image_correction.knowledge_text_projection import (
    AssertionTextFacts,
    TextProjection,
    TextProjectionError,
    semantic_text_v2,
    semantic_text_v3,
)
from image_correction.model_text_contract import StoreTransferSetupError
from image_correction.reference_representatives import ImageProjection, RepresentativePicture
from image_correction.reference_retrieval import (
    HybridReferenceRetriever,
    HybridRetrievalError,
    HybridRetrievalSettings,
    RetrievalRecord,
    RetrievalSnapshot,
    build_retrieval_snapshot,
    rights_class_uses_sha256,
)
from image_correction.references import (
    ApplicabilityGate,
    AssertionStatus,
    BindingStrength,
    EdgeType,
    GateName,
    GateState,
    LifecycleState,
    ReferenceAssertion,
    ReferenceBindingCandidate,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    StoreReaderPolicy,
    StoreTransferProof,
    StoreTransferSource,
)
from image_correction.requirement_ledger import LedgerRequirement
from image_correction.rights_classes import RightsClassUse, RightsClassUses, class_permits

if TYPE_CHECKING:
    from image_correction.model_text_reader import ModelTextReader


class KnowledgeIndexError(RuntimeError):
    """The authoritative store snapshot cannot produce a safe retrieval index."""


class IndexEmbeddingRequest(BaseModel):
    """Exact embedding identity and ordered documents supplied to an injected runtime."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    model: str = Field(min_length=1, max_length=256)
    revision: str = Field(min_length=1, max_length=256)
    dimensions: StrictInt = Field(ge=1)
    input_kind: Literal["document"]
    texts: tuple[str, ...] = Field(min_length=1)


class IndexEmbeddingCallback(Protocol):
    """Caller-owned embedding runtime; tests may inject an explicit deterministic callback."""

    def __call__(self, request: IndexEmbeddingRequest) -> tuple[tuple[float, ...], ...]: ...


class RequirementApplicabilityContext(BaseModel):
    """Structured facts used to evaluate one requirement without text inference."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    domain: KnowledgeDomain
    target_entity_id: str = Field(min_length=1, max_length=256)
    facets: tuple[tuple[str, str], ...] = ()
    negated_facts: frozenset[str] = frozenset()
    required_rights_actions: frozenset[RightsAction] = frozenset({RightsAction.INDEX_TEXT})
    requested_transfers: frozenset[str] = frozenset()
    evaluated_at: datetime

    @field_validator("facets")
    @classmethod
    def validate_facets(cls, value: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
        names = [name for name, _ in value]
        if len(names) != len(set(names)):
            raise ValueError("requirement applicability facet names must be unique")
        if any(
            not name or len(name) > 128 or not item or len(item) > 1_024 for name, item in value
        ):
            raise ValueError("requirement applicability facets must be bounded and non-empty")
        return value

    @field_validator("negated_facts", "requested_transfers")
    @classmethod
    def validate_fact_names(cls, value: frozenset[str]) -> frozenset[str]:
        if any(not item or len(item) > 2_048 for item in value):
            raise ValueError("requirement facts must be bounded and non-empty")
        return value

    @field_validator("evaluated_at")
    @classmethod
    def validate_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("requirement evaluation time must include a timezone")
        return value


class RequirementContextResolver(Protocol):
    """Resolve trusted structured applicability for an exact ledger requirement."""

    def __call__(self, requirement: LedgerRequirement) -> RequirementApplicabilityContext: ...


@dataclass(frozen=True, slots=True)
class KnowledgeCandidateEvidence:
    """Immutable deterministic facts retained beside one retrieval document."""

    domain: KnowledgeDomain
    asset_id: str
    subject_ids: frozenset[str]
    facets: tuple[tuple[str, FacetValue], ...]
    assertion_facts: frozenset[str]


@dataclass(frozen=True, slots=True)
class ActivatedKnowledgeIndex:
    """Fully staged snapshot and its already activated retriever."""

    snapshot: RetrievalSnapshot
    retriever: HybridReferenceRetriever
    evidence: Mapping[str, KnowledgeCandidateEvidence]
    # Legacy indexes remain usable by curator retrieval, never by digest-v2 auto bundles.
    embedding_identity: EmbeddingRunIdentity | None = None
    # Assets left out because their rights class does not permit ``text_index``.
    skipped_rights_class: int = 0
    transfer_reader_policy: StoreReaderPolicy | None = None
    image_projection: ImageProjection | None = None


@dataclass(frozen=True, slots=True)
class _ProjectedDocument:
    record_id: str
    searchable_text: str
    evidence_document: str
    candidate: ReferenceBindingCandidate
    rights_policy: RightsPolicy
    evidence: KnowledgeCandidateEvidence
    # Whether the asset's rights class permits ``image_index`` (the image retrieval channel).
    image_permitted: bool = False


@dataclass(frozen=True, slots=True)
class PreparedKnowledgeIndex:
    """Validated store projection awaiting provider-owned document embeddings."""

    embedding_request: IndexEmbeddingRequest
    documents: tuple[_ProjectedDocument, ...]
    # The form ``documents`` were projected under; finalizing under another is refused.
    text_projection: TextProjection
    # The rights-class use map the projection was filtered under (same refusal rule).
    rights_class_uses_sha256: str
    # Assets left out because their rights class does not permit ``text_index``.
    skipped_rights_class: int
    transfer_reader_policy: StoreReaderPolicy | None = None
    pictures: tuple[RepresentativePicture, ...] = ()


_ROLE_STRENGTH: Mapping[ReferenceRole, BindingStrength] = MappingProxyType(
    {
        ReferenceRole.BINDING_STANDARD: BindingStrength.MUST_MATCH,
        ReferenceRole.IDENTITY_REFERENCE: BindingStrength.MUST_MATCH,
        ReferenceRole.COMPONENT_EVIDENCE: BindingStrength.MUST_MATCH,
        ReferenceRole.CONTEXT_REFERENCE: BindingStrength.CONTEXT_ONLY,
        ReferenceRole.ILLUSTRATION: BindingStrength.SHOULD_GUIDE,
        ReferenceRole.NEGATIVE_EXAMPLE: BindingStrength.MUST_NOT_MATCH,
        ReferenceRole.VERIFICATION_ONLY: BindingStrength.VERIFY_ONLY,
        ReferenceRole.PLACEMENT_GUIDE: BindingStrength.SHOULD_GUIDE,
    }
)

_FACETS_BY_GATE: Mapping[GateName, tuple[str, ...]] = MappingProxyType(
    {
        GateName.JURISDICTION_MATCH: ("jurisdiction", "locale"),
        GateName.ORGANIZATION_MATCH: ("organization", "branch_or_unit"),
        GateName.ROLE_RANK_MATCH: ("role", "role_or_duty", "rank"),
        GateName.VERSION_TIME_MATCH: ("version", "valid_time", "depiction_time"),
        GateName.SEASON_CONTEXT_MATCH: ("season", "season_or_climate"),
    }
)

_POSITIVE_EDGE_TYPES = frozenset(
    item for item in EdgeType if item is not EdgeType.INCOMPATIBLE_WITH
)


class KnowledgeRequirementEvaluator:
    """Derive every mandatory gate from frozen evidence and trusted structured context."""

    def __init__(
        self,
        evidence: Mapping[str, KnowledgeCandidateEvidence],
        resolver: RequirementContextResolver,
    ) -> None:
        self._evidence = MappingProxyType(dict(evidence))
        self._resolver = resolver

    def __call__(
        self,
        requirement: LedgerRequirement,
        record: RetrievalRecord,
    ) -> ReferenceBindingCandidate:
        evidence = self._evidence.get(record.record_id)
        if evidence is None:
            raise KnowledgeIndexError("retrieval record has no frozen knowledge evidence")
        context = self._resolver(requirement)
        gates, matched, conflicting, unknown = _evaluate_gates(evidence, record, context)
        payload = record.candidate.model_dump(mode="python")
        if (
            context.target_entity_id != evidence.asset_id
            and context.target_entity_id in evidence.subject_ids
        ):
            payload.update(concept_assertion_fields(record, context.target_entity_id))
        payload.update(
            requirement_id=requirement.id,
            target_entity_id=context.target_entity_id,
            applicability_gates=gates,
            required_rights_actions=context.required_rights_actions,
            requested_transfers=context.requested_transfers,
            matched_facts=matched,
            conflicting_facts=conflicting,
            unknown_facts=unknown,
        )
        return ReferenceBindingCandidate.model_validate(payload)


def build_and_activate_knowledge_index(
    store: KnowledgeStore,
    settings: HybridRetrievalSettings,
    embed: IndexEmbeddingCallback,
    *,
    max_records: int,
    evaluated_at: datetime,
    requirement_context_resolver: RequirementContextResolver | None,
    transfer_reader: ModelTextReader | None = None,
    transfer_allow_cloud: bool | None = None,
) -> ActivatedKnowledgeIndex:
    """Read once, stage a complete index, then activate the existing retriever atomically."""

    prepared = prepare_knowledge_index_build(
        store,
        settings,
        max_records=max_records,
        evaluated_at=evaluated_at,
    )
    if transfer_reader is None or transfer_allow_cloud is None:
        raise StoreTransferSetupError("store_transfer_reader_missing: configure before indexing")
    deadline = (
        time.monotonic()
        + transfer_reader.settings.timeout_seconds * transfer_reader.settings.max_calls
    )
    prepared = stamp_prepared_knowledge_index(
        prepared,
        transfer_reader,
        allow_cloud=transfer_allow_cloud,
        owner_run_id="knowledge-index-build",
        remaining_seconds=lambda: deadline - time.monotonic(),
        cancelled=lambda: False,
    )
    try:
        vectors = embed(prepared.embedding_request)
    except Exception as error:
        if isinstance(error, KnowledgeIndexError):
            raise
        raise KnowledgeIndexError("knowledge index embedding failed") from None
    return finalize_knowledge_index_build(
        prepared,
        settings,
        vectors,
        requirement_context_resolver=requirement_context_resolver,
    )


def prepare_knowledge_index_build(
    store: KnowledgeStore,
    settings: HybridRetrievalSettings,
    *,
    max_records: int | None = None,
    evaluated_at: datetime,
    include_pictures: bool = False,
) -> PreparedKnowledgeIndex:
    """Materialize and validate one store snapshot before asynchronous embedding."""

    if max_records is not None and (type(max_records) is not int or max_records <= 0):
        raise KnowledgeIndexError("knowledge index max_records must be a positive integer")
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        raise KnowledgeIndexError("knowledge index evaluation time must include a timezone")
    pictures: list[RepresentativePicture] | None = [] if include_pictures else None
    with store.read_snapshot() as snapshot:
        current = snapshot.list_current(max_records, require_complete=True)
        projected, skipped_rights_class = _project_snapshot_counted(
            snapshot,
            current,
            evaluated_at=evaluated_at,
            projection=settings.text_projection,
            rights_class_uses=settings.rights_class_uses,
            pictures=pictures,
        )
    if not projected:
        raise KnowledgeIndexError("knowledge snapshot has no indexable authoritative assets")
    if max_records is not None and len(projected) > max_records:
        raise KnowledgeIndexError("knowledge projection exceeds its configured document bound")

    request = IndexEmbeddingRequest(
        model=settings.embedding_model,
        revision=settings.embedding_revision,
        dimensions=settings.dimensions,
        input_kind="document",
        texts=tuple(item.searchable_text for item in projected),
    )
    return PreparedKnowledgeIndex(
        embedding_request=request,
        documents=projected,
        text_projection=settings.text_projection,
        rights_class_uses_sha256=rights_class_uses_sha256(settings.rights_class_uses),
        skipped_rights_class=skipped_rights_class,
        pictures=tuple(pictures or ()),
    )


def finalize_knowledge_index_build(
    prepared: PreparedKnowledgeIndex,
    settings: HybridRetrievalSettings,
    vectors: tuple[tuple[float, ...], ...],
    *,
    requirement_context_resolver: RequirementContextResolver | None,
    image_vectors: Mapping[str, tuple[float, ...]] | None = None,
    image_channel_sha256: str | None = None,
    image_projection: ImageProjection | None = None,
) -> ActivatedKnowledgeIndex:
    """Validate ordered vectors and stage the complete immutable retrieval snapshot.

    ``image_vectors`` maps a record id to the embedding of that record's reference pixels
    (the image retrieval channel, decision 558); only records whose rights class permits
    ``image_index`` may appear in it, and ``image_channel_sha256`` then binds them.
    """

    projected = prepared.documents
    if projected and prepared.transfer_reader_policy is None:
        raise StoreTransferSetupError("store_transfer_reader_missing: explicit re-stamp required")
    image_vectors = image_vectors or {}
    permitted = {item.record_id for item in projected if item.image_permitted}
    if not set(image_vectors) <= permitted:
        raise KnowledgeIndexError("image vectors name a record that may not be image-indexed")
    if bool(image_vectors) != (image_channel_sha256 is not None):
        raise KnowledgeIndexError("image vectors and their channel digest must come together")
    if prepared.text_projection != settings.text_projection:
        raise KnowledgeIndexError("prepared knowledge index text projection does not match")
    if prepared.rights_class_uses_sha256 != rights_class_uses_sha256(settings.rights_class_uses):
        raise KnowledgeIndexError("prepared knowledge index rights-class uses do not match")
    if len(vectors) != len(projected):
        raise KnowledgeIndexError("embedding callback returned the wrong vector count")

    records: list[RetrievalRecord] = []
    for document, vector in zip(projected, vectors, strict=True):
        if len(vector) != settings.dimensions:
            raise KnowledgeIndexError("embedding callback returned the wrong vector dimension")
        if any(not math.isfinite(value) for value in vector):
            raise KnowledgeIndexError("embedding callback returned a non-finite vector")
        try:
            records.append(
                RetrievalRecord(
                    record_id=document.record_id,
                    searchable_text=document.searchable_text,
                    evidence_document=document.evidence_document,
                    vector=vector,
                    candidate=document.candidate,
                    rights_policy=document.rights_policy,
                    image_vector=image_vectors.get(document.record_id),
                )
            )
        except ValueError:
            raise KnowledgeIndexError("projected retrieval record is invalid") from None
    try:
        retrieval_snapshot = build_retrieval_snapshot(
            settings,
            tuple(records),
            image_channel_sha256=image_channel_sha256,
            image_projection_sha256=None if image_projection is None else image_projection.sha256(),
        )
    except HybridRetrievalError as error:
        raise KnowledgeIndexError("knowledge retrieval snapshot staging failed") from error

    evidence = MappingProxyType({item.record_id: item.evidence for item in projected})
    evaluator = (
        None
        if requirement_context_resolver is None
        else KnowledgeRequirementEvaluator(evidence, requirement_context_resolver)
    )
    retriever = HybridReferenceRetriever(settings, evaluator)
    retriever.activate(retrieval_snapshot)
    return ActivatedKnowledgeIndex(
        snapshot=retrieval_snapshot,
        retriever=retriever,
        evidence=evidence,
        skipped_rights_class=prepared.skipped_rights_class,
        transfer_reader_policy=prepared.transfer_reader_policy,
        image_projection=image_projection,
    )


def stamp_prepared_knowledge_index(
    prepared: PreparedKnowledgeIndex,
    reader: ModelTextReader,
    *,
    allow_cloud: bool,
    owner_run_id: str,
    remaining_seconds: Callable[[], float],
    cancelled: Callable[[], bool],
) -> PreparedKnowledgeIndex:
    """Stage evidence outside the original payload; publish only a complete result."""
    phrases: dict[StoreTransferSource, str] = {}
    identities: dict[str, tuple[str, str]] = {}
    for document in prepared.documents:
        raw = loads_bounded(document.evidence_document, max_depth=MAX_STORED_JSON_DEPTH)
        payload = TransferPolicyPayload.model_validate(raw["transfer"])
        payload_hash = knowledge_payload_sha256(payload)
        identities[document.record_id] = (payload.transfer_policy_id, payload_hash)
        for role, values in (
            ("allowed", payload.transfer_policy.allowed_properties),
            ("prohibited", payload.transfer_policy.prohibited_properties),
        ):
            for text in values:
                source = StoreTransferSource(
                    record_id=payload.transfer_policy_id,
                    payload_sha256=payload_hash,
                    transfer_role=cast(Literal["allowed", "prohibited"], role),
                    phrase_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                )
                phrases[source] = text
    batches = reader.stamp_store(
        tuple(phrases.items()),
        allow_cloud=allow_cloud,
        owner_run_id=owner_run_id,
        remaining_seconds=remaining_seconds,
        cancelled=cancelled,
    )
    documents = []
    for document in prepared.documents:
        record_id, payload_hash = identities[document.record_id]
        proof = StoreTransferProof(
            record_id=record_id, payload_sha256=payload_hash, batches=batches
        )
        candidate = ReferenceBindingCandidate.model_validate(
            {**document.candidate.model_dump(mode="python"), "store_transfer_proof": proof}
        )
        documents.append(replace(document, candidate=candidate))
    return replace(
        prepared,
        documents=tuple(documents),
        transfer_reader_policy=reader.store_policy(allow_cloud=allow_cloud),
    )


def _project_snapshot(
    snapshot: KnowledgeSnapshot,
    current: tuple[KnowledgeRecord, ...],
    *,
    evaluated_at: datetime,
    projection: TextProjection,
    rights_class_uses: RightsClassUses,
) -> tuple[_ProjectedDocument, ...]:
    return _project_snapshot_counted(
        snapshot,
        current,
        evaluated_at=evaluated_at,
        projection=projection,
        rights_class_uses=rights_class_uses,
    )[0]


def _project_snapshot_counted(
    snapshot: KnowledgeSnapshot,
    current: tuple[KnowledgeRecord, ...],
    *,
    evaluated_at: datetime,
    projection: TextProjection,
    rights_class_uses: RightsClassUses,
    pictures: list[RepresentativePicture] | None = None,
) -> tuple[tuple[_ProjectedDocument, ...], int]:
    """Project every indexable asset; also count assets whose class denies ``text_index``."""

    active = tuple(
        record
        for record in current
        if _is_active_approved(record)
        and not isinstance(record.payload, (AssetRegionPayload, ConflictPayload))
    )
    by_id = {record.record_id: record for record in active}
    if len(by_id) != len(active):
        raise KnowledgeIndexError("active knowledge snapshot repeats a stable identity")
    try:
        validate_hierarchy_acyclic(active)
        validate_knowledge_links(active)
    except ValueError as error:
        raise KnowledgeIndexError("active knowledge graph is invalid") from error
    _validate_edges(active, by_id)

    documents: list[_ProjectedDocument] = []
    skipped_rights_class = 0
    for record in sorted(active, key=lambda item: item.record_id):
        if not isinstance(record.payload, AssetPayload):
            continue
        asset = record.payload.asset
        if asset.lifecycle_state is not LifecycleState.ACTIVE:
            continue
        rights_record = _required_record(by_id, asset.rights_policy_id, RightsPolicyPayload, record)
        rights_payload = cast(RightsPolicyPayload, rights_record.payload)
        rights = rights_payload.rights_policy
        if not _may_index_text(rights, evaluated_at):
            continue
        if not class_permits(rights, RightsClassUse.TEXT_INDEX, rights_class_uses):
            skipped_rights_class += 1
            continue
        # Past the text gate only: the concept catalogue and the freeze resolve a representative
        # through its text records, so a picture without them could never be used.
        if (
            pictures is not None
            and _may_index(rights, evaluated_at, RightsAction.INDEX_IMAGE)
            and class_permits(rights, RightsClassUse.IMAGE_INDEX, rights_class_uses)
        ):
            depicted: set[str] = set()
            for assertion_id in asset.assertion_ids:
                linked = _required_record(by_id, assertion_id, AssertionPayload, record)
                assertion = cast(AssertionPayload, linked.payload).assertion
                if assertion.predicate != EdgeType.DEPICTS.value:
                    continue
                _join_assertion(
                    snapshot,
                    by_id,
                    record,
                    linked,
                    evaluated_at=evaluated_at,
                    rights_class_uses=rights_class_uses,
                )
                subject = by_id[assertion.subject_id]
                if isinstance(subject.payload, ConceptPayload):
                    depicted.add(assertion.subject_id)
            pictures.append(
                RepresentativePicture(
                    record_id=record.record_id,
                    picture_sha256=asset.sha256,
                    concept_ids=tuple(sorted(depicted)),
                )
            )
        applicability_record = _required_record(
            by_id, record.payload.applicability_id, ApplicabilityPayload, record
        )
        transfer_record = _required_record(
            by_id, record.payload.transfer_policy_id, TransferPolicyPayload, record
        )
        if not asset.assertion_ids:
            raise KnowledgeIndexError("indexable asset has no authoritative assertion")
        assertions = tuple(
            _required_record(by_id, assertion_id, AssertionPayload, record)
            for assertion_id in sorted(asset.assertion_ids)
        )
        joined = tuple(
            _join_assertion(
                snapshot,
                by_id,
                record,
                assertion_record,
                evaluated_at=evaluated_at,
                rights_class_uses=rights_class_uses,
            )
            for assertion_record in assertions
        )
        _validate_assertion_conflicts(assertions)
        assertion_payloads = tuple(cast(AssertionPayload, item.payload) for item in assertions)
        applicability_payload = cast(ApplicabilityPayload, applicability_record.payload)
        assertion_facts = frozenset(_assertion_fact(item.assertion) for item in assertion_payloads)
        subject_ids = frozenset(item.assertion.subject_id for item in assertion_payloads)
        facets = tuple(sorted(applicability_payload.facets.items()))
        evidence_document = _evidence_document(
            record,
            applicability_record,
            transfer_record,
            rights_record,
            joined,
        )
        if projection in {"semantic_text_v2", "semantic_text_v3"}:
            searchable_text = _semantic_text(
                applicability_payload,
                assertion_payloads,
                by_id,
                with_description=projection == "semantic_text_v3",
            )
        else:
            searchable_text = evidence_document
        evidence = KnowledgeCandidateEvidence(
            domain=record.domain,
            asset_id=asset.asset_id,
            subject_ids=subject_ids | {asset.asset_id},
            facets=facets,
            assertion_facts=assertion_facts,
        )
        first_assertion = assertion_payloads[0].assertion
        for role in sorted(asset.roles, key=lambda item: item.value):
            record_id = f"{asset.asset_id}:{role.value}"
            candidate = ReferenceBindingCandidate(
                binding_id=_binding_id(record_id, asset.version_id),
                requirement_id="unbound-requirement",
                target_entity_id=asset.asset_id,
                reference_asset_id=asset.asset_id,
                reference_version_id=asset.version_id,
                reference_sha256=asset.sha256,
                rights_policy_id=rights.policy_id,
                reference_role=role,
                binding_strength=_ROLE_STRENGTH[role],
                source_assertion_id=first_assertion.assertion_id,
                selector=first_assertion.selector,
                applicability_gates=tuple(
                    ApplicabilityGate(
                        name=name,
                        state=GateState.UNKNOWN,
                        reason_code="requirement_context_not_evaluated",
                    )
                    for name in GateName
                ),
                required_rights_actions=frozenset({RightsAction.INDEX_TEXT}),
                requested_transfers=frozenset(),
                transfer_policy=cast(
                    TransferPolicyPayload, transfer_record.payload
                ).transfer_policy,
                unknown_facts=("requirement_specific_applicability",),
            )
            documents.append(
                _ProjectedDocument(
                    record_id=record_id,
                    searchable_text=searchable_text,
                    evidence_document=evidence_document,
                    candidate=candidate,
                    rights_policy=rights,
                    evidence=evidence,
                    image_permitted=class_permits(
                        rights, RightsClassUse.IMAGE_INDEX, rights_class_uses
                    ),
                )
            )
    return tuple(documents), skipped_rights_class


def _join_assertion(
    snapshot: KnowledgeSnapshot,
    by_id: Mapping[str, KnowledgeRecord],
    asset_record: KnowledgeRecord,
    assertion_record: KnowledgeRecord,
    *,
    evaluated_at: datetime,
    rights_class_uses: RightsClassUses,
) -> Mapping[str, object]:
    assertion = cast(AssertionPayload, assertion_record.payload).assertion
    if assertion_record.domain is not asset_record.domain:
        raise KnowledgeIndexError("assertion link crosses knowledge domains")
    if assertion.withdrawn or assertion.status is AssertionStatus.UNVERIFIED:
        raise KnowledgeIndexError("index assertion is withdrawn or unverified")
    subject = _required_any_record(by_id, assertion.subject_id, asset_record)
    if subject.domain is not asset_record.domain:
        raise KnowledgeIndexError("assertion subject crosses knowledge domains")
    if not isinstance(subject.payload, (ConceptPayload, AssetPayload)):
        raise KnowledgeIndexError("assertion subject has an incompatible kind")
    if isinstance(subject.payload, ConceptPayload):
        if subject.payload.concept.lifecycle_state is not LifecycleState.ACTIVE:
            raise KnowledgeIndexError("assertion concept is stale")
        # The description is indexed only by ``semantic_text_v3``. Leaving it out of the
        # evidence document keeps ``canonical_json_v1`` (whose text is this document) and the
        # stored evidence byte-identical for every record, with or without a description.
        subject_payload: object = subject.payload.concept.model_dump(
            mode="python", exclude={"description"}
        )
    else:
        if subject.payload.asset.lifecycle_state is not LifecycleState.ACTIVE:
            raise KnowledgeIndexError("assertion asset subject is stale")
        subject_payload = subject.payload.asset.model_dump(mode="python")

    source_record = _required_record(
        by_id, assertion.source_document_id, SourceDocumentPayload, asset_record
    )
    source = cast(SourceDocumentPayload, source_record.payload)
    if source_record.domain not in {asset_record.domain, KnowledgeDomain.OTHER}:
        raise KnowledgeIndexError("source document crosses knowledge domains")
    if source.publisher_id != assertion.publisher_id:
        raise KnowledgeIndexError("assertion and source publisher conflict")
    publisher_record = _required_record(by_id, source.publisher_id, PublisherPayload, asset_record)
    if publisher_record.domain not in {asset_record.domain, KnowledgeDomain.OTHER}:
        raise KnowledgeIndexError("publisher crosses knowledge domains")
    source_rights = source_evidence_rights(by_id, asset_record, assertion)
    if not text_index_permitted(source_rights, evaluated_at, rights_class_uses):
        raise KnowledgeIndexError("source evidence is not permitted for text indexing")
    activity_record = _required_record(
        by_id, assertion.extraction_activity_id, ProvenanceActivityPayload, asset_record
    )
    if activity_record.domain not in {asset_record.domain, KnowledgeDomain.OTHER}:
        raise KnowledgeIndexError("provenance activity crosses knowledge domains")
    activity = cast(ProvenanceActivityPayload, activity_record.payload)
    for version_id in activity.input_version_ids:
        input_record = snapshot.get_version(version_id)
        if input_record is None:
            raise KnowledgeIndexError("provenance input version is missing")
        current_input = by_id.get(input_record.record_id)
        if current_input is None or current_input.version_id != version_id:
            raise KnowledgeIndexError("provenance input version is stale")
        if input_record.domain not in {asset_record.domain, KnowledgeDomain.OTHER}:
            raise KnowledgeIndexError("provenance input crosses knowledge domains")
    return MappingProxyType(
        {
            "assertion": assertion.model_dump(mode="python"),
            "subject": subject_payload,
            "source": source.model_dump(mode="python"),
            "publisher": publisher_record.payload.model_dump(mode="python"),
            "provenance": activity.model_dump(mode="python"),
        }
    )


def _validate_edges(
    records: tuple[KnowledgeRecord, ...], by_id: Mapping[str, KnowledgeRecord]
) -> None:
    seen: set[tuple[str, EdgeType, str]] = set()
    relations: dict[frozenset[str], set[EdgeType]] = {}
    for record in records:
        if not isinstance(record.payload, EdgePayload):
            continue
        edge = record.payload.edge
        source = _required_any_record(by_id, edge.source_id, record)
        target = _required_any_record(by_id, edge.target_id, record)
        if source.domain is not record.domain or target.domain is not record.domain:
            raise KnowledgeIndexError("edge link crosses knowledge domains")
        key = (edge.source_id, edge.relationship, edge.target_id)
        if key in seen:
            raise KnowledgeIndexError("active graph contains a duplicate edge conflict")
        seen.add(key)
        relations.setdefault(frozenset({edge.source_id, edge.target_id}), set()).add(
            edge.relationship
        )
    for relationship_set in relations.values():
        if (
            EdgeType.INCOMPATIBLE_WITH in relationship_set
            and relationship_set & _POSITIVE_EDGE_TYPES
        ):
            raise KnowledgeIndexError("active graph contains incompatible edge claims")


def _validate_assertion_conflicts(records: tuple[KnowledgeRecord, ...]) -> None:
    claims: dict[bytes, bytes] = {}
    for record in records:
        assertion = cast(AssertionPayload, record.payload).assertion
        key = canonical_json_bytes(
            {
                "subject_id": assertion.subject_id,
                "predicate": assertion.predicate,
                "qualifiers": assertion.qualifiers,
            }
        )
        value = canonical_json_bytes(assertion.object_or_value)
        previous = claims.setdefault(key, value)
        if previous != value:
            raise KnowledgeIndexError("asset assertions contain conflicting authoritative claims")


def _semantic_text(
    applicability: ApplicabilityPayload,
    assertions: tuple[AssertionPayload, ...],
    by_id: Mapping[str, KnowledgeRecord],
    *,
    with_description: bool,
) -> str:
    """Allowlist projection (N076): concept labels, depiction values, gate-vocabulary facets.

    ``with_description`` selects ``semantic_text_v3``, which adds the concept description.
    """

    facts: list[AssertionTextFacts] = []
    for item in assertions:
        assertion = item.assertion
        subject = by_id[assertion.subject_id].payload
        concept = subject.concept if isinstance(subject, ConceptPayload) else None
        facts.append(
            AssertionTextFacts(
                preferred_label=None if concept is None else concept.preferred_label,
                label_values=() if concept is None else tuple(concept.labels.values()),
                predicate=assertion.predicate,
                object_or_value=assertion.object_or_value,
                description=None if concept is None else concept.description,
            )
        )
    # The store accepts any facet name; the projection keeps only the gate vocabulary.
    known = tuple(
        (name, facet.value)
        for name, facet in applicability.facets.items()
        if facet.state is FacetState.KNOWN and facet.value is not None
    )
    try:
        project = semantic_text_v3 if with_description else semantic_text_v2
        return project(tuple(facts), known)
    except TextProjectionError as error:
        raise KnowledgeIndexError(str(error)) from None


def _evidence_document(
    asset: KnowledgeRecord,
    applicability: KnowledgeRecord,
    transfer: KnowledgeRecord,
    rights: KnowledgeRecord,
    joined: tuple[Mapping[str, object], ...],
) -> str:
    payload = {
        "domain": asset.domain.value,
        "asset": cast(AssetPayload, asset.payload).asset.model_dump(mode="python"),
        "applicability": cast(ApplicabilityPayload, applicability.payload).model_dump(
            mode="python"
        ),
        "transfer": cast(TransferPolicyPayload, transfer.payload).model_dump(mode="python"),
        "rights": cast(RightsPolicyPayload, rights.payload).model_dump(mode="python"),
        "evidence": joined,
    }
    return canonical_json_bytes(payload).decode("utf-8")


def _evaluate_gates(
    evidence: KnowledgeCandidateEvidence,
    record: RetrievalRecord,
    context: RequirementApplicabilityContext,
) -> tuple[
    tuple[ApplicabilityGate, ...],
    tuple[str, ...],
    tuple[str, ...],
    tuple[str, ...],
]:
    matched: list[str] = []
    conflicting: list[str] = []
    unknown: list[str] = []
    states: dict[GateName, GateState] = {GateName.APPROVED_SOURCE: GateState.PASS}

    rights_states = [
        record.rights_policy.decision_for(action) for action in context.required_rights_actions
    ]
    if (
        record.rights_policy.expires_at is not None
        and context.evaluated_at >= record.rights_policy.expires_at
    ):
        states[GateName.RIGHTS_OK] = GateState.FAIL
        conflicting.append("rights:expired")
    elif RightsDecision.DENIED in rights_states:
        states[GateName.RIGHTS_OK] = GateState.FAIL
        conflicting.append("rights:denied")
    elif RightsDecision.UNKNOWN in rights_states:
        states[GateName.RIGHTS_OK] = GateState.UNKNOWN
        unknown.append("rights:unknown")
    else:
        states[GateName.RIGHTS_OK] = GateState.PASS
        matched.append("rights:granted")

    if context.domain is not evidence.domain:
        states[GateName.TARGET_IDENTITY_MATCH] = GateState.FAIL
        conflicting.append("domain:mismatch")
    elif context.target_entity_id not in evidence.subject_ids:
        states[GateName.TARGET_IDENTITY_MATCH] = GateState.FAIL
        conflicting.append("target_identity:mismatch")
    else:
        states[GateName.TARGET_IDENTITY_MATCH] = GateState.PASS
        matched.append(f"target_identity:{context.target_entity_id}")

    context_facets = dict(context.facets)
    evidence_facets = dict(evidence.facets)
    for gate_name, names in _FACETS_BY_GATE.items():
        state, gate_matched, gate_conflicting, gate_unknown = _facet_gate(
            names, evidence_facets, context_facets
        )
        states[gate_name] = state
        matched.extend(gate_matched)
        conflicting.extend(gate_conflicting)
        unknown.extend(gate_unknown)

    negated_conflicts = sorted(evidence.assertion_facts & context.negated_facts)
    if negated_conflicts:
        states[GateName.NO_NEGATED_CONSTRAINT_CONFLICT] = GateState.FAIL
        conflicting.extend(f"negated:{item}" for item in negated_conflicts)
    else:
        states[GateName.NO_NEGATED_CONSTRAINT_CONFLICT] = GateState.PASS

    gates = tuple(
        ApplicabilityGate(
            name=name,
            state=states[name],
            reason_code=f"knowledge_{states[name].value}",
        )
        for name in GateName
    )
    return (
        gates,
        tuple(dict.fromkeys(matched)),
        tuple(dict.fromkeys(conflicting)),
        tuple(dict.fromkeys(unknown)),
    )


def _facet_gate(
    names: tuple[str, ...],
    evidence: Mapping[str, FacetValue],
    context: Mapping[str, str],
) -> tuple[GateState, list[str], list[str], list[str]]:
    matched: list[str] = []
    conflicting: list[str] = []
    unknown: list[str] = []
    for name in names:
        facet = evidence.get(name)
        if facet is None:
            if name in context:
                unknown.append(f"facet:{name}")
            continue
        if facet.state is FacetState.NOT_APPLICABLE:
            if name in context:
                unknown.append(f"facet:{name}")
            continue
        if facet.state is FacetState.UNKNOWN or name not in context:
            unknown.append(f"facet:{name}")
            continue
        assert facet.value is not None
        if _normalized(facet.value) != _normalized(context[name]):
            conflicting.append(f"facet:{name}")
        else:
            matched.append(f"facet:{name}={facet.value}")
    if conflicting:
        return GateState.FAIL, matched, conflicting, unknown
    if unknown:
        return GateState.UNKNOWN, matched, conflicting, unknown
    return GateState.PASS, matched, conflicting, unknown


def _required_record[T](
    by_id: Mapping[str, KnowledgeRecord],
    record_id: str,
    payload_type: type[T],
    owner: KnowledgeRecord,
) -> KnowledgeRecord:
    record = _required_any_record(by_id, record_id, owner)
    if not isinstance(record.payload, payload_type):
        raise KnowledgeIndexError("knowledge link resolves to an incompatible record kind")
    return record


def _required_any_record(
    by_id: Mapping[str, KnowledgeRecord], record_id: str, owner: KnowledgeRecord
) -> KnowledgeRecord:
    record = by_id.get(record_id)
    if record is None:
        raise KnowledgeIndexError("knowledge link is missing, inactive, or unapproved")
    if record.domain not in {owner.domain, KnowledgeDomain.OTHER}:
        raise KnowledgeIndexError("knowledge link crosses knowledge domains")
    return record


def _is_active_approved(record: KnowledgeRecord) -> bool:
    return (
        record.lifecycle_state is KnowledgeLifecycleState.ACTIVE
        and record.review.state is ReviewState.APPROVED
    )


def _assertion_fact(assertion: ReferenceAssertion) -> str:
    encoded = canonical_json_bytes(assertion.object_or_value).decode("utf-8")
    return f"{assertion.predicate}={encoded}"


def resolve_rights_policy(
    by_id: Mapping[str, KnowledgeRecord], policy_id: str, owner: KnowledgeRecord
) -> RightsPolicy:
    """The rights policy ``owner`` links to; a missing, inactive or foreign one raises."""

    record = _required_record(by_id, policy_id, RightsPolicyPayload, owner)
    return cast(RightsPolicyPayload, record.payload).rights_policy


def source_evidence_rights(
    by_id: Mapping[str, KnowledgeRecord], owner: KnowledgeRecord, assertion: ReferenceAssertion
) -> RightsPolicy:
    """The rights policy of the asset that holds the source document of ``assertion``."""

    source_record = _required_record(
        by_id, assertion.source_document_id, SourceDocumentPayload, owner
    )
    source = cast(SourceDocumentPayload, source_record.payload)
    source_asset = _required_record(by_id, source.asset_id, AssetPayload, owner)
    if source_asset.domain is not owner.domain:
        raise KnowledgeIndexError("source asset crosses knowledge domains")
    asset_payload = cast(AssetPayload, source_asset.payload)
    return resolve_rights_policy(by_id, asset_payload.asset.rights_policy_id, source_asset)


def text_index_permitted(
    policy: RightsPolicy, evaluated_at: datetime, rights_class_uses: RightsClassUses
) -> bool:
    """Whether ``policy`` lets its text be indexed at ``evaluated_at`` (grant, expiry, class)."""

    return _may_index_text(policy, evaluated_at) and class_permits(
        policy, RightsClassUse.TEXT_INDEX, rights_class_uses
    )


def _may_index_text(policy: RightsPolicy, evaluated_at: datetime) -> bool:
    return _may_index(policy, evaluated_at, RightsAction.INDEX_TEXT)


def _may_index(policy: RightsPolicy, evaluated_at: datetime, action: RightsAction) -> bool:
    if policy.decision_for(action) is not RightsDecision.GRANTED:
        return False
    if policy.expires_at is None:
        return True
    if policy.expires_at.tzinfo is None or policy.expires_at.utcoffset() is None:
        raise KnowledgeIndexError("rights policy expiry must include a timezone")
    return evaluated_at < policy.expires_at


def concept_assertion_fields(record: RetrievalRecord, concept_id: str) -> dict[str, str]:
    """Bind the selected concept to one assertion and its exact source selector."""
    try:
        raw = loads_bounded(record.evidence_document, max_depth=MAX_STORED_JSON_DEPTH)
        matched = [
            assertion
            for entry in raw["evidence"]
            if (assertion := ReferenceAssertion.model_validate(entry["assertion"])).subject_id
            == concept_id
        ]
    except (KeyError, TypeError, ValueError) as error:
        raise KnowledgeIndexError("snapshot concept assertions are invalid") from error
    if not matched:
        raise KnowledgeIndexError("snapshot picture has no assertion for the picked concept")
    chosen = min(
        matched, key=lambda item: (item.predicate != EdgeType.DEPICTS.value, item.assertion_id)
    )
    return {"source_assertion_id": chosen.assertion_id, "selector": chosen.selector}


def _binding_id(record_id: str, version_id: str) -> str:
    digest = hashlib.sha256(f"{record_id}\0{version_id}".encode()).hexdigest()
    return f"binding-{digest[:24]}"


def _normalized(value: str) -> str:
    return " ".join(value.casefold().split())


__all__ = [
    "ActivatedKnowledgeIndex",
    "IndexEmbeddingCallback",
    "IndexEmbeddingRequest",
    "KnowledgeCandidateEvidence",
    "KnowledgeIndexError",
    "KnowledgeRequirementEvaluator",
    "PreparedKnowledgeIndex",
    "RequirementApplicabilityContext",
    "RequirementContextResolver",
    "build_and_activate_knowledge_index",
    "finalize_knowledge_index_build",
    "prepare_knowledge_index_build",
    "resolve_rights_policy",
    "source_evidence_rights",
    "text_index_permitted",
]
