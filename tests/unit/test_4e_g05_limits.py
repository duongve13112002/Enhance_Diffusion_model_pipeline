"""Knowledge-contract and retrieval ceilings that G05 of the ratchet turn 4E removes (R-261).

Decisions 315, 700, 702. Each limit below was a source constant or a bare ``max_length``/``le``
on a record, a body or a profile key. The profile value (``knowledge.api.curation_limits``,
``knowledge.index`` weights, ``dimensions``) is now the only limit; a stored record keeps its
bytes (``HEAD_DIGESTS`` were recorded on HEAD before the edit), and an absent or invalid profile
value is still refused.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from image_correction import knowledge_contracts as contracts
from image_correction.config import (
    KnowledgeApiSettings,
    KnowledgeCurationLimits,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.knowledge_api import (
    ConflictCreateBody,
    ConflictDismissalBody,
    KnowledgeApiError,
    RegionCreateBody,
    ReviewDecisionBody,
    SupersessionBody,
    _check_conflict_limits,
)
from image_correction.knowledge_auto_bundles import AutoThresholdSet, threshold_set_digest
from image_correction.knowledge_contracts import (
    ApplicabilityPayload,
    AssetPayload,
    AssetRegionPayload,
    ConflictPayload,
    FacetState,
    FacetValue,
    KnowledgeDomain,
    KnowledgeLifecycleState,
    KnowledgeRecord,
    NormalizedRegionBox,
    ProvenanceActivityPayload,
    PublisherPayload,
    ReviewDecision,
    ReviewState,
    SourceDocumentPayload,
    knowledge_payload_sha256,
)
from image_correction.knowledge_runtime import assemble_knowledge_runtime_settings
from image_correction.reference_retrieval import HybridRetrievalSettings, RetrievalRecord
from image_correction.references import ReferenceAsset, ReferenceRole
from tests.support.embedding_service_profile import managed_knowledge_dev_payload
from tests.support.tracked_configs import tracked_configs
from tests.unit import test_knowledge_auto_bundles as pure
from tests.unit.test_reference_retrieval import record as retrieval_helper
from tests.unit.test_reference_retrieval import retrieval_settings

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 9, 19, 8, 0, tzinfo=UTC)
SHA = "a" * 64
BAD_NUMBERS: tuple[Any, ...] = (0, -1, True, None, 1.5, "7")

# Old widths that stored records may hold; the digests were computed on HEAD before the edit.
OLD_WIDTHS = {
    "review_reason": 4_096,
    "facet_value": 1_024,
    "publisher_name": 1_024,
    "authority_tier": 128,
    "jurisdiction": 256,
    "title": 2_048,
    "selector": 4_096,
    "locator": 4_096,
    "activity_type": 128,
    "method": 1_024,
    "label": 1_024,
    "summary": 4_096,
    "resolution_reason": 4_096,
    "dismissal_reason": 4_096,
    "region_links": 256,
    "members": 256,
}


def record(payload: Any, version: str, review: ReviewDecision | None = None) -> KnowledgeRecord:
    return KnowledgeRecord(
        record_id=contracts.payload_identity(payload),
        version_id=version,
        domain=KnowledgeDomain.OTHER,
        revision_number=1,
        revision_of=None,
        created_at=NOW,
        created_by="curator-1",
        lifecycle_state=(
            KnowledgeLifecycleState.REJECTED
            if review is not None and review.state is ReviewState.REJECTED
            else KnowledgeLifecycleState.ACTIVE
        ),
        review=review
        or ReviewDecision(state=ReviewState.APPROVED, reviewed_by="reviewer-1", reviewed_at=NOW),
        payload_sha256=knowledge_payload_sha256(payload),
        payload=payload,
    )


def box() -> NormalizedRegionBox:
    return NormalizedRegionBox(x0=0.0, y0=0.0, x1=0.5, y1=0.5)


def region_payload(*, label: str = "badge", links: int = 0) -> AssetRegionPayload:
    return AssetRegionPayload(
        region_id="region-1",
        asset_id="asset-1",
        asset_version_id="asset-v1",
        asset_sha256=SHA,
        label=label,
        role=ReferenceRole.COMPONENT_EVIDENCE,
        geometry=box(),
        selector=box().selector,
        concept_ids=tuple(f"c-{i}" for i in range(links)),
    )


def conflict_payload(
    members: int = 2,
    *,
    summary: str = "Dispute",
    resolution_reason: str | None = None,
    dismissal_reason: str | None = None,
) -> ConflictPayload:
    ids = tuple(f"m-{i}" for i in range(members))
    resolution = (
        {"winning_record_id": "m-0", "reason": resolution_reason}
        if resolution_reason is not None
        else None
    )
    return ConflictPayload.model_validate(
        {
            "conflict_id": "conflict-1",
            "conflict_type": "identity",
            "member_record_ids": ids,
            "member_version_ids": {item: f"v-{item}" for item in ids},
            "summary": summary,
            "resolution": resolution,
            "dismissal_reason": dismissal_reason,
        }
    )


def old_width_records() -> dict[str, KnowledgeRecord]:
    """One record per touched field at the old maximum width."""

    w = OLD_WIDTHS
    rejected = ReviewDecision(
        state=ReviewState.REJECTED,
        reviewed_by="reviewer-1",
        reviewed_at=NOW,
        reason="r" * w["review_reason"],
    )
    https = "https://example.org/" + "p" * (w["locator"] - len("https://example.org/"))
    return {
        "review_reason": record(
            PublisherPayload(publisher_id="publisher-1", name="n", authority_tier="official"),
            "v1",
            rejected,
        ),
        "publisher": record(
            PublisherPayload(
                publisher_id="publisher-2",
                name="n" * w["publisher_name"],
                authority_tier="t" * w["authority_tier"],
                jurisdiction="j" * w["jurisdiction"],
            ),
            "v2",
        ),
        "source": record(
            SourceDocumentPayload(
                source_document_id="source-1",
                title="t" * w["title"],
                publisher_id="publisher-2",
                asset_id="asset-1",
                source_locator=https,
                selector="s" * w["selector"],
            ),
            "v3",
        ),
        "activity": record(
            ProvenanceActivityPayload(
                activity_id="activity-1",
                activity_type="a" * w["activity_type"],
                agent_id="agent-1",
                method="m" * w["method"],
            ),
            "v4",
        ),
        "facet": record(
            ApplicabilityPayload(
                applicability_id="applicability-1",
                subject_id="asset-1",
                facets={"k": FacetValue(state=FacetState.KNOWN, value="f" * w["facet_value"])},
            ),
            "v5",
        ),
        "region": record(
            region_payload(label="l" * w["label"], links=w["region_links"]),
            "v6",
        ),
        "conflict": record(
            conflict_payload(
                w["members"],
                summary="s" * w["summary"],
                resolution_reason="x" * w["resolution_reason"],
            ),
            "v7",
        ),
        "dismissed": record(
            conflict_payload(2, dismissal_reason="d" * w["dismissal_reason"]),
            "v8",
        ),
    }


def record_digest(item: KnowledgeRecord) -> str:
    dumped = json.dumps(item.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(dumped.encode("utf-8")).hexdigest() + ":" + item.etag


HEAD_DIGESTS: dict[str, str] = {
    "review_reason": (
        "867d2d28814570b8f749d3e9d4457c821a26078e9a37ffb30c1fd0da6174b204:"
        "ec45032565227e4ddd12998a8360463137601e85ce0eafefe36341afd18110a4"
    ),
    "publisher": (
        "535a326b37082b6b449b4eb5977047fadefc1af3b501cc666f1ba0ec3b915e21:"
        "32fa78cd57143f806dfbc3a76755b39dd4d8c9902f0365f6d8738b3127e6238f"
    ),
    "source": (
        "e6fc8e6ad7bcf006d8997e84680ba13bc56bf8594a288ca25fec30a69c85fe4e:"
        "ab8c4f59f803998374025d190c31e9c1215790905333b48104d60be4d9b6d55a"
    ),
    "activity": (
        "22cb2c3c48d4d455f71ceff1b9243cec3b824bb952801550c9a38f3226e347bd:"
        "e3b61dadc05175a0f3d89e1e9d730a8b59bc756415d9d47ff2332a5ceb11093b"
    ),
    "facet": (
        "9f1b4edb6038500003784a25e83c7e53108eacd0e4cf45cab3773dfc1af8ce74:"
        "326253deb3bfcfdcf2166aa5b8029586ac47521253ae3d662dffdb60306b30cf"
    ),
    "region": (
        "bb57342a444a10fe1343283214f08f81fc28b85fa4f66096b5bc940d2a8c9882:"
        "53d9a297ed0d0fb542bb88dbc55e90d4d7dc208ab7f1810fa1933ea04d7a93ff"
    ),
    "conflict": (
        "ecff57d0457954f582b89d5abe40edaa8c11c42a6e12d2a174af1cad03b1d7f3:"
        "a3d669743fa03827b03f6ecd60d6babcfcd2aae3d72d4e85bcb3dbcd9e3a5c3d"
    ),
    "dismissed": (
        "e376b77b977671cc989d72b43e82797e5360d5a000f97d9634b80b9ae4069ac9:"
        "ee4cef257eeba85193cf1705b0afc654c2492d6df52691e35236936cf17dea9d"
    ),
}


def test_old_width_records_read_with_the_digests_recorded_on_head() -> None:
    """Decision 702: a record at the old maximum reads, and its bytes and etag did not move."""

    built = old_width_records()
    assert set(built) == set(HEAD_DIGESTS)
    for name, item in built.items():
        reloaded = KnowledgeRecord.model_validate(item.model_dump(mode="python"))
        assert record_digest(reloaded) == HEAD_DIGESTS[name], name


# Rows 117-130: free-text widths of the knowledge-v1 payloads.
BEYOND = {
    "review_reason": 4_097,
    "facet_value": 1_025,
    "title": 2_049,
    "publisher_name": 1_025,
    "authority_tier": 129,
    "jurisdiction": 257,
    "selector": 4_097,
    "locator": 4_097,
    "activity_type": 129,
    "method": 1_025,
    "label": 1_025,
}


def test_text_fields_above_the_old_widths_are_accepted() -> None:
    for extra in (BEYOND, dict.fromkeys(BEYOND, 20_000)):
        rejected = ReviewDecision(
            state=ReviewState.REJECTED,
            reviewed_by="r",
            reviewed_at=NOW,
            reason="r" * extra["review_reason"],
        )
        assert rejected.reason is not None and len(rejected.reason) == extra["review_reason"]
        facet = FacetValue(state=FacetState.KNOWN, value="f" * extra["facet_value"])
        assert facet.value is not None and len(facet.value) == extra["facet_value"]
        publisher = PublisherPayload(
            publisher_id="p",
            name="n" * extra["publisher_name"],
            authority_tier="t" * extra["authority_tier"],
            jurisdiction="j" * extra["jurisdiction"],
        )
        assert len(publisher.name) == extra["publisher_name"]
        locator = "https://example.org/" + "p" * extra["locator"]
        source = SourceDocumentPayload(
            source_document_id="s",
            title="t" * extra["title"],
            publisher_id="p",
            asset_id="a",
            source_locator=locator,
            selector="x" * extra["selector"],
        )
        assert len(source.title) == extra["title"]
        activity = ProvenanceActivityPayload(
            activity_id="a",
            activity_type="t" * extra["activity_type"],
            agent_id="g",
            method="m" * extra["method"],
        )
        assert len(activity.method) == extra["method"]
        assert len(region_payload(label="l" * extra["label"]).label) == extra["label"]


def test_asset_bundle_path_above_the_old_width_is_accepted_and_still_validated() -> None:
    asset = ReferenceAsset(
        asset_id="asset-1",
        version_id="asset-reference-v1",
        sha256=SHA,
        content_type="image/png",
        roles=(ReferenceRole.COMPONENT_EVIDENCE,),
        assertion_ids=("assertion-1",),
        rights_policy_id="rights-1",
    )
    for length in (4_096, 4_097, 20_000):
        path = "assets/" + "d" * (length - len("assets/"))
        payload = AssetPayload(
            asset=asset, bundle_path=path, applicability_id="a", transfer_policy_id="t"
        )
        assert payload.bundle_path == path
    for bad in ("", "../x", "/abs", "a\\b", "https://x/y", "//host/x"):
        with pytest.raises(ValidationError):
            AssetPayload(asset=asset, bundle_path=bad, applicability_id="a", transfer_policy_id="t")


@pytest.mark.parametrize("bad", ["", None, 5, True])
def test_text_fields_still_refuse_empty_and_non_text(bad: Any) -> None:
    with pytest.raises(ValidationError):
        PublisherPayload.model_validate(
            {"publisher_id": "p", "name": bad, "authority_tier": "official"}
        )
    with pytest.raises(ValidationError):
        FacetValue.model_validate({"state": "known", "value": bad})


def test_rejected_review_still_needs_a_reason() -> None:
    with pytest.raises(ValidationError):
        ReviewDecision(state=ReviewState.REJECTED, reviewed_by="r", reviewed_at=NOW)


# Rows 160, 161, 449, 156: counts and sizes of the curation records.
def test_region_links_and_conflict_members_above_the_old_ceiling_are_records() -> None:
    assert len(region_payload(links=257).concept_ids) == 257
    assert len(region_payload(links=1_000).concept_ids) == 1_000
    assert len(conflict_payload(257).member_record_ids) == 257
    assert len(conflict_payload(1_000).member_record_ids) == 1_000
    assert len(conflict_payload(summary="s" * 4_097).summary) == 4_097


def test_conflict_payload_above_the_old_byte_ceiling_is_a_record() -> None:
    ids = tuple(f"{i:03d}-" + "r" * 120 for i in range(200))
    pins = {item: f"{i:03d}-" + "v" * 120 for i, item in enumerate(ids)}
    payload = ConflictPayload(
        conflict_id="conflict-1",
        conflict_type="identity",
        member_record_ids=ids,
        member_version_ids=pins,
        summary="Dispute",
    )
    assert len(contracts.canonical_json_bytes(payload.model_dump(mode="python"))) > 65_536


def test_curation_record_structure_is_still_refused() -> None:
    assert region_payload().label == "badge"
    with pytest.raises(ValidationError):
        AssetRegionPayload.model_validate(
            {**region_payload().model_dump(mode="python"), "concept_ids": ("same", "same")}
        )
    with pytest.raises(ValidationError):
        conflict_payload(1)
    with pytest.raises(ValidationError):
        ConflictPayload.model_validate(
            {**conflict_payload().model_dump(mode="python"), "member_record_ids": ("m-0", "m-0")}
        )
    with pytest.raises(ValidationError):
        ConflictPayload.model_validate(
            {**conflict_payload().model_dump(mode="python"), "member_version_ids": {"m-0": "v"}}
        )


def test_the_removed_curation_constants_are_gone() -> None:
    for name in (
        "MAX_REGION_LINKS",
        "MAX_CONFLICT_MEMBERS",
        "MAX_CONFLICT_SUMMARY_CHARS",
        "MAX_CONFLICT_PAYLOAD_BYTES",
        "MAX_REGIONS_PER_ASSET",
    ):
        assert not hasattr(contracts, name), name


# API bodies copy the record widths (G04 rows 22, 23, 25, 26).
def test_api_bodies_accept_text_above_the_old_widths() -> None:
    long = "x" * 5_000
    assert ReviewDecisionBody.model_validate({"state": "rejected", "reason": long}).reason == long
    assert ConflictDismissalBody.model_validate({"reason": long}).reason == long
    assert (
        SupersessionBody.model_validate({"supersedingRecordId": "m-0", "reason": long}).reason
        == long
    )
    body = RegionCreateBody.model_validate(
        {
            "mapping_version": "curator-mapping-v1",
            "label": "l" * 5_000,
            "role": "component_evidence",
            "geometry": {"x0": 0.0, "y0": 0.0, "x1": 0.5, "y1": 0.5},
            "concept_ids": [f"c-{i}" for i in range(300)],
            "assertion_ids": [f"a-{i}" for i in range(300)],
        }
    )
    assert len(body.label) == 5_000 and len(body.concept_ids) == 300


def test_api_conflict_body_accepts_members_above_the_old_ceiling_and_summary() -> None:
    ids = [f"m-{i}" for i in range(300)]
    body = ConflictCreateBody.model_validate(
        {
            "mapping_version": "curator-mapping-v1",
            "conflict_type": "identity",
            "member_record_ids": ids,
            "member_version_ids": {item: f"v-{item}" for item in ids},
            "summary": "s" * 5_000,
        }
    )
    assert len(body.member_record_ids) == 300 and len(body.summary) == 5_000


@pytest.mark.parametrize(
    "bad",
    [
        {"reason": ""},
        {"reason": None},
        {"reason": 5},
        {},
    ],
)
def test_api_bodies_still_refuse_empty_or_missing_reasons(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ConflictDismissalBody.model_validate(bad)


def test_rejection_body_without_reason_is_refused() -> None:
    with pytest.raises(ValidationError):
        ReviewDecisionBody.model_validate({"state": "rejected"})


def api_settings(**limits: Any) -> KnowledgeApiSettings:
    base = knowledge_api_section()
    base["curation_limits"] = {**base["curation_limits"], **limits}
    return KnowledgeApiSettings.model_validate(base)


def dev_profile() -> dict[str, Any]:
    loaded = yaml.safe_load((ROOT / "configs/dev.yaml").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def knowledge_api_section() -> dict[str, Any]:
    return copy.deepcopy(dev_profile()["knowledge"]["api"])


def curation_limits() -> dict[str, Any]:
    return knowledge_api_section()["curation_limits"]


def with_value(data: dict[str, Any], key: str, value: Any) -> dict[str, Any]:
    return {**data, key: value}


def without(data: dict[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in data.items() if k != key}


LIMIT_KEYS = (
    ("max_region_links", 1, 256),
    ("max_conflict_members", 2, 256),
    ("max_conflict_summary_chars", 1, 4_096),
    ("max_conflict_payload_bytes", 1, 65_536),
)


@pytest.mark.parametrize(("key", "floor", "old"), LIMIT_KEYS)
def test_curation_profile_value_above_the_old_ceiling_loads(key: str, floor: int, old: int) -> None:
    for value in (old, old + 1, 10 * old):
        loaded = KnowledgeCurationLimits.model_validate(with_value(curation_limits(), key, value))
        assert getattr(loaded, key) == value
    assert getattr(KnowledgeCurationLimits.model_validate(curation_limits()), key) <= old


@pytest.mark.parametrize(("key", "floor", "old"), LIMIT_KEYS)
def test_curation_profile_value_refusals(key: str, floor: int, old: int) -> None:
    bad_values = [*BAD_NUMBERS, floor - 1]
    for bad in bad_values:
        with pytest.raises(ValidationError):
            KnowledgeCurationLimits.model_validate(with_value(curation_limits(), key, bad))
    with pytest.raises(ValidationError):
        KnowledgeCurationLimits.model_validate(without(curation_limits(), key))


def test_conflict_limits_follow_the_profile_value() -> None:
    """The API check is the only limit now: 300 members pass a profile of 300, 301 are named."""

    settings = api_settings(max_conflict_members=300, max_conflict_payload_bytes=10**7)
    _check_conflict_limits(conflict_payload(300), settings)
    with pytest.raises(KnowledgeApiError) as raised:
        _check_conflict_limits(conflict_payload(301), settings)
    assert raised.value.code == "conflict_members_exceeded"
    tight = api_settings(max_conflict_summary_chars=5_000, max_conflict_payload_bytes=10**7)
    _check_conflict_limits(conflict_payload(summary="s" * 5_000), tight)
    with pytest.raises(KnowledgeApiError) as raised:
        _check_conflict_limits(conflict_payload(summary="s" * 5_001), tight)
    assert raised.value.code == "conflict_summary_exceeded"
    roomy = api_settings(max_conflict_payload_bytes=200_000, max_conflict_summary_chars=5_000)
    big = conflict_payload(summary="z" * 4_096, resolution_reason="y" * 4_096)
    _check_conflict_limits(big, roomy)
    small = api_settings(max_conflict_payload_bytes=1_024, max_conflict_summary_chars=5_000)
    with pytest.raises(KnowledgeApiError) as raised:
        _check_conflict_limits(big, small)
    assert raised.value.code == "conflict_payload_exceeded"


def test_committed_profiles_keep_today_values_below_the_old_ceiling() -> None:
    old = {key: ceiling for key, _, ceiling in LIMIT_KEYS}
    seen = 0
    for path in tracked_configs(ROOT):
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        node = (
            loaded.get("knowledge", {}).get("api", {}).get("curation_limits")
            if isinstance(loaded, dict) and isinstance(loaded.get("knowledge"), dict)
            else None
        )
        if not isinstance(node, dict):
            continue
        for key, ceiling in old.items():
            if key in node:
                seen += 1
                assert node[key] <= ceiling, (path, key)
    assert seen >= 4


# Rows 148, 193, 194 and the searchable_text sibling: retrieval record widths.
def retrieval_record(**changes: Any) -> RetrievalRecord:
    base = retrieval_helper("r1", "text", (1.0, 0.0, 0.0))
    return RetrievalRecord.model_validate({**base.model_dump(mode="python"), **changes})


def test_retrieval_text_documents_above_the_old_width_are_accepted() -> None:
    for length in (1_048_576, 1_048_577, 3_000_000):
        item = retrieval_record(
            searchable_text="t" * length, evidence_document="e" * length, image_vector=None
        )
        assert len(item.searchable_text) == length == len(item.evidence_document)


@pytest.mark.parametrize("field", ["searchable_text", "evidence_document"])
@pytest.mark.parametrize("bad", ["", None, 5, True])
def test_retrieval_text_documents_still_refuse_empty_and_non_text(field: str, bad: Any) -> None:
    with pytest.raises(ValidationError):
        retrieval_record(**{field: bad})


def test_retrieval_vectors_above_the_old_width_follow_the_dimension() -> None:
    for dimension in (65_536, 65_537, 100_000):
        vector = tuple(1.0 for _ in range(dimension))
        item = retrieval_record(vector=vector, image_vector=vector)
        assert len(item.vector) == dimension == len(item.image_vector or ())
    with pytest.raises(ValidationError):
        retrieval_record(vector=(1.0,) * 65_537, image_vector=(1.0,) * 65_536)


@pytest.mark.parametrize("bad", [(), (0.0, 0.0), (float("nan"), 1.0), (float("inf"), 1.0)])
def test_retrieval_vector_refusals_stay(bad: tuple[float, ...]) -> None:
    with pytest.raises(ValidationError):
        retrieval_record(vector=bad, image_vector=None)
    with pytest.raises(ValidationError):
        retrieval_record(image_vector=bad)


def test_retrieval_snapshot_dimension_check_is_the_profile_value(project_tmp: Path) -> None:
    for dimension in (65_536, 65_537):
        assert retrieval_settings(project_tmp, dimensions=dimension).dimensions == dimension
    for bad in (0, -1, True, None, 1.5, "3"):
        with pytest.raises(ValidationError):
            retrieval_settings(project_tmp, dimensions=bad)


# Rows 172, 173 (and G01 rows 36, 37): fusion weights are relative, the consumer divides by
# their sum, so there is no probability domain and the profile value is the only limit.
@pytest.mark.parametrize(
    ("lexical", "dense"), [(1.0, 1.0), (2.0, 3.0), (0.0, 7.5), (10.0, 0.0), (0.4, 0.6)]
)
def test_fusion_weights_above_one_load(project_tmp: Path, lexical: float, dense: float) -> None:
    loaded = retrieval_settings(project_tmp, lexical_weight=lexical, dense_weight=dense)
    assert (loaded.lexical_weight, loaded.dense_weight) == (lexical, dense)


@pytest.mark.parametrize("key", ["lexical_weight", "dense_weight"])
@pytest.mark.parametrize("bad", [-0.1, -1.0, float("nan"), float("inf"), None, "1.0"])
def test_fusion_weight_refusals_stay(project_tmp: Path, key: str, bad: Any) -> None:
    with pytest.raises(ValidationError):
        retrieval_settings(project_tmp, **{key: bad})


def test_fusion_weights_still_need_one_positive_and_finite_sum(project_tmp: Path) -> None:
    with pytest.raises(ValidationError):
        retrieval_settings(project_tmp, lexical_weight=0.0, dense_weight=0.0)
    for absent in ("lexical_weight", "dense_weight"):
        data = {"lexical_weight": 0.4, "dense_weight": 0.6}
        del data[absent]
        with pytest.raises(ValidationError):
            HybridRetrievalSettings.model_validate(
                {
                    **retrieval_settings(project_tmp).model_dump(mode="python"),
                    **data,
                    absent: None,
                }
            )


def test_fusion_ranking_is_scale_free(project_tmp: Path) -> None:
    """Scaling both weights by the same factor leaves the fused score unchanged."""

    base = retrieval_settings(project_tmp, lexical_weight=0.4, dense_weight=0.6)
    scaled = retrieval_settings(project_tmp, lexical_weight=4.0, dense_weight=6.0)
    assert scaled.lexical_weight / (scaled.lexical_weight + scaled.dense_weight) == pytest.approx(
        base.lexical_weight / (base.lexical_weight + base.dense_weight)
    )


def test_knowledge_index_profile_weights_above_one_load() -> None:
    loaded = load_runtime_settings("configs/dev.yaml", ROOT).settings
    payload = loaded.model_dump(mode="python")
    index = payload["knowledge"]["index"]
    index.update(lexical_weight=2.0, dense_weight=3.0)
    settings = RuntimeSettings.model_validate(payload)
    assert settings.knowledge is not None
    assert (settings.knowledge.index.lexical_weight, settings.knowledge.index.dense_weight) == (
        2.0,
        3.0,
    )
    for bad in (-0.5, float("nan"), None):
        index["dense_weight"] = bad
        with pytest.raises(ValueError):
            RuntimeSettings.model_validate(payload)
    index.update(lexical_weight=0.0, dense_weight=0.0)
    with pytest.raises(ValueError, match="at least one knowledge index weight"):
        RuntimeSettings.model_validate(payload)


def test_profile_weight_above_one_reaches_the_threshold_set_and_its_digest(
    project_root: Path,
) -> None:
    """Pass-early-fail-late guard: profile -> runtime retrieval -> threshold set -> digest."""

    payload = managed_knowledge_dev_payload(project_root)
    payload["knowledge"]["index"].update(lexical_weight=2.0, dense_weight=3.0)
    runtime = assemble_knowledge_runtime_settings(
        resolve_runtime_settings(RuntimeSettings.model_validate(payload), project_root)
    )
    assert (runtime.retrieval.lexical_weight, runtime.retrieval.dense_weight) == (2.0, 3.0)
    base = pure._threshold_set(pure._selection()).model_dump(mode="python")
    built = AutoThresholdSet.model_validate(
        {
            **base,
            "lexical_weight": runtime.retrieval.lexical_weight,
            "dense_weight": runtime.retrieval.dense_weight,
        }
    )
    assert (built.lexical_weight, built.dense_weight) == (2.0, 3.0)
    assert threshold_set_digest(built) != threshold_set_digest(
        AutoThresholdSet.model_validate(base)
    )


@pytest.mark.parametrize("key", ["lexical_weight", "dense_weight"])
@pytest.mark.parametrize("bad", [-0.1, float("nan"), float("inf"), None, "1.0", True])
def test_threshold_set_weight_refusals_stay(key: str, bad: Any) -> None:
    base = pure._threshold_set(pure._selection()).model_dump(mode="python")
    with pytest.raises(ValidationError):
        AutoThresholdSet.model_validate({**base, key: bad})
    with pytest.raises(ValidationError):
        AutoThresholdSet.model_validate({k: v for k, v in base.items() if k != key})


def test_threshold_set_old_weights_keep_their_digest() -> None:
    """Weights inside the old domain hash as before: the field set and values are unchanged."""

    base = pure._threshold_set(pure._selection())
    again = AutoThresholdSet.model_validate(base.model_dump(mode="python"))
    assert threshold_set_digest(base) == threshold_set_digest(again)
    assert base.lexical_weight <= 1.0 and base.dense_weight <= 1.0


def test_committed_profile_weights_keep_today_values() -> None:
    seen = 0
    for path in tracked_configs(ROOT):
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        node = (
            loaded.get("knowledge", {}).get("index")
            if isinstance(loaded, dict) and isinstance(loaded.get("knowledge"), dict)
            else None
        )
        if isinstance(node, dict) and "dense_weight" in node:
            seen += 1
            assert 0.0 <= node["dense_weight"] <= 1.0 and 0.0 <= node["lexical_weight"] <= 1.0
    assert seen >= 1
