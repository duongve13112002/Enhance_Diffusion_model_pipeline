"""R3-NAME-IDENTITY fix rounds 2 and 3: a dropped separator never leaves a numeral boundary
ambiguous, because the key carries the boundary.

Fail-closed invariant under test (F6, the F2 bug class): ``name-key-v1`` drops spaces and
hyphens, so a Roman numeral that gives a letter to the previous word, or takes one from it
("Hari II" and "Har III"), once kept the same compact text. Round 3 writes every numeral piece
(a digit run, a whole token that is a Roman numeral of the gate's range, a whole cardinal
number word) between two ``NUMERAL_MARK`` characters, so the key fixes the numeral pieces of
its text: ``hari|ii|`` and ``har|iii|`` differ, and a glued tail ("HariII", "Levi") is a plain
name token. The knowledge service finds the key in the marked compact form of its query.

The oracles below classify tokens by value and by their own tables; they share no regular
expression with the module.

Labelled doubles only; nothing here is live inference or a live knowledge service.
"""

from __future__ import annotations

import itertools
from typing import Any

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st

from image_correction.generation_keyword_gate import _ROMAN
from image_correction.knowledge_name_match import (
    MAX_NAME_KEY_CHARACTERS,
    NUMERAL_MARK,
    compact_name_text,
    is_name_key,
    name_key,
)
from image_correction.knowledge_text_projection import fold_lexical_text
from image_correction.number_words import CARDINAL_WORDS, VIETNAMESE_CARDINALS
from tests.unit.auto_reference_doubles import Ref
from tests.unit.test_generation_name_identity import _prose_set
from tests.unit.test_generation_retrieval import Service, _client, _keyword_set, _retrieve

_VALUES = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
_STEPS = (
    (1000, "m"),
    (900, "cm"),
    (500, "d"),
    (400, "cd"),
    (100, "c"),
    (90, "xc"),
    (50, "l"),
    (40, "xl"),
    (10, "x"),
    (9, "ix"),
    (5, "v"),
    (4, "iv"),
    (1, "i"),
)


def _render(value: int) -> str:
    out = ""
    for amount, text in _STEPS:
        while value >= amount:
            out += text
            value -= amount
    return out


def _value(text: str) -> int | None:
    """The value of a well-formed Roman numeral (below 4000), else None."""

    if not text:
        return None
    total = 0
    for char, following in zip(text, text[1:] + " ", strict=True):
        if char not in _VALUES:
            return None
        step = _VALUES[char]
        total += -step if step < _VALUES.get(following, 0) else step
    return total if 0 < total < 4000 and _render(total) == text else None


def test_the_roman_oracle_matches_known_values() -> None:
    assert [_value(item) for item in ("iii", "iv", "viii", "xciv", "diii", "iiii", "ixl", "")] == [
        3,
        4,
        8,
        94,
        503,
        None,
        None,
        None,
    ]


_GATE_ROMANS = {_render(number) for number in range(1, 90)}
_NUMBER_KEYS = {fold_lexical_text(word) for word in CARDINAL_WORDS | VIETNAMESE_CARDINALS}


def _oracle_numerals(text: str) -> list[str]:
    """The numeral pieces of ASCII ``text`` by the written rules, with no module code."""

    found: list[str] = []
    for token in text.lower().replace("-", " ").split():
        if token in _GATE_ROMANS or token in CARDINAL_WORDS:
            found.append(token)
            continue
        found.extend(
            "".join(group)
            for is_digit, group in itertools.groupby(token, key=str.isdigit)
            if is_digit
        )
    return found


@pytest.mark.parametrize(
    ("text", "key"),
    [
        # The reviewed collisions now carry their boundary.
        ("Hari II", "hari|ii|"),
        ("Har III", "har|iii|"),
        ("Hal IV", "hal|iv|"),
        ("Hali V", "hali|v|"),
        ("Basil II", "basil|ii|"),
        ("Basi LII", "basi|lii|"),
        ("Alexanderv I", "alexanderv|i|"),
        ("Louisx IV", "louisx|iv|"),
        ("Henry V Iron", "henry|v|iron"),
        ("Henry VI Ron", "henry|vi|ron"),
        # Names the shift guard of round 2 refused keep their keys (decision 380).
        ("Richard III", "richard|iii|"),
        ("William II", "william|ii|"),
        ("Edward VII", "edward|vii|"),
        ("Michael VIII", "michael|viii|"),
        ("Marc IV", "marc|iv|"),
        ("Adam II", "adam|ii|"),
        ("Eric XIV", "eric|xiv|"),
        ("Paul VI", "paul|vi|"),
        # The same spellings through a hyphen, spaces or a removed mark.
        ("Hari-II", "hari|ii|"),
        ("Hari  II", "hari|ii|"),
        ("Hari - II", "hari|ii|"),
        ("Haŕi II", "hari|ii|"),
        # A numeral beside a name that cannot extend it, and a larger numeral is a name piece.
        ("Henry VIII Crown", "henry|viii|crown"),
        ("Alexander VI", "alexander|vi|"),
        ("Louis XIV", "louis|xiv|"),
        ("Mar CIV", "marciv"),
        ("Richar DIII", "richardiii"),
        ("Leonardo Di Caprio", "leonardodicaprio"),
        ("J D Salinger", "jdsalinger"),
        # Digits keep the same key glued to a letter or after any separator.
        ("Landmark 81", "landmark|81|"),
        ("landmark81", "landmark|81|"),
        ("Land mark-81", "landmark|81|"),
        ("A1 B2", "a|1|b|2|"),
        # Two adjacent numerals stay apart from one joined numeral.
        ("Zed 5 Hall", "zed|5|hall"),
    ],
)
def test_the_key_writes_the_numeral_boundary(text: str, key: str) -> None:
    assert name_key(text) == key


@pytest.mark.parametrize(
    ("glued", "separated"),
    [
        ("HariII", "Hari II"),
        ("Hariii", "Har III"),
        ("Levi", "Le VI"),
        ("Taxi", "Ta XI"),
        ("Alexi", "Ale XI"),
        ("HenryVIII", "Henry VIII"),
        ("Henryviii", "Henry VIII"),
        ("Apollofourteen", "Apollo Fourteen"),
        ("Apollofour Teen", "Apollo Four Teen"),
        ("Harixx", "Hari XX"),
        ("Har IXX", "Hari XX"),
        ("Fourteen", "Four Teen"),
        ("Sixty", "Six Ty"),
        ("Unove", "Su Nove"),
        ("Calle Tres", "Calle Tre S"),
    ],
)
def test_a_glued_or_resplit_spelling_never_shares_the_key_of_a_separated_numeral(
    glued: str, separated: str
) -> None:
    left, right = name_key(glued), name_key(separated)
    assert left is not None and right is not None and left != right


@pytest.mark.parametrize(
    ("glued", "mark"),
    [("HariII", False), ("Levi", False), ("HenryVIII", False), ("Henry VIII", True)],
)
def test_a_glued_roman_tail_is_a_plain_name_token(glued: str, mark: bool) -> None:
    assert (NUMERAL_MARK in (name_key(glued) or "")) is mark


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("Apollo Fourteen", "apollo|fourteen|"),
        ("Apollo Four Teen", "apollo|four|teen"),
        ("Route Sixty Six", "route|sixty||six|"),
        ("Su Nove", "su|nove|"),
        ("S Uno Ve", "s|uno|ve"),
        ("Calle Tres", "calle|tres|"),
        ("Apollo Eleven", "apollo|eleven|"),
        ("Henry Eight", "henry|eight|"),
        ("Toa Bốn", "toa|bon|"),
        ("Seven Eleven", "|seven||eleven|"),
    ],
)
def test_a_worded_numeral_is_a_whole_token_between_marks(text: str, key: str) -> None:
    assert name_key(text) == key


def test_the_digit_rules_of_round_one_stay() -> None:
    for text in ("Route 1-10", "Area 5-1", "Boeing 7 47", "Louis X IV", "Henry V III", "Route 1 V"):
        assert name_key(text) is None
    assert name_key("Route 110") == "route|110|" != name_key("Route 11 0")


def test_the_roman_pattern_is_the_gates_range() -> None:
    letters = "ivxl"
    for size in range(1, 7):
        for chars in itertools.product(letters, repeat=size):
            word = "".join(chars)
            marked = NUMERAL_MARK in (name_key(f"Zed {word}") or "")
            if len(word) == 1:
                assert marked == (word in _GATE_ROMANS)
            else:
                assert marked == (_ROMAN.fullmatch(word) is not None)
                assert marked == (word in _GATE_ROMANS)


def test_every_cardinal_number_word_is_marked_and_no_ordinal_is() -> None:
    for word in sorted(_NUMBER_KEYS):
        key = name_key(f"Zed {word}")
        assert key == f"zed|{word}|", word
    for ordinal in ("fifth", "second", "first", "eerste", "nhì"):
        assert NUMERAL_MARK not in (name_key(f"Zed {ordinal}") or "")


def test_the_key_and_the_query_text_share_the_marks() -> None:
    assert compact_name_text("a statue of Henry VIII") == "astatueof" + "henry|viii|"
    assert compact_name_text("Henry VIII crown") == "henry|viii|crown"
    assert compact_name_text("Zed 81") == "zed|81|"
    henry, hari, hariii = name_key("Henry VIII"), name_key("Hari II"), name_key("Hariii")
    assert henry is not None and hari is not None and hariii is not None
    for query in (
        "portrait of Henry VIII, king",
        "Henry VIII.",
        "(Henry VIII)",
        "Henry VIII's crown",
        "“Henry VIII”",
        "Henry-VIII",
    ):
        assert henry in compact_name_text(query), query
    # Punctuation ends a word but never joins two: a key is not found across it.
    assert henry not in compact_name_text("Henry, VIII")
    assert hari not in compact_name_text("Har III.")
    assert hariii in compact_name_text("Hariii.")
    assert NUMERAL_MARK not in compact_name_text("HariII.")


@pytest.mark.parametrize(
    ("key", "valid"),
    [
        ("hari|ii|", True),
        ("hariii", True),
        ("|fourteen|a", True),
        ("landmark|81|", True),
        ("hari|ii", False),  # an unclosed numeral
        ("ha|ri|", False),  # a name piece between marks
        ("|0|l", True),  # the key of "0L"; "0 l" has none, so no re-keying test
        ("x|5|", True),
        ("a|1||eleven|", True),
        ("a|1||2|", False),  # two adjacent numeral tokens have no key
        ("a|i||v|", False),
        ("a1", False),  # a digit run outside marks
        ("|81|", False),  # no letter
        ("|ii|", True),  # a Roman numeral is letters, as a bare "XI" was in round one
        ("Hari|ii|", False),  # not folded
        ("hari||ii|", False),
        ("hari ii", False),
        ("", False),
        ("|", False),
    ],
)
def test_is_name_key_accepts_only_what_name_key_writes(key: str, valid: bool) -> None:
    assert is_name_key(key) is valid


@pytest.mark.parametrize(
    "text", ["0L", "5X", "X5", "Model X5", "Boeing 7X7", "A1 B2", "Henry VIII Eight"]
)
def test_every_written_key_is_a_shape_the_service_accepts(text: str) -> None:
    key = name_key(text)
    assert key is not None and is_name_key(key)


def test_is_name_key_refuses_a_non_string() -> None:
    assert is_name_key(3) is False  # type: ignore[arg-type]


def test_a_key_longer_than_the_bound_is_no_key() -> None:
    assert name_key("a " + " ".join(["bb"] * 70)) is not None
    assert name_key("a " + " ".join(["bb 1"] * 100)) is None
    assert len(name_key("ab " + "1 " * 20 + "ab") or "") <= MAX_NAME_KEY_CHARACTERS


_NAMES = ["har", "hari", "hal", "hali", "basi", "basil", "le", "levi", "teen", "lex", "iron"]
_NAMES += ["ron", "mar", "marc", "civ", "ha", "xa", "ed", "su", "tre", "ty", "nove", "uno"]
_ROMANS = sorted(_GATE_ROMANS)
_WORDS = ["four", "fourteen", "six", "sixty", "eleven", "one", "tres", "nove"]
_DIGIT_TOKENS = ["5", "81", "110", "a8", "x5", "7x", "s23"]  # incl. letter-digit glued (F8)
_TOKENS = st.sampled_from([*_NAMES, *_ROMANS, *_WORDS, *_DIGIT_TOKENS])
_JOINERS = st.sampled_from([" ", "-", "  ", " - ", ""])
_CASES = st.sampled_from(["lower", "upper", "title"])


def _case(token: str, how: str) -> str:
    return {"lower": token.lower(), "upper": token.upper(), "title": token.title()}[how]


@given(tokens=st.lists(_TOKENS, min_size=1, max_size=5), joiner=_JOINERS, case=_CASES)
def test_every_written_key_is_a_shape_the_service_accepts_property(
    tokens: list[str], joiner: str, case: str
) -> None:
    key = name_key(joiner.join(_case(token, case) for token in tokens))
    if key is not None:
        assert is_name_key(key)


_HOSTILE = st.text(
    st.sampled_from([*"aAxXlLvViI58 -|.,", "\u0301", "\u2013", "\u0663", "\u2166"]),
    max_size=14,
)


@given(_HOSTILE)
def test_every_key_written_for_hostile_text_passes_is_name_key_property(text: str) -> None:
    key = name_key(text)
    if key is not None:
        assert is_name_key(key)


@given(_HOSTILE)
def test_only_numeral_pieces_write_marks_in_the_query_text_property(text: str) -> None:
    """Whatever the query holds (a literal ``|`` too), the marks wrap only whole numerals."""

    parts = compact_name_text(text).split(NUMERAL_MARK)
    assert len(parts) % 2 == 1
    for numeral in parts[1::2]:
        assert (numeral.isascii() and numeral.isdigit()) or numeral in _GATE_ROMANS | _NUMBER_KEYS


@pytest.mark.parametrize(
    "text",
    ["Audi A8 L", "Audi A6 L", "Model X5 V", "Galaxy S23 L", "Windows11 X", "X 8V", "x7 - ii"],
)
def test_two_numeral_pieces_with_no_name_between_have_no_key(text: str) -> None:
    assert name_key(text) is None


@pytest.mark.parametrize(
    ("text", "key"),
    [("Audi A8", "audia|8|"), ("Audi A8 Long", "audia|8|long"), ("Audi A8L", "audia|8|l")],
)
def test_a_digit_run_beside_a_name_keeps_its_key(text: str, key: str) -> None:
    assert name_key(text) == key and is_name_key(key)


@pytest.mark.parametrize(
    "query",
    ["Hari|II5", "Hari|ii5", "Hari|IIx", "(Hari|II5)"],
)
def test_a_literal_mark_in_the_query_never_forges_a_numeral(query: str) -> None:
    assert "hari|ii|" not in compact_name_text(query)


def test_a_literal_mark_in_the_query_is_a_separator() -> None:
    assert compact_name_text("Hari|II") == compact_name_text("Hari II") == "hari|ii|"
    assert name_key("Hari|II") is None  # a key's own text never holds one


@given(
    tokens=st.lists(_TOKENS, min_size=1, max_size=5),
    first=st.lists(_JOINERS, min_size=5, max_size=5),
    second=st.lists(_JOINERS, min_size=5, max_size=5),
    case=_CASES,
)
def test_one_token_list_with_other_separators_keeps_its_numerals_property(
    tokens: list[str], first: list[str], second: list[str], case: str
) -> None:
    """Texts that share a key have the same numeral pieces, whatever the separators."""

    def render(joiners: list[str]) -> str:
        return "".join(
            _case(token, case) + (joiners[index] if index < len(tokens) - 1 else "")
            for index, token in enumerate(tokens)
        )

    left, right = render(first), render(second)
    key_left, key_right = name_key(left), name_key(right)
    if key_left is not None and key_left == key_right:
        assert _oracle_numerals(left) == _oracle_numerals(right)


@given(
    tokens=st.lists(_TOKENS, min_size=2, max_size=5),
    index=st.integers(0, 3),
    amount=st.integers(1, 6),
    toward_left=st.booleans(),
    separator=st.sampled_from([" ", "-", " - "]),
    case=_CASES,
)
def test_a_boundary_shift_never_shares_a_key_with_other_numerals_property(
    tokens: list[str], index: int, amount: int, toward_left: bool, separator: str, case: str
) -> None:
    """Moving characters across one boundary ("Har III" to "Hari II") changes the key."""

    index %= len(tokens) - 1
    before, after = tokens[index], tokens[index + 1]
    if toward_left:
        amount %= len(after)
        assume(amount)
        moved = [before + after[:amount], after[amount:]]
    else:
        amount %= len(before)
        assume(amount)
        moved = [before[:-amount], before[-amount:] + after]
    shifted = [*tokens[:index], *moved, *tokens[index + 2 :]]
    left = separator.join(_case(token, case) for token in tokens)
    right = separator.join(_case(token, case) for token in shifted)
    key_left, key_right = name_key(left), name_key(right)
    if key_left is not None and key_left == key_right:
        assert _oracle_numerals(left) == _oracle_numerals(right)


@given(
    left=st.text(st.sampled_from(list("hairlvxcdmbse")), min_size=1, max_size=5),
    number=st.integers(2, 89),
    cut=st.integers(1, 8),
    separator=st.sampled_from([" ", "-", "  ", " - "]),
)
def test_a_numeral_taking_letters_from_the_name_has_another_key_property(
    left: str, number: int, cut: int, separator: str
) -> None:
    """P = ``left | N`` and Q = ``left + N[:k] | N[k:]`` compact alike; their keys differ."""

    numeral = _render(number)
    size = cut % len(numeral)
    assume(size > 0)
    assert _value(numeral) == number
    first = name_key(f"{left}{separator}{numeral.upper()}")
    second = name_key(f"{left}{numeral[:size]}{separator}{numeral[size:].upper()}")
    assume(first is not None and second is not None)
    assert first != second


@given(
    token=st.text(st.sampled_from(list("habsre")), min_size=1, max_size=4),
    number=st.integers(1, 89),
    case=_CASES,
)
def test_a_glued_roman_tail_never_produces_a_numeral_token_property(
    token: str, number: int, case: str
) -> None:
    assume(token not in _NUMBER_KEYS)
    glued = _case(token + _render(number), case)
    assume(glued.lower() not in _NUMBER_KEYS and glued.lower() not in _GATE_ROMANS)
    key = name_key(glued)
    assert key == glued.lower() and NUMERAL_MARK not in key
    separated = name_key(f"{_case(token, case)} {_case(_render(number), case)}")
    assert separated == f"{token}|{_render(number)}|" and separated != key


@given(
    token=st.text(st.sampled_from(list("habsre")), min_size=1, max_size=4),
    word=st.sampled_from(_WORDS),
)
def test_a_glued_number_word_never_produces_a_numeral_token_property(token: str, word: str) -> None:
    assume(token not in _NUMBER_KEYS)
    glued = token + word
    assume(glued not in _NUMBER_KEYS)
    key = name_key(glued)
    assert key == glued and NUMERAL_MARK not in key
    assert name_key(f"{token} {word}") == f"{token}|{word}|"


def _name(text: str, **updates: Any) -> Any:
    return _prose_set(f"{text}.", [("entity", text, None)], **updates)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("Hari II", "hari|ii|"),
        ("Richard III", "richard|iii|"),
        ("William II", "william|ii|"),
        ("Edward VII", "edward|vii|"),
        ("Michael VIII", "michael|viii|"),
        ("Apollo Eleven", "apollo|eleven|"),
        ("Apollo Fourteen", "apollo|fourteen|"),
        ("Har III", "har|iii|"),
    ],
)
def test_a_numeral_name_is_a_keyed_request(text: str, key: str) -> None:
    keyword_set = _name(text)
    (item,) = keyword_set.keywords
    assert item.status == "request" and item.name_key == key
    assert keyword_set.cap_reasons == ()


def test_the_refuse_mode_is_not_touched_by_the_boundary_key() -> None:
    (item,) = _name("Hari II", name_numerals="refuse").keywords
    assert (item.status, item.name_key) == ("request", None)


def _retrieved(entity: str, labels: tuple[str, ...]) -> tuple[Any, Service]:
    keyword_set = _keyword_set(f"entity:{entity}")
    (item,) = keyword_set.keywords
    service = Service({item.requirement_id: [Ref("ref-1", concept_labels=labels)]})
    return _retrieve(keyword_set, lambda: _client(service)), service


@pytest.mark.parametrize(
    ("prompt", "label"),
    [
        ("Har III", "Hari II"),  # the reviewed wrong reference: Hari II sent for Har III
        ("Hari II", "Har III"),
        ("Basi LII", "Basil II"),
        ("Basil II", "Basi LII"),
        ("Hal IV", "Hali V"),
        ("Richard III", "Richar DIII"),
        ("Henry VIII", "HenryVIII"),
        ("Hari II", "HariII"),
        ("Le VI", "Levi"),
        ("Apollo Fourteen", "Apollo Four Teen"),
        ("Hari XX", "Har IXX"),
    ],
)
def test_a_label_with_another_numeral_boundary_never_sends_its_reference(
    prompt: str, label: str
) -> None:
    outcome, _ = _retrieved(prompt, (label,))
    assert outcome.bundle.references == ()
    assert outcome.bundle.cap_reasons == ("query_unsupported",)


@pytest.mark.parametrize(
    "name",
    [
        "Har III",
        "Hari II",
        "Edward VII",
        "William II",
        "Richard III",
        "Michael VIII",
        "Paul VI",
        "Apollo Fourteen",
        "Apollo Eleven",
    ],
)
def test_the_same_spelling_still_sends_the_reference_on_the_echo(name: str) -> None:
    outcome, service = _retrieved(name, (name.upper(),))
    assert [item.record_id for item in outcome.bundle.references] == ["ref-1"]
    assert outcome.bundle.cap_reasons == ()
    assert service.built.bundle.keywords[0].name_key == name_key(name)
