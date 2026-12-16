"""Decision 990: a first planner reply refused with only repairable codes gets one repair.

``tests/fixtures/n7fx990_cnt02_flag_reply.json`` is the recorded Haiku reply of the lr779 edit job
``edit-cnt-02-r10`` (sha256 ``25350c29...``): a ``requested_edit`` flag on a count row, and no
``stage`` key. It is replayed through the real classification, repair prompt, scope baseline and
ledger with labelled provider doubles (no provider call, no network, no model). Decision 988 gave
the one repair to an extra key only; the gate is now the repairable predicate itself, so the same
reply, and every sibling refusal of a v16 edit whose selectors cannot be read back, reaches it.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.planner_schema_diagnostics import (
    REPAIRABLE_SCHEMA_CODES,
    classify_planner_validation_error,
    planner_refusal_repairable,
)
from image_correction.qwen_client import parse_single_json_object
from image_correction.requirement_ledger import (
    SELECTOR_REPAIR_SKIPPED,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    RequirementPlannerPayload,
)
from image_correction.requirement_planner import (
    PlannerProviderKind,
    PlannerServiceDecision,
    _reply_negative_scopes,
    _trusted,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_planner_wire_v9 import RecordingProvider, refused_error
from tests.unit.test_requirement_planner import ScriptedProvider, invocation

_FIXTURE = Path(__file__).resolve().parents[1].joinpath("fixtures/n7fx990_cnt02_flag_reply.json")
RECORD: dict[str, str] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
MAX_BYTES = 1_000_000
# Stands in for a JSON-escaped lone surrogate (a final code); swapped into the text after dumping.
SURROGATE = "SURROGATE_MARK"


def captured() -> dict[str, Any]:
    return parse_single_json_object(RECORD["reply_text"], MAX_BYTES)


def good() -> dict[str, Any]:
    """The capture with its two faults fixed: ``stage`` present, no flag on the count row."""

    body = captured()
    body["stage"] = "requirement_planning"
    del body["requirements"][2]["requested_edit"]
    RequirementPlannerPayload.model_validate(body)
    return body


def good_text() -> str:
    return json.dumps(good(), ensure_ascii=False)


def dumps(body: dict[str, Any]) -> str:
    return json.dumps(body, ensure_ascii=False).replace(SURROGATE, "\\ud800")


def plan_args() -> Any:
    return invocation(raw=RECORD["prompt"]).model_copy(update={"edit_instruction": True})


def service(provider: Any, *, repairs: int = 1, max_attempts: int = 3) -> Any:
    return make_requirement_planner_service(
        qwen=provider,
        wire_revision="v16",
        timeout_seconds=180.0,
        cleanup_timeout_seconds=25.0,
        include_source_image=False,
        primary_repair_attempts=repairs,
        max_attempts=max_attempts,
        language_fields_mode="required",
        language_fields_max_quote_characters=64,
    )


def codes_of(text: str) -> tuple[str, ...]:
    with pytest.raises(ValidationError) as caught:
        RequirementPlannerPayload.model_validate(json.loads(text))
    return classify_planner_validation_error(caught.value).codes


Fault = Callable[[dict[str, Any]], None]
# Registered by the decorators below (no literal table): one fault per repairable label family,
# and the faults whose label is final, so a reply holding one is never repaired.
REPAIRABLE_FAULTS: dict[str, Fault] = {}
FINAL_FAULTS: dict[str, Fault] = {}


def repairable(fault: Fault) -> Fault:
    REPAIRABLE_FAULTS[fault.__name__] = fault
    return fault


def final(fault: Fault) -> Fault:
    FINAL_FAULTS[fault.__name__] = fault
    return fault


@repairable
def flag_on_count(body: dict[str, Any]) -> None:
    body["requirements"][2]["requested_edit"] = True


@repairable
def field_missing(body: dict[str, Any]) -> None:
    del body["requirements"][0]["excerpt"]


@repairable
def field_invalid(body: dict[str, Any]) -> None:
    body["requirements"][0]["kind"] = "bogus"


@repairable
def field_extra(body: dict[str, Any]) -> None:
    body["requirements"][0]["extra_key"] = 1


@repairable
def excerpt_blank(body: dict[str, Any]) -> None:
    body["requirements"][0]["excerpt"] = " "


@repairable
def binding_self(body: dict[str, Any]) -> None:
    body["requirements"][2]["depends_on"] = [2]


@repairable
def binding_range(body: dict[str, Any]) -> None:
    body["requirements"][2]["depends_on"] = [9]


@repairable
def clarification_multiline(body: dict[str, Any]) -> None:
    body["clarification"] = {"interpretation": "usable", "question": "a\nb"}


@final
def stage_missing(body: dict[str, Any]) -> None:
    del body["stage"]


@final
def lone_surrogate(body: dict[str, Any]) -> None:
    body["clarification"]["question"] = f"x{SURROGATE}y"


def faulted(*names: str) -> str:
    body = good()
    for name in names:
        (REPAIRABLE_FAULTS | FINAL_FAULTS)[name](body)
    return dumps(body)


def repair_calls(text: str, *, local: bool = False) -> tuple[Any, Any]:
    """Run one first reply through the planner with a fixed good repair behind it."""

    if local:
        provider: Any = ScriptedProvider(PlannerProviderKind.LOCAL, [text, good_text()])
    else:
        provider = RecordingProvider([refused_error(text), good_text()])
    result = asyncio.run(service(provider, repairs=0 if local else 1).plan(plan_args()))
    return provider, result


def test_the_recorded_refusal_is_repairable_and_its_selector_baseline_is_unreadable() -> None:
    assert codes_of(RECORD["reply_text"]) == ("requested_edit_not_negative",)
    assert planner_refusal_repairable("payload_validation", ("requested_edit_not_negative",))
    scopes = _reply_negative_scopes(
        env(RECORD["prompt"]),
        RECORD["reply_text"],
        MAX_BYTES,
        edit_instruction=True,
        wire_revision="v16",
    )
    # The ordinary scope reader still reports the skip; the repair does not read it.
    assert scopes.repair_skip_reason == SELECTOR_REPAIR_SKIPPED


@pytest.mark.parametrize("local", [False, True], ids=["claude", "local"])
def test_the_real_capture_reaches_exactly_one_repair(local: bool) -> None:
    provider, result = repair_calls(RECORD["reply_text"], local=local)
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    first, repair = result.ledger.planner_attempts
    assert first.outcome in (
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        PlannerAttemptOutcome.SCHEMA_FAILURE,
    )
    assert first.schema_error_codes == ("requested_edit_not_negative",)
    # No selector baseline was read or invented; the repaired reply is validated as a fresh one.
    assert repair.repair_skip_reason is None
    assert repair.negative_repair_baseline == "absent"
    assert repair.outcome is PlannerAttemptOutcome.SUCCEEDED
    # The repaired reply was accepted as a fresh reply; the only open item is the independent
    # edit-count verdict, a later pipeline step that no planner double supplies.
    assert {item.code for item in result.ledger.diagnostics} == {
        "planner_edit_count_verdict_required"
    }


def test_a_repair_that_is_still_refused_is_final_with_no_second_repair() -> None:
    provider = RecordingProvider(
        [refused_error(RECORD["reply_text"]), refused_error(RECORD["reply_text"])]
    )
    result = asyncio.run(service(provider, max_attempts=4).plan(plan_args()))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert not provider.outputs
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


@pytest.mark.parametrize(("repairs", "cap"), [(0, 3), (1, 1)])
def test_the_profile_repair_count_and_attempt_cap_still_gate_it(repairs: int, cap: int) -> None:
    provider = RecordingProvider([refused_error(RECORD["reply_text"]), good_text()])
    asyncio.run(service(provider, repairs=repairs, max_attempts=cap).plan(plan_args()))
    assert provider.calls == [PlannerAttemptKind.NORMAL]


def test_a_repair_with_a_selector_that_is_not_in_the_prompt_is_not_trusted() -> None:
    """The repaired reply is validated like a fresh one: no selector is copied from the first."""

    broken = good()
    broken["source_selectors"][0]["excerpt"] = "not in the prompt"
    provider = RecordingProvider([refused_error(RECORD["reply_text"]), json.dumps(broken)])
    result = asyncio.run(service(provider).plan(plan_args()))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not _trusted(result.ledger)


@pytest.mark.parametrize("name", sorted(REPAIRABLE_FAULTS))
@pytest.mark.parametrize("local", [False, True], ids=["claude", "local"])
def test_every_repairable_family_reaches_exactly_one_repair(name: str, local: bool) -> None:
    text = faulted(name)
    codes = codes_of(text)
    assert codes
    assert set(codes) <= REPAIRABLE_SCHEMA_CODES
    provider, _ = repair_calls(text, local=local)
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]


@pytest.mark.parametrize("name", sorted(FINAL_FAULTS))
@pytest.mark.parametrize("local", [False, True], ids=["claude", "local"])
def test_a_final_code_stops_alone_and_beside_a_repairable_one(name: str, local: bool) -> None:
    # A missing ``stage`` is a root-validator fault the payload model reports only when no item
    # fails, so beside an item fault it is hidden and only the repairable label is seen.
    beside = ("flag_on_count",) if name == "lone_surrogate" else ()
    for names in ((name,), (name, *beside)):
        provider, result = repair_calls(faulted(*names), local=local)
        assert provider.calls == [PlannerAttemptKind.NORMAL], names
        assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


def test_the_capture_with_a_missing_stage_alone_is_final() -> None:
    """The capture's hidden second fault: once the flag is fixed, ``stage`` alone stops it."""

    body = captured()
    del body["requirements"][2]["requested_edit"]
    assert codes_of(json.dumps(body)) == ("binding_version",)
    provider, _ = repair_calls(json.dumps(body))
    assert provider.calls == [PlannerAttemptKind.NORMAL]


@settings(deadline=None, max_examples=40)
@given(
    repairable_names=st.sets(st.sampled_from(sorted(REPAIRABLE_FAULTS)), max_size=3),
    final_names=st.sets(st.sampled_from(sorted(FINAL_FAULTS)), max_size=1),
)
def test_property_a_reply_refused_only_with_repairable_codes_gets_one_repair(
    repairable_names: set[str], final_names: set[str]
) -> None:
    """Invariant: one repair when every refusal code is repairable, none when any is final."""

    names = sorted(repairable_names | final_names)
    text = faulted(*names)
    body = json.loads(text)
    try:
        RequirementPlannerPayload.model_validate(body)
    except ValidationError as error:
        classified = classify_planner_validation_error(error)
    else:
        return
    expected = [PlannerAttemptKind.NORMAL]
    if planner_refusal_repairable(classified.category, classified.codes):
        expected.append(PlannerAttemptKind.REPAIR)
    provider, _ = repair_calls(text)
    assert provider.calls == expected, (names, classified.codes)
