"""R3-CONCEPT-WIRING C2: the concept catalogue and its parity with the production scorer."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from image_correction.concept_catalog import (
    ActiveCatalogue,
    ConceptCatalogueError,
    activate_catalogue,
    build_concept_catalogue,
    stage_catalogue_snapshot,
)
from image_correction.concept_window_scoring import (
    COSINE_PARITY_TOLERANCE,
    ProductionCheck,
    WindowScorer,
)
from image_correction.knowledge_contracts import (
    AssertionPayload,
    AssetPayload,
    ConceptPayload,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    ReviewDecision,
    ReviewState,
    knowledge_payload_sha256,
    payload_identity,
)
from image_correction.knowledge_text_projection import AssertionTextFacts, semantic_text_v3
from image_correction.reference_retrieval import HybridReferenceRetriever
from image_correction.references import (
    AssertionStatus,
    ConceptKind,
    LifecycleState,
    ReferenceAssertion,
    ReferenceAsset,
    ReferenceConcept,
    ReferenceRole,
)
from tests.unit.test_reference_retrieval import RecordGateEvaluator, retrieval_settings

NOW = datetime(2026, 10, 1, 8, 0, tzinfo=UTC)
SHA = "a" * 64
FOLDED = {
    "lexical_form": "exact_folded_vi_v1",
    "lexical_column_weights": {"exact": 2.0, "folded": 1.0},
    "text_projection": "semantic_text_v3",
}


def wrap(
    payload: Any, version: str, *, lifecycle: Any = None, review: Any = None
) -> KnowledgeRecord:
    return KnowledgeRecord(
        record_id=payload_identity(payload),
        version_id=version,
        domain=KnowledgeDomain.OTHER,
        revision_number=1,
        revision_of=None,
        created_at=NOW,
        created_by="curator-1",
        lifecycle_state=lifecycle or KnowledgeLifecycleState.ACTIVE,
        review=review
        or ReviewDecision(state=ReviewState.APPROVED, reviewed_by="r-1", reviewed_at=NOW),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def concept_payload(
    concept_id: str,
    label: str,
    *,
    description: str | None = None,
    aliases: dict[str, str] | None = None,
) -> ConceptPayload:
    return ConceptPayload(
        concept=ReferenceConcept(
            concept_id=concept_id,
            version_id=f"{concept_id}-ref-v1",
            kind=ConceptKind.CONCEPT,
            preferred_label=label,
            labels=aliases or {},
            description=description,
        )
    )


def assertion_payload(
    assertion_id: str,
    concept_id: str,
    *,
    value: str = "present",
    status: AssertionStatus = AssertionStatus.OFFICIAL,
    withdrawn: bool = False,
) -> AssertionPayload:
    return AssertionPayload(
        assertion=ReferenceAssertion(
            assertion_id=assertion_id,
            subject_id=concept_id,
            predicate="has_feature",
            object_or_value=value,
            source_document_id="source-1",
            selector="page=1",
            publisher_id="publisher-1",
            authority_tier="official",
            extraction_activity_id="activity-1",
            asserted_by="curator-1",
            status=status,
            version_id=f"{assertion_id}-ref-v1",
            sha256=SHA,
            withdrawn=withdrawn,
        )
    )


def asset_payload(
    asset_id: str, assertion_ids: tuple[str, ...], *, state: LifecycleState = LifecycleState.ACTIVE
) -> AssetPayload:
    return AssetPayload(
        asset=ReferenceAsset(
            asset_id=asset_id,
            version_id=f"{asset_id}-ref-v1",
            sha256=SHA,
            content_type="image/png",
            roles=(ReferenceRole.COMPONENT_EVIDENCE,),
            assertion_ids=assertion_ids,
            rights_policy_id="rights-1",
            lifecycle_state=state,
        ),
        bundle_path=f"assets/{asset_id}.png",
        applicability_id="applicability-1",
        transfer_policy_id="transfer-1",
    )


def simple_records(
    concept_id: str = "pho-bo",
    label: str = "Phở bò",
    *,
    description: str | None = "Beef noodle soup",
    asset_id: str = "asset-pho",
) -> list[KnowledgeRecord]:
    return [
        wrap(concept_payload(concept_id, label, description=description), f"{concept_id}-v1"),
        wrap(assertion_payload(f"as-{concept_id}", concept_id), f"as-{concept_id}-v1"),
        wrap(asset_payload(asset_id, (f"as-{concept_id}",)), f"{asset_id}-v1"),
    ]


def test_a_concept_with_an_active_asset_is_listed_with_the_production_projection() -> None:
    catalogue = build_concept_catalogue(simple_records(), text_projection="semantic_text_v3")
    assert [item.concept_id for item in catalogue.concepts] == ["pho-bo"]
    item = catalogue.concepts[0]
    assert (item.name, item.description, item.asset_ids) == (
        "Phở bò",
        "Beef noodle soup",
        ("asset-pho",),
    )
    expected = semantic_text_v3(
        (
            AssertionTextFacts(
                preferred_label="Phở bò",
                label_values=(),
                predicate="has_feature",
                object_or_value="present",
                description="Beef noodle soup",
            ),
        ),
        (),
    )
    assert item.text == expected
    assert catalogue.skipped == 0


def test_the_digest_is_independent_of_record_order_and_binds_the_content() -> None:
    first = simple_records("pho-bo", "Phở bò", asset_id="asset-pho")
    second = simple_records("bun-cha", "Bún chả", description="Grilled pork", asset_id="asset-bun")
    forward = build_concept_catalogue([*first, *second], text_projection="semantic_text_v3")
    backward = build_concept_catalogue(
        [*second[::-1], *first[::-1]], text_projection="semantic_text_v3"
    )
    assert forward.sha256 == backward.sha256
    assert [item.concept_id for item in forward.concepts] == ["bun-cha", "pho-bo"]
    changed = build_concept_catalogue(
        [*simple_records("pho-bo", "Phở bò", description="Different"), *second],
        text_projection="semantic_text_v3",
    )
    assert changed.sha256 != forward.sha256
    other_projection = build_concept_catalogue(
        [*first, *second], text_projection="semantic_text_v2"
    )
    assert other_projection.sha256 != forward.sha256


def test_a_concept_with_no_retrievable_asset_is_not_listed() -> None:
    records = simple_records()
    records.append(wrap(concept_payload("lonely", "Lonely"), "lonely-v1"))
    records.append(
        wrap(asset_payload("asset-gone", ("as-pho-bo",), state=LifecycleState.WITHDRAWN), "ag-v1")
    )
    catalogue = build_concept_catalogue(records, text_projection="semantic_text_v3")
    assert [item.concept_id for item in catalogue.concepts] == ["pho-bo"]
    assert catalogue.concepts[0].asset_ids == ("asset-pho",)


@pytest.mark.parametrize(
    "mutate",
    ["draft_review", "retired_lifecycle", "withdrawn_assertion", "unverified_assertion"],
)
def test_unapproved_inactive_withdrawn_or_unverified_sources_are_ignored(mutate: str) -> None:
    concept, assertion, asset = simple_records()
    if mutate == "draft_review":
        concept = wrap(
            concept.payload,
            "c-draft",
            lifecycle=KnowledgeLifecycleState.DRAFT,
            review=ReviewDecision(state=ReviewState.DRAFT),
        )
    elif mutate == "retired_lifecycle":
        concept = wrap(
            concept_payload("pho-bo", "Phở bò", description="x"),
            "c-retired",
            lifecycle=KnowledgeLifecycleState.WITHDRAWN,
        )
    elif mutate == "withdrawn_assertion":
        assertion = wrap(assertion_payload("as-pho-bo", "pho-bo", withdrawn=True), "as-w")
    else:
        assertion = wrap(
            assertion_payload("as-pho-bo", "pho-bo", status=AssertionStatus.UNVERIFIED), "as-u"
        )
    with pytest.raises(ConceptCatalogueError, match="no retrievable concept"):
        build_concept_catalogue([concept, assertion, asset], text_projection="semantic_text_v3")


def test_an_assertion_of_another_concept_never_lends_its_asset() -> None:
    records = [
        *simple_records("pho-bo", "Phở bò", asset_id="asset-pho"),
        wrap(concept_payload("bun-cha", "Bún chả"), "bun-v1"),
    ]
    catalogue = build_concept_catalogue(records, text_projection="semantic_text_v3")
    assert [item.concept_id for item in catalogue.concepts] == ["pho-bo"]


def test_a_concept_the_merged_contract_refuses_is_skipped_and_counted() -> None:
    bad = simple_records("bad-one", "Two\nlines", asset_id="asset-bad")
    good = simple_records("pho-bo", "Phở bò", asset_id="asset-pho")
    catalogue = build_concept_catalogue([*bad, *good], text_projection="semantic_text_v3")
    assert [item.concept_id for item in catalogue.concepts] == ["pho-bo"]
    assert catalogue.skipped == 1


def test_an_empty_snapshot_and_a_non_semantic_projection_are_refused() -> None:
    with pytest.raises(ConceptCatalogueError, match="no retrievable concept"):
        build_concept_catalogue([], text_projection="semantic_text_v3")
    with pytest.raises(ConceptCatalogueError, match="semantic projection"):
        build_concept_catalogue(simple_records(), text_projection="canonical_json_v1")


def test_a_shared_asset_is_listed_under_each_of_its_concepts() -> None:
    records = [
        wrap(concept_payload("pho-bo", "Phở bò"), "c1"),
        wrap(concept_payload("bun-cha", "Bún chả"), "c2"),
        wrap(assertion_payload("as-1", "pho-bo"), "a1"),
        wrap(assertion_payload("as-2", "bun-cha"), "a2"),
        wrap(asset_payload("asset-shared", ("as-1", "as-2")), "s1"),
    ]
    catalogue = build_concept_catalogue(records, text_projection="semantic_text_v3")
    assert {item.concept_id: item.asset_ids for item in catalogue.concepts} == {
        "bun-cha": ("asset-shared",),
        "pho-bo": ("asset-shared",),
    }


def staged(project_tmp: Path, name: str = "catalog.sqlite") -> Any:
    settings = retrieval_settings(project_tmp, **FOLDED)
    records = [
        *simple_records("pho-bo", "Phở bò", description="Beef noodle soup", asset_id="asset-pho"),
        *simple_records("bun-cha", "Bún chả", description="Grilled pork", asset_id="asset-bun"),
        *simple_records("com-tam", "Cơm tấm", description="Broken rice", asset_id="asset-com"),
    ]
    catalogue = build_concept_catalogue(records, text_projection="semantic_text_v3")
    vectors = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.6, 0.0, 0.8)]
    return catalogue, vectors, settings, project_tmp / name


def test_the_staged_snapshot_holds_deny_all_records_and_one_row_per_concept(
    project_tmp: Path,
) -> None:
    catalogue, vectors, settings, path = staged(project_tmp)
    snapshot, retrieval = stage_catalogue_snapshot(catalogue, vectors, settings, snapshot_path=path)
    assert retrieval.snapshot_path == path
    assert [record.record_id for record in snapshot.records] == [
        item.concept_id for item in catalogue.concepts
    ]
    assert all(record.rights_policy.permissions == {} for record in snapshot.records)
    assert all(record.searchable_text for record in snapshot.records)


def test_staging_refuses_a_vector_count_or_projection_mismatch(project_tmp: Path) -> None:
    catalogue, vectors, settings, path = staged(project_tmp)
    with pytest.raises(ConceptCatalogueError, match="one document vector"):
        stage_catalogue_snapshot(catalogue, vectors[:-1], settings, snapshot_path=path)
    other = retrieval_settings(project_tmp, **{**FOLDED, "text_projection": "semantic_text_v2"})
    with pytest.raises(ConceptCatalogueError, match="another text projection"):
        stage_catalogue_snapshot(catalogue, vectors, other, snapshot_path=path)


def test_the_bulk_scorer_over_the_catalogue_matches_the_production_scorer(
    project_tmp: Path,
) -> None:
    """Lexical and dense scores of the catalogue scorer equal ``score_records_async`` (Q2)."""

    catalogue, vectors, settings, path = staged(project_tmp)
    snapshot, retrieval = stage_catalogue_snapshot(catalogue, vectors, settings, snapshot_path=path)
    active = ActiveCatalogue(catalogue, snapshot, WindowScorer(snapshot, retrieval))
    try:
        production = HybridReferenceRetriever(retrieval, RecordGateEvaluator())
        production.activate(snapshot)
        check = ProductionCheck(1)
        for text, vector in (
            ("phở bò", (1.0, 0.0, 0.0)),
            ("pho bo", (0.9, 0.1, 0.0)),
            ("bún", (0.0, 1.0, 0.0)),
            ("com tam", (0.6, 0.0, 0.8)),
            ("nothing matches zzqx", (0.0, 0.0, 1.0)),
        ):
            scored = asyncio.run(
                production.score_records_async(
                    text, vector, deadline_monotonic=time.monotonic() + 30.0
                )
            )
            cosines = active.scorer.cosines([vector])[0].tolist()
            check.compare(
                active.scorer.record_ids, cosines, active.scorer.lexical(text), scored.records
            )
        assert check.texts == 5
        assert check.max_cosine_difference <= COSINE_PARITY_TOLERANCE
        assert active.column == {"bun-cha": 0, "com-tam": 1, "pho-bo": 2}
        assert active.by_id["pho-bo"].asset_ids == ("asset-pho",)
    finally:
        active.close()


def test_forgetting_the_lexical_cache_keeps_the_scores_identical(project_tmp: Path) -> None:
    catalogue, vectors, settings, path = staged(project_tmp)
    active = activate_catalogue(catalogue, vectors, settings, snapshot_path=path)
    try:
        before = dict(active.scorer.lexical("phở bò"))
        assert active.scorer._lexical
        active.scorer.forget_lexical()
        assert not active.scorer._lexical
        assert dict(active.scorer.lexical("phở bò")) == before
    finally:
        active.close()
