"""Prompt admission for automatic references (R3-A3 invariant I3, T3; decisions 576, 577, 589).

These functions check protocol shape only and never confer reference authority. Reader 2 reads
all variable plan text before promotion; a complete bound receipt is required again on replay.
Numbers, compatibility glyphs and mixed scripts carry no meaning in this structural checker.
"""

from __future__ import annotations

import unicodedata

from image_correction.editor_contracts import MAX_REFERENCE_SUBJECT
from image_correction.generation_keyword_gate import has_invisible


def free_text_is_safe(text: str) -> bool:
    """Return True only when ``text`` passes the structural surface check (no word is read)."""

    if not isinstance(text, str) or not text.strip():
        return False
    return not has_invisible(text)


def _is_subject_char(char: str) -> bool:
    category = unicodedata.category(char)
    return category[0] in {"L", "M"} or category == "Nd" or char in " '-"


def subject_is_safe(subject: str | None) -> bool:
    """A subject is letters (with marks), decimal digits, spaces, hyphens and apostrophes only.

    This is the roster subject's wire shape, not a semantic safety verdict. Mixed scripts and
    decimal digits use the same grammar; only the model reading decides whether the phrase names
    an image.
    """

    return (
        isinstance(subject, str)
        and len(subject) <= MAX_REFERENCE_SUBJECT
        and all(_is_subject_char(char) for char in subject)
        and free_text_is_safe(subject)
    )


def transfer_text_is_safe(text: str) -> bool:
    """A curator transfer phrase may not carry an image index or sentence punctuation."""

    if not isinstance(text, str) or not text.strip() or len(text) > MAX_REFERENCE_SUBJECT:
        return False
    if any(character in text for character in ".;:!?<>\r\n\t"):
        return False
    if any(unicodedata.category(character)[0] == "C" for character in text):
        return False
    return free_text_is_safe(text)


__all__ = ["free_text_is_safe", "subject_is_safe", "transfer_text_is_safe"]
