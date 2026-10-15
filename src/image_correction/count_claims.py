"""The count claim the application reads from a requirement text (decisions 298e, 299d, 130).

Invariant (fail-closed allowlist): a COUNT requirement can be compared with an observed
count, and so pass, ONLY when the application reads the WHOLE requirement text as one
total-count statement of the closed per-language grammar of ``GRAMMARS``::

    spaced scripts (en vi id ru de es pt it fr):
        [existential] [lead] [determiner] NUMERAL [after] [counter] [ENTITY] [at_end] [ending]
        [existential] [determiner] RANGE [counter] [ENTITY] [ending]
    character scripts (zh ja ko th; spaces are ignored):
        [existential] [demonstrative] COUNT [ending]
        [existential] [demonstrative] COUNT [linker] ENTITY [[subject marker] ending]
        [existential] ENTITY [subject marker] COUNT [ending]
        COUNT = [lead] NUMERAL [counter] [after]
              | [opening] NUMERAL [counter] join NUMERAL [counter]

- ``lead``, ``after`` and ``at_end`` are the allowlisted exact, at-least and at-most forms; a
  range takes none of them, the at-least and at-most forms of one text must agree, and an
  explicit exact lead takes neither ("exactly two or more" reads as nothing);
- NUMERAL is one numeral of the per-language readers (I2): a digit run, the English 1..999
  grammar (``english_cardinal_phrase``), ``count_numerals.phrase_value`` or, written without
  spaces, ``count_numerals.numeral_prefix``; a numeral word is letters only (``_NUMERAL_WORD``).
  RANGE joins two numerals, low before high, with an allowlisted word pair or one dash of
  ``_DASHES`` / ``_TILDES``;
- ENTITY is empty or the noun of the ONE subject that the bound ledger entities name (I3). A
  subject is an entity text that cites no number and no multiplier, scale, quantity,
  relative or comparison word in any script (N2), or such a noun after one leading
  "[determiner] NUMERAL [counter] [linker]", whose number must then be the claim's exact
  total ("three" bound to "three red tulips");
- every other token must be an allowlisted neutral token: an existential or copula form, an
  article or demonstrative, a subject marker or a linking particle.

Any other token or shape reads as ``None``: a verb or participle ("added", "追加", "추가",
"ลบ"), a relative or object marker, an unknown word, a range this grammar does not read and a
second number. ``count_observation`` then makes the requirement ``unverifiable`` on every
path. Every language is tried, and the text must read as exactly one claim. A relative
amount ("two more mugs", "remove one of the cups") is never a total; ``read_change`` reads
it only from the closed change forms of ``CHANGE_FORMS``, and the edit path compares the
candidate with the SOURCE count plus that change (decision 302c).

The vocabulary is protocol-bound parser vocabulary from the author's grammar knowledge; it has
not been reviewed by native speakers (task file, Research evidence).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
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


@dataclass(frozen=True, slots=True)
class CountClaim:
    """The total a requirement text asks for, read by the application."""

    kind: ClaimKind
    low: int | None = None
    high: int | None = None

    def admits(self, observed: int) -> bool:
        """Whether ``observed`` instances satisfy the claim."""

        if self.low is not None and observed < self.low:
            return False
        if self.high is not None and observed > self.high:
            return False
        return self.low is not None or self.high is not None

    def numbers(self) -> frozenset[int]:
        """The numbers the claim cites."""

        return frozenset(value for value in (self.low, self.high) if value is not None)


@dataclass(frozen=True, slots=True)
class Grammar:
    """The closed vocabulary of one language (protocol-bound parser vocabulary)."""

    # Written with word spaces (markers match whole words) or without (character strings).
    spaced: bool
    # Before the numeral; the empty marker is the bare numeral (exact).
    leads: Mapping[ClaimKind, tuple[str, ...]]
    # Right after the numeral (and counter): "two or more mugs", "3匹以上".
    after_numeral: Mapping[ClaimKind, tuple[str, ...]] = MappingProxyType({})
    # After the entity: "three mugs or more", Vietnamese "hai con mèo trở lên".
    at_end: Mapping[ClaimKind, tuple[str, ...]] = MappingProxyType({})
    # (opening words, joining words) of "between 2 and 4", "2 to 4", "2から4".
    ranges: tuple[tuple[str, str], ...] = ()
    counters: tuple[str, ...] = ()
    # Neutral tokens. An opening existential ("there are", "có", "有", "มี").
    existentials: tuple[str, ...] = ()
    # Articles and demonstratives before the numeral ("the", "この", "这").
    determiners: tuple[str, ...] = ()
    # Between the counter and a following entity ("の", "的", "의").
    linkers: tuple[str, ...] = ()
    # After an entity that opens the text or precedes an ending ("が", "가", "有").
    subject_markers: tuple[str, ...] = ()
    # Closing existential, copula or demonstrative ("are present", "いる", "있다", "này").
    endings: tuple[str, ...] = ()


def _kinds(**markers: str) -> Mapping[ClaimKind, tuple[str, ...]]:
    return MappingProxyType(
        {
            ClaimKind(kind): tuple(fold_text(marker) for marker in value.split("|"))
            for kind, value in markers.items()
        }
    )


def _words(*markers: str) -> tuple[str, ...]:
    return tuple(fold_text(marker) for marker in markers)


def _vocabulary(words: str) -> tuple[str, ...]:
    """The space-separated ``words``, folded like the text."""

    return _words(*words.split())


GRAMMARS: Final[Mapping[str, Grammar]] = MappingProxyType(
    {
        "en": Grammar(
            spaced=True,
            leads=_kinds(
                exact="|exactly|only|just",
                at_least="at least|no fewer than|not fewer than|no less than|not less than"
                "|a minimum of|minimum of|minimum",
                at_most="at most|no more than|not more than|a maximum of|maximum of|maximum|up to",
            ),
            after_numeral=_kinds(
                at_least="or more|or greater|or above", at_most="or fewer|or less|or under"
            ),
            at_end=_kinds(at_least="or more", at_most="or fewer|or less"),
            ranges=(("between", "and"), ("from", "to"), ("", "to")),
            existentials=_words("there are", "there is"),
            determiners=_words("the", "these", "those"),
            endings=_words("are present", "is present"),
        ),
        "vi": Grammar(
            spaced=True,
            leads=_kinds(
                exact="|chính xác|đúng", at_least="ít nhất|tối thiểu", at_most="nhiều nhất|tối đa"
            ),
            at_end=_kinds(at_least="trở lên|hoặc nhiều hơn", at_most="trở xuống|hoặc ít hơn"),
            ranges=(("từ", "đến"), ("từ", "tới"), ("giữa", "và")),
            counters=_words("con", "cái", "chiếc", "người", "quả", "trái", "cây", "bông", "đứa"),
            existentials=_words("có"),
            endings=_words("này", "đó", "kia"),
        ),
        "id": Grammar(
            spaced=True,
            leads=_kinds(
                exact="|tepat|persis",
                at_least="setidaknya|paling sedikit|minimal|sekurang-kurangnya",
                at_most="paling banyak|maksimal|maksimum|sebanyak-banyaknya",
            ),
            after_numeral=_kinds(at_least="atau lebih", at_most="atau kurang"),
            at_end=_kinds(at_least="atau lebih", at_most="atau kurang"),
            ranges=(("antara", "dan"), ("dari", "sampai"), ("dari", "hingga"), ("", "sampai")),
            counters=_words("ekor", "buah", "orang", "biji", "batang", "lembar"),
            existentials=_words("ada"),
            endings=_words("ini", "itu"),
        ),
        "ru": Grammar(
            spaced=True,
            leads=_kinds(
                exact="|ровно|только|всего",
                at_least="не менее|по крайней мере|минимум|как минимум",
                at_most="не более|самое большее|максимум|как максимум",
            ),
            after_numeral=_kinds(at_least="или больше|или более", at_most="или меньше|или менее"),
            at_end=_kinds(at_least="или больше|или более", at_most="или меньше|или менее"),
            ranges=(("от", "до"), ("между", "и")),
            existentials=_words("есть"),
            determiners=_words("эти", "те"),
        ),
        "de": Grammar(
            spaced=True,
            leads=_kinds(
                exact="|genau|nur",
                at_least="mindestens|wenigstens|zumindest",
                at_most="höchstens|maximal|bis zu|nicht mehr als",
            ),
            after_numeral=_kinds(at_least="oder mehr", at_most="oder weniger"),
            at_end=_kinds(at_least="oder mehr", at_most="oder weniger"),
            ranges=(("zwischen", "und"), ("von", "bis"), ("", "bis")),
            existentials=_words("es gibt", "es sind"),
            determiners=_words("die", "diese"),
        ),
        "es": Grammar(
            spaced=True,
            leads=_kinds(
                exact="|exactamente|solo|sólo",
                at_least="al menos|como mínimo|mínimo|por lo menos|mínimo de",
                at_most="como máximo|a lo sumo|máximo|máximo de|no más de",
            ),
            after_numeral=_kinds(at_least="o más", at_most="o menos"),
            at_end=_kinds(at_least="o más", at_most="o menos"),
            ranges=(("entre", "y"), ("de", "a")),
            existentials=_words("hay"),
            determiners=_words("los", "las", "estos", "estas"),
        ),
        "pt": Grammar(
            spaced=True,
            leads=_kinds(
                exact="|exatamente|exactamente|apenas|só",
                at_least="pelo menos|no mínimo|mínimo de|mínimo",
                at_most="no máximo|máximo de|máximo|não mais de",
            ),
            after_numeral=_kinds(at_least="ou mais", at_most="ou menos"),
            at_end=_kinds(at_least="ou mais", at_most="ou menos"),
            ranges=(("entre", "e"), ("de", "a")),
            existentials=_words("há"),
            determiners=_words("os", "as", "estes", "estas"),
        ),
        "it": Grammar(
            spaced=True,
            leads=_kinds(
                exact="|esattamente|solo|solamente",
                at_least="almeno|come minimo|minimo",
                at_most="al massimo|massimo|al più|non più di",
            ),
            after_numeral=_kinds(at_least="o più", at_most="o meno"),
            at_end=_kinds(at_least="o più", at_most="o meno"),
            ranges=(("tra", "e"), ("fra", "e"), ("da", "a")),
            existentials=_words("ci sono"),
            determiners=_words("i", "gli", "le", "questi", "queste"),
        ),
        "fr": Grammar(
            spaced=True,
            leads=_kinds(
                exact="|exactement|seulement",
                at_least="au moins|au minimum|minimum",
                at_most="au plus|au maximum|maximum|pas plus de",
            ),
            after_numeral=_kinds(at_least="ou plus", at_most="ou moins"),
            at_end=_kinds(at_least="ou plus", at_most="ou moins"),
            ranges=(("entre", "et"), ("de", "à")),
            existentials=_words("il y a"),
            determiners=_words("les", "ces"),
        ),
        # Chinese, Japanese, Korean and Thai are written without word spaces: their markers
        # match as character strings.
        "zh": Grammar(
            spaced=False,
            leads=_kinds(
                exact="|恰好|正好|只有",
                at_least="至少|最少|不少于|不低于",
                at_most="最多|至多|不多于|不超过|不高于",
            ),
            after_numeral=_kinds(at_least="以上|或更多", at_most="以下|或更少"),
            ranges=(("", "到"), ("", "至"), ("", "~"), ("", "-")),
            counters=_words(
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
            existentials=_words("有", "共有"),
            determiners=_words("这些", "那些", "这", "那"),
            linkers=_words("的"),
            subject_markers=_words("有", "共有"),
        ),
        "ja": Grammar(
            spaced=False,
            leads=_kinds(
                exact="|ちょうど|ぴったり",
                at_least="少なくとも|最低でも|最低",
                at_most="多くても|最大で|最大",
            ),
            after_numeral=_kinds(at_least="以上", at_most="以下"),
            ranges=(("", "から"), ("", "~"), ("", "-")),
            counters=_words(
                "匹", "頭", "羽", "個", "人", "本", "枚", "台", "杯", "冊", "輪", "つ", "名"
            ),
            determiners=_words("この", "その", "あの"),
            linkers=_words("の"),
            # The subject and topic particles only; the object particle を implies a verb
            # outside the excerpt ("猫を2匹追加").
            subject_markers=_words("が", "は"),
            endings=_words("います", "いる", "あります", "ある", "です", "だ"),
        ),
        "ko": Grammar(
            spaced=False,
            leads=_kinds(exact="|정확히|딱", at_least="적어도|최소한|최소", at_most="많아야|최대"),
            after_numeral=_kinds(at_least="이상", at_most="이하"),
            ranges=(("", "에서"), ("", "~"), ("", "-")),
            # No 번 ("times"): it counts occasions, not objects.
            counters=_words(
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
            ),
            linkers=_words("의"),
            # Subject and topic particles only: no object (을, 를), "only" (만), "also" (도),
            # "each" (씩) or "and" (과, 와) particle.
            subject_markers=_words("이", "가", "은", "는"),
            endings=_words("있습니다", "있어요", "있다", "있음", "입니다", "이다"),
        ),
        "th": Grammar(
            spaced=False,
            leads=_kinds(
                exact="|พอดี|ตรง",
                at_least="อย่างน้อย|ขั้นต่ำ",
                at_most="ไม่เกิน|อย่างมาก|สูงสุด",
            ),
            after_numeral=_kinds(at_least="ขึ้นไป|หรือมากกว่า", at_most="ลงมา|หรือน้อยกว่า"),
            ranges=(("", "ถึง"), ("", "-"), ("ระหว่าง", "ถึง")),
            # No ชุด ("set"): it multiplies the count.
            counters=_words(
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
                "ผืน",
            ),
            existentials=_words("มี"),
            subject_markers=_words("มี"),
        ),
    }
)

CLAIM_LANGUAGES: Final[tuple[str, ...]] = tuple(GRAMMARS)

# Words that make a noun phrase something other than a plain count of instances: multiplier
# and scale words ("dozen", "Dutzend", "đôi", "coppia"), quantity words, and relative,
# absence or distribution words ("more", "added", "missing", "each"). Protocol-bound
# vocabulary, folded like the text; a noun holding one is refused (N2), never stripped.
NON_TOTAL_WORDS: Final = frozenset(
    _vocabulary(
        # en
        "pair pairs couple couples dozen dozens score scores set sets half halves double"
        " triple twice thrice times both each every another other others more fewer less"
        " extra additional added removed deleted missing absent remaining several many"
        " multiple few some all none no hundreds thousands gross trio trios"
        # vi
        " đôi cặp chục tá trăm nghìn ngàn triệu tỷ tỉ bộ nửa mỗi thêm nữa bớt vài nhiều"
        # id
        " pasang lusin kodi puluh ratus ribu juta setengah separuh beberapa banyak lagi"
        " tambahan setiap tiap masing-masing"
        # ru
        " пара пары пар дюжина дюжины дюжин десяток десятка десятков сотня сотни сотен"
        " тысяча тысячи тысяч половина несколько много ещё еще каждый каждая каждое"
        " комплект"
        # de
        " paar paare dutzend dutzende hundert tausend hälfte halb mehrere viele einige"
        " weitere zusätzliche mehr jede jeder jedes satz doppelt"
        # es
        " par pares docena docenas decena decenas centenar centenares cien mil mitad"
        " varios varias muchos muchas más cada juego"
        # pt
        " dúzia dúzias dezena dezenas centena centenas metade vários várias muitos muitas"
        " mais conjunto"
        # it
        " paio paia coppia coppie dozzina dozzine decina decine centinaio centinaia mille"
        " mila metà vari varie molti molte più ogni ciascun ciascuno"
        # fr
        " paire paires douzaine douzaines dizaine dizaines centaine centaines moitié"
        " plusieurs beaucoup plus chaque lot"
    )
)
# The same classes in scripts written without spaces, matched as substrings.
NON_TOTAL_MARKS: Final = _vocabulary(
    # zh
    "打 双 雙 对 對 副 套 群 些 每 各 再 更 另 又 余 餘 多 几 幾 半"
    " 加 减 減 删 刪 增 添 去掉 移除"
    # ja
    " ダース 組 対 足 ペア セット 追加 削除 ずつ"
    # ko
    " 다스 쌍 켤레 추가 제거 삭제 여러 몇"
    # th
    " โหล คู่ ชุด แพ็ค ครึ่ง หลาย อีก เพิ่ม ลบ"
)

# Thai, Hangul Jamo, kana, Hangul compatibility Jamo, CJK ideographs (extension A and the
# basic block), Hangul syllables and CJK compatibility ideographs.
_CHAR_SCRIPT: Final = re.compile("[฀-๿ᄀ-ᇿ぀-ヿ㄰-㆏㐀-䶿一-鿿가-힯豈-﫿]")
_PUNCTUATION: Final = " \t\r\n.!。！"  # noqa: RUF001 (CJK full stop and fullwidth mark)
# After NFKC: hyphen-minus, hyphen, figure dash, en dash, em dash and minus join a range,
# and so do the tilde and the wave dash (the fullwidth forms fold to these).
_DASHES: Final = "-‐‒–—−"  # noqa: RUF001 (the dashes named above)
_TILDES: Final = "~〜"
_DASH_FOLD: Final = str.maketrans({**dict.fromkeys(_DASHES, "-"), **dict.fromkeys(_TILDES, "~")})
_DIGIT_RANGE: Final = re.compile(r"(\d+)[-~](\d+)")
# "2 - 4 mugs": a dash between two digit runs joins them whatever the spaces around it.
_SPACED_DASH: Final = re.compile(r"(?<=\d)\s*([-~])\s*(?=\d)")
# Bounded parser limit: the longest numeral phrase read ("a hundred and twenty one").
_MAX_NUMERAL_WORDS: Final = 6
# A numeral word is letters, or letter runs joined by hyphens ("vingt-deux"): the word readers
# read letter runs only, so a glued sign ("<deux", "hai+", "deux:") would vanish unread.
_NUMERAL_WORD: Final = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")


@dataclass(frozen=True, slots=True)
class _Subject:
    """The counted noun the bound entities name, and the number the entity text cites."""

    noun: str
    value: int | None


def _normal(text: str) -> str:
    folded = fold_text(text).translate(_DASH_FOLD)
    return _SPACED_DASH.sub(r"\1", " ".join(folded.split())).strip(_PUNCTUATION)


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


def _contains(words: Sequence[str], marker: Sequence[str]) -> bool:
    size = len(marker)
    return any(tuple(words[start : start + size]) == tuple(marker) for start in range(len(words)))


def _comparison_markers() -> tuple[tuple[tuple[str, ...], ...], tuple[str, ...]]:
    spaced: set[tuple[str, ...]] = set()
    marks: set[str] = set()
    for grammar in GRAMMARS.values():
        for table in (grammar.leads, grammar.after_numeral, grammar.at_end):
            for markers in table.values():
                for marker in markers:
                    if marker and grammar.spaced:
                        spaced.add(tuple(marker.split()))
                    elif marker:
                        marks.add(marker)
    return tuple(sorted(spaced)), tuple(sorted(marks))


_COMPARISON_WORDS, _COMPARISON_MARKS = _comparison_markers()


def _noun_ok(noun: str) -> bool:
    """A folded noun phrase that cites no numeral, multiplier, scale or comparison (N2).

    Every reader must read it as numeral-free and complete; no word of ``NON_TOTAL_WORDS``,
    no mark of ``NON_TOTAL_MARKS`` and no comparison marker of any grammar may occur, with
    or without a numeral before it ("打鸡蛋", "켤레 신발", "คู่ รองเท้า").
    """

    if not noun or any(character.isnumeric() for character in noun) or numeral_tokens(noun):
        return False
    values, complete = english_numeral_reading(noun)
    foreign = read_word_numerals(noun)
    if values or not complete or foreign.values or not foreign.complete:
        return False
    words = noun.split()
    squeezed = noun.replace(" ", "")
    return (
        not any(word in NON_TOTAL_WORDS for word in words)
        and not any(mark in squeezed for mark in (*NON_TOTAL_MARKS, *_COMPARISON_MARKS))
        and not any(_contains(words, marker) for marker in _COMPARISON_WORDS)
    )


def _spaced_value(code: str, words: Sequence[str]) -> int | None:
    if len(words) == 1 and (value := _digits(words[0])) is not None:
        return value
    if code == "en":
        value = english_cardinal_phrase(words)
        return value if value is not None and 0 < value <= COUNT_VALUE_MAX else None
    if not all(_NUMERAL_WORD.fullmatch(word) for word in words):
        return None
    return phrase_value(code, words)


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


def _opened(words: Sequence[str], marker: str) -> Sequence[str] | None:
    """``words`` after the space-separated ``marker`` that opens them (all of them for "")."""

    parts = marker.split()
    return words[len(parts) :] if list(words[: len(parts)]) == parts else None


def _after(words: Sequence[str], markers: Iterable[str]) -> list[Sequence[str]]:
    """``words`` itself, plus ``words`` after each non-empty marker that opens it."""

    found: list[Sequence[str]] = [words]
    for marker in markers:
        if marker and (rest := _opened(words, marker)) is not None:
            found.append(rest)
    return found


def _before(words: Sequence[str], markers: Iterable[str]) -> list[Sequence[str]]:
    """``words`` itself, plus ``words`` before each space-separated marker that closes it."""

    found: list[Sequence[str]] = [words]
    for marker in markers:
        parts = marker.split()
        if parts and len(words) >= len(parts) and list(words[-len(parts) :]) == parts:
            found.append(words[: -len(parts)])
    return found


def _skip(text: str, markers: Iterable[str]) -> list[str]:
    """``text`` itself, plus ``text`` after each marker that opens it (no word spaces)."""

    return [
        text,
        *(text[len(marker) :] for marker in markers if marker and text.startswith(marker)),
    ]


def _marked(
    table: Mapping[ClaimKind, tuple[str, ...]], words: Sequence[str]
) -> list[tuple[ClaimKind, Sequence[str], bool]]:
    """``(kind, rest, marked)`` for no marker (exact) and each marker of ``table`` opening
    ``words``; ``marked`` tells an explicit marker ("exactly") from none."""

    found: list[tuple[ClaimKind, Sequence[str], bool]] = [(ClaimKind.EXACT, words, False)]
    for kind, markers in table.items():
        found.extend((kind, rest, True) for rest in _after(words, (m for m in markers if m))[1:])
    return found


def _merge(kinds: Iterable[ClaimKind], *, explicit_exact: bool = False) -> ClaimKind | None:
    """The one kind a phrase's markers agree on (none, or the same non-exact kind repeated).

    An explicit exact marker is a kind of its own: "exactly two or more" has none.
    """

    named = {kind for kind in kinds if kind is not ClaimKind.EXACT}
    if not named:
        return ClaimKind.EXACT
    if explicit_exact:
        return None
    return next(iter(named)) if len(named) == 1 else None


def _claim(kind: ClaimKind, value: int) -> CountClaim:
    if kind is ClaimKind.AT_LEAST:
        return CountClaim(kind, low=value)
    if kind is ClaimKind.AT_MOST:
        return CountClaim(kind, high=value)
    return CountClaim(ClaimKind.EXACT, low=value, high=value)


def _spaced_entity(code: str, grammar: Grammar, body: Sequence[str], subject: _Subject) -> bool:
    """Whether ``body`` is "[counter] [ENTITY]": nothing, or the subject noun (I3)."""

    for words in _after(body, grammar.counters):
        if not words:
            return True
        if " ".join(words) == subject.noun or (
            code == "en" and entity_phrase_matches(words, subject.noun)
        ):
            return True
    return False


def _read_spaced(code: str, grammar: Grammar, text: str, subject: _Subject) -> set[CountClaim]:
    claims: set[CountClaim] = set()
    for opened in _after(text.split(), grammar.existentials):
        for body, end_kind in _closings(grammar, opened):
            claims.update(_spaced_numeral(code, grammar, body, end_kind, subject))
        for body in _before(opened, grammar.endings):
            claims.update(_spaced_range(code, grammar, body, subject))
    return claims


def _closings(grammar: Grammar, words: Sequence[str]) -> list[tuple[Sequence[str], ClaimKind]]:
    """``words`` without an optional ending and before it an optional at-end marker."""

    found: list[tuple[Sequence[str], ClaimKind]] = []
    for body in _before(words, grammar.endings):
        found.append((body, ClaimKind.EXACT))
        for kind, markers in grammar.at_end.items():
            found.extend((rest, kind) for rest in _before(body, markers)[1:])
    return found


def _spaced_numeral(
    code: str, grammar: Grammar, words: Sequence[str], end_kind: ClaimKind, subject: _Subject
) -> set[CountClaim]:
    claims: set[CountClaim] = set()
    for lead_kind, led, lead_marked in _marked(grammar.leads, words):
        explicit = lead_marked and lead_kind is ClaimKind.EXACT
        for rest in _after(led, grammar.determiners):
            for size in range(1, min(_MAX_NUMERAL_WORDS, len(rest)) + 1):
                value = _spaced_value(code, rest[:size])
                if value is None:
                    continue
                for after_kind, body, _ in _marked(grammar.after_numeral, rest[size:]):
                    merged = _merge((lead_kind, after_kind, end_kind), explicit_exact=explicit)
                    if merged is not None and _spaced_entity(code, grammar, body, subject):
                        claims.add(_claim(merged, value))
    return claims


def _spaced_range(
    code: str, grammar: Grammar, words: Sequence[str], subject: _Subject
) -> set[CountClaim]:
    claims: set[CountClaim] = set()
    for rest in _after(words, grammar.determiners):
        bounds: list[tuple[int, int, Sequence[str]]] = []
        if rest and (matched := _DIGIT_RANGE.fullmatch(rest[0])) is not None:
            low, high = _digits(matched.group(1)), _digits(matched.group(2))
            if low is not None and high is not None:
                bounds.append((low, high, rest[1:]))
        for opening, join in grammar.ranges:
            if (opened := _opened(rest, opening)) is not None:
                bounds.extend(_word_range(code, opened, join))
        for low, high, body in bounds:
            if low <= high and _spaced_entity(code, grammar, body, subject):
                claims.add(CountClaim(ClaimKind.RANGE, low=low, high=high))
    return claims


def _word_range(code: str, words: Sequence[str], join: str) -> list[tuple[int, int, Sequence[str]]]:
    found: list[tuple[int, int, Sequence[str]]] = []
    for first in range(1, min(_MAX_NUMERAL_WORDS, len(words)) + 1):
        low = _spaced_value(code, words[:first])
        rest = _opened(words[first:], join)
        if low is None or rest is None:
            continue
        for second in range(1, min(_MAX_NUMERAL_WORDS, len(rest)) + 1):
            high = _spaced_value(code, rest[:second])
            if high is not None:
                found.append((low, high, rest[second:]))
    return found


def _read_chars(code: str, grammar: Grammar, text: str, subject: _Subject) -> set[CountClaim]:
    squeezed = text.replace(" ", "")
    noun = subject.noun.replace(" ", "")
    closing = {"", *grammar.endings}
    entity_closing = {
        *closing,
        *(marker + ending for marker in grammar.subject_markers for ending in grammar.endings),
    }
    claims: set[CountClaim] = set()
    for opened in _skip(squeezed, grammar.existentials):
        # Numeral first: "三只猫", "少なくとも3匹の猫がいる", "세 마리의 고양이", "两只".
        for rest in _skip(opened, grammar.determiners):
            for claim, tail in _chars_count(code, grammar, rest):
                if tail in closing or any(
                    body.startswith(noun) and body[len(noun) :] in entity_closing
                    for body in _skip(tail, grammar.linkers)
                ):
                    claims.add(claim)
        # Entity first: "猫が3匹いる", "고양이 세 마리 이상", "แมว 3 ตัว", "杯子有三个".
        if opened.startswith(noun):
            for rest in _skip(opened[len(noun) :], grammar.subject_markers):
                claims.update(
                    claim for claim, tail in _chars_count(code, grammar, rest) if tail in closing
                )
    return claims


def _chars_count(code: str, grammar: Grammar, text: str) -> list[tuple[CountClaim, str]]:
    """``(claim, rest)`` of each "[lead] NUMERAL [counter] [after]" or range opening ``text``."""

    found: list[tuple[CountClaim, str]] = []
    joins = tuple(join for _, join in grammar.ranges)
    for lead_kind, markers in grammar.leads.items():
        for marker in markers:
            if not text.startswith(marker):
                continue
            first = _char_numeral(code, text[len(marker) :])
            if first is None:
                continue
            end, value = first
            for after in _skip(text[len(marker) + end :], grammar.counters):
                for after_kind, after_markers in (
                    (ClaimKind.EXACT, ("",)),
                    *grammar.after_numeral.items(),
                ):
                    for after_marker in after_markers:
                        explicit = bool(marker) and lead_kind is ClaimKind.EXACT
                        merged = _merge((lead_kind, after_kind), explicit_exact=explicit)
                        if merged is not None and after.startswith(after_marker):
                            found.append((_claim(merged, value), after[len(after_marker) :]))
                if not marker:
                    # A range has no lead: "at least 2 to 4" is not a range.
                    found.extend(_chars_range(code, grammar, after, value, joins))
    for opening, join in grammar.ranges:
        if opening and text.startswith(opening):
            first = _char_numeral(code, text[len(opening) :])
            if first is not None:
                after_low = text[len(opening) + first[0] :]
                for after in _skip(after_low, grammar.counters):
                    found.extend(_chars_range(code, grammar, after, first[1], (join,)))
    return found


def _chars_range(
    code: str, grammar: Grammar, text: str, low: int, joins: Sequence[str]
) -> list[tuple[CountClaim, str]]:
    found: list[tuple[CountClaim, str]] = []
    for join in joins:
        if not join or not text.startswith(join):
            continue
        second = _char_numeral(code, text[len(join) :])
        if second is None or second[1] < low:
            continue
        rest = text[len(join) + second[0] :]
        claim = CountClaim(ClaimKind.RANGE, low=low, high=second[1])
        found.extend((claim, tail) for tail in _skip(rest, grammar.counters))
    return found


def _subject(entity: str) -> _Subject | None:
    """The noun of one bound entity text, with the number it cites, else ``None`` (I3, N2)."""

    text = _normal(entity)
    if _noun_ok(text):
        return _Subject(text, None)
    found: set[_Subject] = set()
    words = text.split()
    for code, grammar in GRAMMARS.items():
        if grammar.spaced:
            for rest in _after(words, grammar.determiners):
                for size in range(1, min(_MAX_NUMERAL_WORDS, len(rest)) + 1):
                    value = _spaced_value(code, rest[:size])
                    if value is None:
                        continue
                    for body in _after(rest[size:], grammar.counters):
                        if _noun_ok(noun := " ".join(body)):
                            found.add(_Subject(noun, value))
        elif _CHAR_SCRIPT.search(text):
            for rest in _skip(text.replace(" ", ""), grammar.determiners):
                first = _char_numeral(code, rest)
                if first is None:
                    continue
                for after in _skip(rest[first[0] :], grammar.counters):
                    found.update(
                        _Subject(noun, first[1])
                        for noun in _skip(after, grammar.linkers)
                        if _noun_ok(noun)
                    )
    values = {subject.value for subject in found}
    nouns = sorted({subject.noun for subject in found}, key=len)
    # The readings may differ only by a counter or linker left before the same noun ("只猫",
    # "猫"); the bare noun is the subject, and the claim text's own counter is optional.
    if len(values) != 1 or not all(noun.endswith(nouns[0]) for noun in nouns):
        return None
    return _Subject(nouns[0], values.pop())


def _one_subject(bound_entities: Sequence[str]) -> _Subject | None:
    subjects = {_subject(entity) for entity in bound_entities}
    if len(subjects) != 1:
        return None
    return subjects.pop()


def read_claim(text: str, bound_entities: Sequence[str]) -> CountClaim | None:
    """The total the whole of ``text`` states of the bound entity, else ``None`` (I1, I3).

    ``bound_entities`` are the recorded texts of the ledger entities the COUNT item is bound
    to; they must name exactly one subject. Every language is tried; the text must read as
    exactly one claim, and a number the entity text cites must be the claim's own.
    """

    subject = _one_subject(bound_entities)
    folded = _normal(text)
    if subject is None or not folded or not _digits_agree(text):
        return None
    claims: set[CountClaim] = set()
    for found in _claims_by_language(folded, subject).values():
        claims.update(found)
    if len(claims) != 1:
        return None
    claim = claims.pop()
    if subject.value is not None and claim != _claim(ClaimKind.EXACT, subject.value):
        # "three" bound to "three red tulips": the entity's own number must be the total.
        return None
    return claim


def _claims_by_language(folded: str, subject: _Subject) -> dict[str, set[CountClaim]]:
    # Each grammar on its own: ``read_claim`` takes the union, ``claim_languages`` the keys.
    found: dict[str, set[CountClaim]] = {}
    for code, grammar in GRAMMARS.items():
        if grammar.spaced:
            found[code] = _read_spaced(code, grammar, folded, subject)
        elif _CHAR_SCRIPT.search(folded):
            found[code] = _read_chars(code, grammar, folded, subject)
    return found


# The numeral and entity slots of a change template.
_NUM: Final = "NUM"
_ENT: Final = "ENT"


@dataclass(frozen=True, slots=True)
class _ChangeForm:
    """One closed change template: ``sign`` -1 removes, +1 adds.

    Each slot is ``_NUM``, ``_ENT`` or a tuple of literal alternatives ("" makes it optional).
    """

    sign: int
    slots: tuple[str | tuple[str, ...], ...]


def _forms(sign: int, *templates: str) -> tuple[_ChangeForm, ...]:
    """Templates written as slots joined by " / ", alternatives by "|"."""

    return tuple(
        _ChangeForm(
            sign,
            tuple(
                part if part in (_NUM, _ENT) else tuple(fold_text(item) for item in part.split("|"))
                for part in template.split(" / ")
            ),
        )
        for template in templates
    )


_JA_REMOVE = (
    "削除|削除して|削除してください|取り除いて|取り除いてください|消して|消してください"
    "|除去して|除去してください|減らして|減らしてください"
)
_JA_ADD = "追加|追加して|追加してください|足して|足してください|増やして|増やしてください"
_KO_REMOVE = (
    "제거|제거해|제거해줘|제거해주세요|제거하세요|삭제|삭제해|삭제해줘|삭제해주세요|삭제하세요"
    "|없애|없애줘|없애주세요|빼|빼줘|빼주세요|줄여|줄여줘|줄여주세요"
)
_KO_ADD = "추가|추가해|추가해줘|추가해주세요|추가하세요|늘려|늘려줘|늘려주세요"

# Safety-bound closed allowlist of the change forms (decisions 298d, 302c; R-REL): a removal
# ("remove one of the cups", T2) or an addition ("add two more mugs") of the ONE bound
# subject, nothing else. Protocol-bound vocabulary from the author's grammar knowledge, not
# reviewed by native speakers. Chinese, Japanese, Korean and Thai match without word spaces.
# Vietnamese bare "bỏ" also means "put" ("bỏ 2 viên đá vào cốc"), so only a compound with an
# unambiguous removal word ("bỏ đi", "bỏ bớt", "loại bỏ") reads as one.
CHANGE_FORMS: Final[Mapping[str, tuple[_ChangeForm, ...]]] = MappingProxyType(
    {
        "en": (
            *_forms(
                -1,
                f"remove|delete|erase|take away|take out|get rid of / {_NUM} / of the|of| / {_ENT}",
                f"{_NUM} / fewer|less / {_ENT}",
            ),
            *_forms(1, f"add / {_NUM} / more| / {_ENT}", f"{_NUM} / more / {_ENT}"),
        ),
        "vi": (
            *_forms(
                -1,
                "xóa|xoá|xóa bỏ|xoá bỏ|xóa đi|xoá đi|bỏ đi|bỏ bớt|loại bỏ|bớt|bớt đi"
                f" / {_NUM} / trong số|trong những| / {_ENT}",
            ),
            *_forms(1, f"thêm / {_NUM} / {_ENT} / nữa|"),
        ),
        "id": (
            *_forms(-1, f"hapus|hapuskan|hilangkan|buang|singkirkan / {_NUM} / {_ENT}"),
            *_forms(1, f"tambahkan|tambah / {_NUM} / {_ENT} / lagi|", f"{_NUM} / {_ENT} / lagi"),
        ),
        "ru": (
            *_forms(
                -1,
                f"удали|удалите|убери|уберите / {_NUM} / из| / {_ENT}",
                f"на / {_NUM} / {_ENT} / меньше",
            ),
            *_forms(
                1,
                f"добавь|добавьте / ещё| / {_NUM} / {_ENT}",
                f"ещё / {_NUM} / {_ENT}",
                f"на / {_NUM} / {_ENT} / больше",
            ),
        ),
        "de": (
            *_forms(
                -1,
                f"entferne|entfernen sie|lösche|löschen sie / {_NUM} / der|von den| / {_ENT}",
                f"{_NUM} / {_ENT} / weniger",
            ),
            *_forms(
                1,
                f"füge|fügen sie / {_NUM} / weitere| / {_ENT} / hinzu",
                f"{_NUM} / weitere / {_ENT}",
                f"{_NUM} / {_ENT} / mehr",
            ),
        ),
        "es": (
            *_forms(
                -1,
                f"quita|elimina|borra|saca|quite|elimine|borre|saque / {_NUM} / de las|de los|"
                f" / {_ENT}",
                f"{_NUM} / {_ENT} / menos",
            ),
            *_forms(
                1,
                f"añade|agrega|añada|agregue / {_NUM} / {_ENT} / más|",
                f"{_NUM} / {_ENT} / más",
            ),
        ),
        "pt": (
            *_forms(
                -1,
                "remova|retire|tire|apague|elimine|remove|retira|tira|apaga|elimina"
                f" / {_NUM} / das|dos|de| / {_ENT}",
                f"{_NUM} / {_ENT} / a menos",
            ),
            *_forms(
                1,
                f"adicione|acrescente|adiciona|acrescenta / mais| / {_NUM} / {_ENT} / a mais|",
                f"mais / {_NUM} / {_ENT}",
                f"{_NUM} / {_ENT} / a mais",
            ),
        ),
        "it": (
            *_forms(
                -1,
                "rimuovi|togli|elimina|cancella|rimuova|tolga|elimini|cancelli"
                f" / {_NUM} / delle|dei|degli| / {_ENT}",
                f"{_NUM} / {_ENT} / in meno",
            ),
            *_forms(
                1,
                f"aggiungi|aggiunga / altre|altri| / {_NUM} / {_ENT} / in più|",
                f"altre|altri / {_NUM} / {_ENT}",
                f"{_NUM} / {_ENT} / in più",
            ),
        ),
        "fr": (
            *_forms(
                -1,
                "supprime|supprimez|retire|retirez|enlève|enlevez|efface|effacez"
                f" / {_NUM} / des| / {_ENT}",
                f"{_NUM} / {_ENT} / de moins|en moins",
            ),
            *_forms(
                1,
                f"ajoute|ajoutez / encore| / {_NUM} / {_ENT} / de plus|en plus|",
                f"encore / {_NUM} / {_ENT}",
                f"{_NUM} / {_ENT} / de plus|en plus",
            ),
        ),
        "zh": (
            *_forms(
                -1,
                "去掉|删除|删掉|删去|刪除|刪掉|刪去|移除|拿走|拿掉|去除|移走"
                f" / 其中| / {_NUM} / {_ENT}",
            ),
            *_forms(1, f"再加|多加|添加|增加|加上|再添加|再增加|再添|加 / {_NUM} / {_ENT}"),
        ),
        "ja": (
            *_forms(
                -1,
                f"{_ENT} / を / {_NUM} / {_JA_REMOVE}",
                f"{_NUM} / の / {_ENT} / を / {_JA_REMOVE}",
            ),
            *_forms(
                1,
                f"{_ENT} / を / もう| / {_NUM} / {_JA_ADD}",
                f"もう| / {_NUM} / の / {_ENT} / を / {_JA_ADD}",
            ),
        ),
        "ko": (
            *_forms(
                -1,
                f"{_ENT} / 을|를| / {_NUM} / 을|를| / {_KO_REMOVE}",
                f"{_NUM} / 의| / {_ENT} / 을|를| / {_KO_REMOVE}",
            ),
            *_forms(1, f"{_ENT} / 을|를| / 더| / {_NUM} / 을|를| / 더| / {_KO_ADD}"),
        ),
        "th": (
            *_forms(
                -1,
                f"ลบ / {_ENT} / ออก| / {_NUM} / ออก|",
                f"เอา|นำ / {_ENT} / ออก / {_NUM}",
                f"เอา|นำ / {_ENT} / {_NUM} / ออก",
            ),
            *_forms(1, f"เพิ่ม / {_ENT} / อีก| / {_NUM}", f"{_ENT} / อีก / {_NUM}"),
        ),
    }
)
# Safety-bound: the article forms of "one" a change form reads as 1 in its numeral slot only
# ("Entferne eine der Tassen", "salah satu cangkir"); the numeral readers do not read them.
_ONES: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType(
    {
        "id": _words("salah satu", "sebuah", "seekor", "seorang"),
        "ru": _words("одну", "одна", "один", "одно"),
        "de": _words("ein", "eine", "einen", "eines", "eins"),
        "es": _words("un", "una", "uno"),
        "pt": _words("um", "uma"),
        "it": _words("un", "una", "uno"),
        "fr": _words("un", "une"),
    }
)


# Safety-bound: in these languages the written "one" is also the indefinite article
# ("eine Tasse mehr" may mean "a cup" or "one cup"), so a word "one" reads as 1 only
# before "of the" ("eine der Tassen", "uno de los vasos"), where it can only be the
# numeral. Anywhere else it reads no number, even before a grammatical singular, and an
# agreement mismatch ("ein Tassen mehr") is refused alike; a digit still reads.
_PARTITIVES: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType(
    {
        "ru": _words("из"),
        "de": _words("der", "von den"),
        "es": _words("de las", "de los"),
        "pt": _words("das", "dos"),
        "it": _words("delle", "dei", "degli"),
        "fr": _words("des"),
    }
)


def _change_value(code: str, words: Sequence[str], rest: Sequence[str]) -> int | None:
    """The number ``words`` write in a numeral slot that ``rest`` follows, else ``None``."""

    value = _spaced_value(code, words)
    if value is None and " ".join(words) in _ONES.get(code, ()):
        value = 1
    if (
        value == 1
        and code in _PARTITIVES
        and not (len(words) == 1 and _digits(words[0]) is not None)
        and not any(_opened(rest, marker) is not None for marker in _PARTITIVES[code])
    ):
        return None
    return value if value is not None and value >= 1 else None


def _change_noun(code: str, grammar: Grammar, words: Sequence[str], subject: _Subject) -> bool:
    """Whether ``words`` are "[counter] ENTITY": the subject noun itself, never nothing (I3)."""

    for body in _after(words, grammar.counters):
        if body and (
            " ".join(body) == subject.noun
            or (code == "en" and entity_phrase_matches(body, subject.noun))
        ):
            return True
    return False


def _spaced_change(
    code: str,
    grammar: Grammar,
    slots: Sequence[str | tuple[str, ...]],
    words: Sequence[str],
    subject: _Subject,
    value: int | None,
) -> set[int]:
    """The numbers of every reading of all of ``words`` by ``slots``."""

    if not slots:
        return {value} if value is not None and not words else set()
    slot, rest = slots[0], slots[1:]
    found: set[int] = set()
    if slot == _NUM:
        for size in range(1, min(_MAX_NUMERAL_WORDS, len(words)) + 1):
            if (number := _change_value(code, words[:size], words[size:])) is not None:
                found |= _spaced_change(code, grammar, rest, words[size:], subject, number)
    elif slot == _ENT:
        for size in range(1, len(words) + 1):
            if _change_noun(code, grammar, words[:size], subject):
                found |= _spaced_change(code, grammar, rest, words[size:], subject, value)
    else:
        for alternative in slot:
            if (opened := _opened(words, alternative)) is not None:
                found |= _spaced_change(code, grammar, rest, opened, subject, value)
    return found


def _chars_change(
    code: str,
    grammar: Grammar,
    slots: Sequence[str | tuple[str, ...]],
    text: str,
    noun: str,
    value: int | None,
) -> set[int]:
    """The numbers of every reading of all of ``text`` (no word spaces) by ``slots``."""

    if not slots:
        return {value} if value is not None and not text else set()
    slot, rest = slots[0], slots[1:]
    found: set[int] = set()
    if slot == _NUM:
        numeral = _char_numeral(code, text)
        if numeral is not None and numeral[1] >= 1:
            for after in _skip(text[numeral[0] :], grammar.counters):
                found |= _chars_change(code, grammar, rest, after, noun, numeral[1])
    elif slot == _ENT:
        if text.startswith(noun):
            found |= _chars_change(code, grammar, rest, text[len(noun) :], noun, value)
    else:
        for alternative in slot:
            if text.startswith(alternative):
                found |= _chars_change(code, grammar, rest, text[len(alternative) :], noun, value)
    return found


def read_change(text: str, bound_entities: Sequence[str]) -> int | None:
    """The signed change of the bound entity the whole ``text`` asks for, else ``None``.

    -k for a removal ("remove one of the cups", "猫を1匹削除して"), +k for an addition ("add
    two more mugs", "再加两个杯子"), read only from one closed form of ``CHANGE_FORMS``.
    ``bound_entities`` must name exactly one subject, which may cite no number of its own
    (I3); every language is tried and the text must read as exactly one change. The caller
    checks the numerals (I2, ``count_observation.application_change``).
    """

    subject = _one_subject(bound_entities)
    folded = _normal(text)
    if subject is None or subject.value is not None or not folded or not _digits_agree(text):
        return None
    changes: set[int] = set()
    for found in _changes_by_language(folded, subject).values():
        changes.update(found)
    if len(changes) != 1:
        return None
    change = changes.pop()
    return change if abs(change) <= COUNT_VALUE_MAX else None


def _changes_by_language(folded: str, subject: _Subject) -> dict[str, set[int]]:
    # Each language's change forms on their own: signed values per language code.
    found: dict[str, set[int]] = {}
    for code, forms in CHANGE_FORMS.items():
        grammar = GRAMMARS[code]
        signed: set[int] = set()
        for form in forms:
            if grammar.spaced:
                values = _spaced_change(code, grammar, form.slots, folded.split(), subject, None)
            elif _CHAR_SCRIPT.search(folded):
                noun = subject.noun.replace(" ", "")
                squeezed = folded.replace(" ", "")
                values = _chars_change(code, grammar, form.slots, squeezed, noun, None)
            else:
                values = set()
            signed.update(form.sign * value for value in values)
        found[code] = signed
    return found


def claim_languages(text: str, bound_entities: Sequence[str]) -> frozenset[str]:
    """Every grammar language that, run on its own, reads ``text`` of the bound entity.

    Decision 317(2), pre-mortem flaw 3: the language scope of a count attestation. Each
    grammar and each language's change forms run independently (the same per-language
    readers ``read_claim`` and ``read_change`` merge), so a text two grammars read names
    both. Empty when no grammar reads it, the subject is not exactly one entity or the
    digits disagree; an empty set never lies inside a qualification (fail closed).
    """

    subject = _one_subject(bound_entities)
    folded = _normal(text)
    if subject is None or not folded or not _digits_agree(text):
        return frozenset()
    codes = {code for code, found in _claims_by_language(folded, subject).items() if found}
    if subject.value is None:
        codes.update(code for code, found in _changes_by_language(folded, subject).items() if found)
    return frozenset(codes)


def numeral_free_noun(text: str) -> bool:
    """``text`` names a noun phrase no grammar reads a numeral or comparison in (N2)."""

    return _noun_ok(_normal(text))


__all__ = [
    "CHANGE_FORMS",
    "CLAIM_LANGUAGES",
    "GRAMMARS",
    "NON_TOTAL_MARKS",
    "NON_TOTAL_WORDS",
    "ClaimKind",
    "CountClaim",
    "Grammar",
    "claim_languages",
    "numeral_free_noun",
    "read_change",
    "read_claim",
]
