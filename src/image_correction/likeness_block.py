"""Decision 342: the optional named-person block of the generation pipeline (best effort).

``generation_pipeline.likeness`` lists the names a deployment does not want rendered. With the
block on, admission refuses a request whose prompt (or caller-supplied enhanced prompt) contains
a listed name, before any job or model call exists. This is a text match, not recognition: an
alias, a misspelling or a description that is not listed is served, so it is not a safety
control and no hard safety invariant depends on it.

The match is Unicode-aware. One folding pipeline is applied to both sides: default-ignorable and
format characters (zero-width, soft hyphen, word joiner, bidi marks, tags) are dropped, then
NFKC, ``casefold``, NFKD, combining marks (``Mn``) dropped, and letters that have no
decomposition (``đ``, ``ł``, ``ø`` and the dotless i) mapped to their base letter from the Unicode
character names. A match must stand on word boundaries, except next to a script that is written
without spaces (Han, Kana, Thai, Lao, Khmer, Myanmar, Tibetan), where a boundary has no meaning.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from functools import cache
from typing import Final

# Protocol-bound: the refusal code the HTTP route and the job store carry.
LIKENESS_REFUSAL_CODE: Final = "named_person_likeness_blocked"

# Protocol-bound (Unicode data): scripts written without spaces, recognised by the prefix of the
# Unicode character name. A name edge or a neighbour in one of them needs no word boundary.
_UNSPACED_NAME_PREFIXES: Final = (
    "CJK UNIFIED IDEOGRAPH",
    "CJK COMPATIBILITY IDEOGRAPH",
    "HIRAGANA ",
    "KATAKANA",
    "THAI ",
    "LAO ",
    "KHMER ",
    "MYANMAR ",
    "TIBETAN ",
)

# Protocol-bound (UCD ``Default_Ignorable_Code_Point`` members that are not category ``Cf``,
# which is dropped as a whole): fillers, variation selectors, unassigned reserved ranges, tags.
_IGNORABLE_RANGES: Final = (
    (0x034F, 0x034F),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x2065, 0x2065),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFF8),
    (0xE0000, 0xE0FFF),
)

# Protocol-bound: every Latin letter lives below this code point (Latin Extended-G is U+1DF00).
_LATIN_SCAN_LIMIT: Final = 0x20000
_LATIN_SMALL: Final = "LATIN SMALL LETTER "


def _ignorable(ch: str) -> bool:
    code = ord(ch)
    return unicodedata.category(ch) == "Cf" or any(
        low <= code <= high for low, high in _IGNORABLE_RANGES
    )


@cache
def _base_letters() -> dict[int, str]:
    """Latin small letters without a decomposition mapped to their base letter (``đ`` to ``d``).

    Derived from the Unicode character names ("LATIN SMALL LETTER D WITH STROKE" and the
    dotless forms), so no language list is involved.
    """

    table: dict[int, str] = {}
    for code in range(0x80, _LATIN_SCAN_LIMIT):
        ch = chr(code)
        name = unicodedata.name(ch, "")
        if not name.startswith(_LATIN_SMALL) or unicodedata.decomposition(ch):
            continue
        rest = name[len(_LATIN_SMALL) :]
        if " WITH " not in rest and not rest.startswith("DOTLESS "):
            continue
        base = rest.split(" WITH ")[0].removeprefix("DOTLESS ")
        if len(base) == 1 and base.isascii() and base.isalpha():
            table[code] = base.lower()
    return table


def fold_text(text: str) -> str:
    """The matching form of ``text``: ignorables dropped, NFKC, casefolded, NFKD, marks dropped,
    stroked letters mapped to their base letter and whitespace runs collapsed (idempotent)."""

    kept = "".join(ch for ch in text if not _ignorable(ch))
    folded = unicodedata.normalize("NFKC", kept).casefold()
    decomposed = unicodedata.normalize("NFKD", folded)
    letters = "".join(
        ch for ch in decomposed if unicodedata.category(ch) != "Mn" and not _ignorable(ch)
    )
    return " ".join(letters.translate(_base_letters()).split())


def name_problem(name: str) -> str | None:
    """Why ``name`` cannot be a listed name, else ``None`` (used by the profile validator)."""

    if any(unicodedata.category(ch) in {"Cc", "Cf", "Cs", "Co", "Cn"} for ch in name):
        return "contains a control, format or unassigned character"
    folded = fold_text(name)
    if not any(ch.isalnum() for ch in folded):
        return "contains no letter or digit"
    return None


def _unspaced(ch: str) -> bool:
    return unicodedata.name(ch, "").startswith(_UNSPACED_NAME_PREFIXES)


def _word_char(ch: str) -> bool:
    return ch.isalnum() or unicodedata.category(ch).startswith("M")


def _edge_ok(folded_text: str, index: int, name_edge: str) -> bool:
    neighbour = folded_text[index]
    if _unspaced(name_edge) or _unspaced(neighbour):
        return True
    return not _word_char(neighbour)


def matching_names(names: Iterable[str], *texts: str) -> tuple[str, ...]:
    """The listed names (as written in the profile) found in any of ``texts``, in list order."""

    folded_texts = [fold_text(text) for text in texts]
    found: list[str] = []
    for name in names:
        needle = fold_text(name)
        if not needle:
            continue
        for haystack in folded_texts:
            if _contains(haystack, needle):
                found.append(name)
                break
    return tuple(found)


def _contains(haystack: str, needle: str) -> bool:
    start = haystack.find(needle)
    while start != -1:
        before, after = start - 1, start + len(needle)
        if (before < 0 or _edge_ok(haystack, before, needle[0])) and (
            after >= len(haystack) or _edge_ok(haystack, after, needle[-1])
        ):
            return True
        start = haystack.find(needle, start + 1)
    return False


__all__ = ["LIKENESS_REFUSAL_CODE", "fold_text", "matching_names", "name_problem"]
