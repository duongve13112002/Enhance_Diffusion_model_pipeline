"""Canonical binding and Unicode primitives for OCR and legacy catalogue serialization.

Only NFC binds model prose. OCR comparison and stored legacy index bytes are separate views;
neither grants semantic identity or prompt authority.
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
    """Legacy API name; preserve exact NFC until its external caller is migrated."""

    return unicodedata.normalize("NFC", text)


def fold_composed_letters(text: str) -> str:
    """Fold composed letters; retain independent marks that Unicode cannot compose.

    NFC first makes canonical equivalents identical. Only a letter's own decomposition
    loses marks, so independent vowel/tone marks remain without any script exception.
    A letter named ``<BASE> WITH <modifier>`` in the Unicode database (stroke, bar, hook) is
    read as its named base even though it has no canonical decomposition; no per-letter or
    per-script table is involved, so ``đ``, ``ø``, ``ł`` and ``ħ`` fold alike. A letter whose
    name carries no such modifier (``ð``, ``þ``, ``æ``) is kept, so a different letter fails.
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
