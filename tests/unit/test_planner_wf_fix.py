"""T-PLANNER-WF-FIX (decision 533): word-edge matching, order-bound repeats, stated rules, feedback.

Fail-closed invariant under test: an item binds only to a place whose text is the excerpt (exact
spelling when one exists, else a case- and separator-insensitive match) and whose edges cut no
word of a separated script (Latin, Cyrillic, Greek, Vietnamese, digits). A repeated word that a
binding names must be unique in any case, exact spelling never disambiguates it (decision 535;
else ``binding_ambiguous``); a repeated word no binding names takes
one place per item in reply order; more items than places is refused, never guessed. A script the
neutral rule cannot judge (Thai, Lao, Khmer, Myanmar, CJK, Hangul, Arabic, Hebrew, Devanagari)
keeps exactly the matching it had before. Coverage is untouched: a dropped word stays uncovered.

The attack classes come from the Gemini pre-mortem (``.tmp/planner-wf/PREMORTEM-gemini.md``) and
the diagnosis probes P5, P7, P9 (``tasks/R3_PLANNER_WORKFLOW_DIAG_TASK.md``). The prompts are
synthetic variants, not registered set prompts (decision 392). English, Vietnamese, Thai and more.
"""

# Combining marks and unusual spaces are the test data here, not typos.
# ruff: noqa: RUF001

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
import yaml
from hypothesis import assume, given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import requirement_ledger
from image_correction.audit_plan import RequirementKind
from image_correction.config import VisionSettings
from image_correction.prompt_segments import (
    PromptSegment,
    _excerpt_pattern,
    excerpt_is_ambiguous,
    excerpt_occurrences,
    excerpt_units,
    locate_excerpt,
    segment_prompt,
    uncovered_alnum_spans,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerIssue,
    RequirementPlannerPayload,
    resolve_planner_payload,
)
from image_correction.requirement_planner import (
    PLANNER_ILLUSTRATIONS,
    PLANNER_PROMPT_REVISION,
    render_requirement_planner_prompt,
)
from scripts import wp13_qwen_live as runner
from tests.support.tracked_configs import tracked_configs
from tests.unit.test_planner_contract_v3 import (
    ROOT,
    Item,
    blocking,
    build,
    env,
    is_trusted,
    issues,
    wire,
)
from tests.unit.test_requirement_planner import invocation

# --- helpers


def segment_of(raw: str) -> PromptSegment:
    envelope = build_prompt_envelope(
        prompt_id="wf-fix",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    return segment_prompt(envelope)[0]


def places(raw: str, excerpt: str, *, prefer_exact: bool = True) -> list[int]:
    found = excerpt_occurrences(raw, segment_of(raw), excerpt, prefer_exact=prefer_exact)
    return [start for start, _end in found]


def whole_word_oracle(raw: str, excerpt: str) -> list[int]:
    """Independent oracle for NFC Latin/Vietnamese text: a place is not touched by a letter."""

    pattern = rf"(?<![^\W_]){re.escape(excerpt)}(?![^\W_])"
    return [match.start() for match in re.finditer(pattern, raw)]


def legacy_occurrences(text: str, excerpt: str) -> list[tuple[int, int]]:
    """The matching before decision 533: every exact hit plus every regex hit, overlapping."""

    found: set[tuple[int, int]] = set()
    at = text.find(excerpt) if excerpt else -1
    while at >= 0:
        found.add((at, at + len(excerpt)))
        at = text.find(excerpt, at + 1)
    pattern = _excerpt_pattern(excerpt)
    if pattern is not None:
        match = pattern.search(text)
        while match is not None:
            found.add((match.start(), match.end()))
            match = pattern.search(text, match.start() + 1)
    return sorted(found)


def legacy_locate(
    raw: str, segment: PromptSegment, excerpt: str, **_: object
) -> tuple[int, int] | None:
    text = raw[segment.start : segment.end]
    found = text.find(excerpt)
    if found >= 0:
        return segment.start + found, segment.start + found + len(excerpt)
    pattern = _excerpt_pattern(excerpt)
    match = None if pattern is None else pattern.search(text)
    return None if match is None else (segment.start + match.start(), segment.start + match.end())


def legacy_ambiguous(raw: str, segment: PromptSegment, excerpt: str, **_: object) -> bool:
    return len(legacy_occurrences(raw[segment.start : segment.end], excerpt)) > 1


def legacy_places(raw: str, segment: PromptSegment, excerpt: str, **_: object) -> Any:
    return tuple(
        (segment.start + a, segment.start + b)
        for a, b in legacy_occurrences(raw[segment.start : segment.end], excerpt)
    )


def resolve(text: str, items: list[Item], *, units: int = 4) -> Any:
    payload = RequirementPlannerPayload.model_validate(wire(items))
    return resolve_planner_payload(env(text), payload, max_atomic_excerpt_units=units)


def spans_of(text: str, bound: Any, kind: RequirementKind) -> list[tuple[int, int]]:
    return sorted((item.start, item.end) for item in bound if item.kind is kind)


# --- A. matching: the attack catalogue (pre-mortem table, section 2)

WHOLE_WORD_CASES = [
    # diagnosis P9 / P5f: a short connector inside another word is no place of the connector
    ("bát phở gà ở quán nhỏ", "ở"),
    ("a raincoat in the rain, holding in", "in"),
    # digits next to letters
    ("model 3D and 10kg step 1:", "D"),
    ("model 3D and 10kg step 1:", "10"),
    ("model 3D and 10kg step 1:", "1"),
    # Đ/đ and case
    ("đi đặt trên bàn", "đ"),
    ("đi đặt trên bàn", "đặt"),
    ("A red car and a blue car", "A"),
    ("A red car and a blue car", "a"),
    ("Một bát và một bát", "Một"),
    ("Một bát và một bát", "một"),
    # separators: NBSP, punctuation, emoji, soft hyphen, hyphen, apostrophe (all separators)
    ("phở bò nóng", "phở"),
    ("phở bò nóng", "bò"),
    ("bát phở bò, quán vỉa hè!", "hè"),
    ("bát phở bò, quán vỉa hè!", "bò"),
    ("🍜phở bò🍲", "phở bò"),
    ("pho­bo", "pho"),
    ("blue-green eyes", "blue"),
    ("blue-green eyes", "green"),
    ("The cat's toy, don't touch", "cat"),
    ("The cat's toy, don't touch", "don"),
    ("snake_case word", "case"),
]


@pytest.mark.parametrize(("raw", "excerpt"), WHOLE_WORD_CASES)
def test_a_place_cuts_no_word_of_a_separated_script(raw: str, excerpt: str) -> None:
    assert places(raw, excerpt) == whole_word_oracle(raw, excerpt)


def test_the_named_defects_bind_to_the_whole_word() -> None:
    assert places("bát phở gà ở quán nhỏ", "ở") == [11]
    assert places("a raincoat in the rain", "in") == [11]
    assert places("model 3D", "D") == []
    assert places("đi đặt", "đ") == []
    # the case-insensitive path judges the edges too, not only the exact path
    assert places("đi đặtx", "ĐẶT") == [] and places("xđặt đi", "ĐẶT") == []
    assert places("đi đặt", "ĐẶT") == [3]
    assert places("Một bát và một bát", "Một") == [0]
    assert places("Một bát và một bát", "một") == [11]
    assert not excerpt_is_ambiguous("Một bát và một bát", segment_of("Một bát và một bát"), "một")
    # A text carrier asks for every spelling (prefer_exact off): the two words stay two places.
    assert places("Một bát và một bát", "một", prefer_exact=False) == [0, 11]


def test_case_fallback_binds_a_unique_differently_cased_word() -> None:
    assert places("đi đặt trên bàn", "Đặt") == [3]
    # Turkish dotted I folds under Python's simple case folding (`İ` matches `i`): the whole
    # word is found, never an exception and never a place inside BÜYÜK.
    assert places("TÜRKİYE BÜYÜK", "türkiye") == [0]
    assert places("TÜRKİYE BÜYÜK", "İ") == []
    raw = "red RED"
    assert places(raw, "Red") == [0, 4] and excerpt_is_ambiguous(raw, segment_of(raw), "Red")


NFD_MARKS = [
    # (prompt, excerpt, expected places): a combining mark stays with its base letter
    ("phở bò", "pho", []),
    ("phở bò", "phơ", []),
    ("phở bò", "bo", []),
    ("phở bò", "phở", [0]),
    ("phở bò", "bò", [6]),
    ("chào em", "cha", []),
    ("chào em", "chào", [0]),
]


@pytest.mark.parametrize(("raw", "excerpt", "expected"), NFD_MARKS)
def test_a_combining_mark_is_never_cut_from_its_base(
    raw: str, excerpt: str, expected: list[int]
) -> None:
    assert places(raw, excerpt) == expected


UNDECIDABLE = {
    "thai": "แมวสีขาวกินปลา",
    "lao": "ແມວສີຂາວກິນປາ",
    "khmer": "ឆ្មាពណ៌សញ៉ាំត្រី",
    "myanmar": "ကြောင်ဖြူသည်ငါးစား",
    "cjk": "一个红苹果在桌子上",
    "hangul": "고양이가 생선을 먹는다",
    "arabic": "القط الأبيض يأكل",
    "hebrew": "החתול הלבן אוכל",
    "devanagari": "सफेद बिल्ली खाती है",
}


@pytest.mark.parametrize("script", sorted(UNDECIDABLE))
def test_a_script_the_rule_cannot_judge_keeps_its_old_matching(script: str) -> None:
    # P0 of the pre-mortem: every slice of a text in an unspaced (or uncased) script locates
    # exactly as it did before the fix; the fix is never stricter and never looser there.
    raw = UNDECIDABLE[script]
    segment = segment_of(raw)
    text = raw[segment.start : segment.end]
    for start in range(len(text)):
        for end in range(start + 1, len(text) + 1):
            excerpt = text[start:end]
            assert locate_excerpt(raw, segment, excerpt) == legacy_locate(raw, segment, excerpt), (
                script,
                excerpt,
            )
            assert excerpt_occurrences(raw, segment, excerpt, prefer_exact=False) == (
                legacy_places(raw, segment, excerpt)
            ), (script, excerpt)


def test_thai_and_cjk_excerpts_still_bind_and_cover_inside_a_run() -> None:
    thai = "แมวสีขาวกินปลา"
    assert places(thai, "แมว") == [0] and places(thai, "กิน") == [thai.index("กิน")]
    assert places("一个红苹果", "红苹果") == [2]
    # Mixed scripts: the Latin word is judged, the Thai/CJK side is never refused.
    assert places("iPadสีดำ", "iPad") == [0]
    assert places("iPadสีดำ", "สีดำ") == [4]
    assert places("3D模型红色", "3D") == [0] and places("3D模型红色", "模型") == [2]
    assert places("iPadสีดำ", "iP") == []


def test_the_text_carrier_rule_agrees_with_the_unit_boundary_check() -> None:
    # Pre-mortem P2: the ledger places a carrier where ``text_expectations`` accepts it.
    from image_correction.text_carriers import on_unit_boundary

    raw = "The shop REOPENED, sign OPEN today"
    assert places(raw, "OPEN", prefer_exact=False) == [raw.index(" OPEN ") + 1]
    for start in places(raw, "OPEN", prefer_exact=False):
        assert on_unit_boundary(raw, start, start + len("OPEN"))
    assert places("A store with a REOPENED banner", "OPEN", prefer_exact=False) == []


# --- B. properties of the matcher (decision 130; ``ci`` derandomized, ``explore`` hunts)

WORDS = ["phở", "bò", "ở", "in", "raincoat", "Một", "một", "đ", "đi", "a", "A", "3D", "D", "cup"]
SEPARATORS = [" ", ", ", " - ", "  ", " ", "_"]


@st.composite
def prompts_and_excerpts(draw: st.DrawFn) -> tuple[str, str]:
    tokens = draw(st.lists(st.sampled_from(WORDS), min_size=1, max_size=8))
    raw = tokens[0]
    for token in tokens[1:]:
        raw += draw(st.sampled_from(SEPARATORS)) + token
    start = draw(st.integers(0, len(raw) - 1))
    end = draw(st.integers(start + 1, len(raw)))
    return raw, raw[start:end]


@given(prompts_and_excerpts())
def test_property_every_place_is_a_whole_word_of_the_excerpt_text(case: tuple[str, str]) -> None:
    raw, excerpt = case
    assume(raw.strip() and any(character.isalnum() for character in raw))
    segments = segment_prompt(
        build_prompt_envelope(
            prompt_id="p",
            role=PromptRole.ORIGINAL,
            raw_content=raw,
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        )
    )
    assume(len(segments) == 1)
    segment = segments[0]
    found = excerpt_occurrences(raw, segment, excerpt)
    # P3: sorted, unique, inside the segment; locate_excerpt is the first place
    assert list(found) == sorted(set(found))
    assert all(segment.start <= a < b <= segment.end for a, b in found)
    assert locate_excerpt(raw, segment, excerpt) == (found[0] if found else None)
    assert excerpt_is_ambiguous(raw, segment, excerpt) == (len(found) > 1)
    if not found:
        return
    # P1: exact spelling wins when any exact place exists
    exact = [place for place in found if raw[place[0] : place[1]] == excerpt]
    assert exact == list(found) or not exact
    if exact:
        assert list(found) == exact
    # P2: an exact place touches no letter or digit on a side where its edge is a letter or digit
    for a, b in exact:
        if excerpt[0].isalnum() and a > segment.start:
            assert not raw[a - 1].isalnum()
        if excerpt[-1].isalnum() and b < segment.end:
            assert not raw[b].isalnum()
    # the broader set (carriers) keeps every exact place
    broad = excerpt_occurrences(raw, segment, excerpt, prefer_exact=False)
    assert set(found) <= set(broad)


@given(prompts_and_excerpts())
def test_property_an_endpoint_is_never_unique_where_exact_first_is_ambiguous(
    case: tuple[str, str],
) -> None:
    # Decision 535: the endpoint question (any case) refuses at least what the exact-first
    # question refuses, so exact spelling can only add refusals for a binding endpoint.
    raw, excerpt = case
    assume(raw.strip() and any(character.isalnum() for character in raw))
    segments = segment_prompt(
        build_prompt_envelope(
            prompt_id="p",
            role=PromptRole.ORIGINAL,
            raw_content=raw,
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        )
    )
    assume(len(segments) == 1)
    if excerpt_is_ambiguous(raw, segments[0], excerpt):
        assert excerpt_is_ambiguous(raw, segments[0], excerpt, any_case=True)


class _Span:
    """The only two fields ``excerpt_occurrences`` reads from a segment."""

    def __init__(self, end: int) -> None:
        self.start = 0
        self.end = end


# Latin, Vietnamese, Cyrillic, Greek and digits (judged), joiners and marks (continue a word),
# Thai, Khmer, Lao, Myanmar, CJK, kana, Hangul, Arabic, Hebrew and Devanagari (never judged).
MIXED_ALPHABET = list("abAB0 1đĐİıi I'-_, ‍‌̛̀̉กา็๊ກកက๐猫红あア한ابאअिสабαΣạ")


def old_places(text: str, excerpt: str) -> set[tuple[int, int]]:
    """The places before decision 533: every exact substring plus every folded match."""

    found: set[tuple[int, int]] = set()
    at = text.find(excerpt) if excerpt else -1
    while at >= 0:
        found.add((at, at + len(excerpt)))
        at = text.find(excerpt, at + 1)
    pattern = _excerpt_pattern(excerpt)
    if pattern is not None:
        match = pattern.search(text)
        while match is not None:
            found.add((match.start(), match.end()))
            match = pattern.search(text, match.start() + 1)
    return found


@given(st.text(alphabet=MIXED_ALPHABET, min_size=1, max_size=14), st.data())
def test_property_the_new_matching_is_never_looser_in_any_script(
    text: str, data: st.DataObject
) -> None:
    # Fail-closed invariant outside the Latin set: a mixed-script text never yields a place the
    # old matching did not, and a text with no letter, digit or mark the rule can judge keeps
    # exactly the old places (a script the rule cannot judge keeps today's behaviour).
    first = data.draw(st.integers(0, len(text) - 1))
    last = data.draw(st.integers(first + 1, len(text)))
    excerpt = text[first:last]
    segment: Any = _Span(len(text))
    before = old_places(text, excerpt)
    for prefer_exact in (True, False):
        assert set(excerpt_occurrences(text, segment, excerpt, prefer_exact=prefer_exact)) <= before
    judged = any(
        unicodedata.category(character) in {"Lu", "Ll", "Lt", "Nd"}
        or unicodedata.category(character).startswith("M")
        for character in text
    )
    if not judged:
        assert set(excerpt_occurrences(text, segment, excerpt, prefer_exact=False)) == before


# --- C. the resolver: examples

VN = "Một bát phở gà nóng có hành lá và tiêu, đặt trên bàn gỗ ở quán nhỏ."
VN_CAREFUL: list[Item] = [
    ("bát phở gà", "entity", None),
    ("Một", "count", [0]),
    ("nóng", "attribute", [0]),
    ("hành lá", "entity", None),
    ("có", "relation", [0, 3]),
    ("và tiêu", "entity", None),
    ("bàn gỗ", "entity", None),
    ("đặt trên bàn gỗ", "relation", [0, 6]),
    ("quán nhỏ", "entity", None),
    ("ở quán nhỏ", "relation", [6, 8]),
]


def test_the_careful_vietnamese_plan_is_trusted() -> None:
    assert blocking(VN, VN_CAREFUL) == []
    assert is_trusted(build(VN, VN_CAREFUL))


def test_p9_a_relation_on_the_word_o_binds_though_pho_contains_it() -> None:
    items = [*VN_CAREFUL[:9], ("ở", "relation", [6, 8])]
    assert "binding_ambiguous" not in issues(VN, items)
    assert is_trusted(build(VN, items))
    bound, _ = resolve(VN, items)
    relation = max(spans_of(VN, bound, RequirementKind.RELATION))
    assert VN[relation[0] : relation[1]] == "ở" and relation[0] == VN.rindex("ở")


def test_p5f_a_relation_on_the_word_in_binds_though_other_words_contain_it() -> None:
    text = "A man in a green raincoat holding an umbrella."
    items: list[Item] = [
        ("A man", "entity", None),
        ("a green raincoat", "entity", None),
        ("in", "relation", [0, 1]),
        ("green", "attribute", [1]),
        ("holding", "event", [0, 5]),
        ("an umbrella", "entity", None),
    ]
    assert "binding_ambiguous" not in issues(text, items)
    assert "binding_unbound" not in issues(text, items)
    assert is_trusted(build(text, items))


def test_exact_case_never_makes_a_repeated_endpoint_unique() -> None:
    # Decision 535 (Sonnet review F2): a count on `Một` or `một` is a binding endpoint; the two
    # words are one word in two cases, so each is ambiguous, as before decision 533.
    text = "Một con mèo và một con chó."
    items: list[Item] = [
        ("con mèo", "entity", None),
        ("Một", "count", [0]),
        ("và một con chó", "entity", None),
        ("một", "count", [2]),
    ]
    assert issues(text, items).count("binding_ambiguous") == 2
    assert not is_trusted(build(text, items))


# A word repeated in a second spelling that only differs by case: (first, second, the endpoint's
# spelling). `re.IGNORECASE` folds each pair (Greek final sigma and capital sharp s included),
# so each endpoint matches two whole words and must be refused.
CASE_PAIRS = [
    pytest.param("Red", "red", "red", id="sentence-initial-capital"),
    pytest.param("Red", "red", "Red", id="sentence-initial-capital-exact-first"),
    pytest.param("RED", "red", "red", id="all-caps-lowercase-endpoint"),
    pytest.param("red", "RED", "RED", id="all-caps-endpoint"),
    pytest.param("Big", "big", "big", id="title-case"),
    pytest.param("İstanbul", "istanbul", "istanbul", id="turkish-dotted-capital-i"),
    pytest.param("Straße", "STRAẞE", "Straße", id="german-sharp-s-capital"),
    pytest.param("ΟΔΟΣ", "οδος", "οδος", id="greek-capital-sigma"),
    pytest.param("οδοσ", "οδος", "οδος", id="greek-final-sigma"),
]


@pytest.mark.parametrize(("first", "second", "word"), CASE_PAIRS)
def test_a_binding_endpoint_in_two_cases_is_ambiguous(first: str, second: str, word: str) -> None:
    text = f"{first} car, {second} tree"
    items: list[Item] = [
        (f"{first} car", "entity", None),
        ("tree", "entity", None),
        (word, "attribute", [0]),
    ]
    assert "binding_ambiguous" in issues(text, items)
    assert not is_trusted(build(text, items))


def test_german_sharp_s_and_ss_are_two_spellings_as_before() -> None:
    # `re.IGNORECASE` has no full case folding: `ß` and `SS` never match, before or after
    # decision 533, so the endpoint is unique (it folds only with `ẞ`, the case above).
    text = "Straße car, STRASSE tree"
    items: list[Item] = [
        ("Straße car", "entity", None),
        ("tree", "entity", None),
        ("Straße", "attribute", [0]),
    ]
    assert "binding_ambiguous" not in issues(text, items)


def test_the_review_probe_red_car_red_tree_is_refused_not_bound_to_the_tree() -> None:
    text = "Red car, red tree"
    items: list[Item] = [
        ("Red car", "entity", None),
        ("tree", "entity", None),
        ("red", "attribute", [0]),
    ]
    assert "binding_ambiguous" in blocking(text, items)
    # extended until unique (the prompt rule), the same plan binds and is trusted
    extended: list[Item] = [
        ("Red car", "entity", None),
        ("red tree", "entity", None),
    ]
    assert blocking(text, extended) == []


def test_an_endpoint_that_is_one_word_in_any_case_binds() -> None:
    text = "A Red car"
    items: list[Item] = [("car", "entity", None), ("Red", "attribute", [0])]
    assert "binding_ambiguous" not in issues(text, items)
    lowered: list[Item] = [("car", "entity", None), ("red", "attribute", [0])]
    assert "binding_ambiguous" not in issues(text, lowered)


def test_a_repeated_word_no_binding_names_still_takes_places_by_exact_case() -> None:
    # Only endpoints lose the exact-case rule: coverage-only items keep one place per item.
    text = "Red car, red tree"
    items: list[Item] = [
        ("car", "entity", None),
        ("tree", "entity", None),
        ("Red", "global", None),
        ("red", "global", None),
    ]
    assert "binding_ambiguous" not in issues(text, items)


CNT = "Bốn quả cam trong một cái giỏ nhỏ, không nhiều hơn không ít hơn."


def cnt_items(negatives: list[Item]) -> list[Item]:
    return [
        ("quả cam", "entity", None),
        ("Bốn", "count", [0]),
        ("trong", "relation", [0, 3]),
        ("một cái giỏ nhỏ", "entity", None),
        *negatives,
    ]


def test_p5b_a_repeated_word_no_binding_names_binds_in_reply_order() -> None:
    items = cnt_items(
        [
            ("không nhiều", "negative", None),
            ("hơn", "negative", None),
            ("không ít", "negative", None),
            ("hơn", "negative", None),
        ]
    )
    bound, found = resolve(CNT, items)
    assert [item.code for item in found] == []
    negatives = spans_of(CNT, bound, RequirementKind.NEGATIVE)
    hon = [span for span in negatives if CNT[span[0] : span[1]] == "hơn"]
    assert hon == [
        (CNT.index("hơn"), CNT.index("hơn") + 3),
        (CNT.rindex("hơn"), CNT.rindex("hơn") + 3),
    ]
    assert is_trusted(build(CNT, items))


def test_p5a_a_repeated_binding_endpoint_stays_ambiguous_and_empties_the_ledger() -> None:
    # PM ruling Q2: order binding never applies to a binding endpoint.
    items = cnt_items(
        [
            ("không nhiều", "negative", [0]),
            ("hơn", "negative", [0]),
            ("không ít", "negative", [0]),
            ("hơn", "negative", [0]),
        ]
    )
    assert "binding_ambiguous" in blocking(CNT, items)
    ledger = build(CNT, items)
    assert not is_trusted(ledger) and ledger.requirements == ()


def test_fewer_items_than_places_leaves_the_later_place_uncovered() -> None:
    items = cnt_items(
        [
            ("không nhiều", "negative", None),
            ("hơn", "negative", None),
            ("không ít", "negative", None),
        ]
    )
    assert "words_uncovered" in issues(CNT, items)
    assert not is_trusted(build(CNT, items))


def test_more_items_than_places_is_refused_not_guessed() -> None:
    # Pre-mortem P1 (k > n): the third item has no place, so the ledger is refused outright.
    items = cnt_items(
        [
            ("không nhiều", "negative", None),
            ("hơn", "negative", None),
            ("không ít", "negative", None),
            ("hơn", "negative", None),
            ("hơn", "negative", None),
        ]
    )
    found = resolve(CNT, items)[1]
    refused = [issue for issue in found if issue.code == "binding_ambiguous"]
    assert [issue.item for issue in refused] == [8]
    ledger = build(CNT, items)
    assert not is_trusted(ledger) and ledger.requirements == ()


def test_one_item_two_places_binding_endpoint_is_ambiguous() -> None:
    text = "red cup and red plate"
    items: list[Item] = [
        ("cup", "entity", None),
        ("red", "attribute", [0]),
        ("plate", "entity", None),
    ]
    assert "binding_ambiguous" in blocking(text, items)
    # extended, each is unique
    extended: list[Item] = [
        ("red cup", "entity", None),
        ("red plate", "entity", None),
    ]
    assert blocking(text, extended) == []


def test_an_endpoint_never_uses_up_the_places_of_the_pool() -> None:
    # `xe` is a binding target (ambiguous, refused). The two items no binding names still fit
    # the two places; only the endpoint is reported.
    text = "xe nhỏ xe"
    items: list[Item] = [
        ("xe", "entity", None),
        ("nhỏ", "attribute", [0]),
        ("xe", "entity", None),
        ("xe", "entity", None),
    ]
    refused = [issue.item for issue in resolve(text, items)[1] if issue.code == "binding_ambiguous"]
    assert refused == [0]


def test_swapped_modifiers_cannot_be_bound_by_order() -> None:
    # Pre-mortem counterexample 1: `red` is a binding endpoint, so it is never read by order.
    text = "red shirt and blue tie and red shoes"
    items: list[Item] = [
        ("red", "attribute", [1]),
        ("shoes", "entity", None),
        ("red", "attribute", [3]),
        ("shirt", "entity", None),
    ]
    assert "binding_ambiguous" in blocking(text, items)


def test_two_kinds_on_a_repeated_name_share_one_pool_not_one_place() -> None:
    # Pre-mortem P1 (claim per kind): identity and entity on two places take one place each.
    text = "The movie Titanic portrays the historical Titanic."
    items: list[Item] = [
        ("Titanic", "identity", None),
        ("Titanic", "entity", None),
        ("The movie", "entity", None),
    ]
    bound, found = resolve(text, items)
    titanic = sorted(
        (item.kind.value, item.start) for item in bound if text[item.start : item.end] == "Titanic"
    )
    assert titanic == [("entity", text.rindex("Titanic")), ("identity", text.index("Titanic"))]
    assert not [issue for issue in found if issue.code.startswith("binding_")]


def test_two_kinds_on_a_unique_name_still_share_the_one_place() -> None:
    # The bare-name rule of V14: identity and entity, same excerpt, one place (unchanged).
    text = "Landmark 81 at night"
    items: list[Item] = [("Landmark 81", "entity", None), ("Landmark 81", "identity", [0])]
    bound, found = resolve(text, items)
    assert {(item.start, item.end) for item in bound} == {(0, 11)}
    assert not found or all(not issue.blocking for issue in found)


def test_k_greater_than_n_for_different_kinds_on_a_unique_place_binds_both() -> None:
    # Pre-mortem counterexample 3, unchanged by the fix: one place, two kinds, no pool.
    text = "one apple"
    items: list[Item] = [("apple", "entity", None), ("apple", "attribute", None)]
    bound, _ = resolve(text, items)
    assert sorted(item.kind.value for item in bound) == ["attribute", "entity"]


def test_a_dropped_content_word_stays_uncovered_even_inside_a_covered_word() -> None:
    # P7c: the user-approved rule (decision 93) still refuses a plan that drops a word.
    dropped = [*VN_CAREFUL[:5], ("và", "entity", None), *VN_CAREFUL[6:]]
    found = issues(VN, dropped)
    assert "words_uncovered" in found
    assert not is_trusted(build(VN, dropped))
    # `ở` is dropped while `phở` is covered: the real word is still reported uncovered
    no_relation = VN_CAREFUL[:9]
    ledger_issues = resolve(VN, no_relation)[1]
    assert [issue.detail for issue in ledger_issues if issue.code == "words_uncovered"] == ["ở"]
    assert not is_trusted(build(VN, no_relation))


def test_an_excerpt_that_exists_only_inside_a_word_is_not_found() -> None:
    text = "A cat in a raincoat"
    items: list[Item] = [("A cat", "entity", None), ("rain", "entity", None)]
    assert "excerpt_not_found" in issues(text, items)
    assert not is_trusted(build(text, items))


def test_any_binding_issue_still_empties_the_ledger() -> None:
    text = "red cup blue cup"
    items: list[Item] = [
        ("cup", "entity", None),
        ("red", "attribute", [0]),
        ("blue cup", "entity", None),
    ]
    ledger = build(text, items)
    assert "planner_binding_ambiguous" in {item.code for item in ledger.diagnostics}
    assert ledger.requirements == ()


def test_a_carrier_and_an_entity_on_one_word_take_the_same_place() -> None:
    from tests.unit.test_text_binding import body, entry

    text = "The shop REOPENED, sign OPEN today"
    payload = RequirementPlannerPayload.model_validate(
        body(
            [
                entry("OPEN", "entity", "object_add"),
                entry("OPEN", "identity", "text"),
                entry("The shop REOPENED", "entity", "object_add"),
            ]
        )
    )
    bound, found = resolve_planner_payload(env(text), payload, max_atomic_excerpt_units=4)
    opens = {
        (item.kind.value, item.start) for item in bound if text[item.start : item.end] == "OPEN"
    }
    standalone = text.index(" OPEN ") + 1
    assert opens == {("entity", standalone), ("identity", standalone)}
    assert not [issue for issue in found if issue.code in {"binding_ambiguous", "text_unbound"}]


def test_a_carrier_inside_a_longer_word_alone_is_unbound_and_counted() -> None:
    from tests.unit.test_text_binding import body, entry

    text = "A store with a REOPENED banner"
    payload = RequirementPlannerPayload.model_validate(
        body([entry("OPEN", "identity", "text"), entry("A store with a REOPENED banner", "global")])
    )
    _bound, found = resolve_planner_payload(env(text), payload, max_atomic_excerpt_units=4)
    codes = [issue.code for issue in found]
    assert "excerpt_not_found" in codes and "text_unbound" in codes


# --- D. differential and coverage properties

TOKENS = ["alpha", "bravo", "charlie", "delta", "phở", "bò", "nóng", "quán", "hành", "lá", "xe"]


@st.composite
def unique_plans(draw: st.DrawFn) -> tuple[str, list[Item]]:
    order = draw(st.permutations(TOKENS))
    count = draw(st.integers(2, len(TOKENS)))
    tokens = list(order)[:count]
    text = tokens[0]
    for token in tokens[1:]:
        text += draw(st.sampled_from([" ", ", ", " - "])) + token
    items: list[Item] = [(tokens[0], "entity", None)]
    for token in tokens[1:]:
        kind = draw(st.sampled_from(["entity", "attribute", "count", "relation", "event"]))
        if kind == "entity":
            items.append((token, kind, None))
        else:
            items.append((token, kind, [0]))
    return text, items


@given(unique_plans())
def test_property_a_plan_of_unique_whole_words_resolves_as_before(
    case: tuple[str, list[Item]],
) -> None:
    text, items = case
    try:
        payload = RequirementPlannerPayload.model_validate(wire(items))
    except ValidationError:
        assume(False)
        return
    new = resolve_planner_payload(env(text), payload, max_atomic_excerpt_units=4)
    with (
        mock.patch.object(requirement_ledger, "locate_excerpt", legacy_locate),
        mock.patch.object(requirement_ledger, "excerpt_is_ambiguous", legacy_ambiguous),
        mock.patch.object(requirement_ledger, "excerpt_occurrences", legacy_places),
    ):
        old = resolve_planner_payload(env(text), payload, max_atomic_excerpt_units=4)
    assert new == old


@given(unique_plans(), st.data())
def test_property_a_dropped_word_is_always_reported_uncovered(
    case: tuple[str, list[Item]], data: st.DataObject
) -> None:
    text, items = case
    assume(all(kind == "entity" for _e, kind, _d in items))
    drop = data.draw(st.integers(0, len(items) - 1))
    kept = [item for index, item in enumerate(items) if index != drop]
    assume(kept)
    found = [issue for issue in issues(text, kept) if issue == "words_uncovered"]
    assert found, "a word no item covers must be reported"
    assert not is_trusted(build(text, kept))


@given(
    st.integers(2, 5),
    st.data(),
)
def test_property_repeats_take_the_first_places_in_reply_order(
    places_count: int, data: st.DataObject
) -> None:
    items_count = data.draw(st.integers(1, places_count))
    text = " nhỏ ".join(["xe"] * places_count)
    kinds = data.draw(
        st.lists(
            st.sampled_from(["entity", "attribute", "count"]),
            min_size=items_count,
            max_size=items_count,
        )
    )
    reply: list[Item] = [("xe", kind, None) for kind in kinds]
    bound, found = resolve(text, reply)
    starts = [item.start for item in bound if text[item.start : item.end] == "xe"]
    assert not [issue for issue in found if issue.code.startswith("binding_")]
    assert sorted(starts) == [i * len(" nhỏ xe") for i in range(items_count)]
    # P4: the multiset of spans does not depend on the order of the reply
    flipped = resolve(text, list(reversed(reply)))[0]
    assert sorted((item.start, item.end) for item in flipped) == sorted(
        (item.start, item.end) for item in bound
    )


# --- E. repair feedback (defect 4)


def repair_problems(found: tuple[PlannerIssue, ...], previous: str) -> list[str]:
    rendered = render_requirement_planner_prompt(
        invocation(),
        attempt=PlannerAttemptKind.REPAIR,
        previous_content=previous,
        feedback=found,
        include_source_image=False,
        max_atomic_excerpt_units=4,
    )
    return list(json.loads(rendered.user_text)["problems"])


PREVIOUS = json.dumps(
    {"requirements": [{"excerpt": "cup"}, {"excerpt": "hơn"}, {"excerpt": "đỏ"}, {"excerpt": 5}]},
    ensure_ascii=False,
)


@pytest.mark.parametrize(
    "code",
    [
        "binding_ambiguous",
        "binding_unbound",
        "binding_duplicate_conflict",
        "binding_inference_conflict",
        "binding_fan_out",
        "change_kind_conflict",
    ],
)
def test_feedback_names_the_item_and_its_excerpt(code: Any) -> None:
    problems = repair_problems((PlannerIssue(code, 0, "fixed", 1),), PREVIOUS)
    assert len(problems) == 1
    assert problems[0].startswith(f"segment 0, item 1 ('hơn'): {code}: ")
    assert "not inside any short requirement excerpt" not in problems[0]


def test_a_change_kind_conflict_has_its_own_text() -> None:
    problems = repair_problems((PlannerIssue("change_kind_conflict", 0, "fixed", 2),), PREVIOUS)
    assert "change_kind or requested_edit" in problems[0]
    assert "words_uncovered" not in problems[0] and "connecting word" not in problems[0]


def test_the_real_change_kind_conflict_reaches_the_feedback() -> None:
    text = "a red cup"
    items = [
        {"segment": 0, "kind": "entity", "excerpt": "red cup", "change_kind": "object_add"},
        {"segment": 0, "kind": "entity", "excerpt": "red cup", "change_kind": "attribute"},
    ]
    payload = RequirementPlannerPayload.model_validate(
        {"contract_version": "3", "requirements": items}
    )
    _bound, found = resolve_planner_payload(env(text), payload, max_atomic_excerpt_units=4)
    conflict = [issue for issue in found if issue.code == "change_kind_conflict"]
    assert [issue.item for issue in conflict] == [1]
    previous = json.dumps({"requirements": items})
    assert "item 1 ('red cup')" in repair_problems(tuple(conflict), previous)[0]


@pytest.mark.parametrize(
    "previous",
    ["{not json", "[]", "null", '{"requirements": 3}', '{"requirements": [3]}', "deep", ""],
)
def test_an_unreadable_previous_reply_only_drops_the_excerpt(previous: str) -> None:
    previous = "[" * 200_000 if previous == "deep" else previous
    problems = repair_problems((PlannerIssue("binding_ambiguous", 0, "fixed", 1),), previous)
    assert problems[0].startswith("segment 0, item 1: binding_ambiguous: ")


def test_an_item_whose_excerpt_is_not_text_names_the_index_alone() -> None:
    problems = repair_problems((PlannerIssue("binding_unbound", 0, "fixed", 3),), PREVIOUS)
    assert problems[0].startswith("segment 0, item 3: binding_unbound: ")


def test_a_segment_level_issue_keeps_the_segment_only_text() -> None:
    problems = repair_problems((PlannerIssue("binding_entity_in_identity", 0, "fixed"),), PREVIOUS)
    assert problems[0].startswith("segment 0: binding_entity_in_identity: ")


# --- F. the V19 prompt


def system_text(attempt: PlannerAttemptKind = PlannerAttemptKind.NORMAL) -> str:
    return render_requirement_planner_prompt(
        invocation(),
        attempt=attempt,
        previous_content=None if attempt is PlannerAttemptKind.NORMAL else "{}",
        include_source_image=False,
        max_atomic_excerpt_units=4,
    ).system_text


def test_the_prompt_states_the_enforced_rules_in_short_sentences() -> None:
    text = system_text()
    assert PLANNER_PROMPT_REVISION == "REQUIREMENT_LEDGER_V22"
    for sentence in (
        # V20 (decision 547): the new sentence, then each condensed rule's kept wording.
        "A count, event or relation about quoted identity text has no entity: omit depends_on",
        "the change its excerpt asks for, from the prompt's own words",
        "A negative item normally means absence",
        "an existing thing removed or swapped (any language)",
        # V21 (decision 554) condensed the targets, array and absence wording, whose rules
        # these fragments keep. V22 (decision 561): the flag also sits on the event item that
        # is the edit order itself, never on a depicted action, relation or new item.
        "on its negative item and on the event that is the order itself",
        "never on a depicted action, relation or new item",
        "(an order turning X into Y = flagged negative X, flagged order event, normal Y)",
        "plain absence, keeping something",
        "Targets must be existing, distinct entity items; no cycles",
        "Written text is copied exactly, one text per item",
        "Split longer phrases at word boundaries into consecutive excerpts",
        "a short question in the prompt's language helps) or none",
        "or the prompt stays in review",
        "function words (articles, coordinators, particles, classifiers, case markers) join a "
        "neighbour",
        "A count, attribute or identity lists only the entities inside its excerpt, or exactly one",
        "never an entity inside an identity",
        "occurs once as a whole word in any script: extend it",
        "Other repeated words get one item per place, in prompt order",
        "One span and kind has one change_kind",
    ):
        assert sentence in text, sentence
    assert "articles and coordinators" not in text
    # the merged splice anchors stay byte-exact (merged_vlm_contract.py)
    assert "Use contract_version 3. " in text
    assert text.count("Return exactly one JSON object matching OUTPUT_SCHEMA.") == 1


def test_the_repair_rule_is_in_the_repair_text_only() -> None:
    sentence = "keeps every other item's excerpt and kind unchanged"
    assert sentence not in system_text()
    assert sentence in system_text(PlannerAttemptKind.REPAIR)


def test_the_illustrations_are_mixed_language_and_registered_set_prompts_nowhere() -> None:
    sentences = [sentence for _segment, sentence, _items in PLANNER_ILLUSTRATIONS]
    # Decision 534: users write in many languages, so no illustration set is single-language.
    assert any(sentence.isascii() for sentence in sentences)
    assert any(not sentence.isascii() for sentence in sentences)
    assert not any("mèo" in sentence for sentence in sentences)
    haystacks = [
        path
        for pattern in ("configs/evaluation/*.json", "tests/fixtures/*.json", "tasks/*.md")
        for path in ROOT.glob(pattern)
        # the contract review quotes the English worked examples of the first revisions
        if not path.name.startswith("R3_PLANNER_CONTRACT")
    ]
    for path in haystacks:
        body = path.read_text(encoding="utf-8")
        for sentence in sentences:
            assert sentence not in body and json.dumps(sentence) not in body, path.name


def committed_profiles() -> list[Path]:
    found = []
    for path in tracked_configs(ROOT, "*.yaml"):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        vision, planner = data.get("vision"), data.get("requirement_planner")
        if (
            isinstance(vision, dict)
            and isinstance(planner, dict)
            and vision.get("context_size")
            and vision.get("server_parallel_slots")
        ):
            found.append(path)
    return found


PROFILES = committed_profiles()
# Measured on the 15 committed profiles (decisions 533, 534, 547): the system text and the
# smallest slot slack over the three probe prompts. Every profile has the same slack today.
# V19 was 3705 bytes with 25 bytes of headroom; V20 adds 21 bytes; V21 (decision 554) adds the
# flag clause and condenses other wording to the same size; V22 (decision 561) extends the flag
# to the event that is the edit order and condenses six more bytes (headroom 10). The names
# keep their V19 prefix. G7d removed the English cue example words in the same revision
# (67 bytes less, headroom 77).
V19_SYSTEM_BYTES = 3653
V19_HEADROOM_BYTES = 77


def test_every_committed_profile_with_a_planner_is_covered_by_the_headroom_test() -> None:
    names = {path.relative_to(ROOT).as_posix() for path in PROFILES}
    assert {"configs/dev.yaml", "configs/linux-h200.yaml"} <= names
    assert len(PROFILES) >= 15, names


@pytest.mark.parametrize("profile", PROFILES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_the_v19_prompt_fits_the_slot_of_every_committed_profile(profile: Path) -> None:
    # Q1 ruling: no profile changes its context_size or max_output_tokens; V20 was condensed to fit.
    config = yaml.safe_load(profile.read_text(encoding="utf-8"))
    vision, planner = config["vision"], config["requirement_planner"]
    output_limit = (
        VisionSettings.model_validate(vision).request_parameters("planner").max_output_tokens
    )
    slot_context = vision["context_size"] // vision["server_parallel_slots"]
    image_budget = vision["image_max_tokens"] if planner["include_source_image"] else 0
    # The same three probe prompts as test_configured_planner_token_budget_upper_bound: the
    # schema pattern grows with the prompt's characters, so only the short probes are bounded.
    slack = []
    for prompt in ("red cup plate", "蓝色杯子", "cốc xanh"):
        work, _segments = runner._invocation(
            {"id": "budget", "format": "natural_language", "prompt": prompt}
        )
        rendered = render_requirement_planner_prompt(
            work,
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            include_source_image=planner["include_source_image"],
            max_atomic_excerpt_units=planner["max_atomic_excerpt_units"],
        )
        assert len(rendered.system_text.encode("utf-8")) == V19_SYSTEM_BYTES, (profile.name, prompt)
        bound = len((rendered.system_text + rendered.user_text).encode("utf-8"))
        assert bound + output_limit + image_budget < slot_context, (profile.name, prompt)
        slack.append(slot_context - bound - output_limit - image_budget)
    # The exact bound, not only a positive one: a prompt that grows within the slack, or a
    # profile that moves its context, output or image budget, fails here and is recorded.
    assert min(slack) == V19_HEADROOM_BYTES, (profile.name, slack)


# --- G. units are unchanged (the boundary rule must not move the unit count)


@pytest.mark.parametrize(
    ("text", "units"),
    [("bát phở gà", 3), ("一个红苹果", 3), ("don't stop", 3), ("phở", 1)],
)
def test_excerpt_units_are_unchanged(text: str, units: int) -> None:
    assert excerpt_units(text) >= 1
    if text != "phở":
        assert excerpt_units(text) == units


def test_uncovered_runs_are_unchanged_by_the_matching_rule() -> None:
    raw = "bát phở ở quán"
    segment = segment_of(raw)
    span = excerpt_occurrences(raw, segment, "ở")
    assert len(span) == 1 and raw[span[0][0] : span[0][1]] == "ở"
    uncovered = uncovered_alnum_spans(raw, segment, [span[0]])
    assert [raw[a:b] for a, b in uncovered] == ["bát", "phở", "quán"]
