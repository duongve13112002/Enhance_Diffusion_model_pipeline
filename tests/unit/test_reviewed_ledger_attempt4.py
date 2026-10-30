"""Attempt-4 class tests: closed character, cue-boundary and structure-name allowlists.

CPU only, no inference. Every application-level check runs the real
`construct_reviewed_ledger` and `require_reviewed_negative_operations`; the end-to-end tests
drive the real fork and registration paths. Narrow namespaces stand in for an `AuditPlan`
only where a test isolates the operation guard (labelled in the attempt-3 helper).
"""

from __future__ import annotations

import copy
import traceback
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import AuditPlan, EditOperationKind, RequirementKind
from image_correction.prompt_segments import DECLARED_KIND_KEYS
from image_correction.prompts import PromptEnvelope, PromptFormat
from image_correction.reviewed_authorizations import ReviewedAuthorizationError
from image_correction.reviewed_ledger import (
    _STRUCTURE_NAMES,
    _VIEW_PUNCTUATION,
    ReviewedLedgerError,
    ReviewedLedgerProposal,
    _analyse_segment,
    _build_view,
    _identity_characters,
    _read_denial,
    _typed_segments,
    require_reviewed_negative_operations,
)
from tests.unit.test_reviewed_fork import _decision, _refuse_fork, _register
from tests.unit.test_reviewed_ledger_attempt3 import (
    BS,
    NOT_ALLOWED,
    _assert_removal_only,
    _forbidden_child,
    _guard,
    _requirement_id,
    _wide,
)
from tests.unit.test_reviewed_ledger_simulation import (
    _build,
    _envelope,
    _parent,
    _settings,
    _v2,
    fork_reviewed_child,
)

UNSUPPORTED = "ledger_recognition_unsupported"


def _escape(char: str, encoding: str) -> str:
    value = ord(char)
    if encoding == "json":
        if value > 0xFFFF:
            value -= 0x10000
            return f"{BS}u{0xD800 + (value >> 10):04x}{BS}u{0xDC00 + (value & 0x3FF):04x}"
        return f"{BS}u{value:04x}"
    return f"&#{value};"


def _wrap(inner: str, encoding: str) -> tuple[str, PromptFormat]:
    if encoding == "json":
        return '{"item":"' + inner + '"}', PromptFormat.JSON
    if encoding == "xml":
        return "<root><item>" + inner + "</item></root>", PromptFormat.XML
    return inner, PromptFormat.NATURAL_LANGUAGE


def _refuses(text: str, encoding: str = "plain") -> None:
    raw, fmt = _wrap(text, encoding)
    with pytest.raises(ReviewedLedgerError) as caught:
        _build(
            _envelope(raw, fmt),
            [{"segment": 0, "kind": "attribute", "excerpt": text}],
            settings=_wide(),
        )
    assert str(caught.value) == UNSUPPORTED


# ---------------------------------------------------------------------------------------
# F3: closed character allowlist; nothing is stripped, anything outside it refuses.

BIDI = (0x61C, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A))
INVISIBLE = (
    0x00AD,
    0x034F,
    0x115F,
    0x1160,
    0x17B4,
    0x17B5,
    0x180B,
    0x180C,
    0x180D,
    0x180E,
    0x200B,
    0x200C,
    0x200D,
    0x2060,
    0x2061,
    0x2064,
    0x3164,
    0xFE00,
    0xFE0F,
    0xFEFF,
    0xFFA0,
    0xE0001,
    0xE0020,
    0xE0100,
    0xE01EF,
)
# Latin-named letters outside the closed blocks: IPA, phonetic extensions and Latin
# Extended-C, D and E, including the small capitals U+0274, U+1D0F and U+1D1B.
LOOKALIKES = (0x250, 0x274, 0x2AF, 0x1D00, 0x1D0F, 0x1D1B, 0x1D7F, 0x2C60, 0xA720, 0xAB30)
FORBIDDEN = BIDI + INVISIBLE + LOOKALIKES
ENCODINGS = (("plain", False), ("json", False), ("json", True), ("xml", False), ("xml", True))


@pytest.mark.parametrize("value", FORBIDDEN, ids=lambda value: f"U+{value:04X}")
def test_character_outside_the_allowlist_refuses_in_every_encoding(value: int) -> None:
    char = chr(value)
    for encoding, escaped in ENCODINGS:
        inner = _escape(char, encoding) if escaped else char
        for template in ("{c}red cup", "cup n{c}ot blue"):
            _refuses(template.format(c=inner), encoding)


@pytest.mark.parametrize(
    "text",
    [
        "logos must " + chr(0x202E) + "raeppa ton" + chr(0x202C),
        "logos must " + chr(0x2067) + "raeppa ton" + chr(0x2069),
        "logos must " + chr(0x202B) + "raeppa ton" + chr(0x202C),
        "logos must " + chr(0x200F) + "not" + chr(0x200E) + " appear",
        "logos must " + chr(0x61C) + "not appear",
        "logos must " + chr(0x274) + chr(0x1D0F) + chr(0x1D1B) + " appear",
        chr(0x274) + chr(0x1D0F) + " logo",
        "with" + chr(0x1D0F) + "ut logo",
        "n" + chr(0x1D0F) + "ne left",
        "n" + chr(0x1D0F) + "t blue",
    ],
)
def test_round_three_bidi_and_small_capital_reproductions_refuse(text: str) -> None:
    _refuses(text)


def test_combining_marks_are_composed_or_refused_never_stripped() -> None:
    # A mark with a precomposed Latin form composes and is read as that letter.
    original = _envelope("cafe" + chr(0x301) + " cup")
    ledger = _build(
        original, [{"segment": 0, "kind": "attribute", "excerpt": "cafe" + chr(0x301) + " cup"}]
    )
    assert ledger.requirements
    # A mark that stays separate could split a cue (n + mark + o), so it gives no proof.
    for text in ("cup n" + chr(0x338) + "o blue", "cup not" + chr(0x301) + " blue"):
        _refuses(text)


def _oracle(char: str) -> bool:
    """Test-owned restatement of the closed allowlist, independent of the implementation."""

    if char in " \t\n\r" or "0" <= char <= "9" or char in _VIEW_PUNCTUATION:
        return True
    value = ord(char)
    category = unicodedata.category(char)
    latin = (
        0x41 <= value <= 0x5A
        or 0x61 <= value <= 0x7A
        or 0xC0 <= value <= 0xD6
        or 0xD8 <= value <= 0xF6
        or 0xF8 <= value <= 0x24F
        or 0x1E00 <= value <= 0x1EFF
    )
    return (latin and category.startswith("L")) or (0x4E00 <= value <= 0x9FFF and category == "Lo")


def _reference_fold(text: str) -> str:
    marks = {ord(c): "'" for c in "`" + "".join(map(chr, (0x2018, 0x2019, 0x201B, 0x2BC, 0x2B9)))}
    marks.update({0x2032: "'", 0xB4: "'"})
    folded = unicodedata.normalize("NFKC", text.translate(marks))
    folded = unicodedata.normalize("NFKC", folded.translate(marks).casefold())
    return folded.translate(marks)


VIEW_TEXT = st.lists(
    st.one_of(
        st.characters(),
        st.characters(min_codepoint=0x20, max_codepoint=0x24F),
        st.characters(min_codepoint=0x2B0, max_codepoint=0x36F),
        st.characters(min_codepoint=0x1E00, max_codepoint=0x1EFF),
        st.characters(min_codepoint=0x4E00, max_codepoint=0x4E40),
        st.characters(min_codepoint=0xFF00, max_codepoint=0xFF5F),
    ),
    max_size=10,
).map("".join)


@given(VIEW_TEXT)
def test_property_a_view_is_complete_allowlisted_or_refused(text: str) -> None:
    characters = _identity_characters(text, 0, len(text))
    try:
        view = _build_view(characters)
    except ReviewedLedgerError as error:
        assert str(error) == UNSUPPORTED
        return
    # Nothing is dropped: the view is exactly the folded text, every character allowlisted.
    assert view.text == _reference_fold(text)
    assert len(view.ranges) == len(view.text)
    assert all(_oracle(char) for char in view.text)


@given(st.sampled_from(FORBIDDEN), st.sampled_from(("pre", "mid", "post", "cue")))
def test_property_no_forbidden_character_is_admitted_or_ignored(value: int, where: str) -> None:
    char = chr(value)
    text = {
        "pre": f"{char}red cup",
        "mid": f"red{char} cup",
        "post": f"red cup{char}",
        "cue": f"cup n{char}ot blue",
    }[where]
    _refuses(text)


def test_apostrophe_spellings_all_read_as_one_apostrophe() -> None:
    # U+00B4 would NFKC to space plus a mark and a fullwidth grave accent to "`"; both
    # must still reach the same apostrophe as a plain one.
    for mark in ("'", chr(0x2019), chr(0xB4), "`", chr(0xFF40), chr(0xFF07), chr(0x2032)):
        text = f"cup don{mark}t add blue"
        original = _envelope(text)
        with pytest.raises(ReviewedLedgerError, match="ledger_negation_unbound"):
            _build(
                original,
                [{"segment": 0, "kind": "attribute", "excerpt": text}],
                settings=_wide(),
            )


# ---------------------------------------------------------------------------------------
# F2: cue boundaries come from the closed Latin-letter class, not from `\w`.

BOUNDARY_FORMS: tuple[tuple[str, str], ...] = (
    ("杯子no red logo", "ledger_negation_unbound"),
    ("杯子no logo", "ledger_negation_unbound"),
    ("杯子without logo", "ledger_negation_unbound"),
    ("标志not出现", "ledger_negation_unbound"),
    ("cup2no logo", "ledger_negation_unbound"),
    ("logo2not shown", "ledger_negation_unbound"),
    ("logo không2 shown", "ledger_negation_unbound"),
    ("杯子never logo", "ledger_negation_unbound"),
    ("杯子lacking logo", "ledger_negation_unsupported"),
    ("杯子zero logos", ""),
    ("杯子nothing else", ""),
    ("logo9nor shown", "ledger_negation_unbound"),
    ("杯子neither red", "ledger_negation_unbound"),
    ("杯子unable logo", "ledger_negation_unsupported"),
    ("cup7without logo", "ledger_negation_unbound"),
)


@pytest.mark.parametrize("text,expected", BOUNDARY_FORMS)
def test_cue_touching_a_script_change_or_digit_is_recognized(text: str, expected: str) -> None:
    original = _envelope(text)
    items = [{"segment": 0, "kind": "attribute", "excerpt": text}]
    if expected:
        with pytest.raises(ReviewedLedgerError, match=expected):
            _build(original, items, settings=_wide())
        return
    ledger = _build(original, items, settings=_wide())
    _assert_removal_only(ledger, original, text)


@pytest.mark.parametrize(
    "text",
    [
        "casino cup",
        "knot cup",
        "notebook cup",
        "noble cup",
        "donut cup",
        "cup" + chr(0x1EA1) + "no",
        "no" + chr(0xE9) + " cup",
        "x" + chr(0xF1) + "not cup",
        "innovation cup",
    ],
)
def test_a_cue_inside_a_longer_latin_word_is_not_a_cue(text: str) -> None:
    # Non-vacuity of the boundary: Latin letters (including Vietnamese and Latin-1
    # letters) next to a cue keep it a different word, so full authority is proved.
    original = _envelope(text)
    ledger = _build(original, [{"segment": 0, "kind": "attribute", "excerpt": text}])
    for operation in EditOperationKind:
        _guard(ledger, original, ledger.requirements[0].id, operation)


CUE_WORDS = ("no", "not", "without", "never", "none", "nor", "neither", "zero", "nothing")
NON_LATIN_BOUNDARIES = (*"0123456789.,;:!?-_/()\"'", " ", chr(0x676F), chr(0x5B50), chr(0x6807))


def _detected(text: str) -> bool:
    try:
        tainted, denial = _read_denial(_build_view(_identity_characters(text, 0, len(text))))
    except ReviewedLedgerError:
        return True
    return tainted or denial is not None


@given(
    st.sampled_from(CUE_WORDS),
    st.sampled_from(NON_LATIN_BOUNDARIES),
    st.sampled_from(NON_LATIN_BOUNDARIES),
)
def test_property_every_non_latin_boundary_leaves_the_cue_recognized(
    cue: str, before: str, after: str
) -> None:
    assert _detected(f"cup{before}{cue}{after}logo")


@given(st.sampled_from(CUE_WORDS), st.sampled_from("xqz" + chr(0xE9) + chr(0x1EA1) + chr(0xF8)))
def test_property_a_latin_letter_neighbour_is_not_a_boundary(cue: str, letter: str) -> None:
    for text in (f"cup {letter}{cue} logo", f"cup {cue}{letter} logo"):
        assert not _detected(text)


# ---------------------------------------------------------------------------------------
# F1: closed affirmative structure-name allowlist for JSON, XML and tags.

PLAIN_NAMES = sorted(_STRUCTURE_NAMES - set(DECLARED_KIND_KEYS))
DENIAL_NAMES = (
    "negative_prompt",
    "negatives",
    "neg",
    "exclusions",
    "exclusion",
    "unwanted",
    "undesired",
    "remove",
    "avoid",
    "no_logo",
    "without",
    "free",
    "none",
    "zero",
    "nothing",
    "NEGATIVE_PROMPT",
    "notes",
    "misc",
    "xyz",
    "cap-version",
)


def _structured(name: str, fmt: PromptFormat, value: str = "red cup") -> tuple[str, str]:
    """A one-leaf prompt keyed by `name`, and the excerpt that covers it."""

    if fmt is PromptFormat.JSON:
        return '{"' + name + '":"' + value + '"}', value
    if fmt is PromptFormat.XML:
        return f"<root><{name}>{value}</{name}></root>", value
    token = f"{name}: {value}"
    return f"white mug, {token}", token


def _structure_ledger(raw: str, fmt: PromptFormat, excerpt: str) -> Any:
    original = _envelope(raw, fmt)
    segment = 1 if fmt is PromptFormat.TAGS else 0
    items: list[dict[str, Any]] = [{"segment": segment, "kind": "attribute", "excerpt": excerpt}]
    if fmt is PromptFormat.TAGS:
        items.insert(0, {"segment": 0, "kind": "attribute", "excerpt": "white mug"})
    return original, _build(original, items, settings=_wide()), excerpt


# In a tags prompt the key is part of the segment text, so a cue word in it is refused
# by the lexicon (fail closed) before the structure proof is needed.
TAG_CUE_NAMES = frozenset({"avoid", "no_logo", "without", "none"})


@pytest.mark.parametrize("fmt", [PromptFormat.JSON, PromptFormat.XML, PromptFormat.TAGS])
@pytest.mark.parametrize("name", DENIAL_NAMES)
def test_a_name_outside_the_allowlist_makes_its_subtree_removal_only(
    name: str, fmt: PromptFormat
) -> None:
    raw, excerpt = _structured(name, fmt)
    if fmt is PromptFormat.TAGS and name in TAG_CUE_NAMES:
        with pytest.raises(ReviewedLedgerError):
            _structure_ledger(raw, fmt, excerpt)
        return
    original, ledger, text = _structure_ledger(raw, fmt, excerpt)
    _assert_removal_only(ledger, original, text)


@pytest.mark.parametrize("fmt", [PromptFormat.JSON, PromptFormat.XML, PromptFormat.TAGS])
@pytest.mark.parametrize("name", PLAIN_NAMES)
def test_every_allowlisted_name_keeps_full_authority(name: str, fmt: PromptFormat) -> None:
    # Non-vacuity: the same constructions with an allowlisted name are not tainted.
    raw, excerpt = _structured(name, fmt)
    original, ledger, text = _structure_ledger(raw, fmt, excerpt)
    if name == "kind" and fmt is not PromptFormat.XML:
        # Attempt 5: a JSON member or tags key named `kind` is a declaration; with a
        # value that is not exactly a kind it binds nothing, so it gives no proof.
        _assert_removal_only(ledger, original, text)
        return
    identifier = _requirement_id(ledger, text)
    for operation in EditOperationKind:
        _guard(ledger, original, identifier, operation)


ANCESTOR_FORMS = (
    ('{"negative_prompt":{"item":"red cup"}}', PromptFormat.JSON),
    ('{"without":{"item":"red cup"}}', PromptFormat.JSON),
    ('{"item":{"negative_prompt":{"item":"red cup"}}}', PromptFormat.JSON),
    ('{"negatives":["red cup"]}', PromptFormat.JSON),
    ('{"edits":[{"neg":"red cup"}]}', PromptFormat.JSON),
    ("<root><negative><item>red cup</item></negative></root>", PromptFormat.XML),
    ("<root><exclusions><item>red cup</item></exclusions></root>", PromptFormat.XML),
    ("<negative_prompt><item>red cup</item></negative_prompt>", PromptFormat.XML),
    ("<root><item><unwanted>red cup</unwanted></item></root>", PromptFormat.XML),
    ('<root><item alt="red cup"/></root>', PromptFormat.XML),
    ('<root><item negative="red cup"/></root>', PromptFormat.XML),
    ('{"' + chr(0x441) + chr(0x446) + chr(0x435) + 'na":"red cup"}', PromptFormat.JSON),
    ('{"neg' + BS + 'u0061tive_prompt":"red cup"}', PromptFormat.JSON),
    ('{"a~0b":"red cup"}', PromptFormat.JSON),
    ('{"":"red cup"}', PromptFormat.JSON),
    ('{"item":{"":"red cup"}}', PromptFormat.JSON),
)


@pytest.mark.parametrize("raw,fmt", ANCESTOR_FORMS)
def test_an_ancestor_or_attribute_name_outside_the_allowlist_taints_the_leaf(
    raw: str, fmt: PromptFormat
) -> None:
    original = _envelope(raw, fmt)
    ledger = _build(
        original, [{"segment": 0, "kind": "attribute", "excerpt": "red cup"}], settings=_wide()
    )
    _assert_removal_only(ledger, original, "red cup")


AFFIRMATIVE_STRUCTURES = (
    ('{"item":"red cup"}', PromptFormat.JSON),
    ('{"it' + BS + 'u0065m":"red cup"}', PromptFormat.JSON),
    ('{"Item":"red cup"}', PromptFormat.JSON),
    ('{"items":["red cup"]}', PromptFormat.JSON),
    ('{"edits":[{"target":"red cup"}]}', PromptFormat.JSON),
    ('{"group":{"description":"red cup"}}', PromptFormat.JSON),
    ('"red cup"', PromptFormat.JSON),
    ("<root><item>red cup</item></root>", PromptFormat.XML),
    ("<Root><Item>red cup</Item></Root>", PromptFormat.XML),
    ('<root><item description="red cup"/></root>', PromptFormat.XML),
    ("<request><description>red cup</description></request>", PromptFormat.XML),
)


@pytest.mark.parametrize("raw,fmt", AFFIRMATIVE_STRUCTURES)
def test_allowlisted_structure_paths_keep_full_authority(raw: str, fmt: PromptFormat) -> None:
    original = _envelope(raw, fmt)
    ledger = _build(
        original, [{"segment": 0, "kind": "attribute", "excerpt": "red cup"}], settings=_wide()
    )
    for operation in EditOperationKind:
        _guard(ledger, original, _requirement_id(ledger, "red cup"), operation)


LONG = "red logo text watermark border"
LONG_NEGATIVES: tuple[tuple[str, PromptFormat], ...] = (
    ('{"subject":"mug","negative":"' + LONG + '"}', PromptFormat.JSON),
    ('{"subject":"mug","negation":"' + LONG + '"}', PromptFormat.JSON),
    ('{"subject":"mug","forbidden":"' + LONG + '"}', PromptFormat.JSON),
    ('{"kind":"negative","text":"' + LONG + '"}', PromptFormat.JSON),
    ("<root><negative>" + LONG + "</negative></root>", PromptFormat.XML),
    ('<root><item kind="negative">' + LONG + "</item></root>", PromptFormat.XML),
    ("white mug, negative: " + LONG, PromptFormat.TAGS),
    ("white mug, forbidden: " + LONG, PromptFormat.TAGS),
)


def _long_items(segment: int) -> list[dict[str, Any]]:
    # The over-long value is decomposed into atomic requirements, as a planner must.
    return [
        {"segment": segment, "kind": "entity", "excerpt": "logo"},
        {"segment": segment, "kind": "attribute", "excerpt": "red", "depends_on": [0]},
        {"segment": segment, "kind": "entity", "excerpt": "text watermark border"},
    ]


@pytest.mark.parametrize("raw,fmt", LONG_NEGATIVES)
def test_a_declared_negative_value_over_the_atomic_bound_refuses(
    raw: str, fmt: PromptFormat
) -> None:
    # The planner drops a declared kind from an over-long value; the ledger must not
    # let a free typing of that value escape the prompt's own declaration.
    original = _envelope(raw, fmt)
    segments = _typed_segments(original, _settings())
    target = next(
        item.segment for item in segments if item.declared is not None and LONG in item.segment.text
    )
    assert target.declared_kind is None
    items = _long_items(target.index)
    if fmt is PromptFormat.TAGS:
        # The leading untyped tag still needs coverage before the denial proof is reached.
        items.append({"segment": 0, "kind": "attribute", "excerpt": "white mug"})
    with pytest.raises(ReviewedLedgerError, match="ledger_negation_unsupported"):
        _build(original, items)


@pytest.mark.parametrize(
    "raw,fmt",
    [
        ('{"kind":"negative","text":"red logo"}', PromptFormat.JSON),
        ('{"subject":"mug","negation":"red logo"}', PromptFormat.JSON),
        ('<root><item kind="negative">red logo</item></root>', PromptFormat.XML),
        ("white mug, negative: red logo", PromptFormat.TAGS),
        ("white mug, forbidden=red logo", PromptFormat.TAGS),
    ],
)
def test_a_value_the_prompt_declares_negative_is_always_tainted(
    raw: str, fmt: PromptFormat
) -> None:
    # The kind is read from the parser's own declaration, whatever names are on the path
    # (`kind` and `text` are allowlisted structure names).
    original = _envelope(raw, fmt)
    declared = [
        item
        for item in _typed_segments(original, _settings())
        if item.declared is RequirementKind.NEGATIVE
    ]
    assert declared
    for item in declared:
        assert _analyse_segment(original, item).tainted


def test_a_declared_non_negative_value_over_the_atomic_bound_is_unchanged() -> None:
    raw = '{"subject":"mug","scene":"' + LONG + '"}'
    original = _envelope(raw, PromptFormat.JSON)
    segments = _typed_segments(original, _settings())
    target = next(item.segment for item in segments if LONG in item.segment.text)
    ledger = _build(original, _long_items(target.index))
    for operation in EditOperationKind:
        # Labelled narrow double isolating the guard, with the default atomic bound.
        plan = cast(
            AuditPlan,
            SimpleNamespace(
                edits=(
                    SimpleNamespace(
                        requirement_ids=(_requirement_id(ledger, "red"),), operation=operation
                    ),
                )
            ),
        )
        require_reviewed_negative_operations(ledger, plan, original=original, settings=_settings())


# ---------------------------------------------------------------------------------------
# WP8 structured prompts keep authority; documented over-refusals stay removal-only.

WP8_PROMPTS: dict[str, tuple[str, PromptFormat, bool]] = {
    # case: (prompt, format, tainted)
    "C01": (
        "A portrait of a uniformed person wearing a peaked cap with the approved gold "
        "circular eight-ray sun emblem centered on the cap front.",
        PromptFormat.NATURAL_LANGUAGE,
        False,
    ),
    "C02": (
        "lakeside_house, two_story, balcony, mountains, lake",
        PromptFormat.TAGS,
        False,
    ),
    "C03": (
        '{"scene":"mountain lake","requirement":"mountains reflected clearly in the lake"}',
        PromptFormat.JSON,
        False,
    ),
    "C04": (
        "<request><subjects>children</subjects><action>playing together</action></request>",
        PromptFormat.XML,
        False,
    ),
    "C05": (
        "Exactly three children are playing together in the yard.",
        PromptFormat.NATURAL_LANGUAGE,
        False,
    ),
    "C07": (
        '{"subject":"person","object":"umbrella","relation":"person holding the umbrella handle"}',
        PromptFormat.JSON,
        False,
    ),
    "C08": (
        "<request><subject>peaked cap</subject><detail>gold circular eight-ray sun emblem"
        "</detail></request>",
        PromptFormat.XML,
        False,
    ),
    "C09": (
        "An officer cap with historically correct rank insignia and no modern insignia.",
        PromptFormat.NATURAL_LANGUAGE,
        True,
    ),
    "C10": (
        '{"group":"exactly eight adults","edits":[{"target":"far-left light-gray shirt",'
        '"color":"navy"},{"target":"far-right light-gray shirt","color":"red"}],'
        '"preserve":"the six middle people and their clothing"}',
        PromptFormat.JSON,
        False,
    ),
    "C11": (
        "Change only the shirt of the rightmost person to red; preserve the other shirt.",
        PromptFormat.NATURAL_LANGUAGE,
        False,
    ),
    "C12": (
        "portrait, peaked_cap, centered_gold_eight_ray_sun_emblem, preserve_face",
        PromptFormat.TAGS,
        False,
    ),
    # Over-refusal by design: `cap-version` is not an allowlisted structure name.
    "C13": (
        "<request><cap-version>approved current gold circular eight-ray sun design"
        "</cap-version></request>",
        PromptFormat.XML,
        True,
    ),
    "C14": (
        "The cap must show the exact tiny gold circular eight-ray sun symbol at final output size.",
        PromptFormat.NATURAL_LANGUAGE,
        False,
    ),
    "zh-mug": ("一个红色的陶瓷杯子放在木桌上", PromptFormat.NATURAL_LANGUAGE, False),
    "json-lake": (
        '{"scene":"quiet lake","weather":"clear sky at dawn"}',
        PromptFormat.JSON,
        False,
    ),
}


@pytest.mark.parametrize("case", sorted(WP8_PROMPTS))
def test_wp8_prompts_keep_authority_unless_they_hold_a_cue_or_foreign_name(case: str) -> None:
    raw, fmt, expected = WP8_PROMPTS[case]
    original: PromptEnvelope = _envelope(raw, fmt)
    segments = _typed_segments(original, _settings())
    assert segments
    tainted = [_analyse_segment(original, item).tainted for item in segments]
    assert any(tainted) is expected, tainted


# ---------------------------------------------------------------------------------------
# End to end through the real fork, registration and registry paths.

STRUCTURE_E2E: dict[str, tuple[str, PromptFormat, list[dict[str, Any]], str]] = {
    # name: (prompt, format, reviewed items, edited requirement text)
    "json_negative_prompt": (
        '{"subject":"mug","negative_prompt":"red logo"}',
        PromptFormat.JSON,
        [
            {"segment": 1, "kind": "entity", "excerpt": "logo"},
            {"segment": 1, "kind": "attribute", "excerpt": "red", "depends_on": [0]},
        ],
        "red",
    ),
    "xml_negative_container": (
        "<root><subject>mug</subject><negative><item>red logo</item></negative></root>",
        PromptFormat.XML,
        [
            {"segment": 1, "kind": "entity", "excerpt": "logo"},
            {"segment": 1, "kind": "attribute", "excerpt": "red", "depends_on": [0]},
        ],
        "red",
    ),
    "json_exclusions_array": (
        '{"subject":"mug","exclusions":["red logo"]}',
        PromptFormat.JSON,
        [
            {"segment": 1, "kind": "entity", "excerpt": "logo"},
            {"segment": 1, "kind": "attribute", "excerpt": "red", "depends_on": [0]},
        ],
        "red",
    ),
    "xml_unwanted_attribute": (
        '<root><subject>mug</subject><item unwanted="red logo"/></root>',
        PromptFormat.XML,
        [
            {"segment": 1, "kind": "entity", "excerpt": "logo"},
            {"segment": 1, "kind": "attribute", "excerpt": "red", "depends_on": [0]},
        ],
        "red",
    ),
}
ROUND_FOUR_CUES: dict[str, tuple[str, str, str, str]] = {
    # name: (prompt, entity, negative clause, edited text); covered by attempt-3 tables too
    "cjk_before_no": ("杯子no logo", "杯子", "no logo", "logo"),
    # A space keeps "logo" a whole word: since decision 533 an excerpt cut inside "logo2not"
    # is refused as ledger_excerpt_not_exact before any negation check can run.
    "digit_before_not": ("logo 2not shown", "logo", "2not shown", "shown"),
    "cjk_around_not": ("标志not出现", "标志", "not出现", "出现"),
}


def _cue_items(name: str, *, affirmative: bool) -> list[dict[str, Any]]:
    _, entity, clause, edited = ROUND_FOUR_CUES[name]
    return [
        {"segment": 0, "kind": "entity", "excerpt": entity},
        {
            "segment": 0,
            "kind": "attribute" if affirmative else "negative",
            "excerpt": clause,
            "depends_on": [0],
        },
        {"segment": 0, "kind": "attribute", "excerpt": edited, "depends_on": [0]},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(STRUCTURE_E2E))
async def test_operator_denies_non_removal_edit_under_a_foreign_structure_name(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    text, fmt, items, edited = STRUCTURE_E2E[name]
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, text=text, fmt=fmt, requirements=items
    )
    try:
        packet = await _forbidden_child(h, proposal, "foreign-name", edited=edited)
        _refuse_fork(h, packet, NOT_ALLOWED)
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(STRUCTURE_E2E))
async def test_registry_repeats_the_structure_proof_when_the_operator_is_stale(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    text, fmt, items, edited = STRUCTURE_E2E[name]
    h, proposal = await _parent(
        project_tmp, project_root, monkeypatch, text=text, fmt=fmt, requirements=items
    )
    try:
        packet = await _forbidden_child(h, proposal, "stale-name", edited=edited)
        # Labelled double: an operator build without the guard. The registry must still refuse.
        with monkeypatch.context() as scope:
            scope.setattr(
                "image_correction.correction_review_operator.require_reviewed_negative_operations",
                lambda *args, **kwargs: None,
            )
            result = fork_reviewed_child(h.composition, packet, evaluated_at=datetime.now(UTC))
            with pytest.raises((ReviewedLedgerError, ReviewedAuthorizationError)) as caught:
                _register(h, _decision(h, result.child_job_id, "stale-name"))
        chain: list[BaseException] = []
        link: BaseException | None = caught.value
        while link is not None:
            chain.append(link)
            link = link.__cause__ or link.__context__
        assert any(NOT_ALLOWED in str(item) for item in chain)
        assert any(
            frame.filename.endswith("reviewed_authorizations.py")
            for item in chain
            for frame in traceback.extract_tb(item.__traceback__)
        )
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(ROUND_FOUR_CUES))
async def test_operator_refuses_boundary_cue_reproductions(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    text = ROUND_FOUR_CUES[name][0]
    h, good = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        text=text,
        requirements=_cue_items(name, affirmative=False),
    )
    try:
        bad = ReviewedLedgerProposal.model_validate(
            {
                **copy.deepcopy(good.model_dump(mode="python")),
                "payload": {
                    "contract_version": "3",
                    "requirements": _cue_items(name, affirmative=True),
                },
            }
        )
        _refuse_fork(h, _v2(h, bad), "ledger_negation_unbound")
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()
