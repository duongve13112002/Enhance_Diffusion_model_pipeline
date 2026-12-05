"""Offline binding sibling table, schema properties and bounded repair regressions."""

from __future__ import annotations

import copy
import json
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.gemini_flash_lite_planner import _provider_response_json_schema
from image_correction.planner_wire_schema import (
    excerpt_character_pattern,
    project_requirement_planner_wire_schema,
)
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerSchemaCode,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import (
    PlannerProviderCompletion,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
    RenderedPlannerPrompt,
    render_requirement_planner_prompt,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload

# Each row is a validator class, whether schema shape prevents it, and its exact
# application-owned repair label. Cross-item constraints remain local authority.
BINDING_SIBLINGS = (
    ("version", True),
    ("duplicate", False),
    ("self", False),
    ("range", False),
    ("cycle", False),
    ("kind", True),
    ("target_kind", False),
)


def _reply(failure: str) -> dict[str, Any]:
    reply: dict[str, Any] = {
        "contract_version": "5",
        "source_selectors": [],
        "stage": "requirement_planning",
        "requirements": [
            {"segment": 0, "excerpt": "cup", "kind": "entity", "change_kind": "object_add"},
            {
                "segment": 0,
                "excerpt": "red",
                "kind": "attribute",
                "change_kind": "attribute",
                "depends_on": [0],
            },
            {"segment": 0, "excerpt": "table", "kind": "entity", "change_kind": "object_add"},
        ],
        "non_visual": [],
    }
    entity, dependent, _ = reply["requirements"]
    if failure == "version":
        reply["contract_version"] = "2"
    elif failure == "duplicate":
        dependent["depends_on"] = [0, 0]
    elif failure == "self":
        dependent["depends_on"] = [1]
    elif failure == "range":
        dependent["depends_on"] = [3]
    elif failure == "cycle":
        entity.update(kind="attribute", depends_on=[1])
    elif failure == "kind":
        entity["depends_on"] = [2]
    elif failure == "target_kind":
        entity["kind"] = "global"
    elif failure == "segment":
        entity["segment"] = 1
    else:
        raise AssertionError(f"unknown test failure {failure}")
    reply["coverage_complete"] = True
    for item in reply["requirements"]:
        item.update(atomic=True)
        if item["kind"] not in {"entity", "global"}:
            item["requested_edit"] = False
            item.setdefault("depends_on", [])
            item["negative_target"] = "none"
    return reply


def _accepts(schema: dict[str, Any], value: Any, definitions: dict[str, Any]) -> bool:
    """Independent test-only evaluator for this generated JSON Schema subset.

    jsonschema is not a project dependency; no install is required. Unknown
    keywords fail the test so this oracle cannot silently ignore a new constraint.
    """

    assert set(schema) <= {
        "$defs",
        "$ref",
        "type",
        "title",
        "description",
        "const",
        "enum",
        "anyOf",
        "properties",
        "additionalProperties",
        "required",
        "items",
        "minItems",
        "maxItems",
        "minimum",
        "maximum",
        "pattern",
        "minLength",
        "maxLength",
    }
    if "$ref" in schema:
        return _accepts(definitions[schema["$ref"].removeprefix("#/$defs/")], value, definitions)
    if "anyOf" in schema:
        return any(_accepts(branch, value, definitions) for branch in schema["anyOf"])
    if "const" in schema and value != schema["const"]:
        return False
    if "enum" in schema and value not in schema["enum"]:
        return False
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict) or not set(schema.get("required", ())) <= set(value):
            return False
        properties = schema["properties"]
        if schema.get("additionalProperties") is False and not set(value) <= set(properties):
            return False
        return all(_accepts(properties[key], item, definitions) for key, item in value.items())
    if kind == "array":
        return (
            isinstance(value, list)
            and schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", float("inf"))
            and all(_accepts(schema["items"], item, definitions) for item in value)
        )
    if kind == "integer":
        return type(value) is int and schema.get("minimum", float("-inf")) <= value <= schema.get(
            "maximum", float("inf")
        )
    if kind == "boolean":
        return type(value) is bool
    if kind == "string":
        import re

        return (
            isinstance(value, str)
            and schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", float("inf"))
            and ("pattern" not in schema or re.fullmatch(schema["pattern"], value) is not None)
        )
    raise AssertionError(f"unsupported schema type {kind}")


def _schema(provider: str) -> dict[str, Any]:
    if provider == "gemini":
        return _provider_response_json_schema()
    return project_requirement_planner_wire_schema(
        [0, 1], excerpt_character_pattern(["red cup table"])
    )


@pytest.mark.parametrize("provider", ["qwen", "gemini"])
@pytest.mark.parametrize(("failure", "prevented"), BINDING_SIBLINGS)
def test_binding_sibling_schema_and_validator_table(
    provider: str, failure: str, prevented: bool
) -> None:
    reply = _reply(failure)
    schema = _schema(provider)
    assert _accepts(schema, reply, schema.get("$defs", {})) is not prevented
    with pytest.raises(ValidationError) as caught:
        RequirementPlannerPayload.model_validate(reply)
    assert caught.value.errors(include_input=False)[0]["type"] == f"planner_binding_{failure}"


@pytest.mark.parametrize("provider", ["qwen", "gemini"])
def test_explicit_model_participants_may_cross_source_segments(provider: str) -> None:
    reply = _reply("segment")
    schema = _schema(provider)
    assert _accepts(schema, reply, schema.get("$defs", {}))
    validated = RequirementPlannerPayload.model_validate(reply)
    assert validated.requirements[1].depends_on == (0,)
    assert validated.requirements[0].segment == 1


@pytest.mark.parametrize("provider", ["qwen", "gemini"])
def test_current_provider_schema_requires_model_coverage_declaration(provider: str) -> None:
    reply = _reply("segment")
    reply.pop("coverage_complete")
    schema = _schema(provider)
    assert not _accepts(schema, reply, schema.get("$defs", {}))


@pytest.mark.parametrize("provider", ["qwen", "gemini"])
@pytest.mark.parametrize("kind", ["entity", "global"])
@pytest.mark.parametrize("binding", [[], None, [2]])
def test_new_schema_requires_non_dependent_field_omission_but_keeps_legacy_parsing(
    provider: str, kind: str, binding: list[int] | None
) -> None:
    reply = _reply("kind")
    reply["requirements"][0].update(kind=kind, depends_on=binding)
    reply["requirements"][1]["depends_on"] = [2]
    schema = _schema(provider)
    assert not _accepts(schema, reply, schema.get("$defs", {}))
    reply["contract_version"] = "3"
    reply.pop("source_selectors")
    reply["requirements"][1].pop("negative_target")
    if not binding:
        # Existing v3 empty/null replies remain backward-compatible locally.
        RequirementPlannerPayload.model_validate(reply)
    else:
        with pytest.raises(ValidationError):
            RequirementPlannerPayload.model_validate(reply)


@pytest.mark.parametrize("provider", ["qwen", "gemini"])
@pytest.mark.parametrize("binding", [[-1], [512], [True], [0] * 513])
def test_binding_index_schema_bounds_remain_strict(provider: str, binding: list[Any]) -> None:
    reply = _reply("duplicate")
    reply["requirements"][1]["depends_on"] = binding
    schema = _schema(provider)
    assert not _accepts(schema, reply, schema.get("$defs", {}))


@pytest.mark.parametrize("provider", ["qwen", "gemini"])
@given(data=st.data())
def test_every_generated_schema_shaped_payload_excludes_kind_and_version_failures(
    provider: str, data: st.DataObject
) -> None:
    schema = _schema(provider)
    definitions = schema.get("$defs", {})
    item_schema = schema["properties"]["requirements"]["items"]
    if "$ref" in item_schema:
        item_schema = definitions[item_schema["$ref"].removeprefix("#/$defs/")]
    requirements = []
    for _ in range(data.draw(st.integers(min_value=1, max_value=12))):
        branch = data.draw(st.sampled_from(item_schema["anyOf"]))
        properties = branch["properties"]
        item: dict[str, Any] = {
            "segment": data.draw(st.sampled_from([0, 1])),
            "excerpt": data.draw(st.sampled_from(["cup", "red", "table"])),
            "kind": data.draw(st.sampled_from(properties["kind"]["enum"])),
            "change_kind": data.draw(st.sampled_from(properties["change_kind"]["enum"])),
            "atomic": True,
        }
        if "depends_on" in properties:
            item["requested_edit"] = False
            item["depends_on"] = data.draw(
                st.lists(st.integers(min_value=0, max_value=511), max_size=12)
            )
            item["negative_target"] = data.draw(
                st.one_of(
                    st.integers(min_value=0, max_value=511),
                    st.sampled_from(["none", "predicate", "text"]),
                )
            )
        requirements.append(item)
    reply = {
        "contract_version": "5",
        "source_selectors": [],
        "coverage_complete": True,
        "stage": "requirement_planning",
        "requirements": requirements,
        "non_visual": [],
    }
    assert _accepts(schema, reply, definitions)
    try:
        RequirementPlannerPayload.model_validate(reply)
    except ValidationError as error:
        assert {item["type"] for item in error.errors(include_input=False)}.isdisjoint(
            {"planner_binding_kind", "planner_binding_version"}
        )


class CapturingProvider(ScriptedProvider):
    def __init__(self, outputs: list[str | PlannerProviderError]) -> None:
        super().__init__(PlannerProviderKind.LOCAL, outputs)
        self.prompts: list[RenderedPlannerPrompt] = []

    async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
        self.prompts.append(kwargs["prompt"])
        return await super().complete(**kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize(("failure", "_prevented"), BINDING_SIBLINGS)
async def test_each_binding_failure_reaches_bounded_repair_without_rewriting(
    failure: str, _prevented: bool
) -> None:
    invalid = json.dumps(_reply(failure))
    qwen = CapturingProvider([invalid, invalid])
    result = await make_requirement_planner_service(
        qwen=qwen,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
    ).plan(invocation(raw="red cup table"))
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert qwen.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert not result.ledger.requirements
    assert qwen.prompts[0].sha256 != qwen.prompts[1].sha256
    normal, repair = (json.loads(prompt.user_text) for prompt in qwen.prompts)
    assert "schema_validation_codes" not in normal
    assert repair["schema_validation_codes"] == [f"planner_binding_{failure}"]
    assert repair["previous_output_as_untrusted_json_string"] == invalid
    assert [attempt.schema_error_codes for attempt in result.ledger.planner_attempts] == [
        (f"binding_{failure}",),
        (f"binding_{failure}",),
    ]


@pytest.mark.asyncio
async def test_precise_schema_repair_preserves_a_declared_negative() -> None:
    complete = valid_payload()
    invalid = json.loads(complete)
    invalid["requirements"].append(
        {"segment": 0, "kind": "global", "excerpt": "A", "atomic": True, "depends_on": [0]}
    )
    qwen = CapturingProvider([json.dumps(invalid), complete])
    result = await make_requirement_planner_service(
        qwen=qwen,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
    ).plan(invocation())
    assert result.decision is PlannerServiceDecision.COMPLETE
    assert json.loads(qwen.prompts[1].user_text)["schema_validation_codes"] == [
        "planner_binding_kind"
    ]


@pytest.mark.asyncio
async def test_precise_schema_repair_can_return_a_complete_v4_payload() -> None:
    invalid = _reply("kind")
    corrected = copy.deepcopy(invalid)
    corrected["requirements"][0].pop("depends_on")
    qwen = CapturingProvider([json.dumps(invalid), json.dumps(corrected)])
    result = await make_requirement_planner_service(
        qwen=qwen,
        fallback=None,
        fallback_enabled=False,
        include_source_image=False,
        primary_repair_attempts=0,
        max_attempts=4,
    ).plan(invocation(raw="red cup table"))
    assert result.decision is PlannerServiceDecision.COMPLETE
    assert result.ledger.planner_payload_version == "5"
    assert qwen.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    entity = next(item for item in result.ledger.requirements if item.text == "cup")
    attribute = next(item for item in result.ledger.requirements if item.text == "red")
    assert attribute.depends_on == (entity.id,)


@pytest.mark.parametrize("codes", [("untrusted-detail",), ("binding_kind",) * 9])
def test_repair_schema_feedback_rejects_arbitrary_or_unbounded_labels(
    codes: tuple[str, ...],
) -> None:
    with pytest.raises(ValueError, match="bounded fixed labels"):
        render_requirement_planner_prompt(
            invocation(),
            attempt=PlannerAttemptKind.REPAIR,
            previous_content="{}",
            schema_error_codes=cast(tuple[PlannerSchemaCode, ...], codes),
            include_source_image=False,
        )


def test_schema_feedback_is_only_admissible_on_repair_and_prompt_states_omission_rule() -> None:
    work = invocation()
    with pytest.raises(ValueError, match="only valid for a repair"):
        render_requirement_planner_prompt(
            work,
            attempt=PlannerAttemptKind.NORMAL,
            previous_content=None,
            schema_error_codes=("binding_kind",),
            include_source_image=False,
        )
    rendered = render_requirement_planner_prompt(
        work,
        attempt=PlannerAttemptKind.NORMAL,
        previous_content=None,
        include_source_image=False,
    )
    assert "Entity/global omit depends_on, negative_target, covered_by." in rendered.system_text
    assert "distinct zero-based depends_on entity indexes" in rendered.system_text
    assert "(any segment)" in rendered.system_text
    assert "no self, non-entity, out-of-range or cycles." in rendered.system_text


@pytest.mark.parametrize("provider", ["qwen", "gemini"])
def test_advertised_version_is_required_for_binding_payloads(provider: str) -> None:
    reply = _reply("duplicate")
    reply["requirements"][1]["depends_on"] = [0]
    schema = _schema(provider)
    for version in (None, "2", "3"):
        changed = copy.deepcopy(reply)
        if version is None:
            changed.pop("contract_version")
        else:
            changed["contract_version"] = version
        assert not _accepts(schema, changed, schema.get("$defs", {}))
