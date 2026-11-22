"""Authority over a retrieved concept after the merged call (T-LANG-MODEL-FIRST, G5g).

The concept route is negation-blind (``concept-retrieval-v2``): it retrieves a concept whether the
prompt asks for it or rules it out. This module is the client-side rule that stops a negated
concept, and it holds no word list: the only reader of the prompt's meaning is the planner's
checked ``LanguageFieldsRecord`` (per-item model-stated ``polarity`` and span, G5e) next to the
merged call's own per-concept verdict.

Fail-closed invariant (an allowlist): a concept may act only when the merged call kept it AND the
ledger does not contradict it. The ledger half is decided here, per concept:

1. A concept with mention spans is ``ledger_negative`` when a span overlaps an item that is not a
   fully checked affirmative one (negative, mixed, unknown, refused, or one the record could not
   read), or when an item without a span is not affirmative (it could deny anything). A concept
   with spans and no record is left to the merged call (one reader, never a pass on its own).
2. A concept without a usable span (``whole_only``, ``restored_only``, or a span whose offsets
   cannot be proven to be offsets of the original prompt) is ``structural_failed`` unless a record
   exists and every item of it is a located, fully checked affirmative one. This is the same
   fail-closed meaning as the whole-prompt check it replaces.

The output is a rule net (``merged_vlm_references``): a rule-excluded concept is dropped whatever
the merged call said.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from image_correction.requirement_ledger import LanguageItemRecord, RequirementLedger

# Protocol-bound closed rule codes (``merged_concept_evidence.RULE_REASONS``).
LEDGER_NEGATIVE = "ledger_negative"
STRUCTURAL_FAILED = "structural_failed"


@dataclass(frozen=True, slots=True)
class ConceptMention:
    """What the route said about where a concept sits in the original prompt.

    ``spans`` are half-open offsets of the prompt the route read; ``frame_exact`` says those are
    also offsets of the raw original prompt (normalisation changed nothing), the frame the ledger's
    item spans use.
    """

    spans: tuple[tuple[int, int], ...]
    frame_exact: bool


def item_is_positive(item: LanguageItemRecord) -> bool:
    """A fully checked item whose model-stated polarity is affirmative."""

    return item.status == "ok" and not item.reasons and item.polarity == "affirmative"


def _located(item: LanguageItemRecord) -> bool:
    return item.start is not None and item.end is not None


def concept_rule_net(
    ledger: RequirementLedger, concepts: Mapping[str, ConceptMention]
) -> dict[str, str]:
    """The rule reason of each concept the ledger does not allow (a concept absent is allowed)."""

    record = ledger.language_fields
    items: Sequence[LanguageItemRecord] = () if record is None else record.items
    denied = [
        (item.start, item.end)
        for item in items
        if not item_is_positive(item) and item.start is not None and item.end is not None
    ]
    denied_anywhere = any(not item_is_positive(item) and not _located(item) for item in items)
    all_positive = bool(items) and all(_located(item) and item_is_positive(item) for item in items)
    net: dict[str, str] = {}
    for concept_id, mention in concepts.items():
        if mention.spans and mention.frame_exact:
            if record is None:
                continue
            if denied_anywhere or any(
                low < end and start < high
                for start, end in mention.spans
                for low, high in denied
                if low is not None and high is not None
            ):
                net[concept_id] = LEDGER_NEGATIVE
        elif not all_positive:
            net[concept_id] = STRUCTURAL_FAILED
    return net


def proven_positive_requirements(ledger: RequirementLedger) -> frozenset[str]:
    """The requirements the ledger's checked record proves the prompt asks for (no word read).

    A requirement is proven when it has exact offsets, at least one located item overlaps them,
    every overlapping item is a fully checked affirmative one and no item without a span is
    non-affirmative (it could deny anything). A ledger without the record proves nothing.
    """

    record = ledger.language_fields
    if record is None:
        return frozenset()
    if any(not item_is_positive(item) and not _located(item) for item in record.items):
        return frozenset()
    located = [item for item in record.items if item.start is not None and item.end is not None]
    proven: set[str] = set()
    for requirement in ledger.requirements:
        start, end = requirement.source.start, requirement.source.end
        if start is None or end is None:
            continue
        hits = [
            item
            for item in located
            if item.start is not None
            and item.end is not None
            and item.start < end
            and start < item.end
        ]
        if hits and all(item_is_positive(item) for item in hits):
            proven.add(requirement.id)
    return frozenset(proven)


__all__ = [
    "LEDGER_NEGATIVE",
    "STRUCTURAL_FAILED",
    "ConceptMention",
    "concept_rule_net",
    "item_is_positive",
    "proven_positive_requirements",
]
