"""Word-bounded matching of configured names inside prompt text (R3 batch E1).

Landmark names (decision 351) and variant words (decision 357) are matched on NFC case-folded
text. A match must start and end at a word boundary, so "lá" never matches inside "lát"; a script
written without word spaces (Han, kana, Hangul, Thai, Lao, Khmer) has no such boundary and matches
on its characters. Pure functions of text; no state.
"""

from __future__ import annotations

import unicodedata
from typing import Final

# Protocol-bound name prefixes of Unicode scripts written without word spaces.
_UNSPACED_PREFIXES: Final = ("CJK", "HIRAGANA", "KATAKANA", "HANGUL", "THAI", "LAO", "KHMER")


def fold_text(text: str) -> str:
    """NFC then case-folded text (the form both sides of every match are compared in)."""

    return unicodedata.normalize("NFC", text).casefold()


def is_unspaced_letter(character: str) -> bool:
    return unicodedata.name(character, "").startswith(_UNSPACED_PREFIXES)


def contains_whole(text: str, needle: str) -> bool:
    """Whether the folded ``needle`` occurs in the folded ``text`` between word boundaries."""

    if not needle:
        return False
    start = 0
    while True:
        at = text.find(needle, start)
        if at < 0:
            return False
        before = text[at - 1] if at > 0 else ""
        after = text[at + len(needle)] if at + len(needle) < len(text) else ""
        if _edge_ok(before, needle[0]) and _edge_ok(after, needle[-1]):
            return True
        start = at + 1


def word_tokens(text: str) -> tuple[str, ...]:
    """The folded word tokens of ``text``: runs of letters and digits, with one token per
    character for a script written without word spaces."""

    tokens: list[str] = []
    run: list[str] = []

    def flush() -> None:
        if run:
            tokens.append("".join(run))
            run.clear()

    for character in fold_text(text):
        if not (character.isalnum() or unicodedata.category(character).startswith("M")):
            flush()
        elif is_unspaced_letter(character):
            flush()
            tokens.append(character)
        else:
            run.append(character)
    flush()
    return tuple(tokens)


def _edge_ok(neighbour: str, edge: str) -> bool:
    if not neighbour or not (neighbour.isalnum() or neighbour == "_"):
        return True
    return is_unspaced_letter(edge) and is_unspaced_letter(neighbour)


__all__ = ["contains_whole", "fold_text", "is_unspaced_letter", "word_tokens"]
