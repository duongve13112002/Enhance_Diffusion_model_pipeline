"""R3-FIX-282-B F2: the keyword gate admits the configured script families of its allowlist.

Fail-closed invariant I-SCR-1: a keyword is admitted only if all its letters belong to one
configured family of the code allowlist (``KEYWORD_SCRIPTS``); any other letter is
``script_unsupported`` and mixed families are ``script_mixed``. No script carries a lexical
cue list (decisions 576, 577): every script relies on the planner ledger. Ledgers come from
the labelled planner double ``_prose``; no model runs.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_generation_retrieval_attacks import _prose

from image_correction.generation_keyword_gate import (
    CONTROL_CHARACTER,
    KEYWORD_SCRIPTS,
    SCRIPT_MIXED,
    SCRIPT_UNSUPPORTED,
    KeywordGate,
    _script_refusal,
    keyword_refusal,
)
from image_correction.generation_keywords import extract_generation_keywords
from image_correction.generation_retrieval import build_generation_keyword_set, keyword_gate
from image_correction.knowledge_unicode import (
    SCRIPT_ALIASES,
    canonical_script,
    letter_script_family,
)
from tests.unit.test_generation_retrieval import PLANNER, retrieval_settings

ALL = KeywordGate(max_characters=128, scripts=frozenset(KEYWORD_SCRIPTS))
SCRIPT_REFUSALS = frozenset({SCRIPT_UNSUPPORTED, SCRIPT_MIXED})


def _refused(text: str, scripts: frozenset[str] | None = None) -> str | None:
    gate = ALL if scripts is None else KeywordGate(max_characters=128, scripts=scripts)
    return keyword_refusal((text,), text, gate)


def test_the_allowlist_is_the_documented_family_set() -> None:
    assert frozenset(SCRIPT_ALIASES) == KEYWORD_SCRIPTS
    assert {"latin", "han", "cyrillic", "lao", "gurmukhi"} <= KEYWORD_SCRIPTS
    assert "cherokee" in KEYWORD_SCRIPTS


@pytest.mark.parametrize(
    ("text", "script"),
    [
        ("кошка", "cyrillic"),
        ("γάτα", "greek"),
        ("قطة", "arabic"),
        ("חתול", "hebrew"),
        ("बिल्ली", "devanagari"),
        ("বিড়াল", "bengali"),
        ("பூனை", "tamil"),
        ("แมว", "thai"),
        ("ねこ", "hiragana"),
        ("고양이", "hangul"),
        ("熊猫", "han"),
        ("კატა", "georgian"),
        ("ድመት", "ethiopic"),
        ("ឆ្មា", "khmer"),
        ("ແມວ", "lao"),
        ("ကြောင်", "myanmar"),
        ("կատու", "armenian"),
        ("ਬਿੱਲੀ", "gurmukhi"),
    ],
)
def test_a_configured_script_is_admitted_and_an_unconfigured_one_refused(
    text: str, script: str
) -> None:
    assert _refused(text, frozenset({script})) is None
    other = "latin" if script != "latin" else "han"
    assert _refused(text, frozenset({other})) == SCRIPT_UNSUPPORTED


@pytest.mark.parametrize("text", ["ᏣᎳᎩ", "ⵜⴰⵎⴰⵣⵉⵖⵜ", "ꆈꌠ"])
def test_unicode_families_are_supported_only_when_configured(text: str) -> None:
    assert _refused(text) is None
    assert _refused(text, frozenset({"latin"})) == SCRIPT_UNSUPPORTED


@pytest.mark.parametrize(
    "text",
    [
        "кошка cat",
        # Cyrillic ES before Latin "at": a homoglyph spelling is two families.
        "\N{CYRILLIC SMALL LETTER ES}at",
        "고양이 ねこ cat",
        "γάτα кошка",
    ],
)
def test_two_families_are_mixed(text: str) -> None:
    assert _refused(text) == SCRIPT_MIXED


def test_a_latin_extension_letter_is_a_latin_letter_with_no_listed_latin_set() -> None:
    # The listed Latin letter set is retired with the keyword table (decisions 576, 577): no
    # word is read, so a confusable Latin letter hides no denial. The script family decides.
    for text in ("\N{LATIN SMALL LETTER ALPHA}pple", "\N{LATIN SMALL LETTER ESH}ip"):
        assert _refused(text) is None
        assert _script_refusal(text, ALL.scripts) is None
        assert _script_refusal(text, frozenset({"han"})) == SCRIPT_UNSUPPORTED


@pytest.mark.parametrize(
    ("text", "script"), [("кошки ٣", "cyrillic"), ("बिल्ली ३", "devanagari"), ("แมว ๒", "thai")]
)
def test_a_digit_of_any_script_still_refuses_in_the_keyword_not_in_the_surface_gate(
    text: str, script: str
) -> None:
    # The surface gate reads letters only; a numeral character is refused where the keyword
    # is read against the planner's item (``polarity_authority.NUMERAL_CHARACTER``).
    assert _refused(text, frozenset({script})) is None
    original, ledger = _prose(text, [("entity", text, [])])
    keyword_set = build_generation_keyword_set(
        ledger,
        original=original,
        planner_settings=PLANNER,
        settings=retrieval_settings(keyword_scripts=(script,)),
    )
    assert [item.status for item in keyword_set.keywords] == ["query_unsupported"]
    assert not keyword_set.requested


def test_a_joiner_inside_a_word_still_refuses_residual() -> None:
    # Residual R-F2: Persian and Indic spellings with ZWNJ/ZWJ are over-refused (fail-closed).
    assert _refused("می\N{ZERO WIDTH NON-JOINER}خواهم") == CONTROL_CHARACTER


# Space-separated so each sample word is one script (a linter confusable rule).
_SAMPLE = "кошка γάτα قطة แมว ねこ 고양이 熊猫 cat ᏣᎳᎩ ⵜⴰ"


@given(st.text(alphabet=_SAMPLE, min_size=1, max_size=8))
def test_property_an_admitted_keyword_holds_one_configured_family(text: str) -> None:
    families = {letter_script_family(c) for c in text if c.isalpha()}
    for scripts in (frozenset({"cyrillic"}), frozenset({"han", "thai"}), ALL.scripts):
        refusal = _refused(text, scripts)
        (family,) = families if len(families) == 1 else (None,)
        configured = family is not None and family in {canonical_script(name) for name in scripts}
        # Admission needs one configured family; a script refusal never hits one.
        if refusal is None:
            assert configured
        if refusal in SCRIPT_REFUSALS:
            assert not configured


def test_a_cyrillic_prompt_follows_the_ledger_and_a_bound_negative_excludes() -> None:
    gate = KeywordGate(max_characters=128, scripts=frozenset({"cyrillic"}))
    original, ledger = _prose(
        "Кошка без шляпы.",
        [("entity", "Кошка", []), ("negative", "без шляпы", [2]), ("entity", "шляпы", [])],
        negation_quotes={1: "без шляпы"},
    )
    extraction = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=gate,
        max_keywords=8,
    )
    by_id = {item.id: item.text for item in ledger.requirements}
    assert [by_id[item.requirement_id] for item in extraction.requested] == ["Кошка"]
    assert [(by_id[item.requirement_id], item.reason) for item in extraction.excluded] == [
        ("шляпы", "negated")
    ]


def test_an_untyped_cyrillic_negation_is_admitted_residual() -> None:
    # Residual R-F2 (decision 282g): no lexical Cyrillic cue list exists, so a planner that
    # types "без шляпы" (without a hat) as an entity is trusted.
    gate = KeywordGate(max_characters=128, scripts=frozenset({"cyrillic"}))
    original, ledger = _prose("Кошка без шляпы.", [("entity", "Кошка без шляпы", [])])
    extraction = extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=gate,
        max_keywords=8,
    )
    assert [item.query for item in extraction.requested] == ["кошка без шляпы"]


def test_the_configured_scripts_reach_the_keyword_set() -> None:
    # Non-default override: a profile listing cyrillic and thai admits those keywords only.
    settings = retrieval_settings(keyword_scripts=("cyrillic", "thai"))
    assert keyword_gate(settings).scripts == frozenset({"cyrillic", "thai"})
    original, ledger = _prose(
        "Кошка, แมว, cat.",
        [("entity", "Кошка", []), ("entity", "แมว", []), ("entity", "cat", [])],
    )
    keyword_set = build_generation_keyword_set(
        ledger, original=original, planner_settings=PLANNER, settings=settings
    )
    assert [(item.query, item.status) for item in keyword_set.keywords] == [
        ("кошка", "request"),
        ("แมว", "request"),
        ("cat", "query_unsupported"),
    ]


def test_a_keyword_carries_the_planner_offsets_of_its_entity_in_the_prompt_it_came_from() -> None:
    # Decision 446: route A cuts the keyword's sentence from these offsets (no tokenizer).
    text = "nón lá. khăn đóng."
    original, ledger = _prose(text, [("entity", "nón lá", []), ("entity", "khăn đóng", [])])

    keyword_set = build_generation_keyword_set(
        ledger, original=original, planner_settings=PLANNER, settings=retrieval_settings()
    )

    assert [item.query for item in keyword_set.requested] == ["nón lá", "khăn đóng"]
    for item in keyword_set.requested:
        assert item.source_span is not None
        start, end = item.source_span
        assert original.raw_content[start:end] == item.query
