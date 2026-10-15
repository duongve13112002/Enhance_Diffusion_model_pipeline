"""Word-numeral readers for many languages (decisions 298e, 299d).

Every reader is an allowlist built forward: the spellings of 1..999 are generated from small
per-language tables and the reader looks a span up in that closed set, so a form the generator
does not produce is never read. A reader is independent of the others (I2): it reads the text
alone and a span it cannot read is skipped and marks its reading incomplete; it never hides
another numeral and never guesses a value.

Enabled word-numeral readers (R-255): ``configs/languages/numerals.json`` ``enabled_languages``
names the languages whose numerals may type a count, a subset of ``SUPPORTED_LANGUAGES``.
Disabling a language only makes a check stricter: every reader still runs, a value a
disabled reader finds is kept and leaves the reading incomplete (``read_word_numerals``), so
the count stays unverified; the claim readers and the multi-word masking keep every table.
For any enabled subset, a complete reading is also a complete reading with every language
enabled, with equal values (the invariant the property tests hold).

Supported word-numeral readers (``SUPPORTED_LANGUAGES``): Vietnamese, Indonesian, Russian
(nominative), German, Spanish, Portuguese, Italian, French (incl. Belgian/Swiss forms), native
Korean, native Japanese (``hitotsu`` series) and Thai. English word numerals live in
``observation_audit.english_numeral_reading`` (decision 278); digits of any script and
structural Han numerals (Chinese, Japanese and Korean hanja) are ``add_counts`` (282d). A
language outside this set stays unread, so a text in it is never typed.

Fail-closed rules shared by the readers:

- Indefinite articles that double as the numeral one ("un", "ein", "una", "um") are not
  numerals alone, as English "a" is not; they are read only inside a longer numeral
  ("vingt et un", "einundzwanzig").
- A word that is a numeral here and a common word of another supported language ("elf",
  "once") is never read; it marks the reading incomplete.
- Multiplier and scale words ("Dutzend", "douzaine", "docena", "mil", "тысяча", "nghìn", "二打",
  "다스", "โหล") mark the reading incomplete; a compound with a scale ("zweitausend") is read
  completely or not at all.
- Korean "yeol" (10) and the determiners ("han", "du", "se", "ne", "seumu") read only before a
  counter and never as an ordinal or a multiple ("du beonjjae", "han ssang"). The English
  reader owns "six" (``ENGLISH_OWNED``); "cent", "Uno", "venti", "Otto", "Lima" and "seize"
  are read but never typed (``ambiguous``).
- Only the nominative/standard forms are read. Other case forms (Russian "dvukh") are unread.
- Thai has no word boundary: a numeral is read only when followed by the end of the text, a
  non-Thai character or a classifier of ``THAI_CLASSIFIERS``, so "chair" and "may" are not
  read as 9 and 5.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, NamedTuple

from image_correction.language_tables import active_numeral_languages

# Protocol-bound parser bound shared with ``add_counts.COUNT_VALUE_MAX``: the tables stop here.
_MAX_NUMBER: Final = 999


class WordReading(NamedTuple):
    """The numerals one reader read in a text."""

    values: tuple[int, ...]
    # Every numeral-looking span of the text was read by this reader.
    complete: bool


def _fold(text: str) -> str:
    # NFKC folds the fullwidth forms and "ß"; Russian text writes both yo and ye for the
    # same letter, so the former folds to the latter.
    return unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")  # noqa: RUF001


def _forms(*spellings: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(_fold(spelling) for spelling in spellings))


def _transliterations(spelling: str) -> tuple[str, ...]:
    # German writes umlauts as digraphs when the letter is missing.
    plain = spelling.replace("ü", "ue").replace("ö", "oe").replace("ä", "ae")
    return _forms(spelling, plain)


def _build(spellings: Callable[[int], Iterable[str]]) -> dict[tuple[str, ...], int]:
    table: dict[tuple[str, ...], int] = {}
    for number in range(1, _MAX_NUMBER + 1):
        for spelling in spellings(number):
            key = tuple(_LETTER_RUN.findall(_fold(spelling)))
            if table.setdefault(key, number) != number:
                raise ValueError(f"numeral spelling {spelling!r} is ambiguous")
    return table


_LETTER_RUN: Final = re.compile(r"[^\W\d_]+")


# Vietnamese ---------------------------------------------------------------------------
_VI_UNITS: Final = {
    1: "một",
    2: "hai",
    3: "ba",
    4: "bốn",
    5: "năm",
    6: "sáu",
    7: "bảy",
    8: "tám",
    9: "chín",
}


def _vi_units_after_tens(unit: int) -> tuple[str, ...]:
    # After "mươi": 1 is "một" or "mốt", 4 "bốn" or "tư", 5 "lăm".
    return {
        1: ("một", "mốt"),
        4: ("bốn", "tư"),
        5: ("lăm",),
    }.get(unit, (_VI_UNITS[unit],))


def _vi(number: int) -> Iterable[str]:
    hundreds, tens, unit = number // 100, number // 10 % 10, number % 10
    heads = [f"{_VI_UNITS[hundreds]} trăm"] if hundreds else [""]
    if tens == 0 and unit == 0:
        tails = [""]
    elif tens == 0:
        tails = (
            [f"{zero} {_VI_UNITS[unit]}" for zero in ("linh", "lẻ")]
            if hundreds
            else [_VI_UNITS[unit]]
        )
    elif tens == 1:
        tails = ["mười" if unit == 0 else f"mười {'lăm' if unit == 5 else _VI_UNITS[unit]}"]
    else:
        stem = f"{_VI_UNITS[tens]} mươi"
        tails = [stem] if unit == 0 else [f"{stem} {word}" for word in _vi_units_after_tens(unit)]
    return [" ".join(part for part in (head, tail) if part) for head in heads for tail in tails]


# Indonesian ---------------------------------------------------------------------------
_ID_UNITS: Final = {
    1: "satu",
    2: "dua",
    3: "tiga",
    4: "empat",
    5: "lima",
    6: "enam",
    7: "tujuh",
    8: "delapan",
    9: "sembilan",
}


def _id_below_hundred(number: int) -> list[str]:
    tens, unit = divmod(number, 10)
    if number < 10:
        base = [_ID_UNITS[number]]
        return base + (["depalan"] if number == 8 else [])
    if number == 10:
        return ["sepuluh"]
    if number == 11:
        return ["sebelas"]
    if number < 20:
        return [f"{_ID_UNITS[unit]} belas"] + (["depalan belas"] if unit == 8 else [])
    stem = f"{_ID_UNITS[tens]} puluh"
    return [stem] if unit == 0 else [f"{stem} {word}" for word in _id_below_hundred(unit)]


def _id(number: int) -> Iterable[str]:
    hundreds, rest = divmod(number, 100)
    if not hundreds:
        return _id_below_hundred(number)
    heads = ["seratus", "satu ratus"] if hundreds == 1 else [f"{_ID_UNITS[hundreds]} ratus"]
    if hundreds == 1 and rest == 0:
        return heads
    tails = _id_below_hundred(rest) if rest else [""]
    return [" ".join(part for part in (head, tail) if part) for head in heads for tail in tails]


# Russian (nominative; the one and two forms of every gender) -----------------------------
_RU_UNITS: Final = {
    1: ("один", "одна", "одно"),
    2: ("два", "две"),
    3: ("три",),
    4: ("четыре",),
    5: ("пять",),
    6: ("шесть",),
    7: ("семь",),
    8: ("восемь",),
    9: ("девять",),
}
_RU_TEENS: Final = (
    "десять",
    "одиннадцать",
    "двенадцать",
    "тринадцать",
    "четырнадцать",
    "пятнадцать",
    "шестнадцать",
    "семнадцать",
    "восемнадцать",
    "девятнадцать",
)
_RU_TENS: Final = (
    "двадцать",
    "тридцать",
    "сорок",
    "пятьдесят",
    "шестьдесят",
    "семьдесят",
    "восемьдесят",
    "девяносто",
)
_RU_HUNDREDS: Final = (
    "сто",
    "двести",
    "триста",
    "четыреста",
    "пятьсот",
    "шестьсот",
    "семьсот",
    "восемьсот",
    "девятьсот",
)


# Genitive, dative and instrumental forms of the small numbers ("двух кошек"): not read.
_RU_OBLIQUE: Final = [
    "двух",
    "двум",
    "двумя",
    "трех",
    "трем",
    "тремя",
    "четырех",
    "четырем",
    "четырьмя",
    "пяти",
    "шести",
    "семи",
    "восьми",
    "девяти",
    "десяти",
    "двадцати",
    "тридцати",
    "сорока",
    "пятидесяти",
    "шестидесяти",
    "семидесяти",
    "восьмидесяти",
    "девяноста",
    "ста",
    "двухсот",
    "трехсот",
    "четырехсот",
    "пятисот",
    "шестисот",
    "семисот",
    "восьмисот",
    "девятисот",
    "одного",
    "одной",
    "одному",
    "одним",
]


def _ru_below_hundred(number: int) -> list[str]:
    if number < 10:
        return list(_RU_UNITS[number])
    if number < 20:
        return [_RU_TEENS[number - 10]]
    tens, unit = divmod(number, 10)
    stem = _RU_TENS[tens - 2]
    return [stem] if unit == 0 else [f"{stem} {word}" for word in _RU_UNITS[unit]]


def _ru(number: int) -> Iterable[str]:
    hundreds, rest = divmod(number, 100)
    head = _RU_HUNDREDS[hundreds - 1] if hundreds else ""
    tails = _ru_below_hundred(rest) if rest else [""]
    return [" ".join(part for part in (head, tail) if part) for tail in tails]


# German (compound words; "ein" alone is the article) -----------------------------------------
_DE_UNITS: Final = {
    1: "ein",
    2: "zwei",
    3: "drei",
    4: "vier",
    5: "fünf",
    6: "sechs",
    7: "sieben",
    8: "acht",
    9: "neun",
}
_DE_TEENS: Final = {
    10: "zehn",
    11: "elf",
    12: "zwölf",
    13: "dreizehn",
    14: "vierzehn",
    15: "fünfzehn",
    16: "sechzehn",
    17: "siebzehn",
    18: "achtzehn",
    19: "neunzehn",
}
_DE_TENS: Final = {
    2: "zwanzig",
    3: "dreißig",
    4: "vierzig",
    5: "fünfzig",
    6: "sechzig",
    7: "siebzig",
    8: "achtzig",
    9: "neunzig",
}
# Numeral here, common word of another supported language: never read, incomplete.
_DE_AMBIGUOUS: Final = frozenset({"elf"})


def _de_below_hundred(number: int, *, standalone: bool) -> str:
    if number < 10:
        return "eins" if number == 1 and standalone else _DE_UNITS[number]
    if number < 20:
        return _DE_TEENS[number]
    tens, unit = divmod(number, 10)
    if unit == 0:
        return _DE_TENS[tens]
    return f"{_DE_UNITS[unit]}und{_DE_TENS[tens]}"


def _de(number: int) -> Iterable[str]:
    hundreds, rest = divmod(number, 100)
    if not hundreds:
        # "ein" alone is the article, so a bare 1 is "eins" only.
        return _transliterations(_de_below_hundred(number, standalone=True))
    heads = ["hundert", "einhundert"] if hundreds == 1 else [f"{_DE_UNITS[hundreds]}hundert"]
    if rest == 0:
        return [form for head in heads for form in _transliterations(head)]
    tails = [_de_below_hundred(rest, standalone=True)]
    if rest == 1:
        tails.append("ein")
    return [form for head in heads for tail in tails for form in _transliterations(head + tail)]


# Spanish -------------------------------------------------------------------------------------
_ES_UNITS: Final = {
    1: "uno",
    2: "dos",
    3: "tres",
    4: "cuatro",
    5: "cinco",
    6: "seis",
    7: "siete",
    8: "ocho",
    9: "nueve",
}
_ES_TO_FIFTEEN: Final = {
    10: "diez",
    11: "once",
    12: "doce",
    13: "trece",
    14: "catorce",
    15: "quince",
}
_ES_DIECI: Final = {16: "dieciséis", 17: "diecisiete", 18: "dieciocho", 19: "diecinueve"}
_ES_VEINTI: Final = {
    21: "veintiuno",
    22: "veintidós",
    23: "veintitrés",
    24: "veinticuatro",
    25: "veinticinco",
    26: "veintiséis",
    27: "veintisiete",
    28: "veintiocho",
    29: "veintinueve",
}
_ES_TENS: Final = {
    3: "treinta",
    4: "cuarenta",
    5: "cincuenta",
    6: "sesenta",
    7: "setenta",
    8: "ochenta",
    9: "noventa",
}
_ES_HUNDREDS: Final = {
    2: "doscient",
    3: "trescient",
    4: "cuatrocient",
    5: "quinient",
    6: "seiscient",
    7: "setecient",
    8: "ochocient",
    9: "novecient",
}
_ES_AMBIGUOUS: Final = frozenset({"once"})


def _unaccented(spelling: str) -> tuple[str, ...]:
    plain = unicodedata.normalize("NFD", spelling)
    plain = "".join(character for character in plain if not unicodedata.combining(character))
    return _forms(spelling, plain)


def _es_below_hundred(number: int) -> list[str]:
    if number < 10:
        return [_ES_UNITS[number]]
    if number < 16:
        return [_ES_TO_FIFTEEN[number]]
    if number < 20:
        return [_ES_DIECI[number]]
    if number == 20:
        return ["veinte"]
    if number < 30:
        forms = [_ES_VEINTI[number]]
        return [*forms, "veintiún", "veintiuna"] if number == 21 else forms
    tens, unit = divmod(number, 10)
    if unit == 0:
        return [_ES_TENS[tens]]
    units = ["uno", "un", "una"] if unit == 1 else [_ES_UNITS[unit]]
    return [f"{_ES_TENS[tens]} y {word}" for word in units]


def _es(number: int) -> Iterable[str]:
    hundreds, rest = divmod(number, 100)
    if not hundreds:
        return [form for spelling in _es_below_hundred(number) for form in _unaccented(spelling)]
    if hundreds == 1:
        heads = ["cien"] if rest == 0 else ["ciento"]
    else:
        heads = [f"{_ES_HUNDREDS[hundreds]}os", f"{_ES_HUNDREDS[hundreds]}as"]
    tails = _es_below_hundred(rest) if rest else [""]
    return [
        form
        for head in heads
        for tail in tails
        for form in _unaccented(" ".join(part for part in (head, tail) if part))
    ]


# Portuguese ----------------------------------------------------------------------------------
_PT_UNITS: Final = {
    1: ("um", "uma"),
    2: ("dois", "duas"),
    3: ("três",),
    4: ("quatro",),
    5: ("cinco",),
    6: ("seis",),
    7: ("sete",),
    8: ("oito",),
    9: ("nove",),
}
_PT_TO_NINETEEN: Final = {
    10: ("dez",),
    11: ("onze",),
    12: ("doze",),
    13: ("treze",),
    14: ("catorze", "quatorze"),
    15: ("quinze",),
    16: ("dezesseis", "dezasseis"),
    17: ("dezessete", "dezassete"),
    18: ("dezoito",),
    19: ("dezenove", "dezanove"),
}
_PT_TENS: Final = {
    2: "vinte",
    3: "trinta",
    4: "quarenta",
    5: "cinquenta",
    6: "sessenta",
    7: "setenta",
    8: "oitenta",
    9: "noventa",
}
_PT_HUNDREDS: Final = {
    2: "duzent",
    3: "trezent",
    4: "quatrocent",
    5: "quinhent",
    6: "seiscent",
    7: "setecent",
    8: "oitocent",
    9: "novecent",
}


def _pt_below_hundred(number: int) -> list[str]:
    if number < 10:
        return list(_PT_UNITS[number])
    if number < 20:
        return list(_PT_TO_NINETEEN[number])
    tens, unit = divmod(number, 10)
    stem = _PT_TENS[tens]
    return [stem] if unit == 0 else [f"{stem} e {word}" for word in _PT_UNITS[unit]]


def _pt(number: int) -> Iterable[str]:
    hundreds, rest = divmod(number, 100)
    if not hundreds:
        return [form for spelling in _pt_below_hundred(number) for form in _unaccented(spelling)]
    if hundreds == 1:
        heads = ["cem"] if rest == 0 else ["cento"]
    else:
        heads = [f"{_PT_HUNDREDS[hundreds]}os", f"{_PT_HUNDREDS[hundreds]}as"]
    tails = [f"e {word}" for word in _pt_below_hundred(rest)] if rest else [""]
    return [
        form
        for head in heads
        for tail in tails
        for form in _unaccented(" ".join(part for part in (head, tail) if part))
    ]


# Italian (compound words) --------------------------------------------------------------------
_IT_UNITS: Final = {
    1: "uno",
    2: "due",
    3: "tre",
    4: "quattro",
    5: "cinque",
    6: "sei",
    7: "sette",
    8: "otto",
    9: "nove",
}
_IT_TEENS: Final = {
    10: "dieci",
    11: "undici",
    12: "dodici",
    13: "tredici",
    14: "quattordici",
    15: "quindici",
    16: "sedici",
    17: "diciassette",
    18: "diciotto",
    19: "diciannove",
}
_IT_TENS: Final = {
    2: "venti",
    3: "trenta",
    4: "quaranta",
    5: "cinquanta",
    6: "sessanta",
    7: "settanta",
    8: "ottanta",
    9: "novanta",
}


def _it_below_hundred(number: int) -> list[str]:
    if number < 10:
        return [_IT_UNITS[number]]
    if number < 20:
        return [_IT_TEENS[number]]
    tens, unit = divmod(number, 10)
    stem = _IT_TENS[tens]
    if unit == 0:
        return [stem]
    # The tens word drops its final vowel before "uno" and "otto" (ventuno, ventotto).
    joined = stem[:-1] if unit in (1, 8) else stem
    units = ["tre", "tré"] if unit == 3 else [_IT_UNITS[unit]]
    return [joined + word for word in units]


def _it(number: int) -> Iterable[str]:
    hundreds, rest = divmod(number, 100)
    if not hundreds:
        return _it_below_hundred(number)
    head = "cento" if hundreds == 1 else f"{_IT_UNITS[hundreds]}cento"
    if rest == 0:
        return [head]
    forms: list[str] = []
    tails = _it_below_hundred(rest)
    if rest == 3:
        tails.append("tré")
    for tail in tails:
        forms.append(head + tail)
        # "centottanta", "centuno", "duecentotto": the hundred may lose its final vowel
        # before "o" and "u".
        if tail.startswith(("o", "u")):
            forms.append(head[:-1] + tail)
    return forms


# French (Belgian and Swiss series included; "un" alone is the article) -------------------------
_FR_UNITS: Final = {
    1: "un",
    2: "deux",
    3: "trois",
    4: "quatre",
    5: "cinq",
    6: "six",
    7: "sept",
    8: "huit",
    9: "neuf",
}
_FR_TEENS: Final = {
    10: "dix",
    11: "onze",
    12: "douze",
    13: "treize",
    14: "quatorze",
    15: "quinze",
    16: "seize",
    17: "dix sept",
    18: "dix huit",
    19: "dix neuf",
}
_FR_TENS: Final = {
    2: "vingt",
    3: "trente",
    4: "quarante",
    5: "cinquante",
    6: "soixante",
    7: "septante",
    8: "huitante",
    9: "nonante",
}


def _fr_unit_words(unit: int) -> list[str]:
    return ["un", "une"] if unit == 1 else [_FR_UNITS[unit]]


def _fr_below_hundred(number: int) -> list[str]:
    if number < 10:
        return [_FR_UNITS[number]]
    if number < 20:
        return [_FR_TEENS[number]]
    tens, unit = divmod(number, 10)
    if unit == 0:
        return {
            2: ["vingt"],
            3: ["trente"],
            4: ["quarante"],
            5: ["cinquante"],
            6: ["soixante"],
            7: ["soixante dix", "septante"],
            8: ["quatre vingts", "quatre vingt", "huitante"],
            9: ["quatre vingt dix", "nonante"],
        }[tens]
    if tens <= 6:
        stem = _FR_TENS[tens]
        return (
            [f"{stem} et {word}" for word in _fr_unit_words(unit)]
            if unit == 1
            else [f"{stem} {_FR_UNITS[unit]}"]
        )
    forms: list[str] = []
    if tens == 7:
        forms += [f"septante {word}" for word in _fr_unit_words(unit)]
        forms += [f"septante et {word}" for word in _fr_unit_words(unit)] if unit == 1 else []
        forms += _fr_sixty_teen(10 + unit)
    elif tens == 8:
        forms += [f"quatre vingt {word}" for word in _fr_unit_words(unit)]
        forms += [f"quatre vingts {word}" for word in _fr_unit_words(unit)]
        forms += [f"huitante {word}" for word in _fr_unit_words(unit)]
        forms += [f"huitante et {word}" for word in _fr_unit_words(unit)] if unit == 1 else []
    else:
        forms += [f"nonante {word}" for word in _fr_unit_words(unit)]
        forms += [f"nonante et {word}" for word in _fr_unit_words(unit)] if unit == 1 else []
        forms += [f"quatre vingt {word}" for word in _fr_teen_words(10 + unit)]
    return forms


def _fr_teen_words(number: int) -> list[str]:
    return [_FR_TEENS[number]]


def _fr_sixty_teen(number: int) -> list[str]:
    # 71 is "soixante et onze"; 72..79 are "soixante-douze" ... "soixante-dix-neuf".
    if number == 11:
        return ["soixante et onze"]
    return [f"soixante {word}" for word in _fr_teen_words(number)]


def _fr(number: int) -> Iterable[str]:
    hundreds, rest = divmod(number, 100)
    if not hundreds:
        return _fr_below_hundred(number)
    if hundreds == 1:
        heads = ["cent"]
    elif rest == 0:
        heads = [f"{_FR_UNITS[hundreds]} cents", f"{_FR_UNITS[hundreds]} cent"]
    else:
        heads = [f"{_FR_UNITS[hundreds]} cent"]
    if rest == 0:
        return heads
    return [f"{head} {tail}" for head in heads for tail in _fr_below_hundred(rest)]


# Thai (no word boundary) ---------------------------------------------------------------------
_TH_UNITS: Final = {
    1: "หนึ่ง",
    2: "สอง",
    3: "สาม",
    4: "สี่",
    5: "ห้า",
    6: "หก",
    7: "เจ็ด",
    8: "แปด",
    9: "เก้า",
}
# Protocol-bound classifier allowlist: the numeral is read only when the text ends, turns
# non-Thai or continues with one of these.
THAI_CLASSIFIERS: Final = (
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
    "เม็ด",
    "แผ่น",
    "คัน",
    "ชุด",
    "ผืน",
    "ขวด",
    "แก้ว",
    "จาน",
    "ถ้วย",
    "ห่อ",
    "ฟอง",
    "ลำ",
    "ใบ",
    "ด้าม",
    "กอง",
    "ฝูง",
    "ชนิด",
    "แบบ",
    "ครั้ง",
)


# Protocol-bound Thai scale and multiplier words ("thousand", "ten thousand", "hundred
# thousand", "million", "dozen"): a numeral next to one is not an instance count, so it is
# never read. "ร้อย" and "สิบ" are table parts and need no entry.
THAI_SCALES: Final = ("พัน", "หมื่น", "แสน", "ล้าน", "โหล")


def _th(number: int) -> Iterable[str]:
    hundreds, rest = divmod(number, 100)
    tens, unit = divmod(rest, 10)
    heads = (
        ["ร้อย", f"{_TH_UNITS[1]}ร้อย"]
        if hundreds == 1
        else ([f"{_TH_UNITS[hundreds]}ร้อย"] if hundreds else [""])
    )
    ten_part = {0: "", 1: "สิบ", 2: "ยี่สิบ"}.get(tens, f"{_TH_UNITS.get(tens, '')}สิบ")
    if unit == 0:
        unit_part = ""
    elif unit == 1 and (hundreds or tens):
        unit_part = "เอ็ด"
    else:
        unit_part = _TH_UNITS[unit]
    return [f"{head}{ten_part}{unit_part}" for head in heads]


# Registry ------------------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class _Lexicon:
    table: Mapping[tuple[str, ...], int]
    max_words: int
    # Numeral words that never stand alone as a value ("mươi", "et"): seen unmatched, the
    # reading is incomplete.
    parts: frozenset[str]
    ambiguous: frozenset[str] = frozenset()
    multipliers: frozenset[str] = frozenset()
    # Words dropped from ``parts`` because they are also articles or connectors.
    silent: frozenset[str] = frozenset()
    # Numeral forms the reader does not read (other cases): seen, the reading is incomplete.
    unread: frozenset[str] = frozenset()
    # Scale words written as the end of one compound token ("zweitausend", "duemila"): a token
    # made of a numeral and one of these is a number above 999 or a multiple.
    compound_scales: frozenset[str] = frozenset()


def _lexicon(
    spellings: Callable[[int], Iterable[str]],
    *,
    ambiguous: Iterable[str] = (),
    multipliers: Iterable[str] = (),
    silent: Iterable[str] = (),
    unread: Iterable[str] = (),
    drop: Iterable[tuple[str, ...]] = (),
    compound_scales: Iterable[str] = (),
) -> _Lexicon:
    table = _build(spellings)
    for key in drop:
        table.pop(key, None)
    ambiguous_words = frozenset(_fold(word) for word in ambiguous)
    for key in [key for key in table if len(key) == 1 and key[0] in ambiguous_words]:
        del table[key]
    silent_words = frozenset(_fold(word) for word in silent)
    parts = frozenset(word for key in table for word in key) - silent_words
    return _Lexicon(
        MappingProxyType(table),
        max(map(len, table)),
        parts,
        ambiguous_words,
        frozenset(_fold(word) for word in multipliers),
        silent_words,
        frozenset(_fold(word) for word in unread),
        frozenset(_fold(word) for word in compound_scales),
    )


# Protocol-bound scale and multiplier words per language ("thousand", "million", "dozen",
# "pair", "tens of", "hundreds of"): a numeral next to one is not the instance total, so the
# reading is incomplete (as English "two dozen" is) and the numeral is never a plain number.
# Diacritic-free spellings are listed where the plain form is not another common word.
_VI_SCALES: Final = ["nghìn", "nghin", "ngàn", "triệu", "trieu", "tỷ", "tỉ", "chục", "chuc", "tá"]
_ID_SCALES: Final = [
    "ribu",
    "ribuan",
    "juta",
    "miliar",
    "lusin",
    "kodi",
    "pasang",
    "puluhan",
    "ratusan",
    "belasan",
]
_RU_SCALES: Final = [
    "тысяча",
    "тысячи",
    "тысяч",
    "тысячу",
    "тысячей",
    "миллион",
    "миллиона",
    "миллионов",
    "миллионы",
    "миллиард",
    "миллиарда",
    "миллиардов",
    "дюжина",
    "дюжины",
    "дюжин",
    "дюжину",
    "пара",
    "пары",
    "пар",
    "пару",
    "парочка",
    "сотня",
    "сотни",
    "сотен",
    "сотню",
    "десяток",
    "десятки",
    "десятков",
]
_DE_SCALES: Final = [
    "tausend",
    "tausende",
    "tausenden",
    "million",
    "millionen",
    "milliarde",
    "milliarden",
    "hunderte",
    "hunderten",
    "dutzend",
    "dutzende",
    "dutzenden",
    "paar",
    "paare",
    "paaren",
]
_ES_SCALES: Final = [
    "mil",
    "miles",
    "millon",
    "millones",
    "millón",
    "millardo",
    "docena",
    "docenas",
    "decena",
    "decenas",
    "centenar",
    "centenares",
    "cientos",
    "par",
    "pares",
]
_PT_SCALES: Final = [
    "mil",
    "milhar",
    "milhares",
    "milhao",
    "milhão",
    "milhoes",
    "milhões",
    "duzia",
    "duzias",
    "dúzia",
    "dúzias",
    "dezena",
    "dezenas",
    "centena",
    "centenas",
    "par",
    "pares",
]
_IT_SCALES: Final = [
    "mille",
    "mila",
    "milione",
    "milioni",
    "miliardo",
    "miliardi",
    "dozzina",
    "dozzine",
    "paio",
    "paia",
    "decina",
    "decine",
    "centinaio",
    "centinaia",
]
_FR_SCALES: Final = [
    "mille",
    "milles",
    "million",
    "millions",
    "milliard",
    "milliards",
    "millier",
    "milliers",
    "douzaine",
    "douzaines",
    "dizaine",
    "dizaines",
    "centaine",
    "centaines",
    "vingtaine",
    "trentaine",
    "quarantaine",
    "cinquantaine",
    "soixantaine",
    "paire",
    "paires",
]

# English numeral words that a spaced table also spells with the same value ("six" is French
# six): the English reader owns them, so the shared word is one reading and not two.
ENGLISH_OWNED: Final = frozenset({"six"})

# A bare "one" in the Romance and German series is an article: it is dropped as a standalone
# numeral and kept inside longer ones.
_LEXICONS: Final[Mapping[str, _Lexicon]] = MappingProxyType(
    {
        "vi": _lexicon(_vi, multipliers=_VI_SCALES),
        "id": _lexicon(_id, multipliers=_ID_SCALES),
        "ru": _lexicon(_ru, unread=_RU_OBLIQUE, multipliers=_RU_SCALES),
        "de": _lexicon(
            _de,
            ambiguous=_DE_AMBIGUOUS,
            multipliers=_DE_SCALES,
            silent=("ein", "eine", "einen", "einem", "einer", "eines", "und"),
            compound_scales=("tausend",),
        ),
        "es": _lexicon(
            _es,
            ambiguous=_ES_AMBIGUOUS,
            multipliers=_ES_SCALES,
            silent=("y", "un", "una"),
            drop=(("un",), ("una",)),
        ),
        "pt": _lexicon(
            _pt,
            multipliers=_PT_SCALES,
            silent=("e", "um", "uma"),
            drop=(("um",), ("uma",)),
        ),
        "it": _lexicon(
            _it,
            multipliers=_IT_SCALES,
            silent=("un", "una"),
            compound_scales=("mila",),
        ),
        "fr": _lexicon(
            _fr,
            multipliers=_FR_SCALES,
            silent=("et", "un", "une"),
            drop=(("un",), ("une",)),
        ),
    }
)
_THAI_TABLE: Final[Mapping[str, int]] = MappingProxyType(
    {_fold(spelling): number for number in range(1, _MAX_NUMBER + 1) for spelling in _th(number)}
)
_THAI_LONGEST: Final = max(map(len, _THAI_TABLE))
_THAI_LETTER: Final = re.compile(r"[ก-ฺเ-๎]")


class _Scan(NamedTuple):
    """One spaced reader's pass over the shared token list."""

    # (first token, end token, value) of every numeral read.
    items: tuple[tuple[int, int, int], ...]
    # A multiplier, ambiguous or other-case word was seen: the reading is incomplete.
    hard: bool
    # Tokens that are numeral parts the reader could not place; another reader reading the
    # token as a numeral excuses them ("cento" is a Portuguese part and an Italian 100).
    soft: tuple[int, ...]


def _compound_scale(lexicon: _Lexicon, token: str) -> bool:
    """Whether ``token`` is one word of a numeral and a scale ("zweitausend", "duemila")."""

    for scale in lexicon.compound_scales:
        stem = token.removesuffix(scale)
        if stem != token and (
            stem in lexicon.parts or stem in lexicon.silent or (stem,) in lexicon.table
        ):
            return True
    return False


def _scan(lexicon: _Lexicon, tokens: Sequence[str]) -> _Scan:
    items: list[tuple[int, int, int]] = []
    soft: list[int] = []
    hard = False
    position = 0
    while position < len(tokens):
        token = tokens[position]
        if (
            token in lexicon.ambiguous
            or token in lexicon.multipliers
            or token in lexicon.unread
            or _compound_scale(lexicon, token)
        ):
            hard = True
            position += 1
            continue
        for size in range(min(lexicon.max_words, len(tokens) - position), 0, -1):
            value = lexicon.table.get(tuple(tokens[position : position + size]))
            if value is not None:
                items.append((position, position + size, value))
                position += size
                break
        else:
            if token in lexicon.parts:
                soft.append(position)
            position += 1
    return _Scan(tuple(items), hard, tuple(soft))


class _Token(NamedTuple):
    word: str
    # The letter run of the NFKC-normalised text the word comes from.
    start: int
    end: int


def _tokens(text: str) -> list[_Token]:
    return [
        _Token(word, run.start(), run.end())
        for run in _LETTER_RUN.finditer(unicodedata.normalize("NFKC", text))
        for word in _LETTER_RUN.findall(_fold(run.group()))
    ]


def _read_spaced(lexicon: _Lexicon, text: str) -> WordReading:
    scan = _scan(lexicon, [token.word for token in _tokens(text)])
    return WordReading(tuple(value for _, _, value in scan.items), not scan.hard and not scan.soft)


def _read_spaced_together(text: str, codes: Iterable[str] | None = None) -> WordReading:
    """Every spaced-script reader over one token list, a word read only once.

    Languages share words ("uno", "onze", "quinze", "seis"). A numeral a reader reads inside
    a longer numeral of another reader ("uno" in "treinta y uno", "onze" in
    "soixante-et-onze") belongs to that longer numeral and is dropped; equal spans stay (the
    values then agree or contradict). A part word one reader cannot place is excused when
    another reader reads that token. ``codes`` limit the readers (default: every one).
    """

    words = [token.word for token in _tokens(text)]
    wanted = frozenset(_LEXICONS if codes is None else codes)
    scans = [_scan(lexicon, words) for code, lexicon in _LEXICONS.items() if code in wanted]
    spans = [(start, end) for scan in scans for start, end, _ in scan.items]

    def inside(start: int, end: int) -> bool:
        return any(
            (other_start, other_end) != (start, end) and other_start <= start and end <= other_end
            for other_start, other_end in spans
        )

    def owned(start: int, end: int) -> bool:
        return end - start == 1 and words[start] in ENGLISH_OWNED

    values = tuple(
        value
        for scan in scans
        for start, end, value in scan.items
        if not inside(start, end) and not owned(start, end)
    )
    covered = {index for start, end in spans for index in range(start, end)}
    complete = all(not scan.hard and all(index in covered for index in scan.soft) for scan in scans)
    return WordReading(values, complete)


def _thai_boundary(tail: str) -> bool:
    return not tail or _THAI_LETTER.match(tail) is None or tail.startswith(THAI_CLASSIFIERS)


def _read_thai(text: str) -> WordReading:
    folded = _fold(text)
    values: list[int] = []
    complete = True
    position = 0
    while position < len(folded):
        scale = next((word for word in THAI_SCALES if folded.startswith(word, position)), None)
        if scale is not None and _thai_boundary(folded[position + len(scale) :]):
            # "thousand", "dozen": the number is not an instance total.
            complete = False
            position += len(scale)
            continue
        for size in range(min(_THAI_LONGEST, len(folded) - position), 0, -1):
            value = _THAI_TABLE.get(folded[position : position + size])
            if value is None:
                continue
            tail = folded[position + size :]
            if folded[:position].endswith(THAI_SCALES):
                # "one thousand five hundred": the hundreds belong to the larger number.
                complete = False
                position += size
            elif _thai_boundary(tail):
                values.append(value)
                position += size
            else:
                # "chair", "may", "husband": a numeral prefix of another word is not read.
                complete = False
                position += 1
            break
        else:
            position += 1
    return WordReading(tuple(values), complete)


# Korean (native numerals; the Sino-Korean series is too ambiguous without a counter) -----------
_KO_UNITS: Final = {
    1: "하나",
    2: "둘",
    3: "셋",
    4: "넷",
    5: "다섯",
    6: "여섯",
    7: "일곱",
    8: "여덟",
    9: "아홉",
}
_KO_DETERMINERS: Final = {1: "한", 2: "두", 3: "세", 4: "네"}
_KO_TENS: Final = {
    1: "열",
    2: "스물",
    3: "서른",
    4: "마흔",
    5: "쉰",
    6: "예순",
    7: "일흔",
    8: "여든",
    9: "아흔",
}
KO_COUNTERS: Final = (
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
)
_KO_PARTICLES: Final = ("", "이", "가", "을", "를", "은", "는", "의", "만", "도", "씩", "과", "와")
# Protocol-bound: a numeral before a multiplier ("dasu" dozen, "ssang" pair, "kyeolle" pairs of
# shoes) is not an instance total, and "jjae" turns a numeral into an ordinal ("dubeonjjae").
_KO_MULTIPLIERS: Final = ("다스", "쌍", "켤레")
_KO_ORDINAL: Final = "째"


def _ko_tables() -> tuple[dict[str, int], dict[str, int]]:
    standalone: dict[str, int] = {}
    determiner: dict[str, int] = {}
    for number in range(1, 100):
        tens, unit = divmod(number, 10)
        stem = _KO_TENS.get(tens, "")
        if unit == 0:
            # "yeol" (10) is also "fever" and "to open": it is a numeral only before a counter.
            if tens == 1:
                determiner[stem] = number
            else:
                standalone[stem] = number
            if tens == 2:
                determiner["스무"] = number
            continue
        standalone[stem + _KO_UNITS[unit]] = number
        if unit <= 4:
            determiner[stem + _KO_DETERMINERS[unit]] = number
        else:
            determiner[stem + _KO_UNITS[unit]] = number
    return standalone, determiner


_KO_STANDALONE, _KO_DETERMINER = _ko_tables()
_HANGUL_RUN: Final = re.compile(r"[가-힣]+")


# (form, value, needs a counter) longest form first: the standalone numerals ("hana", "dul")
# read alone; the determiners ("han", "du", "se", "ne", "seumu", "yeol") only before a counter.
_KO_FORMS: Final = tuple(
    sorted(
        [(form, number, False) for form, number in _KO_STANDALONE.items()]
        + [(form, number, True) for form, number in _KO_DETERMINER.items()],
        key=lambda item: -len(item[0]),
    )
)


def _ko_blocked(tail: str) -> bool:
    """Whether what follows a numeral makes it an ordinal or a multiple, never a count."""

    counter = next((item for item in KO_COUNTERS if tail.startswith(item)), "")
    return tail.startswith(_KO_MULTIPLIERS) or tail[len(counter) :].startswith(_KO_ORDINAL)


def korean_numeral(word: str, following: str = "") -> tuple[int, str, bool] | None:
    """``(value, text after the numeral, blocked)`` of the numeral opening ``word``, else None.

    ``following`` is the text right after ``word`` (the next word of the sentence, or the rest
    of a squeezed claim). ``blocked`` is True for an ordinal or a multiple ("du beonjjae"):
    the numeral is then not an instance count. A determiner needs a counter after it.
    """

    for form, number, needs_counter in _KO_FORMS:
        if not word.startswith(form):
            continue
        rest = word[len(form) :]
        tail = rest or following
        if needs_counter:
            if not (tail.startswith(KO_COUNTERS) or tail.startswith(_KO_MULTIPLIERS)):
                continue
        elif rest not in _KO_PARTICLES and not rest.startswith(_KO_ORDINAL):
            continue
        return number, tail, _ko_blocked(tail)
    return None


def _read_korean(text: str) -> WordReading:
    folded = unicodedata.normalize("NFKC", text)
    runs = list(_HANGUL_RUN.finditer(folded))
    values: list[int] = []
    complete = True
    for index, run in enumerate(runs):
        following = ""
        if index + 1 < len(runs) and not folded[run.end() : runs[index + 1].start()].strip():
            following = runs[index + 1].group()
        found = korean_numeral(run.group(), following)
        if found is None:
            continue
        if found[2]:
            complete = False
        else:
            values.append(found[0])
    return WordReading(tuple(values), complete)


# Japanese (native series; kanji numerals are the Han reader) -----------------------------------
_JA_NATIVE: Final[Mapping[str, int]] = MappingProxyType(
    {
        "ひとつ": 1,
        "ふたつ": 2,
        "みっつ": 3,
        "よっつ": 4,
        "いつつ": 5,
        "むっつ": 6,
        "ななつ": 7,
        "やっつ": 8,
        "ここのつ": 9,
        "ひとり": 1,
        "ふたり": 2,
    }
)


_JA_FORMS: Final = tuple(sorted(_JA_NATIVE, key=len, reverse=True))
# "hitotsu mo" ("not even one", "as many as one") is not a count of the instances.
_JA_EMPHASIS: Final = "も"


def _read_japanese(text: str) -> WordReading:
    folded = unicodedata.normalize("NFKC", text)
    values: list[int] = []
    complete = True
    position = 0
    while position < len(folded):
        for spelling in _JA_FORMS:
            if folded.startswith(spelling, position):
                position += len(spelling)
                if folded.startswith(_JA_EMPHASIS, position):
                    complete = False
                else:
                    values.append(_JA_NATIVE[spelling])
                break
        else:
            position += 1
    return WordReading(tuple(values), complete)


# Numeral characters (digits, Han numerals) directly before a multiplier word of a character
# script: "two dozen" is "二打", "二ダース", "2 다스", "2 โหล".
_CHAR_NUMERAL: Final = "[0-9〇零一二三四五六七八九十百千万萬两兩]"  # noqa: RUF001 (Han numeral zero)
_CHAR_MULTIPLIER: Final = re.compile(
    rf"{_CHAR_NUMERAL}\s*(?:打|双|雙|对|對|副|ダース|組|対|足|다스|쌍|켤레|โหล)"
)


def _spaced_reader(code: str) -> Callable[[str], WordReading]:
    lexicon = _LEXICONS[code]
    return lambda text: _read_spaced(lexicon, text)


# Language code -> description of what the reader covers. The English, digit and Han readers
# are listed for completeness; they live in observation_audit and add_counts.
SUPPORTED_LANGUAGES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "en": "English words 1..999 (observation_audit.english_numeral_reading)",
        "digits": "decimal digits of any script (add_counts.numeral_values)",
        "han": "Chinese, Japanese and Korean Han numerals (add_counts.numeral_values)",
        "vi": "Vietnamese words 1..999",
        "id": "Indonesian words 1..999",
        "ru": "Russian nominative words 1..999",
        "de": "German words 1..999",
        "es": "Spanish words 1..999",
        "pt": "Portuguese words 1..999",
        "it": "Italian words 1..999",
        "fr": "French words 1..999 (incl. septante, huitante, nonante)",
        "th": "Thai words 1..999 before a classifier or a boundary",
        "ko": "native Korean words 1..99",
        "ja": "native Japanese hitotsu series 1..9 and hitori, futari",
    }
)
WORD_READERS: Final[Mapping[str, Callable[[str], WordReading]]] = MappingProxyType(
    {
        **{code: _spaced_reader(code) for code in _LEXICONS},
        "vi": _spaced_reader("vi"),
        "th": _read_thai,
        "ko": _read_korean,
        "ja": _read_japanese,
    }
)


def enabled_numeral_languages() -> tuple[str, ...]:
    """The word-numeral readers that run (``configs/languages/numerals.json``)."""

    return active_numeral_languages(frozenset(WORD_READERS)).enabled_languages


def phrase_value(code: str, words: Sequence[str]) -> int | None:
    """The value of ``words`` when they are exactly one numeral of a spaced language, else None.

    ``words`` are already folded (``fold_text``). A bare article, an ambiguous word and a
    multiplier are not in the table, so they read as ``None``.
    """

    lexicon = _LEXICONS.get(code)
    if lexicon is None:
        return None
    return lexicon.table.get(tuple(_LETTER_RUN.findall(" ".join(words))))


def numeral_prefix(code: str, text: str) -> tuple[int, int] | None:
    """``(end, value)`` of the longest word numeral that opens ``text``, else None.

    Korean, Japanese and Thai write numeral and counter without a space, so the claim reader
    needs the numeral's end. Korean reads a determiner form ("han", "du", "yeol") only before a
    counter and no ordinal or multiple (``korean_numeral``, as the word reader). Japanese
    reads the native series, Thai any table spelling. Every language types a claim,
    enabled or not: an untyped claim would demand nothing, a typed one is verified.
    """

    if code == "ko":
        for form, number, _ in _KO_FORMS:
            if text.startswith(form):
                found = korean_numeral(text[: len(form)], text[len(form) :])
                if found is not None and not found[2] and found[0] == number:
                    return len(form), number
        return None
    if code == "th":
        forms = _THAI_TABLE
    elif code == "ja":
        forms = _JA_NATIVE
    else:
        return None
    for size in range(min(max(map(len, forms)), len(text)), 0, -1):
        value = forms.get(text[:size])
        if value is not None:
            return size, value
    return None


def fold_text(text: str) -> str:
    """The folding every reader applies: NFKC, casefold, the Russian yo folded to ye."""

    return _fold(text)


def mask_foreign_numeral_runs(text: str) -> str:
    """``text`` with every multi-word numeral run of the spaced-script readers blanked.

    For the English reader: "six" in "trois cent six" or "soixante-six" is a part of a
    French numeral, not an English one. A single word is left (the readers then agree on
    it). Only text that is already NFKC-stable is masked, so the offsets stay valid; any
    other text is returned unchanged, and the English reader then reads what it always
    read (a stricter, never a looser, outcome).
    """

    if unicodedata.normalize("NFKC", text) != text:
        return text
    tokens = _tokens(text)
    words = [token.word for token in tokens]
    blank = [
        (tokens[start].start, tokens[end - 1].end)
        for lexicon in _LEXICONS.values()
        for start, end, _ in _scan(lexicon, words).items
        if end - start > 1
    ]
    if not blank:
        return text
    characters = list(text)
    for start, end in blank:
        characters[start:end] = " " * (end - start)
    return "".join(characters)


def read_word_numerals(text: str) -> WordReading:
    """Every word numeral of the readers above, each reader independent (I2).

    The values are those of every reader; the reading is complete only when every reader's
    is. The spaced-script readers share one token pass (``_read_spaced_together``); the
    Thai, Korean and Japanese readers work on their own script. A reader that reads nothing
    contributes nothing. A language outside ``enabled_languages`` is read all the same, but
    a value only it (or a longer numeral it owns) reads makes the reading incomplete: the
    count is then unverified, never partial.
    """

    enabled = frozenset(enabled_numeral_languages())
    spaced = _read_spaced_together(text)
    values = list(spaced.values)
    complete = (
        spaced.complete and _CHAR_MULTIPLIER.search(unicodedata.normalize("NFKC", text)) is None
    )
    if not frozenset(_LEXICONS) <= enabled:
        restricted = _read_spaced_together(text, enabled & frozenset(_LEXICONS))
        complete = (
            complete and restricted.complete and sorted(restricted.values) == sorted(spaced.values)
        )
    for code, reader in WORD_READERS.items():
        if code in _LEXICONS:
            continue
        reading = reader(text)
        values.extend(reading.values)
        complete = complete and reading.complete and (code in enabled or not reading.values)
    return WordReading(tuple(values), complete)


__all__ = [
    "ENGLISH_OWNED",
    "KO_COUNTERS",
    "SUPPORTED_LANGUAGES",
    "THAI_CLASSIFIERS",
    "THAI_SCALES",
    "WORD_READERS",
    "WordReading",
    "enabled_numeral_languages",
    "fold_text",
    "korean_numeral",
    "mask_foreign_numeral_runs",
    "numeral_prefix",
    "phrase_value",
    "read_word_numerals",
]
