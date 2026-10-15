"""Open-vocabulary generation keywords from a trusted ledger (R3-VOCAB-WIDEN, decision 235).

User flow: "prompt → top-k keywords → top-m reference images per keyword". The trusted
requirement ledger is the authority for what an entity is; ``generation_keyword_gate`` is
a second, deterministic surface gate. A keyword is requested only when ALL of these hold
(an allowlist; anything else is refused or excluded with its reason):

1. Ledger trust: the ledger is COMPLETE and TRUSTED; otherwise ``ledger_untrusted``.
2. Kind and scope: the requirement is an ENTITY outside the generation negative scope,
   which the planner's typing decides (decision 282g: NEGATIVE requirements, their
   dependency paths, NEGATIVE overlap and NEGATIVE-declared segments, closed over
   dependents; structured prompts keep the reviewed path-wide scope too), with no zero or
   unproven COUNT (``negated``, ``count_zero``, ``count_unproven``).
3. Clause screening: every denial cue (the gate's closed multilingual lists) of every
   segment that holds its span or one of its attribute spans is accounted for by the
   ledger: inside a NEGATIVE span with a dependency that reaches the segment end, or a
   liftable cue inside an affirmative ENTITY/ATTRIBUTE span of a planner-made prose ledger
   with no negative-scope overlap ("drop earrings"); otherwise ``negation_scope_unproven``
   (a capped verification gap).
4. Surface gate: the query and its raw spans carry no denial cue except the liftable cues
   rule 3 accounted for at the same offsets (``_cue_waiver``; else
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

Name digits (P3, decision 355): with ``name_numerals`` ``record_match``,
``name_digit_waiver`` lifts an ASCII digit run under rules a-d and f, with the gate's
``digit_in_name_position`` as rule e, and only when the ENTITY text has a ``name-key-v1``
key; the keyword carries that key and the knowledge service must match it exactly to an
approved label or alias, else the keyword is capped ``query_unsupported``.

Name numerals (decision 380): under ``record_match`` a number word or Roman numeral that
rule e admits in NAME form ("Henry VIII", "Louis XIV", "Elizabeth II", "Apollo Eleven") is
treated like a name digit: it is lifted only when the ENTITY text has a ``name-key-v1`` key
(that key then rides on the keyword and the service must match it, else the keyword is
capped), and an IDENTITY naming exactly the ENTITY no longer vetoes it. The kinship form is
no name and stays unkeyed. Under ``refuse`` nothing changes from R-239 (no key, no naming
IDENTITY), so a deployment whose knowledge service takes only v1 requests keeps its
behaviour.

The correction path keeps ``auto_reference_keywords`` and its closed vocabulary unchanged;
this module reuses that module's span merging and COUNT rule without editing it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Final, Literal, get_args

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
    CueWaiver,
    KeywordGate,
    NameDigitWaiver,
    NumberWaiver,
    cardinal_number_words,
    denial_cues,
    denial_refusal,
    digit_in_name_position,
    digit_runs,
    keyword_refusal,
    number_position_form,
    number_tokens,
)
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.generation_references import LEDGER_UNTRUSTED
from image_correction.knowledge_name_match import (
    compact_name_text,
    name_key,
    number_word_overlap,
)
from image_correction.knowledge_text_projection import fold_lexical_text
from image_correction.prompt_segments import PromptSegment, PromptSegmentationError, segment_prompt
from image_correction.prompts import ParseStatus, PromptEnvelope, PromptFormat
from image_correction.requirement_ledger import (
    ExtractionMethod,
    LedgerRequirement,
    RequirementLedger,
    planner_segments,
)
from image_correction.reviewed_ledger import ReviewedLedgerError, reviewed_negative_scope

# The values of ``generation_pipeline.retrieval.name_numerals`` (config mirrors them).
NameNumerals = Literal["record_match", "refuse"]
# Safety-bound: the gate's cardinal number words folded like a name key, the words whose
# overlap ``number_word_overlap`` refuses (derived from the gate's tables, no second list).
_CARDINAL_KEYS: Final = frozenset(fold_lexical_text(word) for word in cardinal_number_words())
# Protocol-bound exclusion and cap reason of an unproven negative scope.
NEGATION_SCOPE_UNPROVEN: Final[ExclusionReason] = "negation_scope_unproven"
# Safety-bound: characters ignored at the end of a segment when deciding whether a
# NEGATIVE span reaches it (the reviewed ledger strips the same set).
_SEGMENT_TAIL = " \t\r\n.!?"
# Safety-bound (R-239 rule c): the only requirement kinds that may overlap a waived number
# word; COUNT and ATTRIBUTE bind quantities, and NEGATIVE, IDENTITY and GLOBAL are refused
# (P3 name digits alone admit an IDENTITY naming exactly that ENTITY: ``_SenseScope.contains``).
_SENSE_CONTAINERS: Final = frozenset(
    {RequirementKind.ENTITY, RequirementKind.RELATION, RequirementKind.EVENT}
)
# Protocol-bound: the planner payload version that carries reply-local bindings.
_SENSE_PAYLOAD_VERSION: Final = "3"
# Safety-bound (I-NEG-1, decision 282g): the affirmative kinds whose span may account for
# a liftable cue ("drop earrings", "gluten-free"); every other kind lifts nothing.
_LIFT_CONTAINERS: Final = frozenset({RequirementKind.ENTITY, RequirementKind.ATTRIBUTE})


@dataclass(frozen=True, slots=True)
class GenerationKeywordExtraction(KeywordExtraction):
    """``KeywordExtraction`` plus the words each requested keyword's ledger waived.

    ``waived_numbers`` maps a requested candidate's requirement id to the number skeletons
    the roster subject gate may lift for that same ENTITY text (R-239); ``waived_cues`` to
    the liftable cue skeletons the ledger accounted for in it (282g); ``waived_digits`` to
    the name digit runs and ``name_keys`` to the ``name-key-v1`` key of its ENTITY (P3).
    """

    waived_numbers: Mapping[str, frozenset[str]] = field(
        default_factory=lambda: MappingProxyType({})
    )
    waived_cues: Mapping[str, frozenset[str]] = field(default_factory=lambda: MappingProxyType({}))
    waived_digits: Mapping[str, frozenset[str]] = field(
        default_factory=lambda: MappingProxyType({})
    )
    name_keys: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))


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
    (tags, JSON, XML) also keeps the reviewed path-wide scope, whose declarations can sit on
    an ancestor key; the ledger-bound cue lift applies to prose only. Raises
    ``NegationScopeUnprovenError`` when the prompt is not strictly parsed in its declared
    format, a requirement has no offsets inside one segment, or a dependency is unknown.
    """

    scope = set(ledger_negative_scope(ledger, original=original))
    if original.declared_format is not PromptFormat.NATURAL_LANGUAGE:
        try:
            scope.update(
                reviewed_negative_scope(ledger, original=original, settings=planner_settings)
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


@dataclass(frozen=True, slots=True)
class _CueAccount:
    """Where the ledger accounts for a denial cue (I-NEG-1).

    ``negatives`` are the spans of NEGATIVE requirements with a dependency; any cue inside
    one that reaches the end of its segment is bound. ``lifts`` are affirmative ENTITY or
    ATTRIBUTE spans with no negative-scope overlap; only a liftable cue inside one is
    accounted ("drop earrings", "gluten-free bread"). ``lifts`` is empty unless the prompt
    is natural language and no requirement is user-typed (STRUCTURED): a typed tag or key
    is no planner decision, so "entity:drop earrings" keeps its refusal.
    """

    negatives: tuple[tuple[int, int], ...]
    lifts: tuple[tuple[int, int], ...]


def _cue_account(
    ledger: RequirementLedger, original: PromptEnvelope, scope: frozenset[str]
) -> _CueAccount:
    spans: dict[str, tuple[int, int]] = {}
    for item in ledger.requirements:
        start, end = item.source.start, item.source.end
        if start is None or end is None:
            raise NegationScopeUnprovenError("ledger_source_offsets_missing")
        spans[item.id] = (start, end)
    requirements = ledger.requirements
    negatives = tuple(
        spans[item.id]
        for item in requirements
        if item.kind is RequirementKind.NEGATIVE and item.depends_on
    )
    planner_made = original.declared_format is PromptFormat.NATURAL_LANGUAGE and all(
        item.source.extraction_method is not ExtractionMethod.STRUCTURED for item in requirements
    )
    if not planner_made:
        return _CueAccount(negatives=negatives, lifts=())
    scoped = [spans[identifier] for identifier in scope if identifier in spans]
    lifts = tuple(
        (start, end)
        for item in requirements
        if item.kind in _LIFT_CONTAINERS and item.id not in scope
        for start, end in (spans[item.id],)
        if not any(start < high and low < end for low, high in scoped)
    )
    return _CueAccount(negatives=negatives, lifts=lifts)


def _lifted(cue: tuple[int, int, str | None], lifts: tuple[tuple[int, int], ...]) -> bool:
    start, end, key = cue
    return key is not None and any(low <= start and end <= high for low, high in lifts)


def _accounted(cue: tuple[int, int, str | None], account: _CueAccount, tail: int) -> bool:
    start, end, _ = cue
    if any(low <= start and end <= high and high >= tail for low, high in account.negatives):
        return True
    return _lifted(cue, account.lifts)


def _segment_cues(raw: str, low: int, high: int) -> tuple[tuple[int, int, str | None], ...]:
    return tuple((low + start, low + end, key) for start, end, key in denial_cues(raw[low:high]))


def _clauses_screened(
    raw: str,
    spans: tuple[tuple[int, int], ...],
    segments: tuple[tuple[int, int], ...],
    account: _CueAccount,
) -> bool:
    """Every denial cue of every segment holding one of ``spans`` is accounted for by the
    ledger (I-NEG-1); an unbound cue, or no span, is no proof."""

    if not spans:
        return False
    for start, end in spans:
        holding = [bounds for bounds in segments if bounds[0] <= start and end <= bounds[1]]
        if not holding:
            return False
        for low, high in holding:
            tail = _segment_end(raw, low, high)
            if not all(_accounted(cue, account, tail) for cue in _segment_cues(raw, low, high)):
                return False
    return True


def _cue_waiver(
    raw: str,
    *,
    spans: tuple[tuple[int, int], ...],
    segments: tuple[tuple[int, int], ...],
    account: _CueAccount,
) -> CueWaiver | None:
    """The liftable cues of a query the ledger accounted for, like ``number_waiver`` rule f.

    A cue is lifted only at the exact offsets and skeleton the gate finds in the whole
    segment, inside a lift span; a skeleton is lifted by word (normalized query, roster
    subject) only when every occurrence in the separate and merged spans was lifted.
    """

    if not account.lifts or not spans:
        return None
    lifted = {
        cue
        for low, high in segments
        for cue in _segment_cues(raw, low, high)
        if _lifted(cue, account.lifts)
    }
    waived: list[frozenset[tuple[int, int]]] = []
    words: set[str] = set()
    refused: set[str] = set()

    def sweep(low: int, high: int) -> frozenset[tuple[int, int]]:
        kept: set[tuple[int, int]] = set()
        for start, end, key in denial_cues(raw[low:high]):
            if key is None:
                continue
            if (low + start, low + end, key) in lifted:
                kept.add((start, end))
                words.add(key)
            else:
                refused.add(key)
        return frozenset(kept)

    waived.extend(sweep(low, high) for low, high in spans)
    for low, high in _merged(spans):
        sweep(low, high)
    words -= refused
    if not words:
        return None
    return CueWaiver(spans=tuple(waived), words=frozenset(words))


def _merged(spans: tuple[tuple[int, int], ...]) -> list[tuple[int, int]]:
    """The merged spans the normalized query is joined from (``auto_reference_keywords._query``)."""

    merged: list[list[int]] = []
    for low, high in sorted(spans):
        if merged and low <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], high)
        else:
            merged.append([low, high])
    return [(low, high) for low, high in merged]


def _sense_provenance(ledger: RequirementLedger) -> bool:
    """Rule a: every requirement is user-typed, or the planner reply is payload v3."""

    return ledger.planner_payload_version == _SENSE_PAYLOAD_VERSION or all(
        item.source.extraction_method is ExtractionMethod.STRUCTURED for item in ledger.requirements
    )


@dataclass(frozen=True, slots=True)
class _SenseScope:
    """Rules a, c and d for one ENTITY: where a waived token may lie and what may hold it."""

    entity_id: str
    entity: tuple[int, int]
    segment: tuple[int, int]
    located: tuple[tuple[int, int, LedgerRequirement], ...]
    negative: frozenset[str]

    def contains(self, start: int, end: int, *, naming: bool = False) -> bool:
        """Rule c: inside the ENTITY span, held only by sense containers, that ENTITY alone.

        With ``naming`` (P3 name digits only) an IDENTITY that names exactly this ENTITY (the
        same span, depending on it alone) confirms the name instead of refusing the digit.
        """

        first, last = self.entity
        if not first <= start < end <= last:
            return False
        overlapping = [
            (low, high, item) for low, high, item in self.located if low < end and start < high
        ]
        for low, high, item in overlapping:
            if item.id in self.negative:
                return False
            if item.kind in _SENSE_CONTAINERS:
                continue
            if not (
                naming
                and item.kind is RequirementKind.IDENTITY
                and (low, high) == self.entity
                and item.depends_on == (self.entity_id,)
            ):
                return False
        entities = [item.id for _, _, item in overlapping if item.kind is RequirementKind.ENTITY]
        return entities == [self.entity_id]


def _sense_scope(
    ledger: RequirementLedger,
    entity: LedgerRequirement,
    *,
    original: PromptEnvelope,
    spans: tuple[tuple[int, int], ...],
    segments: tuple[tuple[int, int], ...],
    negative: frozenset[str],
) -> _SenseScope | None:
    """Rules a and d plus the located ENTITY and its one segment; None when unprovable.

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
    return _SenseScope(entity.id, (first, last), holding[0], tuple(located), negative)


def number_waiver(
    ledger: RequirementLedger,
    entity: LedgerRequirement,
    *,
    original: PromptEnvelope,
    spans: tuple[tuple[int, int], ...],
    segments: tuple[tuple[int, int], ...],
    negative: frozenset[str],
    record_match: bool = False,
    key: str | None = None,
) -> NumberWaiver | None:
    """The number words of ``entity``'s query whose ledger sense is proven (rules a-e).

    ``spans`` are the query's raw spans in ``original``; ``segments`` the planner segment
    bounds. Returns None when nothing is waived, so the gate refuses every number word.
    Trust and the prompt digest are checked again here, so no caller can skip them.
    With ``record_match`` (decision 380) a token in name form is waived only when ``key``,
    the ENTITY's ``name-key-v1`` key, exists, an IDENTITY naming exactly the ENTITY does not
    veto it, and the waiver is ``named`` (the keyword must then be matched to a label).
    """

    scope = _sense_scope(
        ledger, entity, original=original, spans=spans, segments=segments, negative=negative
    )
    if scope is None:
        return None
    raw = original.raw_content
    whole = {
        (scope.segment[0] + start, scope.segment[0] + end, skeleton)
        for start, end, skeleton in number_tokens(raw[scope.segment[0] : scope.segment[1]])
    }

    name_formed: set[str] = set()

    def proven(start: int, end: int, skeleton: str) -> bool:
        if (start, end, skeleton) not in whole:
            return False
        form = number_position_form(raw, start, end, entity=scope.entity, segment=scope.segment)
        if form is None:
            return False
        if form == "name" and record_match:
            if key is None or not scope.contains(start, end, naming=True):
                return False
            name_formed.add(skeleton)
            return True
        return scope.contains(start, end)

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
    for low, high in _merged(spans):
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
    return NumberWaiver(
        spans=tuple(waived), words=frozenset(words), named=bool(name_formed & words)
    )


def name_digit_waiver(
    ledger: RequirementLedger,
    entity: LedgerRequirement,
    *,
    original: PromptEnvelope,
    spans: tuple[tuple[int, int], ...],
    segments: tuple[tuple[int, int], ...],
    negative: frozenset[str],
) -> tuple[NameDigitWaiver, str] | None:
    """The name digit runs of ``entity``'s query and the ENTITY's name key (P3).

    Rules a-d and f as for ``number_waiver``; rule e is the gate's ``digit_in_name_position``
    veto. A waiver exists only when the ENTITY's own text has a ``name-key-v1`` key, which
    the keyword then carries so the knowledge service can match it to an approved label.
    """

    scope = _sense_scope(
        ledger, entity, original=original, spans=spans, segments=segments, negative=negative
    )
    if scope is None:
        return None
    raw = original.raw_content
    key = name_key(raw[scope.entity[0] : scope.entity[1]])
    if key is None:
        return None

    def proven(start: int, end: int) -> bool:
        return scope.contains(start, end, naming=True) and digit_in_name_position(
            raw, start, end, entity=scope.entity, segment=scope.segment
        )

    waived: list[frozenset[tuple[int, int]]] = []
    words: set[str] = set()
    refused: set[str] = set()
    for low, high in spans:
        kept: set[tuple[int, int]] = set()
        for start, end in digit_runs(raw[low:high]):
            if proven(low + start, low + end):
                kept.add((start, end))
                words.add(raw[low + start : low + end])
            else:
                refused.add(raw[low + start : low + end])
        waived.append(frozenset(kept))
    for low, high in _merged(spans):
        for start, end in digit_runs(raw[low:high]):
            run = raw[low + start : low + end]
            (words if proven(low + start, low + end) else refused).add(run)
    words -= refused
    if not words:
        return None
    return NameDigitWaiver(spans=tuple(waived), words=frozenset(words)), key


def extract_generation_keywords(
    ledger: RequirementLedger,
    *,
    original: PromptEnvelope,
    planner_settings: RequirementPlannerSettings,
    gate: KeywordGate,
    max_keywords: int,
    name_numerals: NameNumerals,
) -> GenerationKeywordExtraction:
    """Return the admitted ENTITY keywords of a trusted generation ledger in ledger order.

    ``name_numerals`` is ``generation_pipeline.retrieval.name_numerals``: ``record_match``
    builds ``name_digit_waiver`` for each keyword, ``refuse`` never lifts a digit.
    """

    if type(max_keywords) is not int or max_keywords < 1:
        raise ValueError("max_keywords must be a positive integer")
    if name_numerals not in get_args(NameNumerals):
        raise ValueError("name_numerals must be record_match or refuse")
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
        account = _cue_account(ledger, original, negative)
    except (NegationScopeUnprovenError, PromptSegmentationError):
        return GenerationKeywordExtraction(
            candidates=(), excluded=(), failure=NEGATION_SCOPE_UNPROVEN
        )
    segment_bounds = tuple((item.start, item.end) for item in segments)
    raw = original.raw_content
    excluded: list[AutoExcludedRequirement] = []
    candidates: list[KeywordCandidate] = []
    waived_numbers: dict[str, frozenset[str]] = {}
    waived_cues: dict[str, frozenset[str]] = {}
    waived_digits: dict[str, frozenset[str]] = {}
    name_keys: dict[str, str] = {}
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
            and not _clauses_screened(raw, query.spans, segment_bounds, account)
        ):
            reason = NEGATION_SCOPE_UNPROVEN
        waiver: NumberWaiver | None = None
        lift: CueWaiver | None = None
        named: tuple[NameDigitWaiver, str] | None = None
        entity_key: str | None = None
        if reason is None:
            if query.spans:
                if (
                    name_numerals == "record_match"
                    and entity.source.start is not None
                    and entity.source.end is not None
                ):
                    entity_text = raw[entity.source.start : entity.source.end]
                    entity_key = name_key(entity_text)
                    if entity_key is not None and (
                        entity_key not in compact_name_text(query.text)
                        or number_word_overlap(entity_text, _CARDINAL_KEYS)
                    ):
                        # The service refuses a key its query does not hold, and a worded
                        # numeral another number word overlaps ("Fourteen" is "Four Teen")
                        # has an ambiguous boundary the label side cannot refuse.
                        entity_key = None
                waiver = number_waiver(
                    ledger,
                    entity,
                    original=original,
                    spans=query.spans,
                    segments=segment_bounds,
                    negative=negative,
                    record_match=name_numerals == "record_match",
                    key=entity_key,
                )
                lift = _cue_waiver(raw, spans=query.spans, segments=segment_bounds, account=account)
                if name_numerals == "record_match":
                    named = name_digit_waiver(
                        ledger,
                        entity,
                        original=original,
                        spans=query.spans,
                        segments=segment_bounds,
                        negative=negative,
                    )
                if named is not None and named[1] not in compact_name_text(query.text):
                    # The service refuses a key its query does not hold; keep the refusal.
                    named = None
            refusal = keyword_refusal(
                raw_texts,
                query.text,
                gate,
                waiver=waiver,
                cue_waiver=lift,
                digit_waiver=None if named is None else named[0],
            )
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
        if status == "request" and lift is not None:
            waived_cues[entity.id] = lift.words
        if status == "request" and named is not None:
            waived_digits[entity.id] = named[0].words
            name_keys[entity.id] = named[1]
        elif status == "request" and waiver is not None and waiver.named and entity_key:
            name_keys[entity.id] = entity_key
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
        waived_cues=MappingProxyType(waived_cues),
        waived_digits=MappingProxyType(waived_digits),
        name_keys=MappingProxyType(name_keys),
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
    carries a denial cue. A segment holding a denial cue denies all of its members unless
    the ledger accounts for every cue in it (``_accounted``): the prompt is natural
    language and each located cue lies inside a NEGATIVE span that has a dependency and
    reaches the end of the segment, or is a liftable cue inside a lift span (so "kitchen"
    in "a kitchen with no microwave" stays admissible, but a cue the planner left unbound,
    a cue that cannot be located or a structured prompt keeps the whole segment denied). A
    segment with no cue still denies its negative-scope members. ``None`` when the
    negative scope cannot be proven (the caller admits no extra then).
    """

    try:
        scope = generation_negative_scope(
            ledger, original=original, planner_settings=planner_settings
        )
        segments = planner_segments(
            original, max_atomic_excerpt_units=planner_settings.max_atomic_excerpt_units
        )
        account = _cue_account(ledger, original, scope)
    except (NegationScopeUnprovenError, PromptSegmentationError):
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
        tail = _segment_end(raw, segment.start, segment.end)
        cues = _segment_cues(raw, segment.start, segment.end)
        if cues and not (prose and all(_accounted(cue, account, tail) for cue in cues)):
            # A cue the ledger does not account for leaves its reach unknown: the whole
            # segment is denied, on both sides of the cue (the planner's typing decides
            # only what it binds).
            denied.update(members)
        elif in_scope and not cues:
            denied.update(in_scope)
    return tuple(item.text for item in requirements if item.id in denied)


__all__ = [
    "NEGATION_SCOPE_UNPROVEN",
    "GenerationKeywordExtraction",
    "NameNumerals",
    "NegationScopeUnprovenError",
    "extract_generation_keywords",
    "generation_negative_scope",
    "ledger_negative_scope",
    "name_digit_waiver",
    "number_waiver",
    "original_denied_texts",
]
