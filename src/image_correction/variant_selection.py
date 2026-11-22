"""Execute a model's entity-bound reference-variant choice (decisions 628-631)."""

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from .word_boundaries import unique_quote_span

TieRule = Literal["highest_ranked", "drop_keyword"]
VariantReason = Literal[
    "no_variants",
    "named",
    "most_references",
    "only_remaining",
    "tie_highest_ranked",
    "tie_dropped",
    "all_negated",
    "model_reading_unavailable",
    "model_binding_invalid",
]
AMBIGUOUS_REASONS: Final = frozenset(
    {"tie_dropped", "all_negated", "model_reading_unavailable", "model_binding_invalid"}
)


@dataclass(frozen=True, slots=True)
class VariantReading:
    """An explicit model choice. Quotes are evidence, never parsed for variant words."""

    entity_quote: str
    status: Literal["selected", "unspecified", "unknown"]
    selected_tag: str | None
    excluded_tags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class VariantDecision:
    reason: VariantReason
    chosen: str | None
    keep: frozenset[str]
    tags: tuple[str, ...]

    @property
    def ambiguous(self) -> bool:
        return self.reason in AMBIGUOUS_REASONS

    def document(self) -> dict[str, object]:
        return {
            "reason": self.reason,
            "chosen": self.chosen,
            "tags": list(self.tags),
            "kept": len(self.keep),
        }


def tag_key(tag: str) -> str:
    """Exact NFC identity of curator metadata; no linguistic equivalence is inferred."""

    return unicodedata.normalize("NFC", tag)


def select_variant(
    candidates: Sequence[tuple[str, str | None]],
    *,
    prompt: str,
    reading: VariantReading | None,
    tie_rule: TieRule,
) -> VariantDecision:
    """Select only from model-authorized tags; missing evidence cannot imply no preference."""

    if tie_rule not in ("highest_ranked", "drop_keyword"):
        raise ValueError("unknown configured variant tie rule")
    keys = {tag_key(tag): tag for _, tag in candidates if tag is not None}
    tags = tuple(keys.values())
    untagged = frozenset(record for record, tag in candidates if tag is None)
    if not keys:
        return VariantDecision("no_variants", None, untagged, ())
    if reading is None or reading.status == "unknown":
        return VariantDecision("model_reading_unavailable", None, frozenset(), tags)
    quote = unicodedata.normalize("NFC", reading.entity_quote)
    if unique_quote_span(prompt, quote) is None:
        return VariantDecision("model_binding_invalid", None, frozenset(), tags)
    excluded = {tag_key(tag) for tag in reading.excluded_tags}
    if not excluded <= keys.keys():
        return VariantDecision("model_binding_invalid", None, frozenset(), tags)
    remaining = [key for key in keys if key not in excluded]
    if reading.status == "selected":
        chosen = None if reading.selected_tag is None else tag_key(reading.selected_tag)
        if chosen is None or chosen not in remaining:
            return VariantDecision("model_binding_invalid", None, frozenset(), tags)
        remaining = [chosen]
    elif reading.status != "unspecified" or reading.selected_tag is not None:
        return VariantDecision("model_binding_invalid", None, frozenset(), tags)
    if not remaining:
        return VariantDecision("all_negated", None, frozenset(), tags)
    # Ranking is a configured allocation policy only after the model explicitly says
    # unspecified. It never decides what the user meant or replaces an absent reading.
    counts = dict.fromkeys(remaining, 0)
    first_rank: dict[str, int] = {}
    for rank, (_, tag) in enumerate(candidates):
        if tag is not None and (key := tag_key(tag)) in counts:
            counts[key] += 1
            first_rank.setdefault(key, rank)
    leaders = [key for key in remaining if counts[key] == max(counts.values())]
    if len(leaders) > 1 and tie_rule == "drop_keyword":
        return VariantDecision("tie_dropped", None, frozenset(), tags)
    winner = min(leaders, key=lambda key: first_rank[key])
    reason: VariantReason = (
        "named"
        if reading.status == "selected"
        else "tie_highest_ranked"
        if len(leaders) > 1
        else "most_references"
    )
    kept = untagged | {
        record for record, tag in candidates if tag is not None and tag_key(tag) == winner
    }
    return VariantDecision(reason, keys[winner], frozenset(kept), tags)


def decisions_document(decisions: Mapping[str, VariantDecision]) -> dict[str, object]:
    return {
        key: decision.document()
        for key, decision in sorted(decisions.items())
        if decision.reason != "no_variants"
    }


__all__ = [
    "AMBIGUOUS_REASONS",
    "TieRule",
    "VariantDecision",
    "VariantReading",
    "VariantReason",
    "decisions_document",
    "select_variant",
    "tag_key",
]
