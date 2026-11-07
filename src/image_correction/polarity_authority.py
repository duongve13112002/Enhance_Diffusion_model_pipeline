"""What the planner's checked polarity earns each requirement (decisions 576, 577, 589).

One structural reading shared by the generation keywords and the correction reference keywords:
the unit is the requirement, the carrier is the checked ``language_fields`` record of the
ledger, and no word is read. A ledger without the record (mode ``off``, a reply without fields)
earns nothing, so a caller that needs polarity names the closed reason
``negation_scope_unproven``; a caller-typed tag, key, JSON or XML ledger earns the caller's own
typing as the first reading.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from typing import Final

from image_correction.config import RequirementPlannerSettings
from image_correction.language_fields import (
    AuthorityDecision,
    AuthorityScope,
    ledger_requirement_decisions,
    requirement_segments,
)
from image_correction.prompt_segments import PromptSegmentationError, segment_prompt
from image_correction.prompts import PromptEnvelope, PromptFormat
from image_correction.requirement_ledger import (
    ExtractionMethod,
    LanguageItemRecord,
    LedgerRequirement,
    RequirementLedger,
)

# Protocol-bound refusal codes of the model-field checks (a keyword is ``query_unsupported``).
NUMERAL_CHARACTER: Final = "numeral_character"
IMAGE_REFERENCE: Final = "image_reference"
NOT_PLAIN_NOUN_PHRASE: Final = "not_plain_noun_phrase"
NO_PLANNER_ITEM: Final = "no_planner_item"
# Protocol-bound reason of a decision that rests on the caller's own tags, keys or JSON alone.
TYPED_BY_STRUCTURE: Final = "typed_by_structure"
# Safety-bound: the Unicode general categories of a numeric character (decimal digit, letter
# number, other number): a digit of any script refuses whatever the planner said.
_NUMERIC_CATEGORIES: Final = frozenset({"Nd", "Nl", "No"})


def typed_by_structure(ledger: RequirementLedger, original: PromptEnvelope) -> bool:
    """Every requirement was typed by the caller's own structure (tags, keys, JSON, XML).

    Only when every key above every segment is a declared kind key: a ledger over a prompt with
    an undeclared key (whose meaning only the planner reads) is never typed by structure.
    """

    if (
        original.declared_format in {PromptFormat.NATURAL_LANGUAGE, PromptFormat.OPAQUE}
        or not ledger.requirements
        or not all(
            item.source.extraction_method is ExtractionMethod.STRUCTURED
            for item in ledger.requirements
        )
    ):
        return False
    try:
        return all(item.path_declared for item in segment_prompt(original))
    except PromptSegmentationError:
        return False


def polarity_decisions(
    ledger: RequirementLedger,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
) -> Mapping[str, AuthorityDecision]:
    """What each requirement earns from its own planner item(s) if the second reader affirms it.

    The unit is the requirement (``language_fields.ledger_requirement_decisions``), not its
    segment: the profile's mode is ``required``, the ledger carries the checked record, at least
    one fully checked affirmative item overlaps the requirement's source span, no denied item
    overlaps it and one listed planner identity produced the reply. No word is read, so a
    segment that mixes a wanted and a denied entity keeps the wanted one. The reader is assumed
    to affirm here; a caller that needs the second reader applies its verdict itself. A ledger
    without the record (``off``), or a prompt that does not segment, yields no decision, so
    nothing is admitted and the cause is the closed reason ``negation_scope_unproven``.
    """

    fields = planner_settings.language_fields
    if ledger.language_fields is None and typed_by_structure(ledger, original):
        # A caller-typed tag/key/JSON ledger: the caller's typing is the first reading (the same
        # carrier as a person's reviewed ledger); the text inside a typed value still needs the
        # second reader, so this alone admits nothing in generation.
        return {
            item.id: AuthorityDecision(AuthorityScope.NON_REMOVAL, TYPED_BY_STRUCTURE)
            for item in ledger.requirements
        }
    try:
        spans = [(item.index, item.start, item.end) for item in segment_prompt(original)]
    except PromptSegmentationError:
        return {}
    placed = requirement_segments(ledger, spans)
    return ledger_requirement_decisions(
        ledger,
        mode=fields.mode,
        listed=[(item.provider_id, item.model) for item in fields.authority],
        requirement_segments=placed,
        verdicts={item.id: "affirmed" for item in ledger.requirements},
    )


def polarity_ok(decision: AuthorityDecision | None) -> bool:
    """The requirement can earn non-removal authority (affirmative shape, listed identity)."""

    return decision is not None and decision.scope is AuthorityScope.NON_REMOVAL


def checked_item_ok(decision: AuthorityDecision | None) -> bool:
    """The requirement earned affirmative authority from a checked planner item itself.

    The caller's own typing (``TYPED_BY_STRUCTURE``) proves what a value is declared to be, not
    what its text says, so it never satisfies a caller without a second reader.
    """

    return polarity_ok(decision) and decision is not None and decision.reason != TYPED_BY_STRUCTURE


def has_numeric_character(text: str) -> bool:
    """Whether ``text`` holds a character of a Unicode numeric category, in any script."""

    return any(unicodedata.category(character) in _NUMERIC_CATEGORIES for character in text)


def overlapping_items(
    ledger: RequirementLedger, entity: LedgerRequirement
) -> list[LanguageItemRecord]:
    """The located planner items whose span overlaps the ENTITY's source span."""

    record = ledger.language_fields
    start, end = entity.source.start, entity.source.end
    if record is None or start is None or end is None:
        return []
    return [
        item
        for item in record.items
        if item.start is not None and item.end is not None and item.start < end and start < item.end
    ]


def planner_item_refusal(ledger: RequirementLedger, entity: LedgerRequirement) -> str | None:
    """Why a planner item overlapping ``entity`` denies it a plain thing name, or ``None``.

    An item that states an ``image_index`` (the text points at an input image) or says its noun
    phrase is not a plain thing name refuses. A ledger without the record, or without an
    overlapping item, has nothing to check here.
    """

    for item in overlapping_items(ledger, entity):
        if item.image_index is not None:
            return IMAGE_REFERENCE
        if item.plain_noun_phrase is False:
            return NOT_PLAIN_NOUN_PHRASE
    return None


def user_span_refusal(ledger: RequirementLedger, entity: LedgerRequirement) -> str | None:
    """Why ``entity``'s user text earns no automatic reference authority, or ``None``.

    Automatic reference authority needs a planner item that spans the text and states it is a
    plain noun phrase (``plain_noun_phrase``), and no overlapping item may state an image index
    or deny the plain noun phrase. No item means no authority (decisions 576, 589): the text is
    never judged by an image-noun or deixis list.
    """

    items = overlapping_items(ledger, entity)
    if not items:
        return NO_PLANNER_ITEM
    refusal = planner_item_refusal(ledger, entity)
    if refusal is not None:
        return refusal
    if not any(item.plain_noun_phrase is True for item in items):
        return NOT_PLAIN_NOUN_PHRASE
    return None


__all__ = [
    "IMAGE_REFERENCE",
    "NOT_PLAIN_NOUN_PHRASE",
    "NO_PLANNER_ITEM",
    "NUMERAL_CHARACTER",
    "TYPED_BY_STRUCTURE",
    "checked_item_ok",
    "has_numeric_character",
    "overlapping_items",
    "planner_item_refusal",
    "polarity_decisions",
    "polarity_ok",
    "typed_by_structure",
    "user_span_refusal",
]
