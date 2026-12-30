"""Open-vocabulary generation keywords from a trusted ledger (R3-VOCAB-WIDEN, decisions 235, 576).

User flow: "prompt → top-k keywords → top-m reference images per keyword". The trusted
requirement ledger is the authority for what an entity is; ``generation_keyword_gate`` is a
second, structural surface gate. No word, cue or number table decides anything here
(decisions 576, 577, 589): meaning is stated by a model and checked by structure. A keyword is
requested only when ALL of these hold (an allowlist; anything else is refused or excluded with
its reason):

1. Ledger trust: the ledger is COMPLETE and TRUSTED; otherwise ``ledger_untrusted``.
2. Kind and scope: only model-declared ENTITY requirements outside the checked model's
   negative scope, with no proven zero COUNT, can become keywords.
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
5. Plain thing name: use model noun and image-index fields; numeric names are valid.
6. Bounds: the knowledge-contract normalization and bound, then the configured length.

The correction path keeps ``auto_reference_keywords``; this module reuses that module's span
merging and COUNT rule without editing it.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Mapping, Sequence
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
    KeywordGate,
    generation_subject_is_safe,
    keyword_refusal,
)
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.generation_references import LEDGER_UNTRUSTED
from image_correction.language_fields import AuthorityDecision, ledger_count_readings
from image_correction.polarity_authority import (
    IMAGE_REFERENCE,
    NOT_PLAIN_NOUN_PHRASE,
    model_negative_scope,
    polarity_decisions,
    polarity_ok,
    requirement_polarity_scope,
    unproven_neighbourhood,
    user_span_refusal,
)
from image_correction.prompt_segments import PromptSegmentationError, nfc_occurrences
from image_correction.prompts import PromptEnvelope
from image_correction.reference_prompt_compiler import reference_subject
from image_correction.requirement_ledger import (
    LedgerRequirement,
    RequirementLedger,
    planner_segments,
)

# Protocol-bound exclusion and cap reason of an unproven negative scope.
NEGATION_SCOPE_UNPROVEN: Final[ExclusionReason] = "negation_scope_unproven"
# Protocol-bound diagnostic causes of that exclusion (C11 e4), beside the closed
# ``AuthorityDecision.reason`` codes of ``language_fields.segment_authority``.
ADMISSION_LEDGER_UNBOUND: Final = "ledger_unbound"
ADMISSION_REQUIREMENT_UNPROVEN: Final = "requirement_unproven"
ADMISSION_NO_DECISION: Final = "no_decision"


class NegationScopeUnprovenError(ValueError):
    """The checked model record cannot establish polarity for every requirement."""


def generation_negative_scope(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
) -> frozenset[str]:
    """Return model-declared exclusions without span or dependency propagation."""

    return ledger_negative_scope(ledger, original=original)


def ledger_negative_scope(ledger: RequirementLedger, *, original: PromptEnvelope) -> frozenset[str]:
    """Missing, mixed or unbound model polarity cannot establish negative scope."""

    scope = model_negative_scope(ledger, original)
    if scope is None:
        raise NegationScopeUnprovenError("negation_scope_unproven")
    return scope


def admitted(decision: AuthorityDecision | None, verdict: str | None) -> bool:
    """A keyword is admitted only when planner polarity allows it (``polarity_ok``) and the
    second reader affirmed it: one reader never admits."""

    return polarity_ok(decision) and verdict == "affirmed"


def _model_field_refusal(
    ledger: RequirementLedger, entity: LedgerRequirement, texts: Sequence[str]
) -> str | None:
    """Use the planner noun and image-reference fields; surface spelling adds no veto."""

    return user_span_refusal(ledger, entity)


def _count_noun_subspan(
    ledger: RequirementLedger,
    entity: LedgerRequirement,
    raw: str,
    negative: set[str] | frozenset[str],
    decisions: Mapping[str, AuthorityDecision],
) -> tuple[str, tuple[int, int]] | None:
    """Return the unique verified ``count.noun_quote`` subspan inside ``entity.source``."""
    record = ledger.language_fields
    start, end = entity.source.start, entity.source.end
    if record is None or start is None or end is None:
        return None
    target_spans = {(start, end)}
    for requirement in ledger.requirements:
        left, right = requirement.source.start, requirement.source.end
        if (
            requirement.kind is RequirementKind.COUNT
            and entity.id in requirement.depends_on
            and requirement.id not in negative
            and polarity_ok(decisions.get(requirement.id))
            and left is not None
            and right is not None
            and requirement.source.prompt_sha256 == entity.source.prompt_sha256
        ):
            target_spans.add((left, right))
    matching_nouns = {
        unicodedata.normalize("NFC", item.count.noun_quote)
        for item in record.items
        if item.status == "ok"
        and not item.reasons
        and item.count is not None
        and item.count.noun_quote is not None
        and item.start is not None
        and item.end is not None
        and (item.start, item.end) in target_spans
        and (item.count.start, item.count.end) == (item.start, item.end)
    }
    if len(matching_nouns) != 1:
        return None
    (noun_quote,) = tuple(matching_nouns)
    hits = nfc_occurrences(raw[start:end], noun_quote)
    if len(hits) != 1:
        return None
    rel_start, rel_end = hits[0]
    sub_start, sub_end = start + rel_start, start + rel_end
    if not 0 <= start <= sub_start < sub_end <= end <= len(raw):
        return None
    return unicodedata.normalize("NFC", raw[sub_start:sub_end]), (sub_start, sub_end)


def _entity_span_query(
    ledger: RequirementLedger,
    entity: LedgerRequirement,
    raw: str,
    original: PromptEnvelope,
    composed: str | None,
    query_spans: tuple[tuple[int, int], ...],
    negative: set[str] | frozenset[str],
    decisions: Mapping[str, AuthorityDecision],
    gate: KeywordGate,
) -> tuple[str, tuple[int, int]] | None:
    """The checked ENTITY itself (or its verified count noun subspan) for the reader."""
    start, end = entity.source.start, entity.source.end
    record = ledger.language_fields
    if (
        record is None
        or start is None
        or end is None
        or not 0 <= start < end <= len(raw)
        or entity.source.prompt_sha256 != original.sha256
    ):
        return None
    full_span = raw[start:end]
    full_query = unicodedata.normalize("NFC", full_span)
    if full_query != unicodedata.normalize("NFC", entity.source.excerpt):
        return None
    subspan = _count_noun_subspan(ledger, entity, raw, negative, decisions)
    query, target_span = (full_query, (start, end)) if subspan is None else subspan
    target_raw = raw[target_span[0] : target_span[1]]
    if (
        query == composed
        or keyword_refusal((target_raw,), query, gate) is not None
        or not generation_subject_is_safe(query)
    ):
        return None
    for requirement in ledger.requirements:
        # A noun-only retry would discard a bound name (decision 1101).
        if (
            requirement.kind is RequirementKind.IDENTITY
            and entity.id in requirement.depends_on
            and requirement.id not in negative
        ):
            return None
        if entity.id in requirement.depends_on and not polarity_ok(decisions.get(requirement.id)):
            return None
        if requirement.id in negative and unicodedata.normalize("NFC", requirement.text) in {
            full_query,
            query,
        }:
            return None
        left, right = requirement.source.start, requirement.source.end
        if (
            left is not None
            and right is not None
            and left < end
            and start < right
            and (requirement.kind is RequirementKind.NEGATIVE or requirement.change_kind == "text")
        ):
            return None
    checked_spans = (*query_spans, (start, end))
    for item in record.items:
        image = item.image_index
        if image is not None and any(
            left < image.end and image.start < right for left, right in checked_spans
        ):
            return None
        if item.start is None or item.end is None:
            continue
        if any(left < item.end and item.start < right for left, right in checked_spans) and (
            item.image_index is not None or item.polarity == "negative"
        ):
            return None
    return query, target_span


def extract_generation_keywords(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
    gate: KeywordGate,
    max_keywords: int,
    entity_span_rows: bool = False,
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
    scope = requirement_polarity_scope(ledger, original)
    try:
        # The segmentation must hold for this prompt, as for the scope.
        planner_segments(original)
    except PromptSegmentationError:
        scope = None
    if scope is None:
        # Nothing binds (another prompt, no record, no segmentation): no keyword at all.
        return KeywordExtraction(
            candidates=(),
            excluded=(),
            failure=NEGATION_SCOPE_UNPROVEN,
            admission=((ADMISSION_LEDGER_UNBOUND, 1),),
        )
    # Each requirement is decided by its own items (C11 e2): an unproven one is excluded with
    # its neighbourhood, never the whole prompt.
    negative, unproven = scope
    decisions = polarity_decisions(ledger, original, planner_settings)
    raw = original.raw_content
    readings = ledger_count_readings(ledger)
    excluded: list[AutoExcludedRequirement] = []
    candidates: list[KeywordCandidate] = []
    judge_slots = 0
    causes: Counter[str] = Counter()
    for entity in ledger.requirements:
        if entity.kind is not RequirementKind.ENTITY:
            continue
        reason: ExclusionReason | None = _exclusion(
            entity, ledger.requirements, negative=negative, removed=set(), readings=readings
        )
        query = _query(
            entity, ledger.requirements, original, negative, planner_settings.max_stated_items
        )
        raw_texts = tuple(raw[start:end] for start, end in query.spans) or (entity.text,)
        refusal: str | None = None
        if reason is None and unproven_neighbourhood(entity, ledger.requirements, unproven):
            reason = NEGATION_SCOPE_UNPROVEN
            causes[ADMISSION_REQUIREMENT_UNPROVEN] += 1
        elif reason is None and not polarity_ok(decision := decisions.get(entity.id)):
            # No checked affirmative polarity for this ENTITY: nothing is admitted.
            reason = NEGATION_SCOPE_UNPROVEN
            causes[ADMISSION_NO_DECISION if decision is None else decision.reason] += 1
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
        entity_target = (
            _entity_span_query(
                ledger,
                entity,
                raw,
                original,
                query.text if status == "request" else None,
                query.spans,
                negative,
                decisions,
                gate,
            )
            if entity_span_rows and refusal not in {IMAGE_REFERENCE, NOT_PLAIN_NOUN_PHRASE}
            else None
        )
        entity_query = None if entity_target is None else entity_target[0]
        entity_span = None if entity_target is None else entity_target[1]
        if status == "request" or entity_query is not None:
            if judge_slots >= max_keywords:
                status = "keyword_limit_exceeded"
                entity_query = None
                entity_span = None
            else:
                judge_slots += 1
        start, end = entity.source.start, entity.source.end
        source_span = None if start is None or end is None else (start, end)
        candidates.append(
            KeywordCandidate(
                keyword_id=f"K{len(candidates) + 1}",
                requirement_id=entity.id,
                query=query.text,
                status=status,
                subject=reference_subject(
                    ledger.requirements, (entity.id,), excluded=negative | unproven
                ),
                stated_attributes=query.stated_attributes,
                facets=query.facets,
                refusal_code=(refusal or "query_binding_unsupported")
                if status == "query_unsupported"
                else None,
                entity_span_query=entity_query,
                entity_span=entity_span,
                source_span=source_span,
                source_span_text=entity.source.excerpt if source_span is not None else None,
            )
        )
    return KeywordExtraction(
        candidates=tuple(candidates),
        excluded=tuple(excluded),
        admission=tuple(sorted(causes.items())),
    )


def original_denied_texts(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
) -> tuple[str, ...] | None:
    """Texts of the requirements the ORIGINAL prompt denies (caller keywords may not name them).

    Only checked per-requirement model polarity establishes scope. Missing evidence
    returns None, so the caller cannot admit extra keywords.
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
    denied = set(scope)
    denied.update(
        item.id for item in ledger.requirements if not polarity_ok(decisions.get(item.id))
    )
    return tuple(item.text for item in ledger.requirements if item.id in denied)


__all__ = [
    "IMAGE_REFERENCE",
    "NEGATION_SCOPE_UNPROVEN",
    "NOT_PLAIN_NOUN_PHRASE",
    "NegationScopeUnprovenError",
    "admitted",
    "extract_generation_keywords",
    "generation_negative_scope",
    "ledger_negative_scope",
    "original_denied_texts",
    "polarity_decisions",
    "polarity_ok",
]
