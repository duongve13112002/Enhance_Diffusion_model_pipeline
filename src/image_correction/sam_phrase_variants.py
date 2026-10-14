"""English singular and plural probes of a SAM concept phrase (R3-SAM-COUNT-SWEEP, decision 330).

The ``sam`` route sends the concept phrase verbatim, so ``eggs`` and ``egg`` can count
differently on one image (note R3-sam3-counting-analysis, section 1). The dump asks both
forms. The inflection acts on the last token only: the irregular nouns come from the
profile, the regular rules below are English morphology. A variant is a probe, never a
claim that the phrase is correct English; a variant ``concept_phrase`` refuses is skipped.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

_SIBILANT_ENDINGS: Final = ("s", "x", "z", "ch", "sh")
# "houses" and "sizes" lose only the s; "glasses", "boxes", "buzzes", "benches" lose "es".
_SIBILANT_PLURALS: Final = ("sses", "xes", "zzes", "ches", "shes")
_VOWELS: Final = frozenset("aeiou")


def _split_last(phrase: str) -> tuple[str, str]:
    head, _, last = phrase.rpartition(" ")
    return (head + " " if head else ""), last


def singular_of(phrase: str, irregular_plurals: Mapping[str, str]) -> str:
    """The singular form of ``phrase``'s last token; a singular token is returned unchanged."""

    head, token = _split_last(phrase)
    by_plural = {plural: singular for singular, plural in irregular_plurals.items()}
    if token in irregular_plurals:
        return phrase
    if token in by_plural:
        return head + by_plural[token]
    if token.endswith("ies") and len(token) > 4:
        return head + token[:-3] + "y"
    if token.endswith(_SIBILANT_PLURALS):
        return head + token[:-2]
    if token.endswith("s") and not token.endswith("ss") and len(token) > 2:
        return head + token[:-1]
    return phrase


def plural_of(phrase: str, irregular_plurals: Mapping[str, str]) -> str:
    """The plural form of ``phrase``'s last token; a plural token is returned unchanged."""

    head, token = _split_last(phrase)
    if token in irregular_plurals:
        return head + irregular_plurals[token]
    if singular_of(phrase, irregular_plurals) != phrase:
        return phrase  # already plural
    if token.endswith(_SIBILANT_ENDINGS):
        return head + token + "es"
    if token.endswith("y") and len(token) > 1 and token[-2] not in _VOWELS:
        return head + token[:-1] + "ies"
    return head + token + "s"
