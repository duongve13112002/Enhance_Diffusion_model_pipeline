"""Structural check of the wire-v8 language fields and the two-reader authority rule.

T-LANG-MODEL-FIRST (decisions 576, 577). The planner reply may carry, per item, the model's
reading of the item (``polarity``, ``negation_quote``, count fields, ``image_index``,
``plain_noun_phrase``) and, per payload, ``language``. This module holds NO word list and no
per-language rule: the meaning comes from the model, and the code checks only structure, in the
pattern of ``add_counts`` ("parses no language"):

* a quote is verbatim text of the item's segment and occurs there exactly once (NFKC and case
  folded, with an exact map back to raw offsets);
* a negative quote touches the NEGATIVE item (or its bound entity) it claims to belong to;
* ``affirmative`` is refused beside an overlapping NEGATIVE item; two items on one span must agree;
* digits in a count or image quote equal the stated number (any decimal script, Han numerals);
* character classes (controls, format, private use, unassigned, surrogates, mixed-script words).

Authority (``segment_authority``) needs ALL of: mode ``required``; one producing identity, listed
in the profile with a passing report; a segment whose every item is checked ``affirmative``; and a
DIFFERENT reader that affirms the segment. One reader, no reader, a disagreement, ``unknown`` or an
absent field gives removal-only scope or no authority, never non-removal authority. Same-reply
fields are correlated with the model's own NEGATIVE typing, so the second reader is not optional.

Nothing here reads configuration or a clock; the caller passes the mode, the listed identities and
the reader's verdict. ``ledger_record`` is the ledger's copy of an evaluation; the consumers'
cutover (deleting the word lists) is a later step.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Literal

from image_correction.add_counts import CountUnreadableError, numeral_values
from image_correction.audit_plan import RequirementKind
from image_correction.json_depth import MAX_STORED_JSON_DEPTH, loads_bounded
from image_correction.paths import ProjectPaths
from image_correction.prompt_segments import (
    PromptSegment,
    occurs_as_whole_words,
    segment_prompt,
)
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import (
    LanguageCountRecord,
    LanguageFieldsRecord,
    LanguageImageRecord,
    LanguageItemRecord,
    LanguageRelationRecord,
    LanguageShapeRecord,
    PlannerRequirementItem,
    RequirementLedger,
    RequirementPlannerPayload,
)

LanguageFieldsMode = Literal["off", "required"]
LANGUAGE_FIELDS_MODES: Final[tuple[str, ...]] = ("off", "required")

# Safety-bound: categories no quote or segment view may contain (controls other than a space,
# format and bidi characters, private use, unassigned, surrogates). Same class as the reviewed
# ledger's view allowlist, stated as categories, not scripts, so every script passes.
_REFUSED_CATEGORIES: Final = frozenset({"Cc", "Cf", "Co", "Cn", "Cs"})
# Protocol-bound: the Unicode numeric categories (a digit of any script).
NUMERIC_CATEGORIES: Final = frozenset({"Nd", "Nl", "No"})
# Safety-bound: scripts whose letters are confusable with each other inside ONE word.
_CONFUSABLE_SCRIPTS: Final = frozenset({"LATIN", "CYRILLIC", "GREEK"})


class FieldStatus(StrEnum):
    """What the structural check says about one item's fields."""

    OK = "ok"
    ABSENT = "absent"  # the item carries no polarity (a v7 reply, or a model that left it out)
    UNKNOWN = "unknown"  # the model said it could not tell
    MIXED = "mixed"  # the model said the item mixes wanted and denied content
    REFUSED = "refused"  # a structural check failed; ``reasons`` names it


class SegmentShape(StrEnum):
    AFFIRMATIVE = "affirmative"  # every item checked and affirmative
    REMOVAL_ONLY = "removal_only"  # one negation group, every item checked
    UNPROVEN = "unproven"  # an item has no (or an unknown) polarity
    REFUSED = "refused"  # mixed, contradictory, two negation groups or a failed check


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
    # The quote's digits (any decimal script, Han numerals) equal the stated value.
    digit_bound: bool
    # The item's verbatim quote of the thing counted (wire-v11); ``None`` on an older reply.
    noun: str | None = None


@dataclass(frozen=True, slots=True)
class RelationReading:
    """The model's checked relation of a RELATION item (G7b).

    ``anchor`` is the reply position of the ENTITY item the model named as the anchor; it was
    checked to sit in the item's ``depends_on`` and to be located in the prompt.
    """

    relation: str
    anchor: int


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
# Folded view of a segment with an exact map back to raw offsets.
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _View:
    text: str
    ranges: tuple[tuple[int, int], ...]


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", text).casefold())


def _clean(text: str) -> bool:
    """No character of a refused category (a plain space and the layout whitespace pass)."""

    return all(
        character in " \t\n\r" or unicodedata.category(character) not in _REFUSED_CATEGORIES
        for character in text
    )


def _view(raw: str) -> _View | None:
    """The folded text of ``raw`` with a per-character raw span, or ``None`` when not exact."""

    if not _clean(raw):
        return None
    chunks: list[tuple[str, int, int]] = []
    for index, character in enumerate(raw):
        if chunks and unicodedata.combining(character):
            base, start, _ = chunks[-1]
            chunks[-1] = (base + character, start, index + 1)
        else:
            chunks.append((character, index, index + 1))
    pieces: list[str] = []
    ranges: list[tuple[int, int]] = []
    for chunk, start, end in chunks:
        piece = _fold(chunk)
        pieces.append(piece)
        ranges.extend([(start, end)] * len(piece))
    text = "".join(pieces)
    # A chunking that does not reproduce whole-text folding is not an exact map.
    if text != _fold(raw):
        return None
    return _View(text, tuple(ranges))


def _occurrences(view: _View, needle: str) -> list[tuple[int, int]]:
    """Raw spans of every (overlapping) occurrence of the folded ``needle`` in ``view``."""

    found: list[tuple[int, int]] = []
    start = view.text.find(needle)
    while needle and start != -1:
        found.append((view.ranges[start][0], view.ranges[start + len(needle) - 1][1]))
        start = view.text.find(needle, start + 1)
    return found


def _unique_span(raw: str, needle: str) -> tuple[int, int] | Literal["ambiguous"] | None:
    """The raw span of the one occurrence of ``needle`` in ``raw`` (folded), else why not."""

    view = _view(raw)
    folded = _fold(needle)
    if view is None or not folded.strip():
        return None
    hits = _occurrences(view, folded)
    if not hits:
        return None
    if len(set(hits)) != 1:
        return "ambiguous"
    return hits[0]


# (text of a segment with its neighbours, start and end of the segment inside that text)
QuoteWindow = tuple[str, int, int]


def _quote_problem(
    raw: str, quote: str, span: tuple[int, int] | None, window: QuoteWindow | None
) -> Literal["not_in_segment", "ambiguous", "off_item"] | None:
    """Why a count or image quote is not one occurrence beside its item, else ``None``.

    The prompt splitter is surface punctuation, so it may cut between a number and the words it
    belongs to ("2." | "resimdeki gibi"). Given a ``window`` (the item's segment with its neighbours
    and the segment's bounds inside that text) the quote may lie across that cut: it must occur
    exactly once among the places that touch the item (nothing readable between), the ones inside
    the item's own segment first. Without a window the quote must lie inside the segment, as before.
    """

    if window is None:
        located = _unique_span(raw, quote)
        if located is None:
            return "not_in_segment"
        if located == "ambiguous":
            return "ambiguous"
        return "off_item" if span is not None and not _touching(raw, located, span) else None
    text, low, high = window
    view = _view(text)
    folded = _fold(quote)
    if view is None or not folded.strip():
        return "not_in_segment"
    hits = sorted(set(_occurrences(view, folded)))
    if not hits:
        return "not_in_segment"
    if span is None:
        return "ambiguous" if len(hits) > 1 else None
    item = (span[0] + low, span[1] + low)
    near = [hit for hit in hits if _touching(text, hit, item)]
    if not near:
        return "off_item"
    # A place inside the item's own segment wins, so a repeated number in the next sentence
    # ("Buy 2. Do not buy 2.") never makes a clean in-segment quote ambiguous.
    inside = [hit for hit in near if low <= hit[0] and hit[1] <= high]
    candidates = inside or near
    return "ambiguous" if len(candidates) > 1 else None


def _quote_shape_problem(quote: str, max_characters: int) -> str | None:
    if not quote.strip() or quote != quote.strip():
        return "quote_blank_or_padded"
    if len(quote) > max_characters:
        return "quote_too_long"
    if not _clean(quote):
        return "quote_forbidden_character"
    for token in quote.split():
        scripts = set()
        for character in token:
            if unicodedata.category(character).startswith("L"):
                scripts.add(unicodedata.name(character, "UNKNOWN").split(" ", 1)[0])
        if len(scripts & _CONFUSABLE_SCRIPTS) > 1:
            return "quote_mixed_script_word"
    return None


def _overlap(first: tuple[int, int], second: tuple[int, int]) -> bool:
    return first[0] < second[1] and second[0] < first[1]


def _touching(raw: str, first: tuple[int, int], second: tuple[int, int]) -> bool:
    """Overlapping, or separated only by whitespace, punctuation and symbols (no word between)."""

    if _overlap(first, second):
        return True
    low, high = (first, second) if first[1] <= second[0] else (second, first)
    return not any(character.isalnum() for character in raw[low[1] : high[0]])


# ---------------------------------------------------------------------------------------------
# Field evaluation.
# ---------------------------------------------------------------------------------------------

_FIELD_NAMES: Final = (
    "polarity",
    "negation_quote",
    "count_basis",
    "count_value",
    "count_value_high",
    "count_unit",
    "count_quote",
    "count_noun_quote",
    "image_index",
    "image_index_quote",
    "plain_noun_phrase",
    "relation_type",
    "relation_anchor",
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
    return mode == "off" and payload_has_fields(payload)


def _digits_problem(quote: str, expected: Sequence[int]) -> tuple[str | None, bool]:
    """(problem, digit_bound): digits in ``quote`` must read as exactly ``expected`` values."""

    try:
        values = numeral_values(quote)
    except CountUnreadableError:
        return "digits_unreadable", False
    if not values:
        return None, False  # a word numeral or a unit word: stated by the model, not bound
    if tuple(values) != tuple(expected):
        return "digits_mismatch", False
    return None, True


def _noun_problem(item: PlannerRequirementItem, max_quote: int) -> str | None:
    """Why the count's noun quote is not whole words of the item's excerpt beside its number.

    Whole words by the shared edge rule (never a word table), one place only, and clear of the
    number's own quote, so a spelled number cannot pose as the thing counted.
    """

    noun = item.count_noun_quote
    if noun is None:
        return None
    problem = _quote_shape_problem(noun, max_quote)
    if problem is not None:
        return problem
    located = _unique_span(item.excerpt, noun)
    if located is None or not occurs_as_whole_words(_fold(item.excerpt), _fold(noun)):
        return "count_noun_not_in_item"
    if located == "ambiguous":
        return "count_noun_ambiguous"
    if any(unicodedata.category(character) in NUMERIC_CATEGORIES for character in noun):
        return "count_noun_holds_numeral"
    number = None if item.count_quote is None else _unique_span(item.excerpt, item.count_quote)
    if isinstance(number, tuple) and _overlap(number, located):
        return "count_noun_overlaps_number"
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
    expected = [item.count_value] + ([item.count_value_high] if item.count_value_high else [])
    if item.count_basis == "range" and item.count_value_high is not None:
        # One bound may be a word ("two or 3"): digits present must be a sub-sequence of the range.
        try:
            values = numeral_values(item.count_quote)
        except CountUnreadableError:
            return "digits_unreadable", None
        bound = bool(values) and set(values) <= set(expected)
        if values and not bound:
            return "digits_mismatch", None
        return None, CountReading(
            item.count_basis, item.count_value, item.count_value_high, item.count_unit, bound, noun
        )
    problem, bound = _digits_problem(item.count_quote, [item.count_value])
    if problem is not None:
        return problem, None
    return None, CountReading(
        item.count_basis, item.count_value, item.count_value_high, item.count_unit, bound, noun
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
    digits_problem, _ = _digits_problem(item.image_index_quote, [item.image_index])
    return digits_problem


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

    if item.relation_type is None and item.relation_anchor is None:
        return None, None
    if item.relation_type is None or item.relation_anchor is None:
        return "relation_incomplete", None
    if item.kind is not RequirementKind.RELATION:
        return "relation_on_wrong_kind", None
    anchor = item.relation_anchor
    if anchor >= len(items) or item.depends_on is None or anchor not in item.depends_on:
        return "relation_anchor_not_participant", None
    if span is None or spans[anchor] is None:
        return "relation_anchor_not_located", None
    return None, RelationReading(item.relation_type, anchor)


def _missing_index_problem(
    item: PlannerRequirementItem, index_heads: Collection[str]
) -> str | None:
    """A digit next to a known index head in the excerpt while ``image_index`` is absent.

    ``index_heads`` are folded surface forms from the multilingual data table (B8), supplied by the
    caller; an empty collection makes the check inert. It can only ADD a refusal.
    """

    if item.image_index is not None or not index_heads:
        return None
    heads = "|".join(re.escape(_fold(head)) for head in sorted(index_heads, key=len, reverse=True))
    pattern = rf"(?<![^\W\d_])(?:{heads})\W{{0,2}}\d|\d\W{{0,2}}(?:{heads})(?![^\W\d_])"
    return "image_index_missing" if re.search(pattern, _fold(item.excerpt)) else None


def segment_windows(prompt: str, segments: Sequence[PromptSegment]) -> Mapping[int, QuoteWindow]:
    """Each segment's text widened by its two neighbours, for a quote that crosses a split."""

    windows: dict[int, QuoteWindow] = {}
    for position, segment in enumerate(segments):
        first = segments[max(position - 1, 0)].start
        last = segments[min(position + 1, len(segments) - 1)].end
        windows[segment.index] = (
            prompt[first:last],
            segment.start - first,
            segment.end - first,
        )
    return windows


def evaluate_fields(
    payload: RequirementPlannerPayload,
    segment_texts: Mapping[int, str],
    *,
    max_quote_characters: int,
    index_heads: Collection[str] = (),
    windows: Mapping[int, QuoteWindow] | None = None,
) -> FieldsEvaluation:
    """Check every item's fields against the segment texts; the result is data, never a raise.

    Segment texts are the planner segments the reply was projected over. An item whose segment is
    unknown, or whose excerpt cannot be located exactly once, is ``REFUSED`` (it has no span, so it
    can prove nothing). The check can only withhold authority. ``windows`` maps a segment to its
    text with its neighbours (``_quote_problem``), so a count or image quote may cross a split.
    """

    if type(max_quote_characters) is not int or max_quote_characters < 1:
        raise ValueError("max_quote_characters must be a positive integer")
    items = payload.requirements
    spans: list[tuple[int, int] | None] = []
    for item in items:
        raw = segment_texts.get(item.segment)
        located = None if raw is None else _unique_span(raw, item.excerpt)
        spans.append(located if isinstance(located, tuple) else None)
    negative_spans: dict[int, list[tuple[int, int]]] = {}
    for index, item in enumerate(items):
        if item.kind is RequirementKind.NEGATIVE:
            # Only the negative item's own excerpt anchors a negation: the entities it depends on
            # (the vase in "no water inside the vase") stay affirmative.
            own = spans[index]
            if own is not None:
                negative_spans.setdefault(item.segment, []).append(own)
    verdicts: list[ItemVerdict] = []
    for index, item in enumerate(items):
        raw = segment_texts.get(item.segment)
        span = spans[index]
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
            edit_command = item.kind is RequirementKind.EVENT and item.requested_edit
            if item.requested_edit and item.polarity == "affirmative":
                reasons.append("requested_edit_beside_affirmative")
            if item.kind is RequirementKind.NEGATIVE and item.polarity == "affirmative":
                reasons.append("negative_kind_affirmative")
            if negative and item.negation_quote is None:
                reasons.append("negation_quote_missing")
            if not negative and item.negation_quote is not None:
                reasons.append("quote_beside_affirmative")
            if item.negation_quote is not None:
                problem = _quote_shape_problem(item.negation_quote, max_quote_characters)
                located = None if problem else _unique_span(raw, item.negation_quote)
                if problem:
                    reasons.append(problem)
                elif located is None:
                    reasons.append("quote_not_in_segment")
                elif located == "ambiguous":
                    reasons.append("quote_ambiguous")
                else:
                    quote_span = located
                    anchors = negative_spans.get(item.segment, [])
                    if edit_command:
                        if span is not None and not _touching(raw, located, span):
                            reasons.append("quote_off_edit_command")
                    elif negative and not any(
                        _touching(raw, located, anchor) for anchor in anchors
                    ):
                        reasons.append("negative_without_negative_item")
            if (
                item.polarity == "affirmative"
                and span is not None
                and not reasons
                and any(_overlap(span, anchor) for anchor in negative_spans.get(item.segment, []))
            ):
                reasons.append("affirmative_overlaps_negative_item")
        if raw is not None:
            window = None if windows is None else windows.get(item.segment)
            problem, count = _count_problem(item, raw, span, max_quote_characters, window)
            if problem:
                reasons.append(problem)
            problem = _image_problem(item, raw, span, max_quote_characters, window)
            if problem:
                reasons.append(problem)
        problem, relation = _relation_problem(item, items, spans, span)
        if problem:
            reasons.append(problem)
        missing = _missing_index_problem(item, index_heads)
        if missing:
            reasons.append(missing)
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
            quotes = {v.quote_span for v in negatives}
            if not negatives:
                shapes[segment] = SegmentShape.AFFIRMATIVE
            elif len(quotes) == 1 and None not in quotes:
                shapes[segment] = SegmentShape.REMOVAL_ONLY
            else:
                shapes[segment] = SegmentShape.REFUSED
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
    """Whether a checked count can attest an equality with an observed count.

    Only ``total`` with ``single`` unit attests: alone when digits bind the value, with a second
    reader's agreement when the numeral is a word. Anything else (pair, dozen, range, at-most,
    added, removed, ordinal, zero) never attests equality; the word-numeral case without a reader
    is the existing ``unquantified`` status, not a new one.
    """

    if reading is None or reading.basis != "total" or reading.unit != "single":
        return "never"
    if reading.value is None or reading.value < 1:
        return "never"
    if reading.digit_bound:
        return "attests"
    return "attests" if reader_agrees else "unquantified"


# Protocol-bound: the kind label of the LMF-1 acceptance report an authority entry points to, and
# the largest report the profile validator will hash (a report is a small JSON summary).
LMF_REPORT_KIND: Final = "lmf1-report"
MAX_AUTHORITY_REPORT_BYTES: Final = 1_048_576


class LanguageFieldsAuthorityError(ValueError):
    """An authority entry whose report is missing, altered, failing or for another identity."""


def verify_authority_entries(
    entries: Sequence[tuple[str, str, str, str]], paths: ProjectPaths
) -> tuple[tuple[str, str], ...]:
    """The ``(provider_id, model)`` identities a profile may list, each proven by its report.

    ``entries`` are ``(provider_id, model, report_path, report_sha256)``. The report is hashed as
    stored bytes and must name the same identity, be a passing, non-``report_only`` LMF-1 report.
    Anything else refuses the profile; there is no partial list and no silent drop.
    """

    listed: list[tuple[str, str]] = []
    for provider_id, model, report_path, expected in entries:
        try:
            location = paths.resolve(report_path, require_exists=True)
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
        basis=reading.basis,  # type: ignore[arg-type]  # checked against the wire enum upstream
        value=reading.value,
        value_high=reading.value_high,
        unit=reading.unit,  # type: ignore[arg-type]
        digit_bound=reading.digit_bound,
        noun_quote=reading.noun,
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
    return LanguageRelationRecord(
        relation=reading.relation,  # type: ignore[arg-type]  # checked against the wire enum upstream
        anchor_start=base + anchor.span[0],
        anchor_end=base + anchor.span[1],
    )


def _item_record(
    verdict: ItemVerdict, segment_starts: Mapping[int, int], verdicts: Sequence[ItemVerdict]
) -> LanguageItemRecord:
    """One item's stored verdict. The span is kept for every located item (whatever its status),
    so a refused or negative item can still deny the keyword it covers."""

    base = segment_starts.get(verdict.segment)
    span = verdict.span
    bounds = None if span is None or base is None else (base + span[0], base + span[1])
    return LanguageItemRecord(
        item=verdict.index,
        segment=verdict.segment,
        status=verdict.status.value,
        reasons=verdict.reasons,
        count=_count_record(verdict, segment_starts),
        image_index=_image_record(verdict, segment_starts),
        plain_noun_phrase=verdict.plain_noun_phrase,
        relation=_relation_record(verdict, verdicts, segment_starts),
        polarity=verdict.polarity,  # type: ignore[arg-type]  # checked against the wire enum upstream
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
) -> RequirementLedger:
    """Carry the structure verdict of a ``required`` reply on the ledger it minted.

    The one path of every ledger that comes from a ``required`` reply (the planner, the merged
    plan, the enhancer and merged-edit candidate checks). The check runs on the reply's own
    segments of ``original``, so a quote is judged against the text the model read, after any fold
    has already narrowed the ledger. The evaluation is structure only: no word list, no language
    rule.
    """

    parts = segment_prompt(original)
    segments = {item.index: item.text for item in parts}
    evaluation = evaluate_fields(
        payload,
        segments,
        max_quote_characters=max_quote_characters,
        windows=segment_windows(original.raw_content, parts),
    )
    record = ledger_record(
        evaluation,
        max_quote_characters=max_quote_characters,
        segment_starts={item.index: item.start for item in parts},
    )
    return ledger.model_copy(update={"language_fields": record})


def ledger_count_readings(ledger: RequirementLedger) -> Mapping[str, CountReading]:
    """The model's checked count of every requirement it can be bound to, by requirement id.

    A reading binds to a requirement only through position: exactly one counted planner item whose
    span overlaps the requirement's own source span. The kind is not consulted: a counted removal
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
        hits = [item for item in counted if item.start < end and start < item.end]
        if len(hits) == 1:
            hit = hits[0]
            found[requirement.id] = CountReading(
                hit.basis, hit.value, hit.value_high, hit.unit, hit.digit_bound, hit.noun_quote
            )
    return found


@dataclass(frozen=True, slots=True)
class LedgerRelation:
    """A RELATION requirement's checked relation and the id of its anchor ENTITY requirement."""

    relation: str
    anchor_id: str


def ledger_relation_readings(ledger: RequirementLedger) -> Mapping[str, LedgerRelation]:
    """The model's checked relation of every RELATION requirement it can be bound to, by id.

    Binding is by position, as for ``ledger_count_readings``: exactly one item with a checked
    relation whose span overlaps the requirement's source span, and exactly one ENTITY requirement
    whose source span overlaps the item's anchor span. No record, an unplaced requirement, no or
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
            item.relation
            for item in record.items
            if item.relation is not None
            and item.start is not None
            and item.end is not None
            and item.start < end
            and start < item.end
        ]
        if len(hits) != 1:
            continue
        relation = hits[0]
        anchors = [
            entity
            for entity in ledger.requirements
            if entity.kind is RequirementKind.ENTITY
            and entity.source.start is not None
            and entity.source.end is not None
            and entity.source.start < relation.anchor_end
            and relation.anchor_start < entity.source.end
        ]
        if len(anchors) == 1:
            found[requirement.id] = LedgerRelation(relation.relation, anchors[0].id)
    return found


def ledger_image_indexes(ledger: RequirementLedger) -> Mapping[str, int]:
    """The model's checked image number of every requirement it can be bound to, by requirement id.

    Binding is by position, as for ``ledger_count_readings``: exactly one item with a checked image
    number whose span overlaps the requirement's own source span. No record, an unplaced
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
        hits = [item for item in stated if item.start < end and start < item.end]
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
    affirmative only when at least one stored item overlaps its source span, every overlapping
    item is a fully checked affirmative one (a negative, mixed, unknown or refused item that
    overlaps denies it) and no item of its segment is unlocated (an item without a span could
    deny anything in its segment). The mode, the listed identity and the second reader apply as in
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
                and item.start < end
                and start < item.end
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
