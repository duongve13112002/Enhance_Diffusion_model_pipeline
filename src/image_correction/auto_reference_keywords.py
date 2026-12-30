"""Reference queries from model-declared entities, attributes, polarity and counts."""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from image_correction.audit_plan import AuditPlan, EditOperationKind, RequirementKind
from image_correction.auto_reference_evidence import (
    MAX_STATED_ATTRIBUTE_CHARACTERS,
    AutoExcludedRequirement,
)
from image_correction.config import (
    KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS,
    RequirementPlannerSettings,
)
from image_correction.language_fields import CountReading, ledger_count_readings
from image_correction.polarity_authority import (
    checked_item_ok,
    model_negative_scope,
    polarity_decisions,
    polarity_ok,
    requirement_polarity_scope,
    unproven_neighbourhood,
    user_span_refusal,
)
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import LedgerRequirement, RequirementLedger

KeywordStatus = Literal["request", "query_unsupported", "keyword_limit_exceeded"]
Exclusion = Literal["negated", "removed", "count_zero", "negation_scope_unproven"]
# Protocol-bound: the VLM negation verdicts (option 4); only ``affirmed`` proves T4.
NEGATION_VERDICTS = ("affirmed", "negated", "unknown")
_VERDICT_EXCLUSION: dict[str, Exclusion | None] = {
    "affirmed": None,
    "negated": "negated",
    "unknown": "negation_scope_unproven",
}


@dataclass(frozen=True, slots=True)
class KeywordCandidate:
    """One ENTITY query admitted by polarity evidence or restricted to frozen reuse."""

    keyword_id: str
    requirement_id: str
    query: str
    status: KeywordStatus
    # Normalized affirmative ATTRIBUTE spans (T2) and the A2 facets among them, sorted.
    stated_attributes: tuple[str, ...] = ()
    facets: tuple[tuple[str, str], ...] = ()
    # C11 round 2: a sub-span keyword of a repaired edit requirement. ``requirement_id`` is then
    # the keyword key ``{ledger}.split{n}`` (retrieval, bundle and audit identity), this names the
    # ledger requirement its edits cover, and ``subject`` is the sub-span's exact prompt text.
    ledger_requirement_id: str | None = None
    subject: str | None = None
    refusal_code: str | None = None
    entity_span_query: str | None = None
    entity_span: tuple[int, int] | None = None
    source_span: tuple[int, int] | None = None
    source_span_text: str | None = field(default=None, repr=False)

    @property
    def ledger_id(self) -> str:
        """The ledger requirement this keyword stands for (its own id unless a sub-span)."""

        return self.ledger_requirement_id or self.requirement_id


@dataclass(frozen=True, slots=True)
class KeywordExtraction:
    candidates: tuple[KeywordCandidate, ...]
    excluded: tuple[AutoExcludedRequirement, ...]
    # Set when no keyword may be emitted because the negative scope is unproven.
    failure: str | None = None
    frozen_unproven_ids: tuple[str, ...] = ()
    # Diagnostic only (C11 e4): sorted (closed cause, count) of ``negation_scope_unproven``
    # exclusions; never an allowed zero-reference reason (decision 538). Payload-free.
    admission: tuple[tuple[str, int], ...] = ()

    @property
    def requested(self) -> tuple[KeywordCandidate, ...]:
        return tuple(item for item in self.candidates if item.status == "request")


@dataclass(frozen=True, slots=True)
class NegationQuestion:
    """One keyword the VLM judges: its requirement, object text and request excerpts."""

    requirement_id: str
    text: str
    # The exact request excerpts of the query spans, in source order.
    excerpts: tuple[str, ...]


# Returns a verdict per question's requirement id, or None when the judgement failed.
NegationJudge = Callable[[tuple[NegationQuestion, ...]], Mapping[str, str] | None]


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
    negation_judge: NegationJudge | None = None,
    frozen_requirement_ids: frozenset[str] | None = None,
    second_reader: bool = False,
) -> KeywordExtraction:
    """Return the affirmative ENTITY keywords of ``ledger`` in ledger order.

    The plan contributes only its reviewed REMOVE edits; generation has no plan and
    passes ``None`` with the (normally empty) ``removed_requirement_ids``, which are
    always added to the plan's removals. ``negation_judge`` replaces the planner-item T4
    proof; it is called at most once, with every keyword that passed steps 1-3 and has
    trusted spans. Frozen reuse can propose unknown queries only for matched requirements
    in its own bundle. Those proposals still need binding before they can be used.

    ``second_reader`` (decision 712) makes the judge a second proof instead of a replacement,
    as in generation (``generation_keywords.admitted``): a keyword needs the planner's checked
    affirmative item at its exact span (``polarity_ok``), a plain noun phrase that names no
    image (``user_span_refusal``) and the reader's ``affirmed``. A keyword that fails the planner
    half is never put to the reader. Frozen reuse is not defined for this mode.
    """

    if type(max_keywords) is not int or max_keywords < 1:
        raise ValueError("max_keywords must be a positive integer")
    if second_reader and (negation_judge is None or frozen_requirement_ids is not None):
        raise ValueError("the second reader needs its judge and has no frozen reuse")
    if isinstance(removed_requirement_ids, (str, bytes)):
        # A bare string would otherwise be read as a set of one-character identifiers.
        raise TypeError("removed_requirement_ids must be a collection of identifiers")
    entities = [item for item in ledger.requirements if item.kind is RequirementKind.ENTITY]
    # Each requirement is decided by its own items (C11 e2): an unproven one excludes itself and
    # its neighbourhood, not the whole request. Only a ledger that binds nothing is unproven.
    scope = requirement_polarity_scope(ledger, original)
    scope_unproven = scope is None
    unproven: frozenset[str] = frozenset()
    negative: frozenset[str] | None = None
    if scope is not None:
        negative, unproven = scope
    elif frozen_requirement_ids is not None:
        negative = model_negative_scope(ledger, original, require_complete=False)
    if negative is None:
        return KeywordExtraction(candidates=(), excluded=(), failure="negation_scope_unproven")
    # A reader judging the noun cannot attest an unbound name beside it.
    excluded_names = negative | unproven
    decisions = polarity_decisions(ledger, original, planner_settings)
    readings = ledger_count_readings(ledger)
    removed = {
        requirement_id
        for edit in (() if plan is None else plan.edits)
        if edit.operation is EditOperationKind.REMOVE
        for requirement_id in edit.requirement_ids
    } | set(removed_requirement_ids)
    rows: list[tuple[LedgerRequirement, Exclusion | None, _Query]] = []
    for entity in entities:
        reason = _exclusion(
            entity, ledger.requirements, negative=negative, removed=removed, readings=readings
        )
        query = _query(
            entity, ledger.requirements, original, excluded_names, planner_settings.max_stated_items
        )
        # A keyword without trusted spans is never requested (query_unsupported below); one
        # with spans is emitted only when the planner's checked item says it is affirmative
        # (no word is read: decisions 576, 577), unless the VLM judge decides instead. An
        # unproven neighbourhood is never put to the judge.
        withheld = reason is None and unproven_neighbourhood(entity, ledger.requirements, unproven)
        planner_proof = scope_unproven or negation_judge is None or second_reader
        # Under the second reader the reader supplies the second proof, so a structure-typed
        # decision (``polarity_ok``) is enough here, as in generation; alone it never is.
        proven = polarity_ok if second_reader else checked_item_ok
        if withheld or (
            planner_proof
            and reason is None
            and (scope_unproven or (query.spans and not proven(decisions.get(entity.id))))
        ):
            reason = "negation_scope_unproven"
        elif (
            second_reader
            and reason is None
            and query.spans
            and user_span_refusal(ledger, entity) is not None
        ):
            # An image-pointing or non-plain span ("this dog") never becomes a reference query and
            # is not put to the reader: it stays a ``query_unsupported`` candidate.
            query = _Query(query.text, False, ())
        elif (
            second_reader
            and reason is None
            and not query.supported
            and polarity_ok(decisions.get(entity.id))
            and user_span_refusal(ledger, entity) is None
        ):
            # A failed attribute composition may still have a checked ENTITY to judge.
            identities = [
                row for row in ledger.requirements if row.kind is RequirementKind.IDENTITY
            ]
            query = _query(
                entity, identities, original, excluded_names, planner_settings.max_stated_items
            )
        rows.append((entity, reason, query))
    if negation_judge is not None and not scope_unproven:
        judged = _judge(negation_judge, rows, original.raw_content)
        if judged is None:
            if frozen_requirement_ids is None:
                return KeywordExtraction(
                    candidates=(), excluded=(), failure="negation_scope_unproven"
                )
            scope_unproven = True
            rows = [
                (entity, "negation_scope_unproven" if reason is None else reason, query)
                for entity, reason, query in rows
            ]
        else:
            rows = judged
    excluded: list[AutoExcludedRequirement] = []
    candidates: list[KeywordCandidate] = []
    frozen_unproven: list[str] = []
    requested_count = 0
    for entity, reason, query in rows:
        if reason is not None:
            if (
                reason == "negation_scope_unproven"
                and frozen_requirement_ids is not None
                and entity.id in frozen_requirement_ids
                and query.supported
                and requested_count < max_keywords
            ):
                frozen_unproven.append(entity.id)
            else:
                excluded.append(AutoExcludedRequirement(requirement_id=entity.id, reason=reason))
                continue
        keyword_id = f"K{len(candidates) + 1}"
        status: KeywordStatus = "request" if query.supported else "query_unsupported"
        if status == "request":
            if requested_count < max_keywords:
                requested_count += 1
            else:
                status = "keyword_limit_exceeded"
        start, end = entity.source.start, entity.source.end
        source_span = None if start is None or end is None else (start, end)
        candidates.append(
            KeywordCandidate(
                keyword_id=keyword_id,
                requirement_id=entity.id,
                query=query.text,
                status=status,
                stated_attributes=query.stated_attributes,
                facets=query.facets,
                source_span=source_span,
                source_span_text=entity.source.excerpt if source_span is not None else None,
            )
        )
    return KeywordExtraction(
        candidates=tuple(candidates),
        excluded=tuple(excluded),
        failure="negation_scope_unproven" if scope_unproven and not frozen_unproven else None,
        frozen_unproven_ids=tuple(frozen_unproven),
    )


def _judge(
    negation_judge: NegationJudge,
    rows: list[tuple[LedgerRequirement, Exclusion | None, _Query]],
    raw: str,
) -> list[tuple[LedgerRequirement, Exclusion | None, _Query]] | None:
    """Apply one VLM judgement to every pending row; None unless every verdict is valid."""

    pending = tuple(
        NegationQuestion(
            requirement_id=entity.id,
            text=entity.text,
            excerpts=tuple(raw[start:end] for start, end in sorted(query.spans)),
        )
        for entity, reason, query in rows
        if reason is None and query.spans
    )
    if not pending:
        return rows
    verdicts = negation_judge(pending)
    if (
        not isinstance(verdicts, Mapping)
        or set(verdicts) != {item.requirement_id for item in pending}
        or any(verdicts[item.requirement_id] not in NEGATION_VERDICTS for item in pending)
    ):
        return None
    asked = {item.requirement_id for item in pending}
    return [
        (
            entity,
            _VERDICT_EXCLUSION[verdicts[entity.id]] if entity.id in asked else reason,
            query,
        )
        for entity, reason, query in rows
    ]


def _exclusion(
    entity: LedgerRequirement,
    requirements: Sequence[LedgerRequirement],
    *,
    negative: frozenset[str],
    removed: set[str],
    readings: Mapping[str, CountReading],
) -> Exclusion | None:
    if entity.id in negative:
        return "negated"
    if entity.id in removed:
        return "removed"
    for item in requirements:
        if item.kind is not RequirementKind.COUNT or entity.id not in item.depends_on:
            continue
        # Allowlist: only a proven zero excludes; a count without a carried reading never does.
        reading = readings.get(item.id)
        carried_zero = reading is not None and reading.basis == "total" and reading.value == 0
        if carried_zero:
            return "count_zero"
    return None


def _query(
    entity: LedgerRequirement,
    requirements: Sequence[LedgerRequirement],
    original: PromptEnvelope,
    negative: frozenset[str],
    max_stated_items: int,
) -> _Query:
    """Merge the entity, its names and affirmative attributes in source order."""

    fallback = " ".join(entity.text.split())[:KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS] or "?"
    # A name has its own polarity. Only attributes contribute stated facets.
    modifiers = [
        item
        for item in requirements
        if item.kind in (RequirementKind.ATTRIBUTE, RequirementKind.IDENTITY)
        and entity.id in item.depends_on
        and item.id not in negative
    ]
    attributes = [item for item in modifiers if item.kind is RequirementKind.ATTRIBUTE]
    spans: list[tuple[int, int]] = []
    for item in (entity, *modifiers):
        start, end = item.source.start, item.source.end
        if (
            start is None
            or end is None
            or not 0 <= start < end <= len(original.raw_content)
            or item.source.prompt_sha256 != original.sha256
            or unicodedata.normalize("NFC", original.raw_content[start:end])
            != unicodedata.normalize("NFC", item.source.excerpt)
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
    query = unicodedata.normalize("NFC", raw)
    try:
        query.encode("utf-8")
    except UnicodeEncodeError:
        return _Query(fallback, False, bound)
    if any(unicodedata.category(character) in {"Cc", "Cf", "Cs"} for character in query):
        return _Query(fallback, False, bound)
    if len(query) > KNOWLEDGE_AUTO_BUNDLE_MAX_QUERY_CHARACTERS:
        return _Query(fallback, False, bound)
    stated = _stated(original, attributes, max_stated_items)
    if stated is None:
        return _Query(query, False, bound)
    texts, facets = stated
    return _Query(query, True, bound, texts, facets)


def _stated(
    original: PromptEnvelope, attributes: Sequence[LedgerRequirement], max_stated_items: int
) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...]] | None:
    """Normalized attribute texts and A2 facets; None when any cannot be stated exactly.

    More than ``max_stated_items`` (the planner profile's value) distinct texts is not stated.
    """

    texts: list[str] = []
    for item in sorted(attributes, key=lambda value: (value.source.start or 0, value.id)):
        text = unicodedata.normalize("NFC", item.source.excerpt)
        # The split path's bound (Q4): an attribute is part of its admitted query.
        if len(text) > MAX_STATED_ATTRIBUTE_CHARACTERS:
            return None
        if text not in texts:
            texts.append(text)
    if len(texts) > max_stated_items:
        return None
    # ATTRIBUTE is a model field. A prose "name: value" is not a structured facet.
    return tuple(texts), ()
