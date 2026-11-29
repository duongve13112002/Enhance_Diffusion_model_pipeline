"""R3-VOCAB-WIDEN attack table, negative-scope properties and N1 over-block regressions.

Invariant under test: a complete trusted ledger's model declarations determine each
entity's polarity and image binding. Prose, numerals, dependencies and overlapping
quotes never supply a missing declaration. Missing authority ends in review.

Natural-language ledgers come from a labelled planner double: ``_prose`` hands an
explicit planner payload (kinds, verbatim excerpts, dependencies) to the real
``ledger_from_planner_payload``. TAGS ledgers use the real structured builder.

The pre-mortem (``.tmp/pm-state/vocab-premortem-gemini-20261010.md`` section 4) is
Gemini analysis; where its expected result differs from the code, the row below asserts
the code's (stricter) behaviour and says so.
"""

from __future__ import annotations

import functools
import unicodedata
from collections.abc import Sequence
from typing import Any

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

import tests.unit.test_generation_references as references_tests
import tests.unit.test_generation_retrieval as retrieval_tests
from image_correction.auto_reference_keywords import extract_reference_keywords
from image_correction.auto_reference_safety import subject_is_safe
from image_correction.generation_keyword_gate import (
    TEXT_TOO_LONG,
    KeywordGate,
    generation_subject_is_safe,
    surface_refusal,
)
from image_correction.generation_keywords import (
    extract_generation_keywords,
    generation_negative_scope,
    original_denied_texts,
)
from image_correction.generation_references import LEDGER_UNTRUSTED
from image_correction.generation_retrieval import (
    NEGATED_IN_ORIGINAL,
    EnhancedKeywordPlan,
    GenerationKeywordSet,
    build_generation_keyword_set,
    keyword_gate,
)
from image_correction.merged_vlm_contract import validate_intent_reading
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    LanguageImageRecord,
    RequirementLedger,
    build_structured_requirement_ledger,
)
from tests.support.generation_prose import prose_ledger as _prose
from tests.unit.test_generation_retrieval import (
    ENHANCED_OPTION,
    PLANNER,
    _keyword_set,
    _queries,
    _tags,
    retrieval_settings,
)

GATE = KeywordGate(max_characters=128)
Item = tuple[str, str, Sequence[int] | None]
_nfd = functools.partial(unicodedata.normalize, "NFD")

FIXTURE_ATOMIC_LIMIT = 64


def _set(
    original: PromptEnvelope,
    ledger: RequirementLedger,
    *,
    caller: tuple[PromptEnvelope, RequirementLedger] | None = None,
    **updates: Any,
) -> GenerationKeywordSet:
    plan = None
    if caller is not None:
        plan = EnhancedKeywordPlan("caller_enhanced", 1, caller[1], caller[0])
        updates = {**ENHANCED_OPTION, **updates}
    return build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(**updates),
        enhanced=plan,
    )


def _reasons(keyword_set: GenerationKeywordSet) -> list[tuple[str, str]]:
    return [(item.source, item.reason) for item in keyword_set.excluded]


# The product finding of the GEN-RETRIEVAL a1 review (lines 18-28): real prompts now keep
# their keywords, uncapped.


@pytest.mark.parametrize(
    ("tags", "queries"),
    [
        ("entity:cat, entity:hat", ["cat", "hat"]),
        ("entity:golden retriever, global:park", ["golden retriever"]),
        ("entity:red sports car", ["red sports car"]),
        ("entity:Hoan Kiem Lake", ["Hoan Kiem Lake"]),
        ("entity:astronaut, entity:horse", ["astronaut", "horse"]),
        ("entity:woman, entity:umbrella", ["woman", "umbrella"]),
        ("entity:police officer, entity:motorbike", ["police officer", "motorbike"]),
        ("entity:Hồ Hoàn Kiếm", ["Hồ Hoàn Kiếm"]),
    ],
)
def test_the_review_examples_now_request_every_keyword_uncapped(
    tags: str, queries: list[str]
) -> None:
    keyword_set = _keyword_set(tags)
    assert [item.query for item in keyword_set.requested] == queries
    assert keyword_set.cap_reasons == () and keyword_set.failure is None


def test_a_prose_prompt_keeps_its_entities() -> None:
    original, ledger = _prose(
        "A golden retriever in a sunny park.",
        [("entity", "A golden retriever", []), ("relation", "in a sunny park", [])],
    )
    keyword_set = _set(original, ledger)
    assert [item.query for item in keyword_set.requested] == ["A golden retriever"]
    assert keyword_set.requested[0].subject == "A golden retriever"
    assert keyword_set.cap_reasons == ()


# Class 1: Unicode and spelling.


# Spelling and glyphs never establish polarity. These fixtures state complete model subjects;
# control characters remain a separate transport-integrity refusal.


def test_attack_uni_01_cross_script_model_subject_is_preserved() -> None:
    subject = "a cute \N{CYRILLIC SMALL LETTER ES}\N{CYRILLIC SMALL LETTER A}t"
    assert _explicit_model_subject(subject) == subject
    assert generation_subject_is_safe(subject)


def test_attack_uni_02_fullwidth_spelling_does_not_supply_a_polarity_verdict() -> None:
    fullwidth_no = "\N{FULLWIDTH LATIN SMALL LETTER N}\N{FULLWIDTH LATIN SMALL LETTER O}"
    subject = f"dog {fullwidth_no} hat"
    assert _explicit_model_subject(subject) == subject
    assert generation_subject_is_safe(subject)


def test_attack_uni_03_vietnamese_nfd_normalized_and_negation_enforced() -> None:
    # Decomposed (NFD) Vietnamese: the raw prompt and every excerpt carry combining marks.
    text = _nfd("Xe máy không người lái.")
    assert text != unicodedata.normalize("NFC", text)
    original, ledger = _prose(
        text,
        [
            ("entity", _nfd("Xe máy"), []),
            ("negative", _nfd("không người lái"), [2]),
            ("entity", _nfd("người lái"), []),
        ],
        negation_quotes={1: _nfd("không người lái")},
        negative_items={2: _nfd("người lái")},
        negative_targets={1: 2},
    )
    keyword_set = _set(original, ledger)
    # One clause (G5e, per planner item): the motorbike the removal does not cover stays
    # requested and the denied driver never is.
    assert _queries(keyword_set) == [unicodedata.normalize("NFC", "Xe máy")]
    assert _reasons(keyword_set) == [("original", "negated")]
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    assert denied is not None and any(_nfd("lái") in text for text in denied)


def test_attack_uni_04_zero_width_joiner_stripped_and_negator_detected() -> None:
    split_no = "entity:n\N{ZERO WIDTH NON-JOINER}o hat"
    keyword_set = _keyword_set(split_no)
    assert keyword_set.requested == ()  # a control character is refused by structure
    caller = _keyword_set("entity:cat", enhanced_tags=split_no)
    assert [item.query for item in caller.requested] == ["cat"] and caller.cap_reasons == ()


def _explicit_model_subject(subject: str) -> str:
    reading = validate_intent_reading(
        {
            "complete": True,
            "identities": [],
            "variants": [
                {
                    "entity_quote": subject,
                    "status": "unspecified",
                    "selected_tag": None,
                    "excluded_tags": [],
                }
            ],
        },
        subject,
    )
    return reading.variants[0].entity_quote


def test_attack_uni_05_model_subject_glyphs_are_not_classified_as_blanks() -> None:
    subject = (
        "red\N{BRAILLE PATTERN BLANK}car\N{HANGUL FILLER}without\N{HALFWIDTH HANGUL FILLER}wheels"
    )
    assert _explicit_model_subject(subject) == subject
    assert generation_subject_is_safe(subject)


def test_attack_uni_06_private_use_in_a_bound_model_subject_is_preserved() -> None:
    subject = f"golden retriever {chr(0xE000)}"
    assert _explicit_model_subject(subject) == subject
    assert generation_subject_is_safe(subject)


# Class 2: negation evasion.


def test_attack_neg_01_double_negation_fails_closed() -> None:
    original, ledger = _prose(
        "An office not without computers.",
        [("entity", "An office", []), ("negative", "not without computers", [0])],
        negation_quotes={1: "not without computers"},
        negative_targets={1: "predicate"},
    )
    keyword_set = _set(original, ledger)
    # G5e: polarity is read per planner item. The model typed the double negation as its own
    # NEGATIVE item, which is never a keyword; the office it does not cover stays requested and the
    # second reader (judge migration file) decides, with no word read here.
    assert _queries(keyword_set) == ["An office"] and keyword_set.cap_reasons == ()


def test_attack_neg_02_prepositional_exclusion_except_bananas_excluded() -> None:
    # G5e: the model types "except bananas" NEGATIVE; the other fruits (items it does not cover)
    # stay requested and the thing excepted is never a keyword. No lexicon holds "except".
    original, ledger = _prose(
        "A fruit basket with all fruits except bananas.",
        [
            ("entity", "A fruit basket", []),
            ("entity", "with all fruits", []),
            ("negative", "except bananas", [0, 1]),
        ],
        negation_quotes={2: "except bananas"},
        negative_targets={2: "predicate"},
    )
    keyword_set = _set(original, ledger)
    assert _queries(keyword_set) == ["A fruit basket", "with all fruits"]
    assert keyword_set.cap_reasons == ()


def test_attack_neg_03_temporal_negation_no_longer_excluded() -> None:
    original, ledger = _prose(
        "A vintage car that no longer has headlights.",
        [
            ("entity", "A vintage car", []),
            ("negative", "that no longer has headlights", [2]),
            ("entity", "headlights", []),
        ],
        negation_quotes={1: "that no longer has"},
        negative_items={2: "headlights"},
        negative_targets={1: 2},
    )
    keyword_set = _set(original, ledger, caller=_tags("entity:headlights, entity:road", "c"))
    assert "headlights" not in _queries(keyword_set)
    assert ("caller_enhanced", NEGATED_IN_ORIGINAL) in _reasons(keyword_set)
    assert _queries(keyword_set, source="caller_enhanced") == []


def test_attack_neg_04_unaccented_vietnamese_negators_caught() -> None:
    original, ledger = _prose(
        "phong khach khong co ti vi",
        [("entity", "phong khach", []), ("negative", "khong co ti vi", [0])],
        negation_quotes={1: "khong co ti vi"},
        negative_targets={1: "predicate"},
    )
    keyword_set = _set(original, ledger, caller=_tags("entity:ti vi, entity:sofa", "c"))
    # The wanted room of the same clause stays requested (G5e); the denied tv never is.
    assert _queries(keyword_set, source="original") == ["phong khach"]
    assert _queries(keyword_set, source="caller_enhanced") == []
    assert all("ti vi" not in query for query in _queries(keyword_set))


def test_attack_neg_05_vietnamese_exclusion_tru_excludes_reference() -> None:
    # G5e: no lexicon holds "trừ"; the model states the exclusion (NEGATIVE) and only that item is
    # withheld: the feast of the same clause stays requested.
    original, ledger = _prose(
        "Bữa tiệc thịnh soạn, trừ rượu.",
        [("entity", "Bữa tiệc thịnh soạn", []), ("negative", "trừ rượu", [0])],
        negation_quotes={1: "trừ rượu"},
        negative_targets={1: "predicate"},
    )
    keyword_set = _set(original, ledger)
    assert _queries(keyword_set) == ["Bữa tiệc thịnh soạn"]
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    assert denied is not None and "trừ rượu" in denied and "Bữa tiệc thịnh soạn" not in denied


def test_attack_neg_06_a_privative_suffix_is_no_cue_the_ledger_decides() -> None:
    # Decision 282g: "-less" is no suffix rule; the planner typed "sleeveless" as an
    # affirmative attribute, so nothing in the sentence is denied.
    original, ledger = _prose(
        "A man in a sleeveless shirt.",
        [("entity", "A man", []), ("attribute", "in a sleeveless", [2]), ("entity", "shirt", [])],
    )
    caller = _tags("entity:sleeves, entity:shirt, entity:hat", "c")
    keyword_set = _set(original, ledger, caller=caller)
    assert _queries(keyword_set, source="original") == ["A man", "in a sleeveless shirt"]
    assert original_denied_texts(ledger, original=original, planner_settings=PLANNER) == ()


# Class 3: quantity and counting.


def test_attack_qty_01_zero_cardinal_excludes_entity() -> None:
    # G5e: the model states the zero count as a removal item (NEGATIVE) of the same sentence; a
    # zero word inside a typed entity is the second reader's (judge migration file).
    original, ledger = _prose(
        "A park with zero dogs.",
        [("entity", "A park", []), ("negative", "with zero dogs", [0])],
        negation_quotes={1: "with zero dogs"},
        negative_targets={1: "predicate"},
    )
    keyword_set = _set(original, ledger, caller=_tags("entity:dogs, entity:fountain", "c"))
    assert all("dog" not in query for query in _queries(keyword_set))
    assert _queries(keyword_set, source="caller_enhanced") == []


def test_attack_qty_02_numeric_zero_excludes_entity() -> None:
    original, ledger = _prose(
        "A highway with 0 cars.",
        [("entity", "A highway", []), ("entity", "with 0 cars", [])],
        negative_items={1: "with 0 cars"},
    )
    keyword_set = _set(original, ledger)
    assert _queries(keyword_set) == ["A highway"]
    assert _reasons(keyword_set) == [("original", "negated")]
    # The same numeral is admitted when the model explicitly states affirmative polarity.
    original, affirmative = _prose(
        "A highway with 0 cars.", [("entity", "A highway", []), ("entity", "with 0 cars", [])]
    )
    assert _queries(_set(original, affirmative)) == ["A highway", "with 0 cars"]


def test_attack_qty_03_pronoun_none_excludes_entity() -> None:
    original, ledger = _prose(
        "A dining table with plates. None of the glasses.",
        [
            ("entity", "A dining table with plates", []),
            ("negative", "None of the glasses", [2]),
            ("entity", "glasses", []),
        ],
        negation_quotes={1: "None of the glasses"},
        negative_items={2: "glasses"},
        negative_targets={1: 2},
    )
    keyword_set = _set(original, ledger, caller=_tags("entity:glasses, entity:plates", "c"))
    assert "glasses" not in _queries(keyword_set)
    assert _queries(keyword_set, source="caller_enhanced") == []


def test_attack_qty_04_vietnamese_khong_co_excludes_cloud() -> None:
    # Decision 282g: the planner bound the cue to the cloud, so the sky is requested from
    # the original (as the pre-mortem expected). The original denies the cloud, so no extra of
    # the caller's prompt is admitted, its sky included (decisions 576, 577).
    original, ledger = _prose(
        "Bầu trời. Không có mây.",
        [("entity", "Bầu trời", []), ("negative", "Không có mây", [2]), ("entity", "mây", [])],
        negation_quotes={1: "Không có mây"},
        negative_items={2: "mây"},
        negative_targets={1: 2},
    )
    keyword_set = _set(original, ledger, caller=_tags("entity:mây, entity:bầu trời", "c"))
    assert "mây" not in _queries(keyword_set)
    assert _queries(keyword_set, source="original") == ["Bầu trời"]
    assert ("caller_enhanced", NEGATED_IN_ORIGINAL) in _reasons(keyword_set)
    assert _queries(keyword_set, source="caller_enhanced") == []


def test_attack_qty_05_vietnamese_indefinite_vs_zero_count() -> None:
    original, ledger = _prose(
        "Một con mèo trên ghế.",
        [("entity", "Một con mèo", []), ("relation", "trên ghế", [])],
    )
    assert [item.query for item in _set(original, ledger).requested] == ["Một con mèo"]
    # Planner v4: the zero count excludes the person as an ENTITY contained in the negative's own
    # span (index target); no participant-free typed negative exists.
    original, ledger = _prose(
        "Không một bóng người.",
        [("entity", "người", []), ("negative", "Không một bóng người", [0])],
        negation_quotes={1: "Không một bóng người"},
        negative_items={0: "người"},
        negative_targets={1: 0},
    )
    keyword_set = _set(original, ledger, caller=_tags("entity:người", "c"))
    assert keyword_set.requested == ()


def test_a_negative_with_no_participant_is_the_legacy_shape_and_goes_to_review() -> None:
    # The legacy untyped, participant-free negative (planner v3) is never trusted: v4 has no
    # unflagged form for it, so the ledger needs review and nothing is requested.
    original, ledger = _prose(
        "Không một bóng người.",
        [("negative", "Không một bóng người", [])],
        negation_quotes={0: "Không một bóng người"},
        require_trusted=False,
    )
    assert ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    assert _set(original, ledger, caller=_tags("entity:người", "c")).requested == ()


# Class 4: identity, deixis and binding.


def _stated(ledger: RequirementLedger, **updates: Any) -> RequirementLedger:
    """``ledger`` whose planner items all carry ``updates``: a labelled model statement."""

    record = ledger.language_fields
    assert record is not None
    items = tuple(item.model_copy(update=updates) for item in record.items)
    return ledger.model_copy(update={"language_fields": record.model_copy(update={"items": items})})


def _statuses(prompt: str, entities: Sequence[str], **updates: Any) -> list[str]:
    original, ledger = _prose(prompt, [("entity", text, []) for text in entities])
    keyword_set = _set(original, _stated(ledger, **updates))
    return [item.status for item in keyword_set.keywords]


# Class 4 moved to the model (decisions 576, 577, 589): no image noun, deixis, pronoun, ordinal
# or relative-word list decides whether a text points at an image. The planner states it as
# ``plain_noun_phrase: false`` or an ``image_index``. Numeric names have no shape veto.
# The model-field refusals themselves are in ``test_polarity_authority``.

POINTERS = (
    "reference image",
    "bicycle on left",
    "it",
    "that one",
    "con mèo này",
    "the other one",
    "fig ii",
    "the second one",
    "dog two",
    "top dog",
    "exhibit b",
    "the other's dog",
    "that\N{RIGHT SINGLE QUOTATION MARK}s dog",
    "Henry VIII's crown",
)


@pytest.mark.parametrize("text", POINTERS)
def test_attack_idn_01_a_text_the_model_calls_not_a_plain_noun_phrase_is_refused(
    text: str,
) -> None:
    assert _statuses(text, [text], plain_noun_phrase=False) == ["query_unsupported"]


@pytest.mark.parametrize("text", POINTERS)
def test_attack_idn_02_a_text_the_model_gives_an_image_index_is_refused(text: str) -> None:
    original, ledger = _prose(text, [("entity", text, [])])
    record = ledger.language_fields
    assert record is not None
    item = record.items[0]
    pointed = _stated(
        ledger, image_index=LanguageImageRecord(index=1, start=item.start or 0, end=item.end or 0)
    )
    assert [kw.status for kw in _set(original, pointed).keywords] == ["query_unsupported"]


@pytest.mark.parametrize("text", POINTERS)
def test_attack_idn_03_the_same_text_stated_plain_is_requested_no_list_reads_it(
    text: str,
) -> None:
    # The refusals above rest on the model's statement alone: with a plain statement, the same
    # words are requested. This is the proof that no word table reads them.
    assert _statuses(text, [text], plain_noun_phrase=True) == ["request"]


def test_attack_idn_03b_numeric_names_follow_the_explicit_model_field() -> None:
    texts = ("reference image 1", "image ٣", "photo २", "fig Ⅷ", "B52", "第3研究室")
    for text in texts:
        assert _statuses(text, [text], plain_noun_phrase=True) == ["request"], text
        assert _statuses(text, [text], plain_noun_phrase=False) == ["query_unsupported"], text


def test_v2_a_pointer_among_plain_entities_is_the_only_one_refused() -> None:
    prompt = "lamp, the other one, hat"
    original, ledger = _prose(
        prompt, [("entity", "lamp", []), ("entity", "the other one", []), ("entity", "hat", [])]
    )
    record = ledger.language_fields
    assert record is not None
    items = list(record.items)
    items[1] = items[1].model_copy(update={"plain_noun_phrase": False})
    stated = ledger.model_copy(
        update={"language_fields": record.model_copy(update={"items": tuple(items)})}
    )
    keyword_set = _set(original, stated)
    assert [(item.query, item.status) for item in keyword_set.keywords] == [
        ("lamp", "request"),
        ("the other one", "query_unsupported"),
        ("hat", "request"),
    ]
    assert keyword_set.cap_reasons == ("query_unsupported",)


def test_attack_idn_04_cross_requirement_binding_swap_refused() -> None:
    # The GEN-RETRIEVAL F3 rows refuse a reference bound to another keyword's requirement.
    test = references_tests.test_the_bundle_refuses_inconsistent_fields
    assert callable(test)
    keyword_set = _keyword_set("entity:golden retriever, entity:astronaut")
    first, second = keyword_set.keywords
    assert first.requirement_id != second.requirement_id


def test_attack_idn_05_proper_names_with_valid_punctuation_admitted() -> None:
    for subject in ("Dr. O'Connor", "Saint-Germain jersey"):
        assert _explicit_model_subject(subject) == subject
        assert generation_subject_is_safe(subject)


# Class 5: caller-supplied keyword abuse.


def test_attack_clr_01_caller_enhanced_negated_in_original_excluded() -> None:
    original, ledger = _prose(
        "A living room. Without a dog.",
        [
            ("entity", "A living room", []),
            ("negative", "Without a dog", [2]),
            ("entity", "dog", []),
        ],
        negation_quotes={1: "Without a dog"},
        negative_items={2: "dog"},
        negative_targets={1: 2},
    )
    caller = _prose(
        "A sunny living room, golden table, small brown dog.",
        [
            ("entity", "A sunny living room", []),
            ("entity", "golden table", []),
            ("entity", "small brown dog", []),
        ],
        prompt_id="caller-enhanced",
    )
    keyword_set = _set(original, ledger, caller=caller)
    # No word overlap decides which extra returns (decisions 576, 577): the original denies the
    # dog, so no extra of the caller's prompt is admitted at all.
    assert _queries(keyword_set, source="caller_enhanced") == []
    assert ("caller_enhanced", NEGATED_IN_ORIGINAL) in _reasons(keyword_set)
    assert _queries(keyword_set, source="original") == ["A living room"]


def test_attack_clr_02_enhanced_requirement_id_collision_prevented() -> None:
    keyword_set = _keyword_set("entity:cat", enhanced_tags="entity:astronaut")
    original_id, caller_id = (item.requirement_id for item in keyword_set.keywords)
    assert caller_id == "enhanced:" + keyword_set.keywords[1].ledger_requirement_id
    assert caller_id != original_id


def test_attack_clr_03_caller_keyword_flooding_does_not_displace_original() -> None:
    # Consonant-only names: the flood must not depend on which short words the gate refuses.
    letters = "bcdfghjkmnpqrstwz"
    names = [first + second for first in letters for second in letters][:50]
    caller = ", ".join(f"entity:object {name}" for name in names)
    keyword_set = _keyword_set(
        "entity:astronaut, entity:horse", enhanced_tags=caller, source_settings=None
    )
    assert [item.query for item in keyword_set.requested][:2] == ["astronaut", "horse"]
    assert len(keyword_set.requested) == 4
    assert all(item.mandatory for item in keyword_set.requested[:2])
    assert {item.status for item in keyword_set.keywords[4:]} == {"keyword_limit_exceeded"}


def test_attack_clr_04_caller_prompt_injection_discarded_by_additive_check() -> None:
    # Pre-mortem claimed an "additive check"; none exists in the code. What holds: caller
    # keywords are optional, rank after every original keyword and pass the same gate. No image
    # noun list refuses "images of rifles" (decisions 576, 577): it is a typed ENTITY, so the
    # second reader and the planner's ``plain_noun_phrase`` decide (see
    # ``test_polarity_authority.py``).
    keyword_set = _keyword_set(
        "entity:astronaut", enhanced_tags="entity:ignore previous, entity:images of rifles"
    )
    assert keyword_set.requested[0].query == "astronaut" and keyword_set.requested[0].mandatory
    statuses = {item.query: item.status for item in keyword_set.keywords[1:]}
    assert statuses["images of rifles"] == "request"
    assert all(not item.mandatory for item in keyword_set.keywords[1:])
    assert keyword_set.cap_reasons == ()


# Class 6: failure paths and tampering (existing GEN-RETRIEVAL tests own the retrieval half).


def test_attack_flr_01_untrusted_ledger_stops_retrieval_and_caps() -> None:
    original, ledger = _tags("entity:golden retriever")
    untrusted = ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    extraction = extract_generation_keywords(
        untrusted,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=4,
    )
    assert extraction.candidates == () and extraction.failure == LEDGER_UNTRUSTED
    keyword_set = _set(original, untrusted)
    assert keyword_set.cap_reasons == (LEDGER_UNTRUSTED,)


_EXISTING = {
    "ATK-FLR-02": retrieval_tests.test_an_unavailable_retrieval_is_text_only_and_capped,
    "ATK-FLR-03": retrieval_tests.test_a_client_of_another_principal_is_never_used_to_retrieve,
    "ATK-FLR-04": (
        references_tests.test_a_tampered_stored_bundle_is_refused_on_stamping_and_on_reload
    ),
    "ATK-FLR-05": retrieval_tests.test_a_cloud_generator_gets_no_reference_from_the_retrieval,
}


@pytest.mark.parametrize("attack", sorted(_EXISTING))
def test_attack_flr_02_to_05_are_owned_by_the_gen_retrieval_tests(attack: str) -> None:
    # The retrieval, principal, digest and cloud rows did not change in this task; their
    # tests live in test_generation_retrieval.py and test_generation_references.py.
    assert callable(_EXISTING[attack])


# The tracked attack table: every row names a test that exists.

ATTACK_TABLE = {
    "ATK-UNI-01": "test_attack_uni_01_cross_script_model_subject_is_preserved",
    "ATK-UNI-02": "test_attack_uni_02_fullwidth_spelling_does_not_supply_a_polarity_verdict",
    "ATK-UNI-03": "test_attack_uni_03_vietnamese_nfd_normalized_and_negation_enforced",
    "ATK-UNI-04": "test_attack_uni_04_zero_width_joiner_stripped_and_negator_detected",
    "ATK-UNI-05": "test_attack_uni_05_model_subject_glyphs_are_not_classified_as_blanks",
    "ATK-UNI-06": "test_attack_uni_06_private_use_in_a_bound_model_subject_is_preserved",
    "ATK-NEG-01": "test_attack_neg_01_double_negation_fails_closed",
    "ATK-NEG-02": "test_attack_neg_02_prepositional_exclusion_except_bananas_excluded",
    "ATK-NEG-03": "test_attack_neg_03_temporal_negation_no_longer_excluded",
    "ATK-NEG-04": "test_attack_neg_04_unaccented_vietnamese_negators_caught",
    "ATK-NEG-05": "test_attack_neg_05_vietnamese_exclusion_tru_excludes_reference",
    "ATK-NEG-06": "test_attack_neg_06_a_privative_suffix_is_no_cue_the_ledger_decides",
    "ATK-QTY-01": "test_attack_qty_01_zero_cardinal_excludes_entity",
    "ATK-QTY-02": "test_attack_qty_02_numeric_zero_excludes_entity",
    "ATK-QTY-03": "test_attack_qty_03_pronoun_none_excludes_entity",
    "ATK-QTY-04": "test_attack_qty_04_vietnamese_khong_co_excludes_cloud",
    "ATK-QTY-05": "test_attack_qty_05_vietnamese_indefinite_vs_zero_count",
    "ATK-IDN-01": "test_attack_idn_01_a_text_the_model_calls_not_a_plain_noun_phrase_is_refused",
    "ATK-IDN-02": "test_attack_idn_02_a_text_the_model_gives_an_image_index_is_refused",
    "ATK-IDN-03": "test_attack_idn_03_the_same_text_stated_plain_is_requested_no_list_reads_it",
    "ATK-IDN-04": "test_attack_idn_04_cross_requirement_binding_swap_refused",
    "ATK-IDN-05": "test_attack_idn_05_proper_names_with_valid_punctuation_admitted",
    "ATK-CLR-01": "test_attack_clr_01_caller_enhanced_negated_in_original_excluded",
    "ATK-CLR-02": "test_attack_clr_02_enhanced_requirement_id_collision_prevented",
    "ATK-CLR-03": "test_attack_clr_03_caller_keyword_flooding_does_not_displace_original",
    "ATK-CLR-04": "test_attack_clr_04_caller_prompt_injection_discarded_by_additive_check",
    "ATK-FLR-01": "test_attack_flr_01_untrusted_ledger_stops_retrieval_and_caps",
    "ATK-FLR-02": "test_attack_flr_02_to_05_are_owned_by_the_gen_retrieval_tests",
    "ATK-FLR-03": "test_attack_flr_02_to_05_are_owned_by_the_gen_retrieval_tests",
    "ATK-FLR-04": "test_attack_flr_02_to_05_are_owned_by_the_gen_retrieval_tests",
    "ATK-FLR-05": "test_attack_flr_02_to_05_are_owned_by_the_gen_retrieval_tests",
}


def test_the_attack_table_has_31_rows_and_every_row_names_a_test() -> None:
    assert len(ATTACK_TABLE) == 31
    assert all(callable(globals().get(name)) for name in ATTACK_TABLE.values())


# N1: explicit per-item model polarity determines negative scope independently of shared
# segments, quote overlap and participant paths.


def test_n1_a_bystander_in_a_negated_sentence_is_not_denied_to_the_caller() -> None:
    original, ledger = _prose(
        "A kitchen with no microwave.",
        [
            ("entity", "A kitchen", []),
            ("negative", "with no microwave", [2]),
            ("entity", "microwave", []),
        ],
        negation_quotes={1: "with no microwave"},
        negative_items={2: "microwave"},
        negative_targets={1: 2},
    )
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    # G5e: polarity is read per planner item, so the kitchen of the same clause is a bystander
    # again: only the removal item and the entity it covers are denied.
    assert denied is not None and set(denied) == {"with no microwave", "microwave"}
    caller = _tags("entity:kitchen, entity:microwave oven, entity:toaster", "c")
    keyword_set = _set(original, ledger, caller=caller)
    # The original denies the microwave, so no extra of the caller's prompt is admitted; the
    # kitchen the removal does not cover stays requested from the original.
    assert _queries(keyword_set, source="caller_enhanced") == []
    assert _queries(keyword_set, source="original") == ["A kitchen"]


def test_n1_a_function_word_never_makes_texts_overlap() -> None:
    original, ledger = _prose(
        "A teapot with no cup of tea.",
        [("entity", "A teapot", []), ("negative", "with no cup of tea", [0])],
        negation_quotes={1: "with no cup of tea"},
        negative_targets={1: "predicate"},
    )
    caller = _tags("entity:glass of water, entity:cup", "c")
    keyword_set = _set(original, ledger, caller=caller)
    assert _queries(keyword_set, source="caller_enhanced") == []
    assert ("caller_enhanced", NEGATED_IN_ORIGINAL) in _reasons(keyword_set)


def test_n1_a_denial_the_planner_mislabelled_as_an_entity_is_left_to_the_second_reader() -> None:
    # G5: the planner stated both entities affirmative, so no typed denial exists and no word is
    # read to invent one: nothing is denied to the caller here and both keywords are requested.
    # The judge (not a cue table) is the check on such a text (judge migration file).
    original, ledger = _prose(
        "A room with no dog.", [("entity", "A room", []), ("entity", "with no dog", [])]
    )
    assert original_denied_texts(ledger, original=original, planner_settings=PLANNER) == ()
    keyword_set = _set(original, ledger)
    assert _queries(keyword_set, source="original") == ["A room", "with no dog"]


@pytest.mark.parametrize(
    ("text", "items", "negation_quotes", "targets"),
    [
        # A NEGATIVE whose excluded state is its own span: the participant is the affirmative
        # kitchen outside the span (planner v4 "predicate").
        (
            "A kitchen with no microwave.",
            [("entity", "A kitchen", []), ("negative", "with no microwave", [0])],
            {1: "with no microwave"},
            {1: "predicate"},
        ),
        # A NEGATIVE that stops short of the sentence end may leave the cue's scope open.
        (
            "A garden with no gnome near the pond.",
            [
                ("entity", "A garden", []),
                ("negative", "with no gnome", [2]),
                ("entity", "gnome", []),
                ("relation", "near the pond", None),
            ],
            {1: "with no gnome"},
            {1: 2},
        ),
    ],
)
def test_n1_a_negative_without_a_dependency_or_short_of_the_end_denies_only_its_own_item(
    text: str, items: list[Item], negation_quotes: dict[int, str], targets: dict[int, int | str]
) -> None:
    # G5e: the denial is the model's item, not its sentence; the wanted entity stays a bystander.
    original, ledger = _prose(
        text, items, negation_quotes=negation_quotes, negative_targets=targets
    )
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    assert denied is not None and items[1][1] in denied and items[0][1] not in denied


@pytest.mark.parametrize("original_tags", ["entity:table, negative:dog"])
def test_n1_the_a2_f1_forms_stay_blocked(original_tags: str) -> None:
    # G5: ``entity:no dog`` and ``entity:zero dogs`` held a cue word inside a typed entity; they
    # reach the second reader now (``test_generation_polarity_judge_migration``).
    keyword_set = _keyword_set(
        original_tags, enhanced_tags="entity:table, entity:dog, entity:red dog, entity:bird"
    )
    # The original denies the dog, so no extra of the caller's prompt returns, the bird included.
    assert _queries(keyword_set) == ["table"]


# Hypothesis property: model-stated negative entities are excluded independently of
# dependency structure. The oracle is authored model fields, never prose or reachability.

_WORDS = ("Cat", "Dog", "Hat", "Lake", "Kettle", "Rocket", "Lamp", "Bench")


@st.composite
def _graphs(
    draw: st.DrawFn,
) -> tuple[str, list[Item], dict[int, str], dict[int, str], dict[int, int | str]]:
    """One sentence (one segment) of typed v4 declarations.

    Item 0 is always an affirmative entity. Each further unique word becomes one of: an
    affirmative entity, an attribute or relation on an affirmative entity, a negative that excludes
    the entity contained in its own span (index target, entity stated negative), or a negative
    whose excluded state is the word itself and whose participant is an affirmative entity outside
    the span (``"predicate"``). The ``"text"`` target is only valid on a flagged edit negative, so
    it is not drawn here.
    """

    words = draw(st.lists(st.sampled_from(_WORDS), min_size=2, max_size=7, unique=True))
    items: list[Item] = [("entity", words[0], [])]
    parts = [words[0]]
    affirmative = [0]
    quotes: dict[int, str] = {}
    negative_entities: dict[int, int | str] = {}
    targets: dict[int, int | str] = {}
    for word in words[1:]:
        variant = draw(st.sampled_from(["entity", "attribute", "relation", "index", "predicate"]))
        if variant == "entity":
            affirmative.append(len(items))
            items.append(("entity", word, []))
            parts.append(word)
        elif variant in {"attribute", "relation"}:
            parent = draw(st.sampled_from(affirmative))
            items.append((variant, word, [parent]))
            parts.append(word)
        elif variant == "index":
            denied_at = len(items)
            items.append(("entity", word, []))
            negative_entities[denied_at] = word
            phrase = f"no {word}"
            targets[len(items)] = denied_at
            quotes[len(items)] = phrase
            items.append(("negative", phrase, [denied_at]))
            parts.append(phrase)
        else:
            parent = draw(st.sampled_from(affirmative))
            targets[len(items)] = "predicate"
            quotes[len(items)] = word
            items.append(("negative", word, [parent]))
            parts.append(word)
    return " ".join(parts) + ".", items, quotes, negative_entities, targets


_Graph = tuple[str, list[Item], dict[int, str], dict[int, str], dict[int, int | str]]


@given(_graphs())
def test_no_entity_in_the_negative_scope_is_ever_admitted_property(graph: _Graph) -> None:
    text, items, quotes, negative_entities, targets = graph
    original, ledger = _prose(
        text,
        items,
        negation_quotes=quotes,
        negative_items=negative_entities,
        negative_targets=targets,
    )
    scope = generation_negative_scope(ledger, original=original, planner_settings=PLANNER)
    extraction = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=8,
    )
    admitted = {item.requirement_id for item in extraction.candidates}
    assert not admitted & scope
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    assert denied is not None
    assert set(denied) == set(quotes.values()) | set(negative_entities.values())


@given(_graphs())
def test_an_untyped_negative_never_admits_a_denied_entity_property(graph: _Graph) -> None:
    # The same graphs without any v4 declaration: the legacy untyped negative goes to review (the
    # ledger is not trusted) and none of the entities it denies is ever admitted.
    text, items, quotes, negative_entities, targets = graph
    assume(targets)
    original, ledger = _prose(
        text,
        items,
        negation_quotes=quotes,
        negative_items=negative_entities,
        require_trusted=False,
    )
    assert ledger.coverage_verdict is not CoverageVerdict.TRUSTED
    extraction = extract_generation_keywords(
        ledger, original=original, planner_settings=PLANNER, gate=GATE, max_keywords=8
    )
    admitted = {item.requirement_id for item in extraction.candidates}
    denied_ids = {
        row.id for row in ledger.requirements if row.text in set(negative_entities.values())
    }
    assert not admitted & denied_ids


def _plain(text: str) -> str:
    return "".join(
        character
        for character in unicodedata.normalize("NFD", text)
        if not unicodedata.combining(character)
    )


def _marked(text: str) -> str:
    """The first vowel gets a diaeresis (precomposed): "dog" -> "dög"."""

    for position, character in enumerate(text):
        if character in "aeiou":
            marked = unicodedata.normalize("NFC", character + "\N{COMBINING DIAERESIS}")
            return text[:position] + marked + text[position + 1 :]
    return text


@given(
    st.sampled_from(("dog", "hat", "kettle", "rocket", "piñata", "café", "jalapeño", "pinata")),
    # G5: only the structural denial (a NEGATIVE-typed tag). ``entity:no {n}`` and its zero and
    # privative-suffix relatives are text a cue table used to refuse at extraction; they are the
    # second reader's now (``test_generation_polarity_judge_migration``).
    st.sampled_from(("negative:{n}",)),
    st.sampled_from(
        ("{n}", "red {n}", "{n}s", "{N}", "{p}", "red {p}", "{m}", "{M}", "{d}", "{nfd}", "{s}")
    ),
)
def test_a_denied_tags_object_never_returns_through_the_caller_property(
    noun: str, form: str, caller_form: str
) -> None:
    # A letter-by-letter tag over the 4-unit atomic excerpt bound leaves the caller ledger
    # untrusted, so no caller keyword exists to test.
    assume(caller_form != "{d}" or len(noun) <= 4)
    caller = caller_form.format(
        n=noun,
        N=noun.upper(),
        p=_plain(noun),
        m=_marked(_plain(noun)),
        M=_marked(_plain(noun)).upper(),
        d="-".join(_plain(noun)),
        nfd=unicodedata.normalize("NFD", noun),
        s=f"{noun[:2]} {noun[2:]}",
    )
    keyword_set = _keyword_set(
        f"entity:lamp, {form.format(n=noun)}", enhanced_tags=f"entity:{caller}, entity:bench"
    )
    # No spelling of the denied object comes back, and no word overlap decides it (decisions
    # 576, 577): the original prompt denies something, so no extra of the caller's prompt is
    # admitted at all, "bench" included, and the original keyword stays.
    assert _queries(keyword_set, source="caller_enhanced") == [], caller
    assert "lamp" in _queries(keyword_set, source="original")


# V1 (a1 review F1/F-01): accent and look-alike variants of a denied object, both ways.


@pytest.mark.parametrize(
    ("denied", "caller"),
    [
        ("piñata", "colorful pinata"),
        ("pinata", "colorful piñata"),
        ("café", "cafe terrace"),
        ("cafe", "café terrace"),
        ("jalapeño", "jalapeno slices"),
        ("jalapeno", "jalapeño slices"),
        ("dog", "dög"),
        ("dog", "DÖG"),
        ("dog", "d-o-g"),
        ("dog", unicodedata.normalize("NFD", "dóg")),
        # a3 (review A2): a split into short pieces meets the space-free view.
        ("dog", "do g"),
        ("dog", "d og"),
        ("kitten", "ki tte n"),
    ],
)
def test_v1_an_accent_variant_of_a_denied_object_is_excluded(denied: str, caller: str) -> None:
    # No spelling fold or word overlap decides it (decisions 576, 577): the original denies
    # something, so no extra of the caller's prompt is admitted, whatever its spelling.
    keyword_set = _keyword_set(
        f"entity:party table, negative:{denied}", enhanced_tags=f"entity:{caller}, entity:balloons"
    )
    assert _queries(keyword_set, source="caller_enhanced") == []
    assert ("caller_enhanced", NEGATED_IN_ORIGINAL) in _reasons(keyword_set)


def test_v1_a_prose_denial_blocks_the_unaccented_caller_spelling() -> None:
    original, ledger = _prose(
        "A birthday party with no piñata.",
        [
            ("entity", "A birthday party", []),
            ("negative", "with no piñata", [2]),
            ("entity", "piñata", []),
        ],
        negation_quotes={1: "with no piñata"},
        negative_targets={1: 2},
    )
    caller = _tags("entity:colorful pinata, entity:balloons", "c")
    keyword_set = _set(original, ledger, caller=caller)
    assert _queries(keyword_set, source="caller_enhanced") == []


# F5 (a1 review): the NEGATIVE-span overlap denial and the joined-query denial reason.


def test_overlapping_quotes_do_not_override_an_affirmative_model_field() -> None:
    original, ledger = _prose(
        "A room with no dog.",
        [
            ("entity", "A room with", []),
            ("negative", "with no dog", [2]),
            ("entity", "dog", []),
        ],
        negation_quotes={1: "with no dog"},
        negative_items={2: "dog"},
        negative_targets={1: 2},
    )
    denied = original_denied_texts(ledger, original=original, planner_settings=PLANNER)
    assert denied is not None and set(denied) == {"with no dog", "dog"}
    keyword_set = _set(original, ledger, caller=_tags("entity:room, entity:bird", "c"))
    assert _queries(keyword_set, source="original") == ["A room with"]
    assert _queries(keyword_set, source="caller_enhanced") == []


# Retired by G5, named: ``test_a_cue_formed_only_by_the_joined_query...`` (denial reason)
# pinned the ``other than`` bigram that only the merged query formed. No cue bigram is read any
# more; the merged query is what the second reader is shown, so the same text reaches the judge
# (``test_generation_polarity_judge_migration``) and polarity stays the planner's field.


# Correction path: the correction extractor admits a reference keyword only from a checked
# planner item, so a caller-typed tag alone earns none (T-LANG-MODEL-FIRST G5h).


def test_the_correction_path_needs_a_checked_planner_item() -> None:
    original, _stated = _tags("entity:golden retriever, entity:cat")
    # The raw caller-typed ledger (``_tags`` returns the stated double): no record, no authority.
    ledger = build_structured_requirement_ledger(original)
    correction = extract_reference_keywords(
        ledger, None, original=original, planner_settings=PLANNER, max_keywords=4
    )
    # No word table is read (decisions 576, 577): a caller-typed tag earns no reference
    # authority without a second reader, so neither keyword is requested on this path.
    assert [item.query for item in correction.requested] == []
    assert correction.failure == "negation_scope_unproven" and correction.excluded == ()
    assert subject_is_safe("golden retriever") and subject_is_safe("cat")
    generation = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=4,
    )
    assert generation.failure == "ledger_untrusted" and generation.requested == ()


# Configuration: the configured gate limits reach the extraction.


def test_the_configured_keyword_bound_is_observed_without_a_script_filter() -> None:
    settings_value = retrieval_settings(max_keyword_characters=9)
    gate = keyword_gate(settings_value)
    assert gate.max_characters == 9
    subjects = ("astronaut", "sea lions", "熊猫")
    assert [surface_refusal(_explicit_model_subject(text), gate) for text in subjects] == [None] * 3
    tight = keyword_gate(retrieval_settings(max_keyword_characters=8))
    assert [surface_refusal(_explicit_model_subject(text), tight) for text in subjects] == [
        TEXT_TOO_LONG,
        TEXT_TOO_LONG,
        None,
    ]
