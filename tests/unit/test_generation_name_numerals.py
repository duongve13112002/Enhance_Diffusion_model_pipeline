"""R3-NAME-IDENTITY fix round 1: digit-separator keys (F2), name numerals (decision 380),
syntax quotes versus user quotes (F1) and the prompt-digest binding of P4 (F3).

Fail-closed invariants under test:

- A ``name-key-v1`` key never merges two different numbers: the ASCII digit runs of the text
  equal those of its key, and two numeral tokens never meet across a dropped separator.
- A Roman numeral or number word in NAME form ("Henry VIII", "Apollo Eleven") is a name
  numeral under ``record_match``: it is requested only with a name key, the knowledge
  service must echo the key for an approved label, and an IDENTITY naming exactly the ENTITY
  does not veto it. Counting phrases, the kinship form and ordinary words stay as before.
- Only the user's quotes exempt an identity from the P4 cap; a JSON string delimiter or a
  quote inside an XML tag is syntax in every prompt format.

Labelled doubles only; nothing here is live inference or a live knowledge service.
"""

from __future__ import annotations

import itertools
import json
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.generation_keyword_gate import (
    NumberWaiver,
    number_in_name_position,
    number_position_form,
)
from image_correction.generation_references import GenerationKeyword, GenerationReferenceError
from image_correction.generation_retrieval import _QUOTE_PAIRS, check_identity_unreferenced
from image_correction.generation_retrieval import _wholly_quoted as wholly_quoted
from image_correction.knowledge_name_match import name_key
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import build_structured_requirement_ledger
from tests.unit.auto_reference_doubles import Ref
from tests.unit.test_generation_name_identity import (
    CAP,
    EXEMPT,
    _named_keyword,
    _p4,
    _prose_set,
)
from tests.unit.test_generation_retrieval import Service, _client, _keyword_set, _retrieve
from tests.unit.test_generation_retrieval_attacks import _prose

# F2: a key never merges two different digit sequences.

_DIGITS = "0123456789"


def _oracle_runs(text: str) -> list[str]:
    """Maximal ASCII digit runs, written without the gate's ``digit_runs`` or any regex."""

    return [
        "".join(group)
        for is_digit, group in itertools.groupby(text, key=lambda char: char in _DIGITS)
        if is_digit
    ]


@pytest.mark.parametrize(
    "text",
    [
        "Route 1-10",
        "Route 1 10",
        "Route 1 - 10",
        "Route 1  10",
        "Area 5-1",
        "Area 5 1",
        "Boeing 7 47",
        "Highway 1 10",
        "Route 1\u201310",  # en dash
        "Route 1\u201410",  # em dash
        "Route 1\u201010",  # Unicode hyphen
        "Route 1\u221210",  # minus sign
        "Route 1.10",
        "Route 1/10",
        "Route 1,10",
        "Route 1\u00a010",  # NBSP
        "Route 1\u300010",  # ideographic space
        "Route 1\u200210",  # en space
        "Route 1\u200b10",  # zero-width space
        "Route 1\u00ad10",  # soft hyphen
        "Route 1\u0301-10",  # a nonspacing mark the fold removes, then a hyphen
        "Route 1\u030110",  # a nonspacing mark the fold removes between two digit runs
        "Route 1\u0301 10",
    ],
)
def test_a_separator_between_digits_gives_no_key(text: str) -> None:
    assert name_key(text) is None


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("Route 110", "route|110|"),
        ("Area 51", "area|51|"),
        ("Boeing 747", "boeing|747|"),
        ("Highway 110", "highway|110|"),
        ("Route-110", "route|110|"),
        ("Land mark 81", "landmark|81|"),  # a letter-letter separator is dropped on purpose
        ("A1 B2", "a|1|b|2|"),  # the digit sequence (1, 2) is kept
        ("Henry VIII", "henry|viii|"),
        ("Louis XIV", "louis|xiv|"),
        ("Elizabeth II", "elizabeth|ii|"),
        ("Apollo Eleven", "apollo|eleven|"),
        ("Landmark", "landmark"),
    ],
)
def test_names_keep_their_keys(text: str, key: str) -> None:
    assert name_key(text) == key


@pytest.mark.parametrize(
    "text", ["Louis X IV", "Louis X-IV", "Henry V III", "Henry V  I", "Route 1 V", "Route V 1"]
)
def test_two_numeral_tokens_never_meet_across_a_dropped_separator(text: str) -> None:
    assert name_key(text) is None


def test_distinct_numbers_never_share_a_key_in_the_pinned_pairs() -> None:
    for left, right in [
        ("Route 1-10", "Route 110"),
        ("Area 5-1", "Area 51"),
        ("Boeing 7 47", "Boeing 747"),
        ("Highway 1 10", "Highway 110"),
        ("Henry V III", "Henry VIII"),
        ("Henry 8", "Henry VIII"),
    ]:
        assert name_key(left) is None or name_key(left) != name_key(right)


_FILLERS = [" ", "-", "\u0301", "\u0903", "\u200b", "\u2013", "\u00a0"]
_LABEL_ALPHABET = st.sampled_from([*"abRoutHenyVIX0123456789- ", "\u0301", "\u2013"])


@given(
    st.text(_LABEL_ALPHABET, min_size=1, max_size=14),
    st.lists(st.tuples(st.integers(0, 14), st.sampled_from(_FILLERS)), max_size=4),
)
def test_labels_with_different_digit_sequences_never_share_a_key_property(
    base: str, insertions: list[tuple[int, str]]
) -> None:
    other = base
    for position, filler in insertions:
        other = other[:position] + filler + other[position:]
    for left, right in ((base, other), (other, base)):
        key = name_key(left)
        if key is not None and key == name_key(right):
            assert _oracle_runs(left) == _oracle_runs(right)


@given(st.text(_LABEL_ALPHABET, max_size=14))
def test_a_key_keeps_the_digit_sequence_of_its_text_property(text: str) -> None:
    key = name_key(text)
    if key is not None:
        assert _oracle_runs(text) == _oracle_runs(key)


# Decision 380: name numerals.


def _name(text: str, *, identity: bool = True, **updates: Any) -> Any:
    items: list[Any] = [("entity", text, None)]
    if identity:
        items.append(("identity", text, [0]))
    return _prose_set(f"{text}.", items, **updates)


@pytest.mark.parametrize(
    ("text", "key", "words"),
    [
        ("Henry VIII", "henry|viii|", {"viii"}),
        ("Louis XIV", "louis|xiv|", {"xiv"}),
        ("Elizabeth II", "elizabeth|ii|", {"ii"}),
        ("Apollo Eleven", "apollo|eleven|", {"eleven"}),
        ("henry VIII", "henry|viii|", {"viii"}),
    ],
)
@pytest.mark.parametrize("identity", [True, False])
def test_a_name_numeral_is_a_name_keyed_request(
    text: str, key: str, words: set[str], identity: bool
) -> None:
    keyword_set = _name(text, identity=identity)
    (item,) = keyword_set.keywords
    assert item.status == "request" and item.name_key == key
    assert set(item.waived_numbers) == words and not item.waived_digits
    assert keyword_set.cap_reasons == ()


def test_a_name_numeral_inside_a_sentence_keeps_its_key() -> None:
    keyword_set = _prose_set(
        "portrait of Henry VIII.",
        [
            ("entity", "portrait", None),
            ("entity", "Henry VIII", None),
            ("identity", "Henry VIII", [1]),
            ("relation", "of Henry VIII", [0, 1]),
        ],
    )
    assert [(item.query, item.name_key) for item in keyword_set.requested] == [
        ("portrait", None),
        ("henry viii", "henry|viii|"),
    ]


def test_refuse_mode_keeps_the_pre_380_behaviour() -> None:
    # No key and no naming IDENTITY: a deployment on v1 requests behaves as before 380.
    plain = _name("Henry VIII", identity=False, name_numerals="refuse")
    (item,) = plain.keywords
    assert (item.status, item.name_key, set(item.waived_numbers)) == ("request", None, {"viii"})
    assert not _name("Henry VIII", name_numerals="refuse").requested


def test_a_name_without_a_key_is_never_lifted_under_record_match() -> None:
    # "O'Neil VIII" is in name form but has no name-key-v1 key (an apostrophe), so nothing
    # could match it to a label: it stays refused and capped; ``refuse`` keeps the old lift.
    keyword_set = _name("O'Neil VIII", identity=False)
    assert not keyword_set.requested and keyword_set.cap_reasons
    (item,) = keyword_set.keywords
    assert item.name_key is None and not item.waived_numbers
    legacy = _name("O'Neil VIII", identity=False, name_numerals="refuse")
    assert [(entry.status, entry.name_key) for entry in legacy.keywords] == [("request", None)]


@pytest.mark.parametrize(
    ("text", "items"),
    [
        ("Henry VIII horses.", [("entity", "Henry VIII horses", None)]),
        (
            "Henry VIII horses.",
            [("entity", "Henry VIII horses", None), ("identity", "Henry VIII", [0])],
        ),
        ("Henry VIII apples.", [("entity", "Henry VIII apples", None)]),
        ("Henry VIII and horses.", [("entity", "Henry VIII and horses", None)]),
        ("three kings.", [("entity", "three kings", None)]),
        ("Three Kings.", [("entity", "Three Kings", None)]),
        ("VIII apples.", [("entity", "VIII apples", None)]),
        ("Two dogs.", [("entity", "Two dogs", None)]),
        ("dog two.", [("entity", "dog two", None)]),
        ("Henry viii.", [("entity", "Henry viii", None)]),
        ("Henry Viii.", [("entity", "Henry Viii", None)]),
        ("HENRY VIII.", [("entity", "HENRY VIII", None)]),
        ("Henry Eleven Tower.", [("entity", "Henry Eleven Tower", None)]),
    ],
)
def test_counting_phrases_and_misspelt_numerals_stay_refused(text: str, items: Any) -> None:
    keyword_set = _prose_set(text, items)
    assert not keyword_set.requested
    assert all(item.name_key is None and not item.waived_numbers for item in keyword_set.keywords)
    assert keyword_set.cap_reasons


@pytest.mark.parametrize("text", ["Mix tape", "Civil war", "Dim sum", "Henry I", "Prince V"])
def test_ordinary_words_and_single_letters_are_never_numerals(text: str) -> None:
    keyword_set = _name(text, identity=False)
    (item,) = keyword_set.keywords
    assert item.status == "request"
    assert item.name_key is None and not item.waived_numbers and not item.waived_digits
    assert keyword_set.cap_reasons == ()


@pytest.mark.parametrize("code_point", range(0x2160, 0x2180), ids=lambda value: f"U+{value:04X}")
def test_unicode_roman_numeral_code_points_are_never_names(code_point: int) -> None:
    text = f"Henry {chr(code_point)}"
    assert name_key(text) is None
    for identity in (True, False):
        keyword_set = _name(text, identity=identity)
        assert not keyword_set.requested
        assert all(item.name_key is None for item in keyword_set.keywords)


@pytest.mark.parametrize(
    "text",
    [
        "Henry \u0406\u0406\u0406",  # Cyrillic I
        "Henry \u0399\u0399\u0399",  # Greek Iota
        "\u041denry VIII",  # Cyrillic Ha
        "Henry \u2164III",  # a Roman numeral code point beside Latin
        "\uff28enry VIII",  # fullwidth H
        "Henry\u00a0VIII",  # NBSP
        "Henry\u200bVIII",  # ZWSP
    ],
)
def test_mixed_scripts_and_lookalikes_never_form_the_latin_key(text: str) -> None:
    assert name_key(text) != "henry|viii|"
    for identity in (True, False):
        keyword_set = _name(text, identity=identity)
        assert all(item.name_key != "henry|viii|" for item in keyword_set.keywords)


def test_the_kinship_form_is_no_name_and_stays_unkeyed() -> None:
    keyword_set = _prose_set("ba tôi.", [("entity", "ba tôi", None)])
    (item,) = keyword_set.keywords
    assert (item.status, item.name_key, set(item.waived_numbers)) == ("request", None, {"ba"})


@pytest.mark.parametrize(
    ("raw", "start", "end", "entity", "form"),
    [
        ("Henry VIII.", 6, 10, (0, 10), "name"),
        ("Apollo Eleven.", 7, 13, (0, 13), "name"),
        ("ba tôi", 0, 2, (0, 6), "kinship"),
        ("Henry VIII horses.", 6, 10, (0, 17), None),
        ("VIII apples.", 0, 4, (0, 11), None),
    ],
)
def test_number_position_form_names_the_admitting_form(
    raw: str, start: int, end: int, entity: tuple[int, int], form: str | None
) -> None:
    segment = (0, len(raw))
    assert number_position_form(raw, start, end, entity=entity, segment=segment) == form
    assert number_in_name_position(raw, start, end, entity=entity, segment=segment) is (
        form is not None
    )


def test_the_number_waiver_flag_is_a_boolean() -> None:
    assert NumberWaiver(spans=(frozenset(),), words=frozenset()).named is False
    with pytest.raises(TypeError):
        NumberWaiver(spans=(frozenset(),), words=frozenset(), named="yes")  # type: ignore[arg-type]


def test_a_name_key_may_ride_on_waived_number_words() -> None:
    def keyword(key: str | None, words: frozenset[str]) -> GenerationKeyword:
        return GenerationKeyword(
            keyword_id="G1",
            requirement_id="R1",
            ledger_requirement_id="R1",
            source="original",
            query="henry viii",
            status="request",
            subject="Henry VIII",
            name_key=key,
            waived_numbers=words,
        )

    assert keyword("henry|viii|", frozenset({"viii"})).name_key == "henry|viii|"
    assert keyword(None, frozenset({"viii"})).name_key is None  # the kinship form stays unkeyed
    with pytest.raises(GenerationReferenceError):
        keyword("henry|viii|", frozenset())
    with pytest.raises(GenerationReferenceError):
        _named_keyword("Henry VIII", None, frozenset({"8"}))


def _henry(labels: tuple[str, ...], **ref: Any) -> tuple[Any, Service]:
    keyword_set = _keyword_set("entity:Henry VIII")
    (item,) = keyword_set.keywords
    service = Service({item.requirement_id: [Ref("hv-1", concept_labels=labels, **ref)]})
    return _retrieve(keyword_set, lambda: _client(service)), service


@pytest.mark.parametrize("labels", [("Henry VIII",), ("King of England", "HENRY-VIII")])
def test_an_approved_label_or_alias_sends_the_name_numeral_reference(
    labels: tuple[str, ...],
) -> None:
    outcome, service = _henry(labels)
    body = json.loads(service.requests[0].content)
    assert body["request_version"] == "auto-bundle-request-v2"
    assert [item["name_key"] for item in body["keywords"]] == ["henry|viii|"]
    assert [item.record_id for item in outcome.bundle.references] == ["hv-1"]
    assert outcome.bundle.cap_reasons == ()


@pytest.mark.parametrize(
    ("labels", "state"),
    [
        ((), "active"),
        (("Henry VII",), "active"),
        (("Henry 8",), "active"),  # a digit is never the Roman numeral
        (("Henry V III",), "active"),
        (("Henry VIII",), "withdrawn"),
    ],
)
def test_no_approved_label_with_the_key_is_text_only_and_capped(
    labels: tuple[str, ...], state: str
) -> None:
    outcome, service = _henry(labels, concept_state=state)
    resolution = service.built.bundle.keywords[0]
    assert resolution.name_key == "henry|viii|" and resolution.status == "no_match_above_threshold"
    assert outcome.bundle.references == ()
    assert outcome.bundle.cap_reasons == ("query_unsupported",)


# F1: only the user's quotes exempt an identity (P4).


def _structured(raw: str, declared_format: PromptFormat) -> Any:
    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=declared_format,
    )
    return envelope, build_structured_requirement_ledger(envelope, max_atomic_excerpt_units=4)


def _capped(raw: str, declared_format: PromptFormat, settings: Any) -> bool:
    envelope, ledger = _structured(raw, declared_format)
    assert ledger.coverage_verdict.value == "trusted", ledger.diagnostics
    return check_identity_unreferenced(
        ledger, original=envelope, sent_requirement_ids=(), settings=settings
    )


@pytest.mark.parametrize(
    "raw",
    [
        '{"entity": "cap", "identity": "Nike"}',
        '{"identity": "Elon Musk"}',
        '{"identity": "say \\"SOUP\\" now"}',  # only part of the text is quoted
        '{"identity": "\\"SOUP"}',  # an unmatched user quote
    ],
)
def test_json_string_delimiters_are_not_user_quotes(raw: str) -> None:
    assert _capped(raw, PromptFormat.JSON, EXEMPT) is True
    assert _capped(raw, PromptFormat.JSON, CAP) is True


@pytest.mark.parametrize(
    "raw",
    [
        '{"identity": "\\"SOUP\\""}',  # an escaped straight quote pair
        '{"entity": "sign", "identity": "“SOUP”"}',
        '{"entity": "sign", "identity": "«SOUP»"}',
        '{"entity": "sign", "identity": "「SOUP」"}',
        '{"entity": "sign", "identity": "\\u201cSOUP\\u201d"}',  # escaped curly quotes
        '{"entity": "sign", "identity": "\\u00abSOUP\\u00bb"}',
    ],
)
def test_a_json_value_with_its_own_quote_marks_is_exempt_only_by_profile(raw: str) -> None:
    assert _capped(raw, PromptFormat.JSON, EXEMPT) is False
    assert _capped(raw, PromptFormat.JSON, CAP) is True


def test_tags_keep_the_quotes_the_user_wrote() -> None:
    assert _capped("entity:cap, identity:Nike", PromptFormat.TAGS, EXEMPT) is True
    assert _capped('entity:cap, identity:"Nike"', PromptFormat.TAGS, EXEMPT) is False
    assert _capped('entity:cap, identity:"Nike"', PromptFormat.TAGS, CAP) is True


def test_xml_text_quotes_exempt_and_tag_quotes_do_not() -> None:
    assert _capped("<p><identity>Nike</identity></p>", PromptFormat.XML, EXEMPT) is True
    assert _capped('<p><identity>"SOUP"</identity></p>', PromptFormat.XML, EXEMPT) is False
    assert _capped('<p><identity>"SOUP"</identity></p>', PromptFormat.XML, CAP) is True


def _item(start: int, end: int) -> Any:
    return SimpleNamespace(source=SimpleNamespace(start=start, end=end))


@pytest.mark.parametrize(
    ("raw", "excerpt"),
    [
        ('<p identity="Nike">x</p>', "Nike"),  # an attribute value
        ("<p identity='Nike'>x</p>", "Nike"),
        ('<!-- "Nike" --><p>x</p>', "Nike"),  # a comment
        ('<?pi "Nike"?><p>x</p>', "Nike"),
        ('<p a=">" identity="Nike">x</p>', "Nike"),  # a ">" inside an attribute value
    ],
)
def test_xml_syntax_quotes_never_exempt(raw: str, excerpt: str) -> None:
    start = raw.index(excerpt)
    assert wholly_quoted(raw, PromptFormat.XML, _item(start, start + len(excerpt))) is False


def test_text_quotes_beside_tag_quotes_are_user_text() -> None:
    raw = '<p a="1"><identity>"SOUP"</identity></p>'
    start = raw.index('"SOUP"')
    assert wholly_quoted(raw, PromptFormat.XML, _item(start, start + 6)) is True
    assert wholly_quoted(raw, PromptFormat.XML, _item(start + 1, start + 5)) is True


def test_cdata_quotes_are_user_text() -> None:
    raw = '<p><![CDATA["SOUP"]]></p>'
    start = raw.index('"SOUP"')
    assert wholly_quoted(raw, PromptFormat.XML, _item(start, start + 6)) is True


def test_a_json_escaped_backslash_before_a_delimiter_is_not_a_quote() -> None:
    raw = '{"identity": "a\\\\"}'  # the value is a, then a backslash; the last quote closes it
    start = raw.index("a")
    assert wholly_quoted(raw, PromptFormat.JSON, _item(start, start + 3)) is False


@pytest.mark.parametrize("declared_format", ["yaml", "markdown", None])
def test_an_unknown_format_never_exempts(declared_format: Any) -> None:
    raw = 'cap "SOUP"'
    start = raw.index("SOUP")
    assert wholly_quoted(raw, declared_format, _item(start, start + 4)) is False


@pytest.mark.parametrize(
    ("raw", "start", "end"),
    [
        ('{"identity": "\\"SOUP\\""}', 15, 21),  # starts inside an escape
        ('{"identity": "\\"SOUP\\""}', 14, 21),  # ends inside an escape
        ('{"identity": "\\u201cSOUP\\u201d"}', 17, 30),  # cuts a unicode escape
    ],
)
def test_a_span_that_cuts_a_json_escape_never_exempts(raw: str, start: int, end: int) -> None:
    assert wholly_quoted(raw, PromptFormat.JSON, _item(start, end)) is False


def _inner(opener: str, closer: str, declared_format: PromptFormat) -> str:
    text = f"{opener}SOUP{closer}"
    return text.replace('"', '\\"') if declared_format is PromptFormat.JSON else text


_WRAP = {
    PromptFormat.TAGS: "entity:cap, identity:{}",
    PromptFormat.JSON: '{{"entity": "cap", "identity": "{}"}}',
    PromptFormat.XML: "<p><entity>cap</entity><identity>{}</identity></p>",
}


@pytest.mark.parametrize("declared_format", list(_WRAP))
@pytest.mark.parametrize("pair", list(_QUOTE_PAIRS.items()), ids=lambda pair: "".join(pair))
def test_every_format_and_quote_pair_exempts_only_user_quotes(
    declared_format: PromptFormat, pair: tuple[str, str]
) -> None:
    quoted = _WRAP[declared_format].format(_inner(*pair, declared_format))
    bare = _WRAP[declared_format].format("SOUP")
    mismatched = _WRAP[declared_format].format(_inner(pair[0], "x", declared_format))
    assert _capped(quoted, declared_format, EXEMPT) is False
    assert _capped(quoted, declared_format, CAP) is True
    assert _capped(bare, declared_format, EXEMPT) is True
    assert _capped(mismatched, declared_format, EXEMPT) is True


@pytest.mark.parametrize("pair", list(_QUOTE_PAIRS.items()), ids=lambda pair: "".join(pair))
def test_natural_language_quote_pairs_exempt_only_user_quotes(pair: tuple[str, str]) -> None:
    quoted = f"cap {pair[0]}SOUP{pair[1]}"
    items = [("entity", "cap", None), ("identity", f"{pair[0]}SOUP{pair[1]}", [0])]
    assert _p4(quoted, items, settings=EXEMPT) is False
    assert _p4(quoted, items, settings=CAP) is True
    assert _p4("cap SOUP", [("entity", "cap", None), ("identity", "SOUP", [0])]) is True


# F3: P4 re-checks the ledger-to-prompt binding.


def test_p4_caps_a_ledger_bound_to_another_prompt() -> None:
    envelope, ledger = _prose("Nike cap", [("entity", "cap", None), ("identity", "Nike", [0])])
    foreign = envelope.model_copy(update={"sha256": "b" * 64})
    cap_id = next(item.id for item in ledger.requirements if item.kind.value == "entity")
    kwargs: dict[str, Any] = {"sent_requirement_ids": {cap_id}, "settings": EXEMPT}
    # The reference was sent for the cap, so the bound pair passes; a foreign digest caps.
    assert check_identity_unreferenced(ledger, original=envelope, **kwargs) is False
    assert check_identity_unreferenced(ledger, original=foreign, **kwargs) is True
    # A ledger with no identity has nothing to cap, whatever prompt it is paired with.
    plain, plain_ledger = _prose("red cap", [("entity", "cap", None), ("attribute", "red", [0])])
    other = plain.model_copy(update={"sha256": "b" * 64})
    assert check_identity_unreferenced(plain_ledger, original=other, **kwargs) is False
