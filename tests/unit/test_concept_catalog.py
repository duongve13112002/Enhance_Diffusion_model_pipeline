"""R3-CONCEPT-WIRING C2: the concept catalogue and its parity with the production scorer."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from image_correction.concept_catalog import (
    ActiveCatalogue,
    ConceptCatalogue,
    ConceptCatalogueError,
    IndexedAsset,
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
    RightsPolicyPayload,
    SourceDocumentPayload,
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
    RightsAction,
    RightsDecision,
    RightsPolicy,
)
from image_correction.rights_classes import RightsClassUse, RightsClassUses
from tests.unit.test_reference_retrieval import RecordGateEvaluator, retrieval_settings

NOW = datetime(2026, 10, 1, 8, 0, tzinfo=UTC)
SHA = "a" * 64
FOLDED = {
    "lexical_form": "exact_folded_unicode_v2",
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
    source_document_id: str = "source-1",
    predicate: str = "has_feature",
) -> AssertionPayload:
    return AssertionPayload(
        assertion=ReferenceAssertion(
            assertion_id=assertion_id,
            subject_id=concept_id,
            predicate=predicate,
            object_or_value=value,
            source_document_id=source_document_id,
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
    asset_id: str,
    assertion_ids: tuple[str, ...],
    *,
    state: LifecycleState = LifecycleState.ACTIVE,
    rights_policy_id: str = "rights-1",
) -> AssetPayload:
    return AssetPayload(
        asset=ReferenceAsset(
            asset_id=asset_id,
            version_id=f"{asset_id}-ref-v1",
            sha256=SHA,
            content_type="image/png",
            roles=(ReferenceRole.COMPONENT_EVIDENCE,),
            assertion_ids=assertion_ids,
            rights_policy_id=rights_policy_id,
            lifecycle_state=state,
        ),
        bundle_path=f"assets/{asset_id}.png",
        applicability_id="applicability-1",
        transfer_policy_id="transfer-1",
    )


def rights_payload(
    policy_id: str = "rights-1",
    *,
    index_text: RightsDecision | None = RightsDecision.GRANTED,
    expires_at: datetime | None = None,
    license_id: str | None = None,
) -> RightsPolicyPayload:
    permissions = {} if index_text is None else {RightsAction.INDEX_TEXT: index_text}
    return RightsPolicyPayload(
        rights_policy=RightsPolicy(
            policy_id=policy_id,
            version_id=f"{policy_id}-ref-v1",
            permissions=permissions,
            expires_at=expires_at,
            license_id=license_id,
        )
    )


def source_payload(source_document_id: str, asset_id: str) -> SourceDocumentPayload:
    return SourceDocumentPayload(
        source_document_id=source_document_id,
        title="Official standard",
        publisher_id="publisher-1",
        asset_id=asset_id,
        source_locator="urn:official:standard:2026",
        selector="page=1",
    )


def support_records(asset_id: str, *, policy_id: str = "rights-1") -> list[KnowledgeRecord]:
    """The rights policy (granting ``index_text``) and the source document of ``asset_id``."""

    return [
        wrap(rights_payload(policy_id), f"{policy_id}-v1"),
        wrap(source_payload(f"src-{asset_id}", asset_id), f"src-{asset_id}-v1"),
    ]


def simple_records(
    concept_id: str = "pho-bo",
    label: str = "Phở bò",
    *,
    description: str | None = "Beef noodle soup",
    asset_id: str = "asset-pho",
) -> list[KnowledgeRecord]:
    return [
        wrap(concept_payload(concept_id, label, description=description), f"{concept_id}-v1"),
        wrap(
            assertion_payload(f"as-{concept_id}", concept_id, source_document_id=f"src-{asset_id}"),
            f"as-{concept_id}-v1",
        ),
        wrap(asset_payload(asset_id, (f"as-{concept_id}",)), f"{asset_id}-v1"),
        *support_records(asset_id),
    ]


def catalogue_of(
    records: Sequence[KnowledgeRecord],
    *,
    text_projection: str = "semantic_text_v3",
    evaluated_at: datetime = NOW,
    rights_class_uses: RightsClassUses | None = None,
    indexed_assets: set[IndexedAsset] | None = None,
) -> ConceptCatalogue:
    return build_concept_catalogue(
        records,
        text_projection=text_projection,
        evaluated_at=evaluated_at,
        rights_class_uses={} if rights_class_uses is None else rights_class_uses,
        indexed_assets=indexed_assets,
    )


def asset_membership(records: Sequence[KnowledgeRecord]) -> set[IndexedAsset]:
    return {
        (row.payload.asset.asset_id, row.payload.asset.version_id, row.payload.asset.sha256)
        for row in records
        if isinstance(row.payload, AssetPayload)
    }


def test_index_membership_counts_complete_partial_and_zero_by_exact_asset() -> None:
    first = simple_records()
    complete = simple_records("rice", "Rice", asset_id="asset-rice")
    zero = simple_records("bun-cha", "Bún chả", asset_id="asset-bun")
    extra = wrap(asset_payload("asset-extra", ("as-pho-bo",)), "asset-extra-v1")
    wrong_digest = "0" * 64
    bun_id, bun_version, _ = next(iter(asset_membership(zero)))
    membership = (
        asset_membership(first) | asset_membership(complete) | {(bun_id, bun_version, wrong_digest)}
    )
    catalogue = catalogue_of([*first, *complete, *zero, extra], indexed_assets=membership)
    assert catalogue.by_id()["pho-bo"].asset_ids == ("asset-pho",)
    assert set(catalogue.by_id()) == {"pho-bo", "rice"}
    coverage = catalogue.coverage
    assert coverage is not None
    assert coverage.aggregate() == {
        "complete": 1,
        "partial": 1,
        "zero": 1,
        "indexed_links": 2,
        "excluded_links": 2,
    }
    assert coverage.pending_index
    assert coverage.excluded_by_reason == {"asset_not_indexed": 1, "asset_version_not_indexed": 1}


def test_old_asset_version_produces_zero_coverage_instead_of_an_offer() -> None:
    records = simple_records()
    asset_id, _, digest = next(iter(asset_membership(records)))
    catalogue = catalogue_of(records, indexed_assets={(asset_id, "old-version", digest)})
    assert catalogue.concepts == ()
    assert catalogue.coverage is not None
    assert catalogue.coverage.zero == 1
    assert catalogue.coverage.excluded_by_reason == {"asset_version_not_indexed": 1}


def test_a_concept_with_an_active_asset_is_listed_with_the_production_projection() -> None:
    catalogue = catalogue_of(simple_records())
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
    forward = catalogue_of([*first, *second])
    backward = catalogue_of([*second[::-1], *first[::-1]])
    assert forward.sha256 == backward.sha256
    assert [item.concept_id for item in forward.concepts] == ["bun-cha", "pho-bo"]
    changed = catalogue_of([*simple_records("pho-bo", "Phở bò", description="Different"), *second])
    assert changed.sha256 != forward.sha256
    other_projection = catalogue_of([*first, *second], text_projection="semantic_text_v2")
    assert other_projection.sha256 != forward.sha256


def test_a_concept_with_no_retrievable_asset_is_not_listed() -> None:
    records = simple_records()
    records.append(wrap(concept_payload("lonely", "Lonely"), "lonely-v1"))
    records.append(
        wrap(asset_payload("asset-gone", ("as-pho-bo",), state=LifecycleState.WITHDRAWN), "ag-v1")
    )
    catalogue = catalogue_of(records)
    assert [item.concept_id for item in catalogue.concepts] == ["pho-bo"]
    assert catalogue.concepts[0].asset_ids == ("asset-pho",)


@pytest.mark.parametrize(
    "mutate",
    ["draft_review", "retired_lifecycle", "withdrawn_assertion", "unverified_assertion"],
)
def test_unapproved_inactive_withdrawn_or_unverified_sources_are_ignored(mutate: str) -> None:
    concept, assertion, asset, *support = simple_records()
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
        catalogue_of([concept, assertion, asset, *support])


def test_an_assertion_of_another_concept_never_lends_its_asset() -> None:
    records = [
        *simple_records("pho-bo", "Phở bò", asset_id="asset-pho"),
        wrap(concept_payload("bun-cha", "Bún chả"), "bun-v1"),
    ]
    catalogue = catalogue_of(records)
    assert [item.concept_id for item in catalogue.concepts] == ["pho-bo"]


def test_a_concept_the_merged_contract_refuses_is_skipped_and_counted() -> None:
    bad = simple_records("bad-one", "Two\nlines", asset_id="asset-bad")
    good = simple_records("pho-bo", "Phở bò", asset_id="asset-pho")
    catalogue = catalogue_of([*bad, *good])
    assert [item.concept_id for item in catalogue.concepts] == ["pho-bo"]
    assert catalogue.skipped == 1


def test_an_empty_snapshot_and_a_non_semantic_projection_are_refused() -> None:
    with pytest.raises(ConceptCatalogueError, match="no retrievable concept"):
        catalogue_of([])
    with pytest.raises(ConceptCatalogueError, match="semantic projection"):
        catalogue_of(simple_records(), text_projection="canonical_json_v1")


def test_a_shared_asset_is_listed_under_each_of_its_concepts() -> None:
    records = [
        wrap(concept_payload("pho-bo", "Phở bò"), "c1"),
        wrap(concept_payload("bun-cha", "Bún chả"), "c2"),
        wrap(assertion_payload("as-1", "pho-bo", source_document_id="src-asset-shared"), "a1"),
        wrap(assertion_payload("as-2", "bun-cha", source_document_id="src-asset-shared"), "a2"),
        wrap(asset_payload("asset-shared", ("as-1", "as-2")), "s1"),
        *support_records("asset-shared"),
    ]
    catalogue = catalogue_of(records)
    assert {item.concept_id: item.asset_ids for item in catalogue.concepts} == {
        "bun-cha": ("asset-shared",),
        "pho-bo": ("asset-shared",),
    }


def records_with_policy(
    policy: RightsPolicyPayload | None, *, review_state: ReviewState = ReviewState.APPROVED
) -> list[KnowledgeRecord]:
    """The simple corpus with its asset policy replaced (``None``: no policy record at all)."""

    concept, assertion, asset, _granted, source = simple_records()
    if policy is None:
        return [concept, assertion, asset, source]
    approved = review_state is ReviewState.APPROVED
    review = (
        ReviewDecision(state=review_state, reviewed_by="r-1", reviewed_at=NOW)
        if approved
        else ReviewDecision(state=review_state)
    )
    lifecycle = KnowledgeLifecycleState.ACTIVE if approved else KnowledgeLifecycleState.DRAFT
    return [
        concept,
        assertion,
        asset,
        source,
        wrap(policy, "rights-x", lifecycle=lifecycle, review=review),
    ]


def assert_not_listed(records: Sequence[KnowledgeRecord], **changes: Any) -> None:
    with pytest.raises(ConceptCatalogueError, match="no retrievable concept"):
        catalogue_of(records, **changes)


@pytest.mark.parametrize("decision", [None, RightsDecision.DENIED, RightsDecision.UNKNOWN])
def test_an_asset_whose_policy_does_not_grant_text_indexing_is_not_listed(
    decision: RightsDecision | None,
) -> None:
    """``None`` leaves the permission out: an omitted permission denies (production rule)."""

    assert_not_listed(records_with_policy(rights_payload(index_text=decision)))


def test_a_granted_policy_lists_the_asset_and_an_unexpiring_one_sets_no_horizon() -> None:
    catalogue = catalogue_of(records_with_policy(rights_payload()))
    assert [item.asset_ids for item in catalogue.concepts] == [("asset-pho",)]
    assert catalogue.rights_horizon is None


def test_an_expired_policy_is_not_listed_and_a_live_one_sets_the_horizon() -> None:
    expiry = NOW + timedelta(hours=1)
    live = records_with_policy(rights_payload(expires_at=expiry))
    assert catalogue_of(live).rights_horizon == expiry
    assert_not_listed(live, evaluated_at=expiry)
    assert_not_listed(live, evaluated_at=expiry + timedelta(seconds=1))
    assert_not_listed(records_with_policy(rights_payload(expires_at=NOW - timedelta(seconds=1))))


def test_the_horizon_is_the_first_expiry_among_the_policies_that_admitted_something() -> None:
    soon, later = NOW + timedelta(hours=1), NOW + timedelta(hours=5)
    records = [
        *simple_records("pho-bo", "Phở bò", asset_id="asset-pho"),
        wrap(concept_payload("bun-cha", "Bún chả"), "c2"),
        wrap(assertion_payload("as-2", "bun-cha", source_document_id="src-asset-bun"), "a2"),
        wrap(asset_payload("asset-bun", ("as-2",), rights_policy_id="rights-late"), "s2"),
        wrap(rights_payload("rights-late", expires_at=later), "rl"),
        wrap(source_payload("src-asset-bun", "asset-bun"), "sb"),
        # An expired policy that admitted nothing never sets the horizon.
        wrap(rights_payload("rights-unused", expires_at=NOW - timedelta(days=1)), "ru"),
    ]
    assert catalogue_of(records).rights_horizon == later
    earlier = [record for record in records if record.record_id != "rights-late"]
    earlier.append(wrap(rights_payload("rights-late", expires_at=soon), "rl2"))
    assert catalogue_of(earlier).rights_horizon == soon


def test_the_horizon_is_the_earliest_of_several_policies_that_expire_at_once() -> None:
    """R3-CONCEPT-BUDGET D1: two admitted policies expire at different times (min, not max)."""

    soon, later = NOW + timedelta(hours=1), NOW + timedelta(hours=5)

    def records(own_expiry: datetime, source_expiry: datetime) -> list[KnowledgeRecord]:
        return [
            wrap(concept_payload("pho-bo", "Phở bò"), "c1"),
            wrap(assertion_payload("as-1", "pho-bo", source_document_id="src-doc"), "a1"),
            wrap(asset_payload("asset-pho", ("as-1",), rights_policy_id="rights-own"), "s1"),
            wrap(rights_payload("rights-own", expires_at=own_expiry), "r1"),
            wrap(asset_payload("asset-src", (), rights_policy_id="rights-src"), "s2"),
            wrap(source_payload("src-doc", "asset-src"), "d1"),
            wrap(rights_payload("rights-src", expires_at=source_expiry), "r2"),
            # A third concept under a policy that never expires sets no horizon of its own.
            *simple_records("bun-cha", "Bún chả", asset_id="asset-bun"),
        ]

    # The source-evidence policy lapses first, then the asset's own policy does.
    assert catalogue_of(records(later, soon)).rights_horizon == soon
    assert catalogue_of(records(soon, later)).rights_horizon == soon
    assert catalogue_of(records(later, later)).rights_horizon == later


def test_a_missing_inactive_or_foreign_policy_never_lists_the_asset() -> None:
    assert_not_listed(records_with_policy(None))
    assert_not_listed(records_with_policy(rights_payload(), review_state=ReviewState.DRAFT))
    concept, assertion, _asset, _rights, source = simple_records()
    dangling = wrap(asset_payload("asset-pho", ("as-pho-bo",), rights_policy_id="pho-bo"), "ad")
    assert_not_listed([concept, assertion, dangling, source])


def test_a_naive_evaluation_time_is_refused() -> None:
    with pytest.raises(ConceptCatalogueError, match="timezone"):
        catalogue_of(simple_records(), evaluated_at=datetime(2026, 10, 1, 8, 0))


def test_the_rights_class_of_a_policy_must_permit_text_indexing() -> None:
    records = records_with_policy(rights_payload(license_id="rights-class:restricted"))
    assert_not_listed(records)
    assert_not_listed(records, rights_class_uses={"restricted": frozenset()})
    assert_not_listed(records, rights_class_uses={"other": frozenset({RightsClassUse.TEXT_INDEX})})
    kept = catalogue_of(
        records, rights_class_uses={"restricted": frozenset({RightsClassUse.TEXT_INDEX})}
    )
    assert [item.concept_id for item in kept.concepts] == ["pho-bo"]


def source_records(
    *, source_policy: RightsPolicyPayload | None, link_source: bool = True
) -> list[KnowledgeRecord]:
    """A granted asset whose assertion cites a source document held by a second asset."""

    return [
        wrap(concept_payload("pho-bo", "Phở bò"), "c1"),
        wrap(assertion_payload("as-1", "pho-bo", source_document_id="src-doc"), "a1"),
        wrap(asset_payload("asset-pho", ("as-1",)), "s1"),
        wrap(rights_payload(), "r1"),
        wrap(asset_payload("asset-src", (), rights_policy_id="rights-src"), "s2"),
        *([wrap(source_payload("src-doc", "asset-src"), "d1")] if link_source else []),
        *([] if source_policy is None else [wrap(source_policy, "r2")]),
    ]


def test_the_policy_of_the_source_evidence_gates_the_assertion_too() -> None:
    granted = catalogue_of(source_records(source_policy=rights_payload("rights-src")))
    assert [item.concept_id for item in granted.concepts] == ["pho-bo"]
    for denied in (
        rights_payload("rights-src", index_text=RightsDecision.DENIED),
        rights_payload("rights-src", index_text=None),
        rights_payload("rights-src", expires_at=NOW),
        rights_payload("rights-src", license_id="rights-class:restricted"),
    ):
        assert_not_listed(source_records(source_policy=denied))
    assert_not_listed(source_records(source_policy=None))
    assert_not_listed(source_records(source_policy=rights_payload("rights-src"), link_source=False))


def test_the_own_policy_of_the_asset_gates_it_whatever_its_source_evidence_grants() -> None:
    records = [
        wrap(concept_payload("pho-bo", "Phở bò"), "c1"),
        wrap(assertion_payload("as-1", "pho-bo", source_document_id="src-doc"), "a1"),
        wrap(asset_payload("asset-pho", ("as-1",), rights_policy_id="rights-own"), "s1"),
        wrap(rights_payload("rights-own", index_text=RightsDecision.DENIED), "r1"),
        wrap(asset_payload("asset-src", (), rights_policy_id="rights-src"), "s2"),
        wrap(source_payload("src-doc", "asset-src"), "d1"),
        wrap(rights_payload("rights-src"), "r2"),
    ]
    assert_not_listed(records)


def test_a_denied_asset_lends_neither_its_fact_nor_its_id_to_a_shared_concept() -> None:
    records = [
        wrap(concept_payload("pho-bo", "Phở bò"), "c1"),
        wrap(
            assertion_payload(
                "as-ok",
                "pho-bo",
                value="broth-clear",
                source_document_id="src-ok",
                predicate="depicts",
            ),
            "a1",
        ),
        wrap(
            assertion_payload(
                "as-dead",
                "pho-bo",
                value="secret-recipe",
                source_document_id="src-dead",
                predicate="depicts",
            ),
            "a2",
        ),
        wrap(asset_payload("asset-ok", ("as-ok",)), "s1"),
        wrap(asset_payload("asset-dead", ("as-dead",), rights_policy_id="rights-dead"), "s2"),
        wrap(rights_payload(), "r1"),
        wrap(rights_payload("rights-dead", index_text=RightsDecision.DENIED), "r2"),
        wrap(source_payload("src-ok", "asset-ok"), "d1"),
        wrap(source_payload("src-dead", "asset-dead"), "d2"),
    ]
    (item,) = catalogue_of(records).concepts
    assert item.asset_ids == ("asset-ok",)
    assert "broth-clear" in item.text
    assert "secret-recipe" not in item.text


def staged(project_tmp: Path, name: str = "catalog.sqlite") -> Any:
    settings = retrieval_settings(project_tmp, **FOLDED)
    records = [
        *simple_records("pho-bo", "Phở bò", description="Beef noodle soup", asset_id="asset-pho"),
        *simple_records("bun-cha", "Bún chả", description="Grilled pork", asset_id="asset-bun"),
        *simple_records("com-tam", "Cơm tấm", description="Broken rice", asset_id="asset-com"),
    ]
    catalogue = catalogue_of(records)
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
