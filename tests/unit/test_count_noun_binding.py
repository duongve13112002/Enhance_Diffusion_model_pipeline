"""The counted thing binds on the source side, the SAM concept by provenance (G2h).

SAM takes English, so a requirement in any other language can never quote its concept: the check
across the translation was a defect. The planner's verbatim ``count_noun_quote`` binds the count
inside the requirement, and the audit reply row that wrote the English target states the source
words it rendered. These tests hold no word list: the languages are fixtures of the claim, not
rules of the code.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.audit_plan import (
    AuditPlan,
    EditOperationKind,
    RequirementKind,
    RequirementStatus,
)
from image_correction.count_observation import (
    attested_total,
    change_of,
    counted_quotes,
    quotes_bound,
    same_quote,
    target_read,
)
from image_correction.count_reading_carrier import (
    CountReadingApproval,
    check_carrier,
    readings_digest,
)
from image_correction.count_removal import (
    CountRemovalError,
    concept_recorded,
    count_bindings,
    removal_task,
    stored_count_bindings,
)
from image_correction.language_fields import CountReading, evaluate_fields
from image_correction.observation_audit import EditProposal, assemble_audit_plan
from image_correction.planner_wire_schema import (
    PLANNER_WIRE_SCHEMA_REVISION_V10,
    PLANNER_WIRE_SCHEMA_REVISION_V11,
    planner_wire_schema_revision,
    project_requirement_planner_wire_schema,
)
from image_correction.prompt_segments import occurs_as_whole_words
from image_correction.requirement_ledger import (
    PlannerRequirementItem,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import (
    PLANNER_PROMPT_REVISION_V24,
    PLANNER_PROMPT_REVISION_V25,
    planner_prompt_revision,
)
from image_correction.sam_count_route import sam_reading
from tests.unit.test_count_removal import COUNT_REGION, SIDE, column_masks, sam_candidates
from tests.unit.test_missing_object_placement import (
    SAT,
    WRONG,
    make_ledger,
    validate_plan,
    verdicts,
)

# (language, requirement text, the number as written, the noun quote, another noun, the concept)
ROWS = [
    ("en", "3 cats", "3", "cats", "dogs", "cat"),
    ("vi", "3 con mèo", "3", "con mèo", "con chó", "cat"),
    ("de", "drei Katzen", "drei", "Katzen", "Hunde", "cat"),
    ("ru", "3 кошки", "3", "кошки", "собаки", "cat"),
    ("tr", "3 kedi", "3", "kedi", "köpek", "cat"),
    ("zh", "三只猫", "三只", "猫", "狗", "cat"),
    ("ar", "٣ قطط", "٣", "قطط", "كلاب", "cat"),
    ("vi-en", "3 con cat", "3", "con cat", "con dog", "cat"),
]
IDS = [row[0] for row in ROWS]


def reading(noun: str | None, value: int = 3, basis: str = "total") -> CountReading:
    return CountReading(basis, value, None, "single", True, noun)


def item(text: str, number: str, noun: str | None, value: int = 3) -> PlannerRequirementItem:
    return PlannerRequirementItem(
        segment=0,
        kind=RequirementKind.ENTITY,
        excerpt=text,
        polarity="affirmative",
        count_basis="total",
        count_value=value,
        count_unit="single",
        count_quote=number,
        count_noun_quote=noun,
    )


def evaluated(text: str, *items: PlannerRequirementItem):  # type: ignore[no-untyped-def]
    payload = RequirementPlannerPayload(
        contract_version="3",
        stage="requirement_planning",
        requirements=items,
        non_visual=(),
    )
    return evaluate_fields(payload, {0: text}, max_quote_characters=64).items[0]


@pytest.mark.parametrize(("lang", "text", "number", "noun", "other", "concept"), ROWS, ids=IDS)
def test_the_noun_quote_binds_a_count_in_every_language(
    lang: str, text: str, number: str, noun: str, other: str, concept: str
) -> None:
    bound = reading(noun)
    # The English concept takes no part: the bound text is the requirement's own quote.
    assert attested_total(text, (concept,), fields=True, reading=bound) == 3
    assert target_read(text, concept, fields=True, reading=bound)
    assert change_of(text, (concept,), fields=True, reading=reading(noun, 1, "removed")) == -1
    # Another noun as the quote of the same text never binds.
    assert attested_total(text, (noun,), fields=True, reading=reading(other)) is None
    assert change_of(text, (noun,), fields=True, reading=reading(other, 1, "removed")) is None


@pytest.mark.parametrize(("lang", "text", "number", "noun", "other", "concept"), ROWS, ids=IDS)
def test_sam_reads_only_the_quote_its_concept_came_from(
    lang: str, text: str, number: str, noun: str, other: str, concept: str
) -> None:
    status, observation = sam_reading(text, noun, 3, fields=True, reading=reading(noun))
    assert status is RequirementStatus.SATISFIED and observation is not None
    # A concept translated from another quote is the count of another noun.
    status, _ = sam_reading(text, other, 3, fields=True, reading=reading(noun))
    assert status is RequirementStatus.UNVERIFIABLE
    status, _ = sam_reading(text, concept, 3, fields=True, reading=reading(noun))
    assert status is (
        RequirementStatus.SATISFIED if noun == concept else RequirementStatus.UNVERIFIABLE
    )


def test_inflection_across_items_does_not_unbind_the_count() -> None:
    # The ENTITY is written "кошка" elsewhere in the prompt; the count item says "кошки".
    bound = reading("кошки")
    assert counted_quotes(bound, ("кошка",)) == ("кошки",)
    assert attested_total("3 кошки", ("кошка",), fields=True, reading=bound) == 3
    # Without the noun quote the spelling across inflection still fails closed.
    assert attested_total("3 кошки", ("кошка",), fields=True, reading=reading(None)) is None


@pytest.mark.parametrize(
    ("text", "noun"),
    [
        ("3 cupcakes", "cup"),
        ("3 cupcakes", "cakes"),
        ("3 кошки", "кош"),
        ("3 Katzen", "Katze"),
        ("3 con mèo", "mè"),
    ],
)
def test_a_quote_inside_a_longer_word_does_not_bind(text: str, noun: str) -> None:
    assert not quotes_bound(text, (noun,))
    assert attested_total(text, (noun,), fields=True, reading=reading(noun)) is None
    assert evaluated(text, item(text, "3", noun)).reasons == ("count_noun_not_in_item",)


def test_a_script_without_word_spacing_keeps_its_edges() -> None:
    assert quotes_bound("三只猫", ("猫",))
    assert occurs_as_whole_words("สามแมว", "แมว")


@pytest.mark.parametrize(
    ("text", "quote"),
    [("2 red cups", "blue cups"), ("2 apples", "cups"), ("2 red cups", "cups red")],
)
def test_another_modifier_or_noun_stays_unverifiable(text: str, quote: str) -> None:
    assert attested_total(text, (), fields=True, reading=reading(quote, 2)) is None


def test_a_reading_with_no_noun_quote_keeps_the_entity_binding() -> None:
    assert attested_total("3 cats", ("cats",), fields=True, reading=reading(None)) == 3
    assert attested_total("3 cats", ("dogs",), fields=True, reading=reading(None)) is None
    assert attested_total("3 cats", (), fields=True, reading=reading(None)) is None
    assert attested_total("3 cats", ("cats",), fields=True, reading=None) is None


@pytest.mark.parametrize(("lang", "text", "number", "noun", "other", "concept"), ROWS, ids=IDS)
def test_the_mint_check_accepts_the_noun_quote_and_stores_it(
    lang: str, text: str, number: str, noun: str, other: str, concept: str
) -> None:
    verdict = evaluated(text, item(text, number, noun))
    assert verdict.reasons == ()
    assert verdict.count is not None and verdict.count.noun == noun


@pytest.mark.parametrize(
    ("text", "number", "noun", "reason"),
    [
        ("3 cats", "3", "dogs", "count_noun_not_in_item"),
        ("3 cats and 3 cats", "3 cats", "cats", "count_quote_ambiguous"),
        ("3 cats", "3", "3 cats", "count_noun_holds_numeral"),
        ("three cats", "three", "three cats", "count_noun_overlaps_number"),
        ("cats and cats x", "x", "cats", "count_noun_ambiguous"),
    ],
)
def test_the_mint_check_refuses(text: str, number: str, noun: str, reason: str) -> None:
    assert reason in evaluated(text, item(text, number, noun)).reasons


def test_a_noun_quote_with_no_count_is_incomplete() -> None:
    lone = PlannerRequirementItem(
        segment=0,
        kind=RequirementKind.ENTITY,
        excerpt="cats",
        polarity="affirmative",
        count_noun_quote="cats",
    )
    assert evaluated("cats", lone).reasons == ("count_incomplete",)


def test_a_reply_without_the_field_reads_no_noun() -> None:
    verdict = evaluated("3 cats", item("3 cats", "3", None))
    assert verdict.reasons == ()
    assert verdict.count is not None and verdict.count.noun is None


def test_the_concept_is_bound_by_its_record_never_by_spelling() -> None:
    readings = {"r1": reading("con mèo", 1, "removed")}
    assert concept_recorded("cat", ("con mèo",), ("r1",), readings)
    assert concept_recorded("cat", ("CON  MÈO",), ("r1",), readings)
    # Another source quote, a contained quote and no record all refuse.
    assert not concept_recorded("dog", ("con chó",), ("r1",), readings)
    assert not concept_recorded("cat", ("mèo",), ("r1",), readings)
    assert not concept_recorded("cat", None, ("r1",), readings)
    assert not concept_recorded("cat", (), ("r1",), readings)
    assert not concept_recorded(None, ("con mèo",), ("r1",), readings)
    # A member with no reading, or a reading with no noun, has no source to agree with.
    assert not concept_recorded("cat", ("con mèo",), ("r2",), readings)
    assert not concept_recorded(
        "cat", ("con mèo",), ("r1",), {"r1": replace(readings["r1"], noun=None)}
    )


def test_a_merged_removal_needs_every_members_record() -> None:
    readings = {"r1": reading("mug", 1, "removed"), "r2": reading("mugs", 2, "removed")}
    assert concept_recorded("mug", ("mug", "mugs"), ("r1", "r2"), readings)
    assert not concept_recorded("mug", ("mug", "cups"), ("r1", "r2"), readings)
    assert not concept_recorded("mug", ("mug",), ("r1", "r2"), readings)


def test_the_carrier_binds_the_noun_quote_and_an_older_digest_keeps_its_bytes() -> None:
    plain = CountReadingApproval(
        requirement_id="req_1", basis="total", value=3, unit="single", digit_bound=True
    )
    quoted = plain.model_copy(update={"noun_quote": "кошки"})
    assert "noun_quote" not in plain.model_dump(mode="json")
    assert readings_digest((plain,), ("ru",)) != readings_digest((quoted,), ("ru",))
    assert quoted.reading().noun == "кошки"
    carrier = check_carrier((quoted,), ("ru",), readings_digest((quoted,), ("ru",)))
    assert carrier.by_requirement()["req_1"].noun == "кошки"
    with pytest.raises(ValueError, match="digest"):
        check_carrier((quoted,), ("ru",), readings_digest((plain,), ("ru",)))


def test_the_planner_call_moves_to_v11_and_the_merged_default_stays() -> None:
    assert planner_wire_schema_revision(True) == PLANNER_WIRE_SCHEMA_REVISION_V10
    assert planner_wire_schema_revision(True, count_noun=True) == PLANNER_WIRE_SCHEMA_REVISION_V11
    assert planner_prompt_revision(True) == PLANNER_PROMPT_REVISION_V24
    assert planner_prompt_revision(True, count_noun=True) == PLANNER_PROMPT_REVISION_V25
    assert planner_prompt_revision(False, count_noun=True) != PLANNER_PROMPT_REVISION_V25

    def noun_on_every_branch(**options: bool) -> list[bool]:
        schema = project_requirement_planner_wire_schema([0], "^.+$", **options)
        branches = schema["properties"]["requirements"]["items"]["anyOf"]
        return ["count_noun_quote" in branch["properties"] for branch in branches]

    assert all(noun_on_every_branch(language_fields=True, count_noun=True))
    assert not any(noun_on_every_branch(language_fields=True))


def removal_plan(
    pieces: list[tuple[str, str]], target: str, *, quote: str | None, k: int = 1
) -> AuditPlan:
    """An app-compiled counted removal whose audit reply row wrote ``target`` from ``quote``."""

    # An ENTITY excerpt sits inside the count's text; the other pieces cover the prompt.
    prompt = ", ".join(text for kind, text in pieces if kind != "entity")
    ledger = make_ledger(prompt, pieces, max_excerpt_units=8)
    proposal = EditProposal(
        "existing_object", target, EditOperationKind.REMOVE, "Remove the extra.", k, quote
    )
    states = (WRONG, *([SAT] * (len(ledger.requirements) - 1)))
    payload = assemble_audit_plan(
        ledger=ledger, verdicts=verdicts(*states), proposals={0: proposal}
    )
    return validate_plan(payload, prompt)


def task(plan: AuditPlan, readings: dict[str, CountReading], instances: int = 4):  # type: ignore[no-untyped-def]
    return removal_task(
        plan,
        COUNT_REGION,
        sam_candidates(column_masks(instances)),
        width=SIDE,
        height=SIDE,
        readings=readings,
    )


@pytest.mark.parametrize(("lang", "text", "number", "noun", "other", "concept"), ROWS, ids=IDS)
def test_a_surplus_removes_the_english_concept_of_the_counted_quote(
    lang: str, text: str, number: str, noun: str, other: str, concept: str
) -> None:
    plan = removal_plan([("count", text), ("entity", noun)], concept, quote=noun)
    count_id = plan.requirements[0].id
    readings = {count_id: reading(noun)}
    assert plan.regions[-1].target_quotes == (noun,)
    assert task(plan, readings).selection_count == 1
    bindings = count_bindings(plan, readings)
    assert bindings[count_id].entities == (noun,)
    assert stored_count_bindings(plan.model_dump(mode="json"), readings) == bindings


@pytest.mark.parametrize(("lang", "text", "number", "noun", "other", "concept"), ROWS, ids=IDS)
@pytest.mark.parametrize("record", ["another_noun", "no_record"])
def test_a_concept_written_from_another_quote_is_refused(
    lang: str, text: str, number: str, noun: str, other: str, concept: str, record: str
) -> None:
    quote = other if record == "another_noun" else None
    plan = removal_plan([("count", text), ("entity", noun)], concept, quote=quote)
    readings = {plan.requirements[0].id: reading(noun)}
    with pytest.raises(CountRemovalError) as caught:
        task(plan, readings)
    assert caught.value.code == "count_removal_count_mismatch"


@pytest.mark.parametrize(
    ("text", "noun", "concept"),
    [
        ("xoá 1 con mèo", "con mèo", "cat"),
        ("retirer une tasse", "tasse", "cup"),
        ("eine Tasse entfernen", "Tasse", "cup"),
        ("移除一只猫", "猫", "cat"),
        ("أزل قطة", "قطة", "cat"),
        ("remove 1 con mèo", "con mèo", "cat"),
        ("remove one cup", "cup", "cup"),
    ],
)
def test_a_stated_removal_binds_its_concept_by_the_same_record(
    text: str, noun: str, concept: str
) -> None:
    plan = removal_plan([("attribute", text)], concept, quote=noun)
    removal_id = plan.requirements[0].id
    readings = {removal_id: reading(noun, 1, "removed")}
    assert task(plan, readings).requirement_id == removal_id
    bindings = count_bindings(plan, readings)
    assert bindings[removal_id].removed == 1
    assert stored_count_bindings(plan.model_dump(mode="json"), readings) == bindings
    assert count_bindings(removal_plan([("attribute", text)], concept, quote=None), readings) == {}


def test_an_english_requirement_with_no_noun_quote_needs_no_record() -> None:
    # A wire-v10 reading has no source to compare: the concept must be a quote of the requirement.
    plan = removal_plan([("attribute", "remove one cup")], "cup", quote=None)
    removal_id = plan.requirements[0].id
    assert task(plan, {removal_id: reading(None, 1, "removed")}).selection_count == 1


# Letters of three separated scripts (Latin, Vietnamese, Cyrillic), written as code points.
_LETTERS = "abcdefkmnrstu" + "".join(map(chr, (0xE0, 0x1EC3, 0x43A, 0x43E, 0x448)))
_WORD = st.text(alphabet=_LETTERS, min_size=1, max_size=8)


@given(_WORD, _WORD, _WORD)
def test_property_a_noun_binds_only_as_whole_words(left: str, noun: str, right: str) -> None:
    assert quotes_bound(f"{left} {noun} {right}", (noun,))
    # Glued to a letter, the same letters are part of a longer word, on either side.
    assert not quotes_bound(f"3 {left}{noun}", (noun,))
    assert not quotes_bound(f"3 {noun}{right}", (noun,))


@given(_WORD, _WORD)
def test_property_two_quotes_are_one_only_when_they_fold_equal(first: str, second: str) -> None:
    assert same_quote(first, first.upper())
    assert same_quote(first, second) == (first.casefold() == second.casefold())
    assert not same_quote(first, None)
    assert not same_quote(None, None)
