"""T-LANG-MODEL-FIRST part 5: wire v9 item branches and the one repair of a refused field.

LMF-1 run 1 lost 12 of 80 units because the hosted structured-output projection drops
``minLength``/``minimum``, Haiku filled optional quotes with ``""`` and ``image_index`` with ``0``,
and the payload model refused the whole reply (``RESPONSE_FAILURE``, never repaired). Wire v9 makes
that state unrepresentable (a field exists only in the branch that requires it; the image index is
an integer ``enum``), and a payload refused for one field's presence or bound is repaired once.

The stdlib mini validator below checks the construct subset the projection keeps (``jsonschema`` is
not installed); it is a test oracle, not the provider.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any, ClassVar, get_args

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_schema import project_claude_response_schema
from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.language_fields import evaluate_fields
from image_correction.merged_vlm_contract import (
    MergedVlmLimits,
    build_merged_request,
    project_merged_reply_schema,
)
from image_correction.planner_schema_diagnostics import (
    MAX_REFUSAL_PROBLEMS,
    classify_planner_validation_error,
    planner_field_problems,
    planner_field_problems_of_text,
    planner_refusal_repairable,
)
from image_correction.planner_wire_schema import (
    PLANNER_WIRE_SCHEMA_REVISION_V9,
    QUOTED_POLARITIES,
    RANGE_COUNT_BASIS,
    UNQUOTED_POLARITIES,
    excerpt_character_pattern,
    planner_wire_schema_revision,
    project_requirement_planner_wire_schema,
    requirement_planner_wire_schema_sha256,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    MAX_FIELD_COUNT_VALUE,
    MAX_FIELD_IMAGE_INDEX,
    CountBasisName,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PolarityName,
    RequirementLedger,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import (
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
    RequirementPlannerService,
    _field_refusal_repairable,
    render_requirement_planner_prompt_for_envelopes,
    untyped_planner_segments,
)
from scripts.claude_schema_complexity import DOCUMENTED_OPTIONAL_LIMIT, measure
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload

PROMPT = "Add two red cats and a green hat"
UNITS = 4
PRIVATE = "zzprivatezz"

# ---- a stdlib oracle for the construct subset ---------------------------------------------------

_KNOWN = frozenset(
    {
        "type",
        "enum",
        "const",
        "required",
        "additionalProperties",
        "properties",
        "items",
        "anyOf",
        "minItems",
        "maxItems",
        "minimum",
        "maximum",
        "pattern",
    }
)


def _same(first: object, second: object) -> bool:
    return type(first) is type(second) and first == second


def wire_valid(value: object, schema: Mapping[str, Any]) -> bool:
    """Whether ``value`` satisfies ``schema`` (type-strict: ``True`` is not ``1``)."""

    assert set(schema) <= _KNOWN, set(schema) - _KNOWN
    if "anyOf" in schema:
        return any(wire_valid(value, branch) for branch in schema["anyOf"])
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict):
            return False
        properties = schema.get("properties", {})
        if any(name not in value for name in schema.get("required", ())):
            return False
        if schema.get("additionalProperties") is False and set(value) - set(properties):
            return False
        if any(not wire_valid(item, properties[name]) for name, item in value.items()):
            return False
    elif kind == "array":
        if not isinstance(value, list):
            return False
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", 10**9):
            return False
        if any(not wire_valid(item, schema["items"]) for item in value):
            return False
    elif kind == "string":
        if not isinstance(value, str):
            return False
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            return False
    elif kind == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            return False
        if value < schema.get("minimum", -(10**12)) or value > schema.get("maximum", 10**12):
            return False
    elif kind == "boolean":
        if not isinstance(value, bool):
            return False
    if "enum" in schema and not any(_same(value, item) for item in schema["enum"]):
        return False
    return not ("const" in schema and not _same(value, schema["const"]))


# ---- fixtures -----------------------------------------------------------------------------------


def envelope() -> Any:
    return build_prompt_envelope(
        prompt_id="wire-v9",
        role=PromptRole.ORIGINAL,
        raw_content=PROMPT,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def segments() -> Any:
    return untyped_planner_segments(envelope(), max_atomic_excerpt_units=UNITS)


def segment_texts() -> dict[int, str]:
    return {item.index: item.text for item in segments()}


def raw_schema() -> dict[str, Any]:
    texts = [item.text for item in segments()]
    return project_requirement_planner_wire_schema(
        [item.index for item in segments()], excerpt_character_pattern(texts), language_fields=True
    )


def projected() -> dict[str, Any]:
    """What the hosted provider is shown: pattern, minimum and maximum are dropped."""

    return project_claude_response_schema(raw_schema())


def item_branches(schema: Mapping[str, Any]) -> list[dict[str, Any]]:
    return list(schema["properties"]["requirements"]["items"]["anyOf"])


def base_reply() -> dict[str, Any]:
    return {
        "contract_version": "3",
        "stage": "requirement_planning",
        "requirements": [
            {
                "segment": 0,
                "excerpt": "red cats",
                "kind": "entity",
                "change_kind": "object_add",
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "green hat",
                "kind": "entity",
                "change_kind": "object_add",
                "polarity": "affirmative",
            },
            {
                "segment": 0,
                "excerpt": "green",
                "kind": "attribute",
                "change_kind": "attribute",
                "polarity": "affirmative",
                "requested_edit": False,
                "depends_on": [1],
            },
        ],
        "non_visual": [],
        "language": ["en"],
    }


def with_edits(edits: list[tuple[int, str, object]]) -> dict[str, Any]:
    reply = base_reply()
    for index, name, value in edits:
        reply["requirements"][index][name] = value
    return reply


def local_errors(reply: dict[str, Any]) -> set[tuple[tuple[object, ...], str]]:
    try:
        RequirementPlannerPayload.model_validate(reply)
    except ValidationError as error:
        return {
            (tuple(item["loc"]), item["type"])
            for item in error.errors(include_url=False, include_context=False, include_input=False)
        }
    return set()


# ---- the branch table ---------------------------------------------------------------------------


def test_the_reply_base_is_valid_on_the_wire_and_locally() -> None:
    for schema in (raw_schema(), projected()):
        assert wire_valid(base_reply(), schema)
    assert local_errors(base_reply()) == set()


def test_the_item_has_twenty_four_disjoint_branches() -> None:
    branches = item_branches(raw_schema())
    assert len(branches) == 24
    keys = set()
    for branch in branches:
        properties = branch["properties"]
        assert set(branch["required"]) <= set(properties)
        assert branch["additionalProperties"] is False
        count = (
            "range"
            if "count_value_high" in properties
            else "single"
            if "count_basis" in properties
            else "none"
        )
        image = "reference" if "image_index" in properties else "none"
        keys.add(
            (
                tuple(properties["kind"]["enum"]),
                tuple(properties["polarity"]["enum"]),
                count,
                image,
            )
        )
    assert len(keys) == 24


def test_a_field_exists_only_in_the_branch_that_requires_it() -> None:
    groups = {
        "negation_quote": ["polarity", "negation_quote"],
        "count_value_high": ["count_basis", "count_value", "count_value_high", "count_unit"],
        "count_value": ["count_basis", "count_value", "count_unit", "count_quote"],
        "image_index": ["image_index", "image_index_quote"],
        "image_index_quote": ["image_index", "image_index_quote"],
    }
    for branch in item_branches(raw_schema()):
        properties, required = branch["properties"], set(branch["required"])
        for lead, needed in groups.items():
            if lead in properties:
                assert set(needed) <= required, (lead, sorted(required))
        # An optional field is allowed only where no companion is ever needed, and the provider
        # counts every one of them per branch (limit 24; part 5c).
        optional = set(properties) - required
        assert optional <= {"plain_noun_phrase", "depends_on"}, optional
        dependent = "depends_on" in properties
        assert ("requested_edit" in required) == dependent
        assert ("plain_noun_phrase" in properties) == (
            not dependent and "image_index" not in properties
        )


def test_the_polarity_split_covers_the_vocabulary_exactly() -> None:
    vocabulary = set(get_args(PolarityName))
    assert set(UNQUOTED_POLARITIES) | set(QUOTED_POLARITIES) == vocabulary
    assert not set(UNQUOTED_POLARITIES) & set(QUOTED_POLARITIES)
    for branch in item_branches(raw_schema()):
        values = set(branch["properties"]["polarity"]["enum"])
        assert values in (set(UNQUOTED_POLARITIES), set(QUOTED_POLARITIES))
        assert ("negation_quote" in branch["properties"]) == (values == set(QUOTED_POLARITIES))


def test_the_count_split_keeps_range_alone_with_its_upper_bound() -> None:
    bases = set(get_args(CountBasisName))
    for branch in item_branches(raw_schema()):
        properties = branch["properties"]
        if "count_basis" not in properties:
            assert not {"count_value", "count_unit", "count_quote"} & set(properties)
        elif "count_value_high" in properties:
            assert properties["count_basis"] == {"type": "string", "const": RANGE_COUNT_BASIS}
        else:
            assert set(properties["count_basis"]["enum"]) == bases - {RANGE_COUNT_BASIS}


def test_the_image_index_is_an_enum_that_survives_the_projection() -> None:
    expected = list(range(1, MAX_FIELD_IMAGE_INDEX + 1))
    for schema in (raw_schema(), projected()):
        references = [b for b in item_branches(schema) if "image_index" in b["properties"]]
        assert len(references) == 12
        for branch in references:
            assert branch["properties"]["image_index"]["enum"] == expected
            # A reference never sits beside ``plain_noun_phrase``: the property is not there.
            assert "plain_noun_phrase" not in branch["properties"]


def test_the_projection_keeps_the_discriminants_and_drops_only_bounds() -> None:
    schema = projected()
    text = json.dumps(schema)
    assert '"pattern"' not in text and '"minimum"' not in text and '"maximum"' not in text
    assert len(item_branches(schema)) == 24
    assert schema["properties"]["language"]["minItems"] == 1
    assert schema["properties"]["requirements"]["minItems"] == 1
    for branch in item_branches(schema):
        assert branch["required"][:4] == ["segment", "excerpt", "kind", "change_kind"]
        assert "polarity" in branch["required"]


def test_the_projected_wire_stays_within_the_providers_optional_parameter_limit() -> None:
    """Part 5c: the hosted compiler refused wire v9 with 50 optional parameters (limit 24).

    The count is per place (every ``anyOf`` branch copy counts). 20 is 12 ``depends_on`` (the
    dependent branches), 6 ``plain_noun_phrase`` (the independent branches without a reference),
    the root ``clarification`` and the root ``language``. ``requested_edit`` is required; a new
    optional property must fit under the limit or be argued against it here.
    """

    complexity = measure(projected())
    assert complexity.optional_per_occurrence == 20
    assert complexity.optional_per_occurrence <= DOCUMENTED_OPTIONAL_LIMIT
    assert complexity.any_of_branches == 24


def test_mode_off_is_the_v7_schema_byte_for_byte() -> None:
    # Digests computed from the parent revision (ca236d31) before the v9 generator existed.
    golden = {
        (0,): "0d036ae3a7a41e20f2aee81b1af81aa30ca18cdc66375eb121f1ded3ec462d67",
        (0, 2, 5): "1d940617a1b6017caf2bbfa94414d459704c4b798f80d932cc6d734546989235",
    }
    for indices, digest in golden.items():
        schema = project_requirement_planner_wire_schema(list(indices), "^[ a-z]+$")
        assert requirement_planner_wire_schema_sha256(schema) == digest
        assert len(item_branches(schema)) == 2
        assert "language" not in schema["properties"]
    assert planner_wire_schema_revision(True) == PLANNER_WIRE_SCHEMA_REVISION_V9
    assert planner_wire_schema_revision(False) != PLANNER_WIRE_SCHEMA_REVISION_V9


def test_the_merged_plan_carries_the_same_branches() -> None:
    limits = MergedVlmLimits(
        max_concepts_per_call=4, description_max_characters=200, max_reason_characters=200
    )
    request = build_merged_request(
        envelope(),
        (),
        mode="edit",
        target_family="flux2",
        max_prompt_tokens=512,
        plan_required=True,
        limits=limits,
        max_atomic_excerpt_units=UNITS,
        language_fields=True,
    )
    plan = project_merged_reply_schema(request)["properties"]["plan"]
    assert (
        plan["properties"]["requirements"]["items"]
        == raw_schema()["properties"]["requirements"]["items"]
    )
    assert plan["properties"]["language"] == raw_schema()["properties"]["language"]


# ---- the ten captured failure signatures (synthetic text; no held-out row) -----------------------

# (item index, field, value) placeholders per capture of runs/lmf1/schema-failures, with the
# (location, pydantic type) set the payload model reported for it.
_TOO_SHORT = "string_too_short"
_BELOW = "greater_than_equal"
SIGNATURES: dict[str, tuple[list[tuple[int, str, object]], set[tuple[int, str, str]]]] = {
    "bc340": (
        [(0, "image_index", 0), (0, "image_index_quote", "")],
        {(0, "image_index", _BELOW), (0, "image_index_quote", _TOO_SHORT)},
    ),
    "22cde": ([(1, "image_index", 0)], {(1, "image_index", _BELOW)}),
    "002f4": ([(1, "negation_quote", "")], {(1, "negation_quote", _TOO_SHORT)}),
    "df7ff": (
        [(1, "count_quote", ""), (1, "image_index_quote", "")],
        {(1, "count_quote", _TOO_SHORT), (1, "image_index_quote", _TOO_SHORT)},
    ),
    "0838e": (
        [(1, "negation_quote", ""), (1, "count_quote", ""), (1, "image_index_quote", "")],
        {
            (1, "negation_quote", _TOO_SHORT),
            (1, "count_quote", _TOO_SHORT),
            (1, "image_index_quote", _TOO_SHORT),
        },
    ),
    "5a89d": (
        [(1, "negation_quote", ""), (2, "negation_quote", "")],
        {(1, "negation_quote", _TOO_SHORT), (2, "negation_quote", _TOO_SHORT)},
    ),
    "c2e3d": (
        [(1, "image_index", 0), (1, "image_index_quote", "")],
        {(1, "image_index", _BELOW), (1, "image_index_quote", _TOO_SHORT)},
    ),
    "e1be5": (
        [(1, "image_index", 0), (1, "image_index_quote", "")],
        {(1, "image_index", _BELOW), (1, "image_index_quote", _TOO_SHORT)},
    ),
    "9e8a3": (
        [(1, "image_index_quote", ""), (2, "count_quote", ""), (2, "image_index_quote", "")],
        {
            (1, "image_index_quote", _TOO_SHORT),
            (2, "count_quote", _TOO_SHORT),
            (2, "image_index_quote", _TOO_SHORT),
        },
    ),
    "a665d": ([(1, "image_index_quote", "")], {(1, "image_index_quote", _TOO_SHORT)}),
}


@pytest.mark.parametrize("name", sorted(SIGNATURES))
def test_a_captured_placeholder_reply_is_impossible_on_the_wire(name: str) -> None:
    edits, expected = SIGNATURES[name]
    reply = with_edits(edits)
    # The synthetic reply reproduces the captured local refusal exactly ...
    assert {(loc[1], loc[2], kind) for loc, kind in local_errors(reply)} == expected
    # ... and neither the grammar nor the hosted projection can produce it.
    assert not wire_valid(reply, raw_schema())
    assert not wire_valid(reply, projected())


@pytest.mark.parametrize(
    ("group", "edits", "field"),
    [
        (
            "negation",
            [(1, "polarity", "negative"), (1, "negation_quote", "")],
            "negation_quote",
        ),
        (
            "count",
            [
                (0, "count_basis", "total"),
                (0, "count_value", 2),
                (0, "count_unit", "single"),
                (0, "count_quote", ""),
            ],
            "count_quote",
        ),
        (
            "image",
            [
                (1, "image_index", 2),
                (1, "image_index_quote", ""),
            ],
            "image_index_quote",
        ),
    ],
)
def test_an_empty_quote_inside_the_branch_that_requires_it_is_refused_precisely(
    group: str, edits: list[tuple[int, str, object]], field: str
) -> None:
    reply = with_edits(edits)
    index = edits[0][0]
    # The one bound the hosted projection cannot carry: the grammar rejects "", the provider cannot.
    assert not wire_valid(reply, raw_schema())
    assert wire_valid(reply, projected()), group
    errors = local_errors(reply)
    assert errors == {(("requirements", index, field), _TOO_SHORT)}
    try:
        RequirementPlannerPayload.model_validate(reply)
    except ValidationError as invalid:
        classified = classify_planner_validation_error(invalid)
        assert classified.codes == ("field_invalid",)
        assert classified.locations == (f"requirements.item.{field}",)
        assert planner_field_problems(invalid) == (
            f"requirements[{index}].{field}: is shorter than the minimum length",
        )


def test_zero_and_an_empty_language_list_are_impossible_on_the_wire() -> None:
    for schema in (raw_schema(), projected()):
        for edits in (
            [(1, "image_index", 0), (1, "image_index_quote", "x")],
            [(1, "image_index", MAX_FIELD_IMAGE_INDEX + 1), (1, "image_index_quote", "x")],
        ):
            assert not wire_valid(with_edits(edits), schema)
        empty = base_reply()
        empty["language"] = []
        assert not wire_valid(empty, schema)
        absent = base_reply()
        del absent["language"]
        assert wire_valid(absent, schema)


# ---- properties ---------------------------------------------------------------------------------

WORDS = ["red", "cats", "green", "hat", "Add", "two"]
TAGS = ["en", "und", "tr", "zh-Hans", "pt-BR", "ja"]
FIELD_PRESENCE_REASONS = frozenset(
    {
        "polarity_missing",
        "negation_quote_missing",
        "quote_beside_affirmative",
        "count_incomplete",
        "count_range_shape",
        "image_incomplete",
        "image_index_beside_plain_noun_phrase",
    }
)
_RAW_BRANCHES = item_branches(raw_schema())


def _value(schema: Mapping[str, Any]) -> st.SearchStrategy[Any]:
    if "const" in schema:
        return st.just(schema["const"])
    if "enum" in schema:
        return st.sampled_from(schema["enum"])
    kind = schema["type"]
    if kind == "string":
        return st.sampled_from(WORDS)
    if kind == "integer":
        return st.integers(schema.get("minimum", 0), schema["maximum"])
    assert kind == "boolean", schema
    return st.booleans()


@st.composite
def wire_items(draw: st.DrawFn) -> dict[str, Any]:
    branch = draw(st.sampled_from(_RAW_BRANCHES))
    item: dict[str, Any] = {}
    for name, schema in branch["properties"].items():
        if name == "depends_on":
            continue
        if name == "requested_edit":
            # Required on every dependent branch; false is what an omitted flag meant.
            item[name] = False
            continue
        if name in branch["required"] or draw(st.booleans()):
            item[name] = draw(_value(schema))
    return item


@st.composite
def wire_replies(draw: st.DrawFn) -> dict[str, Any]:
    reply: dict[str, Any] = {
        "contract_version": "3",
        "stage": "requirement_planning",
        "requirements": draw(st.lists(wire_items(), min_size=1, max_size=4)),
        "non_visual": [],
    }
    if draw(st.booleans()):
        reply["language"] = draw(st.lists(st.sampled_from(TAGS), min_size=1, max_size=8))
    return reply


@settings(max_examples=150, deadline=None)
@given(reply=wire_replies())
def test_no_wire_valid_reply_is_refused_for_a_field_presence_reason(reply: dict[str, Any]) -> None:
    assert wire_valid(reply, raw_schema()) and wire_valid(reply, projected())
    payload = RequirementPlannerPayload.model_validate(reply)
    evaluation = evaluate_fields(payload, segment_texts(), max_quote_characters=64)
    for verdict in evaluation.items:
        assert not FIELD_PRESENCE_REASONS & set(verdict.reasons), verdict


@settings(max_examples=150, deadline=None)
@given(reply=wire_replies(), data=st.data())
def test_dropping_one_required_field_or_flipping_a_discriminant_leaves_the_wire(
    reply: dict[str, Any], data: st.DataObject
) -> None:
    schema = projected()
    index = data.draw(st.integers(0, len(reply["requirements"]) - 1))
    item = reply["requirements"][index]
    name = data.draw(st.sampled_from(sorted(item)))
    branch_required = {
        "segment",
        "excerpt",
        "kind",
        "change_kind",
        "requested_edit",
        "polarity",
        "negation_quote",
        "count_basis",
        "count_value",
        "count_value_high",
        "count_unit",
        "count_quote",
        "image_index",
        "image_index_quote",
    }
    if name in branch_required:
        mutated = copy.deepcopy(reply)
        del mutated["requirements"][index][name]
        assert not wire_valid(mutated, schema), name
    flipped = copy.deepcopy(reply)
    polarity = flipped["requirements"][index]["polarity"]
    flipped["requirements"][index]["polarity"] = (
        "negative" if polarity in UNQUOTED_POLARITIES else "affirmative"
    )
    assert not wire_valid(flipped, schema)


@settings(max_examples=100, deadline=None)
@given(reply=wire_replies())
def test_a_single_basis_cannot_carry_a_range_and_a_range_needs_its_upper_end(
    reply: dict[str, Any],
) -> None:
    for position, item in enumerate(reply["requirements"]):
        if "count_basis" not in item:
            continue
        probe = copy.deepcopy(reply)
        target = probe["requirements"][position]
        if item["count_basis"] == RANGE_COUNT_BASIS:
            del target["count_value_high"]
        elif "count_value_high" not in item:
            target["count_value_high"] = 3
        else:  # pragma: no cover - a single basis never carries the upper end
            raise AssertionError(item)
        assert not wire_valid(probe, projected())


# ---- the refusal message ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("edits", "expected"),
    [
        ([(0, "count_value", 10**7)], "requirements[0].count_value: is above the maximum value"),
        ([(1, "image_index", 0)], "requirements[1].image_index: is below the minimum value"),
        ([(2, "excerpt", "")], "requirements[2].excerpt: is shorter than the minimum length"),
        ([(1, "polarity", "maybe")], "requirements[1].polarity: is not an allowed value"),
        ([(1, "negation_quote", 3)], "requirements[1].negation_quote: has the wrong type"),
    ],
)
def test_the_problem_names_the_path_and_the_bound_never_the_value(
    edits: list[tuple[int, str, object]], expected: str
) -> None:
    reply = with_edits(edits)
    with pytest.raises(ValidationError) as raised:
        RequirementPlannerPayload.model_validate(reply)
    problems = planner_field_problems(raised.value)
    assert expected in problems
    assert planner_refusal_repairable("payload_validation", ("field_invalid",))
    for text in problems:
        assert PRIVATE not in text and not re.search(r"\d", text.split(":", 1)[1]), text


def test_missing_and_short_lists_and_unknown_names_are_masked_or_named() -> None:
    reply = base_reply()
    del reply["requirements"][0]["kind"]
    reply["language"] = []
    reply["requirements"][1][PRIVATE] = PRIVATE
    with pytest.raises(ValidationError) as raised:
        RequirementPlannerPayload.model_validate(reply)
    classified = classify_planner_validation_error(raised.value)
    # An extra key is not a presence or bound refusal: the whole refusal stays non-repairable.
    assert "field_extra" in classified.codes
    assert not planner_refusal_repairable(classified.category, classified.codes)
    problems = planner_field_problems(raised.value)
    assert "requirements[0].kind: required field is absent" in problems
    assert "language: has fewer entries than the minimum" in problems
    assert all(PRIVATE not in text for text in problems)
    assert len(planner_field_problems(raised.value, limit=1)) == 1
    assert MAX_REFUSAL_PROBLEMS == 8


def test_repairable_means_every_label_is_a_field_presence_or_bound() -> None:
    assert planner_refusal_repairable("payload_validation", ("field_missing", "field_invalid"))
    assert not planner_refusal_repairable("payload_validation", ())
    assert not planner_refusal_repairable("payload_validation", ("field_invalid", "binding_cycle"))
    assert not planner_refusal_repairable("json_structure", ("field_invalid",))
    assert not planner_refusal_repairable(None, ("field_invalid",))
    assert not planner_refusal_repairable("payload_validation", ("other_validation",))


def test_an_over_range_count_and_an_empty_language_list_are_repairable_bounds() -> None:
    """The projection drops ``maximum`` the way it drops ``minLength``; both stay repairable."""

    over = with_edits(
        [
            (0, "count_basis", "total"),
            (0, "count_value", MAX_FIELD_COUNT_VALUE + 1),
            (0, "count_unit", "single"),
            (0, "count_quote", "two"),
        ]
    )
    assert wire_valid(over, projected()) and not wire_valid(over, raw_schema())
    empty = base_reply()
    empty["language"] = []
    for reply, location, label in (
        (over, "requirements.item.count_value", "is above the maximum value"),
        (empty, "language", "has fewer entries than the minimum"),
    ):
        with pytest.raises(ValidationError) as raised:
            RequirementPlannerPayload.model_validate(reply)
        classified = classify_planner_validation_error(raised.value)
        assert classified.codes == ("field_invalid",)
        assert classified.locations == (location,)
        assert planner_refusal_repairable(classified.category, classified.codes)
        assert [text.split(": ", 1)[1] for text in planner_field_problems(raised.value)] == [label]


def _standing(
    attempt: PlannerAttemptKind,
    outcome: PlannerAttemptOutcome,
    *,
    category: str | None = "payload_validation",
    codes: tuple[str, ...] = ("field_invalid",),
) -> PlannerAttemptEvidence:
    return PlannerAttemptEvidence(
        provider_id="claude",
        model_id="claude-haiku-5-5",
        attempt=attempt,
        outcome=outcome,
        response_sha256="a" * 64,
        schema_error_category=category,  # type: ignore[arg-type]
        schema_error_locations=("requirements.item.kind",) * len(codes),
        schema_error_codes=codes,  # type: ignore[arg-type]
    )


def test_only_a_first_refused_field_reply_with_no_ledger_is_repairable() -> None:
    refused = PlannerAttemptOutcome.RESPONSE_FAILURE
    first = PlannerAttemptKind.NORMAL
    ok = [_standing(first, refused)]
    assert _field_refusal_repairable(refused, None, ok)
    # A refused repair is final.
    assert not _field_refusal_repairable(
        refused, None, [*ok, _standing(PlannerAttemptKind.REPAIR, refused)]
    )
    # A first reply refused for another reason (binding, extra key, no classification) is not.
    for other in (
        _standing(first, refused, codes=("self_dependency",)),
        _standing(first, refused, codes=("field_invalid", "field_extra")),
        _standing(first, refused, category="json_structure", codes=()),
        _standing(first, refused, category=None, codes=()),
    ):
        assert not _field_refusal_repairable(refused, None, [other])
    assert not _field_refusal_repairable(refused, None, [])
    # Any other outcome, or a ledger already standing, is not a refused-field first reply.
    assert not _field_refusal_repairable(PlannerAttemptOutcome.SCHEMA_FAILURE, None, ok)
    ledger = RequirementLedger.model_construct()
    assert not _field_refusal_repairable(refused, ledger, ok)


def test_the_problems_of_a_stored_reply_are_empty_unless_it_is_a_refused_payload() -> None:
    refused = json.dumps(with_edits([(1, "negation_quote", "")]))
    assert planner_field_problems_of_text(refused, 1_000_000) == (
        "requirements[1].negation_quote: is shorter than the minimum length",
    )
    assert planner_field_problems_of_text(json.dumps(base_reply()), 1_000_000) == ()
    assert planner_field_problems_of_text("not json", 1_000_000) == ()
    assert planner_field_problems_of_text(refused, 8) == ()


def test_a_refused_reply_needs_its_classification() -> None:
    with pytest.raises(ValueError, match="needs its schema classification"):
        PlannerProviderError(
            PlannerAttemptOutcome.RESPONSE_FAILURE,
            response_sha256="a" * 64,
            refused_content="{}",
        )


# ---- the repair path ----------------------------------------------------------------------------


class RecordingProvider(ScriptedProvider):
    """The scripted provider that also keeps every rendered prompt (a labelled double)."""

    def __init__(self, outputs: list[Any]) -> None:
        super().__init__(PlannerProviderKind.CLAUDE, outputs)
        self.prompts: list[Any] = []

    async def complete(self, **kwargs: Any) -> Any:
        self.prompts.append(kwargs["prompt"])
        return await super().complete(**kwargs)


def refused_error(text: str, *, keep: bool = True) -> PlannerProviderError:
    """What ``claude_client`` raises for a payload the model refused (same two helpers)."""

    with pytest.raises(ValidationError) as raised:
        RequirementPlannerPayload.model_validate(json.loads(text))
    classified = classify_planner_validation_error(raised.value)
    repairable = planner_refusal_repairable(classified.category, classified.codes)
    return PlannerProviderError(
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        response_sha256=hashlib.sha256(text.encode()).hexdigest(),
        schema_classification=classified,
        refused_content=text if keep and repairable else None,
    )


def planner_reply(*, placeholder: str | None = None, **item_fields: Any) -> str:
    """The default fixture reply (v7 shape) with optional fields on its second item."""

    payload = json.loads(valid_payload())
    payload["requirements"][1].update(item_fields)
    if placeholder is not None:
        payload["requirements"][1][placeholder] = ""
    return json.dumps(payload)


def refused_text() -> str:
    return planner_reply(polarity="affirmative", placeholder="image_index_quote")


def service(
    provider: RecordingProvider, *, repairs: int = 1, max_attempts: int = 3
) -> RequirementPlannerService:
    return make_requirement_planner_service(
        qwen=provider,
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        max_atomic_excerpt_units=4,
        min_blocking_uncovered_run_units=2,
        max_uncovered_unit_fraction=0.34,
        primary_repair_attempts=repairs,
        max_attempts=max_attempts,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )


@pytest.mark.asyncio
async def test_a_refused_field_is_repaired_once_with_its_path_and_bound() -> None:
    text = refused_text()
    provider = RecordingProvider([refused_error(text), valid_payload()])
    result = await service(provider).plan(invocation(allow_cloud=True))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert is_trusted_generation_ledger(result.ledger)
    assert result.decision is PlannerServiceDecision.COMPLETE
    first, repair = result.ledger.planner_attempts
    assert first.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert first.schema_error_codes == ("field_invalid",)
    assert first.schema_error_locations == ("requirements.item.image_index_quote",)
    assert repair.outcome is PlannerAttemptOutcome.SUCCEEDED
    shown = json.loads(provider.prompts[1].user_text)
    assert shown["schema_validation_problems"] == [
        "requirements[1].image_index_quote: is shorter than the minimum length"
    ]
    assert shown["previous_output_as_untrusted_json_string"] == text
    assert shown["schema_validation_codes"] == ["field_invalid"]
    assert "schema_validation_problems name each field" in provider.prompts[1].system_text
    # The first call is the ordinary prompt: no repair field, no repair sentence.
    assert "schema_validation_problems" not in provider.prompts[0].user_text
    assert "schema_validation_problems" not in provider.prompts[0].system_text


@pytest.mark.asyncio
async def test_a_second_refusal_ends_the_unit_with_no_third_call() -> None:
    provider = RecordingProvider([refused_error(refused_text()), refused_error(refused_text())])
    result = await service(provider).plan(invocation(allow_cloud=True))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert not provider.outputs
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not is_trusted_generation_ledger(result.ledger)
    outcomes = [item.outcome for item in result.ledger.planner_attempts]
    assert outcomes == [PlannerAttemptOutcome.RESPONSE_FAILURE] * 2


@pytest.mark.asyncio
async def test_the_repaired_reply_is_validated_in_full() -> None:
    # A repair that still carries an empty quote is a schema failure of the repair, not trusted.
    provider = RecordingProvider([refused_error(refused_text()), refused_text()])
    result = await service(provider).plan(invocation(allow_cloud=True))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert not is_trusted_generation_ledger(result.ledger)
    assert result.ledger.planner_attempts[-1].outcome is PlannerAttemptOutcome.SCHEMA_FAILURE


@pytest.mark.asyncio
@pytest.mark.parametrize(("repairs", "cap"), [(0, 3), (1, 1)])
async def test_the_existing_repair_cap_and_attempt_cap_still_gate_it(
    repairs: int, cap: int
) -> None:
    provider = RecordingProvider([refused_error(refused_text()), valid_payload()])
    result = await service(provider, repairs=repairs, max_attempts=cap).plan(
        invocation(allow_cloud=True)
    )
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    assert len(result.ledger.planner_attempts) == 1
    assert not is_trusted_generation_ledger(result.ledger)


@pytest.mark.asyncio
async def test_other_response_failures_are_not_repaired() -> None:
    bad_binding = json.dumps(
        {
            "contract_version": "3",
            "requirements": [
                {"segment": 0, "kind": "entity", "excerpt": "fox"},
                {
                    "segment": 0,
                    "kind": "count",
                    "excerpt": "exactly two tails",
                    "depends_on": [0, 0],
                },
            ],
        }
    )
    cases = [
        refused_error(bad_binding),
        refused_error(refused_text(), keep=False),
        PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE, response_sha256="a" * 64),
        PlannerProviderError(PlannerAttemptOutcome.RESPONSE_FAILURE),
    ]
    for error in cases:
        provider = RecordingProvider([error, valid_payload()])
        result = await service(provider).plan(invocation(allow_cloud=True))
        assert provider.calls == [PlannerAttemptKind.NORMAL]
        assert not is_trusted_generation_ledger(result.ledger)
    assert refused_error(bad_binding).refused_content is None


@pytest.mark.asyncio
async def test_a_readable_but_invalid_first_reply_keeps_its_repair_prompt_unchanged() -> None:
    provider = RecordingProvider(["{", valid_payload()])
    await service(provider).plan(invocation(allow_cloud=True))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert "schema_validation_problems" not in provider.prompts[1].user_text
    assert "schema_validation_problems" not in provider.prompts[1].system_text


def test_problems_are_only_valid_on_a_repair_and_the_default_changes_nothing() -> None:
    def render(attempt: PlannerAttemptKind, **kwargs: Any) -> Any:
        return render_requirement_planner_prompt_for_envelopes(
            envelope(),
            None,
            source_image=None,
            attempt=attempt,
            previous_content="{}" if attempt is PlannerAttemptKind.REPAIR else None,
            max_atomic_excerpt_units=UNITS,
            language_fields=True,
            **kwargs,
        )

    assert render(PlannerAttemptKind.REPAIR) == render(
        PlannerAttemptKind.REPAIR, schema_field_problems=()
    )
    with pytest.raises(ValueError, match="only valid for a repair"):
        render(PlannerAttemptKind.NORMAL, schema_field_problems=("x: y",))
    with pytest.raises(ValueError, match="bounded"):
        render(PlannerAttemptKind.REPAIR, schema_field_problems=("x: y",) * 9)


# ---- the enhancer rewrite (class-sweep row 13) ----


def test_an_empty_enhancer_prompt_parses_but_never_becomes_a_candidate() -> None:
    from image_correction.json_depth import validate_json_bounded
    from image_correction.prompt_enhancement import (
        EnhancementOutput,
        prompt_budget_refusal,
    )

    output = validate_json_bounded(EnhancementOutput, '{"prompt": ""}', max_depth=8)
    assert output.prompt == ""
    # Refusal 1: the generator's own budget reads zero tokens as an unmeasurable prompt.

    class ZeroBudget:
        identity: ClassVar[dict[str, str]] = {"family": "double"}
        limit = 100

        def count(self, prompt: str) -> int:
            return len(prompt.split())

    refusal = prompt_budget_refusal(ZeroBudget(), "", {"family": "double"}, 100)
    assert refusal == "generator_token_budget_invalid"
    # Refusal 2: the candidate envelope itself refuses a prompt with no non-blank character.
    with pytest.raises(ValueError, match="non-whitespace"):
        build_prompt_envelope(
            prompt_id="enhancement-candidate",
            role=PromptRole.ORIGINAL,
            raw_content="",
            declared_format=PromptFormat.NATURAL_LANGUAGE,
        )


@pytest.mark.asyncio
async def test_the_candidate_ledger_step_reports_an_empty_candidate_as_invalid() -> None:
    from types import SimpleNamespace

    from image_correction.prompt_enhancement import PromptEnhancer

    enhancer = object.__new__(PromptEnhancer)
    enhancer._limits = SimpleNamespace(max_atomic_excerpt_units=UNITS)  # type: ignore[assignment]
    ledger, reason = await PromptEnhancer._candidate_ledger(
        enhancer,
        None,
        candidate="",
        original_format=PromptFormat.NATURAL_LANGUAGE,
        request_id="r",
        work_deadline=0.0,
        lineage={},
    )
    assert ledger is None and reason == "candidate_prompt_invalid"
