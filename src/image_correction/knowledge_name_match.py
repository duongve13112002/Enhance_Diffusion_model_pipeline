"""Name keys of numeral-bearing proper names (R3-NAME-IDENTITY P3, decision 355).

A numeral in a generation keyword ("Landmark 81") is lifted only when the knowledge
service holds an approved concept whose preferred label or alias has the same name key as
the ENTITY excerpt. ``name-key-v1`` (protocol-bound; ``auto-bundle-request-v2`` names it):

1. ``fold_lexical_text`` (the lexical shadow fold: ``đ``→``d``, NFD, drop nonspacing marks,
   casefold, NFC), then drop ASCII spaces and hyphens only, so "Landmark 81",
   "LANDMARK-81" and "landmark81" share the key ``landmark81``.
2. Allowlist: every remaining character is a letter with no numeric value, a spacing or
   nonspacing mark on a letter or mark, or an ASCII digit; the key holds at least one
   letter and one digit. Anything else (another space or punctuation character, a
   fullwidth, superscript, circled, Roman or non-ASCII digit, a numeric letter such as
   ``五``, an enclosing mark or a mark on a digit) has no key, so it never matches.
3. Exact equality only: no fuzzy, prefix or containment match ("landmak81" and
   "Landmark 81 Tower" do not match "Landmark 81").

The module is pure; the label keys are read per record from the snapshot's frozen evidence
document, never cached across calls or snapshots.
"""

from __future__ import annotations

import unicodedata
from typing import Final

from pydantic import ValidationError

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.knowledge_text_projection import fold_lexical_text
from image_correction.references import LifecycleState, ReferenceConcept

NAME_KEY_VERSION: Final = "name-key-v1"
# Protocol-bound: a name key is at most the editor subject bound (the ENTITY excerpt it
# comes from is a roster subject).
MAX_NAME_KEY_CHARACTERS: Final = 256
# Protocol-bound: the only separators the key drops.
_DROPPED: Final = frozenset(" -")
# Safety-bound: the only numerals a key may hold. Other decimal digits are stable under
# NFKC but read as other numbers to a user of another script; they stay refused.
_DIGITS: Final = frozenset("0123456789")
# Safety-bound: the mark categories a key may hold, each only on a letter or another mark
# (spacing and nonspacing combining marks; never an enclosing mark, Me).
_KEY_MARKS: Final = frozenset({"Mn", "Mc"})


class NameMatchError(ValueError):
    """A snapshot evidence document has no readable concept list."""


def compact_name_text(text: str) -> str:
    """``text`` folded like a name key, with spaces and hyphens dropped, and no allowlist."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")
    return "".join(char for char in fold_lexical_text(text) if char not in _DROPPED)


def name_key(text: str) -> str | None:
    """The ``name-key-v1`` key of ``text``, or None when it has none (see the module doc)."""

    compact = compact_name_text(text)
    if not compact or len(compact) > MAX_NAME_KEY_CHARACTERS:
        return None
    letter = digit = False
    previous = ""
    for char in compact:
        category = unicodedata.category(char)
        if char in _DIGITS:
            digit = True
        elif unicodedata.numeric(char, None) is not None:
            return None
        elif category[0] == "L":
            letter = True
        elif category not in _KEY_MARKS or previous in _DIGITS or not previous:
            # An enclosing mark, or a mark on a digit or at the start, changes what the
            # digit reads as ("8" in a circle); it is never part of a key.
            return None
        previous = char
    return compact if letter and digit else None


def concept_name_keys(evidence_document: str) -> frozenset[str]:
    """Name keys of every active concept label and alias a snapshot record joined.

    ``evidence_document`` is ``RetrievalRecord.evidence_document`` (bound into the snapshot
    by ``records_sha256``): each ``evidence`` item's ``subject`` is the joined assertion
    subject, a concept or an asset. Only concepts count; a label with no key adds nothing.
    Raises ``NameMatchError`` when the document or a concept in it does not validate.
    """

    try:
        document = loads_bounded(evidence_document, max_depth=MAX_STORED_JSON_DEPTH)
        items = document["evidence"]
        if not isinstance(items, list):
            raise TypeError("evidence must be a list")
        keys: set[str] = set()
        for item in items:
            subject = item["subject"]
            if not isinstance(subject, dict):
                raise TypeError("subject must be an object")
            if "concept_id" not in subject:
                continue
            concept = ReferenceConcept.model_validate(subject)
            if concept.lifecycle_state is not LifecycleState.ACTIVE:
                continue
            for label in (concept.preferred_label, *concept.labels.values()):
                key = name_key(label)
                if key is not None:
                    keys.add(key)
    except (KeyError, TypeError, ValueError, ValidationError):
        raise NameMatchError("snapshot evidence has no readable concept list") from None
    return frozenset(keys)


__all__ = [
    "MAX_NAME_KEY_CHARACTERS",
    "NAME_KEY_VERSION",
    "NameMatchError",
    "compact_name_text",
    "concept_name_keys",
    "name_key",
]
