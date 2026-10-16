"""R3-FIX-282-B F1: the planner ledger decides negation, not word suffixes (decision 282g).

Fail-closed invariant I-NEG-1: a word is a denial detector only as a closed whole-word cue
(no suffix, prefix or stem rule, review F-4); a detector hit passes only when the trusted
ledger accounts for it: inside a NEGATIVE span with a dependency that reaches the segment
end, or a liftable cue (one with a content sense) inside an affirmative ENTITY/ATTRIBUTE
span of a planner-made prose ledger with no negative-scope overlap. Core negators,
privative and exceptive words, zero quantities, exceptive bigrams and CJK runs are never
lifted (``NEVER_LIFTED_REASONS``). Ledgers come from the labelled planner double
``_prose`` of ``test_generation_retrieval_attacks``; no model runs.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_generation_retrieval_attacks import Item, _prose

from image_correction.generation_keyword_gate import (
    DENIAL_REFUSALS,
    NEGATION_CUE,
    ZERO_QUANTITY,
    CueWaiver,
    KeywordGate,
    denial_cues,
    generation_subject_is_safe,
    keyword_refusal,
)
from image_correction.generation_keywords import (
    NEGATION_SCOPE_UNPROVEN,
    GenerationKeywordExtraction,
    _cue_waiver,
    _CueAccount,
    extract_generation_keywords,
    generation_negative_scope,
    original_denied_texts,
)
from image_correction.generation_references import LEDGER_UNTRUSTED
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import CoverageVerdict, RequirementLedger
from tests.unit.test_generation_retrieval import PLANNER, _tags

GATE = KeywordGate(max_characters=128, scripts=frozenset({"latin"}))
HAN_GATE = KeywordGate(max_characters=128, scripts=frozenset({"latin", "han"}))


Extracted = tuple[PromptEnvelope, RequirementLedger, GenerationKeywordExtraction, dict[str, str]]


def _extract(text: str, items: list[Item], gate: KeywordGate = GATE) -> Extracted:
    original, ledger = _prose(text, items)
    extraction = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=gate,
        max_keywords=8,
        name_numerals="record_match",
    )
    by_id = {item.id: item.text for item in ledger.requirements}
    return original, ledger, extraction, by_id


def _requested(extraction: GenerationKeywordExtraction, by_id: dict[str, str]) -> list[str]:
    return [
        by_id[item.requirement_id] for item in extraction.candidates if item.status == "request"
    ]


def _excluded(
    extraction: GenerationKeywordExtraction, by_id: dict[str, str]
) -> list[tuple[str, str]]:
    return [(by_id[item.requirement_id], item.reason) for item in extraction.excluded]


@pytest.mark.parametrize(
    ("text", "keys"),
    [
        ("drop earrings", ["drop"]),
        ("gluten free bread", ["free"]),
        ("no hat", [None]),
        ("zero dogs", [None]),
        ("all fruits except bananas", [None]),
        ("a mug w/o lid", [None]),
        ("bữa tiệc trừ rượu", [None]),
        ("absent-minded professor", ["absent"]),
        ("a rather tall man", ["rather"]),
        ("a cat rather than a dog", [None, "rather"]),
        ("con meo khong doi mu", ["khong"]),
        ("con mèo không đội mũ", [None]),
        ("stainless steel", []),
        ("wireless earbuds", []),
        ("removable lid", []),
    ],
)
def test_only_the_closed_liftable_class_carries_a_lift_key(
    text: str, keys: list[str | None]
) -> None:
    assert sorted({key for _, _, key in denial_cues(text)}, key=str) == keys


def test_a_cjk_cue_run_is_never_liftable() -> None:
    # Residual R-F1-CJK: a CJK run holding a cue character reports the whole run, unliftable.
    for text in ("不锈钢水壶", "无线耳机"):
        assert [key for _, _, key in denial_cues(text)] == [None]


def test_an_affirmative_planner_entity_lifts_a_liftable_cue() -> None:
    _, _, extraction, by_id = _extract(
        "Drop earrings on a velvet cushion.",
        [("entity", "Drop earrings", []), ("relation", "on a velvet cushion", [])],
    )
    assert _requested(extraction, by_id) == ["Drop earrings"]
    (requirement,) = [item.requirement_id for item in extraction.candidates]
    assert extraction.waived_cues[requirement] == frozenset({"drop"})
    # The roster subject passes only with the ledger's waiver.
    assert generation_subject_is_safe("Drop earrings", waived_cues=frozenset({"drop"}))
    assert not generation_subject_is_safe("Drop earrings")


def test_a_privative_compound_is_lifted_and_not_denied_to_a_caller() -> None:
    original, ledger, extraction, by_id = _extract(
        "Gluten-free bread on a table.",
        [("entity", "Gluten-free bread", []), ("relation", "on a table", [])],
    )
    assert _requested(extraction, by_id) == ["Gluten-free bread"]
    assert original_denied_texts(ledger, original=original, planner_settings=PLANNER) == ()


def test_a_bystander_beside_a_bound_negative_is_requested() -> None:
    _, _, extraction, by_id = _extract(
        "A dog, no hat.",
        [("entity", "A dog", []), ("negative", "no hat", [2]), ("entity", "hat", [])],
    )
    assert _requested(extraction, by_id) == ["A dog"]
    assert _excluded(extraction, by_id) == [("hat", "negated")]


def test_a_lift_and_a_bound_negative_combine() -> None:
    _, _, extraction, by_id = _extract(
        "Drop earrings without a clasp.",
        [
            ("entity", "Drop earrings", []),
            ("negative", "without a clasp", [2]),
            ("entity", "a clasp", []),
        ],
    )
    assert _requested(extraction, by_id) == ["Drop earrings"]
    assert _excluded(extraction, by_id) == [("a clasp", "negated")]


def test_a_cue_overlapping_a_negative_is_never_lifted() -> None:
    # The planner typed the same words both ways: the NEGATIVE wins and nothing is lifted.
    original, ledger, extraction, by_id = _extract(
        "Drop the earrings.",
        [("negative", "Drop", [1]), ("entity", "Drop the earrings", [])],
    )
    assert _requested(extraction, by_id) == []
    scope = generation_negative_scope(ledger, original=original, planner_settings=PLANNER)
    assert {by_id[item] for item in scope} == {"Drop", "Drop the earrings"}


def test_an_unbound_core_cue_stays_unproven() -> None:
    _, _, extraction, by_id = _extract(
        "A room with no dog.", [("entity", "A room", []), ("entity", "with no dog", [])]
    )
    assert _requested(extraction, by_id) == []
    assert {reason for _, reason in _excluded(extraction, by_id)} == {NEGATION_SCOPE_UNPROVEN}


def test_a_negative_short_of_its_segment_end_binds_no_cue() -> None:
    # "or scarf" may still be denied by "no": the NEGATIVE does not reach the segment end.
    _, _, extraction, by_id = _extract(
        "A dog, no hat or scarf.",
        [
            ("entity", "A dog", []),
            ("negative", "no hat", [2]),
            ("entity", "hat", []),
            ("entity", "or scarf", []),
        ],
    )
    # One clause segment: every entity in it stays unproven, the bystander included.
    assert _requested(extraction, by_id) == []
    assert {("A dog", NEGATION_SCOPE_UNPROVEN), ("or scarf", NEGATION_SCOPE_UNPROVEN)} <= set(
        _excluded(extraction, by_id)
    )


def test_a_word_lift_needs_every_occurrence_lifted() -> None:
    # The second "drop" lies in no lift span: offsets stay lifted, the word never is.
    raw = "drop earrings and drop chains"
    account = _CueAccount(negatives=(), lifts=((0, 13),))
    segments = ((0, len(raw)),)
    assert _cue_waiver(raw, spans=((0, 13), (18, 29)), segments=segments, account=account) is None
    single = _cue_waiver(raw, spans=((0, 13),), segments=segments, account=account)
    assert single == CueWaiver(spans=(frozenset({(0, 4)}),), words=frozenset({"drop"}))


@pytest.mark.parametrize(
    ("text", "excerpt"),
    [
        ("Zero gravity boots on a shelf.", "Zero gravity boots"),
        ("Bữa tiệc thịnh soạn trừ rượu.", "Bữa tiệc thịnh soạn trừ rượu"),
        ("A basket except bananas.", "A basket except bananas"),
    ],
)
def test_a_core_cue_inside_an_affirmative_entity_is_never_lifted(text: str, excerpt: str) -> None:
    items: list[Item] = [("entity", excerpt, [])]
    if "shelf" in text:
        items.append(("relation", "on a shelf", []))
    _, _, extraction, by_id = _extract(text, items)
    assert _requested(extraction, by_id) == []
    assert (excerpt, NEGATION_SCOPE_UNPROVEN) in _excluded(extraction, by_id)


def test_a_cjk_compound_stays_over_refused_residual() -> None:
    _, _, extraction, by_id = _extract(
        "不锈钢水壶。", [("entity", "不锈钢水壶", [])], gate=HAN_GATE
    )
    assert _requested(extraction, by_id) == []


def test_a_user_typed_tag_lifts_nothing() -> None:
    # STRUCTURED is the caller's typing, not a planner decision: the gate refuses.
    original, ledger = _tags("entity:drop earrings, entity:gluten-free bread, entity:lamp")
    extraction = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=8,
        name_numerals="record_match",
    )
    by_id = {item.id: item.text for item in ledger.requirements}
    assert _requested(extraction, by_id) == ["lamp"]
    assert not extraction.waived_cues


_LIFTABLE = (
    "drop",
    "free",
    "remove",
    "skip",
    "avoid",
    "lacking",
    "forbidden",
    "less",
    "absent",
    "exception",
    "missing",
    "non",
)
_CORE = (
    "no",
    "not",
    "without",
    "never",
    "except",
    "excluding",
    "zero",
    "none",
    "w/o",
    "trừ",
    "sans",
    "minus",
    "không",
)
_NOUNS = ("earrings", "bread", "lamp", "garden", "cloth")


@given(st.lists(st.sampled_from(_LIFTABLE + _CORE + _NOUNS), min_size=1, max_size=6))
def test_property_a_full_waiver_lifts_only_the_liftable_class(words: list[str]) -> None:
    text = " ".join(words)
    cues = denial_cues(text)
    waiver = CueWaiver(
        spans=(frozenset((start, end) for start, end, _ in cues),),
        words=frozenset(key for _, _, key in cues if key is not None),
    )
    lifted = keyword_refusal((text,), text, GATE, cue_waiver=waiver)
    plain = keyword_refusal((text,), text, GATE)
    if any(word in _CORE for word in words):
        # A core cue refuses whatever the waiver says.
        assert lifted in DENIAL_REFUSALS
    else:
        assert lifted is None
    if any(word in _LIFTABLE for word in words) or any(word in _CORE for word in words):
        assert plain in (NEGATION_CUE, ZERO_QUANTITY)


def test_a_waiver_for_another_offset_or_word_lifts_nothing() -> None:
    text = "drop earrings"
    assert keyword_refusal((text,), text, GATE) == NEGATION_CUE
    elsewhere = CueWaiver(spans=(frozenset({(5, 9)}),), words=frozenset({"drop"}))
    assert keyword_refusal((text,), text, GATE, cue_waiver=elsewhere) == NEGATION_CUE
    other_word = CueWaiver(spans=(frozenset({(0, 4)}),), words=frozenset({"free"}))
    assert keyword_refusal((text,), text, GATE, cue_waiver=other_word) == NEGATION_CUE
    exact = CueWaiver(spans=(frozenset({(0, 4)}),), words=frozenset({"drop"}))
    assert keyword_refusal((text,), text, GATE, cue_waiver=exact) is None


def test_a_former_stem_word_needs_no_lift_and_an_absent_minded_entity_is_lifted() -> None:
    # Review F-4: "exceptional" is no cue; "absent" is liftable where the ledger types it.
    _, _, extraction, by_id = _extract(
        "An exceptional cake. An absent-minded professor.",
        [("entity", "An exceptional cake", []), ("entity", "An absent-minded professor", [])],
    )
    assert _requested(extraction, by_id) == ["An exceptional cake", "An absent-minded professor"]
    waived = {by_id[key]: words for key, words in extraction.waived_cues.items()}
    assert waived == {"An absent-minded professor": frozenset({"absent"})}


def test_an_unmarked_chan_dung_entity_is_lifted_from_the_text_after_its_span() -> None:
    # COMPOUNDS review 2 D1: the waiver sweep must read the real following text; a sweep that
    # treats the span as clause-final misses the liftable dung cue and over-refuses the entity.
    _, _, extraction, by_id = _extract(
        "Chan dung red.", [("entity", "Chan dung", []), ("attribute", "red", [0])]
    )
    assert "Chan dung" in _requested(extraction, by_id)
    waived = {by_id[key]: words for key, words in extraction.waived_cues.items()}
    assert waived == {"Chan dung": frozenset({"dung"})}


def test_an_untrusted_ledger_lifts_nothing() -> None:
    original, ledger = _prose(
        "An absent-minded professor.", [("entity", "An absent-minded professor", [])]
    )
    untrusted = ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    extraction = extract_generation_keywords(
        untrusted,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=8,
        name_numerals="record_match",
    )
    assert extraction.candidates == () and extraction.failure == LEDGER_UNTRUSTED
    assert not extraction.waived_cues


@pytest.mark.parametrize("trusted", [True, False])
def test_a_cat_without_a_hat_fails_closed(trusted: bool) -> None:
    # The planner mistyped the denial as one ENTITY; "without" is never lifted, and an
    # untrusted ledger requests nothing at all.
    original, ledger = _prose("A cat without a hat.", [("entity", "A cat without a hat", [])])
    if not trusted:
        ledger = ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    extraction = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=8,
        name_numerals="record_match",
    )
    by_id = {item.id: item.text for item in ledger.requirements}
    assert _requested(extraction, by_id) == []
    assert not extraction.waived_cues
    if trusted:
        assert _excluded(extraction, by_id) == [("A cat without a hat", NEGATION_SCOPE_UNPROVEN)]
    else:
        assert extraction.failure == LEDGER_UNTRUSTED
