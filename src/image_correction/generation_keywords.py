"""Open-vocabulary generation keywords from a trusted ledger (R3-VOCAB-WIDEN, decision 235).

User flow: "prompt → top-k keywords → top-m reference images per keyword". The trusted
requirement ledger is the authority for what an entity is; ``generation_keyword_gate`` is
a second, deterministic surface gate. A keyword is requested only when ALL of these hold
(an allowlist; anything else is refused or excluded with its reason):

1. Ledger trust: the ledger is COMPLETE and TRUSTED; otherwise ``ledger_untrusted``.
2. Kind and scope: the requirement is an ENTITY outside the reviewed negative scope and
   outside every dependency path from a NEGATIVE requirement (followed transitively, then
   closed over dependents), with no zero or unproven COUNT (``negated``, ``count_zero``,
   ``count_unproven``).
3. Clause screening: every segment that holds its span or one of its attribute spans
   carries no denial cue of the gate's closed multilingual lists; otherwise
   ``negation_scope_unproven`` (a capped verification gap).
4. Surface gate: the query and its raw spans carry no denial cue (else
   ``negation_scope_unproven``) and pass every structural and reference rule of the gate
   (else ``query_unsupported``).
5. Bounds: the knowledge-contract normalization and bound, then the configured length.

The correction path keeps ``auto_reference_keywords`` and its closed vocabulary unchanged;
this module reuses that module's span merging and COUNT rule without editing it.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from image_correction.audit_plan import RequirementKind
from image_correction.auto_reference_evidence import AutoExcludedRequirement, ExclusionReason
from image_correction.auto_reference_keywords import (
    KeywordCandidate,
    KeywordExtraction,
    KeywordStatus,
    _exclusion,
    _query,
)
from image_correction.config import RequirementPlannerSettings
from image_correction.generation_keyword_gate import (
    DENIAL_REFUSALS,
    KeywordGate,
    denial_cue_spans,
    denial_refusal,
    keyword_refusal,
)
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.generation_references import LEDGER_UNTRUSTED
from image_correction.prompt_segments import PromptSegmentationError
from image_correction.prompts import PromptEnvelope, PromptFormat
from image_correction.requirement_ledger import (
    LedgerRequirement,
    RequirementLedger,
    planner_segments,
)
from image_correction.reviewed_ledger import ReviewedLedgerError, reviewed_negative_scope

# Protocol-bound exclusion and cap reason of an unproven negative scope.
NEGATION_SCOPE_UNPROVEN: Final[ExclusionReason] = "negation_scope_unproven"
# Safety-bound: characters ignored at the end of a segment when deciding whether a
# NEGATIVE span reaches it (the reviewed ledger strips the same set).
_SEGMENT_TAIL = " \t\r\n.!?"


def _negative_paths(requirements: Sequence[LedgerRequirement]) -> frozenset[str]:
    """Every NEGATIVE requirement and everything reachable from it along ``depends_on``."""

    by_id = {item.id: item for item in requirements}
    reached: set[str] = set()
    pending = [item.id for item in requirements if item.kind is RequirementKind.NEGATIVE]
    while pending:
        identifier = pending.pop()
        if identifier in reached:
            continue
        reached.add(identifier)
        found = by_id.get(identifier)
        if found is not None:
            pending.extend(found.depends_on)
    return frozenset(reached)


def _closed_over_dependents(
    requirements: Sequence[LedgerRequirement], scope: set[str]
) -> frozenset[str]:
    while True:
        expanded = scope | {item.id for item in requirements if scope.intersection(item.depends_on)}
        if expanded == scope:
            return frozenset(scope)
        scope = expanded


def generation_negative_scope(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
) -> frozenset[str]:
    """The reviewed negative scope plus every dependency path from a NEGATIVE requirement.

    Raises ``ReviewedLedgerError`` when the reviewed scope cannot be proven.
    """

    reviewed = reviewed_negative_scope(ledger, original=original, settings=planner_settings)
    scope = set(reviewed) | _negative_paths(ledger.requirements)
    return _closed_over_dependents(ledger.requirements, scope)


def _clauses_screened(
    raw: str, spans: tuple[tuple[int, int], ...], segments: tuple[tuple[int, int], ...]
) -> bool:
    """Every segment holding one of ``spans`` carries no denial cue; no span, no proof."""

    if not spans:
        return False
    for start, end in spans:
        holding = [bounds for bounds in segments if bounds[0] <= start and end <= bounds[1]]
        if not holding:
            return False
        if any(denial_cue_spans(raw[low:high]) for low, high in holding):
            return False
    return True


def extract_generation_keywords(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
    gate: KeywordGate,
    max_keywords: int,
) -> KeywordExtraction:
    """Return the admitted ENTITY keywords of a trusted generation ledger in ledger order."""

    if type(max_keywords) is not int or max_keywords < 1:
        raise ValueError("max_keywords must be a positive integer")
    if not isinstance(gate, KeywordGate):
        raise TypeError("gate must be a KeywordGate")
    if ledger.original_prompt_sha256 != original.sha256:
        raise ValueError("ledger is not bound to the prompt")
    if not is_trusted_generation_ledger(ledger):
        return KeywordExtraction(candidates=(), excluded=(), failure=LEDGER_UNTRUSTED)
    try:
        negative = generation_negative_scope(
            ledger, original=original, planner_settings=planner_settings
        )
        segments = planner_segments(
            original, max_atomic_excerpt_units=planner_settings.max_atomic_excerpt_units
        )
    except (ReviewedLedgerError, PromptSegmentationError):
        return KeywordExtraction(candidates=(), excluded=(), failure=NEGATION_SCOPE_UNPROVEN)
    segment_bounds = tuple((item.start, item.end) for item in segments)
    raw = original.raw_content
    excluded: list[AutoExcludedRequirement] = []
    candidates: list[KeywordCandidate] = []
    for entity in ledger.requirements:
        if entity.kind is not RequirementKind.ENTITY:
            continue
        reason = _exclusion(entity, ledger.requirements, negative=negative, removed=set())
        query = _query(entity, ledger.requirements, original, negative)
        raw_texts = tuple(raw[start:end] for start, end in query.spans) or (entity.text,)
        refusal: str | None = None
        if (
            reason is None
            and query.spans
            and not _clauses_screened(raw, query.spans, segment_bounds)
        ):
            reason = NEGATION_SCOPE_UNPROVEN
        if reason is None:
            refusal = keyword_refusal(raw_texts, query.text, gate)
            if refusal in DENIAL_REFUSALS:
                reason = NEGATION_SCOPE_UNPROVEN
        if reason is not None:
            excluded.append(AutoExcludedRequirement(requirement_id=entity.id, reason=reason))
            continue
        status: KeywordStatus = (
            "request" if query.supported and refusal is None else "query_unsupported"
        )
        if status == "request" and sum(item.status == "request" for item in candidates) >= (
            max_keywords
        ):
            status = "keyword_limit_exceeded"
        candidates.append(
            KeywordCandidate(
                keyword_id=f"K{len(candidates) + 1}",
                requirement_id=entity.id,
                query=query.text,
                status=status,
                stated_attributes=query.stated_attributes,
                facets=query.facets,
            )
        )
    return KeywordExtraction(candidates=tuple(candidates), excluded=tuple(excluded))


def _segment_end(raw: str, start: int, end: int) -> int:
    return start + len(raw[start:end].rstrip(_SEGMENT_TAIL))


def original_denied_texts(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
) -> tuple[str, ...] | None:
    """Texts of the requirements the ORIGINAL prompt denies (caller keywords may not name them).

    Denied are: every NEGATIVE requirement and its dependency paths; every requirement
    overlapping a NEGATIVE span; every requirement of the negative scope whose own text
    carries a denial cue. A segment holding a negative-scope requirement also denies all
    of its scope members unless the ledger accounts for every cue in it: the prompt is
    natural language and each located cue lies inside a NEGATIVE span that has a
    dependency and reaches the end of the segment (so "kitchen" in "a kitchen with no
    microwave" stays admissible, but a cue the planner left unbound, a cue that cannot be
    located or a structured prompt keeps the whole segment denied). ``None`` when the
    negative scope cannot be proven (the caller admits no extra then).
    """

    try:
        scope = generation_negative_scope(
            ledger, original=original, planner_settings=planner_settings
        )
        segments = planner_segments(
            original, max_atomic_excerpt_units=planner_settings.max_atomic_excerpt_units
        )
    except (ReviewedLedgerError, PromptSegmentationError):
        return None
    requirements = ledger.requirements
    spans: dict[str, tuple[int, int]] = {}
    for item in requirements:
        if item.source.start is None or item.source.end is None:
            return None
        spans[item.id] = (item.source.start, item.source.end)
    negatives = [item for item in requirements if item.kind is RequirementKind.NEGATIVE]
    negative_spans = [spans[item.id] for item in negatives]
    denied = set(_negative_paths(requirements))
    denied.update(
        identifier
        for identifier, (start, end) in spans.items()
        if any(start < high and low < end for low, high in negative_spans)
    )
    denied.update(
        item.id for item in requirements if item.id in scope and denial_refusal(item.text)
    )
    raw = original.raw_content
    prose = original.declared_format is PromptFormat.NATURAL_LANGUAGE
    for segment in segments:
        members = [
            identifier
            for identifier, (start, end) in spans.items()
            if segment.start <= start and end <= segment.end
        ]
        in_scope = [identifier for identifier in members if identifier in scope]
        if not in_scope:
            continue
        tail = _segment_end(raw, segment.start, segment.end)
        cues = [
            (segment.start + low, segment.start + high)
            for low, high in denial_cue_spans(raw[segment.start : segment.end])
        ]
        accounted = (
            prose
            and bool(cues)
            and all(
                any(
                    item.depends_on
                    and spans[item.id][0] <= low
                    and high <= spans[item.id][1]
                    and spans[item.id][1] >= tail
                    for item in negatives
                )
                for low, high in cues
            )
        )
        if not accounted:
            denied.update(in_scope)
    return tuple(item.text for item in requirements if item.id in denied)


__all__ = [
    "NEGATION_SCOPE_UNPROVEN",
    "extract_generation_keywords",
    "generation_negative_scope",
    "original_denied_texts",
]
