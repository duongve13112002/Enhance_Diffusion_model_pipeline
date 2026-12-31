"""R3-ROUTE-A W1: request v3 (``concept_id``), the concept candidate path and its invariants.

Pure module, labelled in-memory doubles (reused from ``test_knowledge_auto_bundles``). Allowlist
invariant under test: an asset enters the concept path only through the allowlist the service
recorded; the cosine floor is the one rule skipped and every other gate still runs.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.knowledge_auto_bundles import (
    AUTO_BUNDLE_REQUEST_VERSION,
    AUTO_BUNDLE_REQUEST_VERSION_CONCEPT,
    AutoBundleBlob,
    AutoBundleError,
    AutoBundleKeyword,
    AutoBundleRequest,
    AutoKeywordResolution,
    AutoReferenceBundle,
    NormalizedKeyword,
    auto_bundle_request_sha256,
    concept_candidates,
    normalize_auto_bundle_request,
    rank_scored_records,
    resolve_keyword,
)
from image_correction.knowledge_contracts import FacetState, FacetValue, canonical_json_bytes
from image_correction.reference_retrieval import RetrievalRecord
from image_correction.references import (
    AssertionStatus,
    ConceptKind,
    ReferenceAssertion,
    ReferenceAsset,
)
from tests.unit.test_knowledge_auto_bundles import (
    DENIED,
    NOW,
    _blob_ok,
    _bundle,
    _evidence,
    _record,
    _rights,
    _scored,
    _selection,
)

POOL = "a" * 64
OTHER_POOL = "b" * 64


def _concept_record(record_id: str, *concept_ids: str) -> RetrievalRecord:
    record = _record(record_id)
    document = json.loads(record.evidence_document)
    asset = record.candidate.reference_asset_id
    assertions = [
        ReferenceAssertion(
            assertion_id=f"assertion-{record_id}-{concept_id}",
            subject_id=concept_id,
            predicate="depicts",
            object_or_value=asset,
            source_document_id=f"source-{record_id}",
            selector=f"item={concept_id}",
            publisher_id="publisher-1",
            authority_tier="official",
            extraction_activity_id="activity-1",
            asserted_by="curator-1",
            reviewed_by="reviewer-1",
            reviewed_at=NOW,
            status=AssertionStatus.OFFICIAL,
            version_id=f"assertion-{record_id}-{concept_id}-v1",
            sha256=record.candidate.reference_sha256,
            currentness_checked_at=NOW,
        )
        for concept_id in (concept_ids or ("concept-1",))
    ]
    document["evidence"] = [{"assertion": item.model_dump(mode="json")} for item in assertions]
    joined = canonical_json_bytes(document).decode("utf-8")
    return record.model_copy(update={"evidence_document": joined, "searchable_text": joined})


def concept_keyword(
    *,
    facets: tuple[tuple[str, str], ...] = (),
    concept_id: str | None = "concept-1",
    pool: str | None = POOL,
) -> NormalizedKeyword:
    return NormalizedKeyword(
        requirement_id="req-1",
        query_text="a wholly unrelated query",
        facets=facets,
        concept_id=concept_id,
        pool_sha256=pool,
    )


def resolve_concept(
    scored: Sequence[Any],
    evidence: Mapping[str, Any],
    allowed: frozenset[str] | None,
    *,
    keyword: NormalizedKeyword | None = None,
    policy: Any = None,
    blob: Any = _blob_ok,
) -> AutoKeywordResolution:
    return resolve_keyword(
        keyword or concept_keyword(),
        scored,
        evidence=evidence,
        policy=policy or _selection(),
        evaluated_at=NOW,
        blob_verdict=blob,
        allowed_assets=allowed,
    )


def evidence_of(*records: RetrievalRecord) -> dict[str, Any]:
    return {record.record_id: _evidence(record) for record in records}


# The allowlist and the floor.


def test_the_concept_path_skips_the_cosine_floor_and_the_plain_path_does_not() -> None:
    record = _concept_record("r1")
    scored = [_scored(record, raw=0.05)]
    evidence = evidence_of(record)

    concept = resolve_concept(scored, evidence, frozenset({"asset-r1"}))
    assert concept.status == "matched"
    assert concept.entries[0].scores.raw_cosine == 0.05
    assert (concept.concept_id, concept.concept_pool_sha256) == ("concept-1", POOL)
    assert concept.above_threshold_count == 1

    plain = resolve_keyword(
        NormalizedKeyword("req-1", "a wholly unrelated query", ()),
        scored,
        evidence=evidence,
        policy=_selection(),
        evaluated_at=NOW,
        blob_verdict=_blob_ok,
    )
    assert plain.status == "no_match_above_threshold"
    assert (plain.concept_id, plain.concept_pool_sha256) == (None, None)


def test_only_assets_of_the_allowlist_enter_whatever_their_score() -> None:
    wanted, intruder = _concept_record("wanted"), _record("intruder")
    scored = [_scored(intruder, raw=0.99), _scored(wanted, raw=0.1)]

    resolution = resolve_concept(scored, evidence_of(wanted, intruder), frozenset({"asset-wanted"}))

    assert [entry.record_id for entry in resolution.entries] == ["wanted"]
    assert resolution.evaluated_count == 1
    assert {drop.record_id for drop in resolution.drops} == set()


def test_the_candidates_keep_the_rank_order_of_the_score() -> None:
    low, high, other = _record("low"), _record("high"), _record("other")
    ranked = rank_scored_records(
        [_scored(low, raw=0.1), _scored(other, raw=0.5), _scored(high, raw=0.9)]
    )

    candidates = concept_candidates(ranked, frozenset({"asset-low", "asset-high"}))

    assert [item.record.record_id for item in candidates] == ["high", "low"]
    assert concept_candidates(ranked, frozenset()) == ()


def test_a_concept_with_no_record_in_the_snapshot_is_refused_not_matched_by_cosine() -> None:
    # A high-cosine record exists, but it is not the concept's asset: there is no fallback.
    other = _record("other")
    with pytest.raises(AutoBundleError) as caught:
        resolve_concept([_scored(other, raw=0.99)], evidence_of(other), frozenset({"asset-gone"}))
    assert (caught.value.status_code, caught.value.code) == (409, "concept_assets_not_indexed")


def test_a_concept_keyword_without_recorded_assets_fails_closed() -> None:
    record = _record("r1")
    with pytest.raises(AutoBundleError) as caught:
        resolve_concept([_scored(record, raw=0.9)], evidence_of(record), None)
    assert (caught.value.status_code, caught.value.code) == (500, "auto_bundle_concept_unbound")


@pytest.mark.parametrize("record", [_record("g"), _concept_record("g", "concept-2")])
def test_allowlisted_picture_without_an_assertion_for_the_selected_concept_is_refused(
    record: RetrievalRecord,
) -> None:
    with pytest.raises(AutoBundleError) as caught:
        resolve_concept([_scored(record, raw=0.9)], evidence_of(record), frozenset({"asset-g"}))
    assert (caught.value.status_code, caught.value.code) == (409, "concept_binding_stale")


def test_assets_for_a_keyword_without_a_concept_fail_closed() -> None:
    record = _record("r1")
    with pytest.raises(AutoBundleError) as caught:
        resolve_keyword(
            NormalizedKeyword("req-1", "police", ()),
            [_scored(record, raw=0.9)],
            evidence=evidence_of(record),
            policy=_selection(),
            evaluated_at=NOW,
            blob_verdict=_blob_ok,
            allowed_assets=frozenset({"asset-r1"}),
        )
    assert (caught.value.status_code, caught.value.code) == (500, "auto_bundle_concept_unexpected")


# Every other gate under the floor skip.


def gate_cases() -> list[Any]:
    soon = _record("g", rights=_rights("g", expires_at=NOW + timedelta(seconds=10)))
    webp = _record("g", content_type="image/webp")
    classed = _concept_record("g")
    return [
        pytest.param(soon, _selection(), "dropped_rights_expiring", id="rights_expiring"),
        pytest.param(
            webp,
            _selection(allowed_media_types=frozenset({"image/png"})),
            "dropped_media_type",
            id="media_type",
        ),
        pytest.param(
            _record("g", rights=_rights("g", cloud=DENIED, retention=True)),
            _selection(destination="cloud"),
            "dropped_cloud_rights",
            id="cloud_rights",
        ),
        pytest.param(
            classed,
            _selection(rights_class_uses={}, per_keyword_max_references=2),
            None,
            id="control_keeps",
        ),
    ]


@pytest.mark.parametrize(("record", "policy", "reason"), gate_cases())
def test_concept_path_keeps_every_gate(
    record: RetrievalRecord, policy: Any, reason: str | None
) -> None:
    resolution = resolve_concept(
        [_scored(record, raw=0.05)], evidence_of(record), frozenset({"asset-g"}), policy=policy
    )

    if reason is None:
        assert resolution.status == "matched" and resolution.drops == ()
    else:
        assert resolution.status == "no_match_above_threshold" and resolution.entries == ()
        assert [(drop.record_id, drop.reason) for drop in resolution.drops] == [("g", reason)]


def test_concept_path_keeps_the_rights_class_gate() -> None:
    policy = RightsPolicyClassed.policy()
    record = RightsPolicyClassed.record("g")
    resolution = resolve_concept(
        [_scored(record, raw=0.05)],
        evidence_of(record),
        frozenset({"asset-g"}),
        policy=_selection(rights_class_uses=policy),
    )

    assert [drop.reason for drop in resolution.drops] == ["dropped_rights_class"]
    assert resolution.entries == ()


class RightsPolicyClassed:
    """A record whose licence class permits no verifier use."""

    @staticmethod
    def policy() -> Mapping[str, frozenset[str]]:
        return {"other_class": frozenset({"local_vlm"})}

    @staticmethod
    def record(name: str) -> RetrievalRecord:
        from image_correction.references import RightsPolicy

        base = _rights(name)
        classed = RightsPolicy.model_validate(
            {**base.model_dump(mode="python"), "license_id": "rights-class:rnd_noncommercial"}
        )
        return _record(name, rights=classed)


def test_concept_path_keeps_the_facet_gate() -> None:
    record = _concept_record("g")
    evidence = {
        "g": _evidence(record, facets={"rank": FacetValue(state=FacetState.KNOWN, value="captain")})
    }

    resolution = resolve_concept(
        [_scored(record, raw=0.05)],
        evidence,
        frozenset({"asset-g"}),
        keyword=concept_keyword(facets=(("rank", "major"),)),
    )

    assert resolution.entries == ()
    assert [drop.reason for drop in resolution.drops] == ["dropped_gate_failed"]


@pytest.mark.parametrize("verdict", ["blob_exceeds_byte_bound", "blob_exceeds_pixel_bound"])
def test_concept_path_blob_size_bounds_drop_only_that_candidate(verdict: str) -> None:
    record = _concept_record("g")
    resolution = resolve_concept(
        [_scored(record, raw=0.05)],
        evidence_of(record),
        frozenset({"asset-g"}),
        blob=lambda _record, _asset: verdict,
    )

    assert resolution.entries == ()
    assert [(drop.reason, drop.reason_codes) for drop in resolution.drops] == [
        ("dropped_blob_too_large", (verdict,))
    ]


def test_concept_path_blob_integrity() -> None:
    record = _concept_record("g")

    def wrong_blob(rec: RetrievalRecord, asset: ReferenceAsset) -> AutoBundleBlob:
        return AutoBundleBlob(
            blob_id="f" * 64, media_type="image/png", width=4, height=4, byte_size=64
        )

    with pytest.raises(AutoBundleError) as caught:
        resolve_concept(
            [_scored(record, raw=0.05)],
            evidence_of(record),
            frozenset({"asset-g"}),
            blob=wrong_blob,
        )
    assert (caught.value.status_code, caught.value.code) == (409, "blob_integrity_failed")


def test_concept_path_respects_cap_and_clamp() -> None:
    views = [_concept_record(name) for name in ("v1", "v2", "v3")]
    evidence = {r.record_id: _evidence(r, subjects=("entity-a",)) for r in views}
    allowed = frozenset(f"asset-{r.record_id}" for r in views)
    scored = [_scored(r, raw=0.2 - 0.01 * index) for index, r in enumerate(views)]

    capped = resolve_concept(
        scored, evidence, allowed, policy=_selection(per_keyword_max_references=2)
    )
    assert [entry.record_id for entry in capped.entries] == ["v1", "v2"]
    assert capped.evaluated_count == 2 and not capped.multiplicity_clamped

    distinct = [_concept_record("top"), _concept_record("other")]
    evidence = {
        "top": _evidence(distinct[0], subjects=("entity-a",)),
        "other": _evidence(distinct[1], subjects=("entity-b",)),
    }
    clamped = resolve_concept(
        [_scored(distinct[0], raw=0.2), _scored(distinct[1], raw=0.1)],
        evidence,
        frozenset({"asset-top", "asset-other"}),
    )
    assert [entry.record_id for entry in clamped.entries] == ["top"]
    assert clamped.multiplicity_clamped and clamped.clamped_record_ids == ("other",)


def test_concept_path_no_cosine_fallback() -> None:
    # The concept's only asset fails a gate; a perfect-cosine record outside the allowlist exists.
    blocked = _record("blocked", rights=_rights("blocked", expires_at=NOW + timedelta(seconds=1)))
    perfect = _record("perfect")
    resolution = resolve_concept(
        [_scored(perfect, raw=1.0), _scored(blocked, raw=0.1)],
        evidence_of(blocked, perfect),
        frozenset({"asset-blocked"}),
    )

    assert resolution.status == "no_match_above_threshold" and resolution.entries == ()
    assert [drop.record_id for drop in resolution.drops] == ["blocked"]
    assert resolution.concept_id == "concept-1"


def test_concept_path_drops_are_audited() -> None:
    kept, dropped = _concept_record("kept"), _record("gone", content_type="image/webp")
    resolution = resolve_concept(
        [_scored(kept, raw=0.3), _scored(dropped, raw=0.2)],
        evidence_of(kept, dropped),
        frozenset({"asset-kept", "asset-gone"}),
        policy=_selection(
            allowed_media_types=frozenset({"image/png"}), per_keyword_max_references=2
        ),
    )

    assert [entry.record_id for entry in resolution.entries] == ["kept"]
    assert [(drop.record_id, drop.reason) for drop in resolution.drops] == [
        ("gone", "dropped_media_type")
    ]
    assert resolution.evaluated_count == 2


# The bundle validator and digests.


def bundle_of(resolution: AutoKeywordResolution) -> AutoReferenceBundle:
    return _bundle([resolution], _selection())


def test_a_concept_entry_below_the_floor_validates_and_a_plain_one_does_not() -> None:
    record = _concept_record("r1")
    resolution = resolve_concept(
        [_scored(record, raw=0.05)], evidence_of(record), frozenset({"asset-r1"})
    )
    bundle = bundle_of(resolution)
    assert AutoReferenceBundle.model_validate_json(bundle.model_dump_json()) == bundle

    plain = replace_resolution(resolution, concept_id=None, concept_pool_sha256=None)
    with pytest.raises(ValidationError, match="below the raw-cosine threshold"):
        bundle_of(plain)


def replace_resolution(resolution: AutoKeywordResolution, **changes: Any) -> AutoKeywordResolution:
    return AutoKeywordResolution.model_validate({**resolution.model_dump(), **changes})


def test_a_resolution_records_its_concept_and_pool_digest_together_or_not_at_all() -> None:
    record = _concept_record("r1")
    resolution = resolve_concept(
        [_scored(record, raw=0.9)], evidence_of(record), frozenset({"asset-r1"})
    )
    half = replace_resolution(resolution, concept_pool_sha256=None)
    with pytest.raises(ValidationError, match="together"):
        bundle_of(half)
    with pytest.raises(ValidationError):
        replace_resolution(resolution, concept_id="bad id")
    with pytest.raises(ValidationError):
        replace_resolution(resolution, concept_pool_sha256="Z" * 64)


def test_a_bundle_binds_the_concept_and_the_pool_digest() -> None:
    record = _concept_record("r1", "concept-1", "concept-2")
    scored, evidence, allowed = (
        [_scored(record, raw=0.9)],
        evidence_of(record),
        frozenset({"asset-r1"}),
    )
    base = resolve_concept(scored, evidence, allowed)
    other_concept = resolve_concept(
        scored, evidence, allowed, keyword=concept_keyword(concept_id="concept-2")
    )
    other_pool = resolve_concept(
        scored, evidence, allowed, keyword=concept_keyword(pool=OTHER_POOL)
    )
    assert base.entries[0].candidate.source_assertion_id == "assertion-r1-concept-1"
    assert other_concept.entries[0].candidate.source_assertion_id == "assertion-r1-concept-2"
    assert other_concept.entries[0].candidate.selector == "item=concept-2"
    plain = resolve_keyword(
        NormalizedKeyword("req-1", "a wholly unrelated query", ()),
        scored,
        evidence=evidence,
        policy=_selection(),
        evaluated_at=NOW,
        blob_verdict=_blob_ok,
    )
    digests = {bundle_of(item).bundle_sha256 for item in (base, other_concept, other_pool, plain)}
    assert len(digests) == 4


def test_a_keyword_without_a_concept_dumps_exactly_the_v2_form() -> None:
    record = _record("r1")
    plain = resolve_keyword(
        NormalizedKeyword("req-1", "police", ()),
        [_scored(record, raw=0.9)],
        evidence=evidence_of(record),
        policy=_selection(),
        evaluated_at=NOW,
        blob_verdict=_blob_ok,
    )
    dumped = plain.model_dump(mode="json")
    assert "concept_id" not in dumped and "concept_pool_sha256" not in dumped


def test_an_entry_without_a_variant_tag_keeps_its_digest_and_a_tag_moves_it() -> None:
    record = _record("r1")
    resolution = resolve_keyword(
        NormalizedKeyword("req-1", "police", ()),
        [_scored(record, raw=0.9)],
        evidence=evidence_of(record),
        policy=_selection(),
        evaluated_at=NOW,
        blob_verdict=_blob_ok,
    )
    assert all("variant_tag" not in item for item in resolution.model_dump(mode="json")["entries"])
    tagged = replace_resolution(
        resolution,
        entries=[{**item, "variant_tag": "red"} for item in resolution.model_dump()["entries"]],
    )
    assert [item.variant_tag for item in tagged.entries] == ["red"] * len(tagged.entries)
    assert bundle_of(tagged).bundle_sha256 != bundle_of(resolution).bundle_sha256
    with pytest.raises(ValidationError):
        replace_resolution(
            resolution,
            entries=[{**item, "variant_tag": ""} for item in resolution.model_dump()["entries"]],
        )


def test_an_entry_without_a_concept_kind_keeps_its_digest_and_a_kind_moves_it() -> None:
    record = _record("r1")
    resolution = resolve_keyword(
        NormalizedKeyword("req-1", "police", ()),
        [_scored(record, raw=0.9)],
        evidence=evidence_of(record),
        policy=_selection(),
        evaluated_at=NOW,
        blob_verdict=_blob_ok,
    )
    assert all("concept_kind" not in item for item in resolution.model_dump(mode="json")["entries"])
    kinded = replace_resolution(
        resolution,
        entries=[
            {**item, "concept_kind": "landmark"} for item in resolution.model_dump()["entries"]
        ],
    )
    assert [item.concept_kind for item in kinded.entries] == [ConceptKind.LANDMARK] * len(
        kinded.entries
    )
    assert bundle_of(kinded).bundle_sha256 != bundle_of(resolution).bundle_sha256
    with pytest.raises(ValidationError):
        replace_resolution(
            resolution,
            entries=[
                {**item, "concept_kind": "not-a-kind"}
                for item in resolution.model_dump()["entries"]
            ],
        )


# The request wire.


def keyword_body(**changes: Any) -> dict[str, Any]:
    return {
        "requirement_id": "req-1",
        "requirement_kind": "entity",
        "polarity": "positive",
        "query": "blue shoulder insignia",
        "facets": [],
        **changes,
    }


def request_body(version: str, *keywords: dict[str, Any]) -> dict[str, Any]:
    return {
        "request_version": version,
        "job_id": "job-1",
        "ledger_sha256": "b" * 64,
        "destination": "local",
        "max_bundle_bytes": 16_777_216,
        "per_keyword_max_references": 2,
        "keywords": list(keywords or [keyword_body()]),
    }


def v3(**changes: Any) -> dict[str, Any]:
    return request_body(
        AUTO_BUNDLE_REQUEST_VERSION_CONCEPT,
        keyword_body(**{"concept_id": "concept-1", "pool_sha256": POOL, **changes}),
    )


def test_a_v3_request_with_a_concept_is_accepted_and_round_trips() -> None:
    request = AutoBundleRequest.model_validate(v3())

    assert request.keywords[0].concept_id == "concept-1"
    assert AutoBundleRequest.model_validate_json(request.model_dump_json()) == request
    plain = AutoBundleRequest.model_validate(request_body(AUTO_BUNDLE_REQUEST_VERSION_CONCEPT))
    assert "concept_id" not in plain.keywords[0].model_dump(mode="json")


def test_concept_id_needs_v3() -> None:
    body = request_body(
        AUTO_BUNDLE_REQUEST_VERSION, keyword_body(concept_id="concept-1", pool_sha256=POOL)
    )

    with pytest.raises(ValidationError, match="needs auto-bundle-request-v5"):
        AutoBundleRequest.model_validate(body)


@pytest.mark.parametrize(
    "version", ["auto-bundle-request-v1", "auto-bundle-request-v3", "auto-bundle-request-v6"]
)
def test_retired_and_unknown_request_versions_are_refused(version: str) -> None:
    with pytest.raises(ValidationError):
        AutoBundleRequest.model_validate({**v3(), "request_version": version})


@pytest.mark.parametrize(
    "changes",
    [
        {"concept_id": "concept-1"},
        {"pool_sha256": POOL},
        {"concept_id": None, "pool_sha256": POOL},
        {"concept_id": "concept-1", "pool_sha256": None},
    ],
)
def test_a_concept_id_and_its_pool_digest_travel_together(changes: dict[str, Any]) -> None:
    body = request_body(AUTO_BUNDLE_REQUEST_VERSION_CONCEPT, keyword_body(**changes))
    with pytest.raises(ValidationError):
        AutoBundleRequest.model_validate(body)


@pytest.mark.parametrize(
    "concept_id",
    [
        "\\u0441oncept-1",  # Cyrillic es
        "concept\\u2011one",  # non-breaking hyphen
        "\\uff43oncept-1",  # fullwidth letter
        "concept-1\\u200b",  # zero-width space
        "concept-1 ",
        " concept-1",
        "concept-1\n",
        "-concept",
        "",
        "c" * 65,
        "con/cept",
        "con cept",
        "\\uff43",
    ],
)
def test_v3_concept_id_wire_is_ascii_exact(concept_id: str) -> None:
    body = request_body(
        AUTO_BUNDLE_REQUEST_VERSION_CONCEPT, keyword_body(concept_id=concept_id, pool_sha256=POOL)
    )
    with pytest.raises(ValidationError):
        AutoBundleRequest.model_validate(body)


def test_a_case_variant_is_a_different_concept_not_a_folded_one() -> None:
    lower = AutoBundleRequest.model_validate(v3())
    upper_body = request_body(
        AUTO_BUNDLE_REQUEST_VERSION_CONCEPT, keyword_body(concept_id="Concept-1", pool_sha256=POOL)
    )
    upper = AutoBundleRequest.model_validate(upper_body)

    assert upper.keywords[0].concept_id == "Concept-1" != lower.keywords[0].concept_id


@pytest.mark.parametrize(
    "digest", ["A" * 64, "a" * 63, "a" * 65, "g" * 64, "a" * 63 + "\\u0430", ""]
)
def test_the_pool_digest_is_lowercase_hex_exact(digest: str) -> None:
    with pytest.raises(ValidationError):
        AutoBundleRequest.model_validate(
            request_body(
                AUTO_BUNDLE_REQUEST_VERSION_CONCEPT,
                keyword_body(concept_id="concept-1", pool_sha256=digest),
            )
        )


@pytest.mark.parametrize(
    "changes",
    [
        {"requirement_kind": "attribute"},
        {"requirement_kind": "relation"},
        {"polarity": "negative"},
        {"polarity": "absent"},
    ],
)
def test_v3_negative_or_non_entity_keyword_is_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AutoBundleRequest.model_validate(v3(**changes))


def test_a_v3_keyword_refuses_an_asset_list_or_any_unknown_field() -> None:
    for extra in ({"asset_ids": ["asset-1"]}, {"assets": []}, {"score": 1.0}, {"threshold": 0.1}):
        with pytest.raises(ValidationError):
            AutoBundleRequest.model_validate(v3(**extra))


def normalized(request: AutoBundleRequest) -> Any:
    return normalize_auto_bundle_request(request, max_keywords=8, max_query_characters=2000)


def test_normalization_carries_the_concept_and_the_digest() -> None:
    (keyword,) = normalized(AutoBundleRequest.model_validate(v3()))

    assert (keyword.concept_id, keyword.pool_sha256) == ("concept-1", POOL)
    assert keyword.query_text == "blue shoulder insignia"


def test_v3_digest_covers_the_concept_and_the_pool_digest() -> None:
    def digest(**changes: Any) -> str:
        request = AutoBundleRequest.model_validate(v3(**changes))
        return auto_bundle_request_sha256("principal", request, normalized(request))

    base = digest()
    assert digest() == base
    assert digest(concept_id="concept-2") != base
    assert digest(pool_sha256=OTHER_POOL) != base
    assert digest(query="another") != base


def test_v3_digest_differs_from_the_same_keywords_under_v1() -> None:
    plain = AutoBundleRequest.model_validate(request_body(AUTO_BUNDLE_REQUEST_VERSION_CONCEPT))
    as_v1 = AutoBundleRequest.model_validate(request_body(AUTO_BUNDLE_REQUEST_VERSION))
    assert auto_bundle_request_sha256("p", plain, normalized(plain)) != auto_bundle_request_sha256(
        "p", as_v1, normalized(as_v1)
    )


def test_the_retired_v2_version_and_the_name_key_field_are_refused() -> None:
    """The name key is retired (G5i): no version names it and no keyword carries it."""

    with pytest.raises(ValidationError):
        AutoBundleRequest.model_validate(request_body("auto-bundle-request-v2"))
    for version in (AUTO_BUNDLE_REQUEST_VERSION, AUTO_BUNDLE_REQUEST_VERSION_CONCEPT):
        with pytest.raises(ValidationError):
            AutoBundleRequest.model_validate(
                request_body(version, keyword_body(name_key="landmark|81|"))
            )


def test_the_v1_and_v3_digests_are_exactly_the_documented_form() -> None:
    """Mode-off golden: a request without a concept hashes the fields it always did."""

    def expected(version: str, with_concept: bool) -> str:
        item: dict[str, Any] = {
            "requirement_id": "req-1",
            "query_text": "blue shoulder insignia",
            "facets": [],
        }
        if with_concept:
            item["concept_id"] = None
            item["pool_sha256"] = None
        body = {
            "principal_id": "principal",
            "request_version": version,
            "job_id": "job-1",
            "ledger_sha256": "b" * 64,
            "destination": "local",
            "max_bundle_bytes": 16_777_216,
            "per_keyword_max_references": 2,
            "keywords": [item],
        }
        return hashlib.sha256(canonical_json_bytes(body)).hexdigest()

    for version, with_concept in (
        (AUTO_BUNDLE_REQUEST_VERSION, False),
        (AUTO_BUNDLE_REQUEST_VERSION_CONCEPT, True),
    ):
        request = AutoBundleRequest.model_validate(request_body(version))
        assert auto_bundle_request_sha256("principal", request, normalized(request)) == expected(
            version, with_concept
        )


def test_the_serialized_v1_keyword_has_no_v3_fields() -> None:
    request = AutoBundleRequest.model_validate(request_body(AUTO_BUNDLE_REQUEST_VERSION))
    dumped = json.loads(request.model_dump_json())
    assert set(dumped["keywords"][0]) == {
        "requirement_id",
        "requirement_kind",
        "polarity",
        "query",
        "facets",
    }


# Hypothesis: the v3 parser and binding-shape invariant.

CONCEPT_IDS = st.one_of(
    st.none(),
    st.text(min_size=0, max_size=70),
    st.from_regex(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", fullmatch=True),
)
DIGESTS = st.one_of(
    st.none(),
    st.text(min_size=0, max_size=70),
    st.from_regex(r"[0-9a-f]{64}", fullmatch=True),
)
VERSIONS = st.sampled_from(
    [
        AUTO_BUNDLE_REQUEST_VERSION,
        AUTO_BUNDLE_REQUEST_VERSION_CONCEPT,
    ]
)


@given(version=VERSIONS, concept_id=CONCEPT_IDS, digest=DIGESTS)
def test_property_a_request_validates_only_when_the_v3_binding_invariant_holds(
    version: str, concept_id: str | None, digest: str | None
) -> None:
    import re

    body = keyword_body()
    if concept_id is not None:
        body["concept_id"] = concept_id
    if digest is not None:
        body["pool_sha256"] = digest
    wellformed = (concept_id is None and digest is None) or (
        concept_id is not None
        and digest is not None
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", concept_id) is not None
        and re.fullmatch(r"[0-9a-f]{64}", digest) is not None
    )
    expected = wellformed and (concept_id is None or version == AUTO_BUNDLE_REQUEST_VERSION_CONCEPT)
    try:
        request = AutoBundleRequest.model_validate(request_body(version, body))
    except ValidationError:
        assert not expected
        return
    assert expected
    (keyword,) = request.keywords
    assert (keyword.concept_id, keyword.pool_sha256) == (concept_id, digest)
    assert isinstance(keyword, AutoBundleKeyword)


@given(
    first=st.tuples(
        CONCEPT_IDS.filter(lambda v: v is not None), st.sampled_from([POOL, OTHER_POOL])
    ),
    second=st.tuples(
        CONCEPT_IDS.filter(lambda v: v is not None), st.sampled_from([POOL, OTHER_POOL])
    ),
)
def test_property_the_request_digest_separates_every_distinct_binding(
    first: tuple[str, str], second: tuple[str, str]
) -> None:
    def digest(pair: tuple[str, str]) -> str | None:
        try:
            request = AutoBundleRequest.model_validate(
                request_body(
                    AUTO_BUNDLE_REQUEST_VERSION_CONCEPT,
                    keyword_body(concept_id=pair[0], pool_sha256=pair[1]),
                )
            )
        except ValidationError:
            return None
        return auto_bundle_request_sha256("principal", request, normalized(request))

    one, two = digest(first), digest(second)
    if one is not None and two is not None:
        assert (one == two) == (first == second)
