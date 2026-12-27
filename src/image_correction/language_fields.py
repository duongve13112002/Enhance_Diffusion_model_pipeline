"""Validate model-declared language fields and the configured reader authority.

Quotes bind by exact NFC occurrence and raw offsets. Schema, IDs, controls and wire limits
are deterministic; quantity, polarity, noun identity, relation and image index come from the
model. A missing reading grants no authority. A legacy digit-proof flag never attests alone.
"""

from __future__ import annotations

import hashlib
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Literal

from image_correction.audit_plan import RequirementKind
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.model_artifacts import QWEN4_LMF691_MODEL_ID
from image_correction.paths import ProjectPaths
from image_correction.prompt_segments import (
    PromptSegment,
    nfc_occurrences,
    segment_prompt,
)
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import (
    CONTEXTUAL_PLANNER_PAYLOAD_VERSION,
    CheckedNegations,
    CountScope,
    LanguageCountRecord,
    LanguageFieldsRecord,
    LanguageImageRecord,
    LanguageItemRecord,
    LanguageRelationRecord,
    LanguageShapeRecord,
    PlannerRequirementItem,
    RelationAnchorRole,
    RequirementLedger,
    RequirementPlannerPayload,
    planner_add_anchor_index,
    planner_relation_binding_problem,
)
from image_correction.vlm_provider_ids import PROVIDER_GEMINI, PROVIDER_LOCAL

LanguageFieldsMode = Literal["off", "required"]
LANGUAGE_FIELDS_MODES: Final[tuple[str, ...]] = ("off", "required")

# Protocol-bound: refuse controls, format controls and surrogates in transported evidence.
_REFUSED_CATEGORIES: Final = frozenset({"Cc", "Cf", "Cs"})


class FieldStatus(StrEnum):
    """What the structural check says about one item's fields."""

    OK = "ok"
    ABSENT = "absent"  # the item carries no polarity (a v7 reply, or a model that left it out)
    UNKNOWN = "unknown"  # the model said it could not tell
    MIXED = "mixed"  # the model said the item mixes wanted and denied content
    REFUSED = "refused"  # a structural check failed; ``reasons`` names it


class SegmentShape(StrEnum):
    AFFIRMATIVE = "affirmative"  # every item checked and affirmative
    REMOVAL_ONLY = "removal_only"  # contains model-declared exclusions, every item checked
    UNPROVEN = "unproven"  # an item has no (or an unknown) polarity
    REFUSED = "refused"  # mixed, contradictory or a failed structural check


class ReaderVerdict(StrEnum):
    """A second, differently-prompted reader's verdict on the SEGMENT (never on the fields)."""

    AFFIRMED = "affirmed"
    NEGATED = "negated"
    ABSENT = "absent"


class AuthorityScope(StrEnum):
    NON_REMOVAL = "non_removal"
    REMOVAL_ONLY = "removal_only"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class CountReading:
    basis: str
    value: int
    value_high: int | None
    unit: str
    # Historical diagnostic only; current code never derives a value from quote digits.
    digit_bound: bool
    # The item's verbatim quote of the thing counted (wire-v11); ``None`` on an older reply.
    noun: str | None = None
    scope: CountScope | None = None


@dataclass(frozen=True, slots=True)
class RelationReading:
    """The model's checked relation of a RELATION item (G7b).

    ``anchor`` is the reply position of the ENTITY item the model named as the anchor; it was
    checked to sit in the item's ``depends_on`` and to be located in the prompt.
    """

    relation: str
    anchor: int
    anchor_role: RelationAnchorRole | None = None


@dataclass(frozen=True, slots=True)
class ItemVerdict:
    index: int
    segment: int
    status: FieldStatus
    reasons: tuple[str, ...]
    polarity: str | None
    span: tuple[int, int] | None
    quote_span: tuple[int, int] | None
    count: CountReading | None
    image_index: int | None
    plain_noun_phrase: bool | None
    relation: RelationReading | None = None
    negation_evidence: CheckedNegations | None = None


@dataclass(frozen=True, slots=True)
class FieldsEvaluation:
    items: tuple[ItemVerdict, ...]
    shapes: Mapping[int, SegmentShape]
    language: tuple[str, ...] | None


@dataclass(frozen=True, slots=True)
class AuthorityDecision:
    scope: AuthorityScope
    reason: str


# ---------------------------------------------------------------------------------------------
def _clean(text: str) -> bool:
    """No character of a refused category (a plain space and the layout whitespace pass)."""

    return all(
        character in " \t\n\r" or unicodedata.category(character) not in _REFUSED_CATEGORIES
        for character in text
    )


def _unique_span(raw: str, needle: str) -> tuple[int, int] | Literal["ambiguous"] | None:
    """The raw span of the one exact NFC occurrence, or its binding failure."""

    hits = nfc_occurrences(raw, needle) if _clean(raw) else ()
    if not hits:
        return None
    return hits[0] if len(hits) == 1 else "ambiguous"


# (complete source text, start and end of the item's segment in that text)
QuoteWindow = tuple[str, int, int]


def _quote_problem(
    raw: str, quote: str, span: tuple[int, int] | None, window: QuoteWindow | None
) -> Literal["not_in_segment", "ambiguous", "off_item"] | None:
    """Require one exact NFC quote in the supplied source window, without proximity rules."""

    text = raw if window is None else window[0]
    located = _unique_span(text, quote)
    if located is None:
        return "not_in_segment"
    return "ambiguous" if located == "ambiguous" else None


def _quote_shape_problem(quote: str, max_characters: int) -> str | None:
    if not quote.strip():
        return "quote_blank_or_padded"
    if len(quote) > max_characters:
        return "quote_too_long"
    if not _clean(quote):
        return "quote_forbidden_character"
    return None


_FIELD_NAMES: Final = (
    "polarity",
    "negation_quote",
    "negation_evidence",
    "count_basis",
    "count_value",
    "count_value_high",
    "count_unit",
    "count_quote",
    "count_noun_quote",
    "count_scope",
    "image_index",
    "image_index_quote",
    "plain_noun_phrase",
    "relation_type",
    "relation_anchor",
    "relation_anchor_role",
)


def item_has_fields(item: PlannerRequirementItem) -> bool:
    return any(getattr(item, name) is not None for name in _FIELD_NAMES)


def payload_has_fields(payload: RequirementPlannerPayload) -> bool:
    """Whether the reply carries any wire-v8 field (an item field or the root ``language``)."""

    return payload.language is not None or any(
        item_has_fields(item) for item in payload.requirements
    )


def refuse_ignored_fields(payload: RequirementPlannerPayload, mode: str) -> bool:
    """True when the reply must be refused: fields present under a profile that said ``off``.

    An ignored value is never silently kept (decision 315): a reply that carries fields the profile
    did not ask for is a schema failure of that attempt, not an item with authority.
    """

    if mode not in LANGUAGE_FIELDS_MODES:
        raise ValueError("language fields mode must be off or required")
    if mode == "off" and payload.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
        # A counted removal needs its exact number and noun quote even without a language record.
        intrinsic_count_fields = {
            "count_basis",
            "count_value",
            "count_unit",
            "count_quote",
            "count_noun_quote",
        }
        return payload.language is not None or any(
            getattr(item, name) is not None
            for item in payload.requirements
            for name in _FIELD_NAMES
            if item.role != "counted_removal" or name not in intrinsic_count_fields
        )
    return mode == "off" and payload_has_fields(payload)


def _digits_problem(quote: str, expected: Sequence[int]) -> tuple[str | None, bool]:
    """Legacy image-reader API: validate model integer types, never read quote numerals.

    The second result is the retired digit-attestation flag and cannot grant authority.
    Quote occurrence and image-index range remain checked by the calling contract.
    """

    if not quote.strip() or not _clean(quote):
        return "quote_invalid", False
    if not expected or any(type(value) is not int or value < 0 for value in expected):
        return "model_value_invalid", False
    return None, False


def _content_span(raw: str, span: tuple[int, int]) -> tuple[int, int]:
    """``span`` without the layout whitespace a padded quote carries at either end."""

    piece = raw[span[0] : span[1]]
    return span[0] + len(piece) - len(piece.lstrip()), span[1] - (len(piece) - len(piece.rstrip()))


def _noun_problem(item: PlannerRequirementItem, max_quote: int) -> str | None:
    """Validate the model's noun quote without deriving quantity or identity from spelling."""

    noun = item.count_noun_quote
    if noun is None:
        return "count_noun_missing"
    problem = _quote_shape_problem(noun, max_quote)
    if problem is not None:
        return problem
    located = _unique_span(item.excerpt, noun)
    if located is None:
        return "count_noun_not_in_item"
    if isinstance(located, str):
        return "count_noun_ambiguous"
    # Decision 940: the verifier is shown the noun, never the number. A noun quote that shares
    # characters with the count quote can carry the quantity ("three horses"), so it is refused by
    # span overlap (position only, no word is read). A count quote outside the excerpt cannot
    # overlap a noun quote inside it.
    counted = None if item.count_quote is None else _unique_span(item.excerpt, item.count_quote)
    if isinstance(counted, tuple):
        noun_span = _content_span(item.excerpt, located)
        count_span = _content_span(item.excerpt, counted)
        if count_span[0] < noun_span[1] and noun_span[0] < count_span[1]:
            return "count_noun_overlaps_count_quote"
    return None


def _count_problem(
    item: PlannerRequirementItem,
    raw: str,
    span: tuple[int, int] | None,
    max_quote: int,
    window: QuoteWindow | None = None,
) -> tuple[str | None, CountReading | None]:
    group = (item.count_basis, item.count_value, item.count_unit, item.count_quote)
    if all(part is None for part in group) and item.count_value_high is None:
        return ("count_incomplete", None) if item.count_noun_quote is not None else (None, None)
    if any(part is None for part in group):
        return "count_incomplete", None
    assert item.count_basis is not None and item.count_value is not None
    assert item.count_unit is not None and item.count_quote is not None
    if (item.count_value_high is not None) != (item.count_basis == "range"):
        return "count_range_shape", None
    if item.count_value_high is not None and item.count_value_high < item.count_value:
        return "count_range_order", None
    if item.kind not in {RequirementKind.COUNT, RequirementKind.ENTITY, RequirementKind.ATTRIBUTE}:
        return "count_on_wrong_kind", None
    problem = _quote_shape_problem(item.count_quote, max_quote)
    if problem is not None:
        return problem, None
    where = _quote_problem(raw, item.count_quote, span, window)
    if where is not None:
        return f"count_quote_{where}", None
    noun_problem = _noun_problem(item, max_quote)
    if noun_problem is not None:
        return noun_problem, None
    noun = item.count_noun_quote
    return None, CountReading(
        item.count_basis,
        item.count_value,
        item.count_value_high,
        item.count_unit,
        False,
        noun,
        item.count_scope
        if item.polarity == "affirmative" and item.count_scope != "inapplicable"
        else None,
    )


def _image_problem(
    item: PlannerRequirementItem,
    raw: str,
    span: tuple[int, int] | None,
    max_quote: int,
    window: QuoteWindow | None = None,
) -> str | None:
    if item.image_index is None and item.image_index_quote is None:
        return None
    if item.image_index is None or item.image_index_quote is None:
        return "image_incomplete"
    if item.plain_noun_phrase:
        return "image_index_beside_plain_noun_phrase"
    problem = _quote_shape_problem(item.image_index_quote, max_quote)
    if problem is not None:
        return problem
    where = _quote_problem(raw, item.image_index_quote, span, window)
    if where is not None:
        return f"image_quote_{where}"
    return None


def _relation_problem(
    item: PlannerRequirementItem,
    items: Sequence[PlannerRequirementItem],
    spans: Sequence[tuple[int, int] | None],
    span: tuple[int, int] | None,
) -> tuple[str | None, RelationReading | None]:
    """Check the relation fields of one item by position; structure only, no word is read.

    Both fields or neither; only a RELATION item states them; the anchor is an item of the same
    reply that the item lists in ``depends_on`` (the payload validator already admits only ENTITY
    items there) and is located in the prompt.
    """

    problem = planner_relation_binding_problem(item, item.depends_on or (), len(items))
    if problem is not None or item.relation_anchor is None or item.relation_type is None:
        return problem, None
    anchor = item.relation_anchor
    if span is None or spans[anchor] is None:
        return "relation_anchor_not_located", None
    role = item.relation_anchor_role
    if role is not None and planner_add_anchor_index(item, items) != anchor:
        return "relation_anchor_role_unbound", None
    return None, RelationReading(item.relation_type, anchor, role)


def segment_windows(prompt: str, segments: Sequence[PromptSegment]) -> Mapping[int, QuoteWindow]:
    """Bind field quotes against the complete source, without an adjacency policy."""

    return {segment.index: (prompt, segment.start, segment.end) for segment in segments}


def _bind_negations(
    item: PlannerRequirementItem,
    source: str,
    offset: int,
    limit: int,
    reasons: list[str],
) -> CheckedNegations | None:
    """Bind the entire inventory on one source, including cues outside a contextual row."""
    evidence = item.negation_evidence
    if evidence is None:
        return None
    spans: list[tuple[int, int]] = []
    for quote in evidence.quotes:
        problem = _quote_shape_problem(quote, limit)
        hit = None if problem else _unique_span(source, quote)
        if problem:
            reasons.append(problem)
        elif hit is None:
            reasons.append("quote_not_in_segment")
        elif hit == "ambiguous" or (spans and spans[-1][1] > hit[0] + offset):
            reasons.append("quote_ambiguous")
        else:
            spans.append((hit[0] + offset, hit[1] + offset))
    if len(spans) != evidence.count:
        return None
    return CheckedNegations(complete=evidence.complete, count=evidence.count, spans=tuple(spans))


def evaluate_fields(
    payload: RequirementPlannerPayload,
    segment_texts: Mapping[int, str],
    *,
    max_quote_characters: int,
    windows: Mapping[int, QuoteWindow] | None = None,
    owner_spans: tuple[tuple[int, int] | None, ...] | None = None,
) -> FieldsEvaluation:
    """Check every item's fields against the segment texts; the result is data, never a raise.

    Segment texts are the planner segments the reply was projected over. An item whose segment is
    unknown, or whose excerpt cannot be located exactly once, is ``REFUSED`` (it has no span, so it
    can prove nothing). ``windows`` supplies the complete prompt for field-quote binding;
    source segmentation never limits the distance between a model item and its evidence.
    """

    if type(max_quote_characters) is not int or max_quote_characters < 1:
        raise ValueError("max_quote_characters must be a positive integer")
    items = payload.requirements
    contextual = payload.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION
    spans: list[tuple[int, int] | None] = []
    for index, item in enumerate(items):
        raw = segment_texts.get(item.segment)
        if contextual:
            owner = (
                owner_spans[index] if owner_spans is not None and index < len(owner_spans) else None
            )
            if (
                owner is not None
                and raw is not None
                and (
                    not 0 <= owner[0] < owner[1] <= len(raw)
                    or unicodedata.normalize("NFC", raw[owner[0] : owner[1]])
                    != unicodedata.normalize("NFC", item.excerpt)
                )
            ):
                owner = None
            spans.append(owner)
        else:
            located = None if raw is None else _unique_span(raw, item.excerpt)
            spans.append(located if isinstance(located, tuple) else None)
    verdicts: list[ItemVerdict] = []
    for index, item in enumerate(items):
        raw = segment_texts.get(item.segment)
        window = None if windows is None else windows.get(item.segment)
        span = spans[index]
        inventory_source = raw if window is None else window[0]
        inventory_offset = 0 if window is None else -window[1]
        checked: CheckedNegations | None = None
        quote_offset = inventory_offset
        if contextual:
            window = None
            raw = None if raw is None or span is None else raw[span[0] : span[1]]
            quote_offset = 0 if span is None else span[0]
        reasons: list[str] = []
        quote_span: tuple[int, int] | None = None
        count: CountReading | None = None
        relation: RelationReading | None = None
        status = FieldStatus.OK
        if item.polarity is None:
            status = FieldStatus.ABSENT
            if item_has_fields(item):
                reasons.append("polarity_missing")
        elif item.polarity == "unknown":
            status = FieldStatus.UNKNOWN
        elif item.polarity == "mixed":
            status = FieldStatus.MIXED
        if raw is None or span is None:
            reasons.append("item_not_located")
        if raw is not None and status in {FieldStatus.OK, FieldStatus.MIXED} and item.polarity:
            negative = item.polarity in {"negative", "mixed"}
            if (
                item.kind is RequirementKind.NEGATIVE
                and item.requested_edit
                and item.polarity == "affirmative"
            ):
                reasons.append("requested_edit_beside_affirmative")
            if item.kind is RequirementKind.NEGATIVE and item.polarity == "affirmative":
                reasons.append("negative_kind_affirmative")
            quote_present = item.negation_quote is not None
            if item.negation_evidence is not None:
                quote_present = bool(item.negation_evidence.quotes)
                if inventory_source is not None:
                    checked = _bind_negations(
                        item, inventory_source, inventory_offset, max_quote_characters, reasons
                    )
                    if checked is not None and checked.spans:
                        quote_span = checked.spans[0]
            if negative and not quote_present:
                reasons.append("negation_quote_missing")
            if not negative and quote_present:
                reasons.append("quote_beside_affirmative")
            if item.negation_quote is not None:
                problem = _quote_shape_problem(item.negation_quote, max_quote_characters)
                source = raw if window is None else window[0]
                located = None if problem else _unique_span(source, item.negation_quote)
                if problem:
                    reasons.append(problem)
                elif located is None:
                    reasons.append("quote_not_in_segment")
                elif located == "ambiguous":
                    reasons.append("quote_ambiguous")
                else:
                    quote_span = (located[0] + quote_offset, located[1] + quote_offset)
        if raw is not None:
            problem, count = _count_problem(item, raw, span, max_quote_characters, window)
            if problem:
                reasons.append(problem)
            problem = _image_problem(item, raw, span, max_quote_characters, window)
            if problem:
                reasons.append(problem)
        problem, relation = _relation_problem(item, items, spans, span)
        if problem:
            reasons.append(problem)
        if reasons and status is not FieldStatus.ABSENT:
            status = FieldStatus.REFUSED
        elif reasons:
            status = FieldStatus.REFUSED if item_has_fields(item) else FieldStatus.ABSENT
        verdicts.append(
            ItemVerdict(
                index,
                item.segment,
                status,
                tuple(dict.fromkeys(reasons)),
                item.polarity,
                span,
                quote_span,
                count,
                item.image_index,
                item.plain_noun_phrase,
                relation,
                checked,
            )
        )
    _refuse_duplicate_conflicts(items, verdicts)
    shapes = _segment_shapes(items, verdicts)
    return FieldsEvaluation(
        tuple(verdicts), shapes, None if payload.language is None else tuple(payload.language)
    )


def _signature(item: PlannerRequirementItem) -> tuple[object, ...]:
    return (
        *(getattr(item, name) for name in _FIELD_NAMES if name != "plain_noun_phrase"),
        item.requested_edit,
    )


def _refuse_duplicate_conflicts(
    items: Sequence[PlannerRequirementItem], verdicts: list[ItemVerdict]
) -> None:
    """Two items on one segment span and kind must read alike; binding keeps the first, so a
    silent disagreement would let the affirmative one win (F8)."""

    groups: dict[tuple[int, tuple[int, int], str], list[int]] = {}
    for index, verdict in enumerate(verdicts):
        if verdict.span is not None:
            groups.setdefault((verdict.segment, verdict.span, items[index].kind.value), []).append(
                index
            )
    for members in groups.values():
        if len(members) > 1 and len({_signature(items[i]) for i in members}) > 1:
            for i in members:
                old = verdicts[i]
                verdicts[i] = ItemVerdict(
                    old.index,
                    old.segment,
                    FieldStatus.REFUSED,
                    (*old.reasons, "duplicate_span_conflict"),
                    old.polarity,
                    old.span,
                    old.quote_span,
                    old.count,
                    old.image_index,
                    old.plain_noun_phrase,
                    old.relation,
                    old.negation_evidence,
                )


def _segment_shapes(
    items: Sequence[PlannerRequirementItem], verdicts: Sequence[ItemVerdict]
) -> dict[int, SegmentShape]:
    by_segment: dict[int, list[ItemVerdict]] = {}
    for verdict in verdicts:
        by_segment.setdefault(verdict.segment, []).append(verdict)
    shapes: dict[int, SegmentShape] = {}
    for segment, members in by_segment.items():
        statuses = {v.status for v in members}
        if statuses & {FieldStatus.REFUSED, FieldStatus.MIXED}:
            shapes[segment] = SegmentShape.REFUSED
        elif statuses & {FieldStatus.ABSENT, FieldStatus.UNKNOWN}:
            shapes[segment] = SegmentShape.UNPROVEN
        else:
            negatives = [v for v in members if v.polarity == "negative"]
            if not negatives:
                shapes[segment] = SegmentShape.AFFIRMATIVE
            else:
                shapes[segment] = SegmentShape.REMOVAL_ONLY
    return shapes


# ---------------------------------------------------------------------------------------------
# Authority.
# ---------------------------------------------------------------------------------------------


def segment_authority(
    *,
    mode: str,
    shape: SegmentShape,
    produced_by: Sequence[tuple[str, str]],
    listed: Collection[tuple[str, str]],
    reader: ReaderVerdict,
) -> AuthorityDecision:
    """The scope a segment's fields can grant. ``NON_REMOVAL`` needs every condition at once.

    ``produced_by`` is the (provider id, model) of every attempt that produced the job's reply (the
    ledger's attempt list); ``listed`` the profile's attested identities. Several producers, none,
    or one that is not listed give no authority: fields from an unmeasured model are report-only.
    """

    if mode not in LANGUAGE_FIELDS_MODES:
        raise ValueError("language fields mode must be off or required")
    if mode == "off":
        return AuthorityDecision(AuthorityScope.NONE, "mode_off")
    if shape in {SegmentShape.REFUSED, SegmentShape.UNPROVEN}:
        return AuthorityDecision(AuthorityScope.NONE, f"segment_{shape.value}")
    identities = set(produced_by)
    if len(identities) != 1:
        return AuthorityDecision(AuthorityScope.NONE, "identity_missing_or_mixed")
    if next(iter(identities)) not in set(listed):
        return AuthorityDecision(AuthorityScope.NONE, "identity_unlisted")
    if shape is SegmentShape.AFFIRMATIVE:
        if reader is ReaderVerdict.AFFIRMED:
            return AuthorityDecision(AuthorityScope.NON_REMOVAL, "two_readers_agree")
        return AuthorityDecision(AuthorityScope.NONE, f"second_reader_{reader.value}")
    # REMOVAL_ONLY: a second reader that affirms the segment contradicts the planner.
    if reader is ReaderVerdict.AFFIRMED:
        return AuthorityDecision(AuthorityScope.NONE, "second_reader_affirmed_a_negation")
    return AuthorityDecision(AuthorityScope.REMOVAL_ONLY, "negation_group_checked")


CountStatus = Literal["attests", "unquantified", "never"]


def count_status(reading: CountReading | None, *, reader_agrees: bool) -> CountStatus:
    """Equality needs a total of single things and agreement from the model reader."""

    if reading is None or reading.basis != "total" or reading.unit != "single":
        return "never"
    if reading.value is None or reading.value < 1:
        return "never"
    return "attests" if reader_agrees else "unquantified"


# Protocol-bound: the kind label of the LMF-1 acceptance report an authority entry points to, and
# the largest report the profile validator will hash (a report is a small JSON summary).
LMF_REPORT_KIND: Final = "lmf1-report"
MAX_AUTHORITY_REPORT_BYTES: Final = 1_048_576


class LanguageFieldsAuthorityError(ValueError):
    """An authority entry whose report is missing, altered, failing or for another identity."""


# Protocol-bound: the measured and pinned weight digests an LMF-1 report records under
# ``artifacts`` (``scripts/lmf691_negation.py``, ``artifact_hashes``), per local weight file.
_ARTIFACT_NAMES: Final = ("gguf", "mmproj")


def _bind_artifacts(
    report: Mapping[str, object],
    provider_id: str,
    local_artifacts: tuple[str | None, str | None] | None,
    gemini_client_pin: str | None,
) -> None:
    """The report's recorded weights and client pin are the ones this runtime will run.

    A local identity is a model alias; only the measured GGUF and projector digests say which
    weights passed. Both must be measured, equal their recorded pins and equal the active vision
    pins, so a swapped file under the same alias never keeps the pass. A cloud identity has no
    weights: a cloud report that carries local digests is refused as an identity mix-up. A Gemini
    report must record the runtime's client pin (fail closed; decision pending user review).
    """

    artifacts = report.get("artifacts")
    if provider_id == PROVIDER_LOCAL:
        if local_artifacts is None:
            raise LanguageFieldsAuthorityError(
                "a local authority entry needs a composed local vision runtime to bind"
            )
        if not isinstance(artifacts, dict):
            raise LanguageFieldsAuthorityError("a local authority report records no artifacts")
        for name, active in zip(_ARTIFACT_NAMES, local_artifacts, strict=True):
            measured = artifacts.get(f"{name}_sha256")
            if (
                not isinstance(measured, str)
                or measured != artifacts.get(f"{name}_sha256_pinned")
                or measured != active
            ):
                raise LanguageFieldsAuthorityError(
                    f"the authority report's measured {name} sha256 is not the active runtime's"
                )
        return
    if isinstance(artifacts, dict) and any(
        artifacts.get(f"{name}{suffix}") is not None
        for name in _ARTIFACT_NAMES
        for suffix in ("_sha256", "_sha256_pinned")
    ):
        raise LanguageFieldsAuthorityError("a cloud authority report carries local weight hashes")
    if provider_id == PROVIDER_GEMINI and (
        gemini_client_pin is None or report.get("gemini_client_pin") != gemini_client_pin
    ):
        raise LanguageFieldsAuthorityError(
            "a gemini authority report must record the runtime's client pin"
        )


def verify_authority_entries(
    entries: Sequence[tuple[str, str, str, str]],
    paths: ProjectPaths,
    *,
    local_artifacts: tuple[str | None, str | None] | None,
    gemini_client_pin: str | None,
) -> tuple[tuple[str, str], ...]:
    """The ``(provider_id, model)`` identities a profile may list, each proven by its report.

    ``entries`` are ``(provider_id, model, report_path, report_sha256)``. The report is hashed as
    stored bytes and must name the same identity, be a passing, non-``report_only`` LMF-1 report,
    and record the weights (``local_artifacts``: the active vision GGUF and projector pins, or
    ``None`` without a local vision runtime) or client pin this runtime runs (``_bind_artifacts``).
    Anything else refuses the profile; there is no partial list and no silent drop.
    """

    listed: list[tuple[str, str]] = []
    for provider_id, model, report_path, expected in entries:
        if provider_id == PROVIDER_LOCAL and model == QWEN4_LMF691_MODEL_ID:
            raise LanguageFieldsAuthorityError(
                "the Qwen4 measurement cannot grant language authority"
            )
        try:
            location = paths.resolve_authority_report(report_path, require_exists=True)
            data = (
                location.read_bytes()
                if location.stat().st_size <= MAX_AUTHORITY_REPORT_BYTES
                else b""
            )
        except (OSError, ValueError) as error:
            raise LanguageFieldsAuthorityError("authority report is not readable") from error
        if not data or hashlib.sha256(data).hexdigest() != expected:
            raise LanguageFieldsAuthorityError("authority report differs from its pinned sha256")
        try:
            report = loads_bounded(data, max_depth=MAX_STORED_JSON_DEPTH)
        except ValueError as error:
            raise LanguageFieldsAuthorityError("authority report is not JSON") from error
        if (
            not isinstance(report, dict)
            or report.get("kind") != LMF_REPORT_KIND
            or report.get("report_only") is not False
            or report.get("passed") is not True
            or report.get("provider_id") != provider_id
            or report.get("model") != model
        ):
            raise LanguageFieldsAuthorityError(
                "authority report is not a passing LMF-1 report of this identity"
            )
        _bind_artifacts(report, provider_id, local_artifacts, gemini_client_pin)
        listed.append((provider_id, model))
    return tuple(listed)


def _count_record(
    verdict: ItemVerdict, segment_starts: Mapping[int, int]
) -> LanguageCountRecord | None:
    """The checked count of an item that is fully ``ok`` and located, else none (fail closed)."""

    reading = verdict.count
    start = segment_starts.get(verdict.segment)
    if (
        reading is None
        or verdict.status is not FieldStatus.OK
        or verdict.reasons
        or verdict.span is None
        or start is None
    ):
        return None
    return LanguageCountRecord(
        basis=reading.basis,  # type: ignore[arg-type]  # wire enum checked upstream
        value=reading.value,
        value_high=reading.value_high,
        unit=reading.unit,  # type: ignore[arg-type]
        digit_bound=reading.digit_bound,
        noun_quote=reading.noun,
        scope=reading.scope,
        start=start + verdict.span[0],
        end=start + verdict.span[1],
    )


def _image_record(
    verdict: ItemVerdict, segment_starts: Mapping[int, int]
) -> LanguageImageRecord | None:
    """The checked image number of an item that is fully ``ok`` and located, else none."""

    start = segment_starts.get(verdict.segment)
    if (
        verdict.image_index is None
        or verdict.status is not FieldStatus.OK
        or verdict.reasons
        or verdict.span is None
        or start is None
    ):
        return None
    return LanguageImageRecord(
        index=verdict.image_index, start=start + verdict.span[0], end=start + verdict.span[1]
    )


def _relation_record(
    verdict: ItemVerdict, verdicts: Sequence[ItemVerdict], segment_starts: Mapping[int, int]
) -> LanguageRelationRecord | None:
    """The checked relation of an item that is fully ``ok`` and located, with its anchor's span in
    the prompt, else none (fail closed)."""

    reading = verdict.relation
    if reading is None or verdict.status is not FieldStatus.OK or verdict.reasons:
        return None
    if verdict.span is None or not 0 <= reading.anchor < len(verdicts):
        return None
    anchor = verdicts[reading.anchor]
    base = segment_starts.get(anchor.segment)
    if anchor.span is None or base is None:
        return None
    role = reading.anchor_role if _affirmative_item(anchor) else None
    return LanguageRelationRecord(
        relation=reading.relation,  # type: ignore[arg-type]  # wire enum checked upstream
        anchor_start=base + anchor.span[0],
        anchor_end=base + anchor.span[1],
        anchor_role=role,
    )


def _affirmative_item(item: ItemVerdict | LanguageItemRecord) -> bool:
    return item.status == FieldStatus.OK and not item.reasons and item.polarity == "affirmative"


def _item_record(
    verdict: ItemVerdict, segment_starts: Mapping[int, int], verdicts: Sequence[ItemVerdict]
) -> LanguageItemRecord:
    """One item's stored verdict. The span is kept for every located item (whatever its status),
    so each item's own checked polarity remains available to its consumer."""

    base = segment_starts.get(verdict.segment)
    span = verdict.span
    bounds = None if span is None or base is None else (base + span[0], base + span[1])
    quote = verdict.quote_span
    negation_span = None
    if (
        base is not None
        and quote is not None
        and verdict.status is FieldStatus.OK
        and verdict.polarity == "negative"
    ):
        # The quote can be in a different segment. Preserve its checked prompt position.
        negation_span = (base + quote[0], base + quote[1])
    evidence = verdict.negation_evidence
    if base is None or verdict.status is not FieldStatus.OK or not evidence or not evidence.spans:
        evidence = None
    else:
        evidence = evidence.model_copy(
            update={"spans": tuple((base + a, base + b) for a, b in evidence.spans)}
        )
    return LanguageItemRecord(
        item=verdict.index,
        segment=verdict.segment,
        status=verdict.status.value,
        reasons=verdict.reasons,
        count=_count_record(verdict, segment_starts),
        image_index=_image_record(verdict, segment_starts),
        plain_noun_phrase=verdict.plain_noun_phrase,
        relation=_relation_record(verdict, verdicts, segment_starts),
        negation_span=negation_span,
        negation_evidence=evidence,
        polarity=verdict.polarity,  # type: ignore[arg-type]  # wire enum checked upstream
        start=None if bounds is None else bounds[0],
        end=None if bounds is None else bounds[1],
    )


def ledger_record(
    evaluation: FieldsEvaluation,
    *,
    max_quote_characters: int,
    segment_starts: Mapping[int, int] | None = None,
) -> LanguageFieldsRecord:
    """The ledger's compact copy of an evaluation: statuses, reason codes, shapes and counts.

    No quote or text is stored. A checked count keeps its reading and the item's span in the
    prompt (``segment_starts`` maps a segment index to its start offset), so a later stage binds it
    to a requirement by position; every other stage re-reads the prompt.
    """

    starts = {} if segment_starts is None else segment_starts
    return LanguageFieldsRecord(
        max_quote_characters=max_quote_characters,
        language=evaluation.language,
        items=tuple(
            _item_record(verdict, starts, evaluation.items) for verdict in evaluation.items
        ),
        shapes=tuple(
            LanguageShapeRecord(segment=segment, shape=shape.value)
            for segment, shape in sorted(evaluation.shapes.items())
        ),
    )


def attach_language_record(
    ledger: RequirementLedger,
    payload: RequirementPlannerPayload,
    original: PromptEnvelope,
    *,
    max_quote_characters: int,
    source_spans: tuple[tuple[int, int] | None, ...] | None = None,
) -> RequirementLedger:
    """Carry the structure verdict of a ``required`` reply on the ledger it minted.

    The one path of every ledger that comes from a ``required`` reply (the planner, the merged
    plan, the enhancer and merged-edit candidate checks). The check runs on the reply's own
    segments of ``original``, so evidence binds to the text the model read by exact NFC.
    The evaluation validates structure without reading prose intent.
    """

    parts = segment_prompt(original)
    segments = {item.index: item.text for item in parts}
    starts = {item.index: item.start for item in parts}
    owner_spans = None
    if source_spans is not None and payload.contract_version == CONTEXTUAL_PLANNER_PAYLOAD_VERSION:
        owner_spans = tuple(
            None if span is None else (span[0] - starts[row.segment], span[1] - starts[row.segment])
            for row, span in zip(payload.requirements, source_spans, strict=True)
        )
    evaluation = evaluate_fields(
        payload,
        segments,
        max_quote_characters=max_quote_characters,
        windows=segment_windows(original.raw_content, parts),
        owner_spans=owner_spans,
    )
    record = ledger_record(
        evaluation,
        max_quote_characters=max_quote_characters,
        segment_starts=starts,
    )
    return ledger.model_copy(update={"language_fields": record})


def ledger_count_readings(ledger: RequirementLedger) -> Mapping[str, CountReading]:
    """The model's checked count of every requirement it can be bound to, by requirement id.

    A reading binds to a requirement only through position: exactly one counted planner item whose
    span equals the requirement's own source span. The kind is not consulted: a counted removal
    ("remove two of the cups") is not a COUNT requirement but reads its change the same way, and a
    consumer reads a reading only where it already holds a count binding. No record (``off`` mode,
    a legacy ledger), an unplaced requirement, no item or more than one item all give no reading:
    the count is then unverifiable and is never read from words. ``digit_bound`` is carried as the
    check computed it.
    """

    record = ledger.language_fields
    if record is None:
        return {}
    counted = [item.count for item in record.items if item.count is not None]
    found: dict[str, CountReading] = {}
    for requirement in ledger.requirements:
        start, end = requirement.source.start, requirement.source.end
        if start is None or end is None:
            continue
        hits = [item for item in counted if item.start == start and item.end == end]
        if len(hits) == 1:
            hit = hits[0]
            found[requirement.id] = CountReading(
                hit.basis,
                hit.value,
                hit.value_high,
                hit.unit,
                hit.digit_bound,
                hit.noun_quote,
                hit.scope,
            )
    return found


@dataclass(frozen=True, slots=True)
class LedgerRelation:
    """A RELATION requirement's checked relation and the id of its anchor ENTITY requirement."""

    relation: str
    anchor_id: str
    anchor_role: RelationAnchorRole | None = None


def ledger_relation_readings(ledger: RequirementLedger) -> Mapping[str, LedgerRelation]:
    """The model's checked relation of every RELATION requirement it can be bound to, by id.

    Binding is by position, as for ``ledger_count_readings``: exactly one item with a checked
    relation whose span equals the requirement's source span, and exactly one ENTITY requirement
    whose source span equals the item's anchor span. No record, an unplaced requirement, no or
    several items, or no or several anchor entities give no reading: the relation is then
    unestablished and is never read from words.
    """

    record = ledger.language_fields
    if record is None:
        return {}
    found: dict[str, LedgerRelation] = {}
    for requirement in ledger.requirements:
        start, end = requirement.source.start, requirement.source.end
        if requirement.kind is not RequirementKind.RELATION or start is None or end is None:
            continue
        hits = [
            item
            for item in record.items
            if item.relation is not None
            and item.start is not None
            and item.end is not None
            and item.start == start
            and item.end == end
        ]
        if len(hits) != 1:
            continue
        row = hits[0]
        relation = row.relation
        assert relation is not None
        anchors = [
            entity
            for entity in ledger.requirements
            if entity.kind is RequirementKind.ENTITY
            and entity.source.start is not None
            and entity.source.end is not None
            and entity.source.start == relation.anchor_start
            and entity.source.end == relation.anchor_end
        ]
        if len(anchors) == 1:
            anchor = anchors[0]
            anchor_rows = [
                item
                for item in record.items
                if (item.start, item.end) == (relation.anchor_start, relation.anchor_end)
            ]
            role = relation.anchor_role
            if role is not None and (
                anchor.id not in requirement.depends_on
                or not _affirmative_item(row)
                or len(anchor_rows) != 1
                or not _affirmative_item(anchor_rows[0])
            ):
                role = None
            found[requirement.id] = LedgerRelation(relation.relation, anchor.id, role)
    return found


def ledger_plain_noun_entities(ledger: RequirementLedger) -> frozenset[str]:
    """The ids of ENTITY requirements the model stated as a plain noun phrase.

    Binding is by position, as for ``ledger_count_readings``: exactly one item whose span equals the
    entity's source span, and that item states ``plain_noun_phrase``. No record, an unplaced entity,
    no item, several items or a refused item give no id: the entity text is then not usable as the
    name of an object, and is never judged from its words.
    """

    record = ledger.language_fields
    if record is None:
        return frozenset()
    found: set[str] = set()
    for requirement in ledger.requirements:
        start, end = requirement.source.start, requirement.source.end
        if requirement.kind is not RequirementKind.ENTITY or start is None or end is None:
            continue
        hits = [item for item in record.items if item.start == start and item.end == end]
        if len(hits) == 1 and hits[0].plain_noun_phrase is True and hits[0].status == "ok":
            found.add(requirement.id)
    return frozenset(found)


def ledger_image_indexes(ledger: RequirementLedger) -> Mapping[str, int]:
    """The model's checked image number of every requirement it can be bound to, by requirement id.

    Binding is by position, as for ``ledger_count_readings``: exactly one item with a checked image
    number whose span equals the requirement's own source span. No record, an unplaced
    requirement, no item or several items give no reading: the number is then unread and is never
    taken from words. A reading is the model's claim; it grants nothing without a second reader.
    """

    record = ledger.language_fields
    if record is None:
        return {}
    stated = [item.image_index for item in record.items if item.image_index is not None]
    found: dict[str, int] = {}
    for requirement in ledger.requirements:
        start, end = requirement.source.start, requirement.source.end
        if start is None or end is None:
            continue
        hits = [item for item in stated if item.start == start and item.end == end]
        if len(hits) == 1:
            found[requirement.id] = hits[0].index
    return found


def reader_verdict(
    verdicts: Mapping[str, str] | None, requirement_ids: Collection[str]
) -> ReaderVerdict:
    """Fold a judge's per-requirement verdicts into the verdict on one segment.

    ``affirmed`` needs every listed requirement answered ``affirmed``; one ``negated`` negates the
    segment; a missing answer, ``unknown``, a failed call or no requirement at all is ``ABSENT``
    (no reader), which grants nothing.
    """

    if not verdicts or not requirement_ids:
        return ReaderVerdict.ABSENT
    answers = [verdicts.get(item) for item in requirement_ids]
    if any(answer == "negated" for answer in answers):
        return ReaderVerdict.NEGATED
    if all(answer == "affirmed" for answer in answers):
        return ReaderVerdict.AFFIRMED
    return ReaderVerdict.ABSENT


def ledger_segment_decisions(
    ledger: RequirementLedger,
    *,
    mode: str,
    listed: Collection[tuple[str, str]],
    requirement_segments: Mapping[str, int],
    verdicts: Mapping[str, str] | None,
    produced_by: Sequence[tuple[str, str]] | None = None,
) -> Mapping[int, AuthorityDecision]:
    """The authority every segment of a ledger's carried record earns with a second reader.

    ``requirement_segments`` maps a ledger requirement id to its prompt segment (the caller derives
    it from the requirement's source span); ``verdicts`` are the second reader's answers by
    requirement id; ``produced_by`` overrides the ledger's attempt list for a ledger that has none
    (a reviewed replay). A ledger with no record (``off``, or a reply without fields) earns nothing.

    Fail closed on placement: a ledger requirement that has no segment (no exact offsets, or a
    span across two segments) may belong to any segment and its reader answer cannot be bound to
    one, so while any requirement is unplaced no segment has a reader and none earns non-removal
    authority.
    """

    record = ledger.language_fields
    if record is None:
        return {}
    # A reviewed ledger has no planner attempts; its caller names who typed it.
    identities = (
        [(item.provider_id, item.model_id) for item in ledger.planner_attempts]
        if produced_by is None
        else list(produced_by)
    )
    by_segment: dict[int, list[str]] = {}
    for requirement_id, segment in requirement_segments.items():
        by_segment.setdefault(segment, []).append(requirement_id)
    all_placed = all(item.id in requirement_segments for item in ledger.requirements)

    def segment_reader(segment: int, shape: SegmentShape) -> ReaderVerdict:
        reader = reader_verdict(verdicts, by_segment.get(segment, ()))
        # Only a grant is withheld: an unplaced requirement may be a negation, so an ``AFFIRMED``
        # reading cannot earn non-removal authority. A removal-only segment keeps the computed
        # reader: an affirmed reading there is a contradiction and must still end in scope none.
        affirmed = shape is SegmentShape.AFFIRMATIVE and reader is ReaderVerdict.AFFIRMED
        if not all_placed and affirmed:
            return ReaderVerdict.ABSENT
        return reader

    return {
        shape.segment: segment_authority(
            mode=mode,
            shape=SegmentShape(shape.shape),
            produced_by=identities,
            listed=listed,
            reader=segment_reader(shape.segment, SegmentShape(shape.shape)),
        )
        for shape in record.shapes
    }


def _item_is_affirmative(item: LanguageItemRecord) -> bool:
    return item.status == "ok" and not item.reasons and item.polarity == "affirmative"


def ledger_requirement_decisions(
    ledger: RequirementLedger,
    *,
    mode: str,
    listed: Collection[tuple[str, str]],
    requirement_segments: Mapping[str, int],
    verdicts: Mapping[str, str] | None,
    produced_by: Sequence[tuple[str, str]] | None = None,
) -> Mapping[str, AuthorityDecision]:
    """The authority each REQUIREMENT earns from the planner item(s) that cover it (no word read).

    Unlike ``ledger_segment_decisions`` the unit is the requirement, so a segment that mixes a
    wanted and a denied entity ("a girl in ao dai, no hat") keeps the wanted one. A requirement is
    affirmative only when at least one stored item has its exact source span and every such
    item is a fully checked affirmative one. Missing locations remain unproven; polarity
    never propagates through overlap or dependencies. The mode, listed identity and reader follow
    ``segment_authority``. A requirement without exact offsets or a single segment, a ledger
    without the record, or an item record without spans (minted before the carrier) earns nothing.
    """

    record = ledger.language_fields
    if record is None:
        return {}
    identities = (
        [(item.provider_id, item.model_id) for item in ledger.planner_attempts]
        if produced_by is None
        else list(produced_by)
    )
    located = [item for item in record.items if item.start is not None and item.end is not None]
    unlocated = {item.segment for item in record.items if item.start is None or item.end is None}
    decisions: dict[str, AuthorityDecision] = {}
    for requirement in ledger.requirements:
        start, end = requirement.source.start, requirement.source.end
        segment = requirement_segments.get(requirement.id)
        hits = (
            []
            if start is None or end is None
            else [
                item
                for item in located
                if item.start is not None
                and item.end is not None
                and item.start == start
                and item.end == end
            ]
        )
        if segment is None or not hits or segment in unlocated:
            shape = SegmentShape.UNPROVEN
        elif all(_item_is_affirmative(item) for item in hits):
            shape = SegmentShape.AFFIRMATIVE
        elif any(item.polarity == "negative" for item in hits):
            shape = SegmentShape.REMOVAL_ONLY
        else:
            shape = SegmentShape.REFUSED
        decisions[requirement.id] = segment_authority(
            mode=mode,
            shape=shape,
            produced_by=identities,
            listed=listed,
            reader=reader_verdict(verdicts, (requirement.id,)),
        )
    return decisions


def requirement_segments(
    ledger: RequirementLedger, spans: Sequence[tuple[int, int, int]]
) -> Mapping[str, int]:
    """Map each ledger requirement to the prompt segment its source span lies in.

    ``spans`` are ``(segment index, start, end)`` offsets of the original prompt's segments. A
    requirement without exact offsets, or one that straddles two segments, is left out: it has no
    segment, so no second-reader verdict can reach it.
    """

    found: dict[str, int] = {}
    for item in ledger.requirements:
        start, end = item.source.start, item.source.end
        if start is None or end is None:
            continue
        inside = [index for index, low, high in spans if low <= start and end <= high]
        if len(inside) == 1:
            found[item.id] = inside[0]
    return found
