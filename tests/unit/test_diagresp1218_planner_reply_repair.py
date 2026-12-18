"""diagresp1218: a complete Haiku planner reply that omits a required wire key gets its repair.

``tests/fixtures/diagresp1218_stageless_haiku_reply.json`` is the reply text recorded by the lr779
job ``edit-obj-02-r10`` (planner without a grammar, ``prompt_only``): complete and well formed, but
without the required ``stage`` key. The validator labelled that absence ``binding_version``, a final
code, so the job ended with no repair. An absent required key is a field fault (``field_missing``),
repairable and named in the repair prompt. The recording is replayed through the real
``ClaudeStageClient`` with a labelled client double: no provider, no network.
"""

from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_client import ClaudeStageRequest
from image_correction.claude_schema import validate_claude_planner_branches
from image_correction.planner_schema_diagnostics import (
    classify_planner_validation_error,
    planner_field_problems,
    planner_refusal_repairable,
)
from image_correction.requirement_ledger import (
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementPlannerPayload,
    decode_planner_reply,
)
from image_correction.requirement_planner import (
    PlannerProviderError,
    render_requirement_planner_prompt_for_envelopes,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.claude_fixtures import FakeClient, client, message, request
from tests.unit.claude_fixtures import settings as claude_settings
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_planner_wire_v9 import RecordingProvider
from tests.unit.test_requirement_planner import invocation

_FIXTURE = (
    Path(__file__).resolve().parents[1].joinpath("fixtures/diagresp1218_stageless_haiku_reply.json")
)
RECORD: dict[str, str] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
RECORDED = json.loads(RECORD["reply_text"])


def valid_reply() -> dict[str, Any]:
    """The recording with its one fault fixed: the ``stage`` key present."""

    body: dict[str, Any] = copy.deepcopy(RECORDED)
    body["stage"] = "requirement_planning"
    return body


def planner_request(*, attempt: PlannerAttemptKind = PlannerAttemptKind.NORMAL) -> Any:
    from dataclasses import replace

    prompt = render_requirement_planner_prompt_for_envelopes(
        env(RECORD["prompt"]),
        None,
        source_image=None,
        edit_instruction=True,
        attempt=attempt,
        previous_content=RECORD["reply_text"] if attempt is PlannerAttemptKind.REPAIR else None,
        language_fields=True,
        count_noun=True,
        relation=True,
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


def decode(raw: Any) -> RequirementPlannerPayload:
    return decode_planner_reply(raw, "v16")


async def through_claude_client(tmp_path: Path, text: str) -> Any:
    transport, _, _ = client(
        tmp_path,
        configured=claude_settings(response_format_mode="prompt_only"),
        fake=FakeClient(message(text)),
    )
    return await transport.complete(planner_request(), decode)


def test_a_recorded_shape_valid_reply_is_accepted_by_the_claude_planner_path(
    tmp_path: Path,
) -> None:
    assert "stage" not in RECORDED
    text = json.dumps(valid_reply())
    result = asyncio.run(through_claude_client(tmp_path, text))
    assert result.value.contract_version == "6"
    assert result.content == text


def test_the_stageless_recording_is_refused_as_a_missing_field_with_its_content_kept(
    tmp_path: Path,
) -> None:
    with pytest.raises(PlannerProviderError) as refused:
        asyncio.run(through_claude_client(tmp_path, RECORD["reply_text"]))
    error = refused.value
    assert error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert error.schema_classification is not None
    assert error.schema_classification.codes == ("field_missing",)
    assert error.schema_classification.locations == ("stage",)
    # The repair is offered the reply itself: an ordinary invalid reply gets the configured repair.
    assert error.refused_content == RECORD["reply_text"]


def test_the_repair_names_the_absent_key() -> None:
    with pytest.raises(ValidationError) as raised:
        decode(RECORDED)
    assert [item["type"] for item in raised.value.errors()] == ["missing"]
    assert planner_field_problems(raised.value) == ("stage: required field is absent",)
    classified = classify_planner_validation_error(raised.value)
    assert planner_refusal_repairable(classified.category, classified.codes)


def repair_service(provider: Any, *, repairs: int = 1) -> Any:
    return make_requirement_planner_service(
        qwen=provider,
        wire_revision="v16",
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        primary_repair_attempts=repairs,
        max_attempts=3,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )


def plan_args() -> Any:
    return invocation(raw=RECORD["prompt"]).model_copy(update={"edit_instruction": True})


@pytest.mark.parametrize(("repairs", "calls"), [(1, 2), (0, 1)])
def test_the_planner_repairs_the_refusal_exactly_as_the_profile_allows(
    tmp_path: Path, repairs: int, calls: int
) -> None:
    """The refusal the real client raises reaches one repair; the profile count still gates it."""

    with pytest.raises(PlannerProviderError) as refused:
        asyncio.run(through_claude_client(tmp_path, RECORD["reply_text"]))
    provider = RecordingProvider([refused.value, json.dumps(valid_reply())])
    result = asyncio.run(repair_service(provider, repairs=repairs).plan(plan_args()))
    assert len(provider.calls) == calls
    first = result.ledger.planner_attempts[0]
    assert first.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert first.schema_error_codes == ("field_missing",)
    if repairs:
        assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
        assert result.ledger.planner_attempts[1].outcome is PlannerAttemptOutcome.SUCCEEDED


# A version mismatch is not an absent field: the wrong contract version stays final.
def test_a_wrong_contract_version_stays_a_final_binding_version_refusal() -> None:
    body = valid_reply()
    body["contract_version"] = "5"
    with pytest.raises(ValidationError) as raised:
        decode(body)
    classified = classify_planner_validation_error(raised.value)
    assert "binding_version" in classified.codes
    assert not planner_refusal_repairable(classified.category, classified.codes)


def test_an_absent_contract_version_is_a_repairable_missing_field_not_a_version_mismatch() -> None:
    """The model default "2" must not turn an absent key into a final ``binding_version``."""

    body = valid_reply()
    del body["contract_version"]
    with pytest.raises(ValidationError) as raised:
        decode(body)
    assert [(item["type"], item["loc"]) for item in raised.value.errors()] == [
        ("missing", ("contract_version",))
    ]
    assert planner_field_problems(raised.value) == ("contract_version: required field is absent",)
    classified = classify_planner_validation_error(raised.value)
    assert classified.codes == ("field_missing",)
    assert planner_refusal_repairable(classified.category, classified.codes)


def test_an_absent_contract_version_is_reported_beside_other_absent_keys() -> None:
    body = valid_reply()
    del body["contract_version"]
    del body["stage"]
    with pytest.raises(ValidationError) as raised:
        decode(body)
    assert sorted(item["loc"] for item in raised.value.errors()) == [
        ("contract_version",),
        ("stage",),
    ]


def test_an_absent_contract_version_beside_a_final_fault_stays_final() -> None:
    """A final label of the reply is never softened by the repairable absent key."""

    body = valid_reply()
    del body["contract_version"]
    body["requirements"][0]["excerpt"] = "\ud800"
    with pytest.raises(ValidationError) as raised:
        decode(body)
    classified = classify_planner_validation_error(raised.value)
    assert "field_missing" not in classified.codes
    assert not planner_refusal_repairable(classified.category, classified.codes)


def test_a_null_contract_version_is_a_value_fault_not_an_absent_key() -> None:
    body = valid_reply()
    body["contract_version"] = None
    with pytest.raises(ValidationError) as raised:
        decode(body)
    assert "missing" not in {item["type"] for item in raised.value.errors()}


ROOT_KEYS = ("stage", "non_visual", "coverage_complete", "source_selectors", "contract_version")
ROW_KEYS = ("atomic", "change_kind", "left_context", "right_context")


@settings(deadline=None, max_examples=60)
@given(
    root=st.sets(st.sampled_from(ROOT_KEYS)),
    rows=st.sets(st.sampled_from(ROW_KEYS)),
)
def test_property_every_absent_required_key_is_a_repairable_field_fault(
    root: set[str], rows: set[str]
) -> None:
    """Invariant: omitting required wire keys is refused only with ``field_missing`` at each key."""

    body = valid_reply()
    for key in root:
        del body[key]
    for key in rows:
        del body["requirements"][0][key]
    if not root and not rows:
        decode(body)
        return
    with pytest.raises(ValidationError) as raised:
        decode(body)
    classified = classify_planner_validation_error(raised.value)
    assert set(classified.codes) == {"field_missing"}
    assert planner_refusal_repairable(classified.category, classified.codes)
    expected = len(root) + len(rows)
    assert [item["type"] for item in raised.value.errors()] == ["missing"] * expected


def test_a_null_coverage_and_an_empty_requirements_list_are_field_faults() -> None:
    body = valid_reply()
    body["coverage_complete"] = None
    with pytest.raises(ValidationError) as raised:
        decode(body)
    assert classify_planner_validation_error(raised.value).codes == ("field_invalid",)
    empty = valid_reply()
    empty["requirements"] = []
    empty["source_selectors"] = []
    with pytest.raises(ValidationError) as raised_empty:
        decode(empty)
    assert classify_planner_validation_error(raised_empty.value).codes == ("field_invalid",)


# --- the branch-shape refusal of the Claude client is a field fault too -----------------------


def branch_schema() -> Any:
    return planner_request().schema


def test_a_row_that_breaks_its_kind_branch_is_refused_with_field_labels() -> None:
    row = copy.deepcopy(valid_reply()["requirements"][0])
    row["kind"] = "count"
    with pytest.raises(ValidationError) as raised:
        validate_claude_planner_branches(branch_schema(), {"requirements": [row]})
    types = {item["type"] for item in raised.value.errors()}
    assert types <= {"missing", "extra_forbidden"} and types
    classified = classify_planner_validation_error(raised.value)
    assert set(classified.codes) <= {"field_missing", "field_extra"}
    assert planner_refusal_repairable(classified.category, classified.codes)
    # The title keeps the historical wording and the refusal is still a ValueError.
    assert "branch shape" in str(raised.value)
    assert isinstance(raised.value, ValueError)


def test_an_unknown_kind_is_a_field_fault_at_the_kind() -> None:
    row = copy.deepcopy(valid_reply()["requirements"][0])
    row["kind"] = "bogus"
    with pytest.raises(ValidationError) as raised:
        validate_claude_planner_branches(branch_schema(), {"requirements": [row]})
    assert [(item["type"], item["loc"]) for item in raised.value.errors()] == [
        ("literal_error", ("requirements", 0, "kind"))
    ]


def test_a_conforming_row_passes_the_branch_check() -> None:
    validate_claude_planner_branches(
        branch_schema(), {"requirements": valid_reply()["requirements"]}
    )


def test_the_request_type_is_the_stage_request() -> None:
    assert isinstance(planner_request(), ClaudeStageRequest)
