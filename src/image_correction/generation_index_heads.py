"""The index-head vocabulary of the R-239 veto, one table keyed by concept (R-239 harden).

A noun that numbers a choice, draft, step, part, size or measure ("Take Two", "Chapter
Two", "Size Eight", "ví dụ Hai") makes a number word an index, never a name. Each concept
lists its forms in every covered language, singular and plural, so a language cannot be
left out: the data file ``configs/languages/keyword_gate.json`` (R-255) is refused unless
every concept has an entry for every language, and a tracked parity test
(``tests/unit/test_generation_index_heads.py``) fails on an empty form. ``enabled_languages``
of that file selects the languages the gate reads (``covered_languages``).

Entry grammar: ``"singular forms | plural forms"``, forms separated by commas, each form
one or two words; ``=`` as the plural means the language does not inflect the noun.
Forms are written with their natural accents; the gate matches their skeletons (accents,
case and confusables folded; German umlaut and eszett forms also by their transliteration).
Two-word forms match as an adjacent pair. A single Vietnamese form with marks matches
exactly (``"lần"`` is a head, ``"Lan"`` is a name); write the unmarked spelling as an extra
form only where the skeleton is not another common word (``"cuon"`` for ``"cuốn"``).

Collisions (attempt 2): the gate matches every language at once, so a form whose
accent-stripped spelling is also a common word or given name elsewhere ("band", "fall",
"lot", "Tomas", "Große") would refuse real prompts. Such a form ends with ``~``: a marked form
then matches only as written (``bände~``), an unmarked one matches nothing. It stays in the
table so every concept keeps a form in every language, and a tracked test requires the flag
exactly where the form equals a word of the collision stoplist. A marked word of the prompt
never matches an unmarked table form ("dễ" is not "de", "Văn" is not "van").

The table is an open list: a noun that is not here, or is flagged ``~``, still passes the
veto (residuals R-10 and R-19).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from image_correction.language_tables import (
    HeadForm,
    active_keyword_gate_tables,
    parse_forms,
    parse_word,
)

# Safety-bound: the German umlauts and eszett written out ("Größe" and "Groesse"); a German
# form matches in both spellings.
_GERMAN_TRANSLITERATION: Final = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def german_transliteration(text: str) -> str:
    return text.casefold().translate(_GERMAN_TRANSLITERATION)


# The concept table (the nouns that number a supplied or generated thing, R-239 veto) and the
# subject prepositions are the committed data of ``configs/languages/keyword_gate.json``.
#
# Subject prepositions (safety-bound data, R-239 veto, preposition stop): the words that
# introduce the depicted subject of an image or weak noun ("photo of Henry VIII",
# "ảnh của Hai"); the reach of those nouns stops at one, so the number after it belongs to the
# subject, not to the noun. Index heads and markers never stop.
# One required entry per covered language (singular words only).
# A stop admits, so a word that is also a common word or name of another covered language
# ends with ``~`` and stops nothing ("de" is the Vietnamese "đề/để/dễ", "van" a vehicle,
# "met" an English verb, "con" the Vietnamese classifier): "Foto de Luis XIV" stays refused.
# "cho" (give, for) does not introduce a depicted subject and is not listed.


def covered_languages() -> tuple[str, ...]:
    """The enabled languages, in the order of ``configs/languages/keyword_gate.json``."""

    return active_keyword_gate_tables().enabled_languages


def index_concepts() -> Mapping[str, Mapping[str, str]]:
    """The concept table (every concept, every language of the file) of the active tables."""

    return active_keyword_gate_tables().index_concepts


def subject_preposition_table() -> Mapping[str, tuple[str, ...]]:
    return active_keyword_gate_tables().subject_prepositions


def all_forms(language: str) -> tuple[HeadForm, ...]:
    """Every singular and plural form of ``language`` across the concepts, in table order."""

    forms: dict[HeadForm, None] = {}
    for row in index_concepts().values():
        for group in parse_forms(row[language]):
            forms.update(dict.fromkeys(group))
    return tuple(forms)


def subject_prepositions(language: str) -> tuple[HeadForm, ...]:
    return tuple(parse_word(word) for word in subject_preposition_table()[language])


__all__ = [
    "HeadForm",
    "all_forms",
    "covered_languages",
    "german_transliteration",
    "index_concepts",
    "parse_forms",
    "parse_word",
    "subject_prepositions",
]
