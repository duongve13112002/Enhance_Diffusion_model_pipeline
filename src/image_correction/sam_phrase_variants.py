"""Singular and plural probes of a SAM concept phrase from a stated table (R3-SAM-COUNT-SWEEP, 330).

The ``sam`` route sends the concept phrase verbatim, so ``eggs`` and ``egg`` can count
differently on one image (note R3-sam3-counting-analysis, section 1). The dump asks both
forms. No suffix rule decides a form (decisions 576, 577: a spelling rule is a word rule, and
``bus`` is not ``bu``): the forms of the last token come from the profile's table of noun forms,
so a noun the table does not name has no other form and is probed once, as written. A variant is
a probe, never a claim that the phrase is correct English; a variant ``concept_phrase`` refuses
is skipped.
"""

from __future__ import annotations

from collections.abc import Mapping


def _split_last(phrase: str) -> tuple[str, str]:
    head, _, last = phrase.rpartition(" ")
    return (head + " " if head else ""), last


def singular_of(phrase: str, plural_forms: Mapping[str, str]) -> str:
    """The singular the table names for ``phrase``'s last token; ``phrase`` itself when the table
    names none (a singular token, or a noun the table does not cover)."""

    head, token = _split_last(phrase)
    for singular, plural in plural_forms.items():
        if token == plural:
            return head + singular
    return phrase


def plural_of(phrase: str, plural_forms: Mapping[str, str]) -> str:
    """The plural the table names for ``phrase``'s last token; ``phrase`` itself when the table
    names none (a plural token, or a noun the table does not cover)."""

    head, token = _split_last(phrase)
    plural = plural_forms.get(token)
    return phrase if plural is None else head + plural
