"""Attempt-3 class tests for the segment-level affirmative proof; CPU only, no inference.

Every application-level check here runs the real `construct_reviewed_ledger` and
`require_reviewed_negative_operations`; the operator and registry tests drive them
through the real fork and registration paths. Narrow namespaces stand in for an
`AuditPlan` only where a test isolates the operation guard (labelled below).
"""

from __future__ import annotations

import copy
import traceback
import unicodedata
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from image_correction.audit_plan import AuditPlan, EditOperationKind, RequirementKind
from image_correction.config import RequirementPlannerSettings
from image_correction.correction_review_operator import OperatorReviewError
from image_correction.prompts import ParseStatus, PromptEnvelope, PromptFormat
from image_correction.requirement_ledger import CoverageVerdict, RequirementLedger
from image_correction.reviewed_authorizations import ReviewedAuthorizationError
from image_correction.reviewed_ledger import (
    ReviewedAuthority,
    ReviewedLedgerError,
    ReviewedLedgerProposal,
    require_reviewed_negative_operations,
)
from tests.support.reviewed_fork_profile import (
    HUMAN_REVIEWED_PACKET,
    affirmative_items,
    required_language_fields,
)
from tests.unit.test_language_fields_runtime import Judge
from tests.unit.test_reviewed_fork import _decision, _refuse_fork, _register
from tests.unit.test_reviewed_ledger_authority import LISTED as FIELDS_LISTED
from tests.unit.test_reviewed_ledger_authority import _default_settings as fields_settings
from tests.unit.test_reviewed_ledger_simulation import (
    _build,
    _envelope,
    _parent,
    _settings,
    _v2,
    fork_reviewed_child,
)

BS = chr(92)
NOT_ALLOWED = "ledger_negative_operation_not_allowed"
NO_AUTHORITY = f"{NOT_ALLOWED}|ledger_negation_unsupported"
NON_REMOVAL = tuple(item for item in EditOperationKind if item is not EditOperationKind.REMOVE)


@cache
def _wide() -> RequirementPlannerSettings:
    # Loaded once: the settings file is read from disk on every `_settings()` call.
    return _settings().model_copy(update={"max_atomic_excerpt_units": 16})


def _fullwidth(text: str) -> str:
    return "".join(chr(ord(char) + 0xFEE0) if "!" <= char <= "~" else char for char in text)


def _form(cue: str, form: str) -> str:
    if form == "nfd":
        return unicodedata.normalize("NFD", cue)
    if form == "compat":
        return _fullwidth(cue)
    return unicodedata.normalize("NFC", cue)


def _encode(text: str, encoding: str) -> str:
    if encoding == "json":
        return "".join(f"{BS}u{ord(char):04x}" for char in text)
    if encoding == "xml":
        return "".join(f"&#{ord(char)};" for char in text)
    return text


def _wrap(inner: str, encoding: str) -> tuple[str, PromptFormat]:
    if encoding == "json":
        return '{"item":"' + inner + '"}', PromptFormat.JSON
    if encoding == "xml":
        return "<root><item>" + inner + "</item></root>", PromptFormat.XML
    return inner, PromptFormat.NATURAL_LANGUAGE


@cache
def _fields_wide() -> RequirementPlannerSettings:
    # The ``required`` profile (checked fields, listed identity) with the same wide excerpt cap.
    return fields_settings().model_copy(update={"max_atomic_excerpt_units": 16})


# T-LANG-MODEL-FIRST (decision 588): the source reads no word, so non-removal authority comes only
# from the model's checked fields plus an affirming second reader. ``_guard`` takes the authority
# a reviewed child recorded; the tests below use these three.
AFFIRMED = ReviewedAuthority(produced_by=FIELDS_LISTED, human_reviewed=True, second_reader_affirmed=True)
UNAFFIRMED = ReviewedAuthority(
    produced_by=FIELDS_LISTED, human_reviewed=True, second_reader_affirmed=False
)


def _guard(
    ledger: RequirementLedger,
    original: PromptEnvelope,
    requirement_id: str,
    operation: EditOperationKind,
    *,
    authority: ReviewedAuthority | None = None,
    settings: RequirementPlannerSettings | None = None,
) -> None:
    # Labelled narrow double: isolates the operation guard; operator tests use real plans.
    plan = cast(
        AuditPlan,
        SimpleNamespace(
            edits=(SimpleNamespace(requirement_ids=(requirement_id,), operation=operation),)
        ),
    )
    require_reviewed_negative_operations(
        ledger,
        plan,
        original=original,
        settings=_wide() if settings is None else settings,
        authority=authority,
    )


def _requirement_id(ledger: RequirementLedger, text: str) -> str:
    return next(
        item.id
        for item in ledger.requirements
        if item.text == text and item.kind is not RequirementKind.NEGATIVE
    )


def _assert_removal_only(ledger: RequirementLedger, original: PromptEnvelope, text: str) -> None:
    # Under the committed ``off`` mode no authority grants anything: neither none recorded nor a
    # fully affirmed one (mode off ignores a recorded authority).
    identifier = _requirement_id(ledger, text)
    for authority in (None, AFFIRMED, UNAFFIRMED):
        _guard(ledger, original, identifier, EditOperationKind.REMOVE, authority=authority)
        for operation in NON_REMOVAL:
            with pytest.raises(ReviewedLedgerError, match=NOT_ALLOWED):
                _guard(ledger, original, identifier, operation, authority=authority)


def _fields_ledger(
    original: PromptEnvelope, items: list[dict[str, Any]], *, typed: bool = False
) -> RequirementLedger:
    # ``typed`` keeps the items as given (they carry polarity); otherwise affirmative is added.
    return _build(
        original, items if typed else affirmative_items(items), settings=_fields_wide()
    )


CUES = ("not", "no", "without", "không", "chưa", "chẳng", "đừng", "不", "没", "无", "非")
FORMS = ("nfc", "nfd", "compat")
ENCODINGS = ("plain", "json", "xml")
TARGETS = ("pre", "cue", "post")


def _cue_case(
    cue: str, form: str, encoding: str, target: str
) -> tuple[PromptEnvelope, list[dict[str, Any]], str]:
    cue_raw = _encode(_form(cue, form), encoding)
    raw, fmt = _wrap(f"logo {cue_raw} shown", encoding)
    items: list[dict[str, Any]] = [
        {"segment": 0, "kind": "entity", "excerpt": "logo"},
        {"segment": 0, "kind": "negative", "excerpt": f"{cue_raw} shown", "depends_on": [0]},
    ]
    edited = {"pre": "logo", "cue": cue_raw, "post": "shown"}[target]
    if target != "pre":
        items.append({"segment": 0, "kind": "attribute", "excerpt": edited, "depends_on": [0]})
    return _envelope(raw, fmt), items, edited


@pytest.mark.parametrize("encoding", ENCODINGS)
@pytest.mark.parametrize("form", FORMS)
def test_every_cue_form_encoding_and_position_is_removal_only(form: str, encoding: str) -> None:
    # Non-vacuity: the whole cartesian product admits a ledger, and then grants removal only.
    for cue in CUES:
        for target in TARGETS:
            original, items, edited = _cue_case(cue, form, encoding, target)
            ledger = _build(original, items, settings=_wide())
            assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
            _assert_removal_only(ledger, original, edited)


@pytest.mark.parametrize("encoding", ENCODINGS)
@pytest.mark.parametrize("form", FORMS)
def test_every_cue_form_and_encoding_is_ordinary_text_without_an_affirming_reader(
    form: str, encoding: str
) -> None:
    # Migrated from test_every_cue_form_and_encoding_refuses_an_all_affirmative_proposal: the
    # source reads no word, so an all-affirmative proposal over a cue form builds (no
    # ``ledger_negation_unbound``); a reader that does not affirm leaves it removal-only.
    for cue in CUES:
        cue_raw = _encode(_form(cue, form), encoding)
        raw, fmt = _wrap(f"logo {cue_raw} shown", encoding)
        original = _envelope(raw, fmt)
        ledger = _fields_ledger(
            original,
            [
                {"segment": 0, "kind": "entity", "excerpt": "logo"},
                {"segment": 0, "kind": "attribute", "excerpt": cue_raw, "depends_on": [0]},
                {"segment": 0, "kind": "attribute", "excerpt": "shown", "depends_on": [0]},
            ],
        )
        for item in ledger.requirements:
            for operation in NON_REMOVAL:
                with pytest.raises(ReviewedLedgerError, match=NOT_ALLOWED):
                    _guard(
                        ledger,
                        original,
                        item.id,
                        operation,
                        authority=UNAFFIRMED,
                        settings=_fields_wide(),
                    )


@given(
    st.sampled_from(CUES),
    st.sampled_from(FORMS),
    st.sampled_from(ENCODINGS),
    st.sampled_from(TARGETS),
    st.sampled_from(list(EditOperationKind)),
)
def test_property_no_cue_form_encoding_or_position_grants_non_removal_authority(
    cue: str, form: str, encoding: str, target: str, operation: EditOperationKind
) -> None:
    original, items, edited = _cue_case(cue, form, encoding, target)
    ledger = _build(original, items, settings=_wide())
    identifier = _requirement_id(ledger, edited)
    if operation is EditOperationKind.REMOVE:
        _guard(ledger, original, identifier, operation)
    else:
        with pytest.raises(ReviewedLedgerError, match=NOT_ALLOWED):
            _guard(ledger, original, identifier, operation)


# Unsupported scripts and symbol classes; each range is sampled by the properties below.
OUTSIDE_RANGES = (
    (0x391, 0x3C9),
    (0x410, 0x44F),
    (0x5D0, 0x5EA),
    (0x621, 0x64A),
    (0x660, 0x669),
    (0x905, 0x939),
    (0xE01, 0xE30),
    (0xAC00, 0xD7A3),
    (0x3041, 0x3096),
    (0x30A1, 0x30FA),
    (0x20A0, 0x20BF),
    (0x2190, 0x21FF),
    (0x2200, 0x22FF),
    (0x2500, 0x257F),
    (0xE000, 0xE0FF),
    (0x1F300, 0x1F64F),
)


def _outside_character(value: int) -> bool:
    char = chr(value)
    folded = unicodedata.normalize("NFKC", char).casefold()
    return (
        not folded.isascii()
        and folded != chr(0xB7)
        and unicodedata.category(char)[0] in "LSNPC"
        and unicodedata.category(char) not in {"Cf", "Cc", "Cs"}
    )


outside_characters = st.sampled_from(OUTSIDE_RANGES).flatmap(
    lambda bounds: (
        st.integers(min_value=bounds[0], max_value=bounds[1]).filter(_outside_character).map(chr)
    )
)


@given(
    outside_characters,
    st.sampled_from(("pre", "mid", "post")),
    st.sampled_from(ENCODINGS),
    st.booleans(),
)
def test_property_character_outside_the_old_allowlist_is_ordinary_text(
    char: str, position: int | str, encoding: str, escaped: bool
) -> None:
    # Migrated from test_property_character_outside_the_allowlist_gives_no_proof: the character
    # allowlist is deleted with the lexicon, so a script or symbol outside it builds and, with no
    # affirming reader, grants no non-removal authority.
    if escaped:
        assume(ord(char) < 0x10000)
        char = _encode(char, encoding)
    text = {"pre": f"{char}red cup", "mid": f"red{char} cup", "post": f"red cup{char}"}[
        str(position)
    ]
    raw, fmt = _wrap(text, encoding)
    original = _envelope(raw, fmt)
    ledger = _fields_ledger(original, [{"segment": 0, "kind": "attribute", "excerpt": text}])
    identifier = ledger.requirements[0].id
    for operation in NON_REMOVAL:
        # Fail closed: removal-only, or refused when the structure check cannot read the text
        # (a private-use character gives a ``refused`` shape).
        with pytest.raises(ReviewedLedgerError, match=NO_AUTHORITY):
            _guard(
                ledger,
                original,
                identifier,
                operation,
                authority=UNAFFIRMED,
                settings=_fields_wide(),
            )


@pytest.mark.parametrize(
    "text",
    [
        "red cup" + chr(0x3B1),
        chr(0x43A) + "up",
        "cup " + chr(0x1F600),
        "cup " + chr(0x4E2D) + chr(0x6587) + chr(0x3042),
        "cup " + chr(0x5D0),
        "cup" + chr(0x0661),
    ],
)
def test_script_and_symbol_examples_outside_the_old_allowlist_build(text: str) -> None:
    # Migrated from test_unsupported_script_and_symbol_examples_refuse: no script is
    # "unsupported" any more; the fields and the second reader judge the text.
    original = _envelope(text)
    ledger = _fields_ledger(original, [{"segment": 0, "kind": "attribute", "excerpt": text}])
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    for operation in EditOperationKind:
        _guard(
            ledger,
            original,
            ledger.requirements[0].id,
            operation,
            authority=AFFIRMED,
            settings=_fields_wide(),
        )


@pytest.mark.parametrize(
    "raw,fmt",
    [
        ('{"item":"cup ' + BS + 'ud800"}', PromptFormat.JSON),
        ('{"item":"cup ' + BS + "ud83d" + BS + 'u0041"}', PromptFormat.JSON),
        ('{"item":"cup ' + BS + 'udc00"}', PromptFormat.JSON),
        ("<root><item>cup &#0;</item></root>", PromptFormat.XML),
        ("<root><item>cup &#xD800;</item></root>", PromptFormat.XML),
        ("<root><item>cup &#x110000;</item></root>", PromptFormat.XML),
        ("<root><item>cup &#" + "9" * 40 + ";</item></root>", PromptFormat.XML),
    ],
)
def test_inexact_or_unsupported_decoding_refuses_instead_of_guessing(
    raw: str, fmt: PromptFormat
) -> None:
    original = _envelope(raw, fmt)
    segment_text = raw[raw.index("cup") :].split('"}')[0].split("</item>")[0]
    # Attempt 5: a declared XML prompt that the strict parser rejects (an invalid
    # character reference) is refused before recognition, with its own code.
    expected = (
        "ledger_recognition_unsupported"
        if original.parse_status is ParseStatus.PARSED
        else "ledger_structure_unparsed"
    )
    with pytest.raises(ReviewedLedgerError, match=expected):
        _build(
            original,
            [{"segment": 0, "kind": "attribute", "excerpt": segment_text}],
            settings=_wide(),
        )


@pytest.mark.parametrize(
    "raw,fmt,excerpt",
    [
        ('{"item":"cup ' + BS + 'u0430"}', PromptFormat.JSON, "cup " + BS + "u0430"),
        ("<root><item>cup &#1072;</item></root>", PromptFormat.XML, "cup &#1072;"),
    ],
)
def test_an_exactly_decoded_foreign_letter_builds(raw: str, fmt: PromptFormat, excerpt: str) -> None:
    # Migrated out of test_inexact_or_unsupported_decoding_refuses_instead_of_guessing: these two
    # decode exactly to a Cyrillic letter, which only the deleted character allowlist refused.
    original = _envelope(raw, fmt)
    assert original.parse_status is ParseStatus.PARSED
    ledger = _fields_ledger(original, [{"segment": 0, "kind": "attribute", "excerpt": excerpt}])
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED


@pytest.mark.parametrize(
    "label,text,fmt",
    [
        ("uppercase", "cup NOT blue", PromptFormat.NATURAL_LANGUAGE),
        ("no_apostrophe", "cup dont add blue", PromptFormat.NATURAL_LANGUAGE),
        ("cdata", "<root><![CDATA[cup not blue]]></root>", PromptFormat.XML),
        ("cdata_reference", "<root><![CDATA[cup n&#111;t blue]]></root>", PromptFormat.XML),
        ("xml_attribute", '<root><item description="cup no logo"/></root>', PromptFormat.XML),
        ("json_value", '{"item":"cup NOT blue"}', PromptFormat.JSON),
        ("tags", "cup not blue", PromptFormat.TAGS),
    ],
)
def test_spelling_and_markup_siblings_are_removal_only_without_an_affirming_reader(
    label: str, text: str, fmt: PromptFormat
) -> None:
    # Migrated from ..._refuse_an_all_affirmative_proposal (``ledger_negation_unbound`` came from
    # the deleted lexicon): the spelling or markup form changes nothing for the source.
    excerpt = text
    if fmt is PromptFormat.XML:
        excerpt = text[text.index("cup") :].split("]]>")[0].split('"/>')[0]
    elif fmt is PromptFormat.JSON:
        excerpt = "cup NOT blue"
    original = _envelope(text, fmt)
    ledger = _fields_ledger(original, [{"segment": 0, "kind": "attribute", "excerpt": excerpt}])
    identifier = ledger.requirements[0].id
    for operation in NON_REMOVAL:
        with pytest.raises(ReviewedLedgerError, match=NOT_ALLOWED):
            _guard(
                ledger,
                original,
                identifier,
                operation,
                authority=UNAFFIRMED,
                settings=_fields_wide(),
            )


@pytest.mark.parametrize(
    "text",
    [
        # Attempt 4: characters outside the closed allowlist are refused, never stripped.
        "cup n" + chr(0x200B) + "ot blue",
        "cup no" + chr(0xAD) + "t blue",
        "cup not" + chr(0x301) + " blue",
    ],
)
def test_invisible_and_unpairable_marks_are_kept_never_stripped(text: str) -> None:
    # Migrated from ..._refuse_instead_of_being_stripped: the recognition refusal is gone with the
    # allowlist; the invariant that survives is that the mark is kept in the requirement text
    # (never normalized away to reveal a word) and the segment grants nothing without a reader.
    original = _envelope(text)
    ledger = _fields_ledger(original, [{"segment": 0, "kind": "attribute", "excerpt": text}])
    assert ledger.requirements[0].text == text
    for operation in NON_REMOVAL:
        # The structure check may refuse the unreadable text outright; either way no authority.
        with pytest.raises(ReviewedLedgerError, match=NO_AUTHORITY):
            _guard(
                ledger,
                original,
                ledger.requirements[0].id,
                operation,
                authority=UNAFFIRMED,
                settings=_fields_wide(),
            )


def test_trailing_sentence_punctuation_is_not_denied_content() -> None:
    original = _envelope("cup not blue.")
    ledger = _build(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "cup"},
            {"segment": 0, "kind": "negative", "excerpt": "not blue", "depends_on": [0]},
        ],
        settings=_wide(),
    )
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED


@pytest.mark.parametrize(
    "text",
    [
        "logo-free cup",
        "a cordless lamp",
        "zero logos",
        "nothing else changes",
        "nobody nearby",
        "nowhere to sit",
        "a fearless fox",
        "less text",
        "none left",
        "lack logos",
        "sans logo",
        "w/o logo",
        "minus logo",
        "devoid of logos",
        "omit logos",
        "missing logo",
        "ban logos",
        "non-blue cup",
        "blue instead of red",
        "thiếu logo",
        "vắng logo",
        "缺标志",
        "禁止标志",
        "除了标志",
    ],
)
def test_absence_wordings_are_ordinary_text_to_the_source(text: str) -> None:
    # Migrated from test_lexical_siblings_taint_or_refuse: the lexicon refused or tainted these
    # by word (``ledger_negation_unbound`` / ``_unsupported``). The source reads no word: each
    # builds, and without an affirming reader it is removal-only (the second reader decides).
    original = _envelope(text)
    items = [{"segment": 0, "kind": "attribute", "excerpt": text}]
    ledger = _fields_ledger(original, items)
    identifier = ledger.requirements[0].id
    _guard(
        ledger,
        original,
        identifier,
        EditOperationKind.REMOVE,
        authority=UNAFFIRMED,
        settings=_fields_wide(),
    )
    for operation in NON_REMOVAL:
        with pytest.raises(ReviewedLedgerError, match=NOT_ALLOWED):
            _guard(
                ledger,
                original,
                identifier,
                operation,
                authority=UNAFFIRMED,
                settings=_fields_wide(),
            )


@pytest.mark.parametrize(
    "key",
    ["without", "no_logo", "free", "none", "zero", "nothing"],
)
@pytest.mark.parametrize("fmt", [PromptFormat.JSON, PromptFormat.XML])
def test_structure_names_carry_denial_and_taint_the_segment(key: str, fmt: PromptFormat) -> None:
    # Migrated: now under the ``required`` profile with an affirming authority, so the taint is
    # what keeps the segment removal-only; a neutral key (control) keeps full authority.
    def ledger_for(name: str) -> tuple[PromptEnvelope, RequirementLedger]:
        raw = '{"' + name + '":"logo"}' if fmt is PromptFormat.JSON else f"<{name}>logo</{name}>"
        original = _envelope(raw, fmt)
        return original, _fields_ledger(
            original, [{"segment": 0, "kind": "attribute", "excerpt": "logo"}]
        )

    original, ledger = ledger_for("item")
    identifier = _requirement_id(ledger, "logo")
    for operation in EditOperationKind:
        _guard(
            ledger, original, identifier, operation, authority=AFFIRMED, settings=_fields_wide()
        )
    original, ledger = ledger_for(key)
    identifier = _requirement_id(ledger, "logo")
    _guard(
        ledger,
        original,
        identifier,
        EditOperationKind.REMOVE,
        authority=AFFIRMED,
        settings=_fields_wide(),
    )
    for operation in NON_REMOVAL:
        with pytest.raises(ReviewedLedgerError, match=NOT_ALLOWED):
            _guard(
                ledger,
                original,
                identifier,
                operation,
                authority=AFFIRMED,
                settings=_fields_wide(),
            )


AFFIRMATIVE = (
    ("a red ceramic cup on a wooden table", PromptFormat.NATURAL_LANGUAGE),
    ("cốc gỗ màu đỏ", PromptFormat.NATURAL_LANGUAGE),
    (unicodedata.normalize("NFD", "cốc gỗ màu đỏ"), PromptFormat.NATURAL_LANGUAGE),
    ("红色的杯子", PromptFormat.NATURAL_LANGUAGE),
    ('{"item":"red cup"}', PromptFormat.JSON),
    ("<root><item>red cup</item></root>", PromptFormat.XML),
    ("<root><item>red &amp; blue cup</item></root>", PromptFormat.XML),
)


@pytest.mark.parametrize("text,fmt", AFFIRMATIVE)
def test_proved_affirmative_segments_keep_full_authority(text: str, fmt: PromptFormat) -> None:
    original = _envelope(text, fmt)
    excerpt = text if fmt is PromptFormat.NATURAL_LANGUAGE else "red cup"
    if "&amp;" in text:
        excerpt = "red &amp; blue cup"
    # Migrated: a segment the checked fields call affirmative and a second reader affirmed keeps
    # full authority; without the affirming reader it keeps none.
    ledger = _fields_ledger(original, [{"segment": 0, "kind": "attribute", "excerpt": excerpt}])
    identifier = ledger.requirements[0].id
    for operation in EditOperationKind:
        _guard(
            ledger, original, identifier, operation, authority=AFFIRMED, settings=_fields_wide()
        )
    for operation in NON_REMOVAL:
        with pytest.raises(ReviewedLedgerError, match=NOT_ALLOWED):
            _guard(
                ledger,
                original,
                identifier,
                operation,
                authority=UNAFFIRMED,
                settings=_fields_wide(),
            )


def test_other_segments_keep_authority_and_the_anchor_segment_does_not() -> None:
    original = _envelope("red lamp, vase not blue", PromptFormat.TAGS)
    ledger = _fields_ledger(
        original,
        [
            {"segment": 0, "kind": "entity", "excerpt": "lamp", "polarity": "affirmative"},
            {
                "segment": 0,
                "kind": "attribute",
                "excerpt": "red",
                "polarity": "affirmative",
                "depends_on": [0],
            },
            {"segment": 1, "kind": "entity", "excerpt": "vase", "polarity": "affirmative"},
            {
                "segment": 1,
                "kind": "negative",
                "excerpt": "not blue",
                "polarity": "negative",
                "negation_quote": "not",
                "depends_on": [2],
            },
        ],
        typed=True,
    )
    for text in ("lamp", "red"):
        for operation in EditOperationKind:
            _guard(
                ledger,
                original,
                _requirement_id(ledger, text),
                operation,
                authority=AFFIRMED,
                settings=_fields_wide(),
            )
    identifier = _requirement_id(ledger, "vase")
    for operation in NON_REMOVAL:
        with pytest.raises(ReviewedLedgerError, match=NOT_ALLOWED):
            _guard(
                ledger,
                original,
                identifier,
                operation,
                authority=AFFIRMED,
                settings=_fields_wide(),
            )


# Operator and registry level reproductions from both round-2 reviews.
def _khong() -> str:
    return unicodedata.normalize("NFD", "không")


def _chang() -> str:
    return unicodedata.normalize("NFD", "chẳng")


REPRODUCTIONS: dict[str, tuple[str, PromptFormat, str, str, str]] = {
    # name: (prompt, format, entity, negative clause, edited text)
    "sol_nfd_khong": (
        f"cup {_khong()} xanh",
        PromptFormat.NATURAL_LANGUAGE,
        "cup",
        f"{_khong()} xanh",
        "xanh",
    ),
    "sol_nfd_chang": (
        f"cup {_chang()} xanh",
        PromptFormat.NATURAL_LANGUAGE,
        "cup",
        f"{_chang()} xanh",
        "xanh",
    ),
    "sol_fullwidth_not": (
        f"cup {_fullwidth('not')} blue",
        PromptFormat.NATURAL_LANGUAGE,
        "cup",
        f"{_fullwidth('not')} blue",
        "blue",
    ),
    "sol_json_escape": (
        '{"description":"cup ' + BS + "u006eot blue" + '"}',
        PromptFormat.JSON,
        "cup",
        BS + "u006eot blue",
        "blue",
    ),
    "sol_xml_reference": (
        "<request><description>cup n&#111;t blue</description></request>",
        PromptFormat.XML,
        "cup",
        "n&#111;t blue",
        "blue",
    ),
    "opus_scope_before_cue": (
        "logos must not appear",
        PromptFormat.NATURAL_LANGUAGE,
        "logos",
        "not appear",
        "must",
    ),
    "opus_chinese_before_cue": (
        "标志不要出现",
        PromptFormat.NATURAL_LANGUAGE,
        "标志",
        "不要出现",
        "标志",
    ),
    "opus_vietnamese_before_cue": (
        "logo không xuất hiện",
        PromptFormat.NATURAL_LANGUAGE,
        "logo",
        "không xuất hiện",
        "logo",
    ),
    "chinese_attribute_before_cue": (
        "红标志不要出现",
        PromptFormat.NATURAL_LANGUAGE,
        "标志",
        "不要出现",
        "红",
    ),
    "vietnamese_attribute_before_cue": (
        "logo đỏ không xuất hiện",
        PromptFormat.NATURAL_LANGUAGE,
        "logo",
        "không xuất hiện",
        "đỏ",
    ),
}
# An entity edit is already refused by the bundle validator, so the registry cannot be
# reached with it; the registry test needs an attribute edit.
ATTRIBUTE_EDITS = sorted(name for name, case in REPRODUCTIONS.items() if case[2] != case[4])


def _reproduction_items(name: str, *, affirmative: bool) -> list[dict[str, Any]]:
    _, _, entity, clause, edited = REPRODUCTIONS[name]
    items: list[dict[str, Any]] = [{"segment": 0, "kind": "entity", "excerpt": entity}]
    kind = "attribute" if affirmative else "negative"
    items.append({"segment": 0, "kind": kind, "excerpt": clause, "depends_on": [0]})
    if edited != entity:
        # The edited text overlaps the clause or precedes the cue; either way it is a
        # separate attribute requirement that depends on the entity.
        items.append({"segment": 0, "kind": "attribute", "excerpt": edited, "depends_on": [0]})
    return items


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(REPRODUCTIONS))
async def test_operator_refuses_an_all_affirmative_reproduction_the_reader_does_not_affirm(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    # Migrated from test_operator_refuses_every_all_affirmative_reproduction (the lexicon refused
    # ``ledger_negation_unbound``): the denial typed as affirmative builds, the second reader
    # disagrees, and the required-profile fork refuses before any write.
    text, fmt, *_ = REPRODUCTIONS[name]
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        text=text,
        fmt=fmt,
        requirements=affirmative_items(_reproduction_items(name, affirmative=True)),
        language_fields=required_language_fields(),
    )
    try:
        packet = _v2(h, proposal, **HUMAN_REVIEWED_PACKET)
        with pytest.raises(OperatorReviewError, match="not_affirmed"):
            fork_reviewed_child(
                h.composition,
                packet,
                evaluated_at=datetime.now(UTC),
                second_reader=Judge("negated"),
            )
        assert h.runtime.store.get_job(packet.child_job_id) is None
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


def _forbidden_plan(h: Any, target_id: str) -> dict[str, Any]:
    plan = copy.deepcopy(h.plan_payload)
    plan["requirements"] = [
        {
            "id": item.id,
            "kind": item.kind.value,
            "text": item.text,
            "source": {"kind": "user_prompt", "ref": "original_prompt", "span": item.text},
            "depends_on": list(item.depends_on),
            "status": "violated" if item.id == target_id else "satisfied",
            "observation_type": "not_observed"
            if item.kind is RequirementKind.NEGATIVE
            else "visible",
            "evidence": "Test-owned observation.",
        }
        for item in h.ledger.requirements
    ]
    plan["edits"][0].update(
        requirement_ids=[target_id], change_instruction="Add the denied element."
    )
    return plan


async def _forbidden_child(
    h: Any, proposal: ReviewedLedgerProposal, name: str, *, edited: str
) -> Any:
    target = next(
        item
        for item in h.ledger.requirements
        if item.text == edited and item.kind is not RequirementKind.NEGATIVE
    )
    return _v2(h, proposal, name, reviewed_plan=_forbidden_plan(h, target.id))


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(REPRODUCTIONS))
async def test_operator_denies_non_removal_edit_in_every_tainted_segment(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    text, fmt, _, _, edited = REPRODUCTIONS[name]
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        text=text,
        fmt=fmt,
        requirements=_reproduction_items(name, affirmative=False),
    )
    try:
        packet = await _forbidden_child(h, proposal, "forbidden", edited=edited)
        _refuse_fork(h, packet, NOT_ALLOWED)
        assert h.qwen_calls == []
    finally:
        await h.runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ATTRIBUTE_EDITS)
async def test_registry_repeats_the_proof_when_the_operator_is_stale(
    project_tmp: Path, project_root: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    text, fmt, _, _, edited = REPRODUCTIONS[name]
    h, proposal = await _parent(
        project_tmp,
        project_root,
        monkeypatch,
        text=text,
        fmt=fmt,
        requirements=_reproduction_items(name, affirmative=False),
    )
    try:
        packet = await _forbidden_child(h, proposal, "stale", edited=edited)
        # Labelled double: an operator build without the guard. The registry must still refuse.
        with monkeypatch.context() as scope:
            scope.setattr(
                "image_correction.correction_review_operator.require_reviewed_negative_operations",
                lambda *args, **kwargs: None,
            )
            result = fork_reviewed_child(h.composition, packet, evaluated_at=datetime.now(UTC))
            with pytest.raises((ReviewedLedgerError, ReviewedAuthorizationError)) as caught:
                _register(h, _decision(h, result.child_job_id, "stale"))
        # The registry may wrap the cause; it must be the removal-only guard, raised from the
        # registry module and not from the disabled operator guard.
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
