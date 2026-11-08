"""Spelling folds derived from the running Unicode database, without language tables.

These are retrieval/copy views, never evidence that two phrases mean the same thing.
An undecomposed letter without a resolvable base name stays unchanged.
"""

from __future__ import annotations

import unicodedata


def base_letter(character: str) -> str:
    """Resolve a Unicode letter's name before `` WITH ...``, or keep the original.

    The separator is Unicode character-name grammar, not a script or letter allowlist.
    Both the original and the resolved base must be letters.
    """

    if not character.isalpha():
        return character
    name, separator, _ = unicodedata.name(character, "").partition(" WITH ")
    if not separator:
        return character
    try:
        base = unicodedata.lookup(name)
    except KeyError:
        return character
    return base if base.isalpha() else character


def fold_spelling(text: str) -> str:
    """Compatibility decomposition, named base letters, mark removal and casefold."""

    decomposed = unicodedata.normalize("NFKD", "".join(base_letter(c) for c in text))
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def fold_composed_letters(text: str) -> str:
    """Fold composed letters; retain independent marks that Unicode cannot compose.

    NFC first makes canonical equivalents identical. Only a letter's own decomposition
    loses marks, so independent vowel/tone marks remain without any script exception.
    """

    pieces: list[str] = []
    for character in unicodedata.normalize("NFC", text):
        if character.isalpha():
            pieces.extend(
                part
                for part in unicodedata.normalize("NFD", base_letter(character))
                if not unicodedata.category(part).startswith("M")
            )
        else:
            pieces.append(character)
    return unicodedata.normalize("NFC", "".join(pieces).casefold())
