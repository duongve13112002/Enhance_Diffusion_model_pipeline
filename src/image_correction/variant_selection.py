"""Which variant of a keyword's approved references is sent (decision 357; R3 batch E1).

A keyword such as "bánh bột lọc" can have approved references of several variants (a leaf-wrapped
one and a bare one). Each reference may carry a curator-confirmed ``variant_tag``. The selector is
a pure function of the ranked candidates, the original prompt and the texts the prompt denies:

1. A variant the prompt denies is excluded. The words that tell a variant from the others are its
   tokens that are not shared by every variant; a variant is denied when one of them lies inside a
   denied text of the ledger. When the denied scope cannot be proven (``denied`` is ``None``) and
   the prompt uses a variant word at all, no variant can be chosen (fail closed).
2. A variant the prompt names (all of its distinguishing words occur in the prompt) wins.
3. Otherwise the variant with the most approved references wins.
4. Equal counts follow the profile's tie rule: ``highest_ranked`` takes the variant of the
   best-ranked reference, ``drop_keyword`` sends nothing for the keyword.

References without a tag make no variant claim and are kept; every kept tagged reference shares
one tag. Nothing here reads a model, a store or the network.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final, Literal

from image_correction.word_boundaries import fold_text, word_tokens

TieRule = Literal["highest_ranked", "drop_keyword"]
VariantReason = Literal[
    "no_variants",
    "named",
    "most_references",
    "only_remaining",
    "tie_highest_ranked",
    "tie_dropped",
    "negation_unproven",
    "all_negated",
]
# Protocol-bound: the reasons after which no reference of the keyword is sent.
AMBIGUOUS_REASONS: Final = frozenset({"tie_dropped", "negation_unproven", "all_negated"})


@dataclass(frozen=True, slots=True)
class VariantDecision:
    """The outcome for one keyword: why, which tag, and which record ids stay."""

    reason: VariantReason
    chosen: str | None
    keep: frozenset[str]
    tags: tuple[str, ...]

    @property
    def ambiguous(self) -> bool:
        return self.reason in AMBIGUOUS_REASONS

    def document(self) -> dict[str, object]:
        """The payload-free job-record row (the tag text is curator data, kept verbatim)."""

        return {
            "reason": self.reason,
            "chosen": self.chosen,
            "tags": list(self.tags),
            "kept": len(self.keep),
        }


def tag_key(tag: str) -> str:
    """The comparison form of a tag: NFC, case-folded, single-spaced."""

    return " ".join(fold_text(tag).split())


def select_variant(
    candidates: Sequence[tuple[str, str | None]],
    *,
    prompt: str,
    denied: Sequence[str] | None,
    tie_rule: TieRule,
) -> VariantDecision:
    """Choose the variant of one keyword; ``candidates`` are ``(record_id, tag)`` in rank order."""

    keys: dict[str, str] = {}
    for _record_id, tag in candidates:
        if tag is not None:
            keys.setdefault(tag_key(tag), tag)
    everything = frozenset(record_id for record_id, _tag in candidates)
    untagged = frozenset(record_id for record_id, tag in candidates if tag is None)
    denied_words = frozenset(word for text in denied or () for word in word_tokens(text))
    if len(keys) == 1 and denied is not None:
        # One tag is still a claim: a tag the prompt denies is excluded (decision 357), so the
        # tagged references go and the untagged ones, which make no claim, stay.
        (only,) = keys
        if frozenset(word_tokens(only)) & denied_words:
            if untagged:
                return VariantDecision("only_remaining", None, untagged, tuple(keys.values()))
            return VariantDecision("all_negated", None, frozenset(), tuple(keys.values()))
    if len(keys) < 2:
        return VariantDecision("no_variants", None, everything, tuple(keys.values()))
    tags = tuple(keys.values())
    tokens = {key: frozenset(word_tokens(key)) for key in keys}
    common = frozenset.intersection(*tokens.values())
    distinct = {key: tokens[key] - common for key in keys}
    in_prompt = frozenset(word_tokens(prompt))
    if denied is None and any(words & in_prompt for words in distinct.values()):
        return VariantDecision("negation_unproven", None, frozenset(), tags)
    remaining = [key for key in keys if not distinct[key] & denied_words]
    if not remaining:
        return VariantDecision("all_negated", None, frozenset(), tags)
    named = [key for key in remaining if distinct[key] and distinct[key] <= in_prompt]
    pool = named or remaining
    counts = dict.fromkeys(pool, 0)
    first_rank: dict[str, int] = {}
    for rank, (_record_id, tag) in enumerate(candidates):
        if tag is not None and (key := tag_key(tag)) in counts:
            counts[key] += 1
            first_rank.setdefault(key, rank)
    best = max(counts.values())
    leaders = [key for key in pool if counts[key] == best]
    if len(leaders) == 1:
        winner = leaders[0]
        reason: VariantReason = "most_references"
        if len(pool) == 1:
            reason = "named" if named else "only_remaining"
    elif tie_rule == "highest_ranked":
        reason, winner = "tie_highest_ranked", min(leaders, key=lambda key: first_rank[key])
    else:
        return VariantDecision("tie_dropped", None, frozenset(), tags)
    kept = untagged | {
        record_id for record_id, tag in candidates if tag is not None and tag_key(tag) == winner
    }
    return VariantDecision(reason, keys[winner], frozenset(kept), tags)


def decisions_document(decisions: Mapping[str, VariantDecision]) -> dict[str, object]:
    """The job-record block: one row per keyword that had variants to choose from."""

    return {
        keyword_id: decision.document()
        for keyword_id, decision in sorted(decisions.items())
        if decision.reason != "no_variants"
    }


__all__ = [
    "AMBIGUOUS_REASONS",
    "TieRule",
    "VariantDecision",
    "VariantReason",
    "decisions_document",
    "select_variant",
    "tag_key",
]
