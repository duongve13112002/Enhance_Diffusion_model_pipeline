"""Focused tests for immutable versioned knowledge contracts."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    EdgePayload,
    FacetState,
    FacetValue,
    KnowledgeContractError,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    KnowledgePayload,
    KnowledgeRecord,
    ProvenanceActivityPayload,
    PublisherPayload,
    ReviewDecision,
    ReviewState,
    RightsPolicyPayload,
    SourceDocumentPayload,
    TransferPolicyPayload,
    knowledge_payload_sha256,
    payload_identity,
    validate_hierarchy_acyclic,
    validate_knowledge_links,
    validate_revision_chains,
    validate_revision_transition,
)
from image_correction.references import (
    AssertionStatus,
    ConceptKind,
    EdgeType,
    ReferenceAssertion,
    ReferenceAsset,
    ReferenceConcept,
    ReferenceEdge,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
)

NOW = datetime(2026, 9, 19, 8, 0, tzinfo=UTC)
SHA = "a" * 64


def approved_review() -> ReviewDecision:
    return ReviewDecision(
        state=ReviewState.APPROVED,
        reviewed_by="reviewer-1",
        reviewed_at=NOW,
    )


def make_record(
    payload: KnowledgePayload,
    *,
    version_id: str,
    revision_number: int = 1,
    revision_of: str | None = None,
    lifecycle_state: KnowledgeLifecycleState = KnowledgeLifecycleState.ACTIVE,
    review: ReviewDecision | None = None,
    created_at: datetime = NOW,
    domain: KnowledgeDomain = KnowledgeDomain.OTHER,
) -> KnowledgeRecord:
    return KnowledgeRecord(
        record_id=payload_identity(payload),
        version_id=version_id,
        domain=domain,
        revision_number=revision_number,
        revision_of=revision_of,
        created_at=created_at,
        created_by="curator-1",
        lifecycle_state=lifecycle_state,
        review=review or approved_review(),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def publisher(name: str = "Official Publisher") -> PublisherPayload:
    return PublisherPayload(
        publisher_id="publisher-1",
        name=name,
        authority_tier="official",
        jurisdiction="VN",
    )


def edge_payload(edge_id: str, source_id: str, target_id: str) -> EdgePayload:
    return EdgePayload(
        edge=ReferenceEdge(
            edge_id=edge_id,
            source_id=source_id,
            relationship=EdgeType.PART_OF,
            target_id=target_id,
            version_id=f"{edge_id}-reference-v1",
            sha256=SHA,
        )
    )


def complete_link_records() -> tuple[KnowledgeRecord, ...]:
    concept = ConceptPayload(
        concept=ReferenceConcept(
            concept_id="concept-1",
            version_id="concept-reference-v1",
            kind=ConceptKind.INSIGNIA,
            preferred_label="Shoulder insignia",
        )
    )
    applicability = ApplicabilityPayload(
        applicability_id="applicability-1",
        subject_id="asset-1",
        facets={"jurisdiction": FacetValue(state=FacetState.KNOWN, value="VN")},
    )
    transfer = TransferPolicyPayload(
        transfer_policy_id="transfer-1",
        subject_id="asset-1",
        transfer_policy=TransferPolicy(allowed_properties=frozenset({"geometry"})),
    )
    rights = RightsPolicyPayload(
        rights_policy=RightsPolicy(
            policy_id="rights-1",
            version_id="rights-reference-v1",
            permissions={RightsAction.STORE: RightsDecision.GRANTED},
        )
    )
    asset = AssetPayload(
        asset=ReferenceAsset(
            asset_id="asset-1",
            version_id="asset-reference-v1",
            sha256=SHA,
            content_type="image/png",
            roles=(ReferenceRole.COMPONENT_EVIDENCE,),
            assertion_ids=("assertion-1",),
            rights_policy_id="rights-1",
        ),
        bundle_path="assets/insignia.png",
        applicability_id="applicability-1",
        transfer_policy_id="transfer-1",
    )
    source = SourceDocumentPayload(
        source_document_id="source-1",
        title="Official insignia standard",
        publisher_id="publisher-1",
        asset_id="asset-1",
        source_locator="urn:official:insignia:2026",
        selector="page=1",
        languages=("vi",),
        issued_at=NOW,
    )
    activity = ProvenanceActivityPayload(
        activity_id="activity-1",
        activity_type="human_curation",
        agent_id="curator-1",
        input_version_ids=("source-v1", "concept-v1"),
        method="Reviewed official source",
    )
    assertion = AssertionPayload(
        assertion=ReferenceAssertion(
            assertion_id="assertion-1",
            subject_id="concept-1",
            predicate="requires_component",
            object_or_value="asset-1",
            source_document_id="source-1",
            selector="page=1&region=shoulder",
            publisher_id="publisher-1",
            authority_tier="official",
            extraction_activity_id="activity-1",
            asserted_by="curator-1",
            reviewed_by="reviewer-1",
            reviewed_at=NOW,
            status=AssertionStatus.OFFICIAL,
            version_id="assertion-reference-v1",
            sha256=SHA,
            currentness_checked_at=NOW,
        )
    )
    domain = KnowledgeDomain.VIETNAMESE_UNIFORM
    return (
        make_record(publisher(), version_id="publisher-v1"),
        make_record(concept, version_id="concept-v1", domain=domain),
        make_record(applicability, version_id="applicability-v1", domain=domain),
        make_record(transfer, version_id="transfer-v1", domain=domain),
        make_record(rights, version_id="rights-v1"),
        make_record(asset, version_id="asset-v1", domain=domain),
        make_record(source, version_id="source-v1", domain=domain),
        make_record(activity, version_id="activity-v1", domain=domain),
        make_record(assertion, version_id="assertion-v1", domain=domain),
        make_record(
            edge_payload("edge-1", "asset-1", "concept-1"),
            version_id="edge-v1",
            domain=domain,
        ),
    )


def replace_link_record(
    records: tuple[KnowledgeRecord, ...],
    record_id: str,
    payload: KnowledgePayload,
    *,
    domain: KnowledgeDomain | None = None,
) -> tuple[KnowledgeRecord, ...]:
    previous = next(record for record in records if record.record_id == record_id)
    replacement = make_record(
        payload,
        version_id=previous.version_id,
        domain=previous.domain if domain is None else domain,
    )
    return tuple(replacement if record.record_id == record_id else record for record in records)


def test_active_records_require_explicit_human_review_and_matching_hash() -> None:
    draft_review = ReviewDecision(state=ReviewState.DRAFT)
    payload = publisher()

    with pytest.raises(ValidationError, match="explicitly approved"):
        make_record(payload, version_id="publisher-v1", review=draft_review)
    with pytest.raises(ValidationError, match="payload hash"):
        KnowledgeRecord(
            record_id="publisher-1",
            version_id="publisher-v1",
            domain=KnowledgeDomain.OTHER,
            revision_number=1,
            revision_of=None,
            created_at=NOW,
            created_by="curator-1",
            lifecycle_state=KnowledgeLifecycleState.DRAFT,
            review=draft_review,
            payload_sha256="b" * 64,
            payload=payload,
        )


def test_records_and_nested_payloads_are_deeply_immutable() -> None:
    policy_payload = TransferPolicyPayload(
        transfer_policy_id="transfer-1",
        subject_id="asset-1",
        transfer_policy=TransferPolicy(allowed_properties=frozenset({"geometry"})),
    )
    record = make_record(policy_payload, version_id="transfer-v1")

    assert record.payload.transfer_policy.allows("geometry")
    assert not record.payload.transfer_policy.allows("person_identity")
    with pytest.raises(ValidationError):
        record.version_id = "changed"  # type: ignore[misc]
    allowed = record.payload.transfer_policy.allowed_properties
    with pytest.raises(AttributeError):
        allowed.add("layout")  # type: ignore[attr-defined]


def test_all_typed_payloads_reuse_reference_models_and_stable_identities() -> None:
    source = SourceDocumentPayload(
        source_document_id="document-1",
        title="Official source",
        publisher_id="publisher-1",
        asset_id="asset-1",
        source_locator="urn:official:document:1",
        selector="page=1",
        issued_at=NOW,
    )
    provenance = ProvenanceActivityPayload(
        activity_id="activity-1",
        activity_type="human_curation",
        agent_id="curator-1",
        input_version_ids=("document-v1",),
        method="Reviewed transcription",
    )
    applicability = ApplicabilityPayload(
        applicability_id="applicability-1",
        subject_id="asset-1",
        facets={
            "season": FacetValue(state=FacetState.KNOWN, value="winter"),
            "rank": FacetValue(state=FacetState.UNKNOWN),
        },
    )
    concept = ConceptPayload(
        concept=ReferenceConcept(
            concept_id="concept-1",
            version_id="concept-reference-v1",
            kind=ConceptKind.UNIFORM,
            preferred_label="Uniform",
        )
    )
    assertion = AssertionPayload(
        assertion=ReferenceAssertion(
            assertion_id="assertion-1",
            subject_id="concept-1",
            predicate="requires_component",
            object_or_value="component-1",
            source_document_id="document-1",
            selector="page=1",
            publisher_id="publisher-1",
            authority_tier="official",
            extraction_activity_id="activity-1",
            asserted_by="curator-1",
            status=AssertionStatus.OFFICIAL,
            version_id="assertion-reference-v1",
            sha256=SHA,
        )
    )
    asset = AssetPayload(
        asset=ReferenceAsset(
            asset_id="asset-1",
            version_id="asset-reference-v1",
            sha256=SHA,
            content_type="image/png",
            roles=(ReferenceRole.COMPONENT_EVIDENCE,),
            rights_policy_id="rights-1",
        ),
        bundle_path="assets/example.png",
        applicability_id="applicability-1",
        transfer_policy_id="transfer-1",
    )
    rights = RightsPolicyPayload(
        rights_policy=RightsPolicy(
            policy_id="rights-1",
            version_id="rights-reference-v1",
            permissions={RightsAction.STORE: RightsDecision.GRANTED},
        )
    )
    payloads = (
        publisher(),
        source,
        provenance,
        applicability,
        concept,
        edge_payload("edge-1", "component-1", "concept-1"),
        assertion,
        asset,
        rights,
        TransferPolicyPayload(
            transfer_policy_id="transfer-1",
            subject_id="asset-1",
            transfer_policy=TransferPolicy(),
        ),
    )

    assert tuple(payload_identity(payload) for payload in payloads) == (
        "publisher-1",
        "document-1",
        "activity-1",
        "applicability-1",
        "concept-1",
        "edge-1",
        "assertion-1",
        "asset-1",
        "rights-1",
        "transfer-1",
    )
    with pytest.raises(TypeError):
        applicability.facets["new"] = FacetValue(state=FacetState.UNKNOWN)  # type: ignore[index]


def test_review_facet_and_provenance_evidence_are_strict() -> None:
    with pytest.raises(ValidationError, match="reviewer"):
        ReviewDecision(state=ReviewState.APPROVED)
    with pytest.raises(ValidationError, match="unfinished"):
        ReviewDecision(
            state=ReviewState.PENDING_REVIEW,
            reviewed_by="reviewer-1",
            reviewed_at=NOW,
        )
    with pytest.raises(ValidationError, match="reason"):
        ReviewDecision(state=ReviewState.REJECTED, reviewed_by="reviewer-1", reviewed_at=NOW)
    with pytest.raises(ValidationError, match="timezone"):
        ReviewDecision(
            state=ReviewState.APPROVED,
            reviewed_by="reviewer-1",
            reviewed_at=NOW.replace(tzinfo=None),
        )
    with pytest.raises(ValidationError, match="known facets"):
        FacetValue(state=FacetState.KNOWN)
    with pytest.raises(ValidationError, match="known facets"):
        FacetValue(state=FacetState.UNKNOWN, value="unexpected")
    with pytest.raises(ValidationError, match="unique"):
        ProvenanceActivityPayload(
            activity_id="activity-1",
            activity_type="curation",
            agent_id="curator-1",
            input_version_ids=("v1", "v1"),
            method="review",
        )


@pytest.mark.parametrize(
    "locator",
    [
        "http://example.test/source",
        "ftp://example.test/source",
        "file:///tmp/source",
        "https://user:secret@example.test/source",
        "https://example.test/source#hidden-fragment",
    ],
)
def test_source_document_rejects_fetchable_or_ambiguous_provenance_locators(
    locator: str,
) -> None:
    with pytest.raises(ValidationError, match=r"source locator|Source locator|HTTPS"):
        SourceDocumentPayload(
            source_document_id="document-1",
            title="Official regulation",
            publisher_id="publisher-1",
            asset_id="asset-1",
            source_locator=locator,
            selector="page=1",
        )


def test_source_document_accepts_bounded_inert_https_and_urn_provenance() -> None:
    web = SourceDocumentPayload(
        source_document_id="document-web",
        title="Official regulation",
        publisher_id="publisher-1",
        asset_id="asset-1",
        source_locator="https://official.example.vn/regulation/1",
        selector="page=2&paragraph=4",
        languages=("vi", "en"),
    )
    legal = SourceDocumentPayload(
        source_document_id="document-urn",
        title="Legal source",
        publisher_id="publisher-1",
        asset_id="asset-2",
        source_locator="urn:legal:vn:example:1",
        selector="article=3",
    )

    assert web.source_locator.startswith("https://")
    assert legal.source_locator.startswith("urn:")

    with pytest.raises(ValidationError, match="port"):
        SourceDocumentPayload(
            source_document_id="bad-port",
            title="Bad port",
            publisher_id="publisher-1",
            asset_id="asset-1",
            source_locator="https://official.example.vn:bad/source",
            selector="page=1",
        )
    with pytest.raises(ValidationError, match="unique"):
        SourceDocumentPayload(
            source_document_id="duplicate-language",
            title="Duplicate language",
            publisher_id="publisher-1",
            asset_id="asset-1",
            source_locator="urn:official:document:2",
            selector="page=1",
            languages=("vi", "vi"),
        )
    with pytest.raises(ValidationError, match="timezone"):
        SourceDocumentPayload(
            source_document_id="naive-time",
            title="Naive issue time",
            publisher_id="publisher-1",
            asset_id="asset-1",
            source_locator="urn:official:document:3",
            selector="page=1",
            issued_at=NOW.replace(tzinfo=None),
        )


def test_revision_chain_is_contiguous_ordered_and_terminal_states_do_not_reopen() -> None:
    first = make_record(publisher(), version_id="publisher-v1")
    second = make_record(
        publisher("Updated Publisher"),
        version_id="publisher-v2",
        revision_number=2,
        revision_of=first.version_id,
        created_at=NOW + timedelta(seconds=1),
    )
    validate_revision_transition(first, second)
    validate_revision_chains((second, first))

    skipped = make_record(
        publisher("Skipped"),
        version_id="publisher-v3",
        revision_number=3,
        revision_of=first.version_id,
    )
    with pytest.raises(KnowledgeContractError, match="contiguous"):
        validate_revision_transition(first, skipped)

    withdrawn = make_record(
        publisher("Withdrawn"),
        version_id="publisher-v3-withdrawn",
        revision_number=3,
        revision_of=second.version_id,
        lifecycle_state=KnowledgeLifecycleState.WITHDRAWN,
        created_at=NOW + timedelta(seconds=2),
    )
    reopened = make_record(
        publisher("Reopened"),
        version_id="publisher-v4",
        revision_number=4,
        revision_of=withdrawn.version_id,
        created_at=NOW + timedelta(seconds=3),
    )
    with pytest.raises(KnowledgeContractError, match="not permitted"):
        validate_revision_transition(withdrawn, reopened)

    wrong_domain = make_record(
        publisher("Wrong domain"),
        version_id="publisher-v3-wrong-domain",
        revision_number=3,
        revision_of=second.version_id,
        created_at=NOW + timedelta(seconds=2),
        domain=KnowledgeDomain.HANOI_LANDMARK,
    )
    with pytest.raises(KnowledgeContractError, match="knowledge domain"):
        validate_revision_transition(second, wrong_domain)


def test_revision_collections_reject_duplicate_version_identity() -> None:
    first = make_record(publisher(), version_id="publisher-v1")
    with pytest.raises(KnowledgeContractError, match="unique"):
        validate_revision_chains((first, first))


def test_changed_reference_payload_requires_fresh_nested_version_identity() -> None:
    first_payload = ConceptPayload(
        concept=ReferenceConcept(
            concept_id="concept-versioned",
            version_id="concept-reference-v1",
            kind=ConceptKind.INSIGNIA,
            preferred_label="Original insignia",
        )
    )
    first = make_record(first_payload, version_id="concept-versioned-v1")
    stale_payload = ConceptPayload(
        concept=first_payload.concept.model_copy(update={"preferred_label": "Changed insignia"})
    )
    stale = make_record(
        stale_payload,
        version_id="concept-versioned-v2",
        revision_number=2,
        revision_of=first.version_id,
        created_at=NOW + timedelta(seconds=1),
    )
    with pytest.raises(KnowledgeContractError, match="nested version"):
        validate_revision_transition(first, stale)

    current_payload = ConceptPayload(
        concept=stale_payload.concept.model_copy(update={"version_id": "concept-reference-v2"})
    )
    current = make_record(
        current_payload,
        version_id="concept-versioned-v2-current",
        revision_number=2,
        revision_of=first.version_id,
        created_at=NOW + timedelta(seconds=1),
    )
    validate_revision_transition(first, current)


def test_hierarchy_cycle_is_rejected_without_redefining_edge_semantics() -> None:
    first = make_record(edge_payload("edge-a", "component-a", "component-b"), version_id="a-v1")
    second = make_record(
        edge_payload("edge-b", "component-b", "component-a"),
        version_id="b-v1",
    )

    with pytest.raises(KnowledgeContractError, match="cycle"):
        validate_hierarchy_acyclic((first, second))


def test_asset_policy_links_are_explicit_complete_and_compatible() -> None:
    applicability_payload = ApplicabilityPayload(
        applicability_id="applicability-1",
        subject_id="asset-1",
        facets={"season": FacetValue(state=FacetState.KNOWN, value="winter")},
    )
    transfer_payload = TransferPolicyPayload(
        transfer_policy_id="transfer-1",
        subject_id="asset-1",
        transfer_policy=TransferPolicy(allowed_properties=frozenset({"geometry"})),
    )
    rights_payload = RightsPolicyPayload(
        rights_policy=RightsPolicy(
            policy_id="rights-1",
            version_id="rights-reference-v1",
            permissions={RightsAction.STORE: RightsDecision.GRANTED},
        )
    )
    asset_payload = AssetPayload(
        asset=ReferenceAsset(
            asset_id="asset-1",
            version_id="asset-reference-v1",
            sha256=SHA,
            content_type="image/png",
            roles=(ReferenceRole.COMPONENT_EVIDENCE,),
            rights_policy_id="rights-1",
        ),
        bundle_path="assets/example.png",
        applicability_id="applicability-1",
        transfer_policy_id="transfer-1",
    )
    records = (
        make_record(applicability_payload, version_id="applicability-v1"),
        make_record(transfer_payload, version_id="transfer-v1"),
        make_record(rights_payload, version_id="rights-v1"),
        make_record(asset_payload, version_id="asset-v1"),
    )
    validate_knowledge_links(records)

    with pytest.raises(KnowledgeContractError, match="dangling"):
        validate_knowledge_links((records[-1],))
    incompatible = make_record(
        PublisherPayload(
            publisher_id="applicability-1",
            name="Wrong linked kind",
            authority_tier="official",
        ),
        version_id="wrong-applicability-v1",
    )
    with pytest.raises(KnowledgeContractError, match="incompatible"):
        validate_knowledge_links((incompatible, records[1], records[2], records[3]))

    cross_domain_transfer = make_record(
        transfer_payload,
        version_id="cross-domain-transfer-v1",
        domain=KnowledgeDomain.HANOI_LANDMARK,
    )
    with pytest.raises(KnowledgeContractError, match="crosses knowledge domains"):
        validate_knowledge_links((records[0], cross_domain_transfer, records[2], records[3]))


def test_complete_typed_knowledge_links_validate() -> None:
    validate_knowledge_links(complete_link_records())


def test_link_validation_subjects_scope_the_check_to_their_own_links() -> None:
    records = complete_link_records()
    assertion = next(record for record in records if record.record_id == "assertion-1")
    asset = next(record for record in records if record.record_id == "asset-1")
    assert isinstance(assertion.payload, AssertionPayload)
    broken = replace_link_record(
        records,
        "assertion-1",
        AssertionPayload(
            assertion=assertion.payload.assertion.model_copy(update={"subject_id": "publisher-1"})
        ),
    )
    broken_assertion = next(record for record in broken if record.record_id == "assertion-1")
    with pytest.raises(KnowledgeContractError, match="assertion subject kind"):
        validate_knowledge_links(broken)
    with pytest.raises(KnowledgeContractError, match="assertion subject kind"):
        validate_knowledge_links(broken, subjects=(broken_assertion,))
    validate_knowledge_links(broken, subjects=(asset,))
    with pytest.raises(KnowledgeContractError, match="dangling"):
        validate_knowledge_links((asset,), subjects=(asset,))


def test_edge_source_and_target_are_typed_domain_bound_links() -> None:
    records = complete_link_records()
    edge = next(record for record in records if record.record_id == "edge-1")
    assert isinstance(edge.payload, EdgePayload)

    dangling = EdgePayload(edge=edge.payload.edge.model_copy(update={"target_id": "missing"}))
    with pytest.raises(KnowledgeContractError, match="edge target link is dangling"):
        validate_knowledge_links(replace_link_record(records, "edge-1", dangling))

    wrong_kind = EdgePayload(edge=edge.payload.edge.model_copy(update={"source_id": "publisher-1"}))
    with pytest.raises(KnowledgeContractError, match="edge source kind is incompatible"):
        validate_knowledge_links(replace_link_record(records, "edge-1", wrong_kind))

    with pytest.raises(KnowledgeContractError, match="edge source link crosses"):
        validate_knowledge_links(
            replace_link_record(
                records,
                "edge-1",
                edge.payload,
                domain=KnowledgeDomain.HANOI_LANDMARK,
            )
        )


def test_source_assertion_asset_and_provenance_links_fail_closed() -> None:
    records = complete_link_records()
    source = next(record for record in records if record.record_id == "source-1")
    assertion = next(record for record in records if record.record_id == "assertion-1")
    asset = next(record for record in records if record.record_id == "asset-1")
    activity = next(record for record in records if record.record_id == "activity-1")
    assert isinstance(source.payload, SourceDocumentPayload)
    assert isinstance(assertion.payload, AssertionPayload)
    assert isinstance(asset.payload, AssetPayload)
    assert isinstance(activity.payload, ProvenanceActivityPayload)

    bad_source = source.payload.model_copy(update={"publisher_id": "concept-1"})
    with pytest.raises(KnowledgeContractError, match="source document publisher kind"):
        validate_knowledge_links(replace_link_record(records, "source-1", bad_source))

    bad_subject = AssertionPayload(
        assertion=assertion.payload.assertion.model_copy(update={"subject_id": "publisher-1"})
    )
    with pytest.raises(KnowledgeContractError, match="assertion subject kind"):
        validate_knowledge_links(replace_link_record(records, "assertion-1", bad_subject))

    bad_provenance = AssertionPayload(
        assertion=assertion.payload.assertion.model_copy(
            update={"extraction_activity_id": "concept-1"}
        )
    )
    with pytest.raises(KnowledgeContractError, match="assertion provenance activity kind"):
        validate_knowledge_links(replace_link_record(records, "assertion-1", bad_provenance))

    dangling_assertion = AssetPayload(
        asset=asset.payload.asset.model_copy(update={"assertion_ids": ("missing",)}),
        bundle_path=asset.payload.bundle_path,
        applicability_id=asset.payload.applicability_id,
        transfer_policy_id=asset.payload.transfer_policy_id,
    )
    with pytest.raises(KnowledgeContractError, match="asset assertion link is dangling"):
        validate_knowledge_links(replace_link_record(records, "asset-1", dangling_assertion))

    bad_inputs = activity.payload.model_copy(update={"input_version_ids": ("missing-v1",)})
    with pytest.raises(KnowledgeContractError, match="provenance input version link is dangling"):
        validate_knowledge_links(replace_link_record(records, "activity-1", bad_inputs))


def test_assertion_source_publisher_identity_and_authority_are_consistent() -> None:
    records = complete_link_records()
    assertion = next(record for record in records if record.record_id == "assertion-1")
    assert isinstance(assertion.payload, AssertionPayload)
    second_publisher = make_record(
        PublisherPayload(
            publisher_id="publisher-2",
            name="Second official publisher",
            authority_tier="official",
        ),
        version_id="publisher-2-v1",
    )
    conflicting_identity = AssertionPayload(
        assertion=assertion.payload.assertion.model_copy(update={"publisher_id": "publisher-2"})
    )
    with pytest.raises(KnowledgeContractError, match="publisher identities conflict"):
        validate_knowledge_links(
            replace_link_record((*records, second_publisher), "assertion-1", conflicting_identity)
        )

    conflicting_authority = AssertionPayload(
        assertion=assertion.payload.assertion.model_copy(update={"authority_tier": "expert"})
    )
    with pytest.raises(KnowledgeContractError, match="authority tiers conflict"):
        validate_knowledge_links(replace_link_record(records, "assertion-1", conflicting_authority))


@pytest.mark.parametrize(
    "geometry",
    [
        {"x0": 0.5, "y0": 0.0, "x1": 0.5, "y1": 1.0},
        {"x0": 0.6, "y0": 0.0, "x1": 0.5, "y1": 1.0},
        {"x0": 0.0, "y0": 1.0, "x1": 0.5, "y1": 0.8},
        {"x0": -0.1, "y0": 0.0, "x1": 0.5, "y1": 1.0},
        {"x0": 0.0, "y0": 0.0, "x1": float("nan"), "y1": 1.0},
        {"x0": 0.0, "y0": 0.0, "x1": 0.5, "y1": float("inf")},
    ],
)
def test_region_contract_refuses_invalid_normalized_geometry(geometry: dict) -> None:
    from image_correction.knowledge_contracts import NormalizedRegionBox

    with pytest.raises(ValidationError):
        NormalizedRegionBox.model_validate(geometry)


def test_curation_contracts_have_hard_ceilings_and_unique_pins() -> None:
    from image_correction.knowledge_contracts import (
        AssetRegionPayload,
        ConflictPayload,
        NormalizedRegionBox,
    )

    box = NormalizedRegionBox(x0=0.0, y0=0.0, x1=0.5, y1=0.5)
    region = {
        "region_id": "region-1",
        "asset_id": "asset-1",
        "asset_version_id": "asset-v1",
        "asset_sha256": SHA,
        "label": "badge",
        "role": "component_evidence",
        "geometry": box,
        "selector": box.selector,
    }
    assert payload_identity(AssetRegionPayload.model_validate(region)) == "region-1"
    for change in (
        {"selector": "client selector"},
        {"concept_ids": ["same", "same"]},
        {"concept_ids": [f"c-{i}" for i in range(257)]},
    ):
        with pytest.raises(ValidationError):
            AssetRegionPayload.model_validate({**region, **change})
    conflict = {
        "conflict_id": "conflict-1",
        "conflict_type": "identity",
        "member_record_ids": ["a", "b"],
        "member_version_ids": {"a": "a-v1", "b": "b-v1"},
        "summary": "Dispute",
    }
    parsed = ConflictPayload.model_validate(conflict)
    assert payload_identity(parsed) == "conflict-1"
    with pytest.raises(TypeError):
        parsed.member_version_ids["a"] = "changed"
    for change in (
        {"member_record_ids": ["a", "a"]},
        {"member_version_ids": {"a": "a-v1"}},
        {"summary": "x" * 4097},
        {
            "member_record_ids": [f"m-{i}" for i in range(257)],
            "member_version_ids": {f"m-{i}": f"v-{i}" for i in range(257)},
        },
        {"resolution": {"winning_record_id": "outside", "reason": "Winner"}},
        {
            "resolution": {"winning_record_id": "a", "reason": "Winner"},
            "dismissal_reason": "Dismissed",
        },
    ):
        with pytest.raises(ValidationError):
            ConflictPayload.model_validate({**conflict, **change})


def test_conflict_contract_payload_byte_ceiling_is_independent_of_member_count() -> None:
    from image_correction.knowledge_contracts import ConflictPayload

    ids = tuple(f"{i:03d}-" + "r" * 120 for i in range(200))
    pins = {record_id: f"{i:03d}-" + "v" * 120 for i, record_id in enumerate(ids)}
    with pytest.raises(ValidationError, match="protocol ceiling"):
        ConflictPayload(
            conflict_id="conflict-1",
            conflict_type="identity",
            member_record_ids=ids,
            member_version_ids=pins,
            summary="Dispute",
        )
