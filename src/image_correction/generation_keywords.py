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

Number sense (R-239, decision 242b): the sense of a number-like word comes from this
same trusted ledger, with no extra planner call. ``number_waiver`` lifts the gate's
numeral refusal of one token occurrence only when ALL of these hold (an allowlist;
anything else keeps the refusal, so disagreement and unknown senses refuse):

a. Provenance: the ledger is COMPLETE, TRUSTED and bound to the prompt digest (checked
   above), and every requirement is user-typed (STRUCTURED) or the planner reply is
   payload v3 (pre-mortem ATK-239-TRS-03). STRUCTURED means caller-typed: a caller-supplied
   prompt that reads as TAGS rests on the deterministic veto alone.
b. The token is a cardinal number word or Roman numeral that the gate finds at the same
   offsets in the whole prompt segment (no slice-made token, no boundary bleed).
c. It lies inside the keyword's own affirmative ENTITY span; every requirement overlapping
   it is an ENTITY, RELATION or EVENT outside the negative scope, and that ENTITY is the
   only one. A COUNT or ATTRIBUTE overlapping it (a quantity binding) refuses.
d. No COUNT requirement depends on the ENTITY.
e. The gate's deterministic veto ``number_in_name_position`` agrees: name form ("Henry
   VIII") or the closed Vietnamese kinship form ("ba tôi": the kinship noun "ba", an
   optional "của" and one exactly accented pronoun ending the clause), never a counting or
   index position.
f. A skeleton is lifted in the normalized query and the roster subject only when EVERY
   occurrence of it was proven above, in the separate spans and in the merged spans the
   query is built from; one unproven occurrence keeps the refusal for that skeleton.

The correction path keeps ``auto_reference_keywords`` and its closed vocabulary unchanged;
this module reuses that module's span merging and COUNT rule without editing it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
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
    NumberWaiver,
    denial_cue_spans,
    denial_refusal,
    keyword_refusal,
    number_in_name_position,
    number_tokens,
)
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.generation_references import LEDGER_UNTRUSTED
from image_correction.prompt_segments import PromptSegmentationError
from image_correction.prompts import PromptEnvelope, PromptFormat
from image_correction.requirement_ledger import (
    ExtractionMethod,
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
# Safety-bound (R-239 rule c): the only requirement kinds that may overlap a waived number
# word; COUNT and ATTRIBUTE bind quantities, and NEGATIVE, IDENTITY and GLOBAL are refused.
_SENSE_CONTAINERS: Final = frozenset(
    {RequirementKind.ENTITY, RequirementKind.RELATION, RequirementKind.EVENT}
)
# Protocol-bound: the planner payload version that carries reply-local bindings.
_SENSE_PAYLOAD_VERSION: Final = "3"


@dataclass(frozen=True, slots=True)
class GenerationKeywordExtraction(KeywordExtraction):
    """``KeywordExtraction`` plus the number words each requested keyword's sense waived.

    ``waived_numbers`` maps a requested candidate's requirement id to the skeletons the
    roster subject gate may lift for that same ENTITY text (R-239).
    """

    waived_numbers: Mapping[str, frozenset[str]] = field(
        default_factory=lambda: MappingProxyType({})
    )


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


def _sense_provenance(ledger: RequirementLedger) -> bool:
    """Rule a: every requirement is user-typed, or the planner reply is payload v3."""

    return ledger.planner_payload_version == _SENSE_PAYLOAD_VERSION or all(
        item.source.extraction_method is ExtractionMethod.STRUCTURED for item in ledger.requirements
    )


def number_waiver(
    ledger: RequirementLedger,
    entity: LedgerRequirement,
    *,
    original: PromptEnvelope,
    spans: tuple[tuple[int, int], ...],
    segments: tuple[tuple[int, int], ...],
    negative: frozenset[str],
) -> NumberWaiver | None:
    """The number words of ``entity``'s query whose ledger sense is proven (rules a-e).

    ``spans`` are the query's raw spans in ``original``; ``segments`` the planner segment
    bounds. Returns None when nothing is waived, so the gate refuses every number word.
    Trust and the prompt digest are checked again here, so no caller can skip them.
    """

    if not spans or entity.kind is not RequirementKind.ENTITY or entity.id in negative:
        return None
    if (
        not is_trusted_generation_ledger(ledger)
        or ledger.original_prompt_sha256 != original.sha256
        or not _sense_provenance(ledger)
    ):
        return None
    first, last = entity.source.start, entity.source.end
    if first is None or last is None:
        return None
    located: list[tuple[int, int, LedgerRequirement]] = []
    for item in ledger.requirements:
        if item.source.start is None or item.source.end is None:
            # An unlocated requirement could overlap anything: no sense is provable.
            return None
        located.append((item.source.start, item.source.end, item))
        if item.kind is RequirementKind.COUNT and entity.id in item.depends_on:
            return None
    holding = [bounds for bounds in segments if bounds[0] <= first and last <= bounds[1]]
    if len(holding) != 1:
        return None
    segment = holding[0]
    raw = original.raw_content
    whole = {
        (segment[0] + start, segment[0] + end, skeleton)
        for start, end, skeleton in number_tokens(raw[segment[0] : segment[1]])
    }

    def proven(start: int, end: int, skeleton: str) -> bool:
        if (start, end, skeleton) not in whole or not first <= start < end <= last:
            return False
        overlapping = [item for low, high, item in located if low < end and start < high]
        if any(item.kind not in _SENSE_CONTAINERS or item.id in negative for item in overlapping):
            return False
        if [item.id for item in overlapping if item.kind is RequirementKind.ENTITY] != [entity.id]:
            return False
        return number_in_name_position(raw, start, end, entity=(first, last), segment=segment)

    waived: list[frozenset[tuple[int, int]]] = []
    words: set[str] = set()
    refused: set[str] = set()
    for low, high in spans:
        kept: set[tuple[int, int]] = set()
        for start, end, skeleton in number_tokens(raw[low:high]):
            if proven(low + start, low + end, skeleton):
                kept.add((start, end))
                words.add(skeleton)
            else:
                refused.add(skeleton)
        waived.append(frozenset(kept))
    # The normalized query joins the MERGED spans (``auto_reference_keywords._query``), whose
    # text can hold a token that no single span holds ("size X" + "I tall" make "XI"). Every
    # number token of a merged span is proven by its absolute offsets, like the spans above.
    merged: list[list[int]] = []
    for low, high in sorted(spans):
        if merged and low <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], high)
        else:
            merged.append([low, high])
    for low, high in merged:
        for start, end, skeleton in number_tokens(raw[low:high]):
            if proven(low + start, low + end, skeleton):
                words.add(skeleton)
            else:
                refused.add(skeleton)
    # A skeleton with any unproven occurrence is never lifted by word, so the normalized
    # query and the roster subject stay refused for it.
    words -= refused
    if not words:
        return None
    return NumberWaiver(spans=tuple(waived), words=frozenset(words))


def extract_generation_keywords(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
    gate: KeywordGate,
    max_keywords: int,
) -> GenerationKeywordExtraction:
    """Return the admitted ENTITY keywords of a trusted generation ledger in ledger order."""

    if type(max_keywords) is not int or max_keywords < 1:
        raise ValueError("max_keywords must be a positive integer")
    if not isinstance(gate, KeywordGate):
        raise TypeError("gate must be a KeywordGate")
    if ledger.original_prompt_sha256 != original.sha256:
        raise ValueError("ledger is not bound to the prompt")
    if not is_trusted_generation_ledger(ledger):
        return GenerationKeywordExtraction(candidates=(), excluded=(), failure=LEDGER_UNTRUSTED)
    try:
        negative = generation_negative_scope(
            ledger, original=original, planner_settings=planner_settings
        )
        segments = planner_segments(
            original, max_atomic_excerpt_units=planner_settings.max_atomic_excerpt_units
        )
    except (ReviewedLedgerError, PromptSegmentationError):
        return GenerationKeywordExtraction(
            candidates=(), excluded=(), failure=NEGATION_SCOPE_UNPROVEN
        )
    segment_bounds = tuple((item.start, item.end) for item in segments)
    raw = original.raw_content
    excluded: list[AutoExcludedRequirement] = []
    candidates: list[KeywordCandidate] = []
    waived_numbers: dict[str, frozenset[str]] = {}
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
        waiver: NumberWaiver | None = None
        if reason is None:
            if query.spans:
                waiver = number_waiver(
                    ledger,
                    entity,
                    original=original,
                    spans=query.spans,
                    segments=segment_bounds,
                    negative=negative,
                )
            refusal = keyword_refusal(raw_texts, query.text, gate, waiver=waiver)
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
        if status == "request" and waiver is not None:
            waived_numbers[entity.id] = waiver.words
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
    return GenerationKeywordExtraction(
        candidates=tuple(candidates),
        excluded=tuple(excluded),
        waived_numbers=MappingProxyType(waived_numbers),
    )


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
    "GenerationKeywordExtraction",
    "extract_generation_keywords",
    "generation_negative_scope",
    "number_waiver",
    "original_denied_texts",
]
