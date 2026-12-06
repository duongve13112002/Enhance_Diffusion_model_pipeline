"""Offline request contracts for the Claude compiler and contextual planner."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction.auto_reference_keywords import NegationQuestion
from image_correction.auto_reference_negation_judge import run_negation_judgement
from image_correction.claude_client import ClaudeStageRequest
from image_correction.claude_schema import (
    project_claude_response_schema,
    validate_claude_planner_branches,
)
from image_correction.count_reader import CountReader, count_targets
from image_correction.requirement_ledger import PlannerAttemptKind, decode_planner_reply
from image_correction.requirement_planner import (
    PlannerProviderError,
    render_requirement_planner_prompt_for_envelopes,
)
from scripts.claude_schema_complexity import (
    DOCUMENTED_OPTIONAL_LIMIT,
    DOCUMENTED_UNION_LIMIT,
    measure,
)
from tests.unit.claude_fixtures import FakeClient, client, message, profile, request, settings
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
    }
    if "anyOf" in schema:
        assert schema["anyOf"]
        for child in schema["anyOf"]:
            _assert_supported(child)
    else:
        assert schema["type"] in {"object", "array", "string", "integer", "boolean", "null"}
    if schema.get("type") == "object":
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) <= schema["properties"].keys()
        for child in schema["properties"].values():
            _assert_supported(child)
    if schema.get("type") == "array":
        assert schema.get("minItems", 0) in (0, 1)
        _assert_supported(schema["items"])
    for value in schema.get("enum", []):
        assert type(value) in {str, int}


def _assert_limits(schema: dict[str, Any]) -> None:
    _assert_supported(schema)
    counts = measure(schema)
    assert counts.optional_per_occurrence <= DOCUMENTED_OPTIONAL_LIMIT
    assert counts.union_valued_properties <= DOCUMENTED_UNION_LIMIT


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
    _assert_limits(wire)
    items = wire["properties"]["requirements"]["items"]
    assert {"segment", "excerpt", "left_context", "right_context", "role", "kind"} <= set(
        items["required"]
    )
    assert {"relation", "count", "negative", "event", "entity"} <= set(
        items["properties"]["kind"]["enum"]
    )
    assert "negative_target" in items["properties"]
    original = project_claude_response_schema(rendered.schema)
    assert measure(wire).union_valued_properties < measure(original).union_valued_properties
    assert measure(wire).canonical_bytes < measure(original).canonical_bytes
    assert json.loads(rendered.user_text)["output_schema"]["properties"]["requirements"]["items"][
        "anyOf"
    ]
    assert receipt["schema_sha256"] != (
        "d30aa18c3dd8c0589e2794d3cc09b5926f28be4df6b4133a11bb7494f5b6a4ee"
    )


def test_prompt_only_v16_does_not_send_a_grammar(tmp_path: Path) -> None:
    transport, _, _ = client(tmp_path, configured=settings(response_format_mode="prompt_only"))
    kwargs, _ = transport.prepare(_planner_request(PlannerAttemptKind.NORMAL, language_fields=True))
    assert "format" not in kwargs.get("output_config", {})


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
async def test_v16_claude_applies_branch_checks_after_payload_validation(
    tmp_path: Path, omit_flag: bool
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
    transport, _, _ = client(tmp_path, fake=FakeClient(message(json.dumps(payload))))
    rendered = _planner_request(PlannerAttemptKind.NORMAL, language_fields=True)
    decode_planner_reply(payload, "v16")
    if omit_flag:
        with pytest.raises(PlannerProviderError):
            await transport.complete(rendered, lambda raw: decode_planner_reply(raw, "v16"))
    else:
        result = await transport.complete(rendered, lambda raw: decode_planner_reply(raw, "v16"))
        assert result.value.contract_version == "6"
