"""Offline request contracts for the Claude compiler and contextual planner."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.audit_plan import AuditPlan, RequirementKind
from image_correction.auto_reference_keywords import NegationQuestion
from image_correction.auto_reference_negation_judge import run_negation_judgement
from image_correction.claude_capabilities import ClaudeSetupError
from image_correction.claude_client import ClaudeStageRequest
from image_correction.claude_schema import (
    CLAUDE_MAX_UNION_PARAMETERS,
    project_claude_response_schema,
    validate_claude_planner_branches,
    validate_claude_schema_budget,
)
from image_correction.count_reader import CountReader, count_targets
from image_correction.count_source_counter import SOURCE_COUNT_SCHEMA
from image_correction.fold_order_check import order_check_response_schema
from image_correction.generation_reference_verification import response_schema
from image_correction.immutables import deep_thaw
from image_correction.merged_vlm_contract import project_merged_reply_schema
from image_correction.observation_verify import verification_schema
from image_correction.paths import ProjectPaths
from image_correction.planner_failure_capture import PlannerFailureCapture
from image_correction.prompt_enhancement import EnhancementOutput, SameIntentOutput
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    decode_planner_reply,
)
from image_correction.requirement_planner import (
    PlannerProviderError,
    render_requirement_planner_prompt_for_envelopes,
)
from image_correction.sam_count_route import render_concept_prompt
from scripts.claude_schema_complexity import (
    DOCUMENTED_OPTIONAL_LIMIT,
    DOCUMENTED_UNION_LIMIT,
    measure,
)
from tests.unit.claude_fixtures import (
    DUMMY_KEY,
    FakeClient,
    client,
    message,
    profile,
    request,
    settings,
)
from tests.unit.test_merged_count_noun import request as merged_request
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_planner_v16_binding import replay_cases
from tests.unit.test_v16_count_reader import MODEL, ReaderDouble, _ledger


def _assert_supported(schema: dict[str, Any]) -> None:
    """Check the documented subset used by these rendered schemas (N069 Q3)."""
    assert schema.keys() <= {
        "type",
        "const",
        "enum",
        "additionalProperties",
        "required",
        "properties",
        "items",
        "anyOf",
        "minItems",
        "description",
    }
    if "anyOf" in schema:
        assert schema.keys() <= {"anyOf", "description"}
        assert schema["anyOf"]
        for child in schema["anyOf"]:
            _assert_supported(child)
    else:
        assert schema["type"] in {
            "object",
            "array",
            "string",
            "integer",
            "number",
            "boolean",
            "null",
        }
    if schema.get("type") == "object":
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) <= schema["properties"].keys()
        for child in schema["properties"].values():
            _assert_supported(child)
    if schema.get("type") == "array":
        assert schema.get("minItems", 0) in (0, 1)
        _assert_supported(schema["items"])
    literal_type = {"string": str, "integer": int, "boolean": bool}.get(schema.get("type", ""))
    if "const" in schema and literal_type is not None:
        assert type(schema["const"]) is literal_type
    if "enum" in schema:
        assert schema["enum"] and literal_type is not None
        assert all(type(value) is literal_type for value in schema["enum"])


def _assert_limits(schema: dict[str, Any]) -> None:
    counts = measure(schema)
    assert counts.optional_per_occurrence <= DOCUMENTED_OPTIONAL_LIMIT
    assert counts.union_valued_properties <= DOCUMENTED_UNION_LIMIT
    validate_claude_schema_budget(
        schema, max_optional_parameters_per_object=settings().max_optional_parameters_per_object
    )


def _planner_request(attempt: PlannerAttemptKind, *, language_fields: bool) -> ClaudeStageRequest:
    source = env(replay_cases()[0][1])
    prompt = render_requirement_planner_prompt_for_envelopes(
        source,
        None,
        source_image=None,
        attempt=attempt,
        previous_content="{}" if attempt is PlannerAttemptKind.REPAIR else None,
        language_fields=language_fields,
        count_noun=language_fields,
        relation=language_fields,
        wire_revision="v16",
    )
    return replace(
        request(),
        prompt_revision=prompt.prompt_revision,
        system_text=prompt.system_text,
        user_text=prompt.user_text,
        schema=prompt.response_schema,
        planner_payload_version="6",
    )


@pytest.mark.parametrize("attempt", [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR])
@pytest.mark.parametrize("language_fields", [False, True])
def test_v16_planner_wire_budget_and_retained_fields(
    tmp_path: Path, attempt: PlannerAttemptKind, language_fields: bool
) -> None:
    transport, _, _ = client(tmp_path)
    rendered = _planner_request(attempt, language_fields=language_fields)
    kwargs, receipt = transport.prepare(rendered)
    wire = kwargs["output_config"]["format"]["schema"]
    _assert_supported(wire)
    _assert_limits(wire)
    independent, dependent = wire["properties"]["requirements"]["items"]["anyOf"]
    for row in (independent, dependent):
        assert {"segment", "excerpt", "left_context", "right_context", "role", "kind"} <= set(
            row["required"]
        )
    assert set(independent["properties"]["kind"]["enum"]).isdisjoint(
        dependent["properties"]["kind"]["enum"]
    )
    assert "negative_target" not in independent["properties"]
    assert "negative_target" in dependent["required"]
    original = project_claude_response_schema(rendered.schema)
    counts = measure(wire)
    assert counts.optional_per_occurrence <= DOCUMENTED_OPTIONAL_LIMIT
    assert counts.union_valued_properties < measure(original).union_valued_properties
    assert counts.canonical_bytes < measure(original).canonical_bytes
    assert counts.enum_values == len(RequirementKind)
    assert counts.const_nodes == 2
    assert {"contract_version", "stage"} == {
        name for name, node in wire["properties"].items() if "const" in node
    }
    prompt_items = json.loads(rendered.user_text)["output_schema"]["properties"]["requirements"][
        "items"
    ]
    assert {"relation", "count", "negative", "event", "entity"} <= {
        kind for branch in prompt_items["anyOf"] for kind in branch["properties"]["kind"]["enum"]
    }
    if language_fields:
        # Reproduce the old compiler workload independently of the compacted result.
        image_ordinals = prompt_items["anyOf"][0]["properties"]["image_index"]["enum"]
        assert len(image_ordinals) == 64
        assert independent["properties"]["image_index"] == {"type": "integer"}
    else:
        assert "image_index" not in independent["properties"]
    assert kwargs.keys() == {
        "model",
        "max_tokens",
        "system",
        "messages",
        "output_config",
        "thinking",
    }
    assert kwargs["output_config"]["format"]["type"] == "json_schema"
    assert kwargs["messages"] == [
        {"role": "user", "content": [{"type": "text", "text": rendered.user_text}]}
    ]
    assert receipt["schema_sha256"] != (
        "d30aa18c3dd8c0589e2794d3cc09b5926f28be4df6b4133a11bb7494f5b6a4ee"
    )


@pytest.mark.parametrize("attempt", [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR])
def test_v16_primary_planner_attempts_use_the_same_small_grammar(
    tmp_path: Path, attempt: PlannerAttemptKind
) -> None:
    # Decision 1011: the planner escalation is retired; a Claude planner is a primary route and
    # its repair attempt carries the same bounded grammar as the first attempt.
    transport, _, _ = client(tmp_path)
    kwargs, _ = transport.prepare(_planner_request(attempt, language_fields=True))
    wire = kwargs["output_config"]["format"]["schema"]
    _assert_supported(wire)
    _assert_limits(wire)
    assert measure(wire).enum_values == len(RequirementKind)


def _other_stage_schemas() -> dict[str, Any]:
    _, concepts = render_concept_prompt("cup", frozenset({"en"}))
    return {
        "audit": AuditPlan.model_json_schema(),
        "fold-order": order_check_response_schema(),
        "count": SOURCE_COUNT_SCHEMA,
        "reference-verification": response_schema(["r0"]),
        "concept-selection": concepts,
        "merged-escalation": project_merged_reply_schema(merged_request("Four cones.")),
        "rewrite": EnhancementOutput.model_json_schema(),
        "rewrite-same-intent": SameIntentOutput.model_json_schema(),
    }


def test_other_claude_stage_schema_families_stay_within_documented_limits() -> None:
    for name, schema in _other_stage_schemas().items():
        try:
            _assert_limits(project_claude_response_schema(schema))
        except (AssertionError, ValueError) as error:
            pytest.fail(f"{name}: {error}")


@pytest.mark.parametrize("field", ["kind", "role", "change_kind"])
async def test_v16_local_decoder_refuses_removed_wire_enums(tmp_path: Path, field: str) -> None:
    _, _, _, payload, _ = replay_cases()[0]
    payload["requirements"][0][field] = "outside-domain"
    transport, _, _ = client(tmp_path, fake=FakeClient(message(json.dumps(payload))))
    rendered = _planner_request(PlannerAttemptKind.NORMAL, language_fields=True)
    with pytest.raises(ValidationError, match=field):
        decode_planner_reply(payload, "v16")
    with pytest.raises(PlannerProviderError):
        await transport.complete(rendered, lambda raw: decode_planner_reply(raw, "v16"))


@pytest.mark.parametrize("image_index", [0, 65])
async def test_v16_image_ordinals_remain_locally_bounded(tmp_path: Path, image_index: int) -> None:
    _, _, _, payload, _ = replay_cases()[0]
    payload["requirements"][0]["image_index"] = image_index
    transport, _, _ = client(tmp_path, fake=FakeClient(message(json.dumps(payload))))
    rendered = _planner_request(PlannerAttemptKind.NORMAL, language_fields=True)
    with pytest.raises(ValidationError, match="image_index"):
        decode_planner_reply(payload, "v16")
    with pytest.raises(PlannerProviderError):
        await transport.complete(rendered, lambda raw: decode_planner_reply(raw, "v16"))


@pytest.mark.parametrize("attempt", [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR])
def test_prompt_only_v16_sends_the_full_bare_object_contract(
    tmp_path: Path, attempt: PlannerAttemptKind
) -> None:
    transport, _, _ = client(tmp_path, configured=settings(response_format_mode="prompt_only"))
    rendered = _planner_request(attempt, language_fields=True)
    kwargs, receipt = transport.prepare(rendered)
    assert "format" not in kwargs.get("output_config", {})
    blocks = kwargs["messages"][0]["content"]
    user_text = blocks[-1]["text"]
    schema_text = blocks[-2]["text"]
    schema = json.loads(user_text)["output_schema"]
    assert schema == deep_thaw(rendered.schema)
    assert json.loads(schema_text.split("\n", 1)[1]) == schema
    payload_version = schema["properties"]["contract_version"]["const"]
    assert f"Use contract_version {payload_version}." in kwargs["system"]
    assert "one bare JSON object" in kwargs["system"]
    assert "nothing else" in kwargs["system"]
    expected = json.dumps(
        [rendered.prompt_revision, kwargs["system"], schema_text, user_text],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()
    assert receipt["prompt_sha256"] == hashlib.sha256(expected).hexdigest()


def test_prompt_only_counts_the_bare_object_instruction_in_the_prompt_budget(
    tmp_path: Path,
) -> None:
    rendered = _planner_request(PlannerAttemptKind.NORMAL, language_fields=True)
    original_bytes = len(rendered.system_text.encode()) + len(rendered.user_text.encode())
    transport, _, _ = client(
        tmp_path,
        configured=settings(response_format_mode="prompt_only", max_prompt_bytes=original_bytes),
    )
    with pytest.raises(ClaudeSetupError, match="prompt exceeds the configured byte budget"):
        transport.prepare(rendered)


@pytest.mark.parametrize(
    "text",
    ["```json\n{}\n```", "Here is the JSON: {}", "{}\n{}", '{"requirements": [', "[{}]"],
    ids=["fenced", "prose", "two-objects", "truncated", "array"],
)
async def test_prompt_only_v16_refuses_non_bare_reply_before_validator(
    tmp_path: Path, text: str
) -> None:
    transport, ledger, _ = client(
        tmp_path,
        configured=settings(response_format_mode="prompt_only"),
        fake=FakeClient(message(text)),
    )

    def unexpected_validator(_: object) -> None:
        pytest.fail("malformed text reached the payload validator")

    with pytest.raises(PlannerProviderError) as caught:
        await transport.complete(
            _planner_request(PlannerAttemptKind.NORMAL, language_fields=True), unexpected_validator
        )
    assert caught.value.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert caught.value.schema_classification is not None
    assert caught.value.schema_classification.category == "json_structure"
    assert caught.value.schema_capture is None
    assert caught.value.refused_content is None
    assert ledger.counts()["successful"] == 1


@pytest.mark.parametrize(
    ("text", "cap", "capture_result"),
    [
        ("```json\n{}\n```", 8192, "written"),
        ("```json\n{}\n```", 128, "too_large"),
        (f'{{"key": "{DUMMY_KEY}', 8192, None),
        ('{"key": "' + "".join(f"\\u{ord(ch):04x}" for ch in DUMMY_KEY), 8192, None),
    ],
    ids=["bounded-artifact", "artifact-exceeds-cap", "raw-credential", "escaped-credential"],
)
async def test_prompt_only_v16_captures_only_safe_bounded_parse_failure(
    tmp_path: Path, text: str, cap: int, capture_result: str | None
) -> None:
    directory = "runs/test-failed-replies"
    rendered = _planner_request(PlannerAttemptKind.NORMAL, language_fields=True)
    transport, _, _ = client(
        tmp_path,
        configured=settings(response_format_mode="prompt_only", max_response_bytes=cap),
        fake=FakeClient(message(text)),
        failure_capture=PlannerFailureCapture(ProjectPaths(tmp_path), directory),
    )
    with pytest.raises(PlannerProviderError) as caught:
        await transport.complete(rendered, lambda raw: decode_planner_reply(raw, "v16"))
    assert caught.value.schema_capture == capture_result
    assert caught.value.refused_content is None
    if capture_result == "written":
        digest = hashlib.sha256(text.encode()).hexdigest()
        path = tmp_path / directory / f"{digest}.json"
        record = json.loads(path.read_bytes())
        assert path.stat().st_size <= cap
        assert record["response_text"] == text
        assert record["response_sha256"] == caught.value.response_sha256 == digest
        assert record["call_id"] == rendered.call_id
        assert record["planner_payload_version"] == "6"
        assert record["classification"] == {
            "category": "json_structure",
            "locations": [],
            "codes": [],
        }
    else:
        assert not (tmp_path / directory).exists()


@pytest.mark.parametrize(("generation", "rows"), [(True, 9), (False, 6), (True, 20), (False, 20)])
def test_count_verification_wire_adds_no_union_parameter(
    tmp_path: Path, generation: bool, rows: int
) -> None:
    # cgram: the count fields are plain integers plus a typed status, so a count row adds no
    # union-valued parameter (the old anyOf [integer, string] fields capped Claude at 8 or 5 rows).
    transport, _, _ = client(tmp_path)
    requirements = tuple((f"count row {i}", True, RequirementKind.COUNT) for i in range(rows))
    schema = verification_schema(
        requirements,
        (),
        generation=generation,
        sources=frozenset() if generation else frozenset(range(rows)),
    )
    assert measure(project_claude_response_schema(schema)).union_valued_properties == 0
    kwargs, _ = transport.prepare(replace(request(role="verification"), schema=schema))
    _assert_limits(kwargs["output_config"]["format"]["schema"])


async def test_an_over_limit_union_wire_is_refused_before_dispatch(tmp_path: Path) -> None:
    transport, ledger, factory = client(tmp_path)
    union = {"anyOf": [{"type": "integer"}, {"type": "string", "enum": ["none"]}]}
    properties = {f"u{i}": dict(union) for i in range(CLAUDE_MAX_UNION_PARAMETERS + 1)}
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }
    excessive = replace(request(role="verification"), schema=schema)
    with pytest.raises(ClaudeSetupError, match="union parameter limit"):
        await transport.complete(excessive, dict)
    assert not factory.calls and ledger.counts()["consumed_or_held"] == 0

    prompt_only, _, _ = client(tmp_path, configured=settings(response_format_mode="prompt_only"))
    prompt_kwargs, _ = prompt_only.prepare(excessive)
    assert "format" not in prompt_kwargs.get("output_config", {})


def test_final_wire_optional_parameter_limit(tmp_path: Path) -> None:
    transport, _, _ = client(
        tmp_path, configured=settings(max_optional_parameters_per_object=DOCUMENTED_OPTIONAL_LIMIT)
    )
    properties = {f"optional_{i}": {"type": "integer"} for i in range(DOCUMENTED_OPTIONAL_LIMIT)}
    schema = {"type": "object", "additionalProperties": False, "properties": properties}
    transport.prepare(replace(request(), schema=schema))
    properties["one_more"] = {"type": "integer"}
    with pytest.raises(ClaudeSetupError, match="optional parameter limit"):
        transport.prepare(replace(request(), schema=schema))


@pytest.mark.parametrize("coalesced", [False, True])
def test_v16_reader_wire_budget(tmp_path: Path, coalesced: bool) -> None:
    raw, ledger = _ledger(2)
    target = ledger.requirements[-1]
    double = ReaderDouble("none")
    reader = CountReader(
        double,
        prompt=raw,
        job_id="offline",
        model=MODEL,
        targets=count_targets(ledger),
        max_reply_bytes=65536,
    )
    run_negation_judgement(
        reader,
        questions=(NegationQuestion(target.id, target.text, (target.text,)),) if coalesced else (),
        request_text=raw,
        ledger=ledger,
        timeout_seconds=12.0,
        owner_run_id="offline.auto-reference-negation",
        count_enabled=True,
    )
    (call,) = double.calls
    configured = profile()
    configured["roles"]["reader"]["enabled"] = True
    configured["ledger"]["role_limits"]["reader"] = 5
    transport, _, _ = client(tmp_path, configured=settings(**configured))
    kwargs, _ = transport.prepare(replace(request(role="reader"), schema=call["response_schema"]))
    wire = kwargs["output_config"]["format"]["schema"]
    _assert_limits(wire)
    assert {"counts", "count_request_sha256"} <= set(wire["required"])
    assert reader.verdicts


_BRANCH_FIELDS = {
    "depends_on": [0],
    "negative_target": "none",
    "requested_edit": False,
    "plain_noun_phrase": True,
    "relation_anchor": 0,
}


@given(dependent=st.booleans(), fields=st.sets(st.sampled_from(tuple(_BRANCH_FIELDS))))
def test_v16_keeps_kind_dependent_field_membership(dependent: bool, fields: set[str]) -> None:
    rendered = _planner_request(PlannerAttemptKind.NORMAL, language_fields=True)
    row = {
        "segment": 0,
        "excerpt": "cones",
        "kind": "count" if dependent else "entity",
        "change_kind": "attribute",
        "atomic": True,
        "polarity": "affirmative",
        "role": "final",
        "left_context": "",
        "right_context": "",
    }
    row.update({key: _BRANCH_FIELDS[key] for key in fields})
    required = {"depends_on", "negative_target", "requested_edit"}
    if (dependent and required <= fields and "plain_noun_phrase" not in fields) or (
        not dependent and fields <= {"plain_noun_phrase"}
    ):
        validate_claude_planner_branches(rendered.schema, {"requirements": [row]})
    else:
        with pytest.raises(ValueError, match="branch shape"):
            validate_claude_planner_branches(rendered.schema, {"requirements": [row]})


@pytest.mark.parametrize("omit_flag", [False, True])
@pytest.mark.parametrize("mode", ["json_schema", "prompt_only"])
async def test_v16_claude_applies_branch_checks_after_payload_validation(
    tmp_path: Path, omit_flag: bool, mode: str
) -> None:
    _, _, _, payload, _ = replay_cases()[0]
    dependent = {"count", "event", "relation", "attribute", "identity", "negative"}
    for row in payload["requirements"]:
        row["polarity"] = "affirmative"
        if row["kind"] in dependent:
            row.setdefault("requested_edit", False)
    if omit_flag:
        count = next(row for row in payload["requirements"] if row["kind"] == "count")
        del count["requested_edit"]
    blocks = [
        SimpleNamespace(type="thinking", thinking="not part of the answer"),
        SimpleNamespace(type="text", text=json.dumps(payload)),
    ]
    transport, _, _ = client(
        tmp_path,
        configured=settings(response_format_mode=mode),
        fake=FakeClient(message(blocks=blocks)),
    )
    rendered = _planner_request(PlannerAttemptKind.NORMAL, language_fields=True)
    decode_planner_reply(payload, "v16")
    if omit_flag:
        with pytest.raises(PlannerProviderError):
            await transport.complete(rendered, lambda raw: decode_planner_reply(raw, "v16"))
    else:
        result = await transport.complete(rendered, lambda raw: decode_planner_reply(raw, "v16"))
        assert result.value.contract_version == "6"
