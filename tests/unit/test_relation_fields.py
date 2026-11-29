"""G7b: the planner's relation fields (wire-v12, prompt V26) and their checked ledger reading.

The model states ``relation_type`` (a closed enum) and ``relation_anchor`` (the ENTITY item the
relation hangs on, by position inside ``depends_on``) on a RELATION item. The application checks
the position only; no word of any language is read. Every reply here is a labelled double.
"""

from __future__ import annotations

from typing import Any, get_args

import pytest
from pydantic import ValidationError

from image_correction.audit_plan import RequirementKind
from image_correction.claude_schema import project_claude_response_schema
from image_correction.language_fields import (
    FieldStatus,
    evaluate_fields,
    ledger_record,
    ledger_relation_readings,
)
from image_correction.observation_audit import PlacementRelation
from image_correction.planner_wire_schema import (
    EXCERPT_CHARACTER_PATTERN,
    PLANNER_WIRE_SCHEMA_REVISION,
    planner_wire_schema_revision,
    project_requirement_planner_wire_schema,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    PlannerRequirementItem,
    RelationTypeName,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import (
    PLANNER_PROMPT_REVISION,
    PLANNER_REQUIRED_PROMPT_REVISION,
    PlannerAttemptKind,
    planner_prompt_revision,
    render_requirement_planner_prompt_for_envelopes,
)
from image_correction.wp8_grounding import PlacementRelation as Wp8PlacementRelation
from scripts.claude_schema_complexity import DOCUMENTED_OPTIONAL_LIMIT, measure
from tests.unit.test_missing_object_placement import make_ledger

# (language, the prompt as one segment, anchor entity excerpt, relation excerpt): the anchor entity
# occurs once, inside the relation sentence, as the planner prompt asks.
ROWS = [
    ("en", "a cup on the table", "the table", "a cup on the table"),
    ("vi", "một cái cốc trên bàn", "bàn", "một cái cốc trên bàn"),
    ("zh", "杯子在桌子左边", "桌子", "杯子在桌子左边"),
    ("ar", "كوب فوق الطاولة", "الطاولة", "كوب فوق الطاولة"),
    ("ru", "чашка на столе", "столе", "чашка на столе"),
]
IDS = [row[0] for row in ROWS]


def entity(text: str) -> PlannerRequirementItem:
    return PlannerRequirementItem(
        segment=0, kind=RequirementKind.ENTITY, excerpt=text, polarity="affirmative"
    )


def relation(text: str, **fields: Any) -> PlannerRequirementItem:
    fields.setdefault("depends_on", (0,))
    return PlannerRequirementItem(
        segment=0,
        kind=RequirementKind.RELATION,
        excerpt=text,
        polarity="affirmative",
        **fields,
    )


def evaluated(prompt: str, *items: PlannerRequirementItem):  # type: ignore[no-untyped-def]
    payload = RequirementPlannerPayload(
        contract_version="3", stage="requirement_planning", requirements=items, non_visual=()
    )
    return evaluate_fields(payload, {0: prompt}, max_quote_characters=64)


def test_the_enum_is_the_geometry_vocabulary_plus_other_in_every_copy() -> None:
    geometry = get_args(PlacementRelation)
    assert get_args(RelationTypeName) == (*geometry, "other")
    assert get_args(Wp8PlacementRelation) == geometry


def test_the_wire_revisions_and_the_fields_on_the_dependent_branch_only() -> None:
    assert planner_wire_schema_revision(True) == PLANNER_WIRE_SCHEMA_REVISION
    assert planner_wire_schema_revision(True, count_noun=True) == PLANNER_WIRE_SCHEMA_REVISION
    assert (
        planner_wire_schema_revision(True, count_noun=True, relation=True)
        == PLANNER_WIRE_SCHEMA_REVISION
    )
    assert planner_wire_schema_revision(False, count_noun=True, relation=True) == (
        PLANNER_WIRE_SCHEMA_REVISION
    )
    assert planner_prompt_revision(True, count_noun=True) == PLANNER_REQUIRED_PROMPT_REVISION
    assert planner_prompt_revision(True, count_noun=True, relation=True) == (
        PLANNER_REQUIRED_PROMPT_REVISION
    )

    def branches(**options: bool) -> list[dict[str, Any]]:
        schema = project_requirement_planner_wire_schema([0], EXCERPT_CHARACTER_PATTERN, **options)
        return schema["properties"]["requirements"]["items"]["anyOf"]

    independent, dependent = branches(language_fields=True, count_noun=True, relation=True)
    assert "relation_type" in dependent["properties"]
    assert "relation_anchor" in dependent["properties"]
    assert not {"relation_type", "relation_anchor"} & set(independent["properties"])
    assert dependent["properties"]["relation_type"]["enum"] == list(get_args(RelationTypeName))
    assert not {"relation_type", "relation_anchor"} & {*dependent["required"]}
    for branch in branches(language_fields=True, count_noun=True):
        assert "relation_type" not in branch["properties"]


def test_the_wire_count_is_pinned_at_the_providers_limit() -> None:
    """v10 20, v11 22, v12 24 optional parameters per place; the limit is 24 (N069)."""

    counts = []
    for options in ({}, {"count_noun": True}, {"count_noun": True, "relation": True}):
        raw = project_requirement_planner_wire_schema(
            [0, 1], EXCERPT_CHARACTER_PATTERN, language_fields=True, **options
        )
        counts.append(measure(project_claude_response_schema(raw)).optional_per_occurrence)
    assert counts == [20, 22, DOCUMENTED_OPTIONAL_LIMIT]


def test_the_planner_and_merged_prompts_ask_for_the_fields_only_when_required() -> None:
    original = build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content="a table, a cup on the table",
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )

    def render(**options: bool) -> Any:
        return render_requirement_planner_prompt_for_envelopes(
            original,
            None,
            source_image=None,
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            **options,
        )

    on = render(language_fields=True, count_noun=True, relation=True)
    off = render(language_fields=False, count_noun=True, relation=True)
    v25 = render(language_fields=True, count_noun=True)
    assert "relation_anchor" in on.system_text and "relation_anchor" not in off.system_text
    assert "relation_anchor" not in v25.system_text
    # G5k: the planner payload sends ``field_path`` of a structured prompt; V26 says what it is.
    assert "field_path" in on.system_text
    assert "field_path" not in off.system_text and "field_path" not in v25.system_text
    assert on.prompt_revision == PLANNER_REQUIRED_PROMPT_REVISION
    assert v25.prompt_revision == PLANNER_REQUIRED_PROMPT_REVISION
    assert off.prompt_revision == PLANNER_PROMPT_REVISION
    assert on.sha256 != v25.sha256


@pytest.mark.parametrize(("lang", "prompt", "noun", "text"), ROWS, ids=IDS)
def test_a_checked_relation_is_read_by_position_in_any_language(
    lang: str, prompt: str, noun: str, text: str
) -> None:
    verdict = evaluated(
        prompt, entity(noun), relation(text, relation_type="on", relation_anchor=0)
    ).items[1]
    assert verdict.status is FieldStatus.OK and not verdict.reasons
    assert verdict.relation is not None
    assert (verdict.relation.relation, verdict.relation.anchor) == ("on", 0)


PROMPT = "a cup on the table"


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"relation_type": "on"}, "relation_incomplete"),
        ({"relation_anchor": 0}, "relation_incomplete"),
        ({"relation_type": "on", "relation_anchor": 1}, "relation_anchor_not_participant"),
        (
            {"relation_type": "on", "relation_anchor": 0, "depends_on": ()},
            "relation_anchor_not_participant",
        ),
        (
            {"relation_type": "on", "relation_anchor": 0, "depends_on": None},
            "relation_anchor_not_participant",
        ),
    ],
    ids=["no-anchor", "no-type", "anchor-outside-depends", "empty-depends", "no-depends"],
)
def test_a_relation_field_that_does_not_check_out_refuses_with_its_reason(
    fields: dict[str, Any], reason: str
) -> None:
    verdict = evaluated(PROMPT, entity("the table"), relation(PROMPT, **fields)).items[1]
    assert verdict.status is FieldStatus.REFUSED
    assert reason in verdict.reasons and verdict.relation is None


def test_an_anchor_that_is_not_located_or_a_relation_on_another_kind_refuses() -> None:
    # The anchor entity occurs twice in the segment, so it has no unique span.
    twice = evaluated(
        "the table, a cup on the table",
        entity("the table"),
        relation(PROMPT, relation_type="on", relation_anchor=0),
    ).items[1]
    assert "relation_anchor_not_located" in twice.reasons
    # Only a RELATION item states a relation.
    wrong_kind = evaluated(
        PROMPT,
        entity("the table"),
        PlannerRequirementItem(
            segment=0,
            kind=RequirementKind.ATTRIBUTE,
            excerpt=PROMPT,
            polarity="affirmative",
            depends_on=(0,),
            relation_type="on",
            relation_anchor=0,
        ),
    ).items[1]
    assert "relation_on_wrong_kind" in wrong_kind.reasons


def test_the_closed_enum_and_the_position_range_are_refused_at_the_wire() -> None:
    with pytest.raises(ValidationError):
        relation("x", relation_type="beside", relation_anchor=0)
    with pytest.raises(ValidationError):
        relation("x", relation_type="on", relation_anchor=-1)
    with pytest.raises(ValidationError):
        relation("x", relation_type="on", relation_anchor=True)


@pytest.mark.parametrize(("lang", "prompt", "noun", "text"), ROWS, ids=IDS)
def test_the_ledger_binds_the_relation_and_its_anchor_entity_by_span(
    lang: str, prompt: str, noun: str, text: str
) -> None:
    ledger = make_ledger(
        prompt,
        [("entity", noun), ("relation", text)],
        max_excerpt_units=16,
        relations={1: ("above", 0)},
    )
    assert ledger.language_fields is not None
    # The ledger orders requirements by position, so the relation sentence precedes the entity
    # inside it; the binding is by span, never by reply position.
    by_kind = {item.kind: item.id for item in ledger.requirements}
    readings = ledger_relation_readings(ledger)
    assert set(readings) == {by_kind[RequirementKind.RELATION]}
    reading = readings[by_kind[RequirementKind.RELATION]]
    assert (reading.relation, reading.anchor_id) == ("above", by_kind[RequirementKind.ENTITY])
    # A ledger minted without the record reads nothing: never read from words.
    assert ledger_relation_readings(ledger.model_copy(update={"language_fields": None})) == {}


def test_a_refused_item_stores_no_relation() -> None:
    evaluation = evaluated(
        PROMPT,
        entity("the table"),
        relation(PROMPT, relation_type="on", relation_anchor=1),
    )
    record = ledger_record(evaluation, max_quote_characters=64, segment_starts={0: 0})
    assert all(item.relation is None for item in record.items)
