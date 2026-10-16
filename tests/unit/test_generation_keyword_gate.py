"""Surface gate of open-vocabulary generation keywords (R3-VOCAB-WIDEN, decision 235).

Invariant under test (``generation_keyword_gate``): a text is admitted only when it holds
no negation, exclusion or zero-quantity cue (whole tokens, after NFKC, case, confusable
and diacritic folding), no control or invisible character, no image noun, index, numeral
or deixis, is NFKC-stable, within its bound, and uses exactly one admitted script.
"""

from __future__ import annotations

import re
import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import auto_reference_safety as old_safety
from image_correction.generation_keyword_gate import (
    _ENGLISH_NEGATION,
    _FOREIGN_PLAIN,
    _LIFTABLE_CUES,
    _ZERO_WORDS,
    COMPATIBILITY_FORM,
    CONTROL_CHARACTER,
    DEIXIS,
    EMPTY_TEXT,
    IMAGE_REFERENCE,
    NEGATION_CUE,
    NEVER_LIFTED_REASONS,
    NUMERAL,
    SCRIPT_MIXED,
    SCRIPT_UNSUPPORTED,
    SUBJECT_CHARACTER,
    TEXT_TOO_LONG,
    ZERO_QUANTITY,
    CueWaiver,
    KeywordGate,
    _unfoldable_latin,
    denial_cue_spans,
    denial_cues,
    denial_refusal,
    generation_subject_is_safe,
    generation_subject_refusal,
    keyword_refusal,
    skeleton_text,
)
from image_correction.knowledge_auto_bundles import AutoBundleError, normalize_ingress_text
from image_correction.reviewed_ledger import (
    _ABSENCE_TAINT,
    _NEGATION_MARKERS,
    _UNSUPPORTED_DENIAL,
)
from image_correction.reviewed_ledger import _fold as reviewed_fold

LATIN = KeywordGate(max_characters=128, scripts=frozenset({"latin"}))
BOTH = KeywordGate(max_characters=128, scripts=frozenset({"latin", "han"}))


def refusal(text: str, gate: KeywordGate = LATIN) -> str | None:
    return keyword_refusal((text,), normalize_ingress_text(text, field="keyword"), gate)


@pytest.mark.parametrize(
    "text",
    [
        "golden retriever",
        "red sports car",
        "Hoan Kiem Lake",
        "astronaut",
        "woman with umbrella",
        "police officer on a motorbike",
        "Hồ Hoàn Kiếm",
        "con chó",
        "áo dài đỏ",
        "một con mèo",
        "Saint-Germain jersey",
        "O'Connor",
        "a bright red car",
        "notebook",
        "nonstick pan",
        "snowy mountain",
        "chó và mèo",
        "cà phê sữa đá",
    ],
)
def test_ordinary_open_vocabulary_text_is_admitted(text: str) -> None:
    assert refusal(text) is None, text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("no hat", NEGATION_CUE),
        ("dog without leash", NEGATION_CUE),
        ("NOT red", NEGATION_CUE),
        ("don't", NEGATION_CUE),
        ("don\N{RIGHT SINGLE QUOTATION MARK}t", NEGATION_CUE),
        ("dont", NEGATION_CUE),
        # Decision 282g: no suffix rule; "sugar-free" holds the whole word "free".
        ("sleeveless shirt", None),
        ("stainless steel kettle", None),
        ("wireless earbuds", None),
        ("removable lid", None),
        ("sugar-free cake", NEGATION_CUE),
        ("lacking wheels", NEGATION_CUE),
        ("except bananas", NEGATION_CUE),
        ("w/o lid", NEGATION_CUE),
        ("anything other than red", NEGATION_CUE),
        ("zero dogs", ZERO_QUANTITY),
        ("0 cars", ZERO_QUANTITY),
        ("\N{FULLWIDTH DIGIT ZERO} cars", ZERO_QUANTITY),
        ("none", ZERO_QUANTITY),
        ("nothing", ZERO_QUANTITY),
        ("không mũ", NEGATION_CUE),
        ("khong mu", NEGATION_CUE),
        ("chưa có", NEGATION_CUE),
        ("trừ rượu", NEGATION_CUE),
        ("tru ruou", NEGATION_CUE),
        ("perro sin sombrero", NEGATION_CUE),
        ("hund ohne hut", NEGATION_CUE),
        ("chien sans chapeau", NEGATION_CUE),
        ("cane senza cappello", NEGATION_CUE),
        ("não", NEGATION_CUE),
        ("nö hat", NEGATION_CUE),
        # A confusable spelling of a cue is still the cue (the denial check runs first).
        ("n\N{CYRILLIC SMALL LETTER O} hat", NEGATION_CUE),
    ],
)
def test_denial_cues_refuse_on_word_boundaries(text: str, expected: str | None) -> None:
    assert refusal(text) == expected, text


@pytest.mark.parametrize(
    "text", ["bright", "nothingness", "knot", "snow", "anode", "canto", "zeronic", "nonstick"]
)
def test_cues_match_whole_tokens_never_substrings(text: str) -> None:
    assert denial_cue_spans(text) == (), text


def test_cue_offsets_name_the_whole_cue_token() -> None:
    assert denial_cue_spans("a dog, no hat") == ((7, 9),)
    # "bright" is not "right": only the whole token "right" is deixis.
    assert refusal("bright red car") is None
    assert refusal("bright right") == DEIXIS


def test_marked_vietnamese_syllables_match_exactly_and_plain_ones_by_skeleton() -> None:
    # "chó" (dog) is not the cue "chớ"; "gà" (chicken) is not the Indonesian "ga".
    assert denial_cue_spans("con chó") == ()
    assert denial_cue_spans("con gà") == ()
    assert denial_cue_spans("chớ") == ((0, 3),)
    # Unaccented Vietnamese is ambiguous and fails closed (documented over-refusal).
    assert denial_cue_spans("con cho") == ((4, 7),)
    # R3-GATE-NOFAMILY (decision 385), old: "nơ đỏ" refused. Now the closed list of real
    # words ("nơ", "nô", "nốt", "nó", "nở", "nổ", "nợ") is no "no" cue; any other marked
    # spelling of the core negators ("nỗ") still refuses.
    assert refusal("nơ đỏ") is None
    assert refusal("nỗ lực") == NEGATION_CUE


def test_invisible_characters_cannot_hide_or_split_a_cue() -> None:
    for joiner in (
        "\N{ZERO WIDTH NON-JOINER}",
        "\N{ZERO WIDTH JOINER}",
        "\N{WORD JOINER}",
        "\N{SOFT HYPHEN}",
        "\N{ZERO WIDTH NO-BREAK SPACE}",
        "\N{COMBINING GRAPHEME JOINER}",
        "\N{VARIATION SELECTOR-16}",
    ):
        assert denial_cue_spans(f"n{joiner}o hat"), repr(joiner)
        assert denial_cue_spans(f"red{joiner}without wheels"), repr(joiner)
        assert refusal(f"red{joiner}car") == CONTROL_CHARACTER
    for blank in (
        "\N{BRAILLE PATTERN BLANK}",
        "\N{HANGUL FILLER}",
        "\N{HALFWIDTH HANGUL FILLER}",
    ):
        assert denial_cue_spans(f"red{blank}without{blank}wheels")
    braille = "red car\N{BRAILLE PATTERN BLANK}"
    assert keyword_refusal((braille,), "red car", LATIN) == CONTROL_CHARACTER


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("cat\u0007", CONTROL_CHARACTER),
        ("x²", COMPATIBILITY_FORM),
        (
            "\N{FULLWIDTH LATIN SMALL LETTER C}"
            "\N{FULLWIDTH LATIN SMALL LETTER A}"
            "\N{FULLWIDTH LATIN SMALL LETTER T}",
            COMPATIBILITY_FORM,
        ),
        ("a cute \N{CYRILLIC SMALL LETTER ES}\N{CYRILLIC SMALL LETTER A}t", SCRIPT_MIXED),
        (
            "\N{CYRILLIC SMALL LETTER KA}\N{CYRILLIC SMALL LETTER O}\N{CYRILLIC SMALL LETTER TE}",
            SCRIPT_UNSUPPORTED,
        ),
        ("熊猫", SCRIPT_UNSUPPORTED),
        ("---", SCRIPT_UNSUPPORTED),
        ("reference image", IMAGE_REFERENCE),
        ("photo frame", IMAGE_REFERENCE),
        ("secondimage", IMAGE_REFERENCE),
        ("ảnh mèo", IMAGE_REFERENCE),
        ("dog #2", IMAGE_REFERENCE),
        ("bicycle on the left", DEIXIS),
        ("it", DEIXIS),
        ("that one", DEIXIS),
        ("con mèo này", DEIXIS),
        ("Boeing 747", NUMERAL),
        ("dog ٣", NUMERAL),
    ],
)
def test_structural_and_reference_rules_make_the_query_unsupported(
    text: str, expected: str
) -> None:
    assert refusal(text) == expected, text


@pytest.mark.parametrize("character", [chr(0xE000), chr(0xF0000), chr(0x0378), chr(0xD800)])
def test_private_use_unassigned_and_surrogate_spans_are_refused(character: str) -> None:
    # The ingress normalizer refuses these too; the gate reads the raw span itself.
    raw = f"golden retriever {character}"
    assert keyword_refusal((raw,), "golden retriever", LATIN) == CONTROL_CHARACTER
    assert generation_subject_refusal(raw) == SUBJECT_CHARACTER


def test_han_is_admitted_only_when_configured_and_its_cues_refuse() -> None:
    assert refusal("熊猫", BOTH) is None
    assert refusal("没有熊猫", BOTH) == NEGATION_CUE
    assert refusal("零只猫", BOTH) == ZERO_QUANTITY
    assert refusal("猫的照片", BOTH) == IMAGE_REFERENCE
    # F2: kana and Hangul are HAN-family letters; with no cue list they rely on the planner
    # ledger (residual R-F2). Not configured, HAN stays unsupported.
    assert refusal("ねこ", BOTH) is None and refusal("고양이", BOTH) is None
    assert refusal("ねこ", LATIN) == SCRIPT_UNSUPPORTED
    assert refusal("cat 猫", BOTH) == SCRIPT_MIXED


def test_the_configured_length_bound_applies_to_the_normalized_query() -> None:
    tight = KeywordGate(max_characters=8, scripts=frozenset({"latin"}))
    assert refusal("sea lion", tight) is None
    assert refusal("sea lions", tight) == TEXT_TOO_LONG
    # The capital sharp S folds to two characters; the folded length is measured.
    assert refusal("ẞ" * 4, tight) is None
    assert refusal("ẞ" * 5, tight) == TEXT_TOO_LONG
    assert keyword_refusal(("   ",), "   ", LATIN) == EMPTY_TEXT


@pytest.mark.parametrize(
    ("max_characters", "scripts", "message"),
    [
        (0, frozenset({"latin"}), "positive integer"),
        (True, frozenset({"latin"}), "positive integer"),
        (8, frozenset(), "non-empty"),
        (8, {"latin"}, "non-empty frozenset"),
        (8, frozenset({"cherokee"}), "admitted keyword scripts"),
        (8, frozenset({"LATIN"}), "admitted keyword scripts"),
    ],
)
def test_the_gate_refuses_invalid_limits(
    max_characters: object, scripts: object, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        KeywordGate(max_characters=max_characters, scripts=scripts)  # type: ignore[arg-type]


def test_keyword_refusal_refuses_non_string_inputs() -> None:
    with pytest.raises(TypeError):
        keyword_refusal("cat", "cat", LATIN)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        keyword_refusal((b"cat",), "cat", LATIN)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        denial_cue_spans(b"no")  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("subject", "expected"),
    [
        ("golden retriever", None),
        ("Hồ Hoàn Kiếm", None),
        ("Saint-Germain jersey", None),
        ("O\N{RIGHT SINGLE QUOTATION MARK}Connor", None),
        ("Dr. O'Connor", SUBJECT_CHARACTER),
        ("hat 2", SUBJECT_CHARACTER),
        ("the <image1>", SUBJECT_CHARACTER),
        ("image", IMAGE_REFERENCE),
        ("no hat", NEGATION_CUE),
        ("a" * 256, None),
        ("a" * 257, TEXT_TOO_LONG),
        # The editor bound applies to the subject as sent: NFC composition (258 code
        # points become 129) never lets an over-long subject through.
        ("e\N{COMBINING ACUTE ACCENT}" * 129, TEXT_TOO_LONG),
        ("   ", EMPTY_TEXT),
        (None, EMPTY_TEXT),
        ("cat\N{ZERO WIDTH JOINER}", SUBJECT_CHARACTER),
    ],
)
def test_the_roster_subject_gate(subject: object, expected: str | None) -> None:
    assert generation_subject_refusal(subject) == expected
    assert generation_subject_is_safe(subject) is (expected is None)


# Alignment with the reviewed-ledger lexicon: every whole-word cue it recognizes is a cue
# here. Its glued privative forms ("sugarfree", "sleeveless") are suffix rules that decision
# 282g removed from generation prose, where the planner's typing decides; a tags, JSON or
# XML prompt still unions the reviewed scope (``generation_negative_scope``).

_REVIEWED_SAMPLES = " ".join(
    (
        "no not without never none nor neither don't isnt arent wasnt werent dont doesnt",
        "didnt wont cant couldnt shouldnt wouldnt havent hasnt hadnt mustnt neednt aint",
        "không khong chẳng chưa đừng chớ chả lack lacking absent absence except excluding",
        "avoid prohibited forbidden omit omitted deny denied cannot unable non sans instead",
        "rather minus devoid missing ban banned bans banning nil thiếu vắng nothing nobody",
        "nowhere zero negative negatives negation neg exclusion exclusions unwanted undesired",
        "remove removes removed removing removal free less",
    )
).split()
_REVIEWED_PATTERNS = (_NEGATION_MARKERS, _UNSUPPORTED_DENIAL, _ABSENCE_TAINT)


@pytest.mark.parametrize("word", _REVIEWED_SAMPLES)
def test_every_reviewed_lexicon_cue_is_a_gate_cue(word: str) -> None:
    view = reviewed_fold(word)
    assert any(pattern.search(view) for pattern in _REVIEWED_PATTERNS), word
    assert denial_cue_spans(word), word
    assert denial_refusal(f"red {word} car") is not None


@pytest.mark.parametrize("text", ["没有", "不", "无", "缺", "除", "w/o", "w/out", "free of"])
def test_reviewed_multi_character_cues_are_gate_cues(text: str) -> None:
    assert denial_cue_spans(text), text


_LETTERS = st.text(alphabet=st.sampled_from("abcdefghiklmnorstuwy'"), min_size=1, max_size=12)


@given(_LETTERS)
def test_a_word_the_reviewed_lexicon_matches_is_always_a_gate_cue_property(word: str) -> None:
    if re.fullmatch(r"[a-z]+(?:'[a-z]+)?", word) is None:
        return
    view = reviewed_fold(word)
    # Decision 282g (review F-4) leaves the reviewed lexicon's stem rules ("lackluster") and
    # glued privative forms ("sleeveless") to the ledger: those match as listed words only.
    if _REVIEWED_STEM.fullmatch(view) or re.fullmatch(r"[a-z']+(?:free|less)", view):
        assert bool(denial_cue_spans(word)) == (view.replace("'", "") in _LISTED_WORDS), word
    elif any(pattern.fullmatch(view) for pattern in _REVIEWED_PATTERNS):
        assert denial_cue_spans(word), word


_REVIEWED_STEM = re.compile(r"(?:lack|absen|except|exclud|avoid|prohibit|forbid|omit)[a-z']*")
# Every ASCII word cue of the gate (contractions are matched without the apostrophe too).
_LISTED_WORDS = _ENGLISH_NEGATION | _LIFTABLE_CUES | _ZERO_WORDS | _FOREIGN_PLAIN
_FOREIGN_REASON = "core negator, privative or exceptive word of a covered language"
_ASCII_NEVER = (
    _ENGLISH_NEGATION | _ZERO_WORDS | (_FOREIGN_PLAIN & NEVER_LIFTED_REASONS[_FOREIGN_REASON])
)


@pytest.mark.parametrize(
    ("text", "keys"),
    [
        # Review F-4: no stem rule, so a word extending a cue is no cue at all.
        ("exceptional cake", []),
        ("absentee ballot", []),
        ("lackluster lamp", []),
        ("prohibitive cost", []),
        ("omnibus avoidant forbiddenness", []),
        ("lacking wheels", ["lacking"]),
        ("avoidance zone", ["avoidance"]),
        ("an absent-minded exception", ["absent", "exception"]),
        ("removable lid", []),
        ("sleeveless shirt", []),
    ],
)
def test_cues_are_whole_words_only(text: str, keys: list[str | None]) -> None:
    assert [key for _, _, key in denial_cues(text)] == keys


@pytest.mark.parametrize(
    "text", ["exceptional cake", "absentee ballot", "lackluster", "prohibitive cost"]
)
def test_a_former_stem_word_is_admitted_without_any_ledger(text: str) -> None:
    assert refusal(text) is None
    assert generation_subject_is_safe(text)


def test_a_cat_without_a_hat_fails_closed_whatever_the_waiver() -> None:
    text = "a cat without a hat"
    assert refusal(text) == NEGATION_CUE  # no ledger waiver at all
    ((start, end, key),) = denial_cues(text)
    assert key is None  # "without" is never liftable, so no waiver can name it
    forged = CueWaiver(spans=(frozenset({(start, end)}),), words=frozenset({"without"}))
    assert keyword_refusal((text,), text, LATIN, cue_waiver=forged) == NEGATION_CUE


def test_every_never_lifted_list_has_a_reason_and_holds_only_cues() -> None:
    assert len(NEVER_LIFTED_REASONS) == 4
    for reason, words in NEVER_LIFTED_REASONS.items():
        assert reason.strip() and words, reason
        for word in words:
            cues = denial_cues(f"red {word} car")
            assert cues and all(key is None for _, _, key in cues), (reason, word)


def test_a_word_one_list_lifts_and_another_never_lifts_is_never_lifted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Labelled list double: no shipped word sits in both classes (attempt-2 mutant M1,
    # all -> any, was data-equivalent), so a conflicting entry pins the rule that a word
    # is liftable only when every list naming it agrees.
    from image_correction import generation_keyword_gate as gate

    (only,) = denial_cues("red ban car")
    assert only[2] is not None
    monkeypatch.setattr(gate, "_ACCENTED_CUES", gate._ACCENTED_CUES | {"bán"})
    monkeypatch.setattr(gate, "_ACCENTED_NEVER_LIFTED", gate._ACCENTED_NEVER_LIFTED | {"bán"})
    cues = denial_cues("red bán car")
    assert cues and all(key is None for _, _, key in cues)


_CUE_WORDS = st.sampled_from(sorted(_LISTED_WORDS))
_AFFIXES = st.text(alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz"), max_size=4)


@given(cue=_CUE_WORDS, prefix=_AFFIXES, suffix=_AFFIXES)
def test_property_an_ascii_word_is_a_cue_exactly_when_it_is_listed(
    cue: str, prefix: str, suffix: str
) -> None:
    # Review F-4: no prefix, suffix or stem rule; whole listed words only.
    word = prefix + cue + suffix
    assert not _unfoldable_latin(word)
    assert bool(denial_cues(word)) == (word in _LISTED_WORDS), word


@given(_CUE_WORDS)
def test_property_a_listed_cue_refuses_unwaived_and_lifts_only_when_liftable(cue: str) -> None:
    text = f"red {cue} car"
    assert keyword_refusal((text,), text, LATIN) in (NEGATION_CUE, ZERO_QUANTITY)
    cues = denial_cues(text)
    waiver = CueWaiver(
        spans=(frozenset((start, end) for start, end, _ in cues),),
        words=frozenset(key for _, _, key in cues if key is not None),
    )
    lifted = keyword_refusal((text,), text, LATIN, cue_waiver=waiver)
    assert (lifted is None) == (cue not in _ASCII_NEVER), cue


# Hypothesis property: no text containing a listed negation or zero cue, in any Unicode
# variant, is ever admitted.

_ENGLISH_CUES = ("no", "not", "without", "never", "none", "nor", "neither", "zero", "nothing")
_VIETNAMESE_CUES = ("không", "chẳng", "chưa", "đừng", "chớ", "chả", "trừ", "khỏi")
_NOUNS = ("cat", "red hat", "golden retriever", "lake", "astronaut", "umbrella")
_JOINERS = (
    "\N{ZERO WIDTH NON-JOINER}",
    "\N{ZERO WIDTH JOINER}",
    "\N{WORD JOINER}",
    "\N{SOFT HYPHEN}",
    "\N{ZERO WIDTH NO-BREAK SPACE}",
    "\N{ZERO WIDTH SPACE}",
)
_CONFUSABLE = {
    "o": "\N{CYRILLIC SMALL LETTER O}",
    "a": "\N{CYRILLIC SMALL LETTER A}",
    "e": "\N{CYRILLIC SMALL LETTER IE}",
    "c": "\N{CYRILLIC SMALL LETTER ES}",
    "i": "\N{CYRILLIC SMALL LETTER BYELORUSSIAN-UKRAINIAN I}",
}
_MARKS = (
    "\N{COMBINING ACUTE ACCENT}",
    "\N{COMBINING DIAERESIS}",
    "\N{COMBINING GRAVE ACCENT}",
    "\N{COMBINING TILDE}",
)


def _fullwidth(text: str) -> str:
    return "".join(chr(ord(c) - 0x21 + 0xFF01) if "!" <= c <= "~" else c for c in text)


@st.composite
def _cue_variants(draw: st.DrawFn) -> str:
    vietnamese = draw(st.booleans())
    cue = draw(st.sampled_from(_VIETNAMESE_CUES if vietnamese else _ENGLISH_CUES))
    if vietnamese and draw(st.booleans()):
        # The same cue without marks ("khong").
        cue = "".join(
            c for c in unicodedata.normalize("NFD", cue) if not unicodedata.combining(c)
        ).replace("đ", "d")
    if draw(st.booleans()):
        cue = cue.upper()
    form = draw(
        st.sampled_from(["plain", "nfd", "fullwidth", "joiner", "confusable", "mark", "ending"])
    )
    if form == "ending":
        # An apostrophe ending glued to the cue ("nothing's", "no'dog"); a3, review A1.
        apostrophe = draw(
            st.sampled_from(
                [
                    "'",
                    "\N{RIGHT SINGLE QUOTATION MARK}",
                    "\N{MODIFIER LETTER APOSTROPHE}",
                    "\N{FULLWIDTH APOSTROPHE}",
                ]
            )
        )
        cue += apostrophe + draw(st.sampled_from(["s", "re", "ll", "d", "dog"]))
    if form == "nfd":
        cue = unicodedata.normalize("NFD", cue)
    elif form == "fullwidth" and cue.isascii():
        cue = _fullwidth(cue)
    elif form == "joiner" and len(cue) > 1:
        position = draw(st.integers(min_value=1, max_value=len(cue) - 1))
        cue = cue[:position] + draw(st.sampled_from(_JOINERS)) + cue[position:]
    elif form == "confusable" and cue.isascii():
        cue = "".join(_CONFUSABLE.get(c, c) if draw(st.booleans()) else c for c in cue)
    elif form == "mark" and not vietnamese:
        position = draw(st.integers(min_value=1, max_value=len(cue)))
        cue = cue[:position] + draw(st.sampled_from(_MARKS)) + cue[position:]
    before = draw(st.sampled_from(_NOUNS))
    after = draw(st.sampled_from(_NOUNS))
    separator = draw(st.sampled_from([" ", ", ", " - ", "\n"]))
    return f"{before}{separator}{cue} {after}"


@given(_cue_variants(), st.sampled_from([LATIN, BOTH]))
def test_no_text_with_a_listed_cue_is_ever_admitted_property(text: str, gate: KeywordGate) -> None:
    assert denial_cue_spans(text), repr(text)
    normalized = normalize_ingress_text(text, field="keyword")
    assert keyword_refusal((text,), normalized, gate) is not None, repr(text)
    assert not generation_subject_is_safe(text)


@pytest.mark.parametrize(
    "digit",
    [
        "0",
        "00",
        "\N{FULLWIDTH DIGIT ZERO}",
        "\N{ARABIC-INDIC DIGIT ZERO}",
        "\N{EXTENDED ARABIC-INDIC DIGIT ZERO}",
        "\N{DEVANAGARI DIGIT ZERO}",
        "\N{IDEOGRAPHIC NUMBER ZERO}",
        "零",
    ],
)
def test_a_zero_numeral_in_any_form_is_a_denial(digit: str) -> None:
    assert denial_refusal(f"{digit} cats") == ZERO_QUANTITY
    assert denial_refusal(f"cats {digit}") == ZERO_QUANTITY
    assert denial_refusal("10 cats") is None and denial_refusal("cats 101") is None


# R3-VOCAB-WIDEN a2 (review V2/V3/F3): numbering, pointing and removal cues, and Latin
# letters the skeleton cannot fold.


@pytest.mark.parametrize(
    "text",
    [
        "ko mũ",
        "chó hok",
        "cấm hút thuốc",
        "tránh xe",
        "xóa nền",
        "xoá nền",
        "xoa nen",
        "skip the hat",
        "dropped hat",
        "delete background",
        "erased sign",
        "all but one",
        "去掉帽子",
        "拿掉帽子",
        "冇帽",
    ],
)
def test_the_a2_removal_and_slang_cues_are_denials(text: str) -> None:
    assert denial_refusal(text) is not None, text
    assert denial_cue_spans(text), text


def test_plain_words_left_out_because_of_a_real_collision_stay_admitted() -> None:
    # "cam" is orange (and unmarked "cấm"); "tranh" is a painting, refused as an image noun.
    assert refusal("cam tươi") is None
    assert denial_refusal("tranh sơn dầu") is None
    assert refusal("tranh sơn dầu") == IMAGE_REFERENCE


@pytest.mark.parametrize(
    ("text", "expected", "gate"),
    [
        ("figure two", IMAGE_REFERENCE, LATIN),
        ("fig ii", IMAGE_REFERENCE, LATIN),
        ("figs", IMAGE_REFERENCE, LATIN),
        ("secondfig", IMAGE_REFERENCE, LATIN),
        ("exhibit b", IMAGE_REFERENCE, LATIN),
        ("example one", IMAGE_REFERENCE, LATIN),
        ("pho to", IMAGE_REFERENCE, LATIN),
        ("p h o t o", IMAGE_REFERENCE, LATIN),
        ("the second one", NUMERAL, LATIN),
        ("first dog", NUMERAL, LATIN),
        ("dog two", NUMERAL, LATIN),
        ("dog 2", NUMERAL, LATIN),
        ("dog number two", NUMERAL, LATIN),
        ("Henry VIII", NUMERAL, LATIN),
        ("size xl", NUMERAL, LATIN),
        ("\N{LATIN SMALL LETTER DOTLESS I}\N{LATIN SMALL LETTER DOTLESS I} dog", NUMERAL, LATIN),
        ("chó thứ hai", NUMERAL, LATIN),
        ("hai chó", NUMERAL, LATIN),
        ("the other one", DEIXIS, LATIN),
        ("last one", DEIXIS, LATIN),
        ("top dog", DEIXIS, LATIN),
        ("next dog", DEIXIS, LATIN),
        ("chó khác", DEIXIS, LATIN),
        ("khung đầu", DEIXIS, LATIN),
        ("左边的狗", DEIXIS, BOTH),
        ("上面的狗", DEIXIS, BOTH),
        ("第二只狗", NUMERAL, BOTH),
        # a3 (review A3): "几" has no numeric value, so only the ordinal marker refuses.
        ("第几只狗", NUMERAL, BOTH),
    ],
)
def test_numbering_and_pointing_words_are_refused(
    text: str, expected: str, gate: KeywordGate
) -> None:
    assert refusal(text, gate) == expected, text
    assert generation_subject_refusal(text) is not None, text


def test_the_ordinal_row_has_no_other_numeral() -> None:
    assert unicodedata.numeric("几", None) is None


# a3 (review A1): word segmentation is an allowlist. Apostrophes, their look-alikes and
# modifier letters split words on both sides, so every refusal list reads "other" in
# "other's"; the joined form ("don't") is read in addition.

_APOSTROPHE_FORMS = (
    "'",
    "\N{RIGHT SINGLE QUOTATION MARK}",
    "\N{MODIFIER LETTER APOSTROPHE}",
    "\N{FULLWIDTH APOSTROPHE}",
    "\N{MODIFIER LETTER TURNED COMMA}",
    "\N{MODIFIER LETTER VERTICAL LINE}",
)


@pytest.mark.parametrize("apostrophe", _APOSTROPHE_FORMS)
@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("that{a}s dog", DEIXIS),
        ("the other{a}s dog", DEIXIS),
        ("another{a}s hat", DEIXIS),
        ("top{a}s hat", DEIXIS),
        ("this{a}ll do", DEIXIS),
        ("the second{a}s hat", NUMERAL),
        ("two{a}s hat", NUMERAL),
        ("Henry VIII{a}s crown", NUMERAL),
        ("abbildung{a}re", IMAGE_REFERENCE),
    ],
)
def test_an_apostrophe_ending_never_hides_a_reference_word(
    template: str, expected: str, apostrophe: str
) -> None:
    text = template.format(a=apostrophe)
    # The prompt span carries the form; the normalized query itself is clean.
    assert keyword_refusal((text,), "hat", LATIN) == expected, text
    assert refusal(text) is not None, text
    assert generation_subject_refusal(text) is not None, text
    if apostrophe in "'\N{RIGHT SINGLE QUOTATION MARK}":
        assert refusal(text) == expected, text
        assert generation_subject_refusal(text) == expected, text


@pytest.mark.parametrize("apostrophe", _APOSTROPHE_FORMS)
@pytest.mark.parametrize(
    ("template", "expected"),
    [
        ("no{a}dog", NEGATION_CUE),
        ("without{a}s hat", NEGATION_CUE),
        ("never{a}d", NEGATION_CUE),
        ("ko{a}s", NEGATION_CUE),
        ("don{a}t dog", NEGATION_CUE),
        ("isn{a}t", NEGATION_CUE),
        ("nothing{a}s", ZERO_QUANTITY),
        ("nobody{a}s", ZERO_QUANTITY),
    ],
)
def test_an_apostrophe_never_hides_a_denial_cue(
    template: str, expected: str, apostrophe: str
) -> None:
    text = template.format(a=apostrophe)
    assert denial_refusal(text) == expected, text
    assert denial_cue_spans(f"A room, {text}."), text
    assert keyword_refusal((text,), "hat", LATIN) == expected, text


@pytest.mark.parametrize("text", ["O'Neill", "O\N{RIGHT SINGLE QUOTATION MARK}Neill", "cat's toy"])
def test_an_apostrophe_between_admitted_words_stays_admitted(text: str) -> None:
    assert refusal(text) is None, text


@pytest.mark.parametrize("text", ["vì sao", "Liverpool", "mixed salad", "con mèo"])
def test_marked_or_longer_words_are_not_roman_numerals(text: str) -> None:
    assert refusal(text) is None, text


@pytest.mark.parametrize(
    "letter",
    [
        "\N{LATIN SMALL LETTER ENG}",
        "\N{LATIN SMALL LETTER N WITH LONG RIGHT LEG}",
        "\N{LATIN SMALL LETTER H WITH STROKE}",
        "\N{LATIN SMALL LETTER KRA}",
        "\N{LATIN SMALL LETTER ALPHA}",
    ],
)
def test_a_latin_letter_without_an_ascii_fold_makes_cues_unprovable(letter: str) -> None:
    for text in (f"{letter}o dog", f"wit{letter}out dog", f"{letter}pple"):
        assert denial_refusal(text) == NEGATION_CUE, text
        assert denial_cue_spans(f"A room {text}."), text


@pytest.mark.parametrize("text", ["æble", "Þórr", "straße", "œuvre", "ðoor"])
def test_latin_letters_with_a_listed_fold_stay_admissible(text: str) -> None:
    assert denial_refusal(text) is None, text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Piñata", "pinata"),
        ("CAFÉ terrace", "cafe terrace"),
        ("d-o-g", "dog"),
        ("a dog", "a dog"),
        ("dög", "dog"),
        ("Æble", "aeble"),
        ("熊猫", ""),
    ],
)
def test_the_skeleton_view_folds_marks_look_alikes_and_letter_runs(
    text: str, expected: str
) -> None:
    assert skeleton_text(text) == expected


# Parity property: whatever the correction path's reference denylists refuse (number
# words, ordinals, Roman numerals, image and weak nouns, deixis, glued and joined forms,
# Vietnamese, Russian and CJK forms), the generation gate refuses too.

_OLD_WORDS = sorted(
    old_safety._NUMBER_WORDS
    | old_safety._IMAGE_NOUNS
    | old_safety._DEIXIS
    | old_safety._WEAK_NOUNS
    | old_safety._VIETNAMESE_NUMBERS
    | old_safety._RAW_IMAGE_NOUNS
    | old_safety._RAW_WEAK_NOUNS
    | old_safety._RAW_DEIXIS
    | old_safety._INDEX_MARKERS
    | {"it", "its", "they", "them", "theirs", "ii", "iv", "xii", "xxxix"}
)
_OLD_CHARACTERS = sorted(
    old_safety._CJK_IMAGE_CHARACTERS
    | old_safety._CJK_WEAK
    | old_safety._CJK_DEIXIS
    | old_safety._CJK_ORDINAL
)
_PLAIN = ("dog", "red", "lake", "con", "chó", "hat", "p", "h", "o", "t", "i", "m", "g", "e", "狗")


def _old_refuses(text: str) -> bool:
    return (
        old_safety._has_numeral(text)
        or old_safety._raw_refuses(text)
        or old_safety._skeleton_refuses(old_safety.skeleton_tokens(text))
    )


_ENDINGS = ("", *(a + e for a in _APOSTROPHE_FORMS[:4] for e in ("s", "re", "ll", "d")))


@given(
    st.lists(
        st.tuples(
            st.one_of(
                st.sampled_from(_OLD_WORDS),
                st.sampled_from(_OLD_CHARACTERS),
                st.sampled_from(_PLAIN),
            ),
            st.sampled_from(_ENDINGS),
        ),
        min_size=1,
        max_size=4,
    ),
    st.sampled_from([" ", "-", "", "'", "\N{RIGHT SINGLE QUOTATION MARK}"]),
)
def test_the_gate_refuses_everything_the_correction_denylists_refuse_property(
    words: list[tuple[str, str]], separator: str
) -> None:
    # Each word may carry an apostrophe ending in the four apostrophe forms (a3, A1).
    text = separator.join(word + ending for word, ending in words)
    if not _old_refuses(text):
        return
    assert generation_subject_refusal(text) is not None, text
    try:
        normalized = normalize_ingress_text(text, field="keyword")
    except AutoBundleError:
        return
    assert keyword_refusal((text,), normalized, BOTH) is not None, text


_CYRILLIC = KeywordGate(max_characters=128, scripts=frozenset({"latin", "han", "cyrillic"}))


@pytest.mark.parametrize("word", _OLD_WORDS)
def test_every_word_a_correction_denylist_refuses_alone_the_gate_refuses(word: str) -> None:
    # Explore-profile finding of attempt 2: the Russian raw-view image nouns passed once
    # Cyrillic keywords were admitted. The property samples; this pins every listed word.
    if not _old_refuses(word):
        return
    assert generation_subject_refusal(word) is not None, word


@pytest.mark.parametrize(
    "word",
    ["Изображение", "изображениями", "картинке", "фотографию", "рисунком", "ФОТО"],
)
def test_russian_image_nouns_refuse_in_every_case_form(word: str) -> None:
    assert generation_subject_refusal(word) == IMAGE_REFERENCE
    normalized = normalize_ingress_text(word, field="keyword")
    assert keyword_refusal((word,), normalized, _CYRILLIC) == IMAGE_REFERENCE
    # A Russian content word stays admitted (no over-refusal of the whole script).
    assert keyword_refusal(("кошка",), "кошка", _CYRILLIC) is None
