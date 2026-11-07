"""Open-vocabulary generation keywords from a trusted ledger (R3-VOCAB-WIDEN, decisions 235, 576).

User flow: "prompt → top-k keywords → top-m reference images per keyword". The trusted
requirement ledger is the authority for what an entity is; ``generation_keyword_gate`` is a
second, structural surface gate. No word, cue or number table decides anything here
(decisions 576, 577, 589): meaning is stated by a model and checked by structure. A keyword is
requested only when ALL of these hold (an allowlist; anything else is refused or excluded with
its reason):

1. Ledger trust: the ledger is COMPLETE and TRUSTED; otherwise ``ledger_untrusted``.
2. Kind and scope: the requirement is an ENTITY outside the generation negative scope,
   which the planner's typing decides (decision 282g: NEGATIVE requirements, their
   dependency paths, NEGATIVE overlap and NEGATIVE-declared segments, closed over
   dependents; structured prompts keep the reviewed path-wide scope too), with no proven
   zero COUNT (``negated``, ``count_zero``). A count the code cannot read excludes nothing
   (decision 538): the verifier still checks it.
3. Polarity: the checked language record of the ledger says the ENTITY's prompt segment is
   affirmative (``language_fields.segment_authority`` with ``language_fields.mode: required``
   and a listed planner identity); without the record (mode ``off``, a reply without fields)
   or with a segment that is not affirmative the ENTITY is ``negation_scope_unproven`` (a
   capped verification gap, reported). The planner's polarity alone never admits: the
   generation pipeline asks the profile's second reader once per job
   (``generation_untrusted_keywords.judge_segments``) and keeps only the keywords it affirms
   (``language_fields.reviewed_second_reader``).
4. Surface gate: the query and its raw spans pass the structural rules of the gate (else
   ``query_unsupported``).
5. Plain thing name: no character of a Unicode numeric category (Nd, Nl, No) in the query or
   its raw spans, no overlapping planner item that states an ``image_index`` or
   ``plain_noun_phrase: false`` (else ``query_unsupported``); and the judge of rule 3 must not
   answer ``not_plain`` (a number, a position, or a pointer at an input image). A name that
   holds a number is therefore never requested: no model field says that a numeral belongs to
   a name (decisions 355 and 380 are retired by decision 576).
6. Bounds: the knowledge-contract normalization and bound, then the configured length.

The correction path keeps ``auto_reference_keywords``; this module reuses that module's span
merging and COUNT rule without editing it.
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
from image_correction.generation_keyword_gate import KeywordGate, keyword_refusal
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.generation_references import LEDGER_UNTRUSTED
from image_correction.language_fields import AuthorityDecision, ledger_count_readings
from image_correction.polarity_authority import (
    IMAGE_REFERENCE,
    NOT_PLAIN_NOUN_PHRASE,
    NUMERAL_CHARACTER,
    has_numeric_character,
    planner_item_refusal,
    polarity_decisions,
    polarity_ok,
)
from image_correction.prompt_segments import PromptSegment, PromptSegmentationError, segment_prompt
from image_correction.prompts import ParseStatus, PromptEnvelope, PromptFormat
from image_correction.requirement_ledger import (
    LedgerRequirement,
    RequirementLedger,
    planner_segments,
)
from image_correction.reviewed_ledger import ReviewedLedgerError, structural_negative_scope

# Protocol-bound exclusion and cap reason of an unproven negative scope.
NEGATION_SCOPE_UNPROVEN: Final[ExclusionReason] = "negation_scope_unproven"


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


class NegationScopeUnprovenError(ValueError):
    """The ledger cannot prove the generation negative scope (``negation_scope_unproven``)."""


def _located(
    ledger: RequirementLedger, segments: Sequence[PromptSegment]
) -> dict[str, tuple[int, int]]:
    """Every requirement's offsets, each inside one segment; anything else is unproven."""

    spans: dict[str, tuple[int, int]] = {}
    for item in ledger.requirements:
        start, end = item.source.start, item.source.end
        if start is None or end is None:
            raise NegationScopeUnprovenError("ledger_source_offsets_missing")
        if not any(segment.start <= start and end <= segment.end for segment in segments):
            raise NegationScopeUnprovenError("ledger_source_offsets_missing")
        spans[item.id] = (start, end)
    if any(
        identifier not in spans for item in ledger.requirements for identifier in item.depends_on
    ):
        raise NegationScopeUnprovenError("ledger_dependency_unknown")
    return spans


def generation_negative_scope(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
) -> frozenset[str]:
    """What the ledger denies: decided by the planner's typing, not by word lists (282g).

    The scope is every NEGATIVE requirement and its dependency paths, every requirement
    overlapping a NEGATIVE span, every requirement of a segment the prompt itself declares
    NEGATIVE (a ``negative:`` tag or key), closed over dependents. A structured prompt
    (tags, JSON, XML) also adds the declarations that sit on an ancestor key
    (``structural_negative_scope``); an undeclared key name adds nothing, because the planner
    receives the whole key path and types its items (polarity from the model). Raises
    ``NegationScopeUnprovenError`` when the prompt is not strictly parsed in its declared
    format, a requirement has no offsets inside one segment, or a dependency is unknown.
    """

    scope = set(ledger_negative_scope(ledger, original=original))
    if original.declared_format is not PromptFormat.NATURAL_LANGUAGE:
        try:
            scope.update(
                structural_negative_scope(ledger, original=original, settings=planner_settings)
            )
        except ReviewedLedgerError as error:
            raise NegationScopeUnprovenError(str(error)) from error
    return _closed_over_dependents(ledger.requirements, scope)


def ledger_negative_scope(ledger: RequirementLedger, *, original: PromptEnvelope) -> frozenset[str]:
    """The planner-typed part of :func:`generation_negative_scope`, closed over dependents:
    NEGATIVE paths, NEGATIVE overlap and NEGATIVE-declared segments, without the reviewed
    path-wide scope of a structured prompt (a subset of the full scope). Raises
    ``NegationScopeUnprovenError`` on the same unproven structure or offsets.
    """

    prompt_format = original.declared_format
    if (
        original.parse_status is not ParseStatus.PARSED
        or original.detected_format is not prompt_format
        or prompt_format is PromptFormat.OPAQUE
    ):
        raise NegationScopeUnprovenError("prompt_structure_unproven")
    try:
        segments = segment_prompt(original)
    except PromptSegmentationError as error:
        raise NegationScopeUnprovenError("prompt_structure_unproven") from error
    requirements = ledger.requirements
    spans = _located(ledger, segments)
    negative_spans = [
        spans[item.id] for item in requirements if item.kind is RequirementKind.NEGATIVE
    ]
    scope = set(_negative_paths(requirements))
    scope.update(
        identifier
        for identifier, (start, end) in spans.items()
        if any(start < high and low < end for low, high in negative_spans)
    )
    for segment in segments:
        if segment.declared_kind is RequirementKind.NEGATIVE:
            scope.update(
                identifier
                for identifier, (start, end) in spans.items()
                if segment.start <= start and end <= segment.end
            )
    return _closed_over_dependents(requirements, scope)


def admitted(decision: AuthorityDecision | None, verdict: str | None) -> bool:
    """A keyword is admitted only when planner polarity allows it (``polarity_ok``) and the
    second reader affirmed it: one reader never admits."""

    return polarity_ok(decision) and verdict == "affirmed"


def _model_field_refusal(
    ledger: RequirementLedger, entity: LedgerRequirement, texts: Sequence[str]
) -> str | None:
    """Why the planner's own fields deny ``entity`` a keyword (rule 5), or ``None``.

    Structure only: a numeric character of any script in ``texts`` refuses; so does any located
    planner item overlapping the ENTITY's span that states an image index or says its noun phrase
    is not a plain thing name. A ledger without the record has nothing to check here (the judge
    still answers).
    """

    if any(has_numeric_character(text) for text in texts):
        return NUMERAL_CHARACTER
    return planner_item_refusal(ledger, entity)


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
        # The segmentation must hold for this prompt, as for the scope above.
        planner_segments(
            original, max_atomic_excerpt_units=planner_settings.max_atomic_excerpt_units
        )
    except (NegationScopeUnprovenError, PromptSegmentationError):
        return KeywordExtraction(candidates=(), excluded=(), failure=NEGATION_SCOPE_UNPROVEN)
    decisions = polarity_decisions(ledger, original, planner_settings)
    raw = original.raw_content
    readings = ledger_count_readings(ledger)
    excluded: list[AutoExcludedRequirement] = []
    candidates: list[KeywordCandidate] = []
    for entity in ledger.requirements:
        if entity.kind is not RequirementKind.ENTITY:
            continue
        reason: ExclusionReason | None = _exclusion(
            entity, ledger.requirements, negative=negative, removed=set(), readings=readings
        )
        query = _query(entity, ledger.requirements, original, negative)
        raw_texts = tuple(raw[start:end] for start, end in query.spans) or (entity.text,)
        refusal: str | None = None
        if reason is None and not polarity_ok(decisions.get(entity.id)):
            # No checked affirmative polarity for this ENTITY's segment: nothing is admitted.
            reason = NEGATION_SCOPE_UNPROVEN
        if reason is None:
            refusal = keyword_refusal(raw_texts, query.text, gate) or _model_field_refusal(
                ledger, entity, (*raw_texts, query.text)
            )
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


def original_denied_texts(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
) -> tuple[str, ...] | None:
    """Texts of the requirements the ORIGINAL prompt denies (caller keywords may not name them).

    Denied are: every NEGATIVE requirement and its dependency paths; every requirement
    overlapping a NEGATIVE span; every requirement of the negative scope; and every
    requirement whose segment the checked language record does not show affirmative
    (``polarity_decisions``: a removal-only, refused or unproven segment, an unplaced
    requirement or an unlisted planner identity denies all of its members, no word read).
    ``None`` when the polarity or the negative scope cannot be proven (no record under
    ``language_fields.mode: off``, an unsegmentable prompt): the caller admits no extra then.
    """

    try:
        scope = generation_negative_scope(
            ledger, original=original, planner_settings=planner_settings
        )
    except (NegationScopeUnprovenError, PromptSegmentationError):
        return None
    decisions = polarity_decisions(ledger, original, planner_settings)
    if not decisions:
        return None
    requirements = ledger.requirements
    spans: dict[str, tuple[int, int]] = {}
    for item in requirements:
        if item.source.start is None or item.source.end is None:
            return None
        spans[item.id] = (item.source.start, item.source.end)
    negative_spans = [
        spans[item.id] for item in requirements if item.kind is RequirementKind.NEGATIVE
    ]
    denied = set(_negative_paths(requirements)) | set(scope)
    denied.update(
        identifier
        for identifier, (start, end) in spans.items()
        if any(start < high and low < end for low, high in negative_spans)
    )
    denied.update(item.id for item in requirements if not polarity_ok(decisions.get(item.id)))
    return tuple(item.text for item in requirements if item.id in denied)


__all__ = [
    "IMAGE_REFERENCE",
    "NEGATION_SCOPE_UNPROVEN",
    "NOT_PLAIN_NOUN_PHRASE",
    "NUMERAL_CHARACTER",
    "NegationScopeUnprovenError",
    "admitted",
    "extract_generation_keywords",
    "generation_negative_scope",
    "ledger_negative_scope",
    "original_denied_texts",
    "polarity_decisions",
    "polarity_ok",
]
