"""Test-only, independently written cardinal spellings per language (R3-COUNT-READING).

The oracle is written from the standard cardinal rules and shares no table with
``image_correction.count_numerals``. Each speller returns the accepted spellings of one number
in 1..999 (Thai 1..999 before a boundary; Korean 1..99; Japanese 1..9).
"""

from __future__ import annotations

from collections.abc import Callable


def _join(*parts: str) -> str:
    return " ".join(part for part in parts if part)


def spanish(n: int) -> list[str]:
    units = ["uno", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve"]
    teens = [
        "diez",
        "once",
        "doce",
        "trece",
        "catorce",
        "quince",
        "dieciséis",
        "diecisiete",
        "dieciocho",
        "diecinueve",
    ]
    twenties = [
        "veinte",
        "veintiuno",
        "veintidós",
        "veintitrés",
        "veinticuatro",
        "veinticinco",
        "veintiséis",
        "veintisiete",
        "veintiocho",
        "veintinueve",
    ]
    tens = ["treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa"]
    hundreds = [
        "ciento",
        "doscientos",
        "trescientos",
        "cuatrocientos",
        "quinientos",
        "seiscientos",
        "setecientos",
        "ochocientos",
        "novecientos",
    ]
    hundred, rest = divmod(n, 100)
    if rest == 0:
        low = ""
    elif rest < 10:
        low = units[rest - 1]
    elif rest < 20:
        low = teens[rest - 10]
    elif rest < 30:
        low = twenties[rest - 20]
    else:
        ten, unit = divmod(rest, 10)
        low = tens[ten - 3] + (" y " + units[unit - 1] if unit else "")
    head = "" if hundred == 0 else ("cien" if hundred == 1 and rest == 0 else hundreds[hundred - 1])
    return [_join(head, low)]


def portuguese(n: int) -> list[str]:
    units = ["um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove"]
    teens = [
        "dez",
        "onze",
        "doze",
        "treze",
        "catorze",
        "quinze",
        "dezasseis",
        "dezassete",
        "dezoito",
        "dezanove",
    ]
    tens = ["vinte", "trinta", "quarenta", "cinquenta", "sessenta", "setenta", "oitenta", "noventa"]
    hundreds = [
        "cento",
        "duzentos",
        "trezentos",
        "quatrocentos",
        "quinhentos",
        "seiscentos",
        "setecentos",
        "oitocentos",
        "novecentos",
    ]
    hundred, rest = divmod(n, 100)
    if rest == 0:
        low = ""
    elif rest < 10:
        low = units[rest - 1]
    elif rest < 20:
        low = teens[rest - 10]
    else:
        ten, unit = divmod(rest, 10)
        low = tens[ten - 2] + (" e " + units[unit - 1] if unit else "")
    head = "" if hundred == 0 else ("cem" if hundred == 1 and rest == 0 else hundreds[hundred - 1])
    return [head + (" e " + low if head and low else low)]


def italian(n: int) -> list[str]:
    units = ["uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove"]
    teens = [
        "dieci",
        "undici",
        "dodici",
        "tredici",
        "quattordici",
        "quindici",
        "sedici",
        "diciassette",
        "diciotto",
        "diciannove",
    ]
    tens = [
        "venti",
        "trenta",
        "quaranta",
        "cinquanta",
        "sessanta",
        "settanta",
        "ottanta",
        "novanta",
    ]
    hundred, rest = divmod(n, 100)
    if rest == 0:
        low = ""
    elif rest < 10:
        low = units[rest - 1]
    elif rest < 20:
        low = teens[rest - 10]
    else:
        ten, unit = divmod(rest, 10)
        stem = tens[ten - 2]
        if unit in (1, 8):
            stem = stem[:-1]
        low = stem + (units[unit - 1] if unit else "")
    head = "" if hundred == 0 else ("cento" if hundred == 1 else units[hundred - 1] + "cento")
    return [head + low]


def german(n: int) -> list[str]:
    units = ["ein", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun"]
    teens = [
        "zehn",
        "elf",
        "zwölf",
        "dreizehn",
        "vierzehn",
        "fünfzehn",
        "sechzehn",
        "siebzehn",
        "achtzehn",
        "neunzehn",
    ]
    tens = ["zwanzig", "dreißig", "vierzig", "fünfzig", "sechzig", "siebzig", "achtzig", "neunzig"]
    hundred, rest = divmod(n, 100)
    if rest == 0:
        low = ""
    elif rest < 10:
        low = "eins" if rest == 1 and hundred == 0 else units[rest - 1]
    elif rest < 20:
        low = teens[rest - 10]
    else:
        ten, unit = divmod(rest, 10)
        low = (units[unit - 1] + "und" if unit else "") + tens[ten - 2]
    head = "" if hundred == 0 else units[hundred - 1] + "hundert"
    words = head + low
    return [words, words.replace("ß", "ss")] if "ß" in words else [words]


def french(n: int) -> list[str]:
    units = ["un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf"]
    teens = [
        "dix",
        "onze",
        "douze",
        "treize",
        "quatorze",
        "quinze",
        "seize",
        "dix-sept",
        "dix-huit",
        "dix-neuf",
    ]
    tens = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}

    def below_hundred(value: int, *, swiss: bool) -> str:
        if value == 0:
            return ""
        if value < 10:
            return units[value - 1]
        if value < 20:
            return teens[value - 10]
        ten, unit = divmod(value, 10)
        if swiss and ten >= 7:
            stem = {7: "septante", 8: "huitante", 9: "nonante"}[ten]
            if unit == 0:
                return stem
            return stem + (" et un" if unit == 1 else "-" + units[unit - 1])
        if ten in tens:
            if unit == 0:
                return tens[ten]
            return tens[ten] + ("-et-un" if unit == 1 else "-" + units[unit - 1])
        if ten == 7:
            return "soixante" + ("-et-onze" if unit == 1 else "-" + teens[unit])
        # 80..99
        base = "quatre-vingt" + ("s" if value == 80 else "")
        if ten == 8:
            return base if unit == 0 else base + "-" + units[unit - 1]
        return "quatre-vingt-" + teens[unit]

    results: list[str] = []
    for swiss in (False, True):
        hundred, rest = divmod(n, 100)
        low = below_hundred(rest, swiss=swiss)
        if hundred == 0:
            head = ""
        elif hundred == 1:
            head = "cent"
        else:
            head = units[hundred - 1] + " cent" + ("s" if rest == 0 else "")
        spelling = _join(head, low)
        if spelling not in results:
            results.append(spelling)
    return results


def indonesian(n: int) -> list[str]:
    units = ["satu", "dua", "tiga", "empat", "lima", "enam", "tujuh", "delapan", "sembilan"]
    hundred, rest = divmod(n, 100)
    if rest == 0:
        low = ""
    elif rest < 10:
        low = units[rest - 1]
    elif rest == 10:
        low = "sepuluh"
    elif rest == 11:
        low = "sebelas"
    elif rest < 20:
        low = units[rest - 11] + " belas"
    else:
        ten, unit = divmod(rest, 10)
        low = units[ten - 1] + " puluh" + (" " + units[unit - 1] if unit else "")
    head = "" if hundred == 0 else ("seratus" if hundred == 1 else units[hundred - 1] + " ratus")
    return [_join(head, low)]


def vietnamese(n: int) -> list[str]:
    units = ["một", "hai", "ba", "bốn", "năm", "sáu", "bảy", "tám", "chín"]
    hundred, rest = divmod(n, 100)
    if rest == 0:
        low = ""
    elif rest < 10:
        low = ("lẻ " if hundred else "") + units[rest - 1]
    elif rest < 20:
        low = "mười" + (" " + ("lăm" if rest == 15 else units[rest - 11]) if rest > 10 else "")
    else:
        ten, unit = divmod(rest, 10)
        tail = ""
        if unit:
            tail = " " + {1: "mốt", 5: "lăm"}.get(unit, units[unit - 1])
        low = units[ten - 1] + " mươi" + tail
    head = "" if hundred == 0 else units[hundred - 1] + " trăm"
    return [_join(head, low)]


def russian(n: int) -> list[str]:
    units = ["один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"]
    teens = [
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
    ]
    tens = [
        "двадцать",
        "тридцать",
        "сорок",
        "пятьдесят",
        "шестьдесят",
        "семьдесят",
        "восемьдесят",
        "девяносто",
    ]
    hundreds = [
        "сто",
        "двести",
        "триста",
        "четыреста",
        "пятьсот",
        "шестьсот",
        "семьсот",
        "восемьсот",
        "девятьсот",
    ]
    hundred, rest = divmod(n, 100)
    if rest == 0:
        low = ""
    elif rest < 10:
        low = units[rest - 1]
    elif rest < 20:
        low = teens[rest - 10]
    else:
        ten, unit = divmod(rest, 10)
        low = _join(tens[ten - 2], units[unit - 1] if unit else "")
    head = "" if hundred == 0 else hundreds[hundred - 1]
    spelling = _join(head, low)
    variants = [spelling]
    if n % 100 not in range(11, 15) and n % 10 in (1, 2):
        # Feminine and neuter forms of one and two.
        for old, news in (("один", ("одна", "одно")), ("два", ("две",))):
            if spelling.endswith(old):
                variants.extend(spelling[: -len(old)] + new for new in news)
    return variants


def thai(n: int) -> list[str]:
    units = ["หนึ่ง", "สอง", "สาม", "สี่", "ห้า", "หก", "เจ็ด", "แปด", "เก้า"]
    hundred, rest = divmod(n, 100)
    ten, unit = divmod(rest, 10)
    out = ""
    if hundred:
        out += units[hundred - 1] + "ร้อย"
    if ten:
        out += ("" if ten == 1 else "ยี่" if ten == 2 else units[ten - 1]) + "สิบ"
    if unit:
        out += "เอ็ด" if unit == 1 and (ten or hundred) else units[unit - 1]
    variants = [out]
    if n == 100:
        variants.append("ร้อย")
    return variants


def korean(n: int) -> list[str]:
    units = ["하나", "둘", "셋", "넷", "다섯", "여섯", "일곱", "여덟", "아홉"]
    determiners = {1: "한", 2: "두", 3: "세", 4: "네"}
    tens = ["열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔"]
    ten, unit = divmod(n, 10)
    stem = tens[ten - 1] if ten else ""
    standalone = stem + (units[unit - 1] if unit else "")
    out = [standalone]
    if unit in determiners:
        out.append(stem + determiners[unit])
    if n == 20:
        out.append("스무")
    return out


def japanese(n: int) -> list[str]:
    series = [
        "ひとつ",
        "ふたつ",
        "みっつ",
        "よっつ",
        "いつつ",
        "むっつ",
        "ななつ",
        "やっつ",
        "ここのつ",
    ]
    return [series[n - 1]]


SPELLERS: dict[str, Callable[[int], list[str]]] = {
    "vi": vietnamese,
    "id": indonesian,
    "ru": russian,
    "de": german,
    "es": spanish,
    "pt": portuguese,
    "it": italian,
    "fr": french,
    "th": thai,
    "ko": korean,
    "ja": japanese,
}

RANGES: dict[str, range] = {
    "vi": range(1, 1000),
    "id": range(1, 1000),
    "ru": range(1, 1000),
    "de": range(1, 1000),
    "es": range(1, 1000),
    "pt": range(1, 1000),
    "it": range(1, 1000),
    "fr": range(1, 1000),
    "th": range(1, 1000),
    "ko": range(1, 100),
    "ja": range(1, 10),
}
