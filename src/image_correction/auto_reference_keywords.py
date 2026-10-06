"""Reference keywords from the trusted requirement ledger (R3-A3, design section 3).

Fail-closed invariant I2 (an allowlist, not a denylist): a keyword is emitted only for
an ENTITY requirement that passes every positive test below. Anything else yields no
keyword, and the reason is recorded.

1. The ledger's application-computed negative scope (``reviewed_negative_scope``: the
   closed negation lexicon over the raw prompt segment, every NEGATIVE requirement, its
   targets, overlapping spans and every dependent) does not contain it. If that scope
   cannot be proven, no keyword is emitted at all.
2. No reviewed REMOVE edit names it.
3. Every COUNT requirement that depends on it has a trusted exact count of at least one;
   zero is ``count_zero`` and an unproven count is ``count_unproven``.
4. Its query (its own prompt span plus the spans of its affirmative ATTRIBUTE
   dependents, merged in source order) normalizes under the knowledge contract, stays
   within the contract's query bound and uses one letter-script family.

Only the original prompt is read. The enhanced prompt never creates a keyword
(decision D6), and no facet is stated, so every facet is unconstrained (decision 157 Q1;
named limit L2).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from image_correction.audit_plan import AuditPlan, EditOperationKind, RequirementKind
from image_correction.auto_reference_evidence import AutoExcludedRequirement
from image_correction.config import (
    KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS,
    RequirementPlannerSettings,
)
from image_correction.knowledge_auto_bundles import (
    AutoBundleError,
    letter_script_families,
    normalize_ingress_text,
)
from image_correction.observation_audit import trusted_count
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import LedgerRequirement, RequirementLedger
from image_correction.reviewed_ledger import ReviewedLedgerError, reviewed_negative_scope

KeywordStatus = Literal["request", "query_unsupported", "keyword_limit_exceeded"]


@dataclass(frozen=True, slots=True)
class KeywordCandidate:
    """One affirmative ENTITY keyword; only ``request`` ones are sent to retrieval."""

    keyword_id: str
    requirement_id: str
    query: str
    status: KeywordStatus


@dataclass(frozen=True, slots=True)
class KeywordExtraction:
    candidates: tuple[KeywordCandidate, ...]
    excluded: tuple[AutoExcludedRequirement, ...]
    # Set when no keyword may be emitted because the negative scope is unproven.
    failure: str | None = None

    @property
    def requested(self) -> tuple[KeywordCandidate, ...]:
        return tuple(item for item in self.candidates if item.status == "request")


def extract_reference_keywords(
    ledger: RequirementLedger,
    plan: AuditPlan,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
    max_keywords: int,
) -> KeywordExtraction:
    """Return the affirmative ENTITY keywords of ``ledger`` in ledger order."""

    if type(max_keywords) is not int or max_keywords < 1:
        raise ValueError("max_keywords must be a positive integer")
    entities = [item for item in ledger.requirements if item.kind is RequirementKind.ENTITY]
    try:
        negative = reviewed_negative_scope(ledger, original=original, settings=planner_settings)
    except ReviewedLedgerError:
        return KeywordExtraction(candidates=(), excluded=(), failure="negation_scope_unproven")
    removed = {
        requirement_id
        for edit in plan.edits
        if edit.operation is EditOperationKind.REMOVE
        for requirement_id in edit.requirement_ids
    }
    excluded: list[AutoExcludedRequirement] = []
    candidates: list[KeywordCandidate] = []
    for entity in entities:
        reason = _exclusion(entity, ledger.requirements, negative=negative, removed=removed)
        if reason is not None:
            excluded.append(AutoExcludedRequirement(requirement_id=entity.id, reason=reason))
            continue
        keyword_id = f"K{len(candidates) + 1}"
        query, supported = _query(entity, ledger.requirements, original, negative)
        status: KeywordStatus = "request" if supported else "query_unsupported"
        if status == "request" and sum(item.status == "request" for item in candidates) >= (
            max_keywords
        ):
            status = "keyword_limit_exceeded"
        candidates.append(
            KeywordCandidate(
                keyword_id=keyword_id, requirement_id=entity.id, query=query, status=status
            )
        )
    return KeywordExtraction(candidates=tuple(candidates), excluded=tuple(excluded))


def _exclusion(
    entity: LedgerRequirement,
    requirements: Sequence[LedgerRequirement],
    *,
    negative: frozenset[str],
    removed: set[str],
) -> Literal["negated", "removed", "count_zero", "count_unproven"] | None:
    if entity.id in negative:
        return "negated"
    if entity.id in removed:
        return "removed"
    for item in requirements:
        if item.kind is not RequirementKind.COUNT or entity.id not in item.depends_on:
            continue
        count = trusted_count(item.text, entity.text)
        if count is None:
            return "count_unproven"
        if count < 1:
            return "count_zero"
    return None


def _query(
    entity: LedgerRequirement,
    requirements: Sequence[LedgerRequirement],
    original: PromptEnvelope,
    negative: frozenset[str],
) -> tuple[str, bool]:
    """Merge the entity span and its affirmative attribute spans in source order."""

    fallback = " ".join(entity.text.split())[:KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS] or "?"
    # The negative scope is closed over dependents, so an attribute of a negated object
    # is itself in scope; an attribute that depends on any negated requirement is left out.
    parts = [entity]
    parts.extend(
        item
        for item in requirements
        if item.kind is RequirementKind.ATTRIBUTE
        and entity.id in item.depends_on
        and item.id not in negative
        and not negative.intersection(item.depends_on)
    )
    spans: list[tuple[int, int]] = []
    for item in parts:
        start, end = item.source.start, item.source.end
        if (
            start is None
            or end is None
            or item.source.prompt_sha256 != original.sha256
            or original.raw_content[start:end] != item.source.excerpt
        ):
            return fallback, False
        spans.append((start, end))
    merged: list[list[int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    raw = " ".join(original.raw_content[start:end] for start, end in merged)
    try:
        query = normalize_ingress_text(raw, field="keyword")
    except AutoBundleError:
        return fallback, False
    if len(query) > KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS:
        return fallback, False
    if len(letter_script_families(query)) > 1:
        return query, False
    return query, True


__all__ = ["KeywordCandidate", "KeywordExtraction", "extract_reference_keywords"]
