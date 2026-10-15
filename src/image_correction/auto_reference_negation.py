"""Clause admission for automatic reference keywords (R3-A3 attempt 2, T4).

The automatic path supports only the explicit positive vocabulary below plus the
reviewed ledger denial checks. A trusted span proves provenance, not language or
polarity: unknown tokens, scripts, compatibility glyphs and controls refuse even
inside ENTITY/ATTRIBUTE spans. Vietnamese syllable recognition is retained only to
choose conservative denial matching; it never grants vocabulary admission. CJK and
unlisted natural-language terms are unsupported and cap the job at review.

This bounded parser does not claim universal-language negation recognition. Every
accepted content word is explicitly listed as affirmative; every unlisted word fails
closed. The lists are safety-bound parser limits, not user deployment choices.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

# Safety-bound: ASCII skeletons of negation, denial and exclusion words of the seven
# covered languages, one string per language. English cues live in the reviewed ledger
# lexicon.
_NEGATORS_BY_LANGUAGE = {
    "de": "nicht kein keine keinen keinem keiner keines ohne nie niemals nichts weder "
    "nirgends niemand ausser nein ausgenommen",
    "es": "sin nunca ni ningun ninguna ninguno ningunos ningunas nada jamas tampoco nadie "
    "excepto salvo menos",
    "it": "senza mai nessun nessuna nessuno niente nulla neanche nemmeno neppure ne non "
    "tranne eccetto fuorche",
    "id": "tidak tak tanpa bukan jangan belum tiada nggak gak enggak ga kecuali selain",
    "fr": "pas jamais aucun aucune aucuns aucunes rien personne nul nulle sauf hormis sans "
    "non ne ni excepte guere",
    "pt": "nao sem nenhum nenhuma nenhuns nenhumas ninguem nem exceto sequer jamais nunca nada",
    "nl": "niet geen zonder nooit niets nergens noch nimmer behalve nee uitgezonderd",
}
FOREIGN_NEGATORS: frozenset[str] = frozenset(
    word for words in _NEGATORS_BY_LANGUAGE.values() for word in words.split()
)
# Safety-bound: the native accented spellings of those words (NFC, case-folded). A
# Vietnamese clause matches these exactly, since "não" is also a Vietnamese syllable
# shape while "nào" is not a negator in any covered language.
ACCENTED_NEGATORS: frozenset[str] = frozenset(
    unicodedata.normalize("NFC", word)
    for word in (
        "não",  # pt
        "ninguém",  # pt
        "jamás",  # es
        "ningún",  # es
        "né",  # it
        "fuorché",  # it
        "excepté",  # fr
        "guère",  # fr
    )
)
# Safety-bound: Vietnamese exclusion and removal words outside the reviewed lexicon,
# matched on the case-folded token with its marks.
VIETNAMESE_EXCLUSIONS: frozenset[str] = frozenset({"trừ", "ngoại", "bỏ", "khỏi", "miễn"})
# Safety-bound: function words of the seven covered languages. A clause holding one is
# not proven English. Words that are also common English words (den, par, pour, per,
# met, van, son, sob, die, do, as, a, s, t, no, in, an, on, to, of, is, it, me, be, he,
# we, us, so, or, at, by, up, go) are left out, so English prompts are not refused.
_FUNCTION_BY_LANGUAGE = {
    "de": "der das dem des ein eine einen einem einer eines und mit auf im zum zur ist "
    "sind oder aber vom beim",
    "es": "el los las una unos unas y con del al es en sobre para pero como",
    "fr": "le la les une du et avec sur dans est sont ou mais au aux ce cette ces",
    "it": "il lo gli uno un di della delle dei degli nel nella sul sulla e ed che",
    "pt": "o os um uma uns umas da dos com em na nas nos",
    "nl": "het een op aan bij uit naar ook",
    "id": "yang dan dengan di ke dari sebuah seorang ini itu untuk pada dalam ada sedang",
}
FOREIGN_FUNCTION_WORDS: frozenset[str] = frozenset(
    word for words in _FUNCTION_BY_LANGUAGE.values() for word in words.split()
)
# Safety-bound: French and Italian elisions, refused when an apostrophe and a letter
# follow ("l'oiseau", "dell'uomo", "n'a").
ELISIONS: frozenset[str] = frozenset(
    {"l", "d", "qu", "j", "n", "c", "m", "dell", "nell", "sull", "dall", "all", "quell"}
)
# Safety-bound: English function and framing words accepted outside a requirement span.
_ENGLISH_FUNCTION_TEXT = (
    "a an the and or of in on at to with by for from into onto over under above below "
    "beside besides next near behind front between inside outside upon around across "
    "along through its his her their this that these those is are was were be being "
    "been has have had it they he she we i you my your our as while very some each "
    "every both which who whose where there here also just s please draw show showing "
    "make create generate render depict depicting paint illustrate image picture photo "
    "photograph scene style should must can could would will shall let same"
)
ENGLISH_FUNCTION_WORDS: frozenset[str] = frozenset(_ENGLISH_FUNCTION_TEXT.split())
# Safety-bound positive vocabulary for the automatic-reference admission boundary.
# This is deliberately a small supported language, not language identification. Neither
# a ledger span nor a script/syllable shape authorizes a previously unseen word. Unknown
# words and scripts fail closed even inside an ENTITY span. Extend this vocabulary only
# with reviewed affirmative meanings; never derive it from a request or model reply.
_POSITIVE_CONTENT_TEXT = (
    "entity attribute count identity relation event global negative "
    "one two three four five six seven eight nine ten eleven twelve "
    "object objects target visible selected support everything unchanged outside "
    "red blue green yellow white black orange purple pink brown grey gray gold silver "
    "striped plain round square small large tall short wide narrow long wooden metal "
    "cat cats dog dogs bird birds horse horses hat hats scarf scarves mug mugs cup cups "
    "bench benches table tables chair chairs sofa sofas tree trees flower flowers "
    "person people man men woman women child children officer police uniform rank "
    "sergeant captain person shirt coat dress jacket hoodie shoulder arm hand face "
    "hair eye eyes feathers feather park garden street room wall floor sky cloud "
    "setting background foreground geometry colour color pattern shape texture "
    "material silhouette appearance clothing accessory accessories detail details "
    "correct corrected fix change changed replace add preserve keep meets requirements "
    "listed audited content scene natural bright dark modern historic era species "
    "o clock tower building standing sitting wearing holding walking running "
    "áo dài đỏ xanh trắng đen vàng mèo chó nón lá gà người phụ nữ mặc đội một cái con "
    "vì trời mưa"
)
POSITIVE_CONTENT_WORDS: frozenset[str] = frozenset(_POSITIVE_CONTENT_TEXT.split())
POSITIVE_WORDS = POSITIVE_CONTENT_WORDS | ENGLISH_FUNCTION_WORDS
# Safety-bound separators of the supported prose/tag grammar. Controls, markup and
# compatibility glyphs are not silently discarded while proving lexical admission.
_POSITIVE_SEPARATORS = frozenset(" \t\n\r.,:;=-'\u2019()")


def positive_text_supported(text: str, *, additional_words: frozenset[str] = frozenset()) -> bool:
    """A closed affirmative vocabulary; spans cannot make an unknown word trusted.

    NFC composition and case folding preserve ordinary spelling. NFKC lookalikes,
    invisible controls, digits and unrecognized punctuation do not gain authority.
    This proves admission to the bounded vocabulary, not general natural-language
    polarity; the denial checks remain a separate necessary condition. Additional
    words may only come from another reviewed, fixed parser vocabulary; the editor
    admits explicit preservation negation, while keyword admission never adds it.
    """

    if not isinstance(text, str):
        return False
    normalized = unicodedata.normalize("NFC", text).casefold()
    if unicodedata.normalize("NFKC", normalized) != normalized:
        return False
    words: list[str] = []
    current: list[str] = []
    for character in normalized:
        if character.isalpha():
            current.append(character)
        elif character in _POSITIVE_SEPARATORS:
            if current:
                words.append("".join(current))
                current = []
        else:
            return False
    if current:
        words.append("".join(current))
    return all(word in POSITIVE_WORDS or word in additional_words for word in words)


_APOSTROPHES = frozenset({"'", "\u2019", "\u02bc"})
# Safety-bound: the five Vietnamese tone marks (grave, acute, tilde, hook above, dot
# below), removed before the syllable shape is read; vowel-quality marks stay.
_TONE_MARKS = frozenset("̣̀́̃̉")
# Safety-bound: one Vietnamese syllable without tone marks. Onsets, the vowel alphabet
# (a, a-breve, a-circumflex, e, e-circumflex, i, o, o-circumflex, o-horn, u, u-horn, y)
# and the final consonants are the closed sets of the Vietnamese orthography.
_VIETNAMESE_SYLLABLE = re.compile(
    "(?:ngh|ng|gh|gi|kh|nh|ph|th|tr|ch|qu|[bcdghklmnprstvxđ])?"
    "[aăâeêioôơuưy]{1,3}"
    "(?:ch|nh|ng|[cmnpt])?"
)
_CJK = (0x4E00, 0x9FFF)


def _is_cjk(character: str) -> bool:
    return _CJK[0] <= ord(character) <= _CJK[1]


def _is_latin_letter(character: str) -> bool:
    """A letter of the Latin ranges the reviewed ledger admits (ASCII to Vietnamese)."""

    code = ord(character)
    return (
        0x41 <= code <= 0x5A
        or 0x61 <= code <= 0x7A
        or (0xC0 <= code <= 0x24F and code not in (0xD7, 0xF7))
        or 0x1E00 <= code <= 0x1EFF
    )


def ascii_skeleton(token: str) -> str:
    """Case-folded ASCII letters of ``token`` with every mark removed (đ becomes d)."""

    folded = unicodedata.normalize("NFKC", token).casefold().replace("đ", "d")
    decomposed = unicodedata.normalize("NFKD", folded)
    return "".join(character for character in decomposed if character.isascii())


def _folded(token: str) -> str:
    return unicodedata.normalize("NFC", unicodedata.normalize("NFKC", token).casefold())


def vietnamese_syllable(token: str) -> bool:
    """Whether ``token`` is one Vietnamese syllable (case-folded, tone marks removed)."""

    decomposed = unicodedata.normalize("NFD", _folded(token))
    toneless = unicodedata.normalize(
        "NFC", "".join(character for character in decomposed if character not in _TONE_MARKS)
    )
    return _VIETNAMESE_SYLLABLE.fullmatch(toneless) is not None


# Safety-bound: the closed Vietnamese letter inventory beyond ASCII. The seven letters with
# their own quality mark (or stroke), and every vowel with exactly one of the five tone
# marks; a tone mark on a consonant or a second mark on a vowel is no Vietnamese spelling.
_TONE_BEARING_VOWELS = "aăâeêioôơuưy"
_TONED_VOWELS = frozenset(
    unicodedata.normalize("NFC", vowel + tone)
    for vowel in _TONE_BEARING_VOWELS
    for tone in _TONE_MARKS
)
_VIETNAMESE_NON_ASCII = frozenset("ăâđêôơư") | _TONED_VOWELS


def strict_vietnamese_syllable(token: str) -> bool:
    """Whether ``token`` is one Vietnamese syllable spelled only with Vietnamese letters.

    Stricter than ``vietnamese_syllable``, which removes a tone mark wherever it sits: after
    NFKC, case folding and NFC every non-ASCII character must be a Vietnamese letter, and at
    most one of them carries a tone mark (``bañ``, ``baṇ`` and ``bà́n`` are refused).
    """

    folded = _folded(token)
    return (
        all(character.isascii() or character in _VIETNAMESE_NON_ASCII for character in folded)
        and sum(character in _TONED_VOWELS for character in folded) <= 1
        and vietnamese_syllable(folded)
    )


def _tokens(text: str) -> list[tuple[str, int, int, str]] | None:
    """Letter runs as (kind, start, end, text); None when another script appears.

    Offsets index ``text``. Each character is classified by its NFKC form, so a
    fullwidth or compatibility letter is read as the letter it shows.
    """

    tokens: list[tuple[str, int, int, str]] = []
    kind: str | None = None
    start = 0
    for position, raw in enumerate(text):
        shown = unicodedata.normalize("NFKC", raw)
        if shown and all(_is_latin_letter(character) for character in shown):
            current: str | None = "latin"
        elif shown and all(_is_cjk(character) for character in shown):
            current = "cjk"
        elif any(unicodedata.category(character).startswith(("L", "M")) for character in shown):
            # A letter or mark of another script, or a combining mark that NFKC did not
            # compose: no proof.
            return None
        else:
            current = None
        if current != kind:
            if kind is not None:
                tokens.append((kind, start, position, text[start:position]))
            kind, start = current, position
    if kind is not None:
        tokens.append((kind, start, len(text), text[start:]))
    return tokens


def _vietnamese_clause(tokens: Sequence[tuple[str, int, int, str]]) -> bool:
    marked = [raw for kind, _, _, raw in tokens if kind == "latin" and not _folded(raw).isascii()]
    return bool(marked) and all(vietnamese_syllable(raw) for raw in marked)


def clause_negation_proven(text: str, spans: Sequence[tuple[int, int]]) -> bool:
    """Whether ``text`` is proven negation-free; ``spans`` are affirmative requirement spans.

    ``spans`` index ``text`` (half-open). An ASCII token is "inside a span" only when the
    whole token lies inside one span.
    """

    if not isinstance(text, str) or not positive_text_supported(text):
        return False
    tokens = _tokens(text)
    if tokens is None:
        return False
    vietnamese = _vietnamese_clause(tokens)
    for kind, start, end, raw in tokens:
        if kind == "cjk":
            return False
        folded = _folded(raw)
        skeleton = ascii_skeleton(raw)
        if folded in VIETNAMESE_EXCLUSIONS:
            return False
        if vietnamese:
            if folded in FOREIGN_NEGATORS or folded in ACCENTED_NEGATORS:
                return False
        elif skeleton in FOREIGN_NEGATORS:
            return False
        following = text[end : end + 2]
        if (
            skeleton in ELISIONS
            and len(following) == 2
            and following[0] in _APOSTROPHES
            and following[1].isalpha()
        ):
            return False
        inside = folded.isascii() and any(low <= start and end <= high for low, high in spans)
        if vietnamese:
            if folded not in POSITIVE_WORDS:
                return False
            continue
        if not folded.isascii():
            return False
        if skeleton in FOREIGN_FUNCTION_WORDS:
            return False
        if skeleton in ENGLISH_FUNCTION_WORDS:
            continue
        if not inside and folded not in POSITIVE_CONTENT_WORDS:
            return False
    return True


__all__ = [
    "ACCENTED_NEGATORS",
    "ELISIONS",
    "ENGLISH_FUNCTION_WORDS",
    "FOREIGN_FUNCTION_WORDS",
    "FOREIGN_NEGATORS",
    "POSITIVE_CONTENT_WORDS",
    "POSITIVE_WORDS",
    "VIETNAMESE_EXCLUSIONS",
    "ascii_skeleton",
    "clause_negation_proven",
    "positive_text_supported",
    "strict_vietnamese_syllable",
    "vietnamese_syllable",
]
