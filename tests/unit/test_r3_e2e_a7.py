"""a7 regressions: the licence-sign category invariant (a6 review F-B), parenthesis forms (N-1)
and the Cherokee digit (N-2). Synthetic records and labelled replay doubles only; no network.

Invariant under test (scripts/r3_e2e/collect_references.py, is_licence_sign): a character of
category Me, Co, Cn or Cs, a So character outside NEUTRAL_SYMBOLS, any non-number character of the
Enclosed Alphanumerics blocks, a circled or squared Sm operator or a combining Mn overlay is a
licence sign; every text view of every non-rights field is refused when it contains one, however
it is composed, before any normalisation can drop it. Expected data comes from the interpreter's
own Unicode database (unicodedata.unidata_version), so a newer Python re-runs the sweep.
"""

from __future__ import annotations

import re
import socket
import unicodedata
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from test_r3_e2e_a4 import documented_page
from test_r3_e2e_a5 import (
    CFG,
    LICENCE_SYMBOLS,
    OWN_TEXT,
    SEPARATOR_CHARS,
    commons_admits,
    openverse_admits,
    view_refused,
)
from test_r3_e2e_collector import ReplayClient, prompts

from scripts.r3_e2e import collect_references as c


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("No live transport in a7 tests")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(c.OfficialClient, "_exchange", forbidden)


def code_points(*categories: str) -> list[int]:
    return [cp for cp in range(0x110000) if unicodedata.category(chr(cp)) in categories]


def every_nth(points: Any, step: int) -> list[int]:
    return [cp for index, cp in enumerate(points) if index % step == 0]


CODES = sorted(OWN_TEXT)
ME_POINTS = code_points("Me")
SO_POINTS = code_points("So")
CO_POINTS = code_points("Co")
CN_SAMPLE = every_nth((cp for cp in range(0x110000) if unicodedata.category(chr(cp)) == "Cn"), 997)
# Bases a combining enclosing mark can turn into a sign: copyright (C, c, reversed c), NC ($),
# ND (=), sound recording (P) and CC0 (0).
SIGN_BASES = ["C", "c", "$", "=", "P", "0", chr(0x2184)]
NEUTRAL_PINNED = {0x00B0: "DEGREE SIGN", 0x2116: "NUMERO SIGN"}
ENCLOSED_BLOCKS = ((0x2460, 0x24FF), (0x1F100, 0x1F1FF))
# Enclosed letter alphabets: first code point is the letter "a" (or "A") of 26 consecutive ones.
ENCLOSED_STYLES = {
    "circled capital": 0x24B6,
    "circled small": 0x24D0,
    "parenthesized small": 0x249C,
    "parenthesized capital": 0x1F110,
    "squared": 0x1F130,
    "negative circled": 0x1F150,
    "negative squared": 0x1F170,
    "regional indicator": 0x1F1E6,
}
ELEMENT_WORDS = ["nc", "nd", "by", "sa", "by-nc", "sa nd"]


def styled(word: str, style: str) -> str:
    return "".join(
        chr(ENCLOSED_STYLES[style] + ord(ch) - ord("a")) if ch.isalpha() else ch for ch in word
    )


def around(code: str, form: str) -> list[str]:
    return [f"{OWN_TEXT[code]} {form}", f"{form} {OWN_TEXT[code]}"]


def refused_in_both(code: str, form: str) -> bool:
    return all(
        not commons_admits(code, "Basenji. " + text)
        and not openverse_admits(code, "Basenji " + text)
        for text in around(code, form)
    )


def test_unicode_data_version_is_recorded() -> None:
    # The sweeps below are only as complete as the interpreter's UCD; the handoff records it.
    assert unicodedata.unidata_version.count(".") == 2


# F-B: combining enclosing marks (Me) turn any base into a sign.
def test_me_marks_are_the_ucd_enclosing_marks() -> None:
    assert len(ME_POINTS) >= 13
    assert {0x20DD, 0x20DE, 0x20DF, 0x20E0, 0x20E2, 0x20E3, 0x20E4} <= set(ME_POINTS)
    assert all(c.is_licence_sign(chr(cp)) for cp in ME_POINTS)


@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize("mark", ME_POINTS)
def test_every_me_mark_on_every_base_refuses(code: str, mark: int) -> None:
    for base in SIGN_BASES:
        assert refused_in_both(code, base + chr(mark)), (hex(mark), base)
    assert refused_in_both(code, "$" + chr(mark) + chr(0x0338)), hex(mark)


@pytest.mark.parametrize(
    "form",
    [
        "$" + chr(0x20E0),
        "=" + chr(0x20DD),
        "C" + chr(0x20DD),
        chr(0x2184) + chr(0x20DD),
        chr(0x1F15D) + chr(0x1F153),
    ],
)
def test_composed_sign_refuses_before_fetch(tmp_path: Any, form: str) -> None:
    page = documented_page("CC-BY-4.0")
    page["imageinfo"][0]["extmetadata"]["ImageDescription"] = {"value": f"CC BY 4.0 {form}"}
    client = ReplayClient(records=[page])
    report = c.collect(tmp_path, CFG, prompts(), client)
    assert report["total_images"] == 0 and client.downloads == 0
    assert report["rejections"][0]["reason"] == "multiple_license_claims"


# Combining overlays (Mn) and circled or squared operators (Sm) are signs without Me or So.
OVERLAYS = [cp for cp in code_points("Mn") if unicodedata.name(chr(cp), "").endswith("OVERLAY")]
ENCLOSED_OPERATORS = [
    cp
    for cp in code_points("Sm")
    if re.search(r"\b(?:CIRCLED|SQUARED)\b", unicodedata.name(chr(cp), ""))
]


def test_overlay_and_operator_sets_are_the_ucd_sets() -> None:
    assert {0x0338, 0x20D2, 0x20E5} <= set(OVERLAYS)
    assert {0x229C, 0x2295, 0x22A1} <= set(ENCLOSED_OPERATORS)
    assert all(c.is_licence_sign(chr(cp)) for cp in OVERLAYS + ENCLOSED_OPERATORS)
    # Ordinary relations and accents are not signs (yield controls).
    assert not any(c.is_licence_sign(ch) for ch in ("=", "$", "+", chr(0x2260), chr(0x0301)))


@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize("overlay", OVERLAYS)
def test_overlay_on_every_base_refuses(code: str, overlay: int) -> None:
    for base in ("C", "c", "$", "=", "P", "0"):
        assert refused_in_both(code, base + chr(overlay)), (hex(overlay), base)


@pytest.mark.parametrize("code", CODES)
def test_enclosed_operators_refuse(code: str) -> None:
    for cp in ENCLOSED_OPERATORS:
        assert all(view_refused(text, code) for text in around(code, chr(cp))), hex(cp)
    assert refused_in_both(code, chr(0x229C))


# F-B: So characters as a class (the reviewer's 17 points are a pinned subset).
def test_every_so_outside_the_allowlist_refuses_in_both_positions() -> None:
    leaks = []
    for cp in SO_POINTS:
        if cp in c.NEUTRAL_SYMBOLS:
            continue
        form = chr(cp)
        if not all(view_refused(text) for text in around("CC-BY-4.0", form)):
            leaks.append(hex(cp))
    assert leaks == []


@pytest.mark.parametrize("code", CODES)
def test_sampled_so_characters_refuse_in_both_sources(code: str) -> None:
    sample = every_nth([cp for cp in SO_POINTS if cp not in c.NEUTRAL_SYMBOLS], 41)
    sample += [*LICENCE_SYMBOLS, 0x00A9, 0x00AE, 0x2122, 0x2103, 0x33C4, 0x2642, 0x2605, 0x1F44D]
    for cp in sample:
        assert refused_in_both(code, chr(cp)), hex(cp)


def test_pinned_licence_symbols_are_signs_by_rule() -> None:
    assert all(c.is_licence_sign(chr(cp)) for cp in LICENCE_SYMBOLS)


# Enclosed Alphanumerics blocks: letters, regional indicators and keycaps.
def block_points() -> list[int]:
    return [cp for low, high in ENCLOSED_BLOCKS for cp in range(low, high + 1)]


def test_every_non_number_in_the_enclosed_blocks_refuses() -> None:
    leaks = [
        hex(cp)
        for cp in block_points()
        if unicodedata.category(chr(cp)) != "No" and not view_refused(f"CC BY 4.0 {chr(cp)}")
    ]
    assert leaks == []


def test_circled_numbers_are_numbers_not_signs() -> None:
    # Circled zeros are the exception (a7 residual): they fold to the digit 0 and are signs.
    numbers = [
        cp
        for cp in block_points()
        if unicodedata.category(chr(cp)) == "No" and unicodedata.numeric(chr(cp), None) != 0
    ]
    assert numbers and not any(c.is_licence_sign(chr(cp)) for cp in numbers)
    assert commons_admits("CC-BY-4.0", "Basenji " + chr(0x2460))


def test_enclosed_styles_are_consecutive_ucd_letters() -> None:
    for style, first in ENCLOSED_STYLES.items():
        for offset in range(26):
            name = unicodedata.name(chr(first + offset))
            assert "LETTER" in name and name.endswith(chr(ord("A") + offset).upper()), (style, name)
            assert unicodedata.category(chr(first + offset)) == "So"
    letters = {
        cp for cp in block_points() if re.search(r"LETTER [A-Z]$", unicodedata.name(chr(cp), ""))
    }
    covered = {first + offset for first in ENCLOSED_STYLES.values() for offset in range(26)}
    assert covered <= letters
    assert all(c.is_licence_sign(chr(cp)) for cp in letters)


@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize("style", sorted(ENCLOSED_STYLES))
def test_enclosed_letter_spellings_of_element_codes_refuse(code: str, style: str) -> None:
    for word in ELEMENT_WORDS:
        form = styled(word, style)
        assert refused_in_both(code, form), (style, word)
        # Mixed with plain letters, so the element run only exists after mapping to ASCII.
        assert refused_in_both(code, word[0].upper() + styled(word[1:], style)), (style, word)
        assert refused_in_both(code, styled(word[:1], style) + word[1:]), (style, word)


def test_allowlist_cannot_override_the_enclosed_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    letters = {cp: "test" for cp in block_points() if unicodedata.category(chr(cp)) == "So"}
    monkeypatch.setattr(c, "NEUTRAL_SYMBOLS", dict(letters))
    monkeypatch.setattr(c, "SIGN_TABLE", c.SignTable())
    for cp in (0x24B6, 0x1F15D, 0x1F1F3, 0x1F170):
        assert c.is_licence_sign(chr(cp)) and view_refused(f"CC BY 4.0 {chr(cp)}")


def test_allowlist_is_the_only_lever_for_other_so(monkeypatch: pytest.MonkeyPatch) -> None:
    trademark = chr(0x2122)
    assert not commons_admits("CC-BY-4.0", f"Basenji {trademark}")
    monkeypatch.setattr(c, "NEUTRAL_SYMBOLS", {0x2122: "test only"})
    monkeypatch.setattr(c, "SIGN_TABLE", c.SignTable())
    assert not c.is_licence_sign(trademark)
    assert commons_admits("CC-BY-4.0", f"Basenji {trademark}")


# Private use, unassigned and surrogate code points.
def test_private_use_refuses() -> None:
    assert len(CO_POINTS) > 137000
    assert all(c.is_licence_sign(chr(cp)) for cp in CO_POINTS)
    bmp = [cp for cp in CO_POINTS if cp <= 0xFFFF]
    assert [hex(cp) for cp in bmp if not view_refused(f"CC BY 4.0 {chr(cp)}")] == []


@pytest.mark.parametrize("code", CODES)
def test_private_use_unassigned_and_surrogates_refuse_in_both_sources(code: str) -> None:
    samples = [0xE000, 0xF8FF, 0xF0000, 0xFFFFD, 0x100000, 0x10FFFD]  # Co
    samples += [0x0378, 0xFFFF, 0xFFFE, 0x10FFFF, 0x2FFFE, *every_nth(CN_SAMPLE, 8)]  # Cn
    samples += [0xD800, 0xDC00, 0xDFFF]  # Cs (unpaired)
    for cp in samples:
        assert refused_in_both(code, chr(cp)), hex(cp)


def test_unassigned_code_points_refuse_across_all_planes() -> None:
    assert CN_SAMPLE
    assert [hex(cp) for cp in CN_SAMPLE if not view_refused(f"CC BY 4.0 {chr(cp)}")] == []


# Folding order (reviewer mutant RM1): the sign must be seen before NFKC rewrites it.
@pytest.mark.parametrize("cp", [0x24B8, 0x24D2, 0x1F12B, 0x1F132, 0x1F152, 0x1F172, 0x20DD])
def test_signs_are_set_before_normalisation(cp: int) -> None:
    assert c.SIGN_MARK in c.fold("x" + chr(cp))
    assert c.fold(chr(cp), isolate_symbols=True) == c.SIGN_MARK


# Allowlist: every entry is pinned with its UCD name, a reason, and is admitted.
def test_neutral_symbol_allowlist_is_pinned_and_reasoned() -> None:
    assert set(c.NEUTRAL_SYMBOLS) == set(NEUTRAL_PINNED)
    for cp, name in NEUTRAL_PINNED.items():
        assert unicodedata.name(chr(cp)) == name
        assert unicodedata.category(chr(cp)) == "So"
        reason = c.NEUTRAL_SYMBOLS[cp]
        assert isinstance(reason, str) and len(reason.split()) >= 3
        assert not any(low <= cp <= high for low, high in ENCLOSED_BLOCKS)
        assert not c.is_licence_sign(chr(cp))


NEUTRAL_TEXTS = [
    "Basenji at 25" + chr(0xB0) + "C in Nairobi",
    "Camera at 52" + chr(0xB0) + "31' N",
    "Photo " + chr(0x2116) + " 3 of the series",
    "Basenji " + chr(0x2116) + "3",
]


@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize("text", NEUTRAL_TEXTS)
def test_allowlisted_symbols_are_admitted_in_both_sources(code: str, text: str) -> None:
    assert commons_admits(code, text) and openverse_admits(code, text)
    own = OWN_TEXT[code]
    assert commons_admits(code, f"{text} {own}") and openverse_admits(code, f"{own} {text}")


# Yield controls: realistic own-work text in other scripts stays admitted (Cf, Mn and Mc are
# not signs, and the sign class only covers symbols). The non-ASCII strings are multilingual
# fixtures kept verbatim (CLAUDE.md section 1); they are the only non-ASCII bytes in this file.
REALISTIC = [
    "Own work. A basenji dog resting on a wooden porch in Nairobi, Kenya, 2019.",
    "Cafe" + chr(0x0301) + " near the old town",
    "Фотография собаки",
    "Ελληνικά: Σκύλος",
    "犬の写真 (photo of a dog)",
    "A" + chr(0xA0) + "dog on a lead",
    "non" + chr(0x2011) + "breaking hyphen",
    "कुत्ता",
    "كلب في الحديقة",
    "Chó trên bãi cỏ",
    "Basenji " + chr(0x2116) + " 3 at 25" + chr(0xB0) + "C",
]


@pytest.mark.parametrize("code", CODES)
@pytest.mark.parametrize("text", REALISTIC)
def test_realistic_own_work_text_is_admitted(code: str, text: str) -> None:
    assert commons_admits(code, text), text
    assert openverse_admits(code, text), text
    own = OWN_TEXT[code]
    assert commons_admits(code, f"{text}. {own}"), text
    assert openverse_admits(code, f"{text}. {own}"), text


# Known over-refusals of realistic symbols (yield only; fail closed). Each is refused on purpose.
OVER_REFUSED_SYMBOLS = {
    "male sign": chr(0x2642),
    "female sign": chr(0x2640),
    "registered sign": chr(0xAE),
    "trade mark sign": chr(0x2122),
    "degree celsius": chr(0x2103),
    "square kg": chr(0x338F),
    "parenthesized ideograph stock": chr(0x3231),
    "black star": chr(0x2605),
    "eighth note": chr(0x266A),
    "check mark": chr(0x2713),
    "thumbs up": chr(0x1F44D),
    "keycap one": "1" + chr(0xFE0F) + chr(0x20E3),
    "flag of Kenya": chr(0x1F1F0) + chr(0x1F1EA),
    "copyright sign": chr(0xA9),
}


@pytest.mark.parametrize("label", sorted(OVER_REFUSED_SYMBOLS))
def test_known_over_refused_symbols(label: str) -> None:
    assert not commons_admits("CC-BY-4.0", "Basenji " + OVER_REFUSED_SYMBOLS[label])
    assert not openverse_admits("CC-BY-4.0", "Basenji " + OVER_REFUSED_SYMBOLS[label])


# N-1: copyleft letter forms and any bracket shape around c, reversed c or open o.
C_FORMS = ["c", "C", chr(0x2184), chr(0x2183), chr(0x0254), chr(0x0186), chr(0x0441)]
BRACKET_PAIRS = [
    ("(", ")"),
    ("[", "]"),
    ("{", "}"),
    (chr(0xFF08), chr(0xFF09)),
    (chr(0x2768), chr(0x2769)),
    (chr(0x27E8), chr(0x27E9)),
    (chr(0xAB), chr(0xBB)),
]
PAREN_FORMS = [
    f"{opening}{gap}{letter}{gap}{closing}"
    for opening, closing in BRACKET_PAIRS
    for letter in C_FORMS
    for gap in ("", " ")
]


@pytest.mark.parametrize("code", CODES)
def test_bracketed_c_forms_refuse(code: str) -> None:
    assert len(PAREN_FORMS) == 98
    for form in PAREN_FORMS:
        assert refused_in_both(code, form), form


def test_bracket_class_covers_the_ucd() -> None:
    # Any bracket category on either side (a7 F-C residual), so one class covers all four.
    brackets = re.compile(f"[{c.BRACKETS}]")
    assert [
        hex(cp) for cp in code_points("Ps", "Pi", "Pe", "Pf") if not brackets.match(chr(cp))
    ] == []


def test_bracket_letters_without_a_bracket_are_admitted() -> None:
    # Controls: a lone c-shaped letter, or c inside a longer word in brackets, is not a sign.
    for text in (
        "Basenji c",
        "Basenji (cats)",
        "Basenji [abc]",
        "ordinary " + chr(0x0254) + " sound",
    ):
        assert commons_admits("CC-BY-4.0", text), text


# N-2: reviewer mutant RM3 (the Cherokee digit four). "CC BY 2.0" followed by a Cherokee "4.0".
@pytest.mark.parametrize("digit_four", [chr(0x13CE)])
def test_cherokee_digit_makes_a_foreign_version(digit_four: str) -> None:
    assert c.CONFUSABLES[0x13CE] == "4"
    text = f"CC BY 2.0 {digit_four}.0"
    assert not commons_admits("CC-BY-2.0", "Basenji. " + text)
    assert not openverse_admits("CC-BY-2.0", "Basenji " + text)
    assert commons_admits("CC-BY-2.0", "Basenji. CC BY 2.0")


# Normalisation closure over the whole category invariant: no ordinary character decomposes into
# a sign (other than the Mn overlays that canonical decomposition of relations such as the
# not-equal sign contains, which are dropped as combining marks and are no sign on their own).
def test_no_codepoint_normalises_into_a_licence_sign() -> None:
    leaks = []
    for cp in range(0x110000):
        ch = chr(cp)
        if not unicodedata.decomposition(ch) or c.is_licence_sign(ch):
            continue
        for form in ("NFKC", "NFKD"):
            if any(
                c.is_licence_sign(part) and unicodedata.category(part) != "Mn"
                for part in unicodedata.normalize(form, ch)
            ):
                leaks.append(hex(cp))
    assert leaks == []


# Property: the invariant over arbitrary sign characters, combinations and spellings.
SIGN_CHARS = st.characters(categories=("Me", "Co", "Cn", "So")).filter(
    lambda ch: ord(ch) not in NEUTRAL_PINNED
)
SEPARATORS = st.text(
    st.characters(categories=("Zs", "Pd", "Po", "Ps", "Pe")).filter(lambda ch: ch != "&"),
    max_size=2,
)


@settings(max_examples=300, derandomize=True, database=None, deadline=None)
@given(st.sampled_from(CODES), SIGN_CHARS, SEPARATORS, st.booleans())
def test_property_any_sign_character_beside_the_own_licence_refuses(
    code: str, sign: str, separator: str, before: bool
) -> None:
    own = OWN_TEXT[code]
    text = f"{sign}{separator}{own}" if before else f"{own}{separator}{sign}"
    assert not commons_admits(code, "Basenji. " + text), text
    assert not openverse_admits(code, "Basenji " + text), text


@settings(max_examples=300, derandomize=True, database=None, deadline=None)
@given(
    st.sampled_from(CODES),
    st.sampled_from(SIGN_BASES),
    st.sampled_from(ME_POINTS + OVERLAYS),
    st.text(SEPARATOR_CHARS.filter(lambda ch: ch != "&"), max_size=2),
    st.booleans(),
)
def test_property_base_plus_combining_mark_beside_the_own_licence_refuses(
    code: str, base: str, mark: int, separator: str, before: bool
) -> None:
    form = base + chr(mark)
    own = OWN_TEXT[code]
    text = f"{form}{separator}{own}" if before else f"{own}{separator}{form}"
    assert not commons_admits(code, "Basenji. " + text), text
    assert not openverse_admits(code, "Basenji " + text), text


@settings(max_examples=300, derandomize=True, database=None, deadline=None)
@given(
    st.sampled_from(CODES),
    st.sampled_from(sorted(ENCLOSED_STYLES)),
    st.sampled_from(ELEMENT_WORDS),
    st.text(SEPARATOR_CHARS.filter(lambda ch: ch != "&"), max_size=2),
    st.booleans(),
)
def test_property_enclosed_letter_element_codes_refuse(
    code: str, style: str, word: str, separator: str, before: bool
) -> None:
    form = styled(word, style)
    own = OWN_TEXT[code]
    text = f"{form}{separator}{own}" if before else f"{own}{separator}{form}"
    assert not commons_admits(code, "Basenji. " + text), text
    assert not openverse_admits(code, "Basenji " + text), text


@settings(max_examples=200, derandomize=True, database=None, deadline=None)
@given(
    st.sampled_from(CODES),
    st.sampled_from(PAREN_FORMS),
    st.text(SEPARATOR_CHARS.filter(lambda ch: ch != "&"), max_size=2),
)
def test_property_bracketed_c_forms_refuse(code: str, form: str, separator: str) -> None:
    text = f"{OWN_TEXT[code]}{separator}{form}"
    assert not commons_admits(code, "Basenji. " + text), text
    assert not openverse_admits(code, "Basenji " + text), text
