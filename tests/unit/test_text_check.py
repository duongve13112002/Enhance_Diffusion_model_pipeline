"""``text_check``: the shared text verdict (decisions 346, 347, 348; R-262 case 6; R3-FEATURES E2a).

Pre-mortem disposition (``.tmp/agy-work/pm-e2/REVIEW.md``, rows marked N or P). Rows 1-3, 5-7, 9,
10, 12, 13, 15, 23, 24 and 26-style quorum cases are tests below. Rows with a written refusal:
row 8 (no bidi reordering: LRM/RLM are ``Cf`` and fold away in lenient mode, a reversed visual
order is a mismatch), row 11 (occurrence counts belong to the COUNT pipeline, pinned by
``test_the_number_of_occurrences_is_not_judged_here``) and row 14 (whole-image check, no region
input, pinned by ``test_the_verdict_is_for_the_whole_image_not_a_region``). Rows 4 and 6 are
tests (no homoglyph map; NFKD). Rows 17 and 18 belong to the OCR client (E2b: a lease conflict is
an unavailable reader) and the profile digest (E2c: a changed reader list changes the digest).
"""

# Look-alike, full-width and no-break characters are the test data here, not typos.
# ruff: noqa: RUF001, RUF002

from __future__ import annotations

import hashlib
import re
import threading
import unicodedata
from collections.abc import Sequence
from typing import Any, Literal

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from image_correction.ocr_contracts import (
    OcrImageResult,
    OcrLine,
    OcrModelObservation,
    OcrResponse,
    OcrSize,
)
from image_correction.reference_image_text import (
    ReferenceImageTextReader,
    ReferenceTextUnreadableError,
)
from image_correction.text_check import (
    LABEL_TEXT_NOT_CHECKED,
    TEXT_CHECK_MODES,
    TEXT_PLANNER_BYPASSED,
    TEXT_PLANNER_FAILED,
    ReaderFailure,
    ReaderReading,
    TextCheckResult,
    TextExpectation,
    extract_prompt_excerpt,
    judge_text,
    lenient_key,
    not_checked,
    reading_from_response,
    strict_key,
    verify_text,
)

NONE = TextExpectation("none")
# Deliberately invalid values, built past the type checker.
BAD_KIND = TextExpectation("maybe", "A")  # type: ignore[arg-type]
BAD_TEXT = TextExpectation("present", b"A")  # type: ignore[arg-type]
Form = Literal["NFC", "NFD", "NFKC", "NFKD"]


def present(text: str) -> TextExpectation:
    return TextExpectation("present", text)


def absent(text: str) -> TextExpectation:
    return TextExpectation("absent", text)


def reading(
    reader_id: str,
    *lines: str,
    complete: bool = True,
    truncated: bool = False,
    malformed_rows: int = 0,
    identity: str | None = None,
) -> ReaderReading:
    return ReaderReading(
        reader_id=reader_id,
        identity_sha256=identity or hashlib.sha256(reader_id.encode()).hexdigest(),
        lines=tuple(lines),
        complete=complete,
        truncated=truncated,
        malformed_rows=malformed_rows,
    )


def judge(
    expected: tuple[TextExpectation, ...],
    readings: Sequence[ReaderReading | ReaderFailure],
    *,
    mode: str = "lenient",
    k: int = 1,
) -> TextCheckResult:
    return judge_text(expected, readings, mode=mode, min_agreeing_readers=k)


def status(
    expected: tuple[TextExpectation, ...], *lines: str, mode: str = "lenient"
) -> tuple[str, tuple[str, ...]]:
    result = judge(expected, [reading("r1", *lines)], mode=mode)
    return result.status, result.reason_codes


# --- strict and lenient definitions (decisions 346, 347; PM answer Q4) -------------------------


def test_strict_is_nfc_then_exact() -> None:
    nfc, nfd = "Phở", unicodedata.normalize("NFD", "Phở")
    assert nfc != nfd
    assert strict_key(nfc) == strict_key(nfd) == nfc
    assert status((present("PHỞ BÒ"),), "PHỞ BÒ", mode="strict")[0] == "matched"
    assert status((present(nfc),), nfd, mode="strict")[0] == "matched"
    for wrong in ("phở bò", "PHO BO", "PHỞ  BÒ", "PHỞ BÒ.", "PHỎ BÒ"):
        assert status((present("PHỞ BÒ"),), wrong, mode="strict")[0] == "mismatch", wrong


def test_lenient_ignores_diacritics_case_spacing_and_punctuation() -> None:
    for read in ("Phỏ bò", "pho bo", "PHO, BO!", "p h ở b ò", "PHỞ BÒ", "“Phở” bò"):
        assert status((present("PHỞ BÒ"),), read)[0] == "matched", read


def test_lenient_still_fails_a_letter_error() -> None:
    """Row 1: 'Phở' vs 'Phú' and a wrong base letter fail; a hook for a horn does not."""

    assert status((present("Phở"),), "Phú")[0] == "mismatch"
    assert status((present("PHỞ BÒ"),), "Phả bò")[0] == "mismatch"
    assert status((present("PHỞ BÒ"),), "PHO BÓ0")[0] == "mismatch"
    assert status((present("PHỞ BÒ"),), "Phỏ bò")[0] == "matched"
    assert status((present("PHỞ BÒ"),), "Phỏ bò", mode="strict")[0] == "mismatch"


def test_lenient_reads_d_with_stroke_as_d_and_strict_does_not() -> None:
    """Row 2, PM answer Q4: Vietnamese written without diacritics."""

    assert status((present("Đà Nẵng"),), "Da Nang")[0] == "matched"
    assert status((present("Da Nang"),), "ĐÀ NẴNG")[0] == "matched"
    assert status((present("Đà Nẵng"),), "Da Nang", mode="strict")[0] == "mismatch"
    assert lenient_key("Đ") == lenient_key("d") == "d"


def test_nfc_and_nfd_spellings_are_the_same_text_in_both_modes() -> None:
    """Row 3."""

    nfd = unicodedata.normalize("NFD", "Phở bò")
    for mode in ("lenient", "strict"):
        assert status((present("Phở bò"),), nfd, mode=mode)[0] == "matched"
        assert status((present(nfd),), "Phở bò", mode=mode)[0] == "matched"


def test_a_homoglyph_from_another_script_is_never_folded_into_latin() -> None:
    """Row 4: Cyrillic С А Е look like Latin C A E; no map exists, so both modes mismatch."""

    cyrillic = "САFЕ"
    assert cyrillic != "CAFE"
    for mode in ("lenient", "strict"):
        assert status((present("CAFE"),), cyrillic, mode=mode)[0] == "mismatch"
        assert status((present(cyrillic),), "CAFE", mode=mode)[0] == "mismatch"
    assert lenient_key(cyrillic) != lenient_key("CAFE")


@pytest.mark.parametrize("invisible", ["​", "‌", "‍", "﻿", "⁠", "­"])
def test_format_characters_fold_away_in_lenient_mode_only(invisible: str) -> None:
    """Row 5: ZWSP, ZWNJ, ZWJ, BOM, word joiner and soft hyphen are ``Cf``."""

    assert unicodedata.category(invisible) == "Cf"
    noisy = f"Ph{invisible}ở"
    assert status((present("Phở"),), noisy)[0] == "matched"
    assert status((present(noisy),), "Phở")[0] == "matched"
    assert status((present("Phở"),), noisy, mode="strict")[0] == "mismatch"


def test_full_width_forms_match_in_lenient_mode_through_nfkd() -> None:
    """Row 6: NFD would leave U+FF30 alone."""

    assert status((present("PHỞ BÒ"),), "ＰＨỞ ＢÒ")[0] == "matched"
    assert status((present("PHỞ BÒ"),), "ＰＨỞ ＢÒ", mode="strict")[0] == "mismatch"
    assert status((present("ﬁsh"),), "FISH")[0] == "matched"


def test_unspaced_scripts_match_across_spacing_in_lenient_mode_only() -> None:
    """Row 7: no word segmentation, only the spacing rule of decision 347."""

    assert status((present("北京烤鸭"),), "北京 烤鸭")[0] == "matched"
    assert status((present("北京烤鸭"),), "北京 烤鸭", mode="strict")[0] == "mismatch"
    assert status((present("北京烤鸭"),), "北京考鸭")[0] == "mismatch"
    assert status((present("สวัสดี"),), "สวัสดี")[0] == "matched"


def test_direction_marks_fold_in_lenient_mode_and_a_reversed_order_never_matches() -> None:
    """Row 8 (written refusal for bidi reordering): LRM and RLM are ``Cf``."""

    arabic = "مرحبا"
    marked = "‏" + arabic + "‎"
    assert status((present(arabic),), marked)[0] == "matched"
    assert status((present(arabic),), marked, mode="strict")[0] == "mismatch"
    for mode in ("lenient", "strict"):
        assert status((present(arabic),), arabic[::-1], mode=mode)[0] == "mismatch"


def test_the_lenient_key_has_no_mark_space_punctuation_or_format_character() -> None:
    key = lenient_key("  Đà-Nẵng​, “Phở”!\n\t﻿ ")
    assert key == "danangpho"
    assert all(
        unicodedata.category(c)[0] not in "ZPM" and unicodedata.category(c) != "Cf" for c in key
    )


def test_a_mark_is_dropped_only_after_a_latin_base_letter() -> None:
    """Decision 512: Latin and Vietnamese marks fold; Thai and Devanagari marks are kept."""

    assert lenient_key("Phở") == "pho"
    assert lenient_key(unicodedata.normalize("NFD", "Đà Nẵng")) == "danang"
    assert lenient_key("a‍́") == "a"
    thai, devanagari = "ที่", "कु"
    thai_key, devanagari_key = lenient_key(thai), lenient_key(devanagari)
    assert thai_key == thai and devanagari_key == devanagari
    assert [unicodedata.category(c) for c in thai_key].count("Mn") == 2
    assert unicodedata.category(devanagari_key[-1]) == "Mn"
    # A mark that follows a dropped space still belongs to the base before it.
    assert lenient_key("ท ่") == "ท่"
    assert lenient_key("a ́") == "a"
    # Without any base the mark stays: the stricter reading.
    assert lenient_key("́") == "́"


@pytest.mark.parametrize(
    ("expected", "read"),
    [("ที่", "ที"), ("ที", "ที่"), ("कु", "क"), ("कि", "कु")],
)
def test_a_mark_error_outside_latin_still_fails_in_lenient_mode(expected: str, read: str) -> None:
    assert status((present(expected),), read)[0] == "mismatch"


@pytest.mark.parametrize(("expected", "read"), [("й", "и"), ("ά", "α")])
def test_composed_marks_follow_the_same_unicode_rule_in_every_script(
    expected: str, read: str
) -> None:
    assert status((present(expected),), read)[0] == "matched"
    assert status((present(expected),), read, mode="strict")[0] == "mismatch"


def test_the_same_non_latin_text_still_matches_and_latin_marks_still_fold() -> None:
    for text in ("ที่", "कु", "й", "ά"):
        assert status((present(text),), text)[0] == "matched"
        assert status((present(text),), unicodedata.normalize("NFD", text))[0] == "matched"
    assert status((present("Café Đà Lạt"),), "CAFE DA LAT")[0] == "matched"
    assert status((present("ТЕСТ"),), "тест")[0] == "matched"


# --- what counts as a match: whole OCR lines --------------------------------------------------


def test_a_match_is_a_run_of_whole_lines_so_extra_letters_do_not_pass() -> None:
    for mode in ("lenient", "strict"):
        assert status((present("STOP"),), "STOPS", mode=mode)[0] == "mismatch"
        assert status((present("STOP"),), "NON STOP", mode=mode)[0] == "mismatch"
        assert status((present("STOP"),), "SALE", "STOP", "OPEN", mode=mode)[0] == "matched"


def test_a_text_split_over_lines_matches_in_order() -> None:
    assert status((present("PHỞ BÒ"),), "PHỞ", "BÒ")[0] == "matched"
    assert status((present("PHỞ\nBÒ"),), "PHỞ", "BÒ", mode="strict")[0] == "matched"
    # T-E2d (pre-mortem 20): in strict mode an OCR line break stands for one whitespace run.
    assert status((present("PHỞ BÒ"),), "PHỞ", "BÒ", mode="strict")[0] == "matched"
    assert status((present("PHỞ BÒ"),), "BÒ", "PHỞ")[0] == "mismatch"


def test_every_expectation_must_hold_in_the_same_reading() -> None:
    both = (present("OPEN"), present("PHỞ BÒ"))
    assert status(both, "OPEN", "x", "PHO BO")[0] == "matched"
    assert status(both, "OPEN")[0] == "mismatch"


def test_the_number_of_occurrences_is_not_judged_here() -> None:
    """Row 11 (written refusal): 'STOP' twice still satisfies one requested 'STOP'.

    How many signs or texts the image shows is a count requirement of the COUNT pipeline; OCR
    plain text merges separate objects, so a count here would be a guess.
    """

    assert status((present("STOP"),), "STOP", "STOP")[0] == "matched"


def test_the_verdict_is_for_the_whole_image_not_a_region() -> None:
    """Row 14 (written refusal): text on a bus in the corner satisfies a t-shirt requirement.

    ``text_check`` takes no box or mask. Binding text to a region is a spatial requirement of
    the grounding pipeline; the report states the text as present in the image, not on an object.
    """

    line = OcrLine(
        text="VIỆT NAM", plain_text="VIỆT NAM", confidence=0.9, box=(1, 1, 5, 5), polygon=None
    )
    response = ocr_response("surya", lines=(line,))
    parsed = reading_from_response("surya", response)
    assert isinstance(parsed, ReaderReading)
    assert judge((present("VIỆT NAM"),), [parsed]).status == "matched"


# --- negative, removal and edit expectations (PM answer Q2; rows 9, 10, 15) --------------------


def test_no_text_wanted_an_empty_complete_read_passes() -> None:
    assert status((NONE,)) == ("matched", ("text_matched",))
    assert status((NONE,), "")[0] == "matched"
    assert status((NONE,), "...", "  ")[0] == "matched"


def test_no_text_wanted_any_rendered_text_fails() -> None:
    """Row 9."""

    assert status((NONE,), "SALE") == ("mismatch", ("text_unexpected",))
    assert status((NONE,), "...", mode="strict") == ("mismatch", ("text_unexpected",))


def test_a_removed_text_must_be_gone_even_when_only_part_remains() -> None:
    """Row 10: lenient looks for the folded text anywhere in the reading."""

    assert status((absent("SALE"),), "OPEN")[0] == "matched"
    assert status((absent("SALE"),), "SALE") == ("mismatch", ("text_unexpected",))
    assert status((absent("SALE"),), "big sale 50%")[0] == "mismatch"
    assert status((absent("SALE"),), "S A L E")[0] == "mismatch"
    assert status((absent("SALE"),), "sale", mode="strict")[0] == "matched"
    assert status((absent("SALE"),), "SALE!", mode="strict")[0] == "mismatch"


def test_a_text_edit_needs_the_new_text_and_no_old_text() -> None:
    """Row 15 (the C2 case): present NEW SHOP, absent OLD SHOP."""

    edit = (present("NEW SHOP"), absent("OLD SHOP"))
    assert status(edit, "NEW SHOP")[0] == "matched"
    assert status(edit, "OLD SHOP")[0] == "mismatch"
    assert status(edit, "OLD SHOP", "NEW SHOP") == ("mismatch", ("text_unexpected",))
    assert status(edit, "")[0] == "mismatch"


def test_an_empty_complete_read_on_a_positive_requirement_is_missing_text() -> None:
    assert status((present("PHỞ BÒ"),), "") == ("mismatch", ("text_missing",))
    assert status((present("PHỞ BÒ"),)) == ("mismatch", ("text_missing",))
    assert status((present("PHỞ BÒ"),), "   ", "\n", mode="strict") == (
        "mismatch",
        ("text_missing",),
    )
    assert status((present("PHỞ BÒ"),), "CƠM") == ("mismatch", ("text_mismatch",))


# --- quorum (decision 348; PM answer Q2) -------------------------------------------------------


def test_two_matching_readers_pass_with_the_default_quorum() -> None:
    result = judge((present("A"),), [reading("r1", "A"), reading("r2", "a")], k=2)
    assert (result.status, result.agreeing_readers, result.min_agreeing_readers) == (
        "matched",
        2,
        2,
    )
    assert [v.outcome for v in result.verdicts] == ["match", "match"]
    assert result.verified and result.label is None


@pytest.mark.parametrize(
    "other",
    [
        ReaderFailure("r2"),
        reading("r2", "A", complete=False),
        reading("r2", "A", truncated=True),
        reading("r2", "A", malformed_rows=1),
    ],
    ids=["failed", "incomplete", "truncated", "malformed"],
)
def test_a_failed_or_incomplete_reader_is_excluded_and_a_short_quorum_is_unverified(
    other: ReaderReading | ReaderFailure,
) -> None:
    """Row 16, 22, 23: the other reader's perfect read cannot make up the quorum."""

    result = judge((present("A"),), [reading("r1", "A"), other], k=2)
    assert result.status == "unverified" and not result.verified
    assert "text_quorum_not_met" in result.reason_codes
    assert result.verdicts[1].outcome == "excluded"
    assert result.agreeing_readers == 1


def test_one_reader_is_enough_when_the_profile_says_so() -> None:
    result = judge((present("A"),), [reading("r1", "A"), ReaderFailure("r2")], k=1)
    assert result.status == "matched" and "text_reader_unavailable" in result.reason_codes


def test_two_of_three_readers_meet_a_quorum_of_two_and_the_dissent_is_recorded() -> None:
    result = judge(
        (present("A"),), [reading("r1", "A"), reading("r2", "A"), reading("r3", "B")], k=2
    )
    assert result.status == "matched"
    assert "text_reader_dissent" in result.reason_codes
    assert [v.outcome for v in result.verdicts] == ["match", "match", "mismatch"]


def test_a_split_between_readers_is_unverified_and_a_clear_miss_is_a_mismatch() -> None:
    """Row 24."""

    split = judge((present("PHỞ BÒ"),), [reading("r1", "PHỞ BÒ"), reading("r2", "PHỞ GÀ")], k=2)
    assert split.status == "unverified" and "text_readers_disagree" in split.reason_codes
    miss = judge((present("PHỞ BÒ"),), [reading("r1", "CƠM"), reading("r2", "PHỞ GÀ")], k=2)
    assert miss.status == "mismatch" and "text_matched" not in miss.reason_codes
    lone = judge((present("A"),), [reading("r1", "B"), ReaderFailure("r2")], k=2)
    assert lone.status == "unverified"


def test_no_readers_is_unverified() -> None:
    result = judge((present("A"),), [], k=1)
    assert result.status == "unverified" and "text_quorum_not_met" in result.reason_codes


def test_a_reader_id_or_a_model_identity_counted_twice_is_refused() -> None:
    same_id = judge((present("A"),), [reading("r1", "A"), reading("r1", "A")], k=2)
    same_model = judge(
        (present("A"),),
        [reading("r1", "A", identity="f" * 64), reading("r2", "A", identity="f" * 64)],
        k=2,
    )
    for result in (same_id, same_model):
        assert result.status == "unverified" and result.reason_codes == ("text_duplicate_reader",)


# --- switched off, bypassed, and bad input never pass ----------------------------------------


def test_off_is_not_checked_with_the_label_and_never_a_pass() -> None:
    result = judge((present("A"),), [reading("r1", "A")], mode="off")
    assert (result.status, result.label, result.reason_codes) == (
        "not_checked",
        LABEL_TEXT_NOT_CHECKED,
        ("text_off",),
    )
    assert LABEL_TEXT_NOT_CHECKED == "text not checked" and not result.verified


@pytest.mark.parametrize("reason", [TEXT_PLANNER_BYPASSED, TEXT_PLANNER_FAILED, "text_off"])
def test_a_bypassed_or_failed_planner_is_labelled_not_checked(reason: str) -> None:
    result = not_checked(reason)
    assert result.status == "not_checked" and result.label == "text not checked"
    assert result.reason_codes == (reason,) and not result.verified


def test_not_checked_refuses_a_reason_that_would_hide_a_failure() -> None:
    with pytest.raises(ValueError):
        not_checked("text_mismatch")


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"mode": "bogus"}, "text_invalid_mode"),
        ({"mode": None}, "text_invalid_mode"),
        ({"mode": ["strict"]}, "text_invalid_mode"),
        ({"mode": "LENIENT"}, "text_invalid_mode"),
        ({"k": 0}, "text_invalid_quorum"),
        ({"k": -1}, "text_invalid_quorum"),
        ({"k": True}, "text_invalid_quorum"),
        ({"k": 1.0}, "text_invalid_quorum"),
        ({"expected": ()}, "text_expected_empty"),
        ({"expected": [present("A")]}, "text_expected_empty"),
        ({"expected": None}, "text_expected_empty"),
        ({"expected": ("A",)}, "text_invalid_expected"),
        ({"expected": (TextExpectation("present", None),)}, "text_invalid_expected"),
        ({"expected": (TextExpectation("present", ""),)}, "text_invalid_expected"),
        ({"expected": (TextExpectation("present", "!!! ​"),)}, "text_invalid_expected"),
        ({"expected": (TextExpectation("absent", "..."),)}, "text_invalid_expected"),
        ({"expected": (TextExpectation("none", "A"),)}, "text_invalid_expected"),
        ({"expected": (BAD_KIND,)}, "text_invalid_expected"),
        ({"expected": (TextExpectation("present", "A\ud800"),)}, "text_invalid_expected"),
        ({"expected": (TextExpectation("present", "A\x00"),)}, "text_invalid_expected"),
        ({"expected": (BAD_TEXT,)}, "text_invalid_expected"),
    ],
)
def test_bad_arguments_are_unverified_even_with_perfect_readers(
    kwargs: dict[str, object], code: str
) -> None:
    arguments: dict[str, object] = {"expected": (present("A"),), "mode": "lenient", "k": 1}
    arguments.update(kwargs)
    result = judge_text(
        arguments["expected"],  # type: ignore[arg-type]
        [reading("r1", "A"), reading("r2", "A")],
        mode=arguments["mode"],  # type: ignore[arg-type]
        min_agreeing_readers=arguments["k"],  # type: ignore[arg-type]
    )
    assert result.status == "unverified" and not result.verified
    assert code in result.reason_codes


def test_a_strict_expectation_of_punctuation_only_is_valid() -> None:
    assert status((present("!!!"),), "!!!", mode="strict")[0] == "matched"
    assert status((present("!!!"),), "!!", mode="strict")[0] == "mismatch"


def test_the_mode_set_is_the_request_field_set() -> None:
    assert {"lenient", "strict", "off"} == TEXT_CHECK_MODES


# --- OCR replies ------------------------------------------------------------------------------


def ocr_line(text: str, plain: str | None = None) -> OcrLine:
    return OcrLine(
        text=text,
        plain_text=text if plain is None else plain,
        confidence=None,
        box=None,
        polygon=None,
    )


def ocr_result(**overrides: object) -> OcrImageResult:
    data: dict[str, object] = {
        "index": 0,
        "image_size": OcrSize(width=10, height=10),
        "reader_input_size": OcrSize(width=10, height=10),
        "coordinate_frame": "stored_pixels",
        "text": "a",
        "plain_text": "a",
        "lines": (ocr_line("a"),),
        "complete": True,
        "truncated": False,
        "malformed_rows": 0,
    }
    data.update(overrides)
    return OcrImageResult(**data)  # type: ignore[arg-type]


def ocr_response(
    reader: str, *, lines: tuple[OcrLine, ...] | None = None, **overrides: Any
) -> OcrResponse:
    if lines is not None:
        overrides["lines"] = lines
    return OcrResponse(
        schema="ocr-v1",
        model="m",
        reader=reader,
        identity_sha256=hashlib.sha256(reader.encode()).hexdigest(),
        results=(ocr_result(**overrides),),
    )


def test_a_reply_becomes_a_reading_from_the_markup_free_line_text() -> None:
    response = ocr_response("surya", lines=(ocr_line("<b>PHỞ</b>", "PHỞ"), ocr_line("BÒ")))
    parsed = reading_from_response("surya", response)
    assert isinstance(parsed, ReaderReading)
    assert parsed.lines == ("PHỞ", "BÒ") and parsed.is_complete
    assert parsed.identity_sha256 == response.identity_sha256


def test_without_lines_the_plain_text_is_split_on_newlines() -> None:
    digest = "a" * 64
    observation = OcrModelObservation(status="matched", model="ocr-model", source_sha256=digest)

    def response(text: str) -> OcrResponse:
        base = ocr_response("vlm", lines=(), text=text, plain_text=text)
        result = base.results[0].model_copy(update={"observation": observation})
        return OcrResponse(
            schema="ocr-v2",
            model=base.model,
            reader="vlm",
            identity_sha256=base.identity_sha256,
            results=(result,),
        )

    parsed = reading_from_response("vlm", response("PHỞ\nBÒ"), source_sha256=digest)
    assert isinstance(parsed, ReaderReading) and parsed.lines == ("PHỞ", "BÒ")
    empty = reading_from_response("vlm", response(""), source_sha256=digest)
    assert isinstance(empty, ReaderReading) and empty.lines == ()


@pytest.mark.parametrize(
    "flags",
    [{"complete": False}, {"truncated": True}, {"malformed_rows": 2}],
)
def test_a_clean_stop_is_required_for_a_complete_reading(flags: dict[str, Any]) -> None:
    parsed = reading_from_response("surya", ocr_response("surya", **flags))
    assert isinstance(parsed, ReaderReading) and not parsed.is_complete


def observed_ocr_response(digest: str, *, declared_identity: str = "a" * 64) -> OcrResponse:
    observation = OcrModelObservation(status="matched", model="ocr-model", source_sha256=digest)
    result = ocr_result(lines=(ocr_line("SALE"),), observation=observation)
    return OcrResponse(
        schema="ocr-v2",
        model="served-ocr",
        reader="vlm",
        identity_sha256=declared_identity,
        results=(result,),
    )


def test_matched_ocr_observation_bound_to_other_bytes_is_refused() -> None:
    digest = hashlib.sha256(b"original bytes").hexdigest()
    response = observed_ocr_response(digest)
    assert isinstance(reading_from_response("vlm", response, source_sha256=digest), ReaderReading)

    other = hashlib.sha256(b"other bytes").hexdigest()
    assert reading_from_response("vlm", response, source_sha256=other) == ReaderFailure(
        "vlm", "text_reader_identity_unverified"
    )


@pytest.mark.asyncio
async def test_reference_reader_binds_evidence_to_the_bytes_it_reads() -> None:
    original = b"reference bytes"
    digest = hashlib.sha256(original).hexdigest()

    class Reader:
        reader_id = "vlm"

        def read(self, image_bytes: bytes) -> OcrResponse:
            return observed_ocr_response(digest)

    reader = ReferenceImageTextReader([Reader()])
    assert await reader.texts(digest, original, {}) == ("SALE",)
    other = b"other reference bytes"
    with pytest.raises(ReferenceTextUnreadableError, match="vlm"):
        await reader.texts(hashlib.sha256(other).hexdigest(), other, {})


def test_observed_model_identity_deduplicates_distinct_service_declarations() -> None:
    digest = hashlib.sha256(b"original bytes").hexdigest()
    one = reading_from_response("first", observed_ocr_response(digest), source_sha256=digest)
    two = reading_from_response(
        "second", observed_ocr_response(digest, declared_identity="b" * 64), source_sha256=digest
    )
    assert isinstance(one, ReaderReading) and isinstance(two, ReaderReading)
    outcome = judge_text((present("SALE"),), (one, two), mode="strict", min_agreeing_readers=2)
    assert outcome.status == "unverified" and "text_duplicate_reader" in outcome.reason_codes


def test_a_reply_without_exactly_one_result_is_a_failure() -> None:
    base = ocr_response("surya")
    none = OcrResponse(
        schema="ocr-v1", model="m", reader="surya", identity_sha256="0" * 64, results=()
    )
    two = OcrResponse(
        schema="ocr-v1",
        model="m",
        reader="surya",
        identity_sha256="0" * 64,
        results=(ocr_result(), ocr_result(index=1)),
    )
    for response in (none, two):
        failure = reading_from_response("surya", response)
        assert failure == ReaderFailure("surya", "text_reader_incomplete")
    assert isinstance(reading_from_response("surya", base), ReaderReading)


# --- verify_text: the readers are asked (labelled test doubles, not live OCR) ------------------


class FakeReader:
    """Test double; it answers or raises and records the bytes it was given."""

    def __init__(self, reader_id: str, lines: tuple[str, ...] = (), error: Exception | None = None):
        self.reader_id = reader_id
        self._lines = lines
        self._error = error
        self.calls: list[bytes] = []

    def read(self, image_bytes: bytes) -> OcrResponse:
        self.calls.append(image_bytes)
        if self._error is not None:
            raise self._error
        return ocr_response(self.reader_id, lines=tuple(ocr_line(t) for t in self._lines))


class BarrierReader(FakeReader):
    """Both readers must be inside ``read`` at once, which sequential asking can never do."""

    def __init__(self, reader_id: str, lines: tuple[str, ...], barrier: threading.Barrier):
        super().__init__(reader_id, lines)
        self._barrier = barrier

    def read(self, image_bytes: bytes) -> OcrResponse:
        self._barrier.wait(timeout=10)
        return super().read(image_bytes)


IMAGE = b"\x89PNG-test-bytes"


def test_verify_text_asks_every_reader_and_judges() -> None:
    readers = [FakeReader("surya", ("PHO BO",)), FakeReader("paddleocr_vl", ("Phở bò",))]
    result = verify_text(
        (present("PHỞ BÒ"),), IMAGE, mode="lenient", min_agreeing_readers=2, readers=readers
    )
    assert result.status == "matched"
    assert all(reader.calls == [IMAGE] for reader in readers)


def test_verify_text_asks_the_readers_concurrently() -> None:
    barrier = threading.Barrier(2)
    readers = [BarrierReader("r1", ("A",), barrier), BarrierReader("r2", ("A",), barrier)]
    result = verify_text(
        (present("A"),), IMAGE, mode="strict", min_agreeing_readers=2, readers=readers
    )
    assert result.status == "matched"


def test_a_reader_that_raises_is_excluded_and_its_message_is_not_kept() -> None:
    boom = FakeReader("r2", error=RuntimeError("token sk-secret-value timed out"))
    result = verify_text(
        (present("A"),),
        IMAGE,
        mode="lenient",
        min_agreeing_readers=2,
        readers=[FakeReader("r1", ("A",)), boom],
    )
    assert result.status == "unverified" and "text_reader_unavailable" in result.reason_codes
    assert "sk-secret-value" not in repr(result)
    timeout = FakeReader("r2", error=TimeoutError())
    one = verify_text(
        (present("A"),),
        IMAGE,
        mode="lenient",
        min_agreeing_readers=1,
        readers=[FakeReader("r1", ("A",)), timeout],
    )
    assert one.status == "matched"


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"mode": "off"}, "text_off"),
        ({"mode": "bogus"}, "text_invalid_mode"),
        ({"min_agreeing_readers": 0}, "text_invalid_quorum"),
        ({"image": b""}, "text_invalid_image"),
        ({"image": "not bytes"}, "text_invalid_image"),
        ({"expected": ()}, "text_expected_empty"),
        ({"duplicate": True}, "text_duplicate_reader"),
    ],
)
def test_nothing_is_asked_when_the_call_is_off_or_invalid(
    kwargs: dict[str, object], code: str
) -> None:
    readers = [
        FakeReader("r1", ("A",)),
        FakeReader("r1" if kwargs.get("duplicate") else "r2", ("A",)),
    ]
    result = verify_text(
        kwargs.get("expected", (present("A"),)),  # type: ignore[arg-type]
        kwargs.get("image", IMAGE),  # type: ignore[arg-type]
        mode=kwargs.get("mode", "lenient"),  # type: ignore[arg-type]
        min_agreeing_readers=kwargs.get("min_agreeing_readers", 1),  # type: ignore[arg-type]
        readers=readers,
    )
    assert code in result.reason_codes and not result.verified
    assert all(reader.calls == [] for reader in readers)


def test_verify_text_with_no_reader_is_unverified() -> None:
    result = verify_text((present("A"),), IMAGE, mode="strict", min_agreeing_readers=1, readers=[])
    assert result.status == "unverified" and "text_quorum_not_met" in result.reason_codes


# --- the planner's excerpt (PM answer Q1; rows 12, 13) -----------------------------------------


def test_an_excerpt_that_is_verbatim_in_the_prompt_is_accepted_unchanged() -> None:
    check = extract_prompt_excerpt("a sign that says PHỞ BÒ above a bowl", "PHỞ BÒ")
    assert check.reason_code is None and check.excerpt is not None
    assert (check.excerpt.text, check.excerpt.quotes_stripped) == ("PHỞ BÒ", None)


@pytest.mark.parametrize(
    "pair",
    [('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’"), ("«", "»"), ("「", "」"), ("„", "“")],
)
def test_a_supplied_quote_pair_is_literal_bound_evidence(pair: tuple[str, str]) -> None:
    prompt = f"a sign that says {pair[0]}PHỞ BÒ{pair[1]} above a bowl"
    check = extract_prompt_excerpt(prompt, f"{pair[0]}PHỞ BÒ{pair[1]}")
    assert check.excerpt is not None
    assert (check.excerpt.text, check.excerpt.quotes_stripped) == (
        f"{pair[0]}PHỞ BÒ{pair[1]}",
        None,
    )


def test_unbound_added_quotes_are_refused_and_bound_quotes_are_preserved() -> None:
    check = extract_prompt_excerpt("a sign that says PHỞ BÒ", '"PHỞ BÒ"')
    assert check.excerpt is None and check.reason_code == "text_invalid_expected"
    inner = extract_prompt_excerpt('the sign says Ph"ở B"ò', 'Ph"ở B"ò')
    assert inner.excerpt is not None and inner.excerpt.quotes_stripped is None
    assert inner.excerpt.text == 'Ph"ở B"ò'
    # Punctuation has no independent semantic authority; an exact supplied literal remains bound.
    mismatched = extract_prompt_excerpt("sign: 'PHỞ BÒ\"", "'PHỞ BÒ\"")
    assert mismatched.excerpt is not None and mismatched.excerpt.text == "'PHỞ BÒ\""


def test_a_hallucinated_or_translated_excerpt_is_refused() -> None:
    """Rows 12 and 13."""

    assert (
        extract_prompt_excerpt("quán cà phê", "Cà phê Mộc").reason_code == "text_invalid_expected"
    )
    assert extract_prompt_excerpt("biển Cà Phê", "Coffee").reason_code == "text_invalid_expected"
    assert extract_prompt_excerpt("a sign says Cà Phê", "Cà Phê Mộc").excerpt is None


def test_only_the_empty_literal_is_empty_and_quote_characters_remain_text() -> None:
    assert extract_prompt_excerpt('say ""', "").reason_code == "text_expected_empty"
    for candidate in ("   ", '""', '" "'):
        check = extract_prompt_excerpt(f"say {candidate}", candidate)
        assert check.excerpt is not None and check.excerpt.text == candidate


def test_the_excerpt_is_compared_and_kept_in_nfc() -> None:
    prompt = unicodedata.normalize("NFD", "the sign says Phở bò")
    check = extract_prompt_excerpt(prompt, "Phở bò")
    assert check.excerpt is not None and check.excerpt.text == "Phở bò"
    assert check.excerpt.text == strict_key(check.excerpt.text)


@pytest.mark.parametrize("bad", ["A\ud800", "A\x00"])
def test_a_malformed_string_is_refused(bad: str) -> None:
    assert (
        extract_prompt_excerpt("sign says A" + bad[1:], bad).reason_code == "text_invalid_expected"
    )
    assert extract_prompt_excerpt(bad, "A").reason_code == "text_invalid_expected"


def test_outer_whitespace_must_occur_exactly_in_the_prompt() -> None:
    check = extract_prompt_excerpt("sign says PHỞ BÒ", "  PHỞ BÒ \n")
    assert check.excerpt is None and check.reason_code == "text_invalid_expected"
    bound = extract_prompt_excerpt("sign says   PHỞ BÒ \n", "  PHỞ BÒ \n")
    assert bound.excerpt is not None and bound.excerpt.text == "  PHỞ BÒ \n"


# --- T-E2d: replacement, strict multiline, bidi controls and quotes (PM pre-mortem rulings) ----


def test_a_replacement_whose_new_text_contains_the_old_text_is_not_a_violation() -> None:
    """Pre-mortem 13. An absent text is judged against the reading minus the whole-line runs of
    the present texts: ``OPEN`` inside the verified ``OPEN NOW`` is the new text, not a leftover."""

    edit = (present("OPEN NOW"), absent("OPEN"))
    for mode in ("lenient", "strict"):
        assert status(edit, "OPEN NOW", mode=mode)[0] == "matched"
        assert status(edit, "OPEN", mode=mode)[0] == "mismatch"
    assert status((present("MỞ CỬA SUỐT NGÀY"), absent("MỞ CỬA")), "MỞ CỬA SUỐT NGÀY")[0] == (
        "matched"
    )
    assert status((present("正在营业"), absent("营业")), "正在营业")[0] == "matched"


def test_the_old_text_standing_elsewhere_is_still_a_violation() -> None:
    edit = (present("OPEN NOW"), absent("OPEN"))
    for mode in ("lenient", "strict"):
        assert status(edit, "OPEN NOW", "OPEN", mode=mode) == ("mismatch", ("text_unexpected",))
        # A longer line that merely contains the old text is not the verified new text.
        assert status(edit, "OPEN NOW", "REOPEN NOW", mode=mode) == (
            "mismatch",
            ("text_unexpected",),
        )
    assert status((present("正在营业"), absent("营业")), "正在营业", "营业")[0] == "mismatch"


def test_a_new_text_inside_the_old_text_is_judged_in_the_other_direction() -> None:
    edit = (present("OPEN"), absent("OPEN NOW"))
    for mode in ("lenient", "strict"):
        assert status(edit, "OPEN", mode=mode)[0] == "matched"
        assert status(edit, "OPEN", "OPEN NOW", mode=mode)[0] == "mismatch"
        assert status(edit, "OPEN NOW", mode=mode)[0] == "mismatch"


def test_an_absent_text_with_no_covering_present_text_keeps_the_substring_rule() -> None:
    for mode in ("lenient", "strict"):
        assert status((absent("SALE"), present("OPEN")), "OPEN", "SALE 50%", mode=mode)[0] == (
            "mismatch"
        )


def test_strict_mode_reads_one_line_break_as_one_whitespace_run() -> None:
    """Pre-mortem 20: a sign drawn on two lines still carries the prompt's single space."""

    lines = ("FRESH COFFEE", "SERVED HERE")
    assert status((present("FRESH COFFEE SERVED HERE"),), *lines, mode="strict")[0] == "matched"
    assert status((present("FRESH COFFEE\nSERVED HERE"),), *lines, mode="strict")[0] == "matched"
    assert status((present("FRESH  COFFEE"),), "FRESH", "COFFEE", mode="strict")[0] == "matched"
    assert status((present("FRESH COFFEE"),), "FRESH", "COFFEE")[0] == "matched"


def test_strict_mode_still_requires_exact_text_around_the_line_break() -> None:
    assert status((present("FRESHCOFFEE"),), "FRESH", "COFFEE", mode="strict")[0] == "mismatch"
    assert status((present("FRESH COFFEE"),), "FRESH  COFFEE", mode="strict")[0] == "mismatch"
    assert status((present("FRESH COFFEE"),), "fresh", "COFFEE", mode="strict")[0] == "mismatch"
    assert status((present("FRESH COFFEE"),), "FRESH", "SALE", "COFFEE", mode="strict")[0] == (
        "mismatch"
    )


def test_a_removed_text_is_seen_across_a_line_break_in_strict_mode() -> None:
    assert status((absent("FRESH COFFEE"),), "FRESH", "COFFEE", mode="strict")[0] == "mismatch"
    assert status((absent("FRESH COFFEE"),), "FRESH", "TEA", mode="strict")[0] == "matched"


BIDI_CONTROLS = [chr(code) for code in (*range(0x202A, 0x202F), *range(0x2066, 0x206A))]


@pytest.mark.parametrize("mark", BIDI_CONTROLS)
def test_a_bidi_override_or_isolate_in_an_expected_text_is_refused(mark: str) -> None:
    """Pre-mortem 2: the audit log would show another order than the string holds."""

    text = f"A{mark}B"
    assert extract_prompt_excerpt(f"sign says {text}", text).reason_code == "text_invalid_expected"
    for mode in ("lenient", "strict"):
        for kind in (present, absent):
            assert status((kind(text),), "AB", mode=mode) == (
                "unverified",
                ("text_invalid_expected",),
            )


def test_other_format_characters_follow_the_existing_keys_in_each_mode() -> None:
    """Zero-width characters are folded away in lenient mode and kept in strict mode."""

    for mark in ("​", "‍", "﻿", "‎", "‏", "­"):
        text = f"A{mark}B"
        assert extract_prompt_excerpt(f"sign says {text}", text).reason_code is None
        assert status((present(text),), "AB")[0] == "matched"
        assert status((present(text),), "AB", mode="strict")[0] == "mismatch"
        assert status((present(text),), text, mode="strict")[0] == "matched"


@pytest.mark.parametrize(
    "candidate",
    [
        "\"OPEN'",
        '"OPEN',
        'OPEN"',
        '“MỞ CỬA"',
        "“营业中」",
        "『大売出し」",
        "'OPEN",
        "OPEN'",
        "＂OPEN＇",
    ],
)
def test_asymmetric_quotes_are_literal_when_exactly_bound(candidate: str) -> None:
    """Quote shape never changes a literal supplied by the model/user."""

    check = extract_prompt_excerpt(f"the sign says {candidate}", candidate)
    assert check.excerpt is not None and check.excerpt.text == candidate


@pytest.mark.parametrize("pair", [("＂", "＂"), ("＇", "＇")])
def test_full_width_quote_pairs_are_preserved(pair: tuple[str, str]) -> None:
    candidate = f"{pair[0]}营业中{pair[1]}"
    check = extract_prompt_excerpt(f"招牌写着{candidate}", candidate)
    assert check.excerpt is not None
    assert (check.excerpt.text, check.excerpt.quotes_stripped) == (candidate, None)


def test_inner_quotes_stay_literal_and_are_recorded() -> None:
    """All supplied delimiters are part of the bound literal."""

    english = extract_prompt_excerpt(
        "a shirt that said \"DON'T 'PANIC' NOW\"", "\"DON'T 'PANIC' NOW\""
    )
    assert english.excerpt is not None
    assert english.excerpt.text == "\"DON'T 'PANIC' NOW\""
    assert english.excerpt.quotes_stripped is None
    assert english.excerpt.inner_quotes == ('"', "'")
    chinese = extract_prompt_excerpt("标语写着“争创‘一流’企业”", "“争创‘一流’企业”")
    assert chinese.excerpt is not None and chinese.excerpt.text == "“争创‘一流’企业”"
    assert chinese.excerpt.inner_quotes == ("‘", "’", "“", "”")
    plain = extract_prompt_excerpt("sign says OPEN", "OPEN")
    assert plain.excerpt is not None and plain.excerpt.inner_quotes == ()


def test_vietnamese_accent_placement_and_stroke_d_in_each_mode() -> None:
    """Pre-mortem 7: strict is exact NFC (old and new tone placement differ), lenient folds both."""

    old, new = "hoà bình", "hòa bình"
    assert status((present(old),), new, mode="strict")[0] == "mismatch"
    assert status((present(old),), old, mode="strict")[0] == "matched"
    assert status((present(old),), new)[0] == "matched"
    assert status((present("ĐỔI CHỮ"),), "ĐỔI CHỮ", mode="strict")[0] == "matched"
    assert status((present("ĐỔI CHỮ"),), "đổi chữ", mode="strict")[0] == "mismatch"
    assert status((present("ĐỔI CHỮ"),), "doi chu")[0] == "matched"


def examples(count: int) -> int:
    """``count`` under the default ``ci`` profile, scaled by a wider loaded profile."""

    loaded: int = settings().max_examples
    base: int = settings.get_profile("ci").max_examples
    return max(count, count * loaded // base)


# --- properties (decision 130) ----------------------------------------------------------------

TEXTS = st.text(max_size=24)
SHORT = st.sampled_from(
    ["A", "B", "a", "Á", "Đ", "d", "-", " ", "ǅ", "ß", "İ", "ＰＨ", "​", "ở", "ở"]
)
SMALL_TEXTS = st.lists(SHORT, max_size=6).map("".join)


@settings(max_examples=examples(200))
@given(TEXTS)
def test_property_the_lenient_key_is_idempotent(text: str) -> None:
    assert lenient_key(lenient_key(text)) == lenient_key(text)


@settings(max_examples=examples(200))
@given(TEXTS, st.sampled_from(["NFC", "NFD", "NFKC", "NFKD"]))
def test_property_the_lenient_key_ignores_the_prior_normalisation_form(
    text: str, form: Form
) -> None:
    assert lenient_key(unicodedata.normalize(form, text)) == lenient_key(text)


@settings(max_examples=examples(200))
@given(TEXTS, st.sampled_from(["NFC", "NFD"]))
def test_property_a_strict_match_is_always_a_lenient_match(text: str, form: Form) -> None:
    other = unicodedata.normalize(form, text)
    assert strict_key(other) == strict_key(text)
    assert lenient_key(other) == lenient_key(text)


@settings(max_examples=examples(200))
@given(TEXTS)
def test_property_the_lenient_key_holds_no_dropped_character(text: str) -> None:
    for char in lenient_key(text):
        category = unicodedata.category(char)
        assert not char.isspace() and category != "Cf" and category[0] not in "ZP"


@pytest.mark.parametrize("letter", ["đ", "ø", "ł", "ħ", "ƶ", "ƀ", "ɨ", "ᵽ", "ꞥ"])
def test_a_letter_named_with_a_modifier_reads_as_its_named_base_not_by_a_letter_table(
    letter: str,
) -> None:
    """Item 16: the contract says Unicode data decides; the same rule serves every such letter."""

    name, separator, _ = unicodedata.name(letter).partition(" WITH ")
    assert separator
    base = unicodedata.lookup(name)
    assert unicodedata.decomposition(letter) == ""
    assert lenient_key(letter) == lenient_key(base) == base.casefold()
    assert strict_key(letter) != strict_key(base)
    assert status((present(letter),), base)[0] == "matched"
    assert status((present(letter),), base, mode="strict")[0] == "mismatch"


@pytest.mark.parametrize("letter", ["ð", "þ", "æ", "ə", "ı", "ʃ"])
def test_a_letter_unicode_does_not_name_as_a_modified_base_is_a_different_letter(
    letter: str,
) -> None:
    assert " WITH " not in unicodedata.name(letter)
    for ascii_letter in "abcdefghijklmnopqrstuvwxyz":
        assert lenient_key(letter) != ascii_letter
        assert status((present(letter),), ascii_letter)[0] == "mismatch"


@settings(max_examples=examples(300))
@given(st.characters(categories=["L"]))
def test_property_a_lenient_letter_never_leaves_its_script_or_gains_a_mark(letter: str) -> None:
    """Fold invariant: the key stays in the letter's script and never invents a mark."""

    assume(unicodedata.normalize("NFKC", letter) == letter)
    key = lenient_key(letter)
    assert {_script_word(char) for char in key} <= _script_words(letter)


@settings(max_examples=examples(300))
@given(st.characters(categories=["L"]), st.characters(categories=["L"]))
def test_property_letters_of_two_scripts_never_share_a_lenient_key(first: str, second: str) -> None:
    """Fold invariant: no homoglyph of another script is folded into the same key."""

    assume(unicodedata.normalize("NFKC", first) == first)
    assume(unicodedata.normalize("NFKC", second) == second)
    if _script_words(first).isdisjoint(_script_words(second)):
        assert lenient_key(first) != lenient_key(second)


def _script_word(char: str) -> str:
    """The first word of a character's Unicode name, the script name for a letter."""

    return unicodedata.name(char, "").split(" ", 1)[0]


def _script_words(letter: str) -> set[str]:
    """The script words of a letter's case-folded form (``Ↄ`` folds to a Latin letter)."""

    return {_script_word(char) for char in letter.casefold()}


Outcome = st.sampled_from(["match", "mismatch", "failed", "truncated"])


def reading_for(index: int, outcome: str) -> ReaderReading | ReaderFailure:
    name = f"r{index}"
    if outcome == "failed":
        return ReaderFailure(name)
    return reading(
        name, "A" if outcome in ("match", "truncated") else "B", truncated=outcome == "truncated"
    )


@settings(max_examples=examples(200))
@given(st.lists(Outcome, max_size=6), st.integers(1, 7), st.sampled_from(["lenient", "strict"]))
def test_property_a_pass_needs_a_quorum_of_complete_matching_readers(
    outcomes: list[str], k: int, mode: str
) -> None:
    readings = [reading_for(i, o) for i, o in enumerate(outcomes)]
    result = judge((present("A"),), readings, mode=mode, k=k)
    matching = outcomes.count("match")
    assert (result.status == "matched") == (matching >= k)
    assert result.agreeing_readers == matching
    if result.status == "matched":
        assert result.verified and result.label is None


@settings(max_examples=examples(200))
@given(st.lists(Outcome, max_size=6), st.integers(1, 7), st.integers(1, 7))
def test_property_a_pass_is_monotone_in_the_quorum(
    outcomes: list[str], low: int, high: int
) -> None:
    low, high = sorted((low, high))
    readings = [reading_for(i, o) for i, o in enumerate(outcomes)]
    at_high = judge((present("A"),), readings, k=high).status
    at_low = judge((present("A"),), readings, k=low).status
    if at_high == "matched":
        assert at_low == "matched"
    if at_low != "matched":
        assert at_high != "matched"


@settings(max_examples=examples(200))
@given(
    st.lists(SMALL_TEXTS, min_size=1, max_size=3),
    st.lists(SMALL_TEXTS, max_size=4),
    st.sampled_from(["lenient", "strict"]),
)
def test_property_a_pass_has_a_reading_that_equals_the_expected_text(
    expected_parts: list[str], lines: list[str], mode: str
) -> None:
    expected = "\n".join(expected_parts)
    result = judge((present(expected),), [reading("r1", *lines)], mode=mode)
    if result.status == "matched":
        key = lenient_key if mode == "lenient" else strict_key
        joiner = "" if mode == "lenient" else "\n"
        runs = {
            joiner.join(key(line) for line in lines[i:j])
            for i in range(len(lines))
            for j in range(i + 1, len(lines) + 1)
        }
        # T-E2d: in strict mode a line break stands for one whitespace run, so compare with every
        # whitespace run read as one space (the lenient joiner drops spacing and needs none).
        if mode == "strict":
            assert re.sub(r"\s+", " ", key(expected)) in {re.sub(r"\s+", " ", run) for run in runs}
        else:
            assert key(expected) in runs


@settings(max_examples=examples(60))
@given(
    st.text(alphabet=st.characters(whitelist_categories=("Lu", "Ll")), min_size=1, max_size=8),
    st.text(alphabet=st.characters(whitelist_categories=("Lu", "Ll")), min_size=1, max_size=8),
)
def test_property_a_prompt_space_matches_any_line_break_between_the_same_words(
    first: str, second: str
) -> None:
    assert status((present(f"{first} {second}"),), first, second, mode="strict")[0] == "matched"
    assert status((present(f"{first}{second}"),), first, second, mode="strict")[0] == "mismatch"


@settings(max_examples=examples(200))
@given(TEXTS, TEXTS, TEXTS)
def test_property_an_accepted_excerpt_is_a_substring_of_the_prompt(
    before: str, excerpt: str, after: str
) -> None:
    prompt = before + excerpt + after
    check = extract_prompt_excerpt(prompt, excerpt)
    if check.excerpt is not None:
        assert check.reason_code is None
        assert check.excerpt.text in strict_key(prompt)
        assert check.excerpt.text == strict_key(excerpt) and check.excerpt.text
