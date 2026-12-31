"""Authoritative knowledge-store projection and deterministic gate tests."""

from __future__ import annotations

import asyncio
import hashlib
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest
from pydantic import ValidationError

import image_correction.knowledge_index as knowledge_index
import image_correction.knowledge_production as knowledge_production
import image_correction.reference_retrieval as reference_retrieval
from image_correction.config import RuntimeSettings, resolve_runtime_settings
from image_correction.contracts import CorrectionRequestV06
from image_correction.knowledge_api import (
    BundleFreezeRequest,
    IndexStatus,
    KnowledgeApiError,
    KnowledgeProductionService,
    RetrievalRequest,
)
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
    ActivatedKnowledgeIndex,
    IndexEmbeddingRequest,
    KnowledgeIndexError,
    PreparedKnowledgeIndex,
    RequirementApplicabilityContext,
)
from image_correction.knowledge_runtime import (
    ExternalEmbeddingRuntime,
    KnowledgeRuntimeConfigurationError,
    assemble_knowledge_runtime_settings,
)
from image_correction.knowledge_store import (
    KnowledgeConflictError,
    KnowledgeStore,
    KnowledgeStoreLimits,
)
from image_correction.openai_embeddings import (
    AsyncOpenAIEmbeddingClient,
    EmbeddingBatchResult,
    OpenAIEmbeddingConfig,
    OpenAIEmbeddingError,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.reference_pipeline import bind_schema_06_request
from image_correction.reference_retrieval import (
    HybridReferenceRetriever,
    HybridRetrievalError,
    HybridRetrievalSettings,
)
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
    RequirementLedger,
)
from image_correction.wait_limits import SQLITE_COUNT_LIMIT_MAX
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.support.embedding_service_profile import managed_knowledge_dev_payload
from tests.support.model_ledger_fixtures import annotated_model_ledger
from tests.support.store_transfer import (
    LabelledStoreProductionService as ConcreteKnowledgeProductionService,
)
from tests.support.store_transfer import (
    build_test_index as build_and_activate_knowledge_index,
)
from tests.support.store_transfer import (
    fixture_store_policy,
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
    roles: tuple[ReferenceRole, ...] = (ReferenceRole.COMPONENT_EVIDENCE,),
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
                roles=roles,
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
            scan_page_rows=64,
            scan_page_bytes=1048576,
            scan_timeout_seconds=30.0,
            max_read_connections=3,
            max_write_connections=2,
            sqlite_policy=TEST_SQLITE_POLICY,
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
        text_projection="canonical_json_v1",
        lexical_form="unicode61_v1",
        lexical_column_weights={"exact": 1.0},
        rights_class_uses={},
        dense_backend="exact_cosine",
        fusion_algorithm="weighted_sum_v1",
        lexical_weight=0.25,
        dense_weight=0.75,
        candidate_limit=12,
        per_requirement_limit=3,
        max_query_characters=512,
        sqlite_timeout_seconds=0.75,
        sqlite_policy=TEST_SQLITE_POLICY,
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
    return annotated_model_ledger(envelope).requirements[0]


def _ledger() -> RequirementLedger:
    envelope = build_prompt_envelope(
        prompt_id="original",
        role=PromptRole.ORIGINAL,
        raw_content="identity:blue shoulder insignia",
        declared_format=PromptFormat.TAGS,
    )
    return annotated_model_ledger(envelope)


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
        def list_current(
            self, limit: int, *, require_complete: bool
        ) -> tuple[KnowledgeRecord, ...]:
            assert limit == 32
            assert require_complete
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


class _ProductionEmbedding:
    def __init__(
        self,
        *,
        delay_seconds: float = 0.0,
        vector: tuple[float, float, float] = (1.0, 0.0, 0.0),
    ) -> None:
        self.delay_seconds = delay_seconds
        self.vector = vector
        self.input_kinds: list[str] = []
        self.batch_sizes: list[int] = []
        self.inputs: list[tuple[str, ...]] = []
        self.active = 0
        self.max_active = 0
        self.closed = False

    @property
    def supports_bounded_cancellation(self) -> bool:
        return True

    async def embed(
        self,
        input_texts: tuple[str, ...],
        *,
        input_kind: str,
    ) -> EmbeddingBatchResult:
        self.input_kinds.append(input_kind)
        self.batch_sizes.append(len(input_texts))
        self.inputs.append(tuple(input_texts))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.delay_seconds:
                await asyncio.sleep(self.delay_seconds)
            return EmbeddingBatchResult(
                model="Qwen/Qwen3-Embedding-0.6B",
                dimensions=3,
                vectors=tuple(self.vector for _ in input_texts),
                response_sha256="e" * 64,
                prompt_tokens=len(input_texts),
            )
        finally:
            self.active -= 1

    async def close(self) -> None:
        self.closed = True


class _FailingProductionEmbedding(_ProductionEmbedding):
    async def embed(
        self,
        input_texts: tuple[str, ...],
        *,
        input_kind: str,
    ) -> EmbeddingBatchResult:
        del input_texts, input_kind
        raise RuntimeError("test-owned embedding failure")


class _SlowCancellingProductionEmbedding(_ProductionEmbedding):
    def __init__(self, *, cleanup_seconds: float, fail_close: bool = False) -> None:
        super().__init__()
        self.cleanup_seconds = cleanup_seconds
        self.fail_close = fail_close
        self.started = asyncio.Event()

    async def embed(
        self,
        input_texts: tuple[str, ...],
        *,
        input_kind: str,
    ) -> EmbeddingBatchResult:
        del input_texts, input_kind
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await asyncio.sleep(self.cleanup_seconds)
            raise
        finally:
            self.active -= 1

    async def close(self) -> None:
        assert self.active == 0
        self.closed = True
        if self.fail_close:
            raise RuntimeError("test-owned close failure")


def _production_runtime(
    project_root: Path,
    project_tmp: Path,
    *,
    max_batch_inputs: int | None = None,
    max_concurrent_requests: int | None = None,
    max_queue_requests: int | None = None,
    close_timeout_seconds: float | None = None,
    build_timeout_seconds: float | None = None,
    max_read_records: int | None = None,
    max_snapshot_file_bytes: int | None = None,
    sqlite_timeout_seconds: float | None = None,
    public_request_timeout_ms: int | None = None,
):
    # The managed knowledge embedding the dev profile carried before decision 426.
    payload = managed_knowledge_dev_payload(project_root)
    knowledge = payload["knowledge"]
    assert isinstance(knowledge, dict)
    embedding = knowledge["embedding"]
    assert isinstance(embedding, dict)
    embedding["dimensions"] = 3
    if max_batch_inputs is not None:
        embedding["max_batch_inputs"] = max_batch_inputs
    if max_concurrent_requests is not None:
        embedding["max_concurrent_requests"] = max_concurrent_requests
    if max_queue_requests is not None:
        embedding["max_queue_requests"] = max_queue_requests
    if close_timeout_seconds is not None:
        embedding["close_timeout_seconds"] = close_timeout_seconds
    if build_timeout_seconds is not None:
        knowledge["index"]["build_timeout_seconds"] = build_timeout_seconds
    if max_read_records is not None:
        knowledge["store"]["max_read_records"] = max_read_records
        knowledge["api"]["record_scan_limit"] = max_read_records
    if max_snapshot_file_bytes is not None:
        knowledge["index"]["max_snapshot_file_bytes"] = max_snapshot_file_bytes
    if sqlite_timeout_seconds is not None:
        knowledge["index"]["sqlite_timeout_seconds"] = sqlite_timeout_seconds
    if public_request_timeout_ms is not None:
        knowledge["api"]["public_request_timeout_ms"] = public_request_timeout_ms
    settings = RuntimeSettings.model_validate(payload)
    return assemble_knowledge_runtime_settings(resolve_runtime_settings(settings, project_tmp))


def test_index_projection_uses_profile_record_cap(
    project_root: Path, project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = _production_runtime(project_root, project_tmp, max_read_records=20_000)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus())
    prepare = knowledge_index.prepare_knowledge_index_build
    max_records = runtime.store_limits.max_read_records
    prototype = prepare(
        store, runtime.retrieval, max_records=max_records, evaluated_at=NOW
    ).documents[0]
    projected = tuple(replace(prototype, record_id=f"test-asset-{i}") for i in range(15_000))
    # Scale only the projection output so the test reaches the admission and request validators.
    monkeypatch.setattr(
        knowledge_index, "_project_snapshot_counted", lambda *a, **kw: (projected, 0)
    )

    prepared = prepare(store, runtime.retrieval, max_records=max_records, evaluated_at=NOW)
    assert prepared.documents == projected
    assert len(prepared.embedding_request.texts) == 15_000

    with pytest.raises(KnowledgeIndexError, match="exceeds its configured document bound"):
        prepare(store, runtime.retrieval, max_records=14_999, evaluated_at=NOW)


def test_index_record_cap_preserves_existing_corpus_ranking(
    project_root: Path, project_tmp: Path
) -> None:
    runtime = _production_runtime(project_root, project_tmp, max_read_records=20_000)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus(roles=(ReferenceRole.COMPONENT_EVIDENCE, ReferenceRole.ILLUSTRATION)))
    rankings = []
    for cap in (10_000, runtime.store_limits.max_read_records):
        built = build_and_activate_knowledge_index(
            store,
            runtime.retrieval,
            ExplicitEmbedding(),
            max_records=cap,
            evaluated_at=NOW,
            requirement_context_resolver=lambda _: _context(),
        )
        result = built.retriever.retrieve(_requirement(), (1.0, 0.0, 0.0))
        rankings.append(result.candidates)

    assert len(rankings[0]) == 2
    assert rankings[0] == rankings[1]


@pytest.mark.parametrize("value", [None, True, "20000", 0, -1, SQLITE_COUNT_LIMIT_MAX + 1])
def test_index_record_cap_refuses_missing_or_invalid_profile_value(
    project_root: Path, value: object
) -> None:
    payload = managed_knowledge_dev_payload(project_root)
    store = payload["knowledge"]["store"]
    if value is None:
        del store["max_read_records"]
    else:
        store["max_read_records"] = value

    with pytest.raises(ValidationError) as caught:
        RuntimeSettings.model_validate(payload)
    assert [error["loc"] for error in caught.value.errors()] == [
        ("knowledge", "store", "max_read_records")
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("artifact", ["database", "manifest"])
async def test_candidate_snapshot_applies_independent_file_budget(
    project_root: Path, project_tmp: Path, artifact: str
) -> None:
    budget = 12345
    runtime = _production_runtime(project_root, project_tmp, max_snapshot_file_bytes=budget)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding()
    )
    size = (
        service._required_candidate_database_size
        if artifact == "database"
        else service._required_candidate_manifest_size
    )
    field = f"candidate_{artifact}_size_bytes"
    try:
        service._state = service._state.model_copy(update={field: budget})
        assert size() == budget
        service._state = service._state.model_copy(update={field: budget + 1})
        with pytest.raises(KnowledgeApiError, match="candidate size is invalid"):
            size()
    finally:
        await service.close()


async def _wait_until_ready(service: KnowledgeProductionService) -> IndexStatus:
    for _ in range(200):
        status = await service.get_index_status()
        if status.state != "building":
            return status
        await asyncio.sleep(0.01)
    raise AssertionError("index build did not finish")


@pytest.mark.asyncio
async def test_curator_wire_requires_authority_on_the_concrete_backend(
    project_root: Path, project_tmp: Path
) -> None:
    from httpx import ASGITransport, AsyncClient

    from image_correction.knowledge_api import GatewayPrincipal, create_knowledge_app
    from tests.unit.test_knowledge_api import (
        FixedAuthorizer,
        _api_settings,
        _import_limits,
        _public_runtime,
    )

    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    app = create_knowledge_app(
        store=store,
        import_limits=_import_limits(),
        api_settings=_api_settings(
            enable_index=True, enable_retrieval=True, enable_bundles=True, max_request_bytes=100_000
        ),
        public_runtime=_public_runtime(production_enabled=True),
        record_scan_limit=17,
        authorizer=FixedAuthorizer(GatewayPrincipal("curator-1")),
        production_service=service,
    )
    ledger = _ledger()
    requirement = ledger.requirements[0]
    wire = {
        "requirementId": requirement.id,
        "query": requirement.text,
        "language": "en",
        "domain": "vietnamese_uniform",
        "limit": 2,
    }
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://fixture"
        ) as client:
            idle = await client.post("/knowledge-v1/retrieval", json=wire)
            assert idle.status_code == 409 and idle.json()["error"]["code"] == "index_not_active"
            await service.start_index_build(actor_id="curator-1", idempotency_key="build")
            ready = await _wait_until_ready(service)
            assert ready.state == "ready" and ready.build_id is not None
            await service.activate_index(
                build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
            )
            unbound = await client.post("/knowledge-v1/retrieval", json=wire)
            assert unbound.status_code == 422
            assert unbound.json()["error"]["code"] == "trusted_retrieval_context_required"

            # Even a genuine result from internal retrieval is not a public freeze credential.
            trusted = RetrievalRequest.model_validate(
                {**wire, "ledger": ledger, "applicabilityContext": _context()}
            )
            result = await service.retrieve(trusted)
            assert result.candidates[0].binding.decision is BindingDecision.ACCEPTED
            response = await client.post(
                "/knowledge-v1/bundles",
                json={
                    "mapping_version": "curator-mapping-v1",
                    "retrieval_result": result.model_dump(mode="json"),
                    "selected_record_ids": [result.candidates[0].record_id],
                },
                headers={"Idempotency-Key": "unbound-freeze"},
            )
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "invalid_request"
            unbound_freeze = await client.post(
                "/knowledge-v1/bundles",
                json={
                    "mapping_version": "curator-mapping-v2",
                    "retrieval_receipt": "a" * 32,
                    "selected_record_ids": [result.candidates[0].record_id],
                },
                headers={"Idempotency-Key": "unbound-freeze"},
            )
            assert unbound_freeze.status_code == 422
            assert unbound_freeze.json()["error"]["code"] == "trusted_bundle_context_required"
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_production_catalogue_includes_exact_indexed_membership_beyond_the_read_window(
    project_root: Path, project_tmp: Path
) -> None:
    from image_correction.concept_catalog import build_concept_catalogue
    from tests.unit.test_knowledge_store import publisher_record

    runtime = _production_runtime(project_root, project_tmp, max_read_records=25)
    runtime = replace(
        runtime,
        store_limits=runtime.store_limits.model_copy(update={"scan_page_rows": 3}),
        retrieval=runtime.retrieval.model_copy(update={"text_projection": "semantic_text_v3"}),
    )
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    fillers = [publisher_record(f"a-{index:02}", f"zz-{index:02}") for index in range(25)]
    corpus = _corpus()
    records = (*fillers, *corpus)
    store.create_versions(
        records,
        actor_id="curator",
        idempotency_key="paged-catalogue",
        expected_heads=dict.fromkeys(record.record_id for record in records),
    )
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    try:
        await service.start_index_build(actor_id="curator", idempotency_key="paged-index")
        ready = await _wait_until_ready(service)
        assert ready.state == "ready"
        await service.activate_index(
            build_id=ready.build_id, actor_id="curator", expected_etag=ready.etag
        )
        key = await service.catalogue_key()
        assert key is not None
        catalogue = await service.load_concept_catalogue(key)
        assert [(concept.concept_id, concept.asset_ids) for concept in catalogue.concepts] == [
            ("concept-1", ("asset-1",))
        ]
        asset = next(
            record.payload.asset for record in corpus if isinstance(record.payload, AssetPayload)
        )
        legacy = build_concept_catalogue(
            corpus,
            text_projection="semantic_text_v3",
            evaluated_at=NOW,
            rights_class_uses=runtime.retrieval.rights_class_uses,
            indexed_assets={(asset.asset_id, asset.version_id, asset.sha256)},
        )
        assert catalogue.sha256 == legacy.sha256

        rights = next(
            record for record in corpus if isinstance(record.payload, RightsPolicyPayload)
        )
        assert isinstance(rights.payload, RightsPolicyPayload)
        denied = rights.payload.rights_policy.model_copy(
            update={
                "version_id": "rights-ref-v2",
                "permissions": {RightsAction.INDEX_TEXT: RightsDecision.DENIED},
            }
        )
        store.create_version(
            _record(
                RightsPolicyPayload(rights_policy=denied),
                domain=rights.domain,
                version_id="rights-v2",
                revision_number=2,
                revision_of=rights.version_id,
            ),
            actor_id="curator",
            idempotency_key="revoke-later-page",
            expected_version_id=rights.version_id,
        )
        new_key = await service.catalogue_key()
        assert new_key is not None and new_key != key
        withdrawn = await service.load_concept_catalogue(new_key)
        assert not withdrawn.concepts
        assert withdrawn.coverage is not None
        assert withdrawn.coverage.excluded_by_reason == {"text_rights_unavailable": 1}
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_concrete_production_service_build_activate_retrieve_bundle_and_restart(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )

    started = await service.start_index_build(actor_id="curator-1", idempotency_key="build-once")
    replayed = await service.start_index_build(actor_id="curator-1", idempotency_key="build-once")
    assert started.state == replayed.state == "building"
    ready = await _wait_until_ready(service)
    assert ready.state == "ready"
    activated = await service.activate_index(
        build_id=ready.build_id,
        actor_id="curator-1",
        expected_etag=ready.etag,
    )
    assert activated.active_revision is not None

    ledger = _ledger()
    requirement = ledger.requirements[0]
    retrieval_request = RetrievalRequest(
        requirementId=requirement.id,
        query=requirement.text,
        language="en",
        domain="vietnamese_uniform",
        limit=2,
        ledger=ledger,
        applicabilityContext=_context(),
    )
    result = await service.retrieve(retrieval_request)
    assert result.candidates[0].binding.decision is BindingDecision.ACCEPTED
    freeze = BundleFreezeRequest(
        mapping_version="curator-mapping-v1",
        retrieval_result=result,
        selected_record_ids=(result.candidates[0].record_id,),
        retrieval_request=retrieval_request,
        ledger=ledger,
    )
    bundle = await service.freeze_bundle(
        freeze,
        actor_id="curator-1",
        idempotency_key="freeze-once",
    )
    replayed_bundle = await service.freeze_bundle(
        freeze,
        actor_id="curator-1",
        idempotency_key="freeze-once",
    )
    assert bundle == replayed_bundle
    assert bundle.status.value == "ready"
    bundle.assert_integrity()
    prompt = "identity:blue shoulder insignia"
    correction_request = CorrectionRequestV06.model_validate(
        {
            "schema_version": "0.6",
            "request_id": "request-with-production-bundle",
            "original_prompt": prompt,
            "enhanced_prompt": None,
            "source_image_id": "image-1",
            "source_sha256": "f" * 64,
            "source_size": {"width": 512, "height": 512},
            "user_selections": {},
            "explicit_reference_ids": ("asset-1",),
            "policy": {"max_reference_images": 8, "allow_cloud": False},
            "provider_profile_id": "dev",
            "output_dir": "runs/request-with-production-bundle",
            "upstream_metadata": {"generator": "test"},
            "prompt_evidence": {
                "original": {
                    "prompt_id": "original",
                    "role": "original",
                    "sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                    "content_type": "text/plain",
                    "declared_format": "tags",
                    "detected_format": "tags",
                    "parse_status": "parsed",
                    "parser_name": "image_correction.safe_prompt_parser",
                    "parser_revision": "prompt-envelope-v1",
                    "source_locator_count": 1,
                }
            },
            "reference_bundle": {
                "bundle_id": bundle.bundle_id,
                "snapshot_id": bundle.snapshot_id,
                "sha256": bundle.bundle_sha256,
                "knowledge_contract": "knowledge-v1",
                "frozen": True,
            },
        }
    )
    bound = bind_schema_06_request(
        correction_request,
        bundle,
        cloud_editor=False,
        evaluated_at=NOW,
        transfer_reader_policy=fixture_store_policy(),
    )
    assert bound.bundle_id == bundle.bundle_id
    assert bound.editor_references[0].reference_asset_id == "asset-1"
    await service.close()

    restarted_embedding = _ProductionEmbedding()
    restarted = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=restarted_embedding,
        now=lambda: NOW,
    )
    restart_status = await restarted.get_index_status()
    assert restart_status.active_revision == activated.active_revision
    assert await restarted.get_bundle(bundle.bundle_id) == bundle
    assert (await restarted.retrieve(retrieval_request)).snapshot_id == result.snapshot_id
    await restarted.close()
    assert embedding.input_kinds == ["document", "query", "query"]
    assert embedding.closed is True
    assert restarted_embedding.closed is True


@pytest.mark.asyncio
async def test_production_build_idempotency_and_activation_conflicts_are_explicit(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
    )

    started = await service.start_index_build(actor_id="curator-1", idempotency_key="same-key")
    with pytest.raises(KnowledgeApiError) as actor_conflict:
        await service.start_index_build(actor_id="curator-2", idempotency_key="same-key")
    with pytest.raises(KnowledgeApiError) as concurrent_build:
        await service.start_index_build(actor_id="curator-1", idempotency_key="another-key")
    assert actor_conflict.value.code == "idempotency_conflict"
    assert concurrent_build.value.code == "index_build_in_progress"

    ready = await _wait_until_ready(service)
    with pytest.raises(KnowledgeApiError) as pending_candidate:
        await service.start_index_build(actor_id="curator-1", idempotency_key="another-key")
    assert pending_candidate.value.code == "index_candidate_pending"
    assert ready.build_id == started.build_id

    with pytest.raises(KnowledgeApiError) as stale_etag:
        await service.activate_index(
            build_id=ready.build_id,
            actor_id="curator-1",
            expected_etag='"stale"',
        )
    assert stale_etag.value.code == "index_etag_mismatch"
    await service.activate_index(
        build_id=ready.build_id,
        actor_id="curator-1",
        expected_etag=ready.etag,
    )
    await service.close()

    with pytest.raises(KnowledgeApiError) as closed_service:
        await service.start_index_build(actor_id="curator-1", idempotency_key="after-close")
    assert closed_service.value.code == "production_service_closed"
    with pytest.raises(KnowledgeApiError) as closed_activation:
        await service.activate_index(
            build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
        )
    assert closed_activation.value.code == "production_service_closed"


@pytest.mark.asyncio
async def test_concrete_production_retrieval_requests_overlap(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus(roles=tuple(ReferenceRole)))
    embedding = _ProductionEmbedding(delay_seconds=0.03)
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="build")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id,
        actor_id="curator-1",
        expected_etag=ready.etag,
    )
    ledger = _ledger()
    request = RetrievalRequest(
        requirementId=ledger.requirements[0].id,
        query=ledger.requirements[0].text,
        language="en",
        domain="vietnamese_uniform",
        limit=1,
        ledger=ledger,
        applicabilityContext=_context(),
    )

    lexical_barrier = threading.Barrier(2)
    ranking_barrier = threading.Barrier(2)
    original_lexical = HybridReferenceRetriever._lexical_scores_cancellable
    original_cosine = reference_retrieval._cosine_from_dot
    ranking_threads: set[int] = set()

    def unexpected_activation(self: HybridReferenceRetriever, snapshot: object) -> None:
        pytest.fail("request must reuse the activated snapshot")

    def synchronized_lexical(
        self: HybridReferenceRetriever,
        snapshot: reference_retrieval._ActiveRetrieval,
        query_text: str,
        cancellation: threading.Event,
        deadline_monotonic: float,
    ) -> dict[str, float]:
        result = original_lexical(
            self,
            snapshot,
            query_text,
            cancellation,
            deadline_monotonic,
        )
        lexical_barrier.wait(timeout=1.0)
        return result

    def observed_cosine(numerator: float, denominator: float) -> float:
        thread_id = threading.get_ident()
        if thread_id not in ranking_threads:
            ranking_threads.add(thread_id)
            ranking_barrier.wait(timeout=1.0)
        return original_cosine(numerator, denominator)

    monkeypatch.setattr(
        HybridReferenceRetriever,
        "_lexical_scores_cancellable",
        synchronized_lexical,
    )
    monkeypatch.setattr(reference_retrieval, "_cosine_from_dot", observed_cosine)
    monkeypatch.setattr(HybridReferenceRetriever, "activate", unexpected_activation)
    changed = request.model_copy(
        update={
            "applicability_context": _context().model_copy(update={"target_entity_id": "other"})
        }
    )
    first, second = await asyncio.gather(service.retrieve(request), service.retrieve(changed))

    assert first.snapshot_id == second.snapshot_id
    assert first.candidates[0].record_id == second.candidates[0].record_id
    assert first.candidates[0].candidate.target_entity_id == _context().target_entity_id
    assert second.candidates[0].candidate.target_entity_id == "other"
    assert embedding.max_active == 2
    assert len(ranking_threads) == 2
    assert threading.get_ident() not in ranking_threads
    await service.close()


@pytest.mark.asyncio
async def test_public_retrieval_deadline_is_independent_of_the_loop_clock_origin(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _production_runtime(project_root, project_tmp, public_request_timeout_ms=30_000)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="clock-build")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id,
        actor_id="curator-1",
        expected_etag=ready.etag,
    )
    loop = asyncio.get_running_loop()
    real_time = loop.time
    monkeypatch.setattr(loop, "time", lambda: real_time() + 1_000_000.0)
    ledger = _ledger()
    result = await service.retrieve(
        RetrievalRequest(
            requirementId=ledger.requirements[0].id,
            query=ledger.requirements[0].text,
            language="en",
            domain="vietnamese_uniform",
            limit=1,
            ledger=ledger,
            applicabilityContext=_context(),
        )
    )
    assert result.snapshot_id
    monkeypatch.undo()
    await service.close()


@pytest.mark.asyncio
async def test_public_retrieval_deadline_includes_embedding_work(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(
        project_root,
        project_tmp,
        public_request_timeout_ms=100,
    )
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="deadline-build")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id,
        actor_id="curator-1",
        expected_etag=ready.etag,
    )
    embedding.delay_seconds = 0.25
    ledger = _ledger()
    started = asyncio.get_running_loop().time()
    with pytest.raises(KnowledgeApiError) as error:
        await service.retrieve(
            RetrievalRequest(
                requirementId=ledger.requirements[0].id,
                query=ledger.requirements[0].text,
                language="en",
                domain="vietnamese_uniform",
                limit=1,
                ledger=ledger,
                applicabilityContext=_context(),
            )
        )
    elapsed = asyncio.get_running_loop().time() - started

    assert error.value.code == "retrieval_timeout"
    assert elapsed < 0.2
    assert embedding.active == 0
    await service.close()


@pytest.mark.asyncio
async def test_dense_ranking_deadline_preserves_timeout_api_semantics(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _production_runtime(
        project_root,
        project_tmp,
        public_request_timeout_ms=100,
    )
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="ranking-deadline")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id,
        actor_id="curator-1",
        expected_etag=ready.etag,
    )
    original_cosine = reference_retrieval._cosine_from_dot

    def slow_cosine(numerator: float, denominator: float) -> float:
        threading.Event().wait(timeout=0.12)
        return original_cosine(numerator, denominator)

    monkeypatch.setattr(reference_retrieval, "_cosine_from_dot", slow_cosine)
    ledger = _ledger()
    with pytest.raises(KnowledgeApiError) as error:
        await service.retrieve(
            RetrievalRequest(
                requirementId=ledger.requirements[0].id,
                query=ledger.requirements[0].text,
                language="en",
                domain="vietnamese_uniform",
                limit=1,
                ledger=ledger,
                applicabilityContext=_context(),
            )
        )

    assert error.value.status_code == 504
    assert error.value.code == "retrieval_timeout"
    await service.close()


@pytest.mark.asyncio
async def test_external_embedding_queue_and_transport_share_one_deadline() -> None:
    config = OpenAIEmbeddingConfig(
        protocol="openai_embeddings",
        protocol_revision="openai-3.13.0",
        endpoint_route="/embeddings",
        base_url="https://embedding.internal.example:8443/v1",
        model="reviewed-embedding-model",
        dimensions=3,
        encoding_format="float",
        max_batch_size=2,
        max_concurrent_requests=2,
        request_timeout_seconds=0.03,
        max_input_characters=64,
        max_response_bytes=4_096,
        transport_retries=0,
        backend_extension_policy="forbid",
    )
    settings = ExternalEmbeddingRuntime(
        config=config,
        project_root=Path.cwd().resolve(),
        instruction="Represent the query for retrieval:",
        credential_configured_path=".secrets/test.key",
        capability_evidence_path=Path("unused-test-evidence.json"),
        capability_evidence_sha256="a" * 64,
        backend_revision="test-revision",
        close_timeout_seconds=0.1,
        max_queue_requests=2,
        max_total_characters=128,
        family="qwen3_embedding",
        prompt_owner="client",
    )

    class SlowClient:
        async def embed(self, _: tuple[str, ...]) -> EmbeddingBatchResult:
            await asyncio.sleep(1.0)
            raise AssertionError("deadline did not cancel external transport")

        async def close(self) -> None:
            return None

    slow_client = cast(AsyncOpenAIEmbeddingClient, SlowClient())
    runtime = knowledge_production._ExternalEmbeddingRuntime(
        settings,
        settings.instruction,
        lambda: slow_client,
        supports_bounded_cancellation=True,
    )
    started = asyncio.get_running_loop().time()
    results = await asyncio.gather(
        runtime.embed(("one",), input_kind="document"),
        runtime.embed(("two",), input_kind="document"),
        runtime.embed(("three",), input_kind="document"),
        return_exceptions=True,
    )
    elapsed = asyncio.get_running_loop().time() - started

    assert elapsed < 0.08
    assert all(
        isinstance(item, KnowledgeApiError) and item.code == "embedding_timeout" for item in results
    )
    await runtime.close()


@pytest.mark.asyncio
async def test_external_close_timeout_waits_for_owned_transport_exit() -> None:
    config = OpenAIEmbeddingConfig(
        protocol="openai_embeddings",
        protocol_revision="openai-3.13.0",
        endpoint_route="/embeddings",
        base_url="https://embedding.internal.example:8443/v1",
        model="reviewed-embedding-model",
        dimensions=3,
        encoding_format="float",
        max_batch_size=2,
        max_concurrent_requests=2,
        request_timeout_seconds=0.02,
        max_input_characters=64,
        max_response_bytes=4_096,
        transport_retries=0,
        backend_extension_policy="forbid",
    )
    settings = ExternalEmbeddingRuntime(
        config=config,
        project_root=Path.cwd().resolve(),
        instruction="Represent the query for retrieval:",
        credential_configured_path=".secrets/test.key",
        capability_evidence_path=Path("unused-test-evidence.json"),
        capability_evidence_sha256="a" * 64,
        backend_revision="test-revision",
        close_timeout_seconds=0.01,
        max_queue_requests=2,
        max_total_characters=128,
        family="qwen3_embedding",
        prompt_owner="client",
    )
    release = asyncio.Event()
    transport_cancelled = asyncio.Event()
    transport_finished = asyncio.Event()
    close_timeout_started = asyncio.Event()

    class ReleaseControlledTransport:
        closed = False

        async def create_embeddings(self, **_: object) -> object:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                transport_cancelled.set()
                await release.wait()
            transport_finished.set()
            return {
                "object": "list",
                "model": config.model,
                "data": [{"object": "embedding", "index": 0, "embedding": [1.0, 0.0, 0.0]}],
            }

        async def close(self) -> None:
            self.closed = True

    transport = ReleaseControlledTransport()
    client = AsyncOpenAIEmbeddingClient(
        config,
        lambda: "dummy-test-secret",
        transport=transport,
    )

    class ObservedExternalRuntime(knowledge_production._ExternalEmbeddingRuntime):
        async def _drain_close_task(self, close_task: asyncio.Task[None]) -> None:
            assert close_task.cancelling()
            assert not close_task.done()
            close_timeout_started.set()
            await super()._drain_close_task(close_task)

    runtime = ObservedExternalRuntime(
        settings,
        settings.instruction,
        lambda: client,
        supports_bounded_cancellation=True,
    )
    runtime._client = client
    with pytest.raises(OpenAIEmbeddingError) as request_error:
        await client.embed(("one",))
    assert request_error.value.code == "embedding_timeout"
    await asyncio.wait_for(transport_cancelled.wait(), timeout=1.0)
    assert transport_cancelled.is_set()
    assert client._detached_operations

    closing = asyncio.create_task(runtime.close())
    await asyncio.wait_for(close_timeout_started.wait(), timeout=1.0)
    assert client._close_task is not None
    assert not closing.done()
    assert not transport_finished.is_set()
    assert client._detached_operations

    release.set()
    with pytest.raises(KnowledgeApiError) as close_error:
        await closing
    assert close_error.value.code == "embedding_close_timeout"
    assert transport_finished.is_set()
    assert not client._detached_operations
    assert client._close_task is not None and client._close_task.done()
    assert runtime._close_task is not None and runtime._close_task.done()
    assert transport.closed is True


@pytest.mark.asyncio
async def test_concrete_production_build_failure_is_durable_and_never_activates(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = _FailingProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )

    await service.start_index_build(actor_id="curator-1", idempotency_key="failing-build")
    failed = await _wait_until_ready(service)

    assert failed.state == "failed"
    assert failed.failure_code == "index_build_failed"
    assert failed.active_revision is None
    assert not runtime.retrieval.snapshot_path.exists()
    await service.close()


@pytest.mark.asyncio
async def test_concrete_build_chunks_larger_corpus_with_bounded_ordered_dispatch(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(
        project_root,
        project_tmp,
        max_batch_inputs=2,
        max_concurrent_requests=2,
        max_queue_requests=2,
    )
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(
        store,
        _corpus(
            roles=(
                ReferenceRole.COMPONENT_EVIDENCE,
                ReferenceRole.IDENTITY_REFERENCE,
                ReferenceRole.PLACEMENT_GUIDE,
            )
        ),
    )

    class OrderedChunkEmbedding(_ProductionEmbedding):
        async def embed(
            self,
            input_texts: tuple[str, ...],
            *,
            input_kind: str,
        ) -> EmbeddingBatchResult:
            call_index = len(self.batch_sizes) + 1
            self.batch_sizes.append(len(input_texts))
            self.inputs.append(tuple(input_texts))
            self.input_kinds.append(input_kind)
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            try:
                await asyncio.sleep(0.03 if call_index == 1 else 0.005)
                return EmbeddingBatchResult(
                    model="Qwen/Qwen3-Embedding-0.6B",
                    dimensions=3,
                    vectors=tuple(
                        (float(call_index), float(index), 0.0)
                        for index, _ in enumerate(input_texts)
                    ),
                    response_sha256="e" * 64,
                    prompt_tokens=len(input_texts),
                )
            finally:
                self.active -= 1

    embedding = OrderedChunkEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="chunked-build")
    ready = await _wait_until_ready(service)
    assert ready.state == "ready"
    await service.activate_index(
        build_id=ready.build_id,
        actor_id="curator-1",
        expected_etag=ready.etag,
    )

    assert embedding.batch_sizes == [2, 1]
    assert embedding.max_active == 2
    assert service._active is not None
    assert [record.vector[0] for record in service._active.snapshot.records] == [1.0, 1.0, 2.0]
    await service.close()


@pytest.mark.asyncio
async def test_close_cancels_build_and_drains_embedding_within_configured_bound(
    project_root: Path,
    project_tmp: Path,
) -> None:
    cleanup_started = asyncio.Event()
    release_cleanup = asyncio.Event()

    class CoordinatedEmbedding(_SlowCancellingProductionEmbedding):
        async def embed(
            self, input_texts: tuple[str, ...], *, input_kind: str
        ) -> EmbeddingBatchResult:
            del input_texts, input_kind
            self.active += 1
            self.started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cleanup_started.set()
                await release_cleanup.wait()
                raise
            finally:
                self.active -= 1

    runtime = _production_runtime(
        project_root,
        project_tmp,
        close_timeout_seconds=1.0,
    )
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = CoordinatedEmbedding(cleanup_seconds=0.0)
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="slow-build")
    await asyncio.wait_for(embedding.started.wait(), timeout=5.0)

    close_started_at = asyncio.get_running_loop().time()
    close_task = asyncio.create_task(service.close())
    try:
        await asyncio.wait_for(cleanup_started.wait(), timeout=5.0)
        assert not close_task.done()
    finally:
        release_cleanup.set()
    await asyncio.wait_for(close_task, timeout=5.0)
    # Allow fixed scheduler slack while retaining the configured 1 s close contract.
    assert asyncio.get_running_loop().time() - close_started_at <= 1.0 + 0.5

    assert embedding.active == 0
    assert embedding.closed is True
    assert service._build_task is not None and service._build_task.done()
    assert (await service.get_index_status()).failure_code == "index_build_cancelled"


@pytest.mark.asyncio
async def test_index_projection_keeps_event_loop_responsive_and_reaps_worker(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _production_runtime(
        project_root,
        project_tmp,
        max_read_records=64,
        sqlite_timeout_seconds=0.125,
    )
    assert runtime.store_limits.max_read_records == 64
    assert runtime.retrieval.sqlite_timeout_seconds == 0.125
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    entered = threading.Event()
    release = threading.Event()
    original_prepare = knowledge_production.prepare_knowledge_index_build

    def held_prepare(
        owned_store: KnowledgeStore,
        settings: HybridRetrievalSettings,
        *,
        max_records: int,
        evaluated_at: datetime,
    ) -> PreparedKnowledgeIndex:
        entered.set()
        if not release.wait(timeout=2.0):
            raise AssertionError("test projection was not released")
        return original_prepare(
            owned_store,
            settings,
            max_records=max_records,
            evaluated_at=evaluated_at,
        )

    monkeypatch.setattr(knowledge_production, "prepare_knowledge_index_build", held_prepare)
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
    )
    fallback_release = threading.Timer(2.0, release.set)
    fallback_release.start()
    try:
        await service.start_index_build(actor_id="curator-1", idempotency_key="held-projection")
        async with asyncio.timeout(0.5):
            while not entered.is_set():
                await asyncio.sleep(0.005)
        assert not release.is_set()
        assert (await asyncio.wait_for(service.get_index_status(), timeout=0.1)).state == "building"
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.Event().wait(), timeout=0.02)
        assert not release.is_set()
    finally:
        release.set()
        fallback_release.cancel()
    ready = await _wait_until_ready(service)
    assert ready.state == "ready"
    assert not any(
        thread.name.startswith("knowledge-index-build") for thread in threading.enumerate()
    )
    await service.close()


@pytest.mark.asyncio
async def test_index_projection_close_retains_worker_then_skips_embedding(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _production_runtime(
        project_root,
        project_tmp,
        close_timeout_seconds=0.05,
    )
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = _ProductionEmbedding()
    entered = threading.Event()
    release = threading.Event()
    original_prepare = knowledge_production.prepare_knowledge_index_build

    def held_prepare(
        owned_store: KnowledgeStore,
        settings: HybridRetrievalSettings,
        *,
        max_records: int,
        evaluated_at: datetime,
    ) -> PreparedKnowledgeIndex:
        entered.set()
        if not release.wait(timeout=2.0):
            raise AssertionError("test projection was not released")
        return original_prepare(
            owned_store,
            settings,
            max_records=max_records,
            evaluated_at=evaluated_at,
        )

    monkeypatch.setattr(knowledge_production, "prepare_knowledge_index_build", held_prepare)
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    fallback_release = threading.Timer(2.0, release.set)
    fallback_release.start()
    try:
        await service.start_index_build(actor_id="curator-1", idempotency_key="cancel-projection")
        async with asyncio.timeout(0.5):
            while not entered.is_set():
                await asyncio.sleep(0.005)
        with pytest.raises(KnowledgeApiError) as close_error:
            await service.close()
        assert close_error.value.code == "production_cancellation_contract_broken"
        assert not release.is_set()
        assert service._build_task is not None and not service._build_task.done()
    finally:
        release.set()
        fallback_release.cancel()
    assert service._build_task is not None
    await asyncio.wait_for(service._build_task, timeout=2.0)
    assert (await service.get_index_status()).state == "failed"
    assert embedding.input_kinds == []
    assert service._close_task is not None
    with pytest.raises(KnowledgeApiError, match="bounded cancellation"):
        await service._close_task
    assert service._active is None
    assert embedding.closed is True
    assert not any(
        thread.name.startswith("knowledge-index-build") for thread in threading.enumerate()
    )


@pytest.mark.asyncio
async def test_index_build_deadline_keeps_capacity_until_physical_worker_drains(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="build_timeout_seconds"):
        _production_runtime(project_root, project_tmp, build_timeout_seconds=0.0)
    runtime = _production_runtime(
        project_root,
        project_tmp,
        build_timeout_seconds=0.05,
    )
    assert runtime.build_timeout_seconds == 0.05
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = _ProductionEmbedding()
    entered = threading.Event()
    release = threading.Event()
    original_prepare = knowledge_production.prepare_knowledge_index_build

    def held_prepare(
        owned_store: KnowledgeStore,
        settings: HybridRetrievalSettings,
        *,
        max_records: int,
        evaluated_at: datetime,
    ) -> PreparedKnowledgeIndex:
        entered.set()
        if not release.wait(timeout=2.0):
            raise AssertionError("test projection was not released")
        return original_prepare(
            owned_store,
            settings,
            max_records=max_records,
            evaluated_at=evaluated_at,
        )

    monkeypatch.setattr(knowledge_production, "prepare_knowledge_index_build", held_prepare)
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    fallback_release = threading.Timer(2.0, release.set)
    fallback_release.start()
    try:
        await service.start_index_build(actor_id="curator-1", idempotency_key="timed-build")
        async with asyncio.timeout(0.5):
            while not entered.is_set():
                await asyncio.sleep(0.005)
        await asyncio.sleep(0.08)
        assert not release.is_set()
        assert (await service.get_index_status()).state == "building"
        assert service._build_task is not None and not service._build_task.done()
        with pytest.raises(KnowledgeApiError) as admission_error:
            await service.start_index_build(actor_id="curator-1", idempotency_key="next-build")
        assert admission_error.value.code == "index_build_in_progress"
    finally:
        release.set()
        fallback_release.cancel()
    failed = await _wait_until_ready(service)
    assert failed.state == "failed"
    assert failed.failure_code == "index_build_timeout"
    assert embedding.input_kinds == []
    assert not any(
        thread.name.startswith("knowledge-index-build") for thread in threading.enumerate()
    )
    await service.close()


@pytest.mark.asyncio
async def test_index_finalization_close_keeps_old_snapshot_and_cleans_owned_generation(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _production_runtime(
        project_root,
        project_tmp,
        close_timeout_seconds=0.05,
    )
    assert runtime.managed_embedding is not None
    assert runtime.managed_embedding.close_timeout_seconds == 0.05
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="old-index")
    old_ready = await _wait_until_ready(service)
    old_active = await service.activate_index(
        build_id=old_ready.build_id,
        actor_id="curator-1",
        expected_etag=old_ready.etag,
    )
    original_finalize = knowledge_production.finalize_knowledge_index_build
    entered = threading.Event()
    release = threading.Event()

    def held_finalize(
        prepared: PreparedKnowledgeIndex,
        settings: HybridRetrievalSettings,
        vectors: tuple[tuple[float, ...], ...],
        *,
        requirement_context_resolver: object,
    ) -> ActivatedKnowledgeIndex:
        built = original_finalize(
            prepared,
            settings,
            vectors,
            requirement_context_resolver=None,
        )
        entered.set()
        if not release.wait(timeout=2.0):
            raise AssertionError("test finalization was not released")
        return built

    monkeypatch.setattr(knowledge_production, "finalize_knowledge_index_build", held_finalize)
    fallback_release = threading.Timer(2.0, release.set)
    fallback_release.start()
    try:
        await service.start_index_build(actor_id="curator-1", idempotency_key="held-index")
        async with asyncio.timeout(0.5):
            while not entered.is_set():
                await asyncio.sleep(0.005)
        assert not release.is_set()
        assert (await asyncio.wait_for(service.get_index_status(), timeout=0.1)).state == "building"
        assert service._active is not None
        assert service._active.snapshot.descriptor.snapshot_id == old_active.active_revision
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.Event().wait(), timeout=0.02)
        with pytest.raises(KnowledgeApiError) as close_error:
            await service.close()
        assert close_error.value.code == "production_cancellation_contract_broken"
        assert service._build_task is not None and not service._build_task.done()
        assert service._active.snapshot.descriptor.snapshot_id == old_active.active_revision
    finally:
        release.set()
        fallback_release.cancel()
    assert service._build_task is not None
    await asyncio.wait_for(service._build_task, timeout=2.0)
    failed = await service.get_index_status()
    assert failed.state == "failed"
    assert failed.active_revision == old_active.active_revision
    assert failed.build_id is not None
    failed_database = runtime.retrieval.snapshot_path.with_name(
        f".{runtime.retrieval.snapshot_path.name}.{failed.build_id}.candidate"
    )
    assert not failed_database.exists()
    assert not failed_database.with_suffix(failed_database.suffix + ".json").exists()
    assert service._close_task is not None
    with pytest.raises(KnowledgeApiError, match="bounded cancellation"):
        await service._close_task
    assert embedding.closed is True
    assert not any(
        thread.name.startswith("knowledge-index-build") for thread in threading.enumerate()
    )
    restarted = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
    )
    assert (await restarted.get_index_status()).active_revision == old_active.active_revision
    await restarted.close()


@pytest.mark.asyncio
async def test_close_failure_occurs_after_project_owned_work_is_drained(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = _SlowCancellingProductionEmbedding(
        cleanup_seconds=0.0,
        fail_close=True,
    )
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="close-failure")
    await embedding.started.wait()

    with pytest.raises(RuntimeError, match="close failure"):
        await service.close()

    assert embedding.active == 0
    assert service._build_task is not None and service._build_task.done()


@pytest.mark.asyncio
async def test_immediate_close_cancels_not_yet_started_build_and_closes_provider(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="immediate-close")

    await service.close()

    assert embedding.closed is True
    assert service._build_task is not None and service._build_task.done()
    assert (await service.get_index_status()).failure_code == "index_build_cancelled"


def test_concrete_service_rejects_runtime_without_bounded_cancellation(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )

    class UnsafeEmbedding(_ProductionEmbedding):
        @property
        def supports_bounded_cancellation(self) -> bool:
            return False

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="bounded embedding"):
        ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=UnsafeEmbedding(),
            now=lambda: NOW,
        )


@pytest.mark.asyncio
async def test_freeze_bundle_concurrent_idempotency_has_one_actor_bound_meaning(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = _ProductionEmbedding(delay_seconds=0.01)
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="bundle-build")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id,
        actor_id="curator-1",
        expected_etag=ready.etag,
    )
    ledger = _ledger()
    retrieval_request = RetrievalRequest(
        requirementId=ledger.requirements[0].id,
        query=ledger.requirements[0].text,
        language="en",
        domain="vietnamese_uniform",
        limit=1,
        ledger=ledger,
        applicabilityContext=_context(),
    )
    result = await service.retrieve(retrieval_request)
    freeze = BundleFreezeRequest(
        mapping_version="curator-mapping-v1",
        retrieval_result=result,
        selected_record_ids=(result.candidates[0].record_id,),
        retrieval_request=retrieval_request,
        ledger=ledger,
    )

    same_first, same_second = await asyncio.gather(
        service.freeze_bundle(freeze, actor_id="curator-1", idempotency_key="same-key"),
        service.freeze_bundle(freeze, actor_id="curator-1", idempotency_key="same-key"),
    )
    assert same_first == same_second

    conflicting = await asyncio.gather(
        service.freeze_bundle(freeze, actor_id="curator-1", idempotency_key="conflict-key"),
        service.freeze_bundle(freeze, actor_id="curator-2", idempotency_key="conflict-key"),
        return_exceptions=True,
    )
    bundles = [item for item in conflicting if not isinstance(item, BaseException)]
    errors = [item for item in conflicting if isinstance(item, KnowledgeApiError)]
    assert len(bundles) == 1
    assert len(errors) == 1
    assert errors[0].code == "idempotency_conflict"
    await service.close()


@pytest.mark.asyncio
async def test_activation_pointer_preserves_old_generation_if_pointer_write_fails(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="first-generation")
    first_ready = await _wait_until_ready(service)
    first = await service.activate_index(
        build_id=first_ready.build_id,
        actor_id="curator-1",
        expected_etag=first_ready.etag,
    )
    embedding.vector = (0.0, 1.0, 0.0)
    await service.start_index_build(actor_id="curator-1", idempotency_key="second-generation")
    second_ready = await _wait_until_ready(service)
    active_pointer = knowledge_production.KnowledgeProductionPaths.from_snapshot_path(
        runtime.retrieval.snapshot_path
    ).active_manifest
    original_write = knowledge_production._atomic_json_write

    def fail_pointer_write(
        path: Path,
        payload: object,
        *,
        project_root: Path,
        validate_parent: Callable[[], None] | None = None,
    ) -> tuple[int, str]:
        if path == active_pointer:
            raise OSError("simulated pointer publication crash")
        return original_write(
            path,
            payload,
            project_root=project_root,
            validate_parent=validate_parent,
        )

    monkeypatch.setattr(knowledge_production, "_atomic_json_write", fail_pointer_write)
    with pytest.raises(OSError, match="pointer publication"):
        await service.activate_index(
            build_id=second_ready.build_id,
            actor_id="curator-1",
            expected_etag=second_ready.etag,
        )
    monkeypatch.setattr(knowledge_production, "_atomic_json_write", original_write)
    await service.close()

    restarted = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
    )
    restarted_status = await restarted.get_index_status()
    assert restarted_status.active_revision == first.active_revision
    assert restarted_status.state == "ready"
    await restarted.close()


@pytest.mark.asyncio
async def test_restart_selects_new_complete_generation_after_post_pointer_crash(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="old-generation")
    old_ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=old_ready.build_id,
        actor_id="curator-1",
        expected_etag=old_ready.etag,
    )
    embedding.vector = (0.0, 1.0, 0.0)
    await service.start_index_build(actor_id="curator-1", idempotency_key="new-generation")
    new_ready = await _wait_until_ready(service)
    original_write_state = ConcreteKnowledgeProductionService._write_state

    def fail_state_write(self: ConcreteKnowledgeProductionService) -> None:
        if self is service:
            raise OSError("simulated post-pointer state crash")
        original_write_state(self)

    monkeypatch.setattr(ConcreteKnowledgeProductionService, "_write_state", fail_state_write)
    with pytest.raises(OSError, match="post-pointer"):
        await service.activate_index(
            build_id=new_ready.build_id,
            actor_id="curator-1",
            expected_etag=new_ready.etag,
        )
    new_revision = service._active.snapshot.descriptor.snapshot_id  # type: ignore[union-attr]
    monkeypatch.setattr(
        ConcreteKnowledgeProductionService,
        "_write_state",
        original_write_state,
    )
    await service.close()

    restarted = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
    )
    restarted_status = await restarted.get_index_status()
    assert restarted_status.active_revision == new_revision
    assert restarted_status.state == "idle"
    assert restarted._active is not None
    assert restarted._active.snapshot.descriptor.database_path.exists()
    await restarted.close()


@pytest.mark.asyncio
async def test_in_flight_reader_retains_old_generation_during_atomic_activation(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())

    class ControllableEmbedding(_ProductionEmbedding):
        def __init__(self) -> None:
            super().__init__()
            self.block_queries = False
            self.query_started = asyncio.Event()
            self.release_query = asyncio.Event()

        async def embed(
            self,
            input_texts: tuple[str, ...],
            *,
            input_kind: str,
        ) -> EmbeddingBatchResult:
            if input_kind == "query" and self.block_queries:
                self.query_started.set()
                await self.release_query.wait()
            return await super().embed(input_texts, input_kind=input_kind)

    embedding = ControllableEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="reader-old")
    old_ready = await _wait_until_ready(service)
    old_status = await service.activate_index(
        build_id=old_ready.build_id,
        actor_id="curator-1",
        expected_etag=old_ready.etag,
    )
    ledger = _ledger()
    request = RetrievalRequest(
        requirementId=ledger.requirements[0].id,
        query=ledger.requirements[0].text,
        language="en",
        domain="vietnamese_uniform",
        limit=1,
        ledger=ledger,
        applicabilityContext=_context(),
    )
    embedding.block_queries = True
    in_flight = asyncio.create_task(service.retrieve(request))
    await embedding.query_started.wait()

    embedding.vector = (0.0, 1.0, 0.0)
    await service.start_index_build(actor_id="curator-1", idempotency_key="reader-new")
    new_ready = await _wait_until_ready(service)
    new_status = await service.activate_index(
        build_id=new_ready.build_id,
        actor_id="curator-1",
        expected_etag=new_ready.etag,
    )
    assert new_status.active_revision != old_status.active_revision
    embedding.release_query.set()
    old_result = await in_flight
    embedding.block_queries = False
    new_result = await service.retrieve(request)

    assert old_result.snapshot_id == old_status.active_revision
    assert new_result.snapshot_id == new_status.active_revision
    await service.close()


@pytest.mark.asyncio
async def test_close_cancels_retrieval_and_drains_owned_sqlite_worker(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="inline-retrieval")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id,
        actor_id="curator-1",
        expected_etag=ready.etag,
    )

    worker_started = threading.Event()
    worker_finished = threading.Event()

    def cancellable_lexical(
        self: HybridReferenceRetriever,
        snapshot: reference_retrieval._ActiveRetrieval,
        query_text: str,
        cancellation: threading.Event,
        deadline_monotonic: float,
    ) -> dict[str, float]:
        del self, snapshot, query_text, deadline_monotonic
        worker_started.set()
        cancellation.wait(timeout=1.0)
        worker_finished.set()
        raise HybridRetrievalError("retrieval was cancelled")

    monkeypatch.setattr(
        HybridReferenceRetriever,
        "_lexical_scores_cancellable",
        cancellable_lexical,
    )
    ledger = _ledger()
    retrieval = asyncio.create_task(
        service.retrieve(
            RetrievalRequest(
                requirementId=ledger.requirements[0].id,
                query=ledger.requirements[0].text,
                language="en",
                domain="vietnamese_uniform",
                limit=1,
                ledger=ledger,
                applicabilityContext=_context(),
            )
        )
    )
    for _ in range(100):
        if worker_started.is_set():
            break
        await asyncio.sleep(0.001)
    assert worker_started.is_set()
    await service.close()
    with pytest.raises(asyncio.CancelledError):
        await retrieval
    assert worker_finished.is_set()


@pytest.mark.asyncio
async def test_close_timeout_second_cancellation_never_orphans_sqlite_worker(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _production_runtime(
        project_root,
        project_tmp,
        close_timeout_seconds=0.01,
    )
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="second-cancel")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id,
        actor_id="curator-1",
        expected_etag=ready.etag,
    )

    worker_started = threading.Event()
    worker_waiting_after_cancel = threading.Event()
    release_worker = threading.Event()
    worker_finished = threading.Event()

    def delayed_cancellation(
        self: HybridReferenceRetriever,
        snapshot: reference_retrieval._ActiveRetrieval,
        query_text: str,
        cancellation: threading.Event,
        deadline_monotonic: float,
    ) -> dict[str, float]:
        del self, snapshot, query_text, deadline_monotonic
        worker_started.set()
        cancellation.wait(timeout=1.0)
        worker_waiting_after_cancel.set()
        release_worker.wait(timeout=1.0)
        worker_finished.set()
        raise HybridRetrievalError("retrieval was cancelled")

    monkeypatch.setattr(
        HybridReferenceRetriever,
        "_lexical_scores_cancellable",
        delayed_cancellation,
    )
    ledger = _ledger()
    retrieval = asyncio.create_task(
        service.retrieve(
            RetrievalRequest(
                requirementId=ledger.requirements[0].id,
                query=ledger.requirements[0].text,
                language="en",
                domain="vietnamese_uniform",
                limit=1,
                ledger=ledger,
                applicabilityContext=_context(),
            )
        )
    )
    for _ in range(100):
        if worker_started.is_set():
            break
        await asyncio.sleep(0.001)
    assert worker_started.is_set()

    close_task = asyncio.create_task(service.close())
    for _ in range(100):
        if worker_waiting_after_cancel.is_set():
            break
        await asyncio.sleep(0.001)
    assert worker_waiting_after_cancel.is_set()
    await asyncio.sleep(0.02)
    assert close_task.done()
    assert not worker_finished.is_set()
    with pytest.raises(KnowledgeApiError) as close_error:
        await close_task
    assert close_error.value.code == "production_cancellation_contract_broken"
    assert service._close_task is not None and not service._close_task.done()

    release_worker.set()
    with pytest.raises(KnowledgeApiError) as eventual_error:
        await service._close_task
    assert eventual_error.value.code == "production_cancellation_contract_broken"
    with pytest.raises(asyncio.CancelledError):
        await retrieval
    assert worker_finished.is_set()
    assert not service._retrieval_tasks
    assert embedding.closed is True


@pytest.mark.asyncio
async def test_repeated_close_cancellation_drains_retrieval_and_closes_provider(
    project_root: Path,
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _production_runtime(
        project_root,
        project_tmp,
        close_timeout_seconds=1.0,
    )
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())

    class CountingEmbedding(_ProductionEmbedding):
        def __init__(self) -> None:
            super().__init__()
            self.close_calls = 0

        async def close(self) -> None:
            self.close_calls += 1
            await super().close()

    embedding = CountingEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="cancel-close")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id,
        actor_id="curator-1",
        expected_etag=ready.etag,
    )

    worker_started = threading.Event()
    worker_waiting_after_cancel = threading.Event()
    release_worker = threading.Event()
    worker_finished = threading.Event()

    def cancellation_suppressing_retrieval(
        self: HybridReferenceRetriever,
        snapshot: reference_retrieval._ActiveRetrieval,
        query_text: str,
        cancellation: threading.Event,
        deadline_monotonic: float,
    ) -> dict[str, float]:
        del self, snapshot, query_text, deadline_monotonic
        worker_started.set()
        cancellation.wait(timeout=1.0)
        worker_waiting_after_cancel.set()
        release_worker.wait(timeout=1.0)
        worker_finished.set()
        raise HybridRetrievalError("retrieval was cancelled")

    monkeypatch.setattr(
        HybridReferenceRetriever,
        "_lexical_scores_cancellable",
        cancellation_suppressing_retrieval,
    )
    ledger = _ledger()
    retrieval = asyncio.create_task(
        service.retrieve(
            RetrievalRequest(
                requirementId=ledger.requirements[0].id,
                query=ledger.requirements[0].text,
                language="en",
                domain="vietnamese_uniform",
                limit=1,
                ledger=ledger,
                applicabilityContext=_context(),
            )
        )
    )
    for _ in range(100):
        if worker_started.is_set():
            break
        await asyncio.sleep(0.001)
    assert worker_started.is_set()

    close_call = asyncio.create_task(service.close())
    for _ in range(100):
        if worker_waiting_after_cancel.is_set():
            break
        await asyncio.sleep(0.001)
    assert worker_waiting_after_cancel.is_set()
    close_call.cancel()
    await asyncio.sleep(0)
    close_call.cancel()
    await asyncio.sleep(0)
    assert not close_call.done()
    assert embedding.close_calls == 0

    release_worker.set()
    with pytest.raises(asyncio.CancelledError):
        await close_call
    with pytest.raises(asyncio.CancelledError):
        await retrieval
    assert worker_finished.is_set()
    assert embedding.closed is True
    assert embedding.close_calls == 1
    assert not service._retrieval_tasks
    assert service._close_task is not None and service._close_task.done()

    await service.close()
    assert embedding.close_calls == 1


@pytest.mark.asyncio
async def test_owned_task_failure_does_not_skip_provider_close(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )

    async def fail_owned_task() -> None:
        raise RuntimeError("test-owned retrieval failure")

    failed = asyncio.create_task(fail_owned_task())
    await asyncio.sleep(0)
    assert failed.done()
    service._retrieval_tasks.add(failed)

    with pytest.raises(RuntimeError, match="owned retrieval failure"):
        await service.close()
    assert embedding.closed is True
    assert service._close_task is not None and service._close_task.done()

    with pytest.raises(RuntimeError, match="owned retrieval failure"):
        await service.close()


def test_oversized_production_state_is_rejected_before_json_validation(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    state_path = knowledge_production.KnowledgeProductionPaths.from_snapshot_path(
        runtime.retrieval.snapshot_path
    ).state
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_bytes(b"{" + b"x" * 65_536)

    with pytest.raises(ValueError, match="configured bound"):
        ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=_ProductionEmbedding(),
            now=lambda: NOW,
        )


@pytest.mark.asyncio
async def test_post_start_bundle_parent_symlink_swap_is_rejected_on_read(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    paths = knowledge_production.KnowledgeProductionPaths.from_snapshot_path(
        runtime.retrieval.snapshot_path
    )
    paths.bundles.mkdir(parents=True, exist_ok=True)
    original = paths.bundles.with_name(f"{paths.bundles.name}.original")
    outside = project_tmp.parent / f"{project_tmp.name}-outside-read"
    paths.bundles.rename(original)
    outside.mkdir()
    try:
        try:
            paths.bundles.symlink_to(outside, target_is_directory=True)
        except OSError:
            await service.close()
            pytest.skip("directory symlinks are unavailable on this test host")
        with pytest.raises(
            ValueError,
            match=r"link or junction|knowledge production directory path or identity changed",
        ):
            await service.get_bundle(f"bundle-{'a' * 24}")
    finally:
        if paths.bundles.is_symlink():
            paths.bundles.unlink()
        if original.exists():
            original.rename(paths.bundles)
        outside.rmdir()
    await service.close()


@pytest.mark.asyncio
async def test_post_start_snapshot_parent_symlink_swap_is_rejected_on_write(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    runtime.retrieval.snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    embedding = _ProductionEmbedding()
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=embedding,
        now=lambda: NOW,
    )
    snapshot_parent = runtime.retrieval.snapshot_path.parent
    original = snapshot_parent.with_name(f"{snapshot_parent.name}.original")
    outside = project_tmp.parent / f"{project_tmp.name}-outside-write"
    snapshot_parent.rename(original)
    outside.mkdir()
    try:
        try:
            snapshot_parent.symlink_to(outside, target_is_directory=True)
        except OSError:
            await service.close()
            pytest.skip("directory symlinks are unavailable on this test host")
        with pytest.raises(
            ValueError,
            match=r"link or junction|knowledge production directory path or identity changed",
        ):
            await service.start_index_build(
                actor_id="curator-1",
                idempotency_key="post-start-link-swap",
            )
    finally:
        if snapshot_parent.is_symlink():
            snapshot_parent.unlink()
        if original.exists():
            original.rename(snapshot_parent)
        outside.rmdir()
    await service.close()


@pytest.mark.asyncio
async def test_post_start_snapshot_parent_replacement_is_rejected_on_write(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
    )
    snapshot_parent = runtime.retrieval.snapshot_path.parent
    original = snapshot_parent.with_name(f"{snapshot_parent.name}.original")
    snapshot_parent.rename(original)
    snapshot_parent.mkdir()
    try:
        with pytest.raises(ValueError, match="directory identity changed"):
            await service.start_index_build(
                actor_id="curator-1",
                idempotency_key="post-start-directory-replacement",
            )
        assert not knowledge_production.KnowledgeProductionPaths.from_snapshot_path(
            runtime.retrieval.snapshot_path
        ).state.exists()
    finally:
        snapshot_parent.rmdir()
        original.rename(snapshot_parent)
    await service.close()


@pytest.mark.asyncio
async def test_post_start_bundle_directory_replacement_is_rejected_on_read(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
    )
    paths = knowledge_production.KnowledgeProductionPaths.from_snapshot_path(
        runtime.retrieval.snapshot_path
    )
    original = paths.bundles.with_name(f"{paths.bundles.name}.original")
    paths.bundles.rename(original)
    paths.bundles.mkdir()
    try:
        with pytest.raises(ValueError, match="directory identity changed"):
            await service.get_bundle(f"bundle-{'a' * 24}")
    finally:
        paths.bundles.rmdir()
        original.rename(paths.bundles)
    await service.close()


@pytest.mark.parametrize(
    "relative_path",
    (
        "knowledge/indexes/knowledge.state.json",
        "knowledge/indexes/knowledge.active.json",
        "knowledge/indexes/knowledge.bundles/bundle-test.json",
    ),
    ids=("state", "activation", "bundle"),
)
def test_atomic_json_write_rejects_temporary_replacement_after_close(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    relative_path: str,
) -> None:
    target = project_tmp / relative_path
    target.parent.mkdir(parents=True, exist_ok=True)
    original_close = knowledge_production.os.close
    replaced: list[Path] = []
    displaced: list[Path] = []

    def replace_temporary_after_close(descriptor: int) -> None:
        original_close(descriptor)
        if replaced:
            return
        temporary_files = tuple(target.parent.glob(f".{target.name}.*.tmp"))
        if not temporary_files:
            return
        temporary = temporary_files[0]
        trusted_copy = temporary.with_name(f"{temporary.name}.trusted")
        temporary.rename(trusted_copy)
        temporary.write_bytes(b'{"attacker":true}')
        replaced.append(temporary)
        displaced.append(trusted_copy)

    monkeypatch.setattr(knowledge_production.os, "close", replace_temporary_after_close)
    with pytest.raises(ValueError, match="temporary file changed before publication"):
        knowledge_production._atomic_json_write(
            target,
            {"trusted": True},
            project_root=project_tmp,
        )

    assert replaced
    assert not target.exists()
    for trusted_copy in displaced:
        trusted_copy.unlink()


def test_runtime_artifact_guard_rejects_windows_junction_metadata(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    artifact = project_tmp / "knowledge-junction" / "state.json"
    artifact.parent.mkdir()
    artifact.write_text("{}", encoding="utf-8")
    original = Path.is_junction
    monkeypatch.setattr(
        Path,
        "is_junction",
        lambda path: path == artifact.parent or original(path),
    )

    with pytest.raises(ValueError, match="link or junction"):
        knowledge_production._read_bounded_bytes(
            artifact,
            max_bytes=32,
            project_root=project_tmp,
        )


@pytest.mark.asyncio
async def test_tampered_active_database_size_fails_before_database_read(
    project_root: Path,
    project_tmp: Path,
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp,
        runtime.database_path,
        runtime.blob_root,
        runtime.store_limits,
    )
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store,
        runtime=runtime,
        embeddings=_ProductionEmbedding(),
        now=lambda: NOW,
    )
    await service.start_index_build(actor_id="curator-1", idempotency_key="bounded-active")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id,
        actor_id="curator-1",
        expected_etag=ready.etag,
    )
    assert service._active is not None
    database_path = service._active.snapshot.descriptor.database_path
    await service.close()
    with database_path.open("ab") as handle:
        handle.write(b"tampered")

    with pytest.raises(KnowledgeRuntimeConfigurationError, match="could not be restored"):
        ConcreteKnowledgeProductionService(
            store=store,
            runtime=runtime,
            embeddings=_ProductionEmbedding(),
            now=lambda: NOW,
        )


def test_index_filters_curation_before_links_on_withdrawn_asset(
    project_root: Path, project_tmp: Path
) -> None:
    from image_correction.knowledge_contracts import (
        AssetRegionPayload,
        ConflictPayload,
        ConflictResolution,
        NormalizedRegionBox,
    )
    from image_correction.knowledge_index import _project_snapshot

    store = _store(project_root, project_tmp)
    records = _corpus()
    _write(store, records)
    asset = next(r for r in records if isinstance(r.payload, AssetPayload))
    withdrawn_asset = asset.model_copy(
        update={"lifecycle_state": KnowledgeLifecycleState.WITHDRAWN}
    )
    box = NormalizedRegionBox(x0=0.0, y0=0.0, x1=0.5, y1=0.5)
    region = _record(
        AssetRegionPayload(
            region_id="region-1",
            asset_id=asset.record_id,
            asset_version_id=asset.version_id,
            asset_sha256=SHA,
            label="badge",
            role="component_evidence",
            geometry=box,
            selector=box.selector,
        )
    )
    conflict = _record(
        ConflictPayload(
            conflict_id="conflict-1",
            conflict_type="identity",
            summary="Dispute",
            member_record_ids=(asset.record_id, "concept-1"),
            member_version_ids={asset.record_id: asset.version_id, "concept-1": "concept-1-v1"},
            resolution=ConflictResolution(winning_record_id=asset.record_id, reason="Winner"),
        )
    )
    with store.read_snapshot() as snapshot:
        assert (
            _project_snapshot(
                snapshot,
                (withdrawn_asset, region, conflict),
                evaluated_at=NOW,
                projection="canonical_json_v1",
                rights_class_uses={},
            )
            == ()
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("touch", "state", "refuse"),
    [
        ("asset-1", "open", True),
        ("assertion-1", "open", True),
        ("assertion-2", "open", True),
        ("activity-1", "open", False),
        ("asset-1", "resolved", False),
        ("asset-1", "dismissed", False),
    ],
)
async def test_bundle_freeze_refuses_open_conflict_but_preserves_existing_bundles(
    project_root: Path, project_tmp: Path, touch: str, state: str, refuse: bool
) -> None:
    from image_correction.knowledge_contracts import ConflictPayload, ConflictResolution

    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    records = _corpus(extra_assertion_value="blue")
    _write(store, records)
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    try:
        await service.start_index_build(actor_id="curator-1", idempotency_key="build")
        ready = await _wait_until_ready(service)
        await service.activate_index(
            build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
        )
        ledger = _ledger()
        req = ledger.requirements[0]
        retrieval = RetrievalRequest(
            requirementId=req.id,
            query=req.text,
            language="en",
            domain="vietnamese_uniform",
            limit=2,
            ledger=ledger,
            applicabilityContext=_context(),
        )
        result = await service.retrieve(retrieval)
        request = BundleFreezeRequest(
            mapping_version="curator-mapping-v1",
            retrieval_result=result,
            selected_record_ids=(result.candidates[0].record_id,),
            retrieval_request=retrieval,
            ledger=ledger,
        )
        original = await service.freeze_bundle(
            request, actor_id="curator-1", idempotency_key="frozen-before"
        )
        by_id = {r.record_id: r for r in records}
        kwargs = {}
        lifecycle = KnowledgeLifecycleState.DRAFT
        review = ReviewState.DRAFT
        if state == "resolved":
            kwargs["resolution"] = ConflictResolution(winning_record_id=touch, reason="Winner")
            lifecycle, review = KnowledgeLifecycleState.ACTIVE, ReviewState.APPROVED
        elif state == "dismissed":
            kwargs["dismissal_reason"] = "No contradiction"
            lifecycle, review = KnowledgeLifecycleState.WITHDRAWN, ReviewState.APPROVED
        conflict = _record(
            ConflictPayload(
                conflict_id="conflict-1",
                conflict_type="identity",
                summary="Disputed evidence",
                member_record_ids=(touch, "concept-1"),
                member_version_ids={
                    touch: by_id[touch].version_id,
                    "concept-1": by_id["concept-1"].version_id,
                },
                **kwargs,
            ),
            lifecycle=lifecycle,
            review=review,
        )
        _write(store, (conflict,))
        assert await service.get_bundle(original.bundle_id) == original
        assert (
            await service.freeze_bundle(
                request, actor_id="curator-1", idempotency_key="frozen-before"
            )
            == original
        )
        if refuse:
            with pytest.raises(KnowledgeApiError) as failure:
                await service.freeze_bundle(
                    request, actor_id="curator-1", idempotency_key="freeze-after"
                )
            assert failure.value.status_code == 409 and failure.value.code == "open_conflict"
            assert not service._bundle_operation_path("freeze-after").exists()
        else:
            assert (
                await service.freeze_bundle(
                    request, actor_id="curator-1", idempotency_key="freeze-after"
                )
            ).status.value == "ready"
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_bundle_freeze_refuses_incomplete_conflict_scan(
    project_root: Path, project_tmp: Path
) -> None:
    from dataclasses import replace

    from image_correction.config import KnowledgeApiSettings
    from image_correction.knowledge_store import KnowledgeStoreLimitError

    runtime = _production_runtime(project_root, project_tmp)
    api = KnowledgeApiSettings.model_validate(
        {**runtime.api.model_dump(mode="python"), "record_scan_limit": 1, "public_page_size": 1}
    )
    runtime = replace(runtime, api=api)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    try:
        await service.start_index_build(actor_id="curator-1", idempotency_key="build")
        ready = await _wait_until_ready(service)
        await service.activate_index(
            build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
        )
        ledger = _ledger()
        req = ledger.requirements[0]
        retrieval = RetrievalRequest(
            requirementId=req.id,
            query=req.text,
            language="en",
            domain="vietnamese_uniform",
            limit=2,
            ledger=ledger,
            applicabilityContext=_context(),
        )
        result = await service.retrieve(retrieval)
        request = BundleFreezeRequest(
            mapping_version="curator-mapping-v1",
            retrieval_result=result,
            selected_record_ids=(result.candidates[0].record_id,),
            retrieval_request=retrieval,
            ledger=ledger,
        )
        with pytest.raises(KnowledgeStoreLimitError, match="complete scan"):
            await service.freeze_bundle(request, actor_id="curator-1", idempotency_key="incomplete")
        assert not service._bundle_operation_path("incomplete").exists()
    finally:
        await service.close()


async def _d7a_selected_freeze(
    service: ConcreteKnowledgeProductionService,
) -> BundleFreezeRequest:
    await service.start_index_build(actor_id="curator-1", idempotency_key="build")
    ready = await _wait_until_ready(service)
    await service.activate_index(
        build_id=ready.build_id, actor_id="curator-1", expected_etag=ready.etag
    )
    ledger = _ledger()
    req = ledger.requirements[0]
    retrieval = RetrievalRequest(
        requirementId=req.id,
        query=req.text,
        language="en",
        domain="vietnamese_uniform",
        limit=2,
        ledger=ledger,
        applicabilityContext=_context(),
    )
    result = await service.retrieve(retrieval)
    return BundleFreezeRequest(
        mapping_version="curator-mapping-v1",
        retrieval_result=result,
        selected_record_ids=(result.candidates[0].record_id,),
        retrieval_request=retrieval,
        ledger=ledger,
    )


@pytest.mark.asyncio
async def test_selected_assertion_resolution_refuses_and_new_freeze_is_blocked(
    project_root: Path, project_tmp: Path
) -> None:
    from tests.unit import test_knowledge_api as api_tests

    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus(extra_assertion_value="blue"))
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    try:
        request = await _d7a_selected_freeze(service)
        selected = request.retrieval_result.candidates[0].candidate.source_assertion_id
        assert selected is not None
        loser = store.get_current(selected)
        winner = store.get_current("assertion-2" if selected == "assertion-1" else "assertion-1")
        assert loser is not None and winner is not None
        original = await service.freeze_bundle(
            request, actor_id="curator-1", idempotency_key="before-conflict"
        )
        with api_tests._client(
            store, api_settings=api_tests._api_settings(enable_conflicts=True)
        ) as client:
            created = api_tests._create_conflict(client, (winner, loser))
            assert created.status_code == 200, created.text
            path = f"/knowledge-v1/conflicts/{created.json()['record']['record_id']}"
            heads, audit = store.list_current(64), store.list_audit_events(64)
            resolved = client.post(
                f"{path}/supersession",
                json={"supersedingRecordId": winner.record_id, "reason": "Newer source"},
                headers={"If-Match": created.json()["etag"]},
            )
            assert resolved.status_code == 409
            assert resolved.json()["error"]["code"] == "conflict_loser_referenced"
            assert store.list_current(64) == heads and store.list_audit_events(64) == audit
            with pytest.raises(KnowledgeApiError) as failure:
                await service.freeze_bundle(
                    request, actor_id="curator-1", idempotency_key="after-conflict"
                )
            assert failure.value.status_code == 409 and failure.value.code == "open_conflict"
            assert not service._bundle_operation_path("after-conflict").exists()
            assert (
                await service.freeze_bundle(
                    request, actor_id="curator-1", idempotency_key="before-conflict"
                )
                == original
            )
            dismissed = client.post(
                f"{path}/dismissal",
                json={"reason": "Keep both sources"},
                headers={"If-Match": created.json()["etag"]},
            )
            assert dismissed.status_code == 200, dismissed.text
        assert (
            await service.freeze_bundle(
                request, actor_id="curator-1", idempotency_key="after-dismissal"
            )
        ).status.value == "ready"
        await service.start_index_build(actor_id="curator-1", idempotency_key="rebuild")
        assert (await _wait_until_ready(service)).state == "ready"
    finally:
        await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("direction", ["remove", "add"])
@pytest.mark.parametrize("change_version", [False, True])
async def test_freeze_conflicts_use_snapshot_assertions_in_both_directions(
    project_root: Path, project_tmp: Path, direction: str, change_version: bool
) -> None:
    from image_correction.knowledge_contracts import ConflictPayload

    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    records = list(_corpus(extra_assertion_value="blue"))
    if direction == "add":
        asset = next(r for r in records if isinstance(r.payload, AssetPayload))
        payload = asset.payload.model_copy(
            update={
                "asset": asset.payload.asset.model_copy(update={"assertion_ids": ("assertion-1",)})
            }
        )
        records[records.index(asset)] = _record(payload)
    _write(store, tuple(records))
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    try:
        request = await _d7a_selected_freeze(service)
        asset = store.get_current("asset-1")
        assert asset is not None and isinstance(asset.payload, AssetPayload)
        updates = {
            "assertion_ids": ("assertion-1",)
            if direction == "remove"
            else ("assertion-1", "assertion-2")
        }
        if change_version:
            updates["version_id"] = "asset-reference-v2"
        payload = AssetPayload.model_validate(
            {
                **asset.payload.model_dump(mode="python"),
                "asset": {**asset.payload.asset.model_dump(mode="python"), **updates},
            }
        )
        if change_version:
            revised = _record(
                payload, version_id="asset-1-v2", revision_number=2, revision_of=asset.version_id
            )
            store.create_version(
                revised,
                actor_id="curator-1",
                idempotency_key="revise-asset",
                expected_version_id=asset.version_id,
            )
        assertion = store.get_current("assertion-2")
        concept = store.get_current("concept-1")
        assert assertion is not None and concept is not None
        conflict = _record(
            ConflictPayload(
                conflict_id="conflict-drift",
                conflict_type="version",
                summary="Historical assertion",
                member_record_ids=(assertion.record_id, concept.record_id),
                member_version_ids={
                    assertion.record_id: assertion.version_id,
                    concept.record_id: concept.version_id,
                },
            ),
            lifecycle=KnowledgeLifecycleState.DRAFT,
            review=ReviewState.DRAFT,
        )
        _write(store, (conflict,))
        if direction == "remove" or change_version:
            with pytest.raises(KnowledgeApiError) as failure:
                await service.freeze_bundle(request, actor_id="curator-1", idempotency_key="drift")
            expected = "open_conflict" if direction == "remove" else "evidence_not_current"
            assert failure.value.status_code == 409 and failure.value.code == expected
            assert not service._bundle_operation_path("drift").exists()
        else:
            assert (
                await service.freeze_bundle(request, actor_id="curator-1", idempotency_key="drift")
            ).status.value == "ready"
    finally:
        await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "drift",
    ["asset-1", "assertion-1", "assertion-2", "version", "hash", "removed-snapshot-assertion"],
)
async def test_freeze_refuses_inactive_or_changed_selected_evidence(
    project_root: Path, project_tmp: Path, drift: str
) -> None:
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus(extra_assertion_value="blue"))
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    try:
        request = await _d7a_selected_freeze(service)
        original = await service.freeze_bundle(
            request, actor_id="curator-1", idempotency_key="before-drift"
        )
        target_id = drift if drift in {"asset-1", "assertion-1", "assertion-2"} else "asset-1"
        head = store.get_current(target_id)
        assert head is not None
        payload, lifecycle = head.payload, KnowledgeLifecycleState.SUPERSEDED
        if drift in {"version", "hash", "removed-snapshot-assertion"}:
            assert isinstance(payload, AssetPayload)
            change = (
                {"version_id": "asset-reference-v2"}
                if drift == "version"
                else (
                    {"sha256": "b" * 64, "version_id": "asset-reference-v2"}
                    if drift == "hash"
                    else {"assertion_ids": ("assertion-1",), "version_id": "asset-reference-v2"}
                )
            )
            payload = AssetPayload.model_validate(
                {
                    **payload.model_dump(mode="python"),
                    "asset": {**payload.asset.model_dump(mode="python"), **change},
                }
            )
            lifecycle = KnowledgeLifecycleState.ACTIVE
        revision = _record(
            payload,
            version_id=f"{head.record_id}-v2",
            revision_number=2,
            revision_of=head.version_id,
            lifecycle=lifecycle,
        )
        store.create_version(
            revision,
            actor_id="curator-1",
            idempotency_key="drift-head",
            expected_version_id=head.version_id,
        )
        if drift == "removed-snapshot-assertion":
            assertion = store.get_current("assertion-2")
            assert assertion is not None
            store.create_version(
                _record(
                    assertion.payload,
                    version_id="assertion-2-v2",
                    revision_number=2,
                    revision_of=assertion.version_id,
                    lifecycle=KnowledgeLifecycleState.SUPERSEDED,
                ),
                actor_id="curator-1",
                idempotency_key="supersede-removed",
                expected_version_id=assertion.version_id,
            )
        with pytest.raises(KnowledgeApiError) as failure:
            await service.freeze_bundle(
                request, actor_id="curator-1", idempotency_key="after-drift"
            )
        assert failure.value.status_code == 409 and failure.value.code == "evidence_not_current"
        assert not service._bundle_operation_path("after-drift").exists()
        assert (
            await service.freeze_bundle(
                request, actor_id="curator-1", idempotency_key="before-drift"
            )
            == original
        )
    finally:
        await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("assertion_id", ["assertion-1", "assertion-2"])
@pytest.mark.parametrize("drift", ["content", "version"])
async def test_freeze_refuses_active_assertion_revised_after_snapshot(
    project_root: Path, project_tmp: Path, assertion_id: str, drift: str
) -> None:
    # No route can revise an active assertion, so the revision is seeded through the store.
    runtime = _production_runtime(project_root, project_tmp)
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus(extra_assertion_value="blue"))
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    try:
        request = await _d7a_selected_freeze(service)
        original = await service.freeze_bundle(
            request, actor_id="curator-1", idempotency_key="before-revision"
        )
        head = store.get_current(assertion_id)
        assert head is not None and isinstance(head.payload, AssertionPayload)
        updates: dict[str, object] = {"version_id": "assertion-reference-v9"}
        if drift == "content":
            updates["object_or_value"] = "red"
        store.create_version(
            _record(
                AssertionPayload(assertion=head.payload.assertion.model_copy(update=updates)),
                version_id=f"{assertion_id}-v2",
                revision_number=2,
                revision_of=head.version_id,
            ),
            actor_id="curator-1",
            idempotency_key="revise-assertion",
            expected_version_id=head.version_id,
        )
        revised = store.get_current(assertion_id)
        assert revised is not None
        assert revised.lifecycle_state is KnowledgeLifecycleState.ACTIVE
        assert revised.review.state is ReviewState.APPROVED
        with pytest.raises(KnowledgeApiError) as failure:
            await service.freeze_bundle(
                request, actor_id="curator-1", idempotency_key="after-revision"
            )
        assert failure.value.status_code == 409 and failure.value.code == "evidence_not_current"
        assert not service._bundle_operation_path("after-revision").exists()
        assert (
            await service.freeze_bundle(
                request, actor_id="curator-1", idempotency_key="before-revision"
            )
            == original
        )
    finally:
        await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("cap", "expected_error"),
    [(10_000, "bundle_selection_limit_exceeded"), (20_000, "bundle_selection_invalid")],
)
async def test_freeze_selection_uses_profile_cap_above_former_request_ceiling(
    project_root: Path, project_tmp: Path, cap: int, expected_error: str
) -> None:
    payload = managed_knowledge_dev_payload(project_root)
    knowledge = payload["knowledge"]
    knowledge["embedding"]["dimensions"] = 3
    knowledge["bundle"].update(max_entries=cap, max_entries_per_requirement=cap)
    runtime = assemble_knowledge_runtime_settings(
        resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_tmp)
    )
    store = KnowledgeStore(
        project_tmp, runtime.database_path, runtime.blob_root, runtime.store_limits
    )
    _write(store, _corpus())
    service = ConcreteKnowledgeProductionService(
        store=store, runtime=runtime, embeddings=_ProductionEmbedding(), now=lambda: NOW
    )
    try:
        request = await _d7a_selected_freeze(service)
        selection = request.model_dump(mode="python")
        selection["selected_record_ids"] = tuple(f"test-record-{i}" for i in range(10_001))
        request = BundleFreezeRequest.model_validate(selection)

        with pytest.raises(KnowledgeApiError) as caught:
            await service.freeze_bundle(request, actor_id="curator-1", idempotency_key="large")
        assert (caught.value.status_code, caught.value.code) == (422, expected_error)
        assert not service._bundle_operation_path("large").exists()
    finally:
        await service.close()


@pytest.mark.parametrize("field", ["max_entries", "max_entries_per_requirement"])
@pytest.mark.parametrize("invalid", [None, 0], ids=["missing", "zero"])
def test_bundle_selection_cap_refuses_missing_or_invalid_profile_value(
    project_root: Path, field: str, invalid: int | None
) -> None:
    payload = managed_knowledge_dev_payload(project_root)
    bundle = payload["knowledge"]["bundle"]
    if invalid is None:
        del bundle[field]
    else:
        bundle[field] = invalid

    with pytest.raises(ValidationError) as caught:
        RuntimeSettings.model_validate(payload)
    assert [error["loc"] for error in caught.value.errors()] == [("knowledge", "bundle", field)]
