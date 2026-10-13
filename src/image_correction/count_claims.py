"""The count claim the application reads from a requirement text (decisions 298e, 299d).

``read_claim`` reads the *form* and the number(s) of a COUNT requirement itself, so the reply
of the verifier VLM can only refuse (I1). A claim is one closed phrase, in a supported language
(``CLAIM_LANGUAGES``), that is the whole text:

    [lead] NUMERAL [classifier] [relation marker] ENTITY      (English, Vietnamese, Indonesian,
                                                               Russian, German, Spanish, Portuguese,
                                                               Italian, French, Chinese)
    ENTITY [particle] [lead] NUMERAL [counter] [marker]       (Japanese, Korean, Thai)

with the kinds ``EXACT`` ("two mugs"), ``AT_LEAST`` ("at least two mugs", "two or more mugs"),
``AT_MOST``, ``RANGE`` ("between two and four mugs", "2-4 mugs") and the relative ``MORE`` and
``FEWER`` ("two more mugs", "add two mugs", "remove two mugs").

Fail-closed allowlist (I3): the counted noun phrase must be the whole recorded text of a ledger
entity the COUNT item is bound to; an unbound item, an entity that itself cites a number, an
extra word, a second number, a comparison this grammar does not list ("more than two"), a
negation or an unsupported language reads as ``None`` and keeps the strict equality rule of
``count_observation``. A claim is read only from folded text of the closed alphabets below; a
marker that is also a common word elsewhere is listed only where the fail-closed outcome is a
demotion.

A relative or operator lead never joins a range or a neutral reading ("remove 2-4 mugs",
"至少2到4个杯子" read nothing); ``reads_relative`` and ``reads_digit_range`` let
``count_check_status`` demote the forms this grammar does not read.

The relative kinds say nothing about the image without the source count, which the verifier
wire does not carry (residual R-REL); ``CountClaim.target`` computes the final count when a
caller has it.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final

from image_correction.add_counts import (
    COUNT_VALUE_MAX,
    CountUnreadableError,
    numeral_tokens,
    numeral_values,
)
from image_correction.count_numerals import (
    fold_text,
    numeral_prefix,
    phrase_value,
    read_word_numerals,
)
from image_correction.observation_audit import (
    english_cardinal_phrase,
    english_numeral_reading,
    entity_phrase_matches,
)


class ClaimKind(StrEnum):
    EXACT = "exact"
    AT_LEAST = "at_least"
    AT_MOST = "at_most"
    RANGE = "range"
    MORE = "more"
    FEWER = "fewer"


@dataclass(frozen=True, slots=True)
class CountClaim:
    """What the requirement text asks for, read by the application."""

    kind: ClaimKind
    low: int | None = None
    high: int | None = None
    # The amount of a relative claim.
    amount: int | None = None

    def admits(self, observed: int) -> bool | None:
        """Whether ``observed`` instances satisfy the claim; ``None`` for a relative claim."""

        if self.kind is ClaimKind.EXACT:
            return observed == self.low
        if self.kind is ClaimKind.AT_LEAST:
            return self.low is not None and observed >= self.low
        if self.kind is ClaimKind.AT_MOST:
            return self.high is not None and observed <= self.high
        if self.kind is ClaimKind.RANGE:
            return (
                self.low is not None and self.high is not None and self.low <= observed <= self.high
            )
        return None

    def target(self, source_count: int) -> int | None:
        """The final count a relative claim asks for, given the source count; else ``None``."""

        if self.amount is None or self.kind not in (ClaimKind.MORE, ClaimKind.FEWER):
            return None
        total = (
            source_count + self.amount
            if self.kind is ClaimKind.MORE
            else source_count - self.amount
        )
        return total if 0 <= total <= COUNT_VALUE_MAX else None


@dataclass(frozen=True, slots=True)
class _Language:
    """The closed marker vocabulary of one language (protocol-bound parser vocabulary)."""

    leads: Mapping[ClaimKind, tuple[str, ...]]
    # Right after the numeral: "two or more mugs", "two more mugs".
    after_numeral: Mapping[ClaimKind, tuple[str, ...]]
    # After the whole phrase: Vietnamese "hai con mèo trở lên".
    at_end: Mapping[ClaimKind, tuple[str, ...]]
    # (opening words, joining words) of "between 2 and 4", "from 2 to 4", "2 to 4".
    ranges: tuple[tuple[str, str], ...] = ()
    classifiers: tuple[str, ...] = ()
    particles: tuple[str, ...] = ()


def _kinds(**markers: str) -> Mapping[ClaimKind, tuple[str, ...]]:
    return MappingProxyType(
        {
            ClaimKind(kind): tuple(fold_text(marker) for marker in value.split("|"))
            for kind, value in markers.items()
        }
    )


_EXACT_LEADS = "|exactly|only|just|there is|there are"

_SPACED: Final[Mapping[str, _Language]] = MappingProxyType(
    {
        "en": _Language(
            leads=_kinds(
                exact=_EXACT_LEADS,
                at_least="at least|no fewer than|not fewer than|no less than|not less than"
                "|a minimum of|minimum of|minimum",
                at_most="at most|no more than|not more than|a maximum of|maximum of|maximum|up to",
                more="add|plus",
                fewer="remove|delete",
            ),
            after_numeral=_kinds(
                at_least="or more|or greater|or above",
                at_most="or fewer|or less|or under",
                more="more|additional|extra",
                fewer="fewer",
            ),
            at_end=_kinds(),
            ranges=(("between", "and"), ("from", "to"), ("", "to")),
        ),
        "vi": _Language(
            leads=_kinds(
                exact="|chính xác|đúng|có",
                at_least="ít nhất|tối thiểu",
                at_most="nhiều nhất|tối đa",
                more="thêm",
                fewer="bớt|bỏ",
            ),
            after_numeral=_kinds(more="nữa", fewer="ít hơn"),
            at_end=_kinds(at_least="trở lên|hoặc nhiều hơn", at_most="trở xuống|hoặc ít hơn"),
            ranges=(("từ", "đến"), ("từ", "tới"), ("giữa", "và")),
            classifiers=("con", "cái", "chiếc", "người", "quả", "trái", "cây", "bông", "đứa"),
        ),
        "id": _Language(
            leads=_kinds(
                exact="|tepat|persis|ada",
                at_least="setidaknya|paling sedikit|minimal|sekurang-kurangnya",
                at_most="paling banyak|maksimal|maksimum|sebanyak-banyaknya",
                more="tambahkan|tambah",
                fewer="hapus|kurangi",
            ),
            after_numeral=_kinds(
                at_least="atau lebih",
                at_most="atau kurang",
                more="lagi|tambahan",
                fewer="lebih sedikit",
            ),
            at_end=_kinds(),
            ranges=(("antara", "dan"), ("dari", "sampai"), ("dari", "hingga"), ("", "sampai")),
            classifiers=("ekor", "buah", "orang", "biji", "batang", "lembar"),
        ),
        "ru": _Language(
            leads=_kinds(
                exact="|ровно|только|всего",
                at_least="не менее|по крайней мере|минимум|как минимум",
                at_most="не более|самое большее|максимум|как максимум",
                more="добавь|добавьте",
                fewer="убери|уберите|удали|удалите",
            ),
            after_numeral=_kinds(
                at_least="или больше|или более",
                at_most="или меньше|или менее",
                more="больше|дополнительных|дополнительные",
            ),
            at_end=_kinds(),
            ranges=(("от", "до"), ("между", "и")),
        ),
        "de": _Language(
            leads=_kinds(
                exact="|genau|nur|es gibt|es sind",
                at_least="mindestens|wenigstens|zumindest",
                at_most="höchstens|maximal|bis zu|nicht mehr als",
                more="füge hinzu|füge|ergänze",
                fewer="entferne|lösche",
            ),
            after_numeral=_kinds(
                at_least="oder mehr",
                at_most="oder weniger",
                more="weitere|zusätzliche|mehr",
                fewer="weniger",
            ),
            at_end=_kinds(),
            ranges=(("zwischen", "und"), ("von", "bis"), ("", "bis")),
        ),
        "es": _Language(
            leads=_kinds(
                exact="|exactamente|solo|sólo|hay",
                at_least="al menos|como mínimo|mínimo|por lo menos|mínimo de",
                at_most="como máximo|a lo sumo|máximo|máximo de|no más de",
                more="añade|agrega|añadir",
                fewer="quita|elimina|retira",
            ),
            after_numeral=_kinds(
                at_least="o más",
                at_most="o menos",
                more="más|adicionales|extra",
                fewer="menos",
            ),
            at_end=_kinds(),
            ranges=(("entre", "y"), ("de", "a")),
        ),
        "pt": _Language(
            leads=_kinds(
                exact="|exatamente|exactamente|apenas|só|há",
                at_least="pelo menos|no mínimo|mínimo de|mínimo",
                at_most="no máximo|máximo de|máximo|não mais de",
                more="adicione|acrescente",
                fewer="remova|retire|apague",
            ),
            after_numeral=_kinds(
                at_least="ou mais",
                at_most="ou menos",
                more="mais|adicionais|extra",
                fewer="menos",
            ),
            at_end=_kinds(),
            ranges=(("entre", "e"), ("de", "a")),
        ),
        "it": _Language(
            leads=_kinds(
                exact="|esattamente|solo|solamente|ci sono",
                at_least="almeno|come minimo|minimo",
                at_most="al massimo|massimo|al più|non più di",
                more="aggiungi",
                fewer="rimuovi|togli|elimina",
            ),
            after_numeral=_kinds(
                at_least="o più",
                at_most="o meno",
                more="in più|altri|altre|extra",
                fewer="in meno",
            ),
            at_end=_kinds(),
            ranges=(("tra", "e"), ("fra", "e"), ("da", "a")),
        ),
        "fr": _Language(
            leads=_kinds(
                exact="|exactement|seulement|seulement|il y a",
                at_least="au moins|au minimum|minimum",
                at_most="au plus|au maximum|maximum|pas plus de",
                more="ajoute|ajoutez",
                fewer="retire|retirez|supprime|supprimez|enlève",
            ),
            after_numeral=_kinds(
                at_least="ou plus",
                at_most="ou moins",
                more="de plus|supplémentaires|en plus",
                fewer="de moins",
            ),
            at_end=_kinds(at_least="ou plus", at_most="ou moins"),
            ranges=(("entre", "et"), ("de", "à")),
        ),
    }
)

# Chinese, Japanese, Korean and Thai are written without word spaces: their markers match as
# character strings.
_CHAR: Final[Mapping[str, _Language]] = MappingProxyType(
    {
        "zh": _Language(
            leads=_kinds(
                exact="|恰好|正好|只有|共有",
                at_least="至少|最少|不少于|不低于",
                at_most="最多|至多|不多于|不超过|不高于",
                more="再加|增加|添加|加",
                fewer="去掉|删除|减少|移除",
            ),
            after_numeral=_kinds(at_least="以上|或更多", at_most="以下|或更少", more="更多"),
            at_end=_kinds(),
            ranges=(("", "到"), ("", "至"), ("", "~"), ("", "-")),
            classifiers=(
                "个",
                "只",
                "条",
                "张",
                "位",
                "头",
                "匹",
                "棵",
                "朵",
                "把",
                "本",
                "辆",
                "件",
                "台",
                "名",
            ),
            particles=("的",),
        ),
        "ja": _Language(
            leads=_kinds(
                exact="|ちょうど|ぴったり",
                at_least="少なくとも|最低でも|最低",
                at_most="多くても|最大で|最大",
                more="さらに|追加で|追加",
                fewer="減らして|削除",
            ),
            after_numeral=_kinds(at_least="以上", at_most="以下", more="多く", fewer="少なく"),
            at_end=_kinds(),
            ranges=(("", "から"), ("", "~"), ("", "〜"), ("", "-")),
            classifiers=(
                "匹",
                "頭",
                "羽",
                "個",
                "人",
                "本",
                "枚",
                "台",
                "杯",
                "冊",
                "輪",
                "つ",
                "名",
            ),
            particles=("の", "を", "が", "は", "に", "も"),
        ),
        "ko": _Language(
            leads=_kinds(
                exact="|정확히|딱",
                at_least="적어도|최소|최소한",
                at_most="많아야|최대",
                more="추가로|더|추가",
                fewer="삭제|제거",
            ),
            after_numeral=_kinds(at_least="이상", at_most="이하", more="더", fewer="적게"),
            at_end=_kinds(),
            ranges=(("", "에서"), ("", "~"), ("", "-")),
            classifiers=(
                "마리",
                "개",
                "명",
                "사람",
                "그루",
                "송이",
                "대",
                "채",
                "권",
                "장",
                "병",
                "잔",
                "척",
                "벌",
                "자루",
                "곳",
                "번",
            ),
            particles=("이", "가", "을", "를", "은", "는", "의", "만", "도", "과", "와"),
        ),
        "th": _Language(
            leads=_kinds(
                exact="|พอดี|ตรง|มี",
                at_least="อย่างน้อย|ขั้นต่ำ",
                at_most="ไม่เกิน|อย่างมาก|สูงสุด",
                more="เพิ่ม",
                fewer="ลบ|เอาออก",
            ),
            after_numeral=_kinds(at_least="ขึ้นไป|หรือมากกว่า", at_most="ลงมา|หรือน้อยกว่า"),
            at_end=_kinds(),
            ranges=(("", "ถึง"), ("", "-"), ("ระหว่าง", "ถึง")),
            classifiers=(
                "ตัว",
                "คน",
                "ใบ",
                "อัน",
                "ชิ้น",
                "เล่ม",
                "หลัง",
                "ต้น",
                "ลูก",
                "ดอก",
                "คัน",
                "ชุด",
                "ผืน",
            ),
        ),
    }
)

CLAIM_LANGUAGES: Final[tuple[str, ...]] = (*_SPACED, *_CHAR)

_PUNCTUATION: Final = " \t\r\n.!。！"  # noqa: RUF001 (CJK full stop and fullwidth mark)
_DIGIT_RANGE: Final = re.compile(r"(\d+)[-–—~〜](\d+)")  # noqa: RUF001 (dash forms)
# "2 - 4 mugs": a dash between two digit runs joins them whatever the spaces around it.
_SPACED_DASH: Final = re.compile(r"(?<=\d)\s*([-–—~〜])\s*(?=\d)")  # noqa: RUF001 (dash forms)
_MAX_NUMERAL_WORDS: Final = 6


def _normal(text: str) -> str:
    joined = _SPACED_DASH.sub(r"\1", " ".join(fold_text(text).split()))
    return joined.strip(_PUNCTUATION)


def _digits(token: str) -> int | None:
    """One decimal-digit token (any script) 0..COUNT_VALUE_MAX, else ``None``."""

    if not token.isdecimal() or len(token) > len(str(COUNT_VALUE_MAX)):
        return None
    return int(token)


def _digits_agree(text: str) -> bool:
    """Whether the 282d reader reads every digit run of the raw ``text`` (one digit definition).

    The claim reader folds the text (NFKC) before it reads, which turns "1²" into 12 and "⑫"
    into 12; ``add_counts.numeral_values`` refuses both, and so does this gate. A range
    joiner or a thousands separator splits a token ("2~4"), so each run is read on its own.
    """

    for start, end in numeral_tokens(text):
        token = text[start:end]
        run = ""
        for character in (*token, ""):
            if character and numeral_tokens(character):
                run += character
                continue
            if run:
                try:
                    numeral_values(run)
                except CountUnreadableError:
                    return False
            run = ""
    return True


def _entity_ok(entity: str) -> bool:
    """An entity text is a noun phrase: it cites no numeral or scale word any reader sees.

    A reading that is not complete (a scale or multiplier word such as "mil", "Dutzend",
    "docenas", "chuc") refuses the entity too: "al menos dos mil tazas" must not be the claim
    "at least 2" of the entity "mil tazas".
    """

    if any(character.isnumeric() for character in unicodedata.normalize("NFKC", entity)):
        return False
    if numeral_tokens(entity):
        return False
    values, complete = english_numeral_reading(entity)
    foreign = read_word_numerals(entity)
    return not values and complete and not foreign.values and foreign.complete


def _entities(bound: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(_normal(entity) for entity in bound if _entity_ok(entity)))


def _spaced_value(code: str, words: Sequence[str]) -> int | None:
    if len(words) == 1 and (value := _digits(words[0])) is not None:
        return value
    if code == "en":
        value = english_cardinal_phrase(words)
        return value if value is not None and 0 < value <= COUNT_VALUE_MAX else None
    return phrase_value(code, words)


def _merge(kinds: Sequence[ClaimKind]) -> ClaimKind | None:
    """The one kind a phrase's markers agree on (bare, or the same non-exact kind repeated)."""

    named = {kind for kind in kinds if kind is not ClaimKind.EXACT}
    if not named:
        return ClaimKind.EXACT
    return next(iter(named)) if len(named) == 1 else None


def _claim(kind: ClaimKind, value: int) -> CountClaim:
    if kind is ClaimKind.EXACT:
        return CountClaim(kind, low=value, high=value)
    if kind is ClaimKind.AT_LEAST:
        return CountClaim(kind, low=value)
    if kind is ClaimKind.AT_MOST:
        return CountClaim(kind, high=value)
    return CountClaim(kind, amount=value)


def _starts(words: Sequence[str], marker: str) -> int:
    """How many words of ``words`` the space-separated ``marker`` covers there, else 0."""

    parts = marker.split()
    return len(parts) if parts and list(words[: len(parts)]) == parts else 0


def _entity_words(code: str, body: Sequence[str], entities: Sequence[str]) -> bool:
    """Whether ``body`` is the whole text of a bound entity (English: head number tolerant)."""

    if not body:
        return False
    if code == "en":
        return any(entity_phrase_matches(body, entity) for entity in entities)
    return " ".join(body) in entities


def _read_spaced(
    code: str, language: _Language, text: str, entities: Sequence[str]
) -> CountClaim | None:
    words = text.split()
    found: list[CountClaim] = []
    # Range: [open] X [classifier] join Y [classifier] ENTITY, or "X-Y ENTITY".
    for opening, join in language.ranges:
        found.extend(_range_spaced(code, language, words, opening, join, entities))
    if words and (matched := _DIGIT_RANGE.fullmatch(words[0])) is not None:
        low, high = (_digits(matched.group(1)), _digits(matched.group(2)))
        if low is not None and high is not None:
            found.extend(_tail_spaced(code, language, words[1:], entities, (low, high)))
    for lead_kind, markers in language.leads.items():
        for marker in markers:
            used = _starts(words, marker) if marker else 0
            if marker and not used:
                continue
            rest = words[used:]
            for count in range(1, min(_MAX_NUMERAL_WORDS, len(rest)) + 1):
                value = _spaced_value(code, rest[:count])
                if value is None:
                    continue
                found.extend(
                    _after_spaced(code, language, rest[count:], entities, lead_kind, value)
                )
    unique = list(dict.fromkeys(found))
    return unique[0] if len(unique) == 1 else None


def _after_spaced(
    code: str,
    language: _Language,
    after: Sequence[str],
    entities: Sequence[str],
    lead_kind: ClaimKind,
    value: int,
) -> list[CountClaim]:
    claims: list[CountClaim] = []
    options: list[tuple[ClaimKind, Sequence[str]]] = [(ClaimKind.EXACT, after)]
    for kind, markers in language.after_numeral.items():
        for marker in markers:
            if used := _starts(after, marker):
                options.append((kind, after[used:]))
    for numeral_kind, tail in options:
        ends: list[tuple[ClaimKind, Sequence[str]]] = [(ClaimKind.EXACT, tail)]
        for kind, markers in language.at_end.items():
            for marker in markers:
                size = len(marker.split())
                if size and list(tail[-size:]) == marker.split():
                    ends.append((kind, tail[:-size]))
        for end_kind, body in ends:
            merged = _merge([lead_kind, numeral_kind, end_kind])
            if merged is None:
                continue
            for candidate in _bodies(language, body):
                if _entity_words(code, candidate, entities):
                    claims.append(_claim(merged, value))
    return claims


def _bodies(language: _Language, body: Sequence[str]) -> list[Sequence[str]]:
    """The entity words with and without a leading classifier."""

    bodies: list[Sequence[str]] = [body]
    if body and body[0] in language.classifiers:
        bodies.append(body[1:])
    return bodies


def _tail_spaced(
    code: str,
    language: _Language,
    after: Sequence[str],
    entities: Sequence[str],
    bounds: tuple[int, int],
) -> list[CountClaim]:
    return [
        CountClaim(ClaimKind.RANGE, low=bounds[0], high=bounds[1])
        for candidate in _bodies(language, after)
        if _entity_words(code, candidate, entities) and bounds[0] <= bounds[1]
    ]


def _range_spaced(
    code: str,
    language: _Language,
    words: Sequence[str],
    opening: str,
    join: str,
    entities: Sequence[str],
) -> list[CountClaim]:
    used = _starts(words, opening) if opening else 0
    if opening and not used:
        return []
    rest = words[used:]
    claims: list[CountClaim] = []
    for first in range(1, min(_MAX_NUMERAL_WORDS, len(rest)) + 1):
        low = _spaced_value(code, rest[:first])
        joined = _starts(rest[first:], join)
        if low is None or not joined:
            continue
        after_join = rest[first + joined :]
        for second in range(1, min(_MAX_NUMERAL_WORDS, len(after_join)) + 1):
            high = _spaced_value(code, after_join[:second])
            if high is not None and low <= high:
                claims.extend(
                    _tail_spaced(code, language, after_join[second:], entities, (low, high))
                )
    return claims


def _char_numeral(code: str, text: str) -> tuple[int, int] | None:
    """``(end, value)`` of the numeral that opens ``text`` (digits, Han or the word reader).

    Only the leading run of numeric characters is read, so a range joiner ("2~4") ends the
    numeral instead of joining two numbers into one token.
    """

    end = 0
    while end < len(text) and numeral_tokens(text[end]):
        end += 1
    if end:
        try:
            values = numeral_values(text[:end])
        except CountUnreadableError:
            return None
        if len(values) == 1 and 0 <= values[0] <= COUNT_VALUE_MAX:
            return end, values[0]
        return None
    return numeral_prefix(code, text)


def _skip(text: str, options: Sequence[str]) -> list[str]:
    """``text`` with each listed prefix removed, plus ``text`` itself."""

    return [text, *(text[len(item) :] for item in options if item and text.startswith(item))]


def _read_chars(
    code: str, language: _Language, text: str, entities: Sequence[str]
) -> CountClaim | None:
    squeezed = text.replace(" ", "")
    # Both orders are read for every language: the numeral before the entity ("至少三个杯子",
    # "少なくとも2匹の猫") and after it ("猫を3匹以上", "고양이 세 마리").
    found = _parse_chars(code, language, squeezed, entities, entity_first=False)
    for entity in entities:
        compact = entity.replace(" ", "")
        if not compact or not squeezed.startswith(compact):
            continue
        for rest in _skip(squeezed[len(compact) :], language.particles):
            found.extend(_parse_chars(code, language, rest, (), entity_first=True))
    unique = list(dict.fromkeys(found))
    return unique[0] if len(unique) == 1 else None


def _parse_chars(
    code: str,
    language: _Language,
    text: str,
    entities: Sequence[str],
    *,
    entity_first: bool,
) -> list[CountClaim]:
    claims: list[CountClaim] = []
    joins = tuple(join for _, join in language.ranges)
    for lead_kind, markers in language.leads.items():
        for marker in markers:
            if marker and not text.startswith(marker):
                continue
            claims.extend(
                _chars_from(
                    code, language, text[len(marker) :], entities, entity_first, lead_kind, joins
                )
            )
    for opening, join in language.ranges:
        if opening and text.startswith(opening):
            claims.extend(
                _chars_from(
                    code,
                    language,
                    text[len(opening) :],
                    entities,
                    entity_first,
                    ClaimKind.EXACT,
                    (join,),
                    ranged_only=True,
                )
            )
    return claims


def _chars_from(
    code: str,
    language: _Language,
    rest: str,
    entities: Sequence[str],
    entity_first: bool,
    lead_kind: ClaimKind,
    joins: Sequence[str],
    *,
    ranged_only: bool = False,
) -> list[CountClaim]:
    first = _char_numeral(code, rest)
    if first is None:
        return []
    end, value = first
    claims: list[CountClaim] = []
    for after in _skip(rest[end:], language.classifiers):
        if not ranged_only:
            claims.extend(
                _chars_after(code, language, after, entities, entity_first, lead_kind, value)
            )
        # A range has no lead of its own: "at least 2 to 4" and "remove 2-4" are not ranges
        # (the lead would be dropped), so only a neutral lead reads one.
        if lead_kind is ClaimKind.EXACT:
            claims.extend(_chars_range(code, language, after, entities, entity_first, value, joins))
    return claims


def _chars_after(
    code: str,
    language: _Language,
    after: str,
    entities: Sequence[str],
    entity_first: bool,
    lead_kind: ClaimKind,
    value: int,
) -> list[CountClaim]:
    claims: list[CountClaim] = []
    options: list[tuple[ClaimKind, str]] = [(ClaimKind.EXACT, after)]
    for kind, markers in language.after_numeral.items():
        options.extend(
            (kind, after[len(marker) :]) for marker in markers if after.startswith(marker)
        )
    for numeral_kind, tail in options:
        merged = _merge([lead_kind, numeral_kind])
        if merged is None:
            continue
        if entity_first:
            if not tail:
                claims.append(_claim(merged, value))
            continue
        for body in _skip(tail, language.particles):
            if body.replace(" ", "") in {entity.replace(" ", "") for entity in entities}:
                claims.append(_claim(merged, value))
    return claims


def _chars_range(
    code: str,
    language: _Language,
    after: str,
    entities: Sequence[str],
    entity_first: bool,
    low: int,
    joins: Sequence[str],
) -> list[CountClaim]:
    claims: list[CountClaim] = []
    for join in joins:
        if not after.startswith(join):
            continue
        second = _char_numeral(code, after[len(join) :])
        if second is None or second[1] < low:
            continue
        end, high = second
        for tail in _skip(after[len(join) + end :], language.classifiers):
            if entity_first:
                ok = not tail
            else:
                ok = any(
                    body.replace(" ", "") in {entity.replace(" ", "") for entity in entities}
                    for body in _skip(tail, language.particles)
                )
            if ok:
                claims.append(CountClaim(ClaimKind.RANGE, low=low, high=high))
    return claims


def read_claim(text: str, bound_entities: Sequence[str]) -> CountClaim | None:
    """The claim the whole of ``text`` states of a bound entity, else ``None`` (I1, I3).

    ``bound_entities`` are the recorded texts of the ledger entities the COUNT item is bound
    to. Every supported language is tried; the text must read as exactly one claim. Ambiguity
    between languages or between two parses of one language reads as ``None``.
    """

    entities = _entities(bound_entities)
    folded = _normal(text)
    if not entities or not folded or not _digits_agree(text):
        return None
    claims: list[CountClaim] = []
    for code, language in _SPACED.items():
        claim = _read_spaced(code, language, folded, entities)
        if claim is not None:
            claims.append(claim)
    for code, language in _CHAR.items():
        claim = _read_chars(code, language, folded, entities)
        if claim is not None:
            claims.append(claim)
    unique = list(dict.fromkeys(claims))
    return unique[0] if len(unique) == 1 else None


_RELATIVE: Final = (ClaimKind.MORE, ClaimKind.FEWER)


def _spaced_numerals(code: str, words: Sequence[str]) -> list[tuple[int, int]]:
    """The ``(start, end)`` word spans of every numeral phrase of ``words``."""

    return [
        (start, start + size)
        for start in range(len(words))
        for size in range(1, min(_MAX_NUMERAL_WORDS, len(words) - start) + 1)
        if _spaced_value(code, words[start : start + size]) is not None
    ]


def _ends_with(words: Sequence[str], marker: str) -> bool:
    parts = marker.split()
    return bool(parts) and list(words[-len(parts) :]) == parts


def _relative_spaced(code: str, language: _Language, words: Sequence[str]) -> bool:
    leads = [m for kind in _RELATIVE for m in language.leads.get(kind, ()) if m]
    afters = [m for kind in _RELATIVE for m in language.after_numeral.get(kind, ())]
    ends = [m for kind in _RELATIVE for m in language.at_end.get(kind, ())]
    # "dos tazas mas": a trailing "more" after the entity, unless a longer lenient marker owns
    # it ("o mas", "ou plus", "or more").
    trailing = [*afters, *ends]
    lenient = [
        m
        for kind in (ClaimKind.AT_LEAST, ClaimKind.AT_MOST)
        for source in (language.after_numeral, language.at_end)
        for m in source.get(kind, ())
    ]
    spans = _spaced_numerals(code, words)
    for start, end in spans:
        if any(_ends_with(words[:start], marker) for marker in leads):
            return True
        if any(_starts(words[end:], marker) for marker in afters):
            return True
    return any(
        _ends_with(words, marker)
        and not any(_ends_with(words, other) and len(other) > len(marker) for other in lenient)
        and any(end <= len(words) - len(marker.split()) for _, end in spans)
        for marker in trailing
    )


def _relative_chars(code: str, language: _Language, text: str) -> bool:
    leads = [m for kind in _RELATIVE for m in language.leads.get(kind, ()) if m]
    afters = [m for kind in _RELATIVE for m in language.after_numeral.get(kind, ())]
    for position in range(len(text)):
        if any(
            text.startswith(marker, position)
            and _char_numeral(code, text[position + len(marker) :]) is not None
            for marker in leads
        ):
            return True
        first = _char_numeral(code, text[position:])
        if first is not None and any(
            after.startswith(marker)
            for after in _skip(text[position + first[0] :], language.classifiers)
            for marker in afters
        ):
            return True
    return False


def reads_digit_range(text: str) -> bool:
    """Whether ``text`` holds digits joined by a range dash or tilde ("2-4", "2 ~ 4").

    The 282d reader refuses such a token, so the strict contradiction rule cannot see its
    numerals; a range the application did not read as a claim ("at least 2-4 mugs",
    "remove 2-4 cups") therefore never stands on the reply alone.
    """

    return _DIGIT_RANGE.search(_normal(text)) is not None


def reads_relative(text: str) -> bool:
    """Whether ``text`` states a relative amount ("add two", "two more", "remove 2-4").

    A marker of the relative vocabulary next to a numeral, in any supported language, makes
    the amount relative whatever the entity: the verifier wire carries no source count, so
    a count check on such a text is never a verified total (R-REL). It is a detector, not a
    claim: it needs no bound entity and it also fires on forms ``read_claim`` rejects.
    """

    folded = _normal(text)
    if not folded:
        return False
    words = folded.split()
    squeezed = folded.replace(" ", "")
    return any(
        _relative_spaced(code, language, words) for code, language in _SPACED.items()
    ) or any(_relative_chars(code, language, squeezed) for code, language in _CHAR.items())


__all__ = [
    "CLAIM_LANGUAGES",
    "ClaimKind",
    "CountClaim",
    "read_claim",
    "reads_digit_range",
    "reads_relative",
]
