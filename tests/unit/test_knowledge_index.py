"""Authoritative knowledge-store projection and deterministic gate tests."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    EdgePayload,
    FacetState,
    FacetValue,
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
)
from image_correction.knowledge_index import (
    IndexEmbeddingRequest,
    KnowledgeIndexError,
    RequirementApplicabilityContext,
    build_and_activate_knowledge_index,
)
from image_correction.knowledge_store import (
    KnowledgeConflictError,
    KnowledgeStore,
    KnowledgeStoreLimits,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.reference_retrieval import HybridRetrievalSettings
from image_correction.references import (
    AssertionStatus,
    BindingDecision,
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
from image_correction.requirement_ledger import (
    LedgerRequirement,
    build_structured_requirement_ledger,
)

NOW = datetime(2026, 9, 19, 12, tzinfo=UTC)
SHA = "a" * 64


def _review(state: ReviewState = ReviewState.APPROVED) -> ReviewDecision:
    if state is ReviewState.APPROVED:
        return ReviewDecision(state=state, reviewed_by="reviewer-1", reviewed_at=NOW)
    return ReviewDecision(state=state)


def _record(
    payload: KnowledgePayload,
    *,
    domain: KnowledgeDomain = KnowledgeDomain.VIETNAMESE_UNIFORM,
    version_id: str | None = None,
    revision_number: int = 1,
    revision_of: str | None = None,
    lifecycle: KnowledgeLifecycleState = KnowledgeLifecycleState.ACTIVE,
    review: ReviewState = ReviewState.APPROVED,
    created_at: datetime = NOW,
) -> KnowledgeRecord:
    record_id = payload_identity(payload)
    return KnowledgeRecord(
        record_id=record_id,
        version_id=version_id or f"{record_id}-v{revision_number}",
        domain=domain,
        revision_number=revision_number,
        revision_of=revision_of,
        created_at=created_at,
        created_by="curator-1",
        lifecycle_state=lifecycle,
        review=_review(review),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def _corpus(
    *,
    index_right: RightsDecision = RightsDecision.GRANTED,
    facets: Mapping[str, FacetValue] | None = None,
    activity_inputs: tuple[str, ...] = ("concept-1-v1",),
    assertion_domain: KnowledgeDomain = KnowledgeDomain.VIETNAMESE_UNIFORM,
    assertion_value: str = "blue",
    extra_assertion_value: str | None = None,
) -> tuple[KnowledgeRecord, ...]:
    concept = _record(
        ConceptPayload(
            concept=ReferenceConcept(
                concept_id="concept-1",
                version_id="concept-reference-v1",
                kind=ConceptKind.INSIGNIA,
                preferred_label="blue shoulder insignia",
            )
        )
    )
    applicability = _record(
        ApplicabilityPayload(
            applicability_id="applicability-1",
            subject_id="asset-1",
            facets=facets
            or {
                "jurisdiction": FacetValue(state=FacetState.KNOWN, value="VN"),
                "rank": FacetValue(state=FacetState.KNOWN, value="major"),
                "season": FacetValue(state=FacetState.KNOWN, value="winter"),
                "version": FacetValue(state=FacetState.KNOWN, value="2026"),
            },
        )
    )
    transfer = _record(
        TransferPolicyPayload(
            transfer_policy_id="transfer-1",
            subject_id="asset-1",
            transfer_policy=TransferPolicy(allowed_properties=frozenset({"geometry"})),
        )
    )
    rights = _record(
        RightsPolicyPayload(
            rights_policy=RightsPolicy(
                policy_id="rights-1",
                version_id="rights-reference-v1",
                permissions={
                    RightsAction.INDEX_TEXT: index_right,
                    RightsAction.USE_AS_EDITOR_INPUT: RightsDecision.GRANTED,
                },
            )
        ),
        domain=KnowledgeDomain.OTHER,
    )
    publisher = _record(
        PublisherPayload(
            publisher_id="publisher-1",
            name="Official publisher",
            authority_tier="official",
            jurisdiction="VN",
        ),
        domain=KnowledgeDomain.OTHER,
    )
    activity = _record(
        ProvenanceActivityPayload(
            activity_id="activity-1",
            activity_type="curation",
            agent_id="curator-1",
            input_version_ids=activity_inputs,
            method="manual source review",
        )
    )
    assertion_ids = ["assertion-1"]
    assertions = [
        _record(
            AssertionPayload(
                assertion=ReferenceAssertion(
                    assertion_id="assertion-1",
                    subject_id="concept-1",
                    predicate="color",
                    object_or_value=assertion_value,
                    qualifiers={"scope": "shoulder"},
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
            ),
            domain=assertion_domain,
        )
    ]
    if extra_assertion_value is not None:
        assertion_ids.append("assertion-2")
        assertions.append(
            _record(
                AssertionPayload(
                    assertion=cast(AssertionPayload, assertions[0].payload).assertion.model_copy(
                        update={
                            "assertion_id": "assertion-2",
                            "object_or_value": extra_assertion_value,
                            "version_id": "assertion-reference-v2",
                        }
                    )
                )
            )
        )
    asset = _record(
        AssetPayload(
            asset=ReferenceAsset(
                asset_id="asset-1",
                version_id="asset-reference-v1",
                sha256=SHA,
                content_type="image/png",
                roles=(ReferenceRole.COMPONENT_EVIDENCE,),
                assertion_ids=tuple(assertion_ids),
                rights_policy_id="rights-1",
            ),
            bundle_path="assets/insignia.png",
            applicability_id="applicability-1",
            transfer_policy_id="transfer-1",
        )
    )
    source = _record(
        SourceDocumentPayload(
            source_document_id="source-1",
            title="Official insignia standard",
            publisher_id="publisher-1",
            asset_id="asset-1",
            source_locator="urn:official:insignia:2026",
            selector="page=1",
            languages=("vi",),
            issued_at=NOW,
        )
    )
    return (
        concept,
        applicability,
        transfer,
        rights,
        publisher,
        activity,
        *assertions,
        asset,
        source,
    )


def _store(project_root: Path, project_tmp: Path) -> KnowledgeStore:
    return KnowledgeStore(
        project_root,
        project_tmp / "knowledge-index.sqlite3",
        project_tmp / "knowledge-index-blobs",
        KnowledgeStoreLimits(
            busy_timeout_ms=250,
            max_records_per_transaction=64,
            max_read_records=64,
            max_read_connections=3,
            max_write_connections=2,
            failed_import_blob_policy="retain_content_addressed",
        ),
    )


def _write(store: KnowledgeStore, records: tuple[KnowledgeRecord, ...]) -> None:
    store.create_versions(
        records,
        actor_id="curator-1",
        idempotency_key=f"seed-{len(store.list_audit_events(64))}",
        expected_heads={record.record_id: None for record in records},
    )


def _settings(project_tmp: Path) -> HybridRetrievalSettings:
    return HybridRetrievalSettings(
        project_root=project_tmp,
        snapshot_path=project_tmp / "index" / "knowledge.sqlite3",
        embedding_model="test/explicit-embedding",
        embedding_revision="revision-2026-09",
        dimensions=3,
        lexical_backend="sqlite_fts5",
        dense_backend="exact_cosine",
        fusion_algorithm="weighted_sum_v1",
        lexical_weight=0.25,
        dense_weight=0.75,
        candidate_limit=12,
        per_requirement_limit=3,
        max_query_characters=512,
        sqlite_timeout_seconds=0.75,
    )


class ExplicitEmbedding:
    def __init__(self) -> None:
        self.requests: list[IndexEmbeddingRequest] = []

    def __call__(self, request: IndexEmbeddingRequest) -> tuple[tuple[float, ...], ...]:
        self.requests.append(request)
        return tuple((1.0, float(index + 1) / 100.0, 0.0) for index, _ in enumerate(request.texts))


def _requirement() -> LedgerRequirement:
    envelope = build_prompt_envelope(
        prompt_id="original",
        role=PromptRole.ORIGINAL,
        raw_content="identity:blue shoulder insignia",
        declared_format=PromptFormat.TAGS,
    )
    return build_structured_requirement_ledger(envelope).requirements[0]


def _context(**overrides: object) -> RequirementApplicabilityContext:
    values: dict[str, object] = {
        "domain": KnowledgeDomain.VIETNAMESE_UNIFORM,
        "target_entity_id": "concept-1",
        "facets": (
            ("jurisdiction", "VN"),
            ("rank", "major"),
            ("season", "winter"),
            ("version", "2026"),
        ),
        "negated_facts": frozenset(),
        "required_rights_actions": frozenset(
            {RightsAction.INDEX_TEXT, RightsAction.USE_AS_EDITOR_INPUT}
        ),
        "requested_transfers": frozenset({"geometry"}),
        "evaluated_at": NOW,
    }
    values.update(overrides)
    return RequirementApplicabilityContext.model_validate(values)


def test_complete_projection_freezes_exact_embedding_identity_and_activates(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    _write(store, _corpus())
    embedding = ExplicitEmbedding()
    context = _context()
    built = build_and_activate_knowledge_index(
        store,
        _settings(project_tmp),
        embedding,
        max_records=32,
        evaluated_at=NOW,
        requirement_context_resolver=lambda _: context,
    )

    request = embedding.requests[0]
    assert (request.model, request.revision, request.dimensions) == (
        "test/explicit-embedding",
        "revision-2026-09",
        3,
    )
    assert request.input_kind == "document"
    assert "Official insignia standard" in request.texts[0]
    assert built.snapshot.descriptor.record_count == 1
    assert built.retriever.active_snapshot_id() == built.snapshot.descriptor.snapshot_id
    result = built.retriever.retrieve(_requirement(), (1.0, 0.0, 0.0))
    assert result.candidates[0].binding.decision is BindingDecision.ACCEPTED


@pytest.mark.parametrize(
    ("facets", "negated"),
    [
        (
            (("jurisdiction", "US"), ("rank", "major"), ("season", "winter"), ("version", "2026")),
            frozenset(),
        ),
        (
            (
                ("jurisdiction", "VN"),
                ("rank", "captain"),
                ("season", "winter"),
                ("version", "2026"),
            ),
            frozenset(),
        ),
        (
            (("jurisdiction", "VN"), ("rank", "major"), ("season", "summer"), ("version", "2026")),
            frozenset(),
        ),
        (
            (("jurisdiction", "VN"), ("rank", "major"), ("season", "winter"), ("version", "2025")),
            frozenset(),
        ),
        (
            (("jurisdiction", "VN"), ("rank", "major"), ("season", "winter"), ("version", "2026")),
            frozenset({'color="blue"'}),
        ),
    ],
    ids=("wrong-jurisdiction", "wrong-rank", "wrong-season", "wrong-version", "negation"),
)
def test_high_similarity_never_bypasses_structured_applicability_or_negation(
    project_root: Path,
    project_tmp: Path,
    facets: tuple[tuple[str, str], ...],
    negated: frozenset[str],
) -> None:
    store = _store(project_root, project_tmp)
    _write(store, _corpus())
    built = build_and_activate_knowledge_index(
        store,
        _settings(project_tmp),
        ExplicitEmbedding(),
        max_records=32,
        evaluated_at=NOW,
        requirement_context_resolver=lambda _: _context(
            facets=facets,
            negated_facts=negated,
        ),
    )

    candidate = built.retriever.retrieve(_requirement(), (1.0, 0.01, 0.0)).candidates[0]
    assert candidate.dense_score > 0.99
    assert candidate.binding.decision is BindingDecision.REJECTED


def test_missing_evidence_for_trusted_context_facet_requires_review(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    _write(
        store,
        _corpus(
            facets={
                "jurisdiction": FacetValue(state=FacetState.KNOWN, value="VN"),
            }
        ),
    )
    built = build_and_activate_knowledge_index(
        store,
        _settings(project_tmp),
        ExplicitEmbedding(),
        max_records=32,
        evaluated_at=NOW,
        requirement_context_resolver=lambda _: _context(),
    )

    candidate = built.retriever.retrieve(_requirement(), (1.0, 0.01, 0.0)).candidates[0]
    assert candidate.binding.decision is BindingDecision.NEEDS_REVIEW
    assert {"facet:rank", "facet:season", "facet:version"}.issubset(candidate.binding.unknown_facts)


@pytest.mark.parametrize("decision", [RightsDecision.DENIED, RightsDecision.UNKNOWN])
def test_unknown_or_denied_index_text_rights_never_enter_index(
    project_root: Path,
    project_tmp: Path,
    decision: RightsDecision,
) -> None:
    store = _store(project_root, project_tmp)
    _write(store, _corpus(index_right=decision))
    with pytest.raises(KnowledgeIndexError, match="no indexable"):
        build_and_activate_knowledge_index(
            store,
            _settings(project_tmp),
            ExplicitEmbedding(),
            max_records=32,
            evaluated_at=NOW,
            requirement_context_resolver=None,
        )


@pytest.mark.parametrize(
    "terminal_state",
    [KnowledgeLifecycleState.SUPERSEDED, KnowledgeLifecycleState.WITHDRAWN],
)
def test_inactive_unapproved_records_are_excluded_but_linked_ones_fail_closed(
    project_root: Path,
    project_tmp: Path,
    terminal_state: KnowledgeLifecycleState,
) -> None:
    store = _store(project_root, project_tmp)
    draft = _record(
        PublisherPayload(
            publisher_id="draft-orphan",
            name="Never approved",
            authority_tier="unknown",
        ),
        domain=KnowledgeDomain.OTHER,
        lifecycle=KnowledgeLifecycleState.DRAFT,
        review=ReviewState.DRAFT,
    )
    _write(store, (*_corpus(), draft))
    built = build_and_activate_knowledge_index(
        store,
        _settings(project_tmp),
        ExplicitEmbedding(),
        max_records=32,
        evaluated_at=NOW,
        requirement_context_resolver=None,
    )
    assert built.snapshot.descriptor.record_count == 1
    assert "Never approved" not in built.snapshot.records[0].searchable_text

    source_v1 = store.get_current("source-1")
    assert source_v1 is not None
    withdrawn = _record(
        source_v1.payload,
        version_id="source-1-v2",
        revision_number=2,
        revision_of=source_v1.version_id,
        lifecycle=terminal_state,
        created_at=NOW + timedelta(seconds=1),
    )
    store.create_version(
        withdrawn,
        actor_id="curator-1",
        idempotency_key="withdraw-source",
        expected_version_id=source_v1.version_id,
    )
    with pytest.raises(KnowledgeIndexError, match="active knowledge graph is invalid"):
        build_and_activate_knowledge_index(
            store,
            _settings(project_tmp),
            ExplicitEmbedding(),
            max_records=32,
            evaluated_at=NOW,
            requirement_context_resolver=None,
        )


def test_wrong_domain_stale_provenance_and_conflicting_assertions_fail_closed(
    project_root: Path,
    project_tmp: Path,
) -> None:
    for suffix, records in (
        ("wrong-domain", _corpus(assertion_domain=KnowledgeDomain.HANOI_LANDMARK)),
        ("stale-input", _corpus(activity_inputs=("missing-version",))),
    ):
        root = project_tmp / suffix
        root.mkdir()
        store = _store(project_root, root)
        with pytest.raises(KnowledgeConflictError, match="rejected"):
            _write(store, records)
        assert store.list_current(32) == ()

    conflict_root = project_tmp / "conflict"
    conflict_root.mkdir()
    conflict_store = _store(project_root, conflict_root)
    _write(conflict_store, _corpus(extra_assertion_value="red"))
    with pytest.raises(KnowledgeIndexError, match="conflicting"):
        build_and_activate_knowledge_index(
            conflict_store,
            _settings(conflict_root),
            ExplicitEmbedding(),
            max_records=32,
            evaluated_at=NOW,
            requirement_context_resolver=None,
        )


def test_cycle_is_rechecked_defensively_before_any_embedding(
    project_tmp: Path,
) -> None:
    records = list(_corpus())
    records.extend(
        (
            _record(
                ConceptPayload(
                    concept=ReferenceConcept(
                        concept_id="concept-2",
                        version_id="concept-2-reference-v1",
                        kind=ConceptKind.COMPONENT,
                        preferred_label="second concept",
                    )
                )
            ),
            _record(
                EdgePayload(
                    edge=ReferenceEdge(
                        edge_id="edge-1",
                        source_id="concept-1",
                        relationship=EdgeType.PART_OF,
                        target_id="concept-2",
                        version_id="edge-1-reference-v1",
                        sha256=SHA,
                    )
                )
            ),
            _record(
                EdgePayload(
                    edge=ReferenceEdge(
                        edge_id="edge-2",
                        source_id="concept-2",
                        relationship=EdgeType.PART_OF,
                        target_id="concept-1",
                        version_id="edge-2-reference-v1",
                        sha256=SHA,
                    )
                )
            ),
        )
    )

    class SnapshotWithCycle:
        def list_current(self, limit: int) -> tuple[KnowledgeRecord, ...]:
            assert limit == 32
            return tuple(records)

        def get_version(self, version_id: str) -> KnowledgeRecord | None:
            return next((item for item in records if item.version_id == version_id), None)

    class StoreWithCycle:
        @contextmanager
        def read_snapshot(self) -> Iterator[SnapshotWithCycle]:
            yield SnapshotWithCycle()

    embedding = ExplicitEmbedding()
    with pytest.raises(KnowledgeIndexError, match="graph is invalid"):
        build_and_activate_knowledge_index(
            StoreWithCycle(),  # type: ignore[arg-type]
            _settings(project_tmp),
            embedding,
            max_records=32,
            evaluated_at=NOW,
            requirement_context_resolver=None,
        )
    assert not embedding.requests


def test_projection_uses_one_materialized_store_snapshot(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    _write(store, _corpus())

    class RevisingEmbedding(ExplicitEmbedding):
        def __call__(self, request: IndexEmbeddingRequest) -> tuple[tuple[float, ...], ...]:
            current = store.get_current("concept-1")
            activity = store.get_current("activity-1")
            assert current is not None and activity is not None
            payload = ConceptPayload(
                concept=cast(ConceptPayload, current.payload).concept.model_copy(
                    update={
                        "preferred_label": "new label after snapshot",
                        "version_id": "concept-reference-v2",
                    }
                )
            )
            revised = _record(
                payload,
                version_id="concept-1-v2",
                revision_number=2,
                revision_of=current.version_id,
                created_at=NOW + timedelta(seconds=1),
            )
            assert isinstance(activity.payload, ProvenanceActivityPayload)
            activity_revision = _record(
                activity.payload.model_copy(update={"input_version_ids": ("concept-1-v2",)}),
                version_id="activity-1-v2",
                revision_number=2,
                revision_of=activity.version_id,
                created_at=NOW + timedelta(seconds=1),
            )
            store.create_versions(
                (revised, activity_revision),
                actor_id="curator-1",
                idempotency_key="revise-during-embedding",
                expected_heads={
                    "concept-1": current.version_id,
                    "activity-1": activity.version_id,
                },
            )
            return super().__call__(request)

    built = build_and_activate_knowledge_index(
        store,
        _settings(project_tmp),
        RevisingEmbedding(),
        max_records=32,
        evaluated_at=NOW,
        requirement_context_resolver=None,
    )
    text = built.snapshot.records[0].searchable_text
    assert "blue shoulder insignia" in text
    assert "new label after snapshot" not in text
    assert store.get_current("concept-1").version_id == "concept-1-v2"  # type: ignore[union-attr]


def test_invalid_embedding_output_never_publishes_or_returns_an_active_index(
    project_root: Path,
    project_tmp: Path,
) -> None:
    store = _store(project_root, project_tmp)
    _write(store, _corpus())

    class WrongDimensionEmbedding:
        def __call__(self, request: IndexEmbeddingRequest) -> tuple[tuple[float, ...], ...]:
            del request
            return ((1.0, 0.0),)

    settings = _settings(project_tmp)
    with pytest.raises(KnowledgeIndexError, match="dimension"):
        build_and_activate_knowledge_index(
            store,
            settings,
            WrongDimensionEmbedding(),
            max_records=32,
            evaluated_at=NOW,
            requirement_context_resolver=None,
        )
    assert not settings.snapshot_path.exists()
