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
4. Every planner segment holding its span or one of its query attribute spans is proven
   negation-free in a supported language (``auto_reference_negation``, T4); otherwise
   ``negation_scope_unproven``, which caps the job.
5. Its query (its own prompt span plus the spans of its affirmative ATTRIBUTE
   dependents, merged in source order) normalizes under the knowledge contract, stays
   within the contract's query bound and uses one letter-script family.

Stated attributes and facets (T2, decision 157 Q1): the normalized spans of those
affirmative ATTRIBUTE dependents are the keyword's stated attributes, which the audit
and identity judgement compare the reference against. A dependent whose span reads
``name: value`` or ``name=value`` with an A2 facet name is also sent as that facet; two
different values for one facet name make the query unsupported. Every facet name not
stated is unconstrained. Only the original prompt is read; the enhanced prompt never
creates a keyword (decision D6).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Literal

from image_correction.audit_plan import AuditPlan, EditOperationKind, RequirementKind
from image_correction.auto_reference_evidence import (
    MAX_STATED_ITEMS,
    MAX_STATED_TEXT_CHARACTERS,
    AutoExcludedRequirement,
)
from image_correction.auto_reference_negation import clause_negation_proven
from image_correction.config import (
    KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS,
    RequirementPlannerSettings,
)
from image_correction.knowledge_auto_bundles import (
    AUTO_FACET_NAMES,
    AutoBundleError,
    letter_script_families,
    normalize_ingress_text,
)
from image_correction.observation_audit import trusted_count
from image_correction.prompt_segments import PromptSegmentationError
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import (
    LedgerRequirement,
    RequirementLedger,
    planner_segments,
)
from image_correction.reviewed_ledger import ReviewedLedgerError, reviewed_negative_scope

KeywordStatus = Literal["request", "query_unsupported", "keyword_limit_exceeded"]
Exclusion = Literal["negated", "removed", "count_zero", "count_unproven", "negation_scope_unproven"]
# Protocol-bound: a facet statement is "name: value" or "name=value" in one span; the
# name uses the A2 facet-name alphabet (spaces and hyphens read as underscores).
_FACET_STATEMENT = re.compile(r"^\s*([A-Za-z][A-Za-z _-]{0,63}?)\s*[:=]\s*(\S(?:.*\S)?)\s*$")


@dataclass(frozen=True, slots=True)
class KeywordCandidate:
    """One affirmative ENTITY keyword; only ``request`` ones are sent to retrieval."""

    keyword_id: str
    requirement_id: str
    query: str
    status: KeywordStatus
    # Normalized affirmative ATTRIBUTE spans (T2) and the A2 facets among them, sorted.
    stated_attributes: tuple[str, ...] = ()
    facets: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class KeywordExtraction:
    candidates: tuple[KeywordCandidate, ...]
    excluded: tuple[AutoExcludedRequirement, ...]
    # Set when no keyword may be emitted because the negative scope is unproven.
    failure: str | None = None

    @property
    def requested(self) -> tuple[KeywordCandidate, ...]:
        return tuple(item for item in self.candidates if item.status == "request")


@dataclass(frozen=True, slots=True)
class _Query:
    text: str
    supported: bool
    spans: tuple[tuple[int, int], ...]
    stated_attributes: tuple[str, ...] = ()
    facets: tuple[tuple[str, str], ...] = ()


def extract_reference_keywords(
    ledger: RequirementLedger,
    plan: AuditPlan | None,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
    max_keywords: int,
    removed_requirement_ids: Collection[str] = (),
) -> KeywordExtraction:
    """Return the affirmative ENTITY keywords of ``ledger`` in ledger order.

    The plan contributes only its reviewed REMOVE edits; generation has no plan and
    passes ``None`` with the (normally empty) ``removed_requirement_ids``, which are
    always added to the plan's removals.
    """

    if type(max_keywords) is not int or max_keywords < 1:
        raise ValueError("max_keywords must be a positive integer")
    if isinstance(removed_requirement_ids, (str, bytes)):
        # A bare string would otherwise be read as a set of one-character identifiers.
        raise TypeError("removed_requirement_ids must be a collection of identifiers")
    entities = [item for item in ledger.requirements if item.kind is RequirementKind.ENTITY]
    try:
        negative = reviewed_negative_scope(ledger, original=original, settings=planner_settings)
        segments = planner_segments(
            original, max_atomic_excerpt_units=planner_settings.max_atomic_excerpt_units
        )
    except (ReviewedLedgerError, PromptSegmentationError):
        return KeywordExtraction(candidates=(), excluded=(), failure="negation_scope_unproven")
    removed = {
        requirement_id
        for edit in (() if plan is None else plan.edits)
        if edit.operation is EditOperationKind.REMOVE
        for requirement_id in edit.requirement_ids
    } | set(removed_requirement_ids)
    affirmative_spans = tuple(
        (item.source.start, item.source.end)
        for item in ledger.requirements
        if item.id not in negative
        and item.source.start is not None
        and item.source.end is not None
        and item.source.prompt_sha256 == original.sha256
    )
    segment_bounds = tuple((item.start, item.end) for item in segments)
    excluded: list[AutoExcludedRequirement] = []
    candidates: list[KeywordCandidate] = []
    for entity in entities:
        reason = _exclusion(entity, ledger.requirements, negative=negative, removed=removed)
        query = _query(entity, ledger.requirements, original, negative)
        # A keyword without trusted spans is never requested (query_unsupported below);
        # one with spans is emitted only when every clause holding them is proven.
        if (
            reason is None
            and query.spans
            and not _clauses_proven(
                original.raw_content, query.spans, segment_bounds, affirmative_spans
            )
        ):
            reason = "negation_scope_unproven"
        if reason is not None:
            excluded.append(AutoExcludedRequirement(requirement_id=entity.id, reason=reason))
            continue
        keyword_id = f"K{len(candidates) + 1}"
        status: KeywordStatus = "request" if query.supported else "query_unsupported"
        if status == "request" and sum(item.status == "request" for item in candidates) >= (
            max_keywords
        ):
            status = "keyword_limit_exceeded"
        candidates.append(
            KeywordCandidate(
                keyword_id=keyword_id,
                requirement_id=entity.id,
                query=query.text,
                status=status,
                stated_attributes=query.stated_attributes,
                facets=query.facets,
            )
        )
    return KeywordExtraction(candidates=tuple(candidates), excluded=tuple(excluded))


def _exclusion(
    entity: LedgerRequirement,
    requirements: Sequence[LedgerRequirement],
    *,
    negative: frozenset[str],
    removed: set[str],
) -> Exclusion | None:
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


def _clauses_proven(
    raw: str,
    spans: tuple[tuple[int, int], ...],
    segments: tuple[tuple[int, int], ...],
    affirmative: tuple[tuple[int, int], ...],
) -> bool:
    """Prove every segment holding one of ``spans`` negation-free (T4); no span, no proof."""

    if not spans:
        return False
    for start, end in spans:
        holding = [bounds for bounds in segments if bounds[0] <= start and end <= bounds[1]]
        if not holding:
            return False
        for low, high in holding:
            local = tuple(
                (max(span_start, low) - low, min(span_end, high) - low)
                for span_start, span_end in affirmative
                if span_start < high and low < span_end
            )
            if not clause_negation_proven(raw[low:high], local):
                return False
    return True


def _query(
    entity: LedgerRequirement,
    requirements: Sequence[LedgerRequirement],
    original: PromptEnvelope,
    negative: frozenset[str],
) -> _Query:
    """Merge the entity span and its affirmative attribute spans in source order."""

    fallback = " ".join(entity.text.split())[:KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS] or "?"
    # The negative scope is closed over dependents, so an attribute of a negated object
    # is itself in scope; an attribute that depends on any negated requirement is left out.
    attributes = [
        item
        for item in requirements
        if item.kind is RequirementKind.ATTRIBUTE
        and entity.id in item.depends_on
        and item.id not in negative
        and not negative.intersection(item.depends_on)
    ]
    spans: list[tuple[int, int]] = []
    for item in (entity, *attributes):
        start, end = item.source.start, item.source.end
        if (
            start is None
            or end is None
            or item.source.prompt_sha256 != original.sha256
            or original.raw_content[start:end] != item.source.excerpt
        ):
            return _Query(fallback, False, ())
        spans.append((start, end))
    bound = tuple(spans)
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
        return _Query(fallback, False, bound)
    if len(query) > KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS:
        return _Query(fallback, False, bound)
    stated = _stated(original, attributes)
    if stated is None or len(letter_script_families(query)) > 1:
        return _Query(query, False, bound)
    texts, facets = stated
    return _Query(query, True, bound, texts, facets)


def _stated(
    original: PromptEnvelope, attributes: Sequence[LedgerRequirement]
) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...]] | None:
    """Normalized attribute texts and A2 facets; None when any cannot be stated exactly."""

    texts: list[str] = []
    facets: dict[str, str] = {}
    for item in sorted(attributes, key=lambda value: (value.source.start or 0, value.id)):
        excerpt = item.source.excerpt
        try:
            text = normalize_ingress_text(excerpt, field="facet")
        except AutoBundleError:
            return None
        if len(text) > MAX_STATED_TEXT_CHARACTERS or len(letter_script_families(text)) > 1:
            return None
        if text not in texts:
            texts.append(text)
        statement = _FACET_STATEMENT.fullmatch(excerpt)
        if statement is None:
            continue
        name = re.sub(r"[ -]+", "_", statement.group(1).strip()).casefold()
        if name not in AUTO_FACET_NAMES:
            continue
        try:
            value = normalize_ingress_text(statement.group(2), field="facet")
        except AutoBundleError:
            return None
        if len(value) > MAX_STATED_TEXT_CHARACTERS or len(letter_script_families(value)) > 1:
            return None
        if facets.get(name, value) != value:
            # Two different values for one facet are a stated contradiction.
            return None
        facets[name] = value
    if len(texts) > MAX_STATED_ITEMS:
        return None
    return tuple(texts), tuple(sorted(facets.items()))


__all__ = ["KeywordCandidate", "KeywordExtraction", "extract_reference_keywords"]
