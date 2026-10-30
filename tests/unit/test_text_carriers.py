"""T-E2d: text carriers, the pieces of expected text a planner reply binds (R-262 case 6; R-259).

Fail-closed invariants under test (pre-mortem ``.tmp/agy-work/pm-e2d/REVIEW.md`` items in names):

* a requirement is a carrier only as identity (present) or a flagged negative (absent), both tagged
  ``text``; every other ``text`` tag is invalid (11);
* a carrier span starts and ends on a unit boundary, never inside a word (6);
* adjacent pieces of one segment and one polarity join into ``raw[first.start:last.end]`` only over
  an empty or whitespace gap, or a punctuation gap inside one quoted span; never across a quote
  delimiter, a segment or a polarity (18-22);
* the join does not depend on the order of the planner's items (22).

English, Vietnamese and Chinese; no keyword table anywhere.
"""

# Quote characters of several scripts are the test data here, not typos.
# ruff: noqa: RUF001

from __future__ import annotations

import itertools

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind
from image_correction.change_kinds import ChangeKind
from image_correction.text_carriers import (
    CarrierPiece,
    JoinedCarrier,
    carrier_role,
    join_carriers,
    on_unit_boundary,
    quoted_spans,
)

ENTITY, IDENTITY, NEGATIVE = (
    RequirementKind.ENTITY,
    RequirementKind.IDENTITY,
    RequirementKind.NEGATIVE,
)


def piece(
    raw: str, text: str, *, segment: str = "s0", polarity: str = "present", after: int = 0
) -> CarrierPiece:
    start = raw.index(text, after)
    end = start + len(text)
    return CarrierPiece(segment, start, end, polarity, f"id:{start}")  # type: ignore[arg-type]


def joined(raw: str, *pieces: CarrierPiece) -> list[str]:
    return [raw[item.start : item.end] for item in join_carriers(raw, pieces)]


# --- the role of a requirement ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "change", "flagged", "role"),
    [
        (IDENTITY, ChangeKind.TEXT, False, "present"),
        (NEGATIVE, ChangeKind.TEXT, True, "absent"),
        (ENTITY, ChangeKind.TEXT, False, "invalid"),
        (RequirementKind.ATTRIBUTE, ChangeKind.TEXT, False, "invalid"),
        (RequirementKind.COUNT, ChangeKind.TEXT, False, "invalid"),
        (RequirementKind.RELATION, ChangeKind.TEXT, False, "invalid"),
        (RequirementKind.EVENT, ChangeKind.TEXT, False, "invalid"),
        (RequirementKind.GLOBAL, ChangeKind.TEXT, False, "invalid"),
        (NEGATIVE, ChangeKind.TEXT, False, "invalid"),
        (IDENTITY, ChangeKind.TEXT, True, "invalid"),
        (IDENTITY, ChangeKind.OBJECT_REMOVE, False, "not_text"),
        (NEGATIVE, ChangeKind.OBJECT_REMOVE, True, "not_text"),
        (IDENTITY, None, False, "not_text"),
        (NEGATIVE, None, False, "not_text"),
    ],
)
def test_pre_mortem_11_only_identity_and_a_flagged_negative_are_carriers(
    kind: RequirementKind, change: ChangeKind | None, flagged: bool, role: str
) -> None:
    assert carrier_role(kind=kind, change_kind=change, requested_edit=flagged) == role


# --- unit boundaries (pre-mortem 6) -----------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "text", "ok"),
    [
        ("A store with a REOPENED banner", "OPEN", False),
        ("A store with a REOPENED banner", "REOPENED", True),
        ("A store with a REOPENED banner", "REOPEN", False),
        ("Quán ăn có bán lát thịt tươi", "lá", False),
        ("Quán ăn có bán lát thịt tươi", "lát", True),
        ("ร้านอาหารเปิดใหม่", "อาหาร", False),
        ("ร้านอาหารเปิดใหม่", "ร้านอาหารเปิดใหม่", True),
        ("招牌上写万事如意", "万事", True),
        ("招牌上写万事如意", "如意", True),
        ("OPEN", "OPEN", True),
        ("sign: OPEN.", "OPEN", True),
        # An underscore separates units (the binding's own unit rule), so OPEN is a whole unit.
        ("sign: OPEN_NOW", "OPEN", True),
        ("sign: école", "́cole", False),
    ],
)
def test_pre_mortem_6_a_span_must_not_cut_a_word(raw: str, text: str, ok: bool) -> None:
    start = raw.index(text)
    assert on_unit_boundary(raw, start, start + len(text)) is ok


def test_a_span_outside_the_text_or_empty_is_not_on_a_boundary() -> None:
    assert not on_unit_boundary("OPEN", 0, 0)
    assert not on_unit_boundary("OPEN", 2, 1)
    assert not on_unit_boundary("OPEN", -1, 2)
    assert not on_unit_boundary("OPEN", 0, 5)


# --- quoted spans -----------------------------------------------------------------------------


def test_quoted_spans_hold_the_text_between_a_pair_and_skip_a_word_apostrophe() -> None:
    raw = "He wore \"DON'T PANIC\" and 'OPEN' and “营业中” and 「本日休業」 and don't stop"
    inner = [raw[a:b] for a, b in quoted_spans(raw)]
    assert inner[0] == "DON'T PANIC"
    assert "OPEN" in inner and "营业中" in inner and "本日休業" in inner
    assert not any("stop" in text for text in inner)


def test_an_unclosed_quote_opens_no_span() -> None:
    assert quoted_spans('says "OPEN, all day') == ()
    assert quoted_spans("says OPEN, all day") == ()


# --- the join ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "parts", "whole"),
    [
        ("sign says OPEN NOW today", ("OPEN", "NOW"), "OPEN NOW"),
        ("招牌上写万事如意", ("万事", "如意"), "万事如意"),
        ("Biển hiệu ghi VIỆT NAM HỒ CHÍ MINH MUÔN NĂM", ("VIỆT NAM", "HỒ CHÍ"), "VIỆT NAM HỒ CHÍ"),
        (
            "lines FRESH COFFEE\nSERVED HERE",
            ("FRESH COFFEE", "SERVED HERE"),
            "FRESH COFFEE\nSERVED HERE",
        ),
        ("sign says OPEN \t NOW", ("OPEN", "NOW"), "OPEN \t NOW"),
    ],
)
def test_pre_mortem_18_touching_and_whitespace_separated_pieces_join(
    raw: str, parts: tuple[str, ...], whole: str
) -> None:
    assert joined(raw, *(piece(raw, text) for text in parts)) == [whole]


def test_the_empty_gap_joins_because_an_empty_string_is_not_whitespace() -> None:
    raw = "招牌上写万事如意"
    first, second = piece(raw, "万事"), piece(raw, "如意")
    assert first.end == second.start and raw[first.end : second.start] == ""
    assert joined(raw, first, second) == ["万事如意"]


def test_pre_mortem_19_punctuation_joins_only_inside_one_quoted_span() -> None:
    quoted = 'Băng rôn ghi "ĐOÀN KẾT, ĐẠI ĐOÀN KẾT" hôm nay'
    pieces = (piece(quoted, "ĐOÀN KẾT"), piece(quoted, "ĐẠI ĐOÀN KẾT"))
    assert joined(quoted, *pieces) == ["ĐOÀN KẾT, ĐẠI ĐOÀN KẾT"]
    dashed = 'Sign reading "STOP - LOOK - LISTEN"'
    assert joined(dashed, *(piece(dashed, word) for word in ("STOP", "LOOK", "LISTEN"))) == [
        "STOP - LOOK - LISTEN"
    ]
    unquoted = "Sign reading STOP - LOOK - LISTEN"
    assert joined(unquoted, piece(unquoted, "STOP"), piece(unquoted, "LOOK")) == ["STOP", "LOOK"]
    chinese = "标语写着“万事如意，心想事成”"
    assert joined(chinese, piece(chinese, "万事如意"), piece(chinese, "心想事成")) == [
        "万事如意，心想事成"
    ]


@pytest.mark.parametrize(
    "raw",
    [
        'a sign: "OPEN", "SALE" today',
        'a sign: "OPEN" "SALE" today',
        "a sign: 'OPEN', 'SALE' today",
        "a sign: “OPEN”, “SALE” today",
        'a sign: "OPEN"\n"SALE" today',
        "a sign: 「OPEN」，「SALE」 today",
    ],
)
def test_pre_mortem_20_two_separately_quoted_texts_never_join(raw: str) -> None:
    assert joined(raw, piece(raw, "OPEN"), piece(raw, "SALE")) == ["OPEN", "SALE"]


def test_a_gap_with_a_quote_delimiter_does_not_join_even_inside_a_wider_quote() -> None:
    raw = "says \"OPEN 'NOW' SALE\" today"
    assert joined(raw, piece(raw, "OPEN"), piece(raw, "SALE")) == ["OPEN", "SALE"]


def test_a_gap_with_a_letter_or_format_character_does_not_join() -> None:
    raw = "says OPEN and NOW"
    assert joined(raw, piece(raw, "OPEN"), piece(raw, "NOW")) == ["OPEN", "NOW"]
    zero = "says OPEN\u200bNOW"
    assert joined(zero, piece(zero, "OPEN"), piece(zero, "NOW")) == ["OPEN", "NOW"]


def test_pre_mortem_21_pieces_in_different_segments_never_join() -> None:
    raw = "Biển báo ghi KHU VỰC CẤM ĐỖ XE nhé"
    first = piece(raw, "KHU VỰC CẤM", segment="s0")
    second = piece(raw, "ĐỖ XE", segment="s1")
    assert joined(raw, first, second) == ["KHU VỰC CẤM", "ĐỖ XE"]


def test_gemini_f01_pieces_are_grouped_by_segment_before_they_are_joined() -> None:
    # A piece of another segment whose offsets fall between two pieces of one segment must not
    # keep them apart: the sort is (segment, start, end), not position alone (PM rulings #18, #19).
    raw = "sign OPEN NOW today"
    first, second = piece(raw, "OPEN", segment="s0"), piece(raw, "NOW", segment="s0")
    between = CarrierPiece("s1", first.end, second.start, "present", "id:between")
    assert first.end < second.start
    result = join_carriers(raw, [first, between, second])
    assert [(item.segment, raw[item.start : item.end]) for item in result] == [
        ("s0", "OPEN NOW"),
        ("s1", " "),
    ]
    assert join_carriers(raw, [second, between, first]) == result


def test_pieces_of_different_polarity_never_join() -> None:
    raw = "Change OPEN CLOSED sign"
    old = piece(raw, "OPEN", polarity="absent")
    new = piece(raw, "CLOSED", polarity="present")
    assert joined(raw, old, new) == ["OPEN", "CLOSED"]
    assert [item.polarity for item in join_carriers(raw, [new, old])] == ["absent", "present"]


def test_overlapping_pieces_stay_apart_and_identical_ones_merge_their_ids() -> None:
    raw = "says OPEN NOW today"
    whole, inner = piece(raw, "OPEN NOW"), piece(raw, "NOW")
    assert joined(raw, whole, inner) == ["OPEN NOW", "NOW"]
    twin = CarrierPiece(whole.segment, whole.start, whole.end, "present", "other-id")
    merged = join_carriers(raw, [whole, twin])
    assert len(merged) == 1 and merged[0].requirement_ids == ("id:5", "other-id")


def test_pre_mortem_22_the_join_is_the_same_for_every_order_of_the_reply() -> None:
    raw = "Biển hiệu ghi VIỆT NAM HỒ CHÍ MINH MUÔN NĂM"
    pieces = [piece(raw, text) for text in ("VIỆT NAM", "HỒ CHÍ", "MINH MUÔN", "NĂM")]
    forward = join_carriers(raw, pieces)
    assert joined(raw, *pieces) == ["VIỆT NAM HỒ CHÍ MINH MUÔN NĂM"]
    assert join_carriers(raw, pieces[::-1]) == forward
    assert join_carriers(raw, [pieces[2], pieces[0], pieces[3], pieces[1]]) == forward


WORDS = ["OPEN", "NOW", "SALE", "MỞ", "CỬA", "50", "ĐÓNG"]


@settings(max_examples=60, deadline=None)
@given(
    st.lists(st.sampled_from(WORDS), min_size=1, max_size=6),
    st.lists(
        st.sampled_from([" ", "  ", "\n", ", ", " - ", "", '" "', "|"]), min_size=6, max_size=6
    ),
    st.randoms(use_true_random=False),
)
def test_property_a_joined_carrier_is_a_contiguous_prompt_substring_over_a_safe_gap(
    words: list[str], gaps: list[str], rng: object
) -> None:
    raw = "x: " + "".join(word + gap for word, gap in zip(words, gaps, strict=False)) + " end"
    pieces: list[CarrierPiece] = []
    cursor = 0
    for word in words:
        pieces.append(piece(raw, word, after=cursor))
        cursor = pieces[-1].end
    shuffled = list(pieces)
    rng.shuffle(shuffled)  # type: ignore[attr-defined]
    result = join_carriers(raw, shuffled)
    assert result == join_carriers(raw, pieces)
    previous_end = -1
    for carrier in result:
        assert isinstance(carrier, JoinedCarrier)
        text = raw[carrier.start : carrier.end]
        assert text and carrier.start >= previous_end
        previous_end = carrier.end
        inside = [
            item for item in pieces if carrier.start <= item.start and item.end <= carrier.end
        ]
        for left, right in itertools.pairwise(inside):
            gap = raw[left.end : right.start]
            assert gap == "" or gap.isspace() or ('"' not in gap and "|" not in gap)
    assert {i for c in result for i in c.requirement_ids} == {
        item.requirement_id for item in pieces
    }
