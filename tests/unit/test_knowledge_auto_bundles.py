"""R3-A2 automatic bundle selection, normalization and contract tests (pure module).

Every record, policy and blob verdict here is a labelled test double built in memory;
no store, model, network or credential is used.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import event, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.embedding_families import EmbeddingRunIdentity, qwen3_prompt_identity
from image_correction.knowledge_auto_bundles import (
    AUTO_FACET_NAMES,
    AUTO_THRESHOLD_SET_VERSION,
    FACET_POLICY,
    MULTIPLICITY_POLICY,
    QUERY_NORMALIZATION,
    QUERY_UNICODE_VERSION,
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
    derive_auto_projections,
    letter_script_families,
    normalize_auto_bundle_request,
    normalize_ingress_text,
    rank_scored_records,
    resolve_keyword,
    snapshot_authorization,
    threshold_set_digest,
)
from image_correction.knowledge_contracts import (
    FacetState,
    FacetValue,
    KnowledgeDomain,
    RightsPolicyPayload,
    TransferPolicyPayload,
    canonical_json_bytes,
    knowledge_payload_sha256,
)
from image_correction.knowledge_index import KnowledgeCandidateEvidence
from image_correction.knowledge_unicode import (
    DEFAULT_IGNORABLE_RANGES,
    LETTER_SCRIPT_RUNS,
    UNICODE_TABLE_VERSION,
    is_default_ignorable,
    letter_script_family,
)
from image_correction.reference_retrieval import (
    HybridRetrievalError,
    RetrievalRecord,
    ScoredRetrievalRecord,
    _raw_cosine,
)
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
    document_rights: RightsPolicy | None = None,
    document_transfers: frozenset[str] | None = None,
) -> RetrievalRecord:
    """A snapshot record whose document joins asset, rights and transfer payloads.

    ``document_rights`` and ``document_transfers`` make the joined document disagree with
    the typed record, as a corrupted snapshot would.
    """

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
    document = {
        "asset": asset.model_dump(mode="json"),
        "rights": _json_form(RightsPolicyPayload(rights_policy=document_rights or policy)),
        "transfer": _json_form(_transfer_payload(record_id, document_transfers or transfers)),
        "evidence": [],
    }
    return RetrievalRecord(
        record_id=record_id,
        searchable_text=json.dumps(document),
        evidence_document=json.dumps(document),
        vector=(1.0, 0.0, 0.0),
        candidate=candidate,
        rights_policy=policy,
    )


def _transfer_payload(record_id: str, transfers: frozenset[str]) -> TransferPolicyPayload:
    return TransferPolicyPayload(
        transfer_policy_id=f"transfer-{record_id}",
        subject_id=f"asset-{record_id}",
        transfer_policy=TransferPolicy(allowed_properties=transfers),
    )


def _json_form(payload: RightsPolicyPayload | TransferPolicyPayload) -> object:
    # The index joins each payload in its canonical JSON form (knowledge_index.py).
    return json.loads(canonical_json_bytes(payload.model_dump(mode="python")))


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
        "rights_class_uses": {},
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
        embedding_revision="97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
        dimensions=3,
        embedding_identity=EmbeddingRunIdentity.model_validate(
            qwen3_prompt_identity(
                allow_tf32=False,
                instruction="test-owned instruction",
                dtype="float32",
                max_length_tokens=512,
                dimensions=3,
            ).as_dict()
        ),
        record_text_form="canonical_json_v1",
        lexical_form="unicode61_v1",
        lexical_column_weights={"exact": 1.0},
        rights_class_uses=policy.rights_class_uses,
        query_normalization=QUERY_NORMALIZATION,
        unicode_version=QUERY_UNICODE_VERSION,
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
        "request_version": "auto-bundle-request-v4",
        "max_bundle_bytes": 16_777_216,
        "per_keyword_max_references": 2,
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


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # Default_Ignorable_Code_Point characters outside Cf vanish (R3-A2 T3).
        ("blue\ufe0f shoulder", "blue shoulder"),  # VARIATION SELECTOR-16 (Mn)
        ("blue\ufe00 shoulder", "blue shoulder"),  # VARIATION SELECTOR-1 (Mn)
        ("blue\U000e0100 shoulder", "blue shoulder"),  # VARIATION SELECTOR-17 (Mn)
        ("blu\u034fe shoulder", "blue shoulder"),  # COMBINING GRAPHEME JOINER (Mn)
        ("blue\u115fshoulder", "blueshoulder"),  # HANGUL CHOSEONG FILLER (Lo)
        ("blue\u180eshoulder", "blueshoulder"),  # MONGOLIAN VOWEL SEPARATOR (Cf)
        ("\U000e0041blue", "blue"),  # TAG LATIN CAPITAL LETTER A (Cf)
        # Blank-looking symbols fold to one space instead of joining the words.
        ("blue\u2800shoulder", "blue shoulder"),  # BRAILLE PATTERN BLANK (So)
        ("blue\u3164shoulder", "blue shoulder"),  # HANGUL FILLER (Lo, ignorable)
        ("blue\uffa0 \u2800shoulder", "blue shoulder"),  # HALFWIDTH HANGUL FILLER
    ],
)
def test_default_ignorables_vanish_and_blank_symbols_split_uni_07(raw: str, expected: str) -> None:
    assert normalize_ingress_text(raw, field="keyword") == expected
    assert normalize_ingress_text(raw, field="facet") == expected


def test_musical_null_notehead_is_a_pinned_residual_uni_07() -> None:
    # Residual: U+1D159 renders blank in some fonts but is a visible symbol (So), not
    # default-ignorable, so it is kept and the keyword simply matches nothing.
    assert normalize_ingress_text("blue\U0001d159", field="keyword") == "blue\U0001d159"


_INVISIBLE = ("\u034f", "\ufe0f", "\ufe00", "\U000e0100", "\u200b", "\u200d", "\xad", "\u2060")
_BLANKS = (" ", "\xa0", "\u3000", "\t", "\u2800", "\u3164", "\uffa0")


@given(
    words=st.lists(
        st.text(st.characters(categories=("Ll", "Lu", "Nd")), min_size=1, max_size=6),
        min_size=1,
        max_size=4,
    ),
    data=st.data(),
)
def test_invisible_and_blank_variants_give_one_request_digest_property(
    words: list[str], data: st.DataObject
) -> None:
    # Equivalent spellings (invisible characters inserted anywhere, any blank between
    # words) normalize to one request, so a retry never gets idempotency_conflict.
    variant_words = []
    for word in words:
        characters = list(word)
        for _ in range(data.draw(st.integers(min_value=0, max_value=3))):
            position = data.draw(st.integers(min_value=0, max_value=len(characters)))
            characters.insert(position, data.draw(st.sampled_from(_INVISIBLE)))
        variant_words.append("".join(characters))
    separators = [data.draw(st.sampled_from(_BLANKS)) for _ in words]
    variant = "".join(word + sep for word, sep in zip(variant_words, separators, strict=True))

    def outcome(query: str) -> object:
        request = AutoBundleRequest.model_validate(
            _request(keywords=[_keyword_payload("req-1", query, [])])
        )
        try:
            return normalize_auto_bundle_request(request, max_keywords=8, max_query_characters=512)
        except AutoBundleError as error:
            return error.code

    plain = outcome(" ".join(words))
    assert outcome(variant) == plain
    event(f"accepted={not isinstance(plain, str)}")


def test_zero_width_space_joins_words_residual_uni_05() -> None:
    # Residual (decision D5): Cf characters are removed as the brief says, which joins
    # the words around a zero-width space instead of splitting them.
    assert normalize_ingress_text("police\u200bofficer", field="keyword") == "policeofficer"


def test_caseless_folding_is_locale_independent_uni_06() -> None:
    assert normalize_ingress_text("MAJOR", field="facet") == "major"
    assert normalize_ingress_text("Straße", field="facet") == "strasse"
    assert normalize_ingress_text("ΣΑΣ", field="facet") == "\u03c3\u03b1\u03c3"
    # Turkish dotted capital I folds to i plus U+0307 in every locale.
    assert normalize_ingress_text("İSTANBUL", field="facet") == "i\u0307stanbul"
    assert normalize_ingress_text("ISTANBUL", field="facet") == "istanbul"


ACUTE = chr(0x0301)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("γάτα χωρίς καπέλο", "γάτα χωρίσ καπέλο"),
        ("ΓΆΤΑ ΧΩΡΊΣ ΚΑΠΈΛΟ", "γάτα χωρίσ καπέλο"),
        ("γάτα χωρίσ καπέλο", "γάτα χωρίσ καπέλο"),
        ("ΟΔΟΣ.", "οδοσ."),
        ("ΟΔΟΣ-ΣΤΑΘΜΟΣ", "οδοσ-σταθμοσ"),
        (f"ΑΣ{ACUTE}Β", f"ασ{ACUTE}β"),  # noqa: RUF001
        ("Σ", "σ"),  # noqa: RUF001
        ("ς", "σ"),  # noqa: RUF001
        ("σςσ", "\u03c3" * 3),
    ],
)
def test_casefolding_uses_unicode_default_caseless_form(raw: str, expected: str) -> None:
    assert normalize_ingress_text(raw, field="keyword") == expected
    assert normalize_ingress_text(expected, field="keyword") == expected


@given(st.text(st.sampled_from(f"ΣσςΑαΆάΒβ {ACUTE}.-'"), max_size=12))
def test_sigma_forms_fold_caselessly_to_one_spelling_property(text: str) -> None:
    try:
        folded = normalize_ingress_text(text, field="keyword")
    except AutoBundleError as error:
        assert error.code == "keyword_empty_after_normalization"
        return
    final_sigma, sigma = "ς", "σ"  # noqa: RUF001
    for variant in (
        text.upper(),
        text.lower(),
        text.replace(final_sigma, sigma),
        text.replace(sigma, final_sigma),
    ):
        assert normalize_ingress_text(variant, field="keyword") == folded
    assert folded == unicodedata.normalize("NFC", folded.casefold())


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("police\ue000", "keyword_character_unsupported"),
        ("police\u0378", "keyword_character_unsupported"),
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
        normalize_ingress_text("\ue000", field="facet")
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
    hoa_grave_on_o = "Ho\u0300a"
    hoa_grave_on_a = "Hoa\u0300"
    assert normalize_ingress_text(hoa_grave_on_o, field="keyword") != normalize_ingress_text(
        hoa_grave_on_a, field="keyword"
    )


def test_script_family_edges_are_pinned() -> None:
    assert letter_script_families("cảnh sát giao thông") == {"LATIN"}
    assert letter_script_families("警察 けいさつ ケイサツ 경찰") == {
        "HANI",
        "HIRAGANA",
        "KATAKANA",
        "HANGUL",
    }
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
    # Attempt 1 grouped unnamed Tangut ideographs as "UNNAMED"; the Script property
    # names them, so Tangut is its own family and a Tangut-plus-Latin keyword is refused.
    assert letter_script_families("\U00017000") == {"TANGUT"}
    assert letter_script_families("\U00017000a") == {"TANGUT", "LATIN"}
    # Residual: Latin beside Japanese stays mixed (UTS #39 "Highly Restrictive" would
    # allow it; that is a PM proposal, not this contract).
    assert letter_script_families("tシャツ") == {"KATAKANA", "LATIN"}


@pytest.mark.parametrize(
    ("keyword", "families"),
    [
        # Common or Inherited letters whose Script_Extensions name one family.
        ("コーヒー", {"KATAKANA"}),  # katakana with the prolonged sound mark
        ("ビール", {"KATAKANA"}),
        ("ひらがなー", {"HIRAGANA"}),  # hiragana with U+30FC
        # Neutral Common letters: ordinal indicators and the script-small l.
        ("1\u00aa edici\u00f3n", {"LATIN"}),
        ("3\u00ba andar", {"LATIN"}),
        ("5\u2113 bottle", {"LATIN"}),
        ("\u2113", frozenset()),
    ],
)
def test_common_letters_resolve_by_script_extensions_t2(
    keyword: str, families: frozenset[str]
) -> None:
    normalized = normalize_ingress_text(keyword, field="keyword")
    assert letter_script_families(normalized) == families
    request = AutoBundleRequest.model_validate(
        _request(keywords=[_keyword_payload("req-1", keyword, [])])
    )
    (accepted,) = normalize_auto_bundle_request(request, max_keywords=8, max_query_characters=64)
    assert accepted.query_text == normalized


def test_unicode_tables_match_the_unicode_properties() -> None:
    # The committed tables are generated; re-derive them when the generator's pinned
    # regex version is installed (regex is a transitive dependency, never imported by
    # the service), and otherwise skip with the reason.
    regex = pytest.importorskip("regex")
    from scripts import generate_knowledge_unicode_tables as generator

    if regex.__version__ != generator.GENERATOR_REGEX_VERSION:
        pytest.skip(f"regex {regex.__version__} is not the generator's pinned version")
    if unicodedata.unidata_version != generator.GENERATOR_UNICODEDATA_VERSION:
        pytest.skip("the runtime Unicode version differs from the generated tables")
    rendered = generator.render_module(*generator.derive_tables(regex))
    assert generator.TARGET.read_bytes().decode("utf-8") == rendered


def test_unicode_tables_are_ordered_and_cover_every_runtime_letter() -> None:
    for table in (DEFAULT_IGNORABLE_RANGES, LETTER_SCRIPT_RUNS):
        starts = [row[0] for row in table]
        assert starts == sorted(starts)
        for previous, current in itertools.pairwise(table):
            assert previous[0] <= previous[1] < current[0]
    assert is_default_ignorable("\u034f") and is_default_ignorable("\U000e0fff")
    assert not is_default_ignorable("a") and not is_default_ignorable("\u2800")
    assert letter_script_family("7") is None
    if unicodedata.unidata_version != UNICODE_TABLE_VERSION:
        pytest.skip("the runtime Unicode version differs from the generated tables")
    unlisted = [
        hex(code)
        for code in range(0x110000)
        if chr(code).isalpha() and (letter_script_family(chr(code)) or "").startswith("UNLISTED")
    ]
    assert unlisted == []


@given(
    letters=st.text(st.characters(categories=("Lu", "Ll", "Lo", "Lm")), min_size=1, max_size=8),
    neutrals=st.text(
        st.characters(categories=("Nd", "Zs", "Po", "Pd", "Sm", "Sc")), min_size=0, max_size=8
    ),
    data=st.data(),
)
def test_one_script_plus_neutral_characters_is_never_mixed_property(
    letters: str, neutrals: str, data: st.DataObject
) -> None:
    # Keep only letters of the first letter's family (or neutral letters), then mix in
    # characters that carry no script; the keyword must never be refused as mixed.
    family = letter_script_family(letters[0])
    same = "".join(c for c in letters if letter_script_family(c) in {family, None})
    pieces = list(same)
    for character in neutrals:
        pieces.insert(data.draw(st.integers(min_value=0, max_value=len(pieces))), character)
    keyword = "".join(pieces)
    try:
        normalized = normalize_ingress_text(keyword, field="keyword")
    except AutoBundleError as error:
        event(f"refused={error.code}")
        return
    request = AutoBundleRequest.model_validate(
        _request(keywords=[_keyword_payload("req-1", keyword, [])])
    )
    try:
        normalize_auto_bundle_request(request, max_keywords=8, max_query_characters=512)
    except AutoBundleError as error:
        # Casefolding may move a letter into another script (the micro sign residual);
        # only then may the normalized keyword be mixed.
        assert error.code == "keyword_mixed_script"
        assert letter_script_families(normalized) != letter_script_families(same)
        event("casefold-moved-script")
        return
    event("accepted")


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
    # Expiry is exclusive, as in the binding gate: rights ending exactly at the horizon
    # are already invalid there (attempt 1 accepted them with ``>=``).
    edge = _record("edge", rights=_rights("edge", expires_at=NOW + timedelta(seconds=3600)))
    after = _record(
        "after", rights=_rights("after", expires_at=NOW + timedelta(seconds=3600, microseconds=1))
    )
    boundary = _resolve(
        [_scored(edge, raw=0.95), _scored(after, raw=0.9)],
        {r.record_id: _evidence(r) for r in (edge, after)},
        policy=_selection(per_keyword_max_references=3),
    )
    assert [entry.record_id for entry in boundary.entries] == ["after"]
    assert [drop.reason for drop in boundary.drops] == ["dropped_rights_expiring"]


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


def _blob_with(verdicts: Mapping[str, str], fetched: list[str]) -> object:
    """A blob verifier double that records every fetch and returns a scripted verdict."""

    def verdict(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        fetched.append(record.record_id)
        if record.record_id in verdicts:
            return verdicts[record.record_id]  # type: ignore[return-value]
        return _blob_ok(record, asset)

    return verdict


@pytest.mark.parametrize("verdict", ["blob_exceeds_byte_bound", "blob_exceeds_pixel_bound"])
def test_oversized_blob_is_a_recorded_drop_and_a_wrong_blob_fails_closed(verdict: str) -> None:
    first, second = _record("big"), _record("small")
    evidence = {r.record_id: _evidence(r) for r in (first, second)}
    fetched: list[str] = []
    resolution = _resolve(
        [_scored(first, raw=0.9), _scored(second, raw=0.8)],
        evidence,
        blob=_blob_with({"big": verdict}, fetched),
    )
    # The top candidate over a size bound is dropped; scanning continues (decision D7).
    assert [entry.record_id for entry in resolution.entries] == ["small"]
    assert [(drop.reason, drop.reason_codes) for drop in resolution.drops] == [
        ("dropped_blob_too_large", (verdict,))
    ]
    assert fetched == ["big", "small"]

    def wrong_digest(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        return AutoBundleBlob(
            blob_id="0" * 64, media_type="image/png", width=1, height=1, byte_size=1
        )

    with pytest.raises(AutoBundleError) as caught:
        _resolve([_scored(first, raw=0.9)], evidence, blob=wrong_digest)
    assert (caught.value.status_code, caught.value.code) == (409, "blob_integrity_failed")


def test_unknown_blob_verdict_fails_closed_d7() -> None:
    record = _record("odd")
    with pytest.raises(AutoBundleError) as caught:
        _resolve(
            [_scored(record, raw=0.9)],
            {"odd": _evidence(record)},
            blob=_blob_with({"odd": "dropped_blob_too_large"}, []),
        )
    assert (caught.value.status_code, caught.value.code) == (
        500,
        "auto_bundle_blob_verdict_invalid",
    )


def test_clamped_extras_are_never_fetched_and_cannot_fail_the_request_d7() -> None:
    top, other, twin = _record("top"), _record("other"), _record("twin")
    evidence = {
        "top": _evidence(top, subjects=("entity-a",)),
        "other": _evidence(other, subjects=("entity-b",)),
        "twin": _evidence(twin, subjects=("entity-a",)),
    }
    fetched: list[str] = []

    def corrupt_extras(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        fetched.append(record.record_id)
        if record.record_id != "top":
            # A fetched extra would fail the whole request with blob_integrity_failed.
            return AutoBundleBlob(
                blob_id="0" * 64, media_type="image/png", width=1, height=1, byte_size=1
            )
        return _blob_ok(record, asset)

    resolution = _resolve(
        [_scored(top, raw=0.9), _scored(other, raw=0.8), _scored(twin, raw=0.7)],
        evidence,
        policy=_selection(per_keyword_max_references=3),
        blob=corrupt_extras,
    )
    assert [entry.record_id for entry in resolution.entries] == ["top"]
    assert resolution.clamped_record_ids == ("other", "twin")
    assert fetched == ["top"]


@pytest.mark.parametrize("reserve_has_metadata", [False, True])
def test_reserved_view_uses_immutable_metadata_and_never_opens_its_raster(
    reserve_has_metadata: bool,
) -> None:
    first, reserve = _record("primary"), _record("reserve")
    records = [first, reserve]
    fetched: list[str] = []
    looked_up: list[str] = []

    def raster(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        fetched.append(record.record_id)
        assert record.record_id == "primary"
        return _blob_ok(record, asset)

    def metadata(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        looked_up.append(record.record_id)
        return _blob_ok(record, asset) if reserve_has_metadata else "blob_metadata_unavailable"

    result = resolve_keyword(
        _keyword(),
        [_scored(first, raw=0.9), _scored(reserve, raw=0.8)],
        evidence={r.record_id: _evidence(r, subjects=("entity-a",)) for r in records},
        policy=_selection(per_keyword_max_references=2, reserve_per_keyword=1),
        evaluated_at=NOW,
        blob_verdict=raster,
        reserve_verdict=metadata,
    )
    assert fetched == ["primary"]
    assert looked_up == ["reserve"]
    assert [entry.record_id for entry in result.entries] == (
        ["primary", "reserve"] if reserve_has_metadata else ["primary"]
    )
    assert [drop.reason for drop in result.drops] == (
        [] if reserve_has_metadata else ["dropped_blob_metadata_unavailable"]
    )


@pytest.mark.parametrize("reserve_corrupt", [False, True])
def test_dropped_primary_keeps_the_reserve_partition(reserve_corrupt: bool) -> None:
    records = [_record(name) for name in ("primary", "oversized", "reserve")]
    raster_reads: list[str] = []
    lookups: list[str] = []

    def raster(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        raster_reads.append(record.record_id)
        if record.record_id == "oversized":
            return "blob_exceeds_byte_bound"
        if record.record_id == "reserve" and reserve_corrupt:
            raise AutoBundleError(409, "blob_integrity_failed", "Corrupt reserve fixture.")
        return _blob_ok(record, asset)

    def metadata(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        lookups.append(record.record_id)
        return _blob_ok(record, asset)

    result = resolve_keyword(
        _keyword(),
        [_scored(record, raw=0.9 - index / 10) for index, record in enumerate(records)],
        evidence={
            record.record_id: _evidence(record, subjects=("entity-a",)) for record in records
        },
        policy=_selection(per_keyword_max_references=3, reserve_per_keyword=1),
        evaluated_at=NOW,
        blob_verdict=raster,
        reserve_verdict=metadata,
    )
    assert raster_reads == ["primary", "oversized"]
    assert lookups == ["reserve"]
    assert [entry.record_id for entry in result.entries] == ["primary", "reserve"]


def _resolve_reserve(
    names: tuple[str, ...],
    *,
    raster: Callable[[RetrievalRecord, ReferenceAsset], BlobVerdict],
    metadata: Callable[[RetrievalRecord, ReferenceAsset], BlobVerdict],
    other: str | None = None,
    window: int = 10,
) -> AutoKeywordResolution:
    records = [_record(name) for name in names]
    evidence = {
        record.record_id: _evidence(
            record, subjects=("entity-b",) if record.record_id == other else ("entity-a",)
        )
        for record in records
    }
    return resolve_keyword(
        _keyword(),
        [_scored(record, raw=0.9 - index / 100) for index, record in enumerate(records)],
        evidence=evidence,
        policy=_selection(
            per_keyword_max_references=3, reserve_per_keyword=1, candidate_window=window
        ),
        evaluated_at=NOW,
        blob_verdict=raster,
        reserve_verdict=metadata,
    )


def test_unverifiable_reserve_candidate_frees_its_slot_for_the_next_pool_asset() -> None:
    # refon: pool 4, one reserve candidate without usable metadata: the fourth asset fills it.
    looked_up: list[str] = []

    def metadata(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        looked_up.append(record.record_id)
        if record.record_id == "reserve-a":
            return "blob_metadata_unavailable"
        return _blob_ok(record, asset)

    result = _resolve_reserve(
        ("primary", "second", "reserve-a", "reserve-b"), raster=_blob_ok, metadata=metadata
    )
    assert [entry.record_id for entry in result.entries] == ["primary", "second", "reserve-b"]
    assert [entry.reserve for entry in result.entries] == [False, False, True]
    assert [drop.record_id for drop in result.drops] == ["reserve-a"]
    assert looked_up == ["reserve-a", "reserve-b"]
    assert result.evaluated_count == 4


def test_reserve_replacement_stops_at_the_end_of_the_pool_and_the_candidate_window() -> None:
    def metadata(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        return "blob_metadata_unavailable"

    names = ("primary", "second", "reserve-a", "reserve-b", "reserve-c")
    unbounded = _resolve_reserve(names, raster=_blob_ok, metadata=metadata)
    assert [entry.record_id for entry in unbounded.entries] == ["primary", "second"]
    assert [drop.record_id for drop in unbounded.drops] == ["reserve-a", "reserve-b", "reserve-c"]
    # The profile's candidate window still bounds the draw; the resolver never widens it.
    windowed = _resolve_reserve(names, raster=_blob_ok, metadata=metadata, window=4)
    assert [drop.record_id for drop in windowed.drops] == ["reserve-a", "reserve-b"]
    assert windowed.evaluated_count == 4


def test_reserve_replacement_of_another_identity_clamps_every_extra() -> None:
    def metadata(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        if record.record_id == "reserve-a":
            return "blob_metadata_unavailable"
        return _blob_ok(record, asset)

    result = _resolve_reserve(
        ("primary", "second", "reserve-a", "reserve-b"),
        raster=_blob_ok,
        metadata=metadata,
        other="reserve-b",
    )
    assert [entry.record_id for entry in result.entries] == ["primary"]
    assert result.multiplicity_clamped
    assert result.clamped_record_ids == ("second", "reserve-a", "reserve-b")


def test_dropped_primary_extra_is_not_replaced_even_with_a_reserve() -> None:
    lookups: list[str] = []

    def raster(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        return (
            "blob_exceeds_byte_bound" if record.record_id == "second" else _blob_ok(record, asset)
        )

    def metadata(record: RetrievalRecord, asset: ReferenceAsset) -> BlobVerdict:
        lookups.append(record.record_id)
        return _blob_ok(record, asset)

    result = _resolve_reserve(
        ("primary", "second", "reserve-a", "spare"), raster=raster, metadata=metadata
    )
    assert [entry.record_id for entry in result.entries] == ["primary", "reserve-a"]
    assert lookups == ["reserve-a"]
    assert result.evaluated_count == 3


def test_oversized_same_identity_extra_is_dropped_and_not_replaced_d7() -> None:
    records = [_record(f"view-{index}") for index in range(4)]
    evidence = {r.record_id: _evidence(r, subjects=("entity-a",)) for r in records}
    fetched: list[str] = []
    resolution = _resolve(
        [_scored(r, raw=0.9 - index / 100) for index, r in enumerate(records)],
        evidence,
        policy=_selection(per_keyword_max_references=3),
        blob=_blob_with({"view-1": "blob_exceeds_pixel_bound"}, fetched),
    )
    # k=3 evaluates the top and two extras; view-1 is dropped and view-3 never replaces it.
    assert [entry.record_id for entry in resolution.entries] == ["view-0", "view-2"]
    assert [drop.record_id for drop in resolution.drops] == ["view-1"]
    assert fetched == ["view-0", "view-1", "view-2"]
    assert resolution.evaluated_count == 3
    assert _bundle([resolution], _selection(per_keyword_max_references=3)).keywords == (resolution,)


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


# Raw cosine (T5): the threshold input is finite or the request fails closed.


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ((math.nan, 1.0, 0.0), (1.0, 0.0, 0.0)),
        ((1.0, 0.0, 0.0), (math.inf, 0.0, 0.0)),
        ((-math.inf, 0.0, 0.0), (1.0, 0.0, 0.0)),
        ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0)),
        ((1.0, 0.0, 0.0), (-0.0, 0.0, 0.0)),
    ],
)
def test_raw_cosine_fails_closed_on_undefined_input_t5(
    left: tuple[float, ...], right: tuple[float, ...]
) -> None:
    # Attempt 1 clamped with min(1.0, nan), which is 1.0: a perfect match.
    with pytest.raises(HybridRetrievalError):
        _raw_cosine(left, right)


def test_raw_cosine_survives_huge_and_tiny_vectors_t5() -> None:
    huge = (1e300, 1e300, -1e300)
    assert _raw_cosine(huge, huge) == pytest.approx(1.0)
    assert _raw_cosine(huge, tuple(-item for item in huge)) == pytest.approx(-1.0)
    tiny = (1e-300, 0.0, 1e-300)
    assert _raw_cosine(tiny, (1.0, 0.0, 1.0)) == pytest.approx(1.0)
    assert _raw_cosine((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)) == 0.0


_FINITE = st.floats(allow_nan=False, allow_infinity=False)


@given(
    left=st.tuples(_FINITE, _FINITE, _FINITE).filter(lambda vector: any(vector)),
    right=st.tuples(_FINITE, _FINITE, _FINITE).filter(lambda vector: any(vector)),
    shift=st.integers(min_value=-60, max_value=60),
)
def test_raw_cosine_is_bounded_symmetric_and_scale_free_property(
    left: tuple[float, float, float], right: tuple[float, float, float], shift: int
) -> None:
    cosine = _raw_cosine(left, right)
    assert math.isfinite(cosine) and -1.0 <= cosine <= 1.0
    assert _raw_cosine(right, left) == cosine
    assert _raw_cosine(left, left) == pytest.approx(1.0, abs=1e-12)
    # An exact power-of-two rescaling never changes the result (unless it would overflow
    # or underflow, where the rescaled vector is not the same direction exactly).
    try:
        scaled = tuple(math.ldexp(item, shift) for item in left)
    except OverflowError:
        event("rescale-overflow")
        return
    if all(
        original == 0.0 or abs(item) >= 2.0**-1000
        for original, item in zip(left, scaled, strict=True)
    ):
        assert _raw_cosine(scaled, right) == cosine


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
    with pytest.raises(ValidationError):
        threshold_set_digest(other_identity)


def test_threshold_digest_binds_the_text_projection_n076() -> None:
    policy = _selection()
    legacy = _threshold_set(policy)
    semantic = legacy.model_copy(update={"record_text_form": "semantic_text_v2"})
    assert legacy.version == "auto-threshold-set-v4"
    assert threshold_set_digest(legacy) != threshold_set_digest(semantic)
    with pytest.raises(ValidationError):
        threshold_set_digest(legacy.model_copy(update={"record_text_form": "markdown_v1"}))
    with pytest.raises(ValidationError):
        threshold_set_digest(legacy.model_copy(update={"version": "auto-threshold-set-v3"}))
    old_normalization = "nfc-blank-space-drop-ignorable-casefold-final-sigma-v3"
    with pytest.raises(ValidationError, match="query_normalization"):
        threshold_set_digest(legacy.model_copy(update={"query_normalization": old_normalization}))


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


def _rehashed(body: dict[str, object]) -> AutoReferenceBundle:
    """Re-seal a tampered bundle body so only the selection invariants can refuse it."""

    digest = hashlib.sha256(canonical_json_bytes(body)).hexdigest()
    return AutoReferenceBundle.model_validate(
        {**body, "bundle_id": f"autobundle-{digest[:24]}", "bundle_sha256": digest}
    )


def _sealed_body(bundle: AutoReferenceBundle) -> dict[str, object]:
    return bundle.model_dump(mode="python", exclude={"bundle_id", "bundle_sha256"})


def test_bundle_never_outlives_entry_rights_t6() -> None:
    policy = _selection(min_rights_validity_seconds=60)
    expiry = NOW + timedelta(minutes=30)
    record = _record("expiring", rights=_rights("expiring", expires_at=expiry))
    resolution = _resolve(
        [_scored(record, raw=0.9)], {"expiring": _evidence(record)}, policy=policy
    )
    body = _sealed_body(_bundle([resolution], policy))
    assert _rehashed(dict(body)).expires_at == expiry  # the re-seal alone is accepted
    body["expires_at"] = expiry + timedelta(seconds=1)
    with pytest.raises(ValidationError, match="outlives the rights"):
        _rehashed(body)


def test_bundle_refuses_incomplete_outcomes_and_foreign_rights_records() -> None:
    policy = _selection()
    kept, dropped = _record("kept"), _record("dropped", rights=_rights("dropped", index=DENIED))
    resolution = _resolve(
        [_scored(kept, raw=0.9), _scored(dropped, raw=0.8)],
        {r.record_id: _evidence(r) for r in (kept, dropped)},
    )
    assert resolution.evaluated_count == 2 and len(resolution.drops) == 1
    body = _sealed_body(_bundle([resolution], policy))
    keyword = body["keywords"][0]  # type: ignore[index]
    keyword["drops"] = ()
    with pytest.raises(ValidationError, match="account for every evaluated candidate"):
        _rehashed(body)
    body = _sealed_body(_bundle([resolution], policy))
    entry = body["keywords"][0]["entries"][0]  # type: ignore[index]
    entry["rights"]["policy_id"] = "rights-other"
    with pytest.raises(ValidationError, match="rights record is not its candidate's policy"):
        _rehashed(body)
    body = _sealed_body(_bundle([resolution], policy))
    body["keywords"][0]["evaluated_count"] = 11  # type: ignore[index]
    with pytest.raises(ValidationError):
        _rehashed(body)


@pytest.mark.parametrize(
    ("overrides", "valid"),
    [
        ({}, True),
        ({"document_rights": _rights("snap", editor=DENIED)}, False),
        ({"document_transfers": frozenset({"geometry", "color"})}, False),
    ],
)
def test_snapshot_authorization_binds_rights_and_transfer_payloads_t1(
    overrides: dict[str, object], valid: bool
) -> None:
    record = _record("snap", **overrides)  # type: ignore[arg-type]
    if not valid:
        with pytest.raises(AutoBundleError) as caught:
            snapshot_authorization(record)
        assert (caught.value.status_code, caught.value.code) == (409, "evidence_not_current")
        return
    authorization = snapshot_authorization(record)
    assert authorization.rights_policy_id == "rights-snap"
    assert authorization.rights_payload_sha256 == knowledge_payload_sha256(
        RightsPolicyPayload(rights_policy=record.rights_policy)
    )
    assert authorization.transfer_policy_id == "transfer-snap"
    assert authorization.transfer_payload_sha256 == knowledge_payload_sha256(
        _transfer_payload("snap", frozenset({"geometry"}))
    )
    resolution = _resolve([_scored(record, raw=0.9)], {"snap": _evidence(record)})
    entry = resolution.entries[0]
    assert entry.rights.payload_sha256 == authorization.rights_payload_sha256
    assert entry.transfer.payload_sha256 == authorization.transfer_payload_sha256


@pytest.mark.parametrize("missing", ["rights", "transfer"])
def test_snapshot_without_joined_policies_fails_closed_t1(missing: str) -> None:
    record = _record("partial")
    document = json.loads(record.evidence_document)
    del document[missing]
    partial = record.model_copy(update={"evidence_document": json.dumps(document)})
    with pytest.raises(AutoBundleError) as caught:
        snapshot_authorization(partial)
    assert caught.value.code == "evidence_not_current"
    with pytest.raises(AutoBundleError):
        _resolve([_scored(partial, raw=0.9)], {"partial": _evidence(partial)})


def test_keyword_bound_applies_after_casefold_and_never_exceeds_the_contract_t4() -> None:
    def code(query: str, *, configured: int, facet: str | None = None) -> str | None:
        facets = [] if facet is None else [{"name": "rank", "value": facet}]
        request = AutoBundleRequest.model_validate(
            _request(keywords=[_keyword_payload("req-1", query, facets)])
        )
        try:
            normalize_auto_bundle_request(request, max_keywords=8, max_query_characters=configured)
        except AutoBundleError as error:
            return error.code
        return None

    # "ß" casefolds to "ss": 2100 input characters become 4200, over the 4096 contract
    # cap even when a caller passes a larger configured bound.
    assert code("ß" * 2100, configured=8192) == "keyword_too_long"
    assert code("ß" * 2048, configured=8192) is None
    assert code("ß" * 1500, configured=2048) == "keyword_too_long"
    assert code("x", configured=8, facet="ß" * 600) == "facet_value_too_long"
    assert code("x", configured=8, facet="ß" * 512) is None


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
    too_large: dict[str, str] = {}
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
        if draw(st.integers(min_value=0, max_value=5)) == 0:
            too_large[record_id] = draw(
                st.sampled_from(("blob_exceeds_byte_bound", "blob_exceeds_pixel_bound"))
            )
        facet_ok = stated_rank is None or (
            rank is not None and rank.state is FacetState.KNOWN and rank.value == stated_rank
        )
        # The oracle covers the blob-free gates; blob size is applied by the test.
        # CONTEXT_REFERENCE is drawn only with MUST_MATCH, a role-strength conflict.
        oracle[record_id] = (
            role is not ReferenceRole.CONTEXT_REFERENCE
            and index_right is GRANTED
            and facet_ok
            and content_type in media
            and (expiry is None or expiry > NOW + timedelta(seconds=3600))
            and (destination == "local" or cloud is GRANTED)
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


def _case_blob(too_large: Mapping[str, str], fetched: list[str] | None = None) -> object:
    return _blob_with(too_large, [] if fetched is None else fetched)


@given(_selection_cases())
def test_selection_invariants_property(case: dict[str, object]) -> None:
    scored = case["scored"]
    evidence = case["evidence"]
    policy = case["policy"]
    oracle = case["oracle"]
    keyword = case["keyword"]
    too_large = case["too_large"]
    assert isinstance(scored, list) and isinstance(policy, AutoSelectionPolicy)
    assert isinstance(evidence, dict) and isinstance(oracle, dict)
    assert isinstance(keyword, NormalizedKeyword) and isinstance(too_large, dict)
    fetched: list[str] = []
    resolution = _resolve(
        scored, evidence, keyword=keyword, policy=policy, blob=_case_blob(too_large, fetched)
    )
    shuffled = _resolve(
        case["shuffled"],  # type: ignore[arg-type]
        evidence,
        keyword=keyword,
        policy=policy,
        blob=_case_blob(too_large),
    )
    # Ordering: permuting the input never changes the result.
    assert shuffled == resolution
    ranked = [item.record.record_id for item in rank_scored_records(scored)]
    by_id = {item.record.record_id: item for item in scored}
    pool = [rid for rid in ranked if by_id[rid].raw_cosine >= policy.min_dense_cosine]
    window = pool[: policy.candidate_window]
    # Oracle (MULTIPLICITY_POLICY v2): the top is the first gate-accepted candidate
    # within the size bounds; the next k-1 gate-accepted candidates are extras. Extras
    # of another identity clamp every extra unfetched; otherwise oversize extras drop.
    top: str | None = None
    extras: list[str] = []
    expected_fetches: list[str] = []
    evaluated = 0
    for rid in window:
        if top is not None and len(extras) >= policy.per_keyword_max_references - 1:
            break
        evaluated += 1
        if not oracle[rid]:
            continue
        if top is None:
            expected_fetches.append(rid)
            if rid not in too_large:
                top = rid
            continue
        extras.append(rid)
    expected: list[str] = [] if top is None else [top]
    expected_clamped: list[str] = []
    if top is not None:
        top_key = resolution_key(evidence[top])
        if any(resolution_key(evidence[rid]) != top_key for rid in extras):
            expected_clamped = extras
        else:
            expected_fetches.extend(extras)
            expected.extend(rid for rid in extras if rid not in too_large)
    kept = [entry.record_id for entry in resolution.entries]
    event(f"kept={len(kept)}")
    event(f"clamped={resolution.multiplicity_clamped}")
    event(f"size-drop={any(d.reason == 'dropped_blob_too_large' for d in resolution.drops)}")
    assert kept == expected
    assert list(resolution.clamped_record_ids) == expected_clamped
    # A clamped candidate is never fetched, so its blob can never fail the request.
    assert fetched == expected_fetches
    assert not set(fetched) & set(resolution.clamped_record_ids)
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


# User-declared rights classes (R3-KB-IMPORT; decisions 346(2), 356).

CLASS_LICENCE = "rights-class:rnd_noncommercial"


def _classed(name: str, *, cloud: RightsDecision = DENIED) -> RetrievalRecord:
    policy = RightsPolicy.model_validate(
        {
            **_rights(name, cloud=cloud, retention=True).model_dump(mode="python"),
            "license_id": CLASS_LICENCE,
        }
    )
    return _record(name, rights=policy)


def _class_policy(destination: str, *uses: str) -> AutoSelectionPolicy:
    return _selection(
        destination=destination, rights_class_uses={"rnd_noncommercial": frozenset(uses)}
    )


@pytest.mark.parametrize(
    ("destination", "uses", "kept"),
    [
        ("local", (), False),
        ("local", ("text_index", "cloud_vlm"), False),
        ("local", ("local_vlm",), True),
        ("cloud", ("local_vlm",), False),
        ("cloud", ("cloud_vlm",), True),
    ],
)
def test_rights_class_must_permit_the_destination_verifier(
    destination: str, uses: tuple[str, ...], kept: bool
) -> None:
    record = _classed("classed", cloud=GRANTED)
    resolution = _resolve(
        [_scored(record, raw=0.9)],
        {"classed": _evidence(record)},
        policy=_class_policy(destination, *uses),
    )
    assert bool(resolution.entries) is kept
    if not kept:
        vlm = "cloud_vlm" if destination == "cloud" else "local_vlm"
        assert [drop.reason for drop in resolution.drops] == ["dropped_rights_class"]
        assert f"rights_class_use_not_granted:{vlm}" in resolution.drops[0].reason_codes


def test_a_class_absent_from_the_map_permits_nothing_and_unclassed_records_are_unaffected() -> None:
    classed, plain = _classed("classed"), _record("plain")
    resolution = _resolve(
        [_scored(classed, raw=0.9), _scored(plain, raw=0.8)],
        {r.record_id: _evidence(r) for r in (classed, plain)},
        policy=_selection(rights_class_uses={"other_class": frozenset({"local_vlm"})}),
    )
    assert [entry.record_id for entry in resolution.entries] == ["plain"]
    assert [drop.record_id for drop in resolution.drops] == ["classed"]


@pytest.mark.parametrize(
    ("destination", "uses", "editor"),
    [
        ("local", ("local_vlm",), False),
        ("local", ("local_vlm", "editor_reference"), True),
        # Permitting the cloud verifier never grants a cloud editor such as Gemini.
        ("cloud", ("cloud_vlm", "editor_reference"), False),
        ("cloud", ("cloud_vlm", "cloud_editor_reference"), False),
        ("cloud", ("cloud_vlm", "editor_reference", "cloud_editor_reference"), True),
    ],
)
def test_rights_class_decides_whether_an_entry_reaches_the_editor(
    destination: str, uses: tuple[str, ...], editor: bool
) -> None:
    record = _classed("classed", cloud=GRANTED)
    policy = _class_policy(destination, *uses)
    resolution = _resolve([_scored(record, raw=0.9)], {"classed": _evidence(record)}, policy=policy)
    assert len(resolution.entries) == 1
    requested = resolution.entries[0].candidate.required_rights_actions
    assert (RightsAction.USE_AS_EDITOR_INPUT in requested) is editor
    editor_entries, verifier_entries = derive_auto_projections([resolution])
    assert len(editor_entries) == int(editor)
    assert len(verifier_entries) == 1
    bundle = _bundle([resolution], policy, destination=destination)
    assert bundle.threshold_set.class_uses() == policy.rights_class_uses


def test_bundle_revalidation_refuses_entries_their_rights_class_does_not_permit() -> None:
    policy = _class_policy("local", "local_vlm")
    record = _classed("classed")
    resolution = _resolve([_scored(record, raw=0.9)], {"classed": _evidence(record)}, policy=policy)
    body = _sealed_body(_bundle([resolution], policy))
    threshold = dict(body["threshold_set"])  # type: ignore[call-overload]
    threshold["rights_class_uses"] = {}
    body["threshold_set"] = threshold
    body["threshold_set_digest"] = threshold_set_digest(AutoThresholdSet.model_validate(threshold))
    with pytest.raises(ValidationError, match="does not permit its verifier"):
        _rehashed(body)
    body = _sealed_body(_bundle([resolution], policy))
    entry = body["keywords"][0]["entries"][0]  # type: ignore[index]
    candidate = entry["candidate"]
    candidate["required_rights_actions"] = frozenset(
        {*candidate["required_rights_actions"], RightsAction.USE_AS_EDITOR_INPUT}
    )
    with pytest.raises(ValidationError, match="does not permit its editor"):
        _rehashed(body)


@pytest.mark.parametrize(
    "update",
    [
        {
            "lexical_form": "exact_folded_unicode_v2",
            "lexical_column_weights": {"exact": 1.0, "folded": 1.0},
        },
        {"lexical_column_weights": {"exact": 2.0}},
        {"rights_class_uses": {"rnd_noncommercial": ("local_vlm",)}},
    ],
)
def test_threshold_digest_binds_lexical_form_weights_and_class_uses(
    update: dict[str, object],
) -> None:
    base = _threshold_set(_selection())
    changed = AutoThresholdSet.model_validate({**base.model_dump(mode="python"), **update})
    assert threshold_set_digest(changed) != threshold_set_digest(base)


@pytest.mark.parametrize(
    "update",
    [
        {"lexical_form": "exact_folded_unicode_v2"},
        {"lexical_column_weights": {"exact": 0.0}},
        {"lexical_column_weights": {"exact": float("nan")}},
        {"lexical_column_weights": {"exact": 1.0, "folded": 1.0}},
        {"rights_class_uses": None},
        {"rights_class_uses": {"rnd_noncommercial": ["local_vlm", "local_vlm"]}},
        {"rights_class_uses": {"rnd_noncommercial": ["gemini"]}},
        {"rights_class_uses": {"Bad-Name": []}},
    ],
)
def test_threshold_set_refuses_invalid_lexical_or_class_values(update: dict[str, object]) -> None:
    base = _threshold_set(_selection()).model_dump(mode="python")
    with pytest.raises(ValidationError):
        AutoThresholdSet.model_validate({**base, **update})


def test_threshold_class_uses_have_one_canonical_form() -> None:
    base = _threshold_set(_selection()).model_dump(mode="python")
    first = AutoThresholdSet.model_validate(
        {**base, "rights_class_uses": {"b_set": ["local_vlm", "text_index"], "a_set": []}}
    )
    second = AutoThresholdSet.model_validate(
        {
            **base,
            "rights_class_uses": {"a_set": (), "b_set": frozenset({"text_index", "local_vlm"})},
        }
    )
    assert first.rights_class_uses == {"a_set": (), "b_set": ("local_vlm", "text_index")}
    assert threshold_set_digest(first) == threshold_set_digest(second)
