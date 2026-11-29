"""What the planner's checked polarity earns each requirement (decisions 576, 577, 589).

One structural reading shared by the generation keywords and the correction reference keywords:
the unit is the requirement, the carrier is the checked ``language_fields`` record of the
ledger, and no word is read. A ledger without the record (mode ``off``, a reply without fields)
earns nothing, so a caller that needs polarity names the closed reason
``negation_scope_unproven``. Caller-typed tags, keys, JSON and XML grant no model authority.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Collection, Mapping, Sequence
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
IMAGE_REFERENCE: Final = "image_reference"
NOT_PLAIN_NOUN_PHRASE: Final = "not_plain_noun_phrase"
NO_PLANNER_ITEM: Final = "no_planner_item"
# Protocol-bound reason of a decision that rests on the caller's own tags, keys or JSON alone.
TYPED_BY_STRUCTURE: Final = "typed_by_structure"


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
    one fully checked affirmative item has exactly the requirement's source span, no denied
    item has that span and one listed planner identity produced the reply. No word is read, so a
    segment that mixes a wanted and a denied entity keeps the wanted one. The reader is assumed
    to affirm here; a caller that needs the second reader applies its verdict itself. A ledger
    without the record (``off``), or a prompt that does not segment, yields no decision, so
    nothing is admitted and the cause is the closed reason ``negation_scope_unproven``.
    """

    fields = planner_settings.language_fields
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


def model_negative_scope(
    ledger: RequirementLedger, original: PromptEnvelope, *, require_complete: bool = True
) -> frozenset[str] | None:
    """Bind each model polarity to that requirement's exact source evidence.

    An overlapping exclusion or a dependency never changes another item's polarity.
    Absence, disagreement or an unbound model declaration leaves scope unverified.
    Frozen reuse can ask for proven exclusions even when the overall scope is unknown.
    """

    if ledger.original_prompt_sha256 != original.sha256:
        return None
    if ledger.language_fields is None:
        return None if require_complete else frozenset()
    negative = set(ledger.negative_carrier_ids())
    raw = original.raw_content
    for requirement in ledger.requirements:
        source = requirement.source
        start, end = source.start, source.end
        if (
            source.prompt_sha256 != original.sha256
            or start is None
            or end is None
            or not 0 <= start < end <= len(raw)
            or unicodedata.normalize("NFC", raw[start:end])
            != unicodedata.normalize("NFC", source.excerpt)
        ):
            if require_complete:
                return None
            continue
        hits = overlapping_items(ledger, requirement)
        polarities = {item.polarity for item in hits if item.status == "ok"}
        if require_complete and (
            not hits or any(item.status != "ok" for item in hits) or len(polarities) != 1
        ):
            return None
        if "negative" in polarities:
            negative.add(requirement.id)
        elif require_complete and polarities != {"affirmative"}:
            return None
    return frozenset(negative)


def requirement_polarity_scope(
    ledger: RequirementLedger, original: PromptEnvelope
) -> tuple[frozenset[str], frozenset[str]] | None:
    """``(negative, unproven)`` requirement ids, each decided by that requirement's own items.

    C11 (R-261, decision 538): one unproven requirement no longer unproves the whole prompt; it
    is unproven itself and its neighbours (``unproven_neighbourhood``) are withheld. A
    requirement is unproven when its source evidence does not bind, it has no exact-span item,
    any such item is not ``ok`` or their polarities disagree or are not stated. Any ``ok``
    negative item still makes it negative (fail closed: a requirement can be both). ``None``
    only when nothing binds at all: the ledger is for another prompt or carries no record.
    """

    if ledger.original_prompt_sha256 != original.sha256 or ledger.language_fields is None:
        return None
    negative = set(ledger.negative_carrier_ids())
    unproven: set[str] = set()
    raw = original.raw_content
    for requirement in ledger.requirements:
        source = requirement.source
        start, end = source.start, source.end
        if (
            source.prompt_sha256 != original.sha256
            or start is None
            or end is None
            or not 0 <= start < end <= len(raw)
            or unicodedata.normalize("NFC", raw[start:end])
            != unicodedata.normalize("NFC", source.excerpt)
        ):
            unproven.add(requirement.id)
            continue
        hits = overlapping_items(ledger, requirement)
        polarities = {item.polarity for item in hits if item.status == "ok"}
        if "negative" in polarities:
            negative.add(requirement.id)
        if (
            not hits
            or any(item.status != "ok" for item in hits)
            or polarities not in ({"affirmative"}, {"negative"})
        ):
            unproven.add(requirement.id)
    return frozenset(negative), frozenset(unproven)


def unproven_neighbourhood(
    entity: LedgerRequirement,
    requirements: Sequence[LedgerRequirement],
    unproven: Collection[str],
) -> bool:
    """The entity, a requirement it depends on or one that depends on it is unproven.

    Fail closed: an unproven ATTRIBUTE or COUNT of the entity may deny or zero it, so the
    entity is withheld rather than queried without it (the pre-mortem's ATK-NEG-01, ATK-AUTH-01).
    """

    if entity.id in unproven or any(item in unproven for item in entity.depends_on):
        return True
    return any(item.id in unproven and entity.id in item.depends_on for item in requirements)


def checked_item_ok(decision: AuthorityDecision | None) -> bool:
    """The requirement earned affirmative authority from a checked planner item itself.

    The caller's own typing (``TYPED_BY_STRUCTURE``) proves what a value is declared to be, not
    what its text says, so it never satisfies a caller without a second reader.
    """

    return polarity_ok(decision) and decision is not None and decision.reason != TYPED_BY_STRUCTURE


def overlapping_items(
    ledger: RequirementLedger, entity: LedgerRequirement
) -> list[LanguageItemRecord]:
    """The located planner items with the ENTITY's exact source span."""

    record = ledger.language_fields
    start, end = entity.source.start, entity.source.end
    if record is None or start is None or end is None:
        return []
    return [
        item
        for item in record.items
        if item.start is not None
        and item.end is not None
        and item.start == start
        and item.end == end
    ]


def planner_item_refusal(ledger: RequirementLedger, entity: LedgerRequirement) -> str | None:
    """Why an exact-bound planner item denies ``entity`` a plain thing name, or ``None``.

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
    "TYPED_BY_STRUCTURE",
    "checked_item_ok",
    "model_negative_scope",
    "overlapping_items",
    "planner_item_refusal",
    "polarity_decisions",
    "polarity_ok",
    "requirement_polarity_scope",
    "typed_by_structure",
    "unproven_neighbourhood",
    "user_span_refusal",
]
