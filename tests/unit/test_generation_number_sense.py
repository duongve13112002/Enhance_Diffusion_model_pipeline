"""R-239 number-word sense from the trusted ledger (decision 242b) and its attack table.

Invariant under test (``generation_keywords.number_waiver`` with the gate's
``number_in_name_position``): the numeral refusal of a cardinal number word or Roman
numeral is lifted only when the ledger is COMPLETE, TRUSTED, digest-bound and user-typed or
planner payload v3; the token lies inside the keyword's own affirmative ENTITY span, which
is the only ENTITY overlapping it; no COUNT, ATTRIBUTE, NEGATIVE, IDENTITY or GLOBAL
requirement overlaps it and no COUNT depends on the ENTITY; and the deterministic veto finds
it in name form. Image nouns, index markers, deixis, ordinals, zero words and numeral
characters are never lifted. Anything else keeps the refusal.

Natural-language ledgers come from the labelled planner double ``_prose`` of the VOCAB
attack suite (an explicit planner payload bound by the real ledger code); TAGS ledgers use
the real structured builder. The ATK-239 rows come from the Gemini pre-mortem
(``tasks/R3_R239_PREMORTEM_GEMINI.md`` part B).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import pytest
from hypothesis import assume, event, given
from hypothesis import strategies as st

from image_correction.audit_plan import RequirementKind
from image_correction.generation_keyword_gate import (
    NUMERAL,
    NumberWaiver,
    generation_subject_is_safe,
    generation_subject_refusal,
    keyword_refusal,
    number_in_name_position,
    number_tokens,
)
from image_correction.generation_keywords import (
    GenerationKeywordExtraction,
    extract_generation_keywords,
    generation_negative_scope,
    number_waiver,
)
from image_correction.generation_retrieval import GenerationKeywordSet
from image_correction.prompts import PromptEnvelope, PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    CoverageVerdict,
    ExtractionMethod,
    LedgerStatus,
    RequirementLedger,
    RequirementPlannerPayload,
    ledger_from_planner_payload,
    planner_segments,
)
from tests.unit.auto_reference_doubles import Ref
from tests.unit.generation_retrieval_doubles import (
    allocate,
    built_bundle,
    by_record,
    keyword,
    material_for,
)
from tests.unit.test_generation_retrieval import PLANNER, _keyword_set, _tags
from tests.unit.test_generation_retrieval_attacks import GATE, Item, _prose, _set


def _statuses(keyword_set: GenerationKeywordSet) -> list[tuple[str, str]]:
    return [(item.query, item.status) for item in keyword_set.keywords]


def _requested(keyword_set: GenerationKeywordSet) -> list[str]:
    return [item.query for item in keyword_set.keywords if item.status == "request"]


FIXTURE_ATOMIC_LIMIT = 64


def _v2(text: str, items: Sequence[tuple[str, str]]) -> tuple[PromptEnvelope, RequirementLedger]:
    """The planner double with a payload v2 reply (no reply-local bindings)."""

    envelope = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=text,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )
    segments = planner_segments(envelope, max_atomic_excerpt_units=PLANNER.max_atomic_excerpt_units)
    requirements = [
        {
            "segment": next(item.index for item in segments if excerpt in item.text),
            "kind": kind,
            "excerpt": excerpt,
        }
        for kind, excerpt in items
    ]
    payload = RequirementPlannerPayload.model_validate(
        {"contract_version": "2", "requirements": requirements}
    )
    ledger = ledger_from_planner_payload(
        edit_instruction=False,
        original=envelope,
        enhanced=None,
        payload=payload,
        extraction_method=ExtractionMethod.LOCAL,
        provider_id="planner-double",
        attempts=(),
        # Test-only: these fixtures bind whole-sentence event excerpts to exercise index and
        # number heads on a trusted ledger; the atomic coverage rule is tested elsewhere.
        max_atomic_excerpt_units=FIXTURE_ATOMIC_LIMIT,
        min_blocking_uncovered_run_units=PLANNER.min_blocking_uncovered_run_units,
        max_uncovered_unit_fraction=PLANNER.max_uncovered_unit_fraction,
        order_verdicts=None,
    )
    assert ledger.status is LedgerStatus.COMPLETE
    assert ledger.planner_payload_version is None
    return envelope, ledger


def _extract(original: PromptEnvelope, ledger: RequirementLedger) -> GenerationKeywordExtraction:
    return extract_generation_keywords(
        ledger,
        original=original,
        planner_settings=PLANNER,
        gate=GATE,
        max_keywords=8,
        name_numerals="record_match",
    )


# The relief R-239 exists for: a number word the ledger binds inside a named ENTITY.


@pytest.mark.parametrize(
    ("tags", "query", "waived"),
    [
        ("entity:Henry VIII", "henry viii", {"viii"}),
        ("entity:Louis XIV", "louis xiv", {"xiv"}),
        ("entity:Formula One", "formula one", {"one"}),
        ("entity:anh Ba", "anh ba", {"ba"}),
        ("entity:chị Hai", "chị hai", {"hai"}),
        ("entity:ông Năm", "ông năm", {"nam"}),
        ("entity:Apollo Eleven", "apollo eleven", {"eleven"}),
    ],
)
def test_a_typed_named_entity_keeps_its_number_word(
    tags: str, query: str, waived: set[str]
) -> None:
    keyword_set = _keyword_set(tags)
    assert _statuses(keyword_set) == [(query, "request")]
    (item,) = keyword_set.keywords
    assert item.waived_numbers == frozenset(waived)
    # The roster subject is lifted only for the waived words of that same ENTITY text.
    assert item.subject is not None
    assert generation_subject_is_safe(item.subject, waived_numbers=item.waived_numbers)
    assert not generation_subject_is_safe(item.subject)


def test_a_planned_named_entity_keeps_its_number_word() -> None:
    original, ledger = _prose(
        "A portrait of Henry VIII.",
        [
            ("entity", "A portrait", []),
            ("relation", "portrait of Henry VIII", None),
            ("entity", "Henry VIII", []),
        ],
    )
    keyword_set = _set(original, ledger)
    assert _requested(keyword_set) == ["a portrait", "henry viii"]
    assert keyword_set.keywords[1].waived_numbers == frozenset({"viii"})


def test_a_waived_subject_reaches_the_roster_and_an_unwaived_one_is_dropped() -> None:
    specs = [
        ("req-1", "henry viii", [Ref("a", raw=0.9)]),
        ("req-2", "dog two", [Ref("b", raw=0.8)]),
    ]
    built = built_bundle(specs)
    henry = keyword(1, "req-1", "henry viii", subject="Henry VIII")
    keywords = (
        type(henry)(**{**_fields(henry), "waived_numbers": frozenset({"viii"})}),
        keyword(2, "req-2", "dog two", subject="dog two"),
    )
    result = allocate(material_for(built, keywords))
    assert by_record(result) == {"a": "sent", "b": "dropped_subject_unresolved"}
    assert [item.subject for item in result.references] == ["Henry VIII"]


def _fields(item: Any) -> dict[str, Any]:
    return {name: getattr(item, name) for name in item.__dataclass_fields__}


# ATK-239 class 1: Unicode and spelling.


def test_atk_239_uni_01_an_unaccented_count_never_reads_as_a_name() -> None:
    # "cho" is also an unaccented denial cue; "meo" (unaccented "mèo") is not.
    for text in ("vẽ ba con cho", "vẽ Ba con meo", "Ba con meo", "VẼ BA CON MEO"):
        excerpt = text.removeprefix("vẽ ").removeprefix("VẼ ")
        items: list[Item] = [("entity", excerpt, [])]
        if text != excerpt:
            items.append(("event", text, None))
        original, ledger = _prose(f"{text}.", items)
        keyword_set = _set(original, ledger)
        assert _requested(keyword_set) == [], text
        assert all(item.waived_numbers == frozenset() for item in keyword_set.keywords)


def test_atk_239_uni_02_offsets_are_raw_code_points_and_a_cut_word_is_refused() -> None:
    # A decomposed accent before the token shifts nothing: both sides read raw offsets.
    keyword_set = _keyword_set("entity:Ame\N{COMBINING ACUTE ACCENT}lie II")
    assert [item.status for item in keyword_set.keywords] == ["request"]
    assert keyword_set.keywords[0].waived_numbers == frozenset({"ii"})
    # An ENTITY span that cuts a word ("Henry VII" inside "Henry VIII") never waives.
    raw = "Henry VIII."
    assert number_in_name_position(raw, 6, 10, entity=(0, 10), segment=(0, 11))
    assert not number_in_name_position(raw, 6, 9, entity=(0, 9), segment=(0, 11))
    assert not number_in_name_position(raw, 7, 10, entity=(7, 10), segment=(0, 11))
    assert not number_in_name_position("xHenry VIII", 7, 11, entity=(1, 11), segment=(0, 11))


@pytest.mark.parametrize(
    "tags",
    [
        "entity:ba\N{ZERO WIDTH NON-JOINER}con mèo",
        "entity:Henry\N{ZERO WIDTH SPACE} VIII",
        "entity:anh\N{SOFT HYPHEN} Ba",
        "entity:anh Ba\N{WORD JOINER}",
    ],
)
def test_atk_239_uni_03_an_invisible_character_never_joins_or_hides_a_count(tags: str) -> None:
    keyword_set = _keyword_set(tags)
    assert _requested(keyword_set) == []
    assert all(item.waived_numbers == frozenset() for item in keyword_set.keywords)


# ATK-239 class 2: negation and quantity.


def test_atk_239_neg_01_a_negated_count_never_returns_by_its_number() -> None:
    original, ledger = _prose(
        "No two cats, one dog.",
        [
            ("negative", "No two cats", [1]),
            ("entity", "cats", []),
            ("count", "one dog", [3]),
            ("entity", "dog", []),
        ],
    )
    caller = _tags("entity:Two Cats, entity:two dogs", "caller-enhanced")
    keyword_set = _set(original, ledger, caller=caller)
    for query in _requested(keyword_set):
        assert "two" not in query.split() and "one" not in query.split(), query


@pytest.mark.parametrize(
    "tags", ["entity:Henry Zero", "entity:zero gravity badge", "entity:Zero Dogs"]
)
def test_atk_239_neg_02_a_zero_word_is_never_read_and_never_a_sense(tags: str) -> None:
    # G5: no word is read as a denial (the planner item and the second reader decide), and the
    # zero word is no number sense either: the entity is never requested.
    keyword_set = _keyword_set(tags)
    assert keyword_set.requested == ()
    assert _statuses(keyword_set) == [(tags.split(":", 1)[1].lower(), "query_unsupported")]


@pytest.mark.parametrize("tags", ["entity:Formula-One-free zone", "entity:Henry VIII-less hall"])
def test_atk_239_neg_03_a_privative_word_lifts_no_numeral(tags: str) -> None:
    # G5: a privative suffix is no cue (nothing reads it); the numeral inside stays unwaived.
    keyword_set = _keyword_set(tags)
    assert keyword_set.requested == ()
    assert _statuses(keyword_set) == [(tags.split(":", 1)[1].lower(), "query_unsupported")]


# ATK-239 class 3: identity and binding between ledger spans and gate tokens.


@pytest.mark.parametrize(
    "tags",
    [
        "entity:Figure Two",
        "entity:Photo Two",
        "entity:Image VIII",
        "entity:the other Two",
        "entity:Page Two",
        "entity:Frame VIII",
        "entity:Slide Two",
        "entity:Number Two",
        "entity:Henry VIII photo",
        "entity:Photo of Henry VIII",
        "entity:ảnh Ba",
    ],
)
def test_atk_239_idn_01_an_image_noun_index_or_deixis_is_never_waived(tags: str) -> None:
    keyword_set = _keyword_set(tags)
    assert [item.status for item in keyword_set.keywords] == ["query_unsupported"], tags


@pytest.mark.parametrize(
    "tags",
    [
        "entity:Henry Second",
        "entity:Charles Third",
        "entity:anh Nhì",
        "entity:Papa Primo",
        "entity:cats x Two",
        "entity:HENRY VIII",
        "entity:Henry viii",
    ],
)
def test_an_ordinal_numeral_character_or_non_name_shape_is_never_waived(tags: str) -> None:
    # Pre-mortem flaw 3: no INDEX kind exists, so ordinals stay refused in name form too;
    # a one-letter head, an all-capitals segment and a lower-case numeral refuse. ASCII
    # name digits ("Henry 8") are the P3 record-match path (test_generation_name_identity).
    keyword_set = _keyword_set(tags)
    assert [item.status for item in keyword_set.keywords] == ["query_unsupported"], tags
    assert keyword_set.keywords[0].waived_numbers == frozenset()


def test_atk_239_idn_02_an_ordinal_attribute_or_quantity_attribute_never_merges() -> None:
    original, ledger = _prose(
        "A cat, third version, black.",
        [("entity", "A cat", []), ("attribute", "third version", [0]), ("attribute", "black", [0])],
    )
    assert _requested(_set(original, ledger)) == []
    original, ledger = _prose(
        "A shirt, size XL.",
        [("entity", "A shirt", []), ("attribute", "size XL", [0])],
    )
    assert _requested(_set(original, ledger)) == []
    # The attribute overlapping a number word refuses even inside the ENTITY span.
    original, ledger = _prose(
        "Henry VIII.",
        [("entity", "Henry VIII", []), ("attribute", "VIII", [0])],
    )
    assert _requested(_set(original, ledger)) == []


def test_atk_239_idn_03_a_classifier_position_beats_any_preceding_noun() -> None:
    original, ledger = _prose(
        "Ảnh ba con gà.",
        [("entity", "Ảnh", []), ("entity", "ba con gà", [])],
    )
    assert _requested(_set(original, ledger)) == []
    original, ledger = _prose("Người Ba con gà.", [("entity", "Người Ba con gà", [])])
    assert _requested(_set(original, ledger)) == []


def test_atk_239_idn_04_two_overlapping_entities_never_waive() -> None:
    original, ledger = _prose(
        "Henry VIII.",
        [("entity", "Henry VIII", []), ("entity", "VIII", [])],
    )
    assert _requested(_set(original, ledger)) == []


# ATK-239 class 4: ledger trust and planner mistakes.


@pytest.mark.parametrize(
    "text",
    [
        "three white dogs.",
        "Three White Dogs.",
        "Two Of The Dogs.",
        "Two pairs of shoes.",
        "A Dozen eggs.",
        "Ba pho tượng.",
        "ba pho tượng.",
        "Năm con mèo.",
        "Hai Bà Trưng.",
        "Vier Katzen.",
    ],
)
def test_atk_239_trs_01_a_counting_position_vetoes_the_ledger(text: str) -> None:
    original, ledger = _prose(text, [("entity", text.rstrip("."), [])])
    keyword_set = _set(original, ledger)
    assert _requested(keyword_set) == [], text
    assert keyword_set.keywords[0].waived_numbers == frozenset()


def test_atk_239_trs_02_a_number_outside_the_entity_span_is_never_waived() -> None:
    original, ledger = _tags("entity:Henry VIII")
    (entity,) = ledger.requirements
    negative = generation_negative_scope(ledger, original=original, planner_settings=PLANNER)
    segments = tuple(
        (item.start, item.end) for item in planner_segments(original, max_atomic_excerpt_units=4)
    )
    start, end = entity.source.start, entity.source.end
    assert start is not None and end is not None
    proven = number_waiver(
        ledger,
        entity,
        original=original,
        spans=((start, end),),
        segments=segments,
        negative=negative,
    )
    assert proven == NumberWaiver(spans=(frozenset({(6, 10)}),), words=frozenset({"viii"}))
    # A shorter ENTITY never lends its sense to a token beyond its end.
    short = entity.model_copy(update={"source": entity.source.model_copy(update={"end": end - 5})})
    assert (
        number_waiver(
            ledger,
            short,
            original=original,
            spans=((start, end),),
            segments=segments,
            negative=negative,
        )
        is None
    )
    # An entity in the negative scope, or a ledger whose requirement lost its offsets.
    assert (
        number_waiver(
            ledger,
            entity,
            original=original,
            spans=((start, end),),
            segments=segments,
            negative=frozenset({entity.id}),
        )
        is None
    )


def test_atk_239_trs_03_a_payload_v2_reply_never_waives() -> None:
    original, ledger = _v2("Henry VIII.", [("entity", "Henry VIII")])
    assert ledger.coverage_verdict is CoverageVerdict.TRUSTED
    keyword_set = _set(original, ledger)
    # G5: a v2 reply carries no polarity record, so nothing is admitted at all (no waiver can
    # apply, and the cause is the closed reason, never a word read).
    assert _statuses(keyword_set) == []
    assert {item.reason for item in keyword_set.excluded} == {"negation_scope_unproven"}


def test_atk_239_trs_04_a_count_depending_on_the_entity_refuses_its_waiver() -> None:
    original, ledger = _prose(
        "Henry VIII, twice.",
        [("entity", "Henry VIII", []), ("count", "twice", [0])],
    )
    assert _extract(original, ledger).requested == ()
    entity = next(item for item in ledger.requirements if item.kind is RequirementKind.ENTITY)
    start, end = entity.source.start, entity.source.end
    assert start is not None and end is not None
    segments = tuple(
        (item.start, item.end)
        for item in planner_segments(
            original, max_atomic_excerpt_units=PLANNER.max_atomic_excerpt_units
        )
    )
    # Proven without the COUNT, refused with it: the dependency alone decides.
    without = ledger.model_copy(
        update={
            "requirements": tuple(
                item for item in ledger.requirements if item.kind is not RequirementKind.COUNT
            )
        }
    )
    arguments: dict[str, Any] = {
        "original": original,
        "spans": ((start, end),),
        "segments": segments,
        "negative": frozenset(),
    }
    assert number_waiver(without, entity, **arguments) is not None
    assert number_waiver(ledger, entity, **arguments) is None


# ATK-239 class 5: multilingual homographs.


def test_atk_239_hom_01_a_cross_language_homograph_is_a_number_in_every_profile() -> None:
    original, ledger = _prose(
        "A soldier, a BA degree.",
        [("entity", "A soldier", []), ("attribute", "a BA degree", [0])],
    )
    assert _requested(_set(original, ledger)) == []
    original, ledger = _prose("ba người lính.", [("entity", "ba người lính", [])])
    assert _requested(_set(original, ledger)) == []


@pytest.mark.parametrize(
    ("tags", "admitted"),
    [
        ("entity:anh Ba", True),
        ("entity:cô Năm", True),
        ("entity:người ba", False),
        ("entity:ba tôi", True),
        ("entity:Ba tôi", True),
        ("entity:năm mới", False),
        ("entity:ba người", False),
        ("entity:năm con mèo", False),
        ("entity:Thứ Ba", False),
        ("entity:con thứ ba", False),
        ("entity:Sau", False),
    ],
)
def test_atk_239_hom_02_vietnamese_kinship_count_and_ordinal(tags: str, admitted: bool) -> None:
    statuses = [item.status for item in _keyword_set(tags).keywords]
    assert statuses == (["request"] if admitted else ["query_unsupported"]), tags


@pytest.mark.parametrize(
    ("tags", "admitted"),
    [
        ("entity:ba tôi", True),
        ("entity:ba của em", True),
        ("entity:ba con", True),
        ("entity:Ba của chúng tôi", True),
        ("entity:người ba tôi", True),
        ("entity:BA TÔI", True),
        ("entity:ba con mèo", False),
        ("entity:ba tôi và mèo", False),
        ("entity:ba tôi tôi", False),
        ("entity:ba toi", False),
        ("entity:ba cua em", False),
        ("entity:ba của", False),
        ("entity:ba-tôi", False),
        ("entity:năm mới", False),
        ("entity:ba nó", False),
        ("entity:three tôi", False),
        ("entity:thứ ba tôi", False),
        ("entity:ảnh ba tôi", False),
        ("entity:tấm ba tôi", False),
    ],
)
def test_the_kinship_form_admits_only_a_closed_pronoun_at_the_clause_end(
    tags: str, admitted: bool
) -> None:
    # PM triage of attempt 1: "ba" = father before a closed Vietnamese pronoun (exact
    # accents, optional "của") that ends the clause; "con" is also a classifier, so any
    # word after the pronoun refuses. "nó" stays refused as deixis (flaw 2).
    keyword_set = _keyword_set(tags)
    if not admitted:
        # "ba nó" is excluded earlier: "nó" is Vietnamese deixis (R3-GATE-NOFAMILY, old reason:
        # its skeleton was the English cue "no"; it is no denial cue now).
        assert _requested(keyword_set) == [], tags
        assert all(item.waived_numbers == frozenset() for item in keyword_set.keywords)
        return
    (item,) = keyword_set.keywords
    assert item.status == "request", tags
    assert item.subject is not None and item.waived_numbers == frozenset({"ba"})
    assert generation_subject_is_safe(item.subject, waived_numbers=item.waived_numbers)


def test_the_kinship_form_needs_the_ledger_to_bind_the_pronoun_and_no_count() -> None:
    # The ENTITY binds "Ba tôi" but a word follows in the clause: refused.
    original, ledger = _prose(
        "Ba tôi và mèo.",
        [("entity", "Ba tôi", []), ("relation", "Ba tôi và mèo", None), ("entity", "mèo", [])],
    )
    assert _requested(_set(original, ledger)) == ["mèo"]
    # The ENTITY binds only "ba": the pronoun lies outside it, so no kinship sense.
    original, ledger = _prose(
        "Vẽ ba tôi.", [("event", "Vẽ ba", None), ("entity", "ba", []), ("entity", "tôi", [])]
    )
    keyword_set = _set(original, ledger)
    original_ok, ledger_ok = _prose(
        "Vẽ ba tôi.", [("event", "Vẽ ba tôi", None), ("entity", "ba tôi", [])]
    )
    assert _requested(_set(original_ok, ledger_ok)) == ["ba tôi"]
    assert _requested(keyword_set) == ["tôi"]
    assert keyword_set.keywords[0].status == "query_unsupported"
    # Any ledger COUNT on "ba" refuses, overlapping or depending on the ENTITY.
    for items in (
        [("entity", "ba tôi", []), ("count", "ba", [0])],
        [("entity", "ba tôi", []), ("count", "ba tôi", [0])],
    ):
        original, ledger = _prose("ba tôi.", items)
        assert _requested(_set(original, ledger)) == [], items


def test_atk_239_hom_03_european_homographs_follow_the_listed_cardinals() -> None:
    # "vier" and "neuf" are listed cardinals: a counting position refuses, a name admits.
    assert _requested(_keyword_set("entity:vier Hunde")) == []
    assert _requested(_keyword_set("entity:neuf chats")) == []
    assert _requested(_keyword_set("entity:Rue Neuf")) == ["rue neuf"]
    # German "elf" (11) was left out of the VOCAB list because of English "elf"; R-239
    # never adds a sense to an unlisted word (residual, recorded in the task file).
    assert number_tokens("elf Hunde") == ()


# ATK-239 class 6: failure paths.


def test_atk_239_flr_01_an_invalid_waiver_raises_and_never_admits() -> None:
    with pytest.raises(TypeError):
        NumberWaiver(spans=[frozenset()], words=frozenset())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        NumberWaiver(spans=(frozenset(),), words={"viii"})  # type: ignore[arg-type]
    waiver = NumberWaiver(spans=(frozenset({(6, 10)}),), words=frozenset({"viii"}))
    with pytest.raises(ValueError, match="one span set per raw text"):
        keyword_refusal(("Henry VIII", "x"), "henry viii x", GATE, waiver=waiver)
    with pytest.raises(TypeError):
        keyword_refusal(
            ("Henry VIII",),
            "henry viii",
            GATE,
            waiver=object(),  # type: ignore[arg-type]
        )
    with pytest.raises(TypeError):
        generation_subject_refusal("Henry VIII", waived_numbers={"viii"})  # type: ignore[arg-type]
    # A waiver names offsets, not words: the wrong offsets keep the refusal.
    wrong = NumberWaiver(spans=(frozenset({(0, 5)}),), words=frozenset({"viii"}))
    assert keyword_refusal(("Henry VIII",), "henry viii", GATE, waiver=wrong) == NUMERAL
    assert keyword_refusal(("Henry VIII",), "henry viii", GATE, waiver=waiver) is None


def test_atk_239_flr_02_an_untrusted_ledger_never_waives() -> None:
    original, ledger = _tags("entity:Henry VIII")
    untrusted = ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW})
    (entity,) = ledger.requirements
    start, end = entity.source.start, entity.source.end
    assert start is not None and end is not None
    assert (
        number_waiver(
            untrusted,
            entity,
            original=original,
            spans=((start, end),),
            segments=((0, end),),
            negative=frozenset(),
        )
        is None
    )
    assert _extract(original, untrusted).candidates == ()


def test_atk_239_flr_03_a_count_in_another_segment_never_reaches_a_name() -> None:
    original, ledger = _prose(
        "Three animals. Henry VIII.",
        [
            ("count", "Three animals", [1]),
            ("entity", "animals", []),
            ("entity", "Henry VIII", []),
        ],
    )
    keyword_set = _set(original, ledger)
    assert _requested(keyword_set) == ["animals", "henry viii"]
    assert keyword_set.keywords[0].waived_numbers == frozenset()


def test_the_gate_alone_still_refuses_every_number_word() -> None:
    for text in ("Henry VIII", "anh Ba", "Formula One"):
        assert keyword_refusal((text,), text.casefold(), GATE) == NUMERAL
        assert not generation_subject_is_safe(text)


# Attempt 2, F1: only "ba" (father) has a kinship reading; every other cardinal before a
# pronoun is a count, and a colon after the pronoun introduces the counted things.

_VIETNAMESE_COUNTS = [
    "năm con",
    "mười con",
    "trăm con",
    "nghìn con",
    "ngàn con",
    "mươi con",
    "hai em",
    "sáu chị",
    "bốn anh",
    "tám cháu",
    "bảy con",
    "chín cháu",
    "hai chúng tôi",
    "mười họ",
    "hai của em",
]


@pytest.mark.parametrize("text", _VIETNAMESE_COUNTS)
def test_a2_f1_a_cardinal_other_than_ba_before_a_pronoun_is_a_count(text: str) -> None:
    keyword_set = _keyword_set(f"entity:{text}")
    assert [item.status for item in keyword_set.keywords] == ["query_unsupported"], text
    assert keyword_set.keywords[0].waived_numbers == frozenset()
    # The planner double also misses the COUNT, as in ATK-239-TRS-01: the veto alone refuses.
    original, ledger = _prose(
        f"Vẽ mèo mẹ và {text}.",
        [("event", f"Vẽ mèo mẹ và {text}", None), ("entity", "mèo mẹ", []), ("entity", text, [])],
    )
    assert _requested(_set(original, ledger)) == ["mèo mẹ"]


def test_a2_f1_a_colon_after_the_kinship_pronoun_is_an_enumeration() -> None:
    items: list[Item] = [
        ("event", "Vẽ ba con", None),
        ("entity", "ba con", []),
        ("entity", "mèo", []),
        ("entity", "chó", []),
    ]
    original, ledger = _prose("Vẽ ba con: mèo, chó.", items)
    assert _requested(_set(original, ledger)) == ["mèo", "chó"]
    # The same phrase ending the clause by a comma, a full stop or "!" stays the kinship form.
    for closer in (".", ",", "!"):
        original, ledger = _prose(
            f"Vẽ ba tôi{closer}", [("event", "Vẽ ba tôi", None), ("entity", "ba tôi", [])]
        )
        assert _requested(_set(original, ledger)) == ["ba tôi"], closer


# Attempt 2, F2: a noun that numbers a choice, draft, step or part is an index position.

_INDEX_HEAD_PHRASES = [
    "Index Two",
    "Variation Two",
    "Variations Two",
    "Choice Two",
    "Alternative Two",
    "Draft Two",
    "Take Two",
    "Attempt Two",
    "Edit Two",
    "Output Two",
    "Result Two",
    "Generation Two",
    "Mockup Two",
    "Sketch Two",
    "Step Two",
    "Part Two",
    "Scene Two",
    "Item Two",
    "Entries Two",
    "Tab Two",
    "Card Two",
    "Stills Two",
    "Plate Two",
    "Template Two",
    "Layout Two",
    "Pick Two",
    "Case Two",
    "Option Two",
    "Version Two",
    "Sample Two",
    "Example Two",
    "Panel II",
    "Shot Two",
    "Ejemplo Dos",
    "Opcion Tres",
    "Beispiel Zwei",
    "Schritt Drei",
    "Exemple Deux",
    "ví dụ Hai",
    "số Ba",
    "mẫu Hai",
    "mẫu số Hai",
    "phương án Hai",
    "lựa chọn Ba",
    "kiểu Hai",
    "lần Hai",
    "bước Ba",
    "phần Hai",
    "cảnh Ba",
    "kết quả Ba",
    "phiên bản Ba",
    "bản Hai",
    "khung Hai",
    "Henry VIII step",
    "Size Eight",
    "cỡ Tám",
    "Indices Two",
    "Schritte Zwei",
    "Beispiele Zwei",
    "Voorbeelden Twee",
    "Stappen Twee",
    "ví dụ mới Hai",
    "ví dụ lớn Hai",
    "lựa chọn mới Hai",
    "kết quả tốt Ba",
    "ví dụ lớn đẹp Hai",
    "kết quả cuối tốt Ba",
    "mẫu lớn đẹp Hai",
    "Big Example Two",
    "Final Big Example Two",
    "Final Result Three",
    "New Example Two",
]


@pytest.mark.parametrize("phrase", _INDEX_HEAD_PHRASES)
def test_a2_f2_an_index_head_noun_keeps_the_number_refused(phrase: str) -> None:
    keyword_set = _keyword_set(f"entity:{phrase}")
    # Refused as unsupported, or excluded earlier by a denial cue ("bản" skeleton is "ban").
    assert all(item.status != "request" for item in keyword_set.keywords), phrase
    assert all(item.waived_numbers == frozenset() for item in keyword_set.keywords)


@pytest.mark.parametrize(
    ("text", "phrase"),
    [
        ("Use Example Two.", "Example Two"),
        ("Dùng ví dụ Hai.", "ví dụ Hai"),
        ("Dùng số Ba.", "số Ba"),
        ("Dùng phương án Hai.", "phương án Hai"),
        ("Dùng ví dụ mới Hai.", "ví dụ mới Hai"),
        ("Dùng lựa chọn mới Hai.", "lựa chọn mới Hai"),
        ("Shoes in Size Eight.", "Size Eight"),
    ],
)
def test_a2_f2_a_translated_index_form_refuses_like_the_english_one(text: str, phrase: str) -> None:
    original, ledger = _prose(text, [("event", text.rstrip("."), None), ("entity", phrase, [])])
    assert _requested(_set(original, ledger)) == [], text


@pytest.mark.parametrize(
    "tags", ["entity:Toy Story Two", "entity:Henry VIII", "entity:Rocky Two", "entity:anh Hai"]
)
def test_a2_f2_a_name_without_an_index_head_stays_admitted(tags: str) -> None:
    assert [item.status for item in _keyword_set(tags).keywords] == ["request"], tags


# Attempt 2, F3: the normalized query joins MERGED spans, so a token can exist only there.


def test_a2_f3_a_number_made_only_by_merged_spans_is_never_lifted() -> None:
    # Decision 533: the ledger no longer binds an excerpt that cuts a word, so the planner path
    # cannot produce the cut spans "fit X" + "I tall" of the word "XI" any more (the attack is
    # closed one layer earlier). The waiver proof below keeps them as hand-made spans.
    text = "Louis XI, fit XI tall."
    cut: list[Item] = [("entity", "Louis XI", []), ("attribute", "fit X", [0])]
    with pytest.raises(AssertionError):
        _prose(text, cut)
    items: list[Item] = [
        ("entity", "Louis XI", []),
        ("attribute", "fit XI", [0]),
        ("attribute", "tall", [0]),
    ]
    original, ledger = _prose(text, items)
    keyword_set = _set(original, ledger)
    assert _statuses(keyword_set) == [("louis xi fit xi tall", "query_unsupported")]
    assert keyword_set.keywords[0].waived_numbers == frozenset()
    # The merged-span proof is in number_waiver itself, not only in the gate.
    entity = next(item for item in ledger.requirements if item.kind is RequirementKind.ENTITY)
    merged_cut_spans = ((0, 8), (10, 15), (15, 21))  # "Louis XI", "fit X", "I tall"
    spans = merged_cut_spans
    segments = tuple(
        (item.start, item.end)
        for item in planner_segments(
            original, max_atomic_excerpt_units=PLANNER.max_atomic_excerpt_units
        )
    )
    arguments: dict[str, Any] = {"original": original, "segments": segments}
    assert number_waiver(ledger, entity, spans=spans, negative=frozenset(), **arguments) is None
    # Control: the entity span alone proves "xi" (nothing else holds a number token).
    only = number_waiver(ledger, entity, spans=spans[:1], negative=frozenset(), **arguments)
    assert only == NumberWaiver(spans=(frozenset({(6, 8)}),), words=frozenset({"xi"}))


# Attempt 2, F4: the three invariant lines the first review mutated without a test failing.


def test_a2_f4_the_name_head_must_lie_inside_the_entity_span() -> None:
    raw = "Henry VIII."
    assert number_in_name_position(raw, 6, 10, entity=(0, 10), segment=(0, 11))
    assert not number_in_name_position(raw, 6, 10, entity=(6, 10), segment=(0, 11))
    assert not number_in_name_position("Anh Ba.", 4, 6, entity=(4, 6), segment=(0, 7))
    for text, outer, inner in (("Henry VIII.", "Henry VIII", "VIII"), ("Anh Ba.", "Anh Ba", "Ba")):
        original, ledger = _prose(text, [("relation", outer, None), ("entity", inner, [])])
        keyword_set = _set(original, ledger)
        assert _requested(keyword_set) == [], text
        assert keyword_set.keywords[0].waived_numbers == frozenset()


def test_a2_f4_the_word_before_a_kinship_noun_must_be_plain() -> None:
    assert number_in_name_position("ma ba tôi.", 3, 5, entity=(0, 9), segment=(0, 10))
    # A one-letter word, a number or an index noun before "ba" keeps the kinship form out.
    for raw in ("x ba tôi.", "hai ba tôi.", "bước ba tôi."):
        start = raw.index("ba")
        assert not number_in_name_position(
            raw, start, start + 2, entity=(0, len(raw) - 1), segment=(0, len(raw))
        ), raw
    # The previous word outside the ENTITY span is not read (K3 reads inside the entity).
    assert number_in_name_position("x ba tôi.", 2, 4, entity=(2, 8), segment=(0, 9))


@pytest.mark.parametrize("kind", ["identity", "global", "negative", "count", "attribute"])
def test_a2_f4_only_entity_relation_and_event_may_overlap_a_waived_number(kind: str) -> None:
    depends = None if kind in {"identity", "global"} else [0]
    original, ledger = _prose(
        "Henry VIII.", [("entity", "Henry VIII", []), (kind, "VIII", depends)]
    )
    assert _requested(_set(original, ledger)) == [], kind


@pytest.mark.parametrize("kind", ["relation", "event"])
def test_a2_f4_a_relation_or_event_over_the_name_keeps_the_waiver(kind: str) -> None:
    original, ledger = _prose(
        "Henry VIII.", [("entity", "Henry VIII", []), (kind, "Henry VIII", None)]
    )
    assert _requested(_set(original, ledger)) == ["henry viii"], kind


# Attempt 2, sibling: a numeral spelled with a combining mark must not be admitted.


@pytest.mark.parametrize(
    "tags",
    [
        "entity:Henry VIIÌ",
        "entity:Louis XÌ",
        "entity:Henry IÌ",
        "entity:Henry VIII\N{COMBINING GRAVE ACCENT}",
        "entity:Henry V\N{COMBINING DIAERESIS}III",
        "entity:Louis XI\N{COMBINING ACUTE ACCENT}V",
    ],
)
def test_a2_sibling_a_marked_roman_numeral_is_never_admitted(tags: str) -> None:
    keyword_set = _keyword_set(tags)
    assert all(item.status != "request" for item in keyword_set.keywords), tags
    assert all(item.waived_numbers == frozenset() for item in keyword_set.keywords)
    for subject in ("Henry VIIÌ", "Louis XÌ"):
        assert not generation_subject_is_safe(subject)
        assert not generation_subject_is_safe(subject, waived_numbers=frozenset({"viii", "xi"}))
    assert keyword_refusal(("Henry VIIÌ",), "henry viiì", GATE) == NUMERAL


@pytest.mark.parametrize("tags", ["entity:ví da", "entity:vì sao", "entity:Louis Xì"])
def test_a2_sibling_a_marked_vietnamese_word_is_not_a_numeral(tags: str) -> None:
    assert [item.status for item in _keyword_set(tags).keywords] == ["request"], tags


# The tracked attack table: every pre-mortem attack names a test that exists.

ATTACK_TABLE = {
    "ATK-239-UNI-01": "test_atk_239_uni_01_an_unaccented_count_never_reads_as_a_name",
    "ATK-239-UNI-02": "test_atk_239_uni_02_offsets_are_raw_code_points_and_a_cut_word_is_refused",
    "ATK-239-UNI-03": "test_atk_239_uni_03_an_invisible_character_never_joins_or_hides_a_count",
    "ATK-239-NEG-01": "test_atk_239_neg_01_a_negated_count_never_returns_by_its_number",
    "ATK-239-NEG-02": "test_atk_239_neg_02_a_zero_word_is_never_read_and_never_a_sense",
    "ATK-239-NEG-03": "test_atk_239_neg_03_a_privative_word_lifts_no_numeral",
    "ATK-239-IDN-01": "test_atk_239_idn_01_an_image_noun_index_or_deixis_is_never_waived",
    "ATK-239-IDN-02": "test_atk_239_idn_02_an_ordinal_attribute_or_quantity_attribute_never_merges",
    "ATK-239-IDN-03": "test_atk_239_idn_03_a_classifier_position_beats_any_preceding_noun",
    "ATK-239-TRS-01": "test_atk_239_trs_01_a_counting_position_vetoes_the_ledger",
    "ATK-239-TRS-02": "test_atk_239_trs_02_a_number_outside_the_entity_span_is_never_waived",
    "ATK-239-TRS-03": "test_atk_239_trs_03_a_payload_v2_reply_never_waives",
    "ATK-239-HOM-01": "test_atk_239_hom_01_a_cross_language_homograph_is_a_number_in_every_profile",
    "ATK-239-HOM-02": "test_atk_239_hom_02_vietnamese_kinship_count_and_ordinal",
    "ATK-239-HOM-03": "test_atk_239_hom_03_european_homographs_follow_the_listed_cardinals",
    "ATK-239-FLR-01": "test_atk_239_flr_01_an_invalid_waiver_raises_and_never_admits",
    "ATK-239-FLR-02": "test_atk_239_flr_02_an_untrusted_ledger_never_waives",
    "ATK-239-FLR-03": "test_atk_239_flr_03_a_count_in_another_segment_never_reaches_a_name",
}


def test_the_r239_attack_table_has_18_rows_and_every_row_names_a_test() -> None:
    assert len(ATTACK_TABLE) == 18
    assert all(callable(globals().get(name)) for name in ATTACK_TABLE.values())


# Property: no token the ledger or the veto marks as a count, index or image reference is
# ever admitted, across random ledgers and spellings.

_NAMES = ("Henry", "Formula", "anh", "Louis", "chị", "Rue")
_NOUNS = ("con", "pho", "tượng", "dogs", "of", "pairs", "hat")
_NUMBERS = ("VIII", "viii", "One", "one", "Ba", "ba", "Hai", "năm", "Năm", "XL", "Two", "three")
_INDEX = ("page", "Page", "frame", "photo", "ảnh", "second", "thứ", "Top", "sau")
_HEADS = ("Take", "step", "Index", "số", "Bước", "draft")
_FOLLOWERS = ("tôi", "của", "em", "con", "toi", "mới", "chúng")
_WORDS = (*_NAMES, *_NOUNS, *_NUMBERS, *_INDEX, *_HEADS, *_FOLLOWERS)
_CLOSERS = (".", ".", ".", ",", ":", ";", "!")
# The kinship followers of the pool (exact accents) and the Vietnamese cardinals.
_ORACLE_FOLLOWERS = {("tôi",), ("em",), ("con",), ("chúng", "tôi"), ("anh",), ("chị",)}
# Ground truth, not the rule restated: of the Vietnamese cardinals only "ba" is also a
# kinship noun ("my father"); "hai", "năm" and every other one before a pronoun is a count.
_VIETNAMESE_KEYS = {"ba"}
_KINSHIP_SKELETONS = {"ba"}
_INDEX_HEAD_KEYS = {"take", "step", "index", "số", "bước", "draft"}
_NUMBER_KEYS = {word.casefold() for word in _NUMBERS}
# Always refused; the weak nouns "page" and "frame" refuse only near deixis or a number.
_INDEX_KEYS = {"photo", "ảnh", "second", "thứ", "top", "sau"}
_WEAK_OR_IMAGE = {"page", "frame", "photo", "ảnh"}
_SPELLINGS: tuple[Callable[[str], str], ...] = (str, str.upper, str.lower, str.title)


@st.composite
def _ledgers(draw: st.DrawFn) -> tuple[str, list[Item]]:
    def spelled() -> str:
        return draw(st.sampled_from(_SPELLINGS))(draw(st.sampled_from(_WORDS)))

    words = [spelled() for _ in range(draw(st.integers(1, 4)))]
    cuts: list[int] = []
    if len(words) > 1:
        cuts = sorted(draw(st.sets(st.integers(1, len(words) - 1), max_size=len(words) - 1)))
    bounds = list(zip([0, *cuts], [*cuts, len(words)], strict=True))
    shape = draw(st.sampled_from(("none", "name", "kinship")))
    if shape != "none":
        # Bias towards the name shape ("Henry VIII") and the kinship shape ("ba của tôi")
        # so admissions are exercised; a trailing word sometimes follows (a count).
        if shape == "name":
            tail = [draw(st.sampled_from(_NAMES)), draw(st.sampled_from(_NUMBERS))]
        else:
            tail = [draw(st.sampled_from(("ba", "Ba", "hai", "năm", "two")))]
            tail += draw(st.sampled_from(([], ["của"], ["cua"])))
            tail += draw(st.sampled_from((["tôi"], ["em"], ["con"], ["chúng", "tôi"], ["toi"])))
        tail += [spelled() for _ in range(draw(st.sampled_from((0, 0, 0, 1))))]
        bounds.append((len(words), len(words) + len(tail)))
        words += tail
    kinds = ("entity", "entity", "entity", "count", "attribute", "relation")
    items: list[Item] = [
        (draw(st.sampled_from(kinds)), " ".join(words[low:high]), None) for low, high in bounds
    ]
    if draw(st.booleans()):
        low = draw(st.integers(0, len(words) - 1))
        high = draw(st.integers(low + 1, len(words)))
        items.append(
            (
                draw(st.sampled_from(("count", "attribute", "identity", "global"))),
                " ".join(words[low:high]),
                None,
            )
        )
    return " ".join(words) + draw(st.sampled_from(_CLOSERS)), items


def _trusted(text: str, items: Sequence[Item]) -> tuple[PromptEnvelope, RequirementLedger]:
    try:
        return _prose(text, items)
    except (AssertionError, StopIteration, ValueError):
        assume(False)
        raise


@given(_ledgers())
def test_no_count_index_or_image_token_is_ever_admitted_property(
    drawn: tuple[str, list[Item]],
) -> None:
    text, items = drawn
    original, ledger = _trusted(text, items)
    raw = original.raw_content
    by_id = {item.id: item for item in ledger.requirements}
    extraction = _extract(original, ledger)
    waived = {word for words in extraction.waived_numbers.values() for word in words}
    event(f"number word waived: {bool(waived)}")
    event(f"Vietnamese cardinal waived: {bool(waived & _KINSHIP_SKELETONS)}")
    for candidate in extraction.requested:
        entity = by_id[candidate.requirement_id]
        assert entity.source.start is not None and entity.source.end is not None
        spans = [
            (item.source.start, item.source.end)
            for item in ledger.requirements
            if item.id == entity.id
            or (item.kind is RequirementKind.ATTRIBUTE and entity.id in item.depends_on)
        ]
        words: list[tuple[int, int, str]] = []
        cursor = 0
        closer = raw[-1]
        for word in raw.rstrip(".,:;!").split(" "):
            words.append((cursor, cursor + len(word), word))
            cursor += len(word) + 1
        for position, (start, end, word) in enumerate(words):
            inside = any(
                low is not None and high is not None and low <= start and end <= high
                for low, high in spans
            )
            if not inside:
                continue
            key = word.casefold()
            assert key not in _INDEX_KEYS, (text, candidate.query)
            if key not in _NUMBER_KEYS:
                continue
            overlapping = [
                item
                for item in ledger.requirements
                if item.source.start is not None
                and item.source.end is not None
                and item.source.start < end
                and start < item.source.end
            ]
            assert all(
                item.kind
                in {RequirementKind.ENTITY, RequirementKind.RELATION, RequirementKind.EVENT}
                for item in overlapping
            ), (text, candidate.query)
            assert entity.source.start <= start and end <= entity.source.end
            rest = [item[2].casefold() for item in words[position + 1 :]]
            if rest[:1] == ["của"]:
                rest = rest[1:]
            if rest:
                # Kinship form: a Vietnamese cardinal, then one closed pronoun with its
                # accents, ending the clause and bound inside the same ENTITY.
                assert key in _VIETNAMESE_KEYS, (text, candidate.query)
                assert tuple(rest) in _ORACLE_FOLLOWERS, (text, candidate.query)
                assert words[-1][1] <= entity.source.end, (text, candidate.query)
                assert closer != ":", (text, candidate.query)
            else:
                assert position > 0 and words[position - 1][0] >= entity.source.start
                assert word[0].isupper()
            nearby = words[max(0, position - 2) : position + 3]
            assert not any(item[2].casefold() in _WEAK_OR_IMAGE for item in nearby)
            assert not any(item[2].casefold() in _INDEX_HEAD_KEYS for item in nearby)
            assert not any(
                item.kind is RequirementKind.COUNT and entity.id in item.depends_on
                for item in ledger.requirements
            )
