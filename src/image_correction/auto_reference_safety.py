"""Prompt admission for automatic references (R3-A3 invariant I3, T3; decisions 576, 577, 589).

Reference-carrying instructions use exact system templates, and only the compiler templates may
introduce image indices. This module reads no word, vocabulary or number table: whether a user
text is a plain thing name or points at an input image is the planner's statement
(``plain_noun_phrase``, ``image_index``), checked by structure in
``polarity_authority.user_span_refusal`` before a keyword earns reference authority. What stays
here is the structural surface check of every editor-bound variable text:

1. No control, format, private-use, unassigned or default-ignorable character, and no
   blank-looking symbol.
2. Stable under NFKC (no compatibility glyph), non-blank, one letter-script family.
3. No character of a Unicode numeric category (a digit of any script), and no image index in
   a convention the prompt compiler reads (``reference_prompt_compiler.prompt_image_indexes``).

Named limit L4: free plan text that points at an image in words only, without a digit or an
index token, cannot be refused here; the planner fields above are the only authority for user
text, so a text no planner item spans earns no automatic reference authority.
"""

from __future__ import annotations

import unicodedata

from image_correction.editor_contracts import MAX_REFERENCE_SUBJECT
from image_correction.generation_keyword_gate import generation_subject_is_safe, has_invisible
from image_correction.knowledge_auto_bundles import letter_script_families
from image_correction.polarity_authority import has_numeric_character
from image_correction.reference_prompt_compiler import prompt_image_indexes


def free_text_is_safe(text: str) -> bool:
    """Return True only when ``text`` passes the structural surface check (no word is read)."""

    if not isinstance(text, str) or not text.strip():
        return False
    if has_invisible(text) or unicodedata.normalize("NFKC", text) != text:
        return False
    if has_numeric_character(text) or prompt_image_indexes(text):
        return False
    return len(letter_script_families(text)) <= 1


def subject_is_safe(subject: str | None) -> bool:
    """A subject is letters (with marks), spaces, hyphens and apostrophes only.

    It must be non-blank, within the A1 subject bound and pass ``free_text_is_safe``, so it can
    never carry a role, an instruction, a number or an image index.
    """

    return (
        isinstance(subject, str)
        and generation_subject_is_safe(subject)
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
