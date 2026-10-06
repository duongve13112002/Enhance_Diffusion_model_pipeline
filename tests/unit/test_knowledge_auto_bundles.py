"""R3-A2 automatic bundle selection, normalization and contract tests (pure module).

Every record, policy and blob verdict here is a labelled test double built in memory;
no store, model, network or credential is used.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import event, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.knowledge_auto_bundles import (
    AUTO_FACET_NAMES,
    AUTO_THRESHOLD_SET_VERSION,
    FACET_POLICY,
    MULTIPLICITY_POLICY,
    QUERY_NORMALIZATION,
    RECORD_TEXT_FORM,
    AutoBundleBlob,
    AutoBundleError,
    AutoBundleRequest,
    AutoKeywordResolution,
    AutoReferenceBundle,
    AutoSelectionPolicy,
    AutoThresholdSet,
    BlobVerdict,
    NormalizedKeyword,
    build_auto_reference_bundle,
    letter_script_families,
    normalize_auto_bundle_request,
    normalize_ingress_text,
    query_instruction_sha256,
    rank_scored_records,
    resolve_keyword,
    threshold_set_digest,
)
from image_correction.knowledge_contracts import FacetState, FacetValue, KnowledgeDomain
from image_correction.knowledge_index import KnowledgeCandidateEvidence
from image_correction.reference_retrieval import RetrievalRecord, ScoredRetrievalRecord
from image_correction.references import (
    ApplicabilityGate,
    BindingDecision,
    BindingStrength,
    GateName,
    GateState,
    ReferenceAsset,
    ReferenceBindingCandidate,
    ReferenceRole,
    RightsAction,
    RightsDecision,
    RightsPolicy,
    TransferPolicy,
)

NOW = datetime(2026, 10, 6, 12, tzinfo=UTC)
ALL_MEDIA = frozenset({"image/jpeg", "image/png", "image/webp"})
LEXICAL_WEIGHT = 0.25
DENSE_WEIGHT = 0.75
GRANTED = RightsDecision.GRANTED
DENIED = RightsDecision.DENIED
UNKNOWN = RightsDecision.UNKNOWN


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _rights(
    name: str,
    *,
    index: RightsDecision = GRANTED,
    editor: RightsDecision = GRANTED,
    cloud: RightsDecision = DENIED,
    retention: bool | None = None,
    expires_at: datetime | None = None,
) -> RightsPolicy:
    return RightsPolicy(
        policy_id=f"rights-{name}",
        version_id=f"rights-{name}-v1",
        permissions={
            RightsAction.INDEX_TEXT: index,
            RightsAction.USE_AS_EDITOR_INPUT: editor,
            RightsAction.SEND_TO_CLOUD: cloud,
        },
        cloud_retention_allowed=retention,
        expires_at=expires_at,
    )


def _record(
    record_id: str,
    *,
    role: ReferenceRole = ReferenceRole.COMPONENT_EVIDENCE,
    strength: BindingStrength = BindingStrength.MUST_MATCH,
    content_type: str = "image/png",
    rights: RightsPolicy | None = None,
    transfers: frozenset[str] = frozenset({"geometry"}),
    document_sha: str | None = None,
) -> RetrievalRecord:
    policy = rights or _rights(record_id)
    sha = _sha(record_id)
    asset = ReferenceAsset(
        asset_id=f"asset-{record_id}",
        version_id=f"asset-{record_id}-v1",
        sha256=document_sha or sha,
        content_type=content_type,
        roles=(role,),
        rights_policy_id=policy.policy_id,
    )
    candidate = ReferenceBindingCandidate(
        binding_id=f"binding-{record_id}",
        requirement_id="placeholder",
        target_entity_id="target-1",
        reference_asset_id=asset.asset_id,
        reference_version_id=asset.version_id,
        reference_sha256=sha,
        rights_policy_id=policy.policy_id,
        reference_role=role,
        binding_strength=strength,
        source_assertion_id=f"assertion-{record_id}",
        applicability_gates=tuple(
            ApplicabilityGate(name=name, state=GateState.PASS) for name in GateName
        ),
        required_rights_actions={RightsAction.INDEX_TEXT},
        transfer_policy=TransferPolicy(allowed_properties=transfers),
    )
    return RetrievalRecord(
        record_id=record_id,
        searchable_text=json.dumps({"asset": asset.model_dump(mode="json"), "evidence": []}),
        vector=(1.0, 0.0, 0.0),
        candidate=candidate,
        rights_policy=policy,
    )


def _evidence(
    record: RetrievalRecord,
    *,
    subjects: Sequence[str] = ("entity-a",),
    facets: Mapping[str, FacetValue] | None = None,
) -> KnowledgeCandidateEvidence:
    asset_id = record.candidate.reference_asset_id
    return KnowledgeCandidateEvidence(
        domain=KnowledgeDomain.OTHER,
        asset_id=asset_id,
        subject_ids=frozenset({asset_id, *subjects}),
        facets=tuple(sorted((facets or {}).items())),
        assertion_facts=frozenset(),
    )


def _scored(record: RetrievalRecord, *, raw: float, lexical: float = 0.0) -> ScoredRetrievalRecord:
    dense = (raw + 1.0) / 2.0
    fusion = (LEXICAL_WEIGHT * lexical + DENSE_WEIGHT * dense) / (LEXICAL_WEIGHT + DENSE_WEIGHT)
    return ScoredRetrievalRecord(
        record=record,
        lexical_score=lexical,
        raw_cosine=raw,
        dense_score=dense,
        fusion_score=fusion,
    )


def _selection(**overrides: object) -> AutoSelectionPolicy:
    values: dict[str, object] = {
        "min_dense_cosine": 0.5,
        "per_keyword_max_references": 2,
        "candidate_window": 10,
        "min_rights_validity_seconds": 3600,
        "destination": "local",
        "require_cloud_retention": False,
        "allowed_media_types": ALL_MEDIA,
    }
    values.update(overrides)
    return AutoSelectionPolicy(**values)  # type: ignore[arg-type]


def _blob_ok(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
    return AutoBundleBlob(
        blob_id=record.candidate.reference_sha256,
        media_type=asset.content_type,  # type: ignore[arg-type]
        width=4,
        height=4,
        byte_size=64,
    )


def _keyword(
    requirement_id: str = "req-1",
    query: str = "police officer",
    facets: tuple[tuple[str, str], ...] = (),
) -> NormalizedKeyword:
    return NormalizedKeyword(requirement_id=requirement_id, query_text=query, facets=facets)


def _resolve(
    scored: Sequence[ScoredRetrievalRecord],
    evidence: Mapping[str, KnowledgeCandidateEvidence],
    *,
    keyword: NormalizedKeyword | None = None,
    policy: AutoSelectionPolicy | None = None,
    blob: object = _blob_ok,
) -> AutoKeywordResolution:
    return resolve_keyword(
        keyword or _keyword(),
        scored,
        evidence=evidence,
        policy=policy or _selection(),
        evaluated_at=NOW,
        blob_verdict=blob,  # type: ignore[arg-type]
    )


def _threshold_set(policy: AutoSelectionPolicy, *, max_blob_bytes: int = 1_000) -> AutoThresholdSet:
    return AutoThresholdSet(
        version=AUTO_THRESHOLD_SET_VERSION,
        min_dense_cosine=policy.min_dense_cosine,
        per_keyword_max_references=policy.per_keyword_max_references,
        candidate_window=policy.candidate_window,
        min_rights_validity_seconds=policy.min_rights_validity_seconds,
        max_blob_bytes=max_blob_bytes,
        allowed_media_types=tuple(sorted(policy.allowed_media_types)),
        cloud_retention_required=policy.require_cloud_retention,
        fusion_algorithm="weighted_sum_v1",
        lexical_weight=LEXICAL_WEIGHT,
        dense_weight=DENSE_WEIGHT,
        embedding_model="Qwen/Qwen3-Embedding-0.6B",
        embedding_revision="test-revision",
        dimensions=3,
        query_instruction_sha256=query_instruction_sha256("test-owned instruction"),
        record_text_form=RECORD_TEXT_FORM,
        query_normalization=QUERY_NORMALIZATION,
        facet_policy=FACET_POLICY,
        multiplicity_policy=MULTIPLICITY_POLICY,
    )


def _bundle(
    resolutions: Sequence[AutoKeywordResolution],
    policy: AutoSelectionPolicy,
    *,
    destination: str = "local",
) -> AutoReferenceBundle:
    return build_auto_reference_bundle(
        owner_principal="correction_retrieval",
        job_id="job-1",
        ledger_sha256="b" * 64,
        request_sha256="c" * 64,
        destination=destination,  # type: ignore[arg-type]
        snapshot_id="snapshot-test",
        threshold_set=_threshold_set(policy),
        frozen_at=NOW,
        max_age_seconds=3600,
        keywords=resolutions,
    )


def _request(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "request_version": "auto-bundle-request-v1",
        "job_id": "job-1",
        "ledger_sha256": "b" * 64,
        "destination": "local",
        "keywords": [
            {
                "requirement_id": "req-1",
                "requirement_kind": "entity",
                "polarity": "positive",
                "query": "Police Officer",
                "facets": [],
            }
        ],
    }
    values.update(overrides)
    return values


# Text ingress normalization (ATK-UNI-01, 05, 06; residual pins UNI-02, 03, 04).


def test_nfd_and_nfc_spellings_normalize_identically_uni_01() -> None:
    composed = unicodedata.normalize("NFC", "Hòa Bình cảnh sát")
    decomposed = unicodedata.normalize("NFD", composed)
    assert decomposed != composed
    assert normalize_ingress_text(decomposed, field="keyword") == normalize_ingress_text(
        composed, field="keyword"
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("police\u00a0officer", "police officer"),
        ("police\u3000officer", "police officer"),
        ("police\tofficer", "police officer"),
        ("police\nofficer", "police officer"),
        ("police\u2028officer", "police officer"),
        ("  police   officer  ", "police officer"),
        ("\ufeffpolice\u00adofficer", "policeofficer"),
        ("police\u200dofficer", "policeofficer"),
    ],
)
def test_whitespace_and_format_characters_uni_05(raw: str, expected: str) -> None:
    assert normalize_ingress_text(raw, field="keyword") == expected


def test_zero_width_space_joins_words_residual_uni_05() -> None:
    # Residual (decision D5): Cf characters are removed as the brief says, which joins
    # the words around a zero-width space instead of splitting them.
    assert normalize_ingress_text("police\u200bofficer", field="keyword") == "policeofficer"


def test_caseless_folding_is_locale_independent_uni_06() -> None:
    assert normalize_ingress_text("MAJOR", field="facet") == "major"
    assert normalize_ingress_text("Straße", field="facet") == "strasse"
    assert normalize_ingress_text("ΣΑΣ", field="facet") == "\u03c3\u03b1\u03c3"
    # Turkish dotted capital I folds to i plus U+0307 in every locale.
    assert normalize_ingress_text("İSTANBUL", field="facet") == "i̇stanbul"
    assert normalize_ingress_text("ISTANBUL", field="facet") == "istanbul"


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("police", "keyword_character_unsupported"),
        ("police͸", "keyword_character_unsupported"),
        ("police\ud800", "keyword_character_unsupported"),
        ("\u200b\u200d", "keyword_empty_after_normalization"),
        ("   ", "keyword_empty_after_normalization"),
    ],
)
def test_unsupported_or_empty_keywords_are_refused(raw: str, code: str) -> None:
    with pytest.raises(AutoBundleError) as caught:
        normalize_ingress_text(raw, field="keyword")
    assert caught.value.status_code == 422
    assert caught.value.code == code


def test_facet_codes_name_the_facet_field() -> None:
    with pytest.raises(AutoBundleError) as caught:
        normalize_ingress_text("", field="facet")
    assert caught.value.code == "facet_character_unsupported"


def test_single_script_homoglyph_is_a_residual_uni_02() -> None:
    # Residual: an all-Cyrillic look-alike is one script, so it is accepted as a
    # different string and simply cannot match Latin records. No transliteration.
    cyrillic = "\u0441\u043e\u0440"
    assert letter_script_families(normalize_ingress_text(cyrillic, field="keyword")) == {"CYRILLIC"}
    assert normalize_ingress_text(cyrillic, field="keyword") != "cop"


def test_mixed_script_keyword_is_refused_uni_02() -> None:
    request = AutoBundleRequest.model_validate(
        _request(
            keywords=[
                {
                    "requirement_id": "req-1",
                    "requirement_kind": "entity",
                    "polarity": "positive",
                    "query": "p\u043elice",
                    "facets": [],
                }
            ]
        )
    )
    with pytest.raises(AutoBundleError) as caught:
        normalize_auto_bundle_request(request, max_keywords=8, max_query_characters=512)
    assert caught.value.code == "keyword_mixed_script"


def test_plural_and_tone_placement_are_residuals_uni_03_uni_04() -> None:
    assert normalize_ingress_text("police officers", field="keyword") != normalize_ingress_text(
        "police officer", field="keyword"
    )
    hoa_grave_on_o = "Hòa"
    hoa_grave_on_a = "Hoà"
    assert normalize_ingress_text(hoa_grave_on_o, field="keyword") != normalize_ingress_text(
        hoa_grave_on_a, field="keyword"
    )


def test_script_family_edges_are_pinned() -> None:
    assert letter_script_families("cảnh sát giao thông") == {"LATIN"}
    assert letter_script_families("警察 けいさつ ケイサツ 경찰") == {"HAN"}
    # Fullwidth letters survive NFC (no NFKC folding) but still count as Latin.
    fullwidth = normalize_ingress_text("\uff30\uff2f\uff2c\uff29\uff23\uff25", field="keyword")
    assert fullwidth != "police"
    assert letter_script_families(fullwidth) == {"LATIN"}
    # The micro sign folds to Greek mu, so "5µm" becomes a mixed-script keyword.
    assert letter_script_families(normalize_ingress_text("5µm", field="keyword")) == {
        "GREEK",
        "LATIN",
    }
    assert letter_script_families("ʰello") == {"LATIN"}
    assert letter_script_families("2026 !") == frozenset()
    # Residual: unicodedata 15.0 has no name for Tangut ideographs; they form one
    # "UNNAMED" family, so a Tangut-only keyword is accepted and a mixed one refused.
    assert letter_script_families("\U00017000") == {"UNNAMED"}
    assert letter_script_families("\U00017000a") == {"UNNAMED", "LATIN"}


@given(st.text(max_size=40))
def test_normalization_is_a_stable_fixpoint_property(text: str) -> None:
    try:
        normalized = normalize_ingress_text(text, field="keyword")
    except AutoBundleError as error:
        assert error.status_code == 422
        with pytest.raises(AutoBundleError) as again:
            normalize_ingress_text(unicodedata.normalize("NFD", text), field="keyword")
        assert again.value.code == error.code
        return
    assert normalize_ingress_text(normalized, field="keyword") == normalized
    assert normalize_ingress_text(unicodedata.normalize("NFD", text), field="keyword") == (
        normalized
    )
    assert unicodedata.normalize("NFC", normalized) == normalized
    assert normalized == normalized.strip()
    assert "  " not in normalized
    assert all(unicodedata.category(character) not in {"Cc", "Cf"} for character in normalized)


# Request shape (ATK-NEG-01 shape, ATK-ID-03).


@pytest.mark.parametrize(
    ("field", "value"),
    [("requirement_kind", "attribute"), ("polarity", "negative"), ("polarity", "negated")],
)
def test_only_positive_entity_keywords_are_accepted_neg_01(field: str, value: str) -> None:
    keyword = {
        "requirement_id": "req-1",
        "requirement_kind": "entity",
        "polarity": "positive",
        "query": "police",
        "facets": [],
    }
    keyword[field] = value
    with pytest.raises(ValidationError):
        AutoBundleRequest.model_validate(_request(keywords=[keyword]))


@pytest.mark.parametrize(
    "field", ["min_dense_cosine", "per_keyword_max_references", "threshold_set_digest", "k"]
)
def test_client_threshold_fields_are_refused_id_03(field: str) -> None:
    with pytest.raises(ValidationError):
        AutoBundleRequest.model_validate(_request(**{field: 0.1}))
    keyword = {
        "requirement_id": "req-1",
        "requirement_kind": "entity",
        "polarity": "positive",
        "query": "police",
        "facets": [],
        field: 0.1,
    }
    with pytest.raises(ValidationError):
        AutoBundleRequest.model_validate(_request(keywords=[keyword]))


def _keyword_payload(requirement_id: str, query: str, facets: list[dict[str, str]]) -> object:
    return {
        "requirement_id": requirement_id,
        "requirement_kind": "entity",
        "polarity": "positive",
        "query": query,
        "facets": facets,
    }


@pytest.mark.parametrize(
    ("keywords", "max_keywords", "max_chars", "code"),
    [
        (
            [_keyword_payload("a", "x", []), _keyword_payload("b", "y", [])],
            1,
            64,
            "keyword_limit_exceeded",
        ),
        (
            [_keyword_payload("a", "x", []), _keyword_payload("a", "y", [])],
            8,
            64,
            "keyword_requirement_duplicate",
        ),
        ([_keyword_payload("a", "abcdef", [])], 8, 5, "keyword_too_long"),
        (
            [_keyword_payload("a", "x", [{"name": "color", "value": "blue"}])],
            8,
            64,
            "facet_name_unsupported",
        ),
        (
            [
                _keyword_payload(
                    "a",
                    "x",
                    [{"name": "rank", "value": "major"}, {"name": "rank", "value": "captain"}],
                )
            ],
            8,
            64,
            "facet_name_duplicate",
        ),
        (
            [_keyword_payload("a", "x", [{"name": "rank", "value": "m\u0430jor"}])],
            8,
            64,
            "facet_mixed_script",
        ),
    ],
)
def test_request_normalization_refusals(
    keywords: list[object], max_keywords: int, max_chars: int, code: str
) -> None:
    request = AutoBundleRequest.model_validate(_request(keywords=keywords))
    with pytest.raises(AutoBundleError) as caught:
        normalize_auto_bundle_request(
            request, max_keywords=max_keywords, max_query_characters=max_chars
        )
    assert caught.value.code == code


def test_request_normalization_sorts_and_folds_facets() -> None:
    request = AutoBundleRequest.model_validate(
        _request(
            keywords=[
                _keyword_payload(
                    "req-1",
                    "  Cảnh  Sát ",
                    [{"name": "season", "value": "WINTER"}, {"name": "rank", "value": "Major"}],
                )
            ]
        )
    )
    (keyword,) = normalize_auto_bundle_request(request, max_keywords=8, max_query_characters=64)
    assert keyword.query_text == "cảnh sát"
    assert keyword.facets == (("rank", "major"), ("season", "winter"))
    assert {"rank", "season"} <= AUTO_FACET_NAMES


# Selection: threshold, ordering, gates, multiplicity, rights and roles.


def test_threshold_gates_raw_cosine_only_not_the_fused_score() -> None:
    lexical_hit = _record("lexical-hit")
    dense_hit = _record("dense-hit")
    scored = [_scored(lexical_hit, raw=0.0, lexical=1.0), _scored(dense_hit, raw=0.51)]
    # The lexical hit ranks first by fused score but its raw cosine is below threshold.
    assert scored[0].fusion_score > scored[1].fusion_score
    resolution = _resolve(scored, {r.record_id: _evidence(r) for r in (lexical_hit, dense_hit)})
    assert [entry.record_id for entry in resolution.entries] == ["dense-hit"]
    assert resolution.above_threshold_count == 1


def test_no_candidate_at_threshold_resolves_without_match() -> None:
    record = _record("below")
    resolution = _resolve([_scored(record, raw=0.4999)], {"below": _evidence(record)})
    assert resolution.status == "no_match_above_threshold"
    assert resolution.entries == () and resolution.drops == ()
    at_threshold = _resolve([_scored(record, raw=0.5)], {"below": _evidence(record)})
    assert at_threshold.status == "matched"


def test_ties_break_by_raw_cosine_then_record_id_fail_07() -> None:
    first = _scored(_record("b"), raw=0.9, lexical=0.0)
    second = _scored(_record("a"), raw=0.9, lexical=0.0)
    higher_raw = ScoredRetrievalRecord(
        record=_record("c"),
        lexical_score=first.lexical_score,
        raw_cosine=0.95,
        dense_score=first.dense_score,
        fusion_score=first.fusion_score,
    )
    ranked = rank_scored_records([first, second, higher_raw])
    assert [item.record.record_id for item in ranked] == ["c", "a", "b"]


def test_multiplicity_keeps_same_identity_views_neg_04() -> None:
    records = [_record("view-1"), _record("view-2")]
    evidence = {r.record_id: _evidence(r, subjects=("entity-a",)) for r in records}
    resolution = _resolve([_scored(r, raw=0.9) for r in records], evidence)
    assert [entry.record_id for entry in resolution.entries] == ["view-1", "view-2"]
    assert not resolution.multiplicity_clamped
    assert {entry.identity_key for entry in resolution.entries} == {("entity-a",)}


def test_multiplicity_clamps_distinct_identities_to_top_1_neg_04() -> None:
    records = [_record("top"), _record("other")]
    evidence = {
        "top": _evidence(records[0], subjects=("entity-a",)),
        "other": _evidence(records[1], subjects=("entity-b",)),
    }
    resolution = _resolve([_scored(records[0], raw=0.9), _scored(records[1], raw=0.8)], evidence)
    assert [entry.record_id for entry in resolution.entries] == ["top"]
    assert resolution.multiplicity_clamped
    assert resolution.clamped_record_ids == ("other",)


def test_identity_key_falls_back_to_the_asset() -> None:
    record = _record("lonely")
    resolution = _resolve([_scored(record, raw=0.9)], {"lonely": _evidence(record, subjects=())})
    assert resolution.entries[0].identity_key == ("asset-lonely",)


def test_rights_expiring_inside_the_horizon_are_dropped_con_02() -> None:
    soon = _record("soon", rights=_rights("soon", expires_at=NOW + timedelta(seconds=10)))
    later = _record("later", rights=_rights("later", expires_at=NOW + timedelta(days=2)))
    naive = _record("naive", rights=_rights("naive", expires_at=datetime(2030, 1, 1)))
    evidence = {r.record_id: _evidence(r) for r in (soon, later, naive)}
    resolution = _resolve(
        [_scored(soon, raw=0.95), _scored(naive, raw=0.92), _scored(later, raw=0.9)],
        evidence,
        policy=_selection(per_keyword_max_references=3),
    )
    assert [entry.record_id for entry in resolution.entries] == ["later"]
    assert {drop.record_id: drop.reason for drop in resolution.drops} == {
        "soon": "dropped_rights_expiring",
        "naive": "dropped_rights_expiring",
    }
    shorter = _resolve(
        [_scored(soon, raw=0.95)], evidence, policy=_selection(min_rights_validity_seconds=5)
    )
    assert [entry.record_id for entry in shorter.entries] == ["soon"]


@pytest.mark.parametrize(
    ("cloud", "retention", "require_retention", "kept"),
    [
        (DENIED, True, False, False),
        (UNKNOWN, True, False, False),
        (GRANTED, None, True, False),
        (GRANTED, False, True, False),
        (GRANTED, True, True, True),
        (GRANTED, None, False, True),
    ],
)
def test_cloud_destination_requires_cloud_rights_id_07(
    cloud: RightsDecision, retention: bool | None, require_retention: bool, kept: bool
) -> None:
    record = _record("cloudy", rights=_rights("cloudy", cloud=cloud, retention=retention))
    resolution = _resolve(
        [_scored(record, raw=0.9)],
        {"cloudy": _evidence(record)},
        policy=_selection(destination="cloud", require_cloud_retention=require_retention),
    )
    assert bool(resolution.entries) is kept
    if not kept:
        assert [drop.reason for drop in resolution.drops] == ["dropped_cloud_rights"]
    local = _resolve([_scored(record, raw=0.9)], {"cloudy": _evidence(record)})
    assert local.entries


def test_stated_facets_must_match_and_unstated_facets_are_unconstrained() -> None:
    records = [_record("match"), _record("mismatch"), _record("missing"), _record("unknown")]
    evidence = {
        "match": _evidence(
            records[0], facets={"rank": FacetValue(state=FacetState.KNOWN, value="Major")}
        ),
        "mismatch": _evidence(
            records[1], facets={"rank": FacetValue(state=FacetState.KNOWN, value="captain")}
        ),
        "missing": _evidence(records[2]),
        "unknown": _evidence(records[3], facets={"rank": FacetValue(state=FacetState.UNKNOWN)}),
    }
    scored = [_scored(record, raw=0.9 - index / 100) for index, record in enumerate(records)]
    stated = _resolve(
        scored,
        evidence,
        keyword=_keyword(facets=(("rank", "major"),)),
        policy=_selection(per_keyword_max_references=4),
    )
    assert [entry.record_id for entry in stated.entries] == ["match"]
    assert "facet:rank=Major" in stated.entries[0].binding.matched_facts
    assert {drop.record_id: drop.reason for drop in stated.drops} == {
        "mismatch": "dropped_gate_failed",
        "missing": "dropped_gate_unknown",
        "unknown": "dropped_gate_unknown",
    }
    unstated = _resolve(scored[:2], evidence, policy=_selection(per_keyword_max_references=4))
    assert [entry.record_id for entry in unstated.entries] == ["match", "mismatch"]
    assert "facet_unconstrained:rank" in unstated.entries[0].annotations
    assert {"target_identity_unconstrained", "domain_unconstrained"} <= set(
        unstated.entries[0].annotations
    )


@pytest.mark.parametrize(
    ("index", "reason"), [(DENIED, "dropped_gate_failed"), (UNKNOWN, "dropped_gate_unknown")]
)
def test_index_rights_gate_drops_candidates(index: RightsDecision, reason: str) -> None:
    record = _record("gated", rights=_rights("gated", index=index))
    resolution = _resolve([_scored(record, raw=0.9)], {"gated": _evidence(record)})
    assert resolution.entries == ()
    assert [drop.reason for drop in resolution.drops] == [reason]


def test_role_strength_conflict_and_media_type_drop() -> None:
    conflict = _record(
        "conflict",
        role=ReferenceRole.CONTEXT_REFERENCE,
        strength=BindingStrength.MUST_MATCH,
    )
    gif = _record("gif", content_type="image/gif")
    jpeg = _record("jpeg", content_type="image/jpeg")
    evidence = {r.record_id: _evidence(r) for r in (conflict, gif, jpeg)}
    resolution = _resolve(
        [_scored(conflict, raw=0.9), _scored(gif, raw=0.8), _scored(jpeg, raw=0.7)],
        evidence,
        policy=_selection(allowed_media_types=frozenset({"image/png", "image/gif"}) & ALL_MEDIA),
    )
    assert resolution.entries == ()
    assert {drop.record_id: drop.reason for drop in resolution.drops} == {
        "conflict": "dropped_gate_failed",
        "gif": "dropped_media_type",
        "jpeg": "dropped_media_type",
    }


def test_negative_and_verification_roles_never_reach_the_editor_neg_05() -> None:
    negative = _record(
        "negative",
        role=ReferenceRole.NEGATIVE_EXAMPLE,
        strength=BindingStrength.MUST_NOT_MATCH,
    )
    verify = _record(
        "verify", role=ReferenceRole.VERIFICATION_ONLY, strength=BindingStrength.VERIFY_ONLY
    )
    no_editor_right = _record("no-editor", rights=_rights("no-editor", editor=DENIED))
    editor = _record("editor")
    records = (negative, verify, no_editor_right, editor)
    evidence = {r.record_id: _evidence(r) for r in records}
    policy = _selection(per_keyword_max_references=4)
    resolution = _resolve(
        [_scored(r, raw=0.9 - i / 100) for i, r in enumerate(records)], evidence, policy=policy
    )
    assert [entry.record_id for entry in resolution.entries] == [
        "negative",
        "verify",
        "no-editor",
        "editor",
    ]
    bundle = _bundle([resolution], policy)
    assert [item.record_id for item in bundle.editor_projection] == ["editor"]
    assert [item.record_id for item in bundle.verifier_projection] == [
        "negative",
        "verify",
        "no-editor",
        "editor",
    ]
    by_id = {entry.record_id: entry for entry in resolution.entries}
    assert by_id["editor"].binding.allowed_transfers == {"geometry"}
    assert by_id["no-editor"].binding.allowed_transfers == frozenset()
    assert by_id["negative"].binding.allowed_transfers == frozenset()


def test_editor_projection_deduplicates_blobs_per_keyword() -> None:
    shared = _record("shared")
    twin = shared.model_copy(update={"record_id": "shared-twin"})
    evidence = {"shared": _evidence(shared), "shared-twin": _evidence(twin)}
    policy = _selection()
    resolution = _resolve([_scored(shared, raw=0.9), _scored(twin, raw=0.8)], evidence)
    bundle = _bundle([resolution], policy)
    assert len(resolution.entries) == 2
    assert [item.record_id for item in bundle.editor_projection] == ["shared"]


def test_oversized_blob_is_a_recorded_drop_and_a_wrong_blob_fails_closed() -> None:
    first, second = _record("big"), _record("small")
    evidence = {r.record_id: _evidence(r) for r in (first, second)}

    def too_large_for_big(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        if record.record_id == "big":
            return "dropped_blob_too_large"
        return _blob_ok(record, asset)

    resolution = _resolve(
        [_scored(first, raw=0.9), _scored(second, raw=0.8)], evidence, blob=too_large_for_big
    )
    assert [entry.record_id for entry in resolution.entries] == ["small"]
    assert [drop.reason for drop in resolution.drops] == ["dropped_blob_too_large"]

    def wrong_digest(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        return AutoBundleBlob(
            blob_id="0" * 64, media_type="image/png", width=1, height=1, byte_size=1
        )

    with pytest.raises(AutoBundleError) as caught:
        _resolve([_scored(first, raw=0.9)], evidence, blob=wrong_digest)
    assert (caught.value.status_code, caught.value.code) == (409, "blob_integrity_failed")


def test_snapshot_inconsistencies_fail_closed() -> None:
    record = _record("orphan")
    with pytest.raises(AutoBundleError) as missing:
        _resolve([_scored(record, raw=0.9)], {})
    assert (missing.value.status_code, missing.value.code) == (500, "auto_bundle_snapshot_invalid")
    stale = _record("stale", document_sha="f" * 64)
    with pytest.raises(AutoBundleError) as changed:
        _resolve([_scored(stale, raw=0.9)], {"stale": _evidence(stale)})
    assert (changed.value.status_code, changed.value.code) == (409, "evidence_not_current")


def test_candidate_window_bounds_evaluation() -> None:
    records = [_record(f"r{i}", rights=_rights(f"r{i}", index=DENIED)) for i in range(4)]
    good = _record("good")
    evidence = {r.record_id: _evidence(r) for r in (*records, good)}
    scored = [_scored(r, raw=0.9) for r in records] + [_scored(good, raw=0.6)]
    narrow = _resolve(scored, evidence, policy=_selection(candidate_window=4))
    assert narrow.entries == () and narrow.evaluated_count == 4
    wide = _resolve(scored, evidence, policy=_selection(candidate_window=5))
    assert [entry.record_id for entry in wide.entries] == ["good"]


# Bundle contract (ATK-PRO-06, ATK-ID-03 digest binding).

_PATH_LIKE = re.compile(r"^(?:[A-Za-z]:[\\/]|/|\\\\|file:)|\\")


def _strings(value: object, keys: list[str]) -> list[str]:
    if isinstance(value, dict):
        keys.extend(value)
        return [item for nested in value.values() for item in _strings(nested, keys)]
    if isinstance(value, list):
        return [item for nested in value for item in _strings(nested, keys)]
    return [value] if isinstance(value, str) else []


def test_bundle_has_no_filesystem_paths_pro_06() -> None:
    policy = _selection()
    record = _record("pathless")
    resolution = _resolve([_scored(record, raw=0.9)], {"pathless": _evidence(record)})
    payload = _bundle([resolution], policy).model_dump(mode="json")
    keys: list[str] = []
    values = _strings(payload, keys)
    assert not [key for key in keys if "path" in key.lower() or "file" in key.lower()]
    assert not [value for value in values if _PATH_LIKE.search(value)]


def test_bundle_round_trips_and_binds_its_threshold_set_id_03() -> None:
    policy = _selection()
    record = _record("bound")
    resolution = _resolve([_scored(record, raw=0.9)], {"bound": _evidence(record)})
    bundle = _bundle([resolution], policy)
    assert bundle.threshold_set_digest == threshold_set_digest(bundle.threshold_set)
    assert AutoReferenceBundle.model_validate_json(bundle.model_dump_json()) == bundle
    tampered = bundle.model_dump(mode="json")
    tampered["threshold_set"]["min_dense_cosine"] = 0.1
    with pytest.raises(ValidationError):
        AutoReferenceBundle.model_validate(tampered)
    other_identity = _threshold_set(policy).model_copy(update={"embedding_revision": "other"})
    assert threshold_set_digest(other_identity) != bundle.threshold_set_digest


def test_bundle_rejects_entries_that_break_the_selection_invariants() -> None:
    policy = _selection()
    record = _record("strict")
    resolution = _resolve([_scored(record, raw=0.9)], {"strict": _evidence(record)})
    stricter = _selection(min_dense_cosine=0.95)
    with pytest.raises(ValidationError):
        _bundle([resolution], stricter)
    with pytest.raises(ValidationError):
        _bundle([resolution, resolution], policy)
    with pytest.raises(ValidationError):
        _bundle([resolution], policy, destination="cloud")


def test_bundle_expires_at_the_earliest_rights_expiry() -> None:
    policy = _selection(min_rights_validity_seconds=60)
    expiry = NOW + timedelta(minutes=30)
    record = _record("expiring", rights=_rights("expiring", expires_at=expiry))
    resolution = _resolve(
        [_scored(record, raw=0.9)], {"expiring": _evidence(record)}, policy=policy
    )
    assert _bundle([resolution], policy).expires_at == expiry


# Properties (brief item 8): ordering, k and threshold, completeness, gates.

_ROLES = (
    (ReferenceRole.COMPONENT_EVIDENCE, BindingStrength.MUST_MATCH),
    (ReferenceRole.NEGATIVE_EXAMPLE, BindingStrength.MUST_NOT_MATCH),
    (ReferenceRole.VERIFICATION_ONLY, BindingStrength.VERIFY_ONLY),
    (ReferenceRole.CONTEXT_REFERENCE, BindingStrength.MUST_MATCH),
)
_RANK_FACETS = (
    None,
    FacetValue(state=FacetState.KNOWN, value="major"),
    FacetValue(state=FacetState.KNOWN, value="captain"),
    FacetValue(state=FacetState.UNKNOWN),
)


@st.composite
def _selection_cases(draw: st.DrawFn) -> dict[str, object]:
    count = draw(st.integers(min_value=1, max_value=8))
    records: list[ScoredRetrievalRecord] = []
    evidence: dict[str, KnowledgeCandidateEvidence] = {}
    oracle: dict[str, bool] = {}
    too_large: set[str] = set()
    stated_rank = draw(st.sampled_from((None, "major")))
    destination = draw(st.sampled_from(("local", "cloud")))
    media = draw(st.sampled_from((ALL_MEDIA, frozenset({"image/png"}))))
    # Draws are weighted toward passing gates so that multi-entry and clamped
    # resolutions are common, while every failing gate still appears.
    for index in range(count):
        record_id = f"rec-{index}"
        role, strength = draw(st.sampled_from((_ROLES[0], _ROLES[0], _ROLES[0], *_ROLES)))
        index_right = draw(st.sampled_from((GRANTED,) * 4 + (DENIED, UNKNOWN)))
        cloud = draw(st.sampled_from((GRANTED, GRANTED, GRANTED, DENIED)))
        expiry = draw(
            st.sampled_from(
                (None, None, None, NOW + timedelta(seconds=30), NOW + timedelta(days=3))
            )
        )
        content_type = draw(st.sampled_from(("image/png", "image/png", "image/png", "image/jpeg")))
        rank = draw(st.sampled_from((_RANK_FACETS[1], _RANK_FACETS[1], *_RANK_FACETS)))
        record = _record(
            record_id,
            role=role,
            strength=strength,
            content_type=content_type,
            rights=_rights(record_id, index=index_right, cloud=cloud, expires_at=expiry),
        )
        subject = draw(st.sampled_from(("entity-a", "entity-a", "entity-b")))
        evidence[record_id] = _evidence(
            record, subjects=(subject,), facets={} if rank is None else {"rank": rank}
        )
        raw = draw(st.sampled_from((-0.5, 0.2, 0.5, 0.7, 0.7, 0.9, 0.9, 1.0)))
        lexical = draw(st.sampled_from((0.0, 0.0, 0.5, 1.0)))
        records.append(_scored(record, raw=raw, lexical=lexical))
        if draw(st.integers(min_value=0, max_value=7)) == 0:
            too_large.add(record_id)
        facet_ok = stated_rank is None or (
            rank is not None and rank.state is FacetState.KNOWN and rank.value == stated_rank
        )
        # CONTEXT_REFERENCE is drawn only with MUST_MATCH, a role-strength conflict.
        oracle[record_id] = (
            role is not ReferenceRole.CONTEXT_REFERENCE
            and index_right is GRANTED
            and facet_ok
            and content_type in media
            and (expiry is None or expiry >= NOW + timedelta(seconds=3600))
            and (destination == "local" or cloud is GRANTED)
            and record_id not in too_large
        )
    policy = _selection(
        min_dense_cosine=draw(st.sampled_from((-1.0, 0.0, 0.5, 0.5, 0.7, 0.95))),
        per_keyword_max_references=draw(st.integers(min_value=1, max_value=4)),
        candidate_window=draw(st.integers(min_value=1, max_value=8)),
        destination=destination,
        allowed_media_types=media,
    )
    order = draw(st.permutations(range(count)))
    return {
        "scored": records,
        "shuffled": [records[i] for i in order],
        "evidence": evidence,
        "oracle": oracle,
        "too_large": too_large,
        "policy": policy,
        "keyword": _keyword(facets=() if stated_rank is None else (("rank", stated_rank),)),
    }


def _case_blob(too_large: set[str]) -> object:
    def verdict(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        if record.record_id in too_large:
            return "dropped_blob_too_large"
        return _blob_ok(record, asset)

    return verdict


@given(_selection_cases())
def test_selection_invariants_property(case: dict[str, object]) -> None:
    scored = case["scored"]
    evidence = case["evidence"]
    policy = case["policy"]
    oracle = case["oracle"]
    keyword = case["keyword"]
    assert isinstance(scored, list) and isinstance(policy, AutoSelectionPolicy)
    assert isinstance(evidence, dict) and isinstance(oracle, dict)
    assert isinstance(keyword, NormalizedKeyword)
    blob = _case_blob(case["too_large"])  # type: ignore[arg-type]
    resolution = _resolve(scored, evidence, keyword=keyword, policy=policy, blob=blob)
    shuffled = _resolve(
        case["shuffled"],  # type: ignore[arg-type]
        evidence,
        keyword=keyword,
        policy=policy,
        blob=blob,
    )
    # Ordering: permuting the input never changes the result.
    assert shuffled == resolution
    ranked = [item.record.record_id for item in rank_scored_records(scored)]
    by_id = {item.record.record_id: item for item in scored}
    pool = [rid for rid in ranked if by_id[rid].raw_cosine >= policy.min_dense_cosine]
    window = pool[: policy.candidate_window]
    # Oracle: the first k accepted window candidates, then the identity clamp.
    accepted: list[str] = []
    evaluated = 0
    for rid in window:
        if len(accepted) >= policy.per_keyword_max_references:
            break
        evaluated += 1
        if oracle[rid]:
            accepted.append(rid)
    expected = accepted
    if len(accepted) > 1:
        keys = [resolution_key(evidence[rid]) for rid in accepted]
        if any(key != keys[0] for key in keys[1:]):
            expected = accepted[:1]
    kept = [entry.record_id for entry in resolution.entries]
    event(f"kept={len(kept)}")
    event(f"clamped={resolution.multiplicity_clamped}")
    event(f"dropped={bool(resolution.drops)}")
    assert kept == expected
    # k and threshold; every kept entry passed every gate.
    assert len(kept) <= policy.per_keyword_max_references
    for entry in resolution.entries:
        assert entry.scores.raw_cosine >= policy.min_dense_cosine
        assert entry.binding.decision is BindingDecision.ACCEPTED
        assert entry.binding.requirement_id == keyword.requirement_id
        assert all(gate.state is GateState.PASS for gate in entry.candidate.applicability_gates)
    assert len({entry.identity_key for entry in resolution.entries}) <= 1
    # Completeness: every evaluated window candidate is kept, dropped or clamped once.
    dropped = [drop.record_id for drop in resolution.drops]
    clamped = list(resolution.clamped_record_ids)
    assert sorted(kept + dropped + clamped) == sorted(window[:evaluated])
    assert resolution.evaluated_count == evaluated
    assert resolution.above_threshold_count == len(pool)
    assert (resolution.status == "matched") is bool(kept)


def resolution_key(evidence: KnowledgeCandidateEvidence) -> tuple[str, ...]:
    subjects = sorted(evidence.subject_ids - {evidence.asset_id})
    return tuple(subjects) if subjects else (evidence.asset_id,)


@given(st.lists(_selection_cases(), min_size=1, max_size=4))
def test_every_keyword_resolves_exactly_once_property(cases: list[dict[str, object]]) -> None:
    policy = _selection(min_dense_cosine=0.5, per_keyword_max_references=2)
    resolutions = []
    for index, case in enumerate(cases):
        resolutions.append(
            _resolve(
                case["scored"],  # type: ignore[arg-type]
                case["evidence"],  # type: ignore[arg-type]
                keyword=_keyword(requirement_id=f"req-{index}", query=f"keyword {index}"),
                policy=policy,
                blob=_case_blob(case["too_large"]),  # type: ignore[arg-type]
            )
        )
    bundle = _bundle(resolutions, policy)
    assert [item.requirement_id for item in bundle.keywords] == [
        f"req-{index}" for index in range(len(cases))
    ]
    assert all(item.status in {"matched", "no_match_above_threshold"} for item in bundle.keywords)
    assert bundle.status == "ready"
    assert AutoReferenceBundle.model_validate_json(bundle.model_dump_json()) == bundle
