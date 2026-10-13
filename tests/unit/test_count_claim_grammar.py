"""R3-COUNT-READING attempt 3: the claim grammar is a closed allowlist (decision 130).

The oracle does not parse. It enumerates every shape of the grammar from the public
``GRAMMARS`` tables, with ``#`` for a numeral, and looks a text up among them: a token
sequence reads as a claim exactly when its shape is enumerated, and any token outside the
allowlist makes the text unreadable. ``test_the_oracle_assumptions_hold`` checks what the
lookup takes for granted: the vocabulary's numerals read alone, and no other vocabulary token
reads as a numeral or shares a marker word or character.
"""

from __future__ import annotations

import functools
import itertools
import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.add_counts import COUNT_VALUE_MAX, numeral_tokens
from image_correction.count_claims import GRAMMARS, ClaimKind, CountClaim, Grammar, read_claim
from image_correction.count_numerals import fold_text, numeral_prefix, phrase_value
from image_correction.observation_audit import english_cardinal_phrase

E, L, M, R = ClaimKind.EXACT, ClaimKind.AT_LEAST, ClaimKind.AT_MOST, ClaimKind.RANGE
NUM = "#"
SPAN = "#-#"  # one spaced token "2-4"
SPACED = tuple(code for code, grammar in GRAMMARS.items() if grammar.spaced)
CHARS = tuple(code for code, grammar in GRAMMARS.items() if not grammar.spaced)

# Test-only vocabulary. Range dashes and tildes, with forms NFKC folds into them.
DASHES = "-‐‑‒–—−－"  # noqa: RUF001 (the dashes under test)
TILDES = "~〜～"  # noqa: RUF001 (the tildes under test)
_DASH_FOLD = str.maketrans({**dict.fromkeys(DASHES, "-"), **dict.fromkeys(TILDES, "~")})
ENDS = ("", ".", "!", "。")
DIGITS = {"0": 0, "2": 2, "3": 3, "12": 12}
HAN = {"两": 2, "三": 3, "十二": 12}
# Never part of the grammar: verbs, adjectives, nouns, quantity words, other dashes.
FOREIGN_WORDS = (
    "added", "red", "on", "table", "each", "pairs", "dozen", "remove", "big", "around",
    "nearly", "approximately", "追", "ещё", "―", "〰",
)  # fmt: skip
FOREIGN_MARKS = ("红", "桌", "赤", "追", "빨", "x", "@", "―", "〰", "+")
# Signs glued to a token: comparison, list and bracket signs.
SIGNS = ("<", ">", "≤", "≥", "+", "±", ":", ";", ",", "?", "*", "/", "(", ")", "%", "x")
# Markers the oracle leaves out: "최소한" ends in 한, the Korean numeral "one" before a
# counter, so "최소한마리" reads "at least one" (최소 + 한마리), and this oracle knows no Korean
# word numeral.
LEFT_OUT = frozenset({"최소한"})
_NUMERAL_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")


@dataclass(frozen=True)
class Case:
    entity: str
    numerals: Mapping[str, int]  # word numerals of a spaced language


CASES = {
    "en": Case("mugs", {"two": 2, "three": 3, "twelve": 12}),
    "vi": Case("mèo", {"hai": 2, "ba": 3}),
    "id": Case("kucing", {"dua": 2, "tiga": 3}),
    "ru": Case("кошки", {"две": 2, "три": 3}),
    "de": Case("katzen", {"zwei": 2, "drei": 3}),
    "es": Case("gatos", {"dos": 2, "tres": 3}),
    "pt": Case("gatos", {"dois": 2, "três": 3}),
    "it": Case("gatti", {"due": 2, "tre": 3}),
    "fr": Case("chats", {"deux": 2, "trois": 3}),
    "zh": Case("猫", {}),
    "ja": Case("猫", {}),
    "ko": Case("고양이", {}),
    "th": Case("แมว", {}),
}


def _markers(grammar: Grammar) -> list[str]:
    """Every non-empty marker string of one grammar."""

    found: list[str] = []
    for table in (grammar.leads, grammar.after_numeral, grammar.at_end):
        found.extend(marker for markers in table.values() for marker in markers)
    found.extend(part for pair in grammar.ranges for part in pair)
    for markers in (
        grammar.counters,
        grammar.existentials,
        grammar.determiners,
        grammar.linkers,
        grammar.subject_markers,
        grammar.endings,
    ):
        found.extend(markers)
    return [marker for marker in found if marker and marker not in LEFT_OUT]


def _agree(*kinds: ClaimKind, explicit: bool = False) -> ClaimKind | None:
    """The at-least and at-most markers of one text must agree; exact markers are neutral.

    An explicit exact lead takes no other marker ("exactly two or more" reads as nothing).
    """

    named = {kind for kind in kinds if kind is not E}
    if len(named) > 1 or (explicit and named):
        return None
    return named.pop() if named else E


def _claim(kind: ClaimKind, values: Sequence[int]) -> CountClaim | None:
    if kind is R:
        low, high = values
        return CountClaim(R, low=low, high=high) if low <= high else None
    (value,) = values
    if kind is L:
        return CountClaim(L, low=value)
    if kind is M:
        return CountClaim(M, high=value)
    return CountClaim(E, low=value, high=value)


def _spaced_reading(code: str, words: Sequence[str]) -> int | None:
    """What the public numeral readers make of ``words`` in one spaced language."""

    if code == "en":
        value = english_cardinal_phrase(words)
        return value if value is not None and 0 < value <= COUNT_VALUE_MAX else None
    # A numeral word is letters only (the ``count_claims`` grammar).
    if not all(_NUMERAL_WORD.fullmatch(word) for word in words):
        return None
    return phrase_value(code, words)


@functools.cache
def _word_numerals(code: str) -> dict[str, dict[str, int]]:
    """Each word numeral of the case, with its value in every spaced language reading it."""

    readings: dict[str, dict[str, int]] = {}
    for word in CASES[code].numerals:
        values = {other: _spaced_reading(other, [word]) for other in SPACED}
        readings[word] = {other: value for other, value in values.items() if value is not None}
    return readings


@functools.cache
def _spaced_words(code: str) -> tuple[str, ...]:
    """The tokens of a spaced case: its grammar's marker words, entity, numerals, dashes."""

    words = {word for marker in _markers(GRAMMARS[code]) for word in marker.split()}
    words.update(CASES[code].entity.split())
    words.update(CASES[code].numerals)
    words.update(DIGITS)
    return tuple(sorted(words)) + tuple(DASHES + TILDES)


@functools.cache
def _char_tokens(code: str) -> tuple[str, ...]:
    """The tokens of a character-script case: marker strings, entity, numerals, dashes."""

    tokens = {*_markers(GRAMMARS[code]), CASES[code].entity, *DIGITS, *HAN}
    return tuple(sorted(tokens)) + tuple(DASHES + TILDES)


@functools.cache
def _spaced_shapes(
    code: str,
) -> tuple[dict[tuple[str, ...], set[tuple[str, ClaimKind]]], list[tuple[str, ...]]]:
    """Every spaced-grammar shape the case's words can spell, union over the languages."""

    vocabulary = set(_spaced_words(code)) if code in SPACED else {CASES[code].entity}
    entity = tuple(CASES[code].entity.split())
    shapes: dict[tuple[str, ...], set[tuple[str, ClaimKind]]] = defaultdict(set)

    def usable(marker: str) -> bool:
        return all(word in vocabulary for word in marker.split())

    def optional(markers: Iterable[str]) -> list[tuple[str, ...]]:
        return [(), *(tuple(m.split()) for m in markers if m and usable(m))]

    def kinds(
        table: Mapping[ClaimKind, tuple[str, ...]],
    ) -> list[tuple[ClaimKind, tuple[str, ...]]]:
        found: list[tuple[ClaimKind, tuple[str, ...]]] = [(E, ())]
        for kind, markers in table.items():
            found.extend((kind, tuple(m.split())) for m in markers if m and usable(m))
        return found

    for other in SPACED:
        grammar = GRAMMARS[other]
        leads, afters, at_ends = (
            kinds(grammar.leads),
            kinds(grammar.after_numeral),
            kinds(grammar.at_end),
        )
        spans = [(SPAN,)] + [
            (*opening.split(), NUM, *join.split(), NUM)
            for opening, join in grammar.ranges
            if usable(opening) and usable(join)
        ]
        for existential, ending, counter, noun, determiner in itertools.product(
            optional(grammar.existentials),
            optional(grammar.endings),
            optional(grammar.counters),
            ((), entity),
            optional(grammar.determiners),
        ):
            for (lead_kind, lead), (after_kind, after), (end_kind, at_end) in itertools.product(
                leads, afters, at_ends
            ):
                kind = _agree(
                    lead_kind, after_kind, end_kind, explicit=lead_kind is E and bool(lead)
                )
                if kind is not None:
                    shape = (
                        *existential, *lead, *determiner, NUM, *after, *counter, *noun,
                        *at_end, *ending,
                    )  # fmt: skip
                    shapes[shape].add((other, kind))
            for span in spans:
                shapes[(*existential, *determiner, *span, *counter, *noun, *ending)].add((other, R))
    return dict(shapes), sorted(shapes)


@functools.cache
def _char_shapes(code: str) -> tuple[dict[str, set[ClaimKind]], list[tuple[str, ...]]]:
    """Every character-grammar string the case's tokens can spell, union over the languages."""

    tokens = _char_tokens(code) if code in CHARS else (CASES[code].entity,)
    alphabet = {character for token in tokens for character in token.translate(_DASH_FOLD)}
    entity = CASES[code].entity.replace(" ", "")
    shapes: dict[str, set[ClaimKind]] = defaultdict(set)
    members: list[tuple[str, ...]] = []

    def usable(marker: str) -> bool:
        return set(marker) <= alphabet

    def optional(markers: Iterable[str]) -> list[str]:
        return ["", *(m for m in markers if m and usable(m))]

    def add(pieces: tuple[str, ...], kind: ClaimKind) -> None:
        key = "".join(pieces)
        if key not in shapes:
            members.append(tuple(piece for piece in pieces if piece))
        shapes[key].add(kind)

    for other in CHARS:
        grammar = GRAMMARS[other]
        leads = [(kind, m) for kind, ms in grammar.leads.items() for m in ms if usable(m)]
        afters = [(E, "")] + [
            (kind, m) for kind, ms in grammar.after_numeral.items() for m in ms if m and usable(m)
        ]
        counters = optional(grammar.counters)
        counts: list[tuple[tuple[str, ...], ClaimKind]] = []
        for (lead_kind, lead), counter, (after_kind, after) in itertools.product(
            leads, counters, afters
        ):
            kind = _agree(lead_kind, after_kind, explicit=lead_kind is E and bool(lead))
            if kind is not None:
                counts.append(((lead, NUM, counter, after), kind))
        joins = {join for _, join in grammar.ranges if join and usable(join)}
        for low_counter, join, high_counter in itertools.product(counters, sorted(joins), counters):
            counts.append(((NUM, low_counter, join, NUM, high_counter), R))
        for opening, join in grammar.ranges:
            if opening and usable(opening) and usable(join):
                for low_counter, high_counter in itertools.product(counters, counters):
                    counts.append(((opening, NUM, low_counter, join, NUM, high_counter), R))
        endings = optional(grammar.endings)
        closes = [(ending,) for ending in endings] + [
            (marker, ending)
            for marker in optional(grammar.subject_markers)[1:]
            for ending in endings[1:]
        ]
        for existential in optional(grammar.existentials):
            for determiner, (count, kind) in itertools.product(
                optional(grammar.determiners), counts
            ):
                for ending in endings:
                    add((existential, determiner, *count, ending), kind)
                for linker, close in itertools.product(optional(grammar.linkers), closes):
                    add((existential, determiner, *count, linker, entity, *close), kind)
            for marker, (count, kind), ending in itertools.product(
                optional(grammar.subject_markers), counts, endings
            ):
                add((existential, entity, marker, *count, ending), kind)
    return dict(shapes), members


def _char_script(text: str) -> bool:
    """Whether ``text`` has a Han, kana, Hangul or Thai character (the character grammars)."""

    prefixes = ("CJK UNIFIED", "HIRAGANA", "KATAKANA", "HANGUL", "THAI")
    return any(unicodedata.name(character, "").startswith(prefixes) for character in text)


def _normal(text: str) -> str:
    folded = " ".join(fold_text(text).translate(_DASH_FOLD).split())
    return re.sub(r"(?<=\d)\s*([-~])\s*(?=\d)", r"\1", folded).strip(" .!。")


def _spaced_claims(code: str, words: Sequence[str]) -> set[CountClaim]:
    shape: list[str] = []
    slots: list[tuple[int, ...] | dict[str, int]] = []
    numerals = _word_numerals(code)
    for word in words:
        span = re.fullmatch(r"(\d+)[-~](\d+)", word)
        if word in DIGITS:
            shape.append(NUM)
            slots.append((DIGITS[word],))
        elif span is not None and span[1] in DIGITS and span[2] in DIGITS:
            shape.append(SPAN)
            slots.append((DIGITS[span[1]], DIGITS[span[2]]))
        elif word in numerals:
            shape.append(NUM)
            slots.append(numerals[word])
        else:
            shape.append(word)
    claims: set[CountClaim] = set()
    for other, kind in _spaced_shapes(code)[0].get(tuple(shape), ()):
        values: list[int] = []
        for slot in slots:
            if isinstance(slot, dict):
                if other not in slot:
                    break
                values.append(slot[other])
            else:
                values.extend(slot)
        else:
            if (claim := _claim(kind, values)) is not None:
                claims.add(claim)
    return claims


def _char_claims(code: str, text: str) -> set[CountClaim]:
    pieces: list[str] = []
    values: list[int] = []
    numerals = {**DIGITS, **HAN}
    start = 0
    while start < len(text):
        end = start
        while end < len(text) and numeral_tokens(text[end]):  # the I2 numeral characters
            end += 1
        if end == start:
            pieces.append(text[start])
            start += 1
            continue
        # A character-script case never puts two numerals side by side (``_clean``); a run
        # of a spaced case is read here only beside a foreign token, which no shape holds.
        if (value := numerals.get(text[start:end])) is None:
            return set()
        pieces.append(NUM)
        values.append(value)
        start = end
    kinds = _char_shapes(code)[0].get("".join(pieces), set())
    return {claim for kind in kinds if (claim := _claim(kind, values)) is not None}


def expected_claim(code: str, text: str) -> CountClaim | None:
    """The oracle: the one claim the enumerated shapes give ``text``, else ``None``."""

    folded = _normal(text)
    claims = _spaced_claims(code, folded.split())
    if _char_script(folded):
        claims |= _char_claims(code, folded.replace(" ", ""))
    return claims.pop() if len(claims) == 1 else None


def _is_numeral(code: str, token: str) -> bool:
    return token in DIGITS or token in HAN or token in CASES[code].numerals


def _text(code: str, tokens: Sequence[str], separator: str, end: str) -> str:
    return (" " if code in SPACED else separator).join(tokens) + end


def _clean(code: str, tokens: list[str]) -> list[str]:
    """Without a numeral right after another (written together they would be one number)."""

    if code in SPACED:
        return tokens
    kept: list[str] = []
    for token in tokens:
        if not (kept and _is_numeral(code, kept[-1]) and _is_numeral(code, token)):
            kept.append(token)
    return kept


def _draw_member(data: st.DataObject, code: str) -> list[str]:
    """An enumerated shape with drawn numerals and dashes, as tokens."""

    members = _spaced_shapes(code)[1] if code in SPACED else _char_shapes(code)[1]
    shape = members[data.draw(st.integers(0, len(members) - 1))]
    numerals = [*DIGITS, *CASES[code].numerals] if code in SPACED else [*DIGITS, *HAN]
    tokens: list[str] = []
    for piece in shape:
        if piece == NUM:
            tokens.append(data.draw(st.sampled_from(numerals)))
        elif piece == SPAN:
            low, high = (
                data.draw(st.sampled_from(sorted(DIGITS))),
                data.draw(st.sampled_from(sorted(DIGITS))),
            )
            dash = data.draw(st.sampled_from(DASHES + TILDES))
            spaced = data.draw(st.booleans())
            tokens.extend([low, dash, high] if spaced else [f"{low}{dash}{high}"])
        elif piece in ("-", "~"):
            tokens.append(data.draw(st.sampled_from(DASHES if piece == "-" else TILDES)))
        else:
            tokens.append(piece)
    return tokens


def _draw_tokens(data: st.DataObject, code: str) -> list[str]:
    vocabulary = (_spaced_words(code) if code in SPACED else _char_tokens(code)) + (
        FOREIGN_WORDS if code in SPACED else FOREIGN_MARKS
    )
    token = st.sampled_from(vocabulary)
    if data.draw(st.booleans()):
        return _clean(code, data.draw(st.lists(token, min_size=1, max_size=8)))
    tokens = _draw_member(data, code)
    for _ in range(data.draw(st.integers(0, 2))):
        operation = data.draw(st.sampled_from(("insert", "delete", "replace")))
        if operation == "insert":
            tokens.insert(data.draw(st.integers(0, len(tokens))), data.draw(token))
        elif tokens:
            position = data.draw(st.integers(0, len(tokens) - 1))
            if operation == "delete":
                del tokens[position]
            else:
                tokens[position] = data.draw(token)
    return _clean(code, tokens)


@pytest.mark.parametrize("code", sorted(CASES))
@given(data=st.data())
def test_a_text_reads_as_a_claim_exactly_when_its_shape_is_in_the_grammar(
    code: str, data: st.DataObject
) -> None:
    tokens = _draw_tokens(data, code)
    separator = data.draw(st.sampled_from(("", " ")))
    text = _text(code, tokens, separator, data.draw(st.sampled_from(ENDS)))
    assert read_claim(text, [CASES[code].entity]) == expected_claim(code, text), text


def _draw_read_member(data: st.DataObject, code: str) -> tuple[list[str], CountClaim]:
    for _ in range(50):
        tokens = _clean(code, _draw_member(data, code))
        claim = expected_claim(code, _text(code, tokens, "", ""))
        if claim is not None:
            return tokens, claim
    pytest.fail(f"{code}: no readable member drawn")


@pytest.mark.parametrize("code", sorted(CASES))
@given(data=st.data())
def test_any_token_outside_the_allowlist_makes_a_claim_unreadable(
    code: str, data: st.DataObject
) -> None:
    tokens, claim = _draw_read_member(data, code)
    entity = [CASES[code].entity]
    assert read_claim(_text(code, tokens, "", ""), entity) == claim
    foreign = data.draw(st.sampled_from(FOREIGN_WORDS if code in SPACED else FOREIGN_MARKS))
    tokens.insert(data.draw(st.integers(0, len(tokens))), foreign)
    text = _text(code, tokens, data.draw(st.sampled_from(("", " "))), "")
    assert read_claim(text, entity) is None, text


@pytest.mark.parametrize("code", SPACED)
@given(data=st.data())
def test_a_sign_glued_to_any_token_makes_a_claim_unreadable(code: str, data: st.DataObject) -> None:
    tokens, _ = _draw_read_member(data, code)
    position = data.draw(st.integers(0, len(tokens) - 1))
    sign = data.draw(st.sampled_from(SIGNS))
    tokens[position] = (
        sign + tokens[position] if data.draw(st.booleans()) else tokens[position] + sign
    )
    text = _text(code, tokens, " ", "")
    assert read_claim(text, [CASES[code].entity]) is None, text


# A sign glued to a word numeral vanished in the letter-run reader: "<deux chats" ("fewer than
# two cats") read as exactly two (attempt-3 finding, class: unread characters of a numeral).
@pytest.mark.parametrize(
    ("text", "entity"),
    [
        ("<deux chats", "chats"),
        ("deux> chats", "chats"),
        ("≤deux chats", "chats"),
        ("hai+ con mèo", "mèo"),
        ("dos+ gatos", "gatos"),
        ("±три кошки", "кошки"),
        ("deux: chats", "chats"),
        ("2x katzen", "katzen"),
        ("zwei% katzen", "katzen"),
        ("au moins <deux chats", "chats"),
        ("entre deux et <trois chats", "chats"),
    ],
)
def test_a_sign_glued_to_a_word_numeral_is_unreadable(text: str, entity: str) -> None:
    assert read_claim(text, [entity]) is None


def test_a_sign_glued_to_the_bound_entity_number_is_unreadable() -> None:
    assert read_claim("deux chats", ["<deux chats"]) is None
    assert read_claim("deux chats", ["deux chats"]) == CountClaim(E, low=2, high=2)
    assert read_claim("vingt-deux chats", ["chats"]) == CountClaim(E, low=22, high=22)


def _non_exact(table: Mapping[ClaimKind, tuple[str, ...]]) -> list[tuple[ClaimKind, str]]:
    return [
        (kind, marker) for kind, markers in table.items() if kind is not E for marker in markers
    ]


# An at-least and an at-most marker in one text state no total ("at least two mugs or fewer").
@pytest.mark.parametrize("code", sorted(CASES))
def test_markers_of_two_kinds_make_a_claim_unreadable(code: str) -> None:
    grammar, noun = GRAMMARS[code], CASES[code].entity
    leads, afters, ends = map(_non_exact, (grammar.leads, grammar.after_numeral, grammar.at_end))
    if grammar.spaced:
        singles = [
            *((kind, f"{marker} 2 {noun}") for kind, marker in leads),
            *((kind, f"2 {marker} {noun}") for kind, marker in afters),
            *((kind, f"2 {noun} {marker}") for kind, marker in ends),
        ]
        pairs = [
            *(
                (k1, k2, f"{m1} 2 {m2} {noun}")
                for (k1, m1), (k2, m2) in itertools.product(leads, afters)
            ),
            *(
                (k1, k2, f"{m1} 2 {noun} {m2}")
                for (k1, m1), (k2, m2) in itertools.product(leads, ends)
            ),
            *(
                (k1, k2, f"2 {m1} {noun} {m2}")
                for (k1, m1), (k2, m2) in itertools.product(afters, ends)
            ),
        ]
    else:
        singles = [
            *((kind, f"{marker}2{noun}") for kind, marker in leads),
            *((kind, f"2{marker}{noun}") for kind, marker in afters),
        ]
        pairs = [
            (k1, k2, f"{m1}2{m2}{noun}") for (k1, m1), (k2, m2) in itertools.product(leads, afters)
        ]
    for kind, text in singles:
        assert read_claim(text, [noun]) == _claim(kind, (2,)), text
    disagreeing = [text for k1, k2, text in pairs if k1 is not k2]
    assert disagreeing
    for text in disagreeing:
        assert read_claim(text, [noun]) is None, text


# The bound entities must name one subject (PM decision d): two nouns, or one entity the grammar
# refuses, leave every claim unread.
@pytest.mark.parametrize(
    ("text", "entities"),
    [
        ("two mugs", ["mugs", "cups"]),
        ("two cups", ["mugs", "cups"]),
        ("two mugs", ["mugs", "red mugs"]),
        ("two mugs", ["mugs", "dozen mugs"]),
        ("two mugs", ["dozen mugs", "mugs"]),
        ("两只猫", ["猫", "狗"]),
        ("两只狗", ["猫", "狗"]),
    ],
)
def test_bound_entities_of_two_subjects_read_no_claim(text: str, entities: list[str]) -> None:
    assert read_claim(text, entities) is None


def test_one_subject_bound_twice_reads() -> None:
    assert read_claim("two mugs", ["mugs", "Mugs"]) == CountClaim(E, low=2, high=2)


# Words that make a noun phrase other than a plain count of instances (N2, N3): multiplier,
# scale, quantity, relative, absence and distribution words. Listed here independently of
# count_claims.NON_TOTAL_WORDS / NON_TOTAL_MARKS (test-only, not native-reviewed).
NON_TOTAL_ENTITY_WORDS = {
    "en": "pair couple dozen score set half double triple twice both each every another other"
    " more fewer less extra additional added removed deleted missing absent remaining several"
    " many multiple few some all none no hundreds thousands gross trio",
    "vi": "đôi cặp chục tá bộ nửa mỗi thêm nữa bớt vài nhiều",
    "id": "pasang lusin setengah separuh beberapa banyak lagi tambahan setiap tiap masing-masing",
    "ru": "пара дюжина десятка половина несколько много ещё каждый каждая каждое комплект",
    "de": "paar dutzend hälfte halb mehrere viele einige weitere zusätzliche mehr jede jeder"
    " jedes satz doppelt",
    "es": "par docena mitad varios varias muchos muchas más cada juego",
    "pt": "dúzia metade vários várias muitos muitas mais conjunto",
    "it": "paio coppia dozzina metà vari varie molti molte più ogni ciascun ciascuno",
    "fr": "paire douzaine moitié plusieurs beaucoup plus chaque lot",
    "zh": "打 双 对 副 套 群 些 每 各 再 更 另 又 余 多 几 半 加 减 删 增 添 去掉 移除",
    "ja": "ダース 組 対 足 ペア セット 追加 削除 ずつ",
    "ko": "다스 쌍 켤레 추가 제거 삭제 여러 몇",
    "th": "โหล คู่ ชุด แพ็ค ครึ่ง หลาย อีก เพิ่ม ลบ",
}


@pytest.mark.parametrize("code", sorted(NON_TOTAL_ENTITY_WORDS))
def test_a_non_total_word_in_the_bound_entity_reads_no_claim(code: str) -> None:
    noun = CASES[code].entity
    space = " " if GRAMMARS[code].spaced else ""
    assert read_claim(f"2{space}{noun}", [noun]) == CountClaim(E, low=2, high=2)
    for word in NON_TOTAL_ENTITY_WORDS[code].split():
        entity = f"{word}{space}{noun}"
        assert read_claim(f"2{space}{entity}", [entity]) is None, word


def _vocabulary_checks(code: str) -> Iterable[tuple[str, Callable[[], bool]]]:
    case = CASES[code]
    entity = [case.entity]
    exact = {
        **case.numerals,
        **DIGITS,
        **({} if code in SPACED else HAN),
    }
    for numeral, value in exact.items():
        claim = CountClaim(E, low=value, high=value)
        yield f"{numeral} reads alone", lambda n=numeral, c=claim: read_claim(n, entity) == c
    assert all(fold_text(token) == token for token in (*exact, case.entity))
    if code in SPACED:
        others = [w for w in _spaced_words(code) if w not in exact and w not in DASHES + TILDES]
        grammar_words = {
            word
            for grammar in GRAMMARS.values()
            if grammar.spaced
            for marker in _markers(grammar)
            for word in marker.split()
        }
        for foreign in FOREIGN_WORDS:
            folded = fold_text(foreign)
            yield (
                f"{foreign} is foreign",
                lambda f=folded: f not in grammar_words and f != case.entity and "#" not in f,
            )
        numerals = [*exact]
        non_numerals = [*others, *map(fold_text, FOREIGN_WORDS)]
        words = [*non_numerals, *numerals]
        for other in SPACED:
            for word in non_numerals:
                yield (
                    f"{word} no numeral in {other}",
                    lambda o=other, w=word: _spaced_reading(o, [w]) is None,
                )
            yield (
                f"no word pair reads in {other}",
                lambda o=other: all(
                    _spaced_reading(o, [a, b]) is None for a in words for b in words
                ),
            )
            yield (
                f"no numeral-word-numeral reads in {other}",
                lambda o=other: all(
                    _spaced_reading(o, [a, b, c]) is None
                    for a in numerals
                    for b in words
                    for c in numerals
                ),
            )
        return
    char_markers = {m for other in CHARS for m in _markers(GRAMMARS[other])}
    marker_characters = set("".join(char_markers)) | set(case.entity) | set("".join(exact))
    for foreign in FOREIGN_MARKS:
        yield (
            f"{foreign} is foreign",
            lambda f=foreign: not (set(f) & marker_characters) and fold_text(f) == f,
        )
    others = [
        *(
            token
            for token in _char_tokens(code)
            if token not in exact and token not in DASHES + TILDES
        ),
        *FOREIGN_MARKS,
    ]
    yield (
        "no marker holds a numeral character or a placeholder",
        lambda: (
            not any(
                character.isnumeric() or numeral_tokens(character) or character == "#"
                for marker in (*char_markers, *others)
                for character in marker
            )
        ),
    )
    for other in CHARS:
        yield (
            f"no numeral opens at any offset in {other}",
            lambda o=other: all(
                numeral_prefix(o, (first + second)[offset:]) is None
                for first in others
                for second in others
                for offset in range(len(first))
            ),
        )


@pytest.mark.parametrize("code", sorted(CASES))
def test_the_oracle_assumptions_hold(code: str) -> None:
    failed = [name for name, check in _vocabulary_checks(code) if not check()]
    assert not failed, failed


@pytest.mark.parametrize(
    ("code", "text", "claim"),
    [
        ("en", "there are at least # mugs", (L,)),
        ("en", "between # and # mugs are present", (R,)),
        ("vi", "có # con mèo trở lên", (L,)),
        ("ja", "少なくとも#匹の猫がいる", (L,)),
        ("ko", "고양이가#마리이상", (L,)),
        ("zh", "有#到#只猫", (R,)),
        ("th", "ระหว่าง#ถึง#ตัวแมว", (R,)),
    ],
)
def test_the_enumeration_holds_the_recorded_forms(
    code: str, text: str, claim: tuple[ClaimKind]
) -> None:
    if code in SPACED:
        assert {kind for _, kind in _spaced_shapes(code)[0][tuple(text.split())]} == set(claim)
    else:
        assert _char_shapes(code)[0][text] == set(claim)
