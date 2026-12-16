"""Decision 988: a first planner reply refused for an extra key gets exactly one repair.

``tests/fixtures/n7rca_neg03_extra_key_reply.json`` is the recorded Haiku reply of the lr779 edit
job ``neg-03-r15`` (sha256 ``381d8c23...``; the Vietnamese prompt is kept verbatim). It is replayed
through the real classification, repair prompt, scope baseline and ledger with labelled provider
doubles: no provider call, no network, no model. Both routes are covered, since the refusal and the
repair gate are provider-neutral (decision 454): a Claude reply is refused as a ``RESPONSE_FAILURE``
by the client, a local reply as a ``SCHEMA_FAILURE`` by the planner service itself.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from image_correction.generation_planning import is_trusted_generation_ledger
from image_correction.planner_schema_diagnostics import (
    FINAL_SCHEMA_CODES,
    REPAIRABLE_SCHEMA_CODES,
    classify_planner_validation_error,
    planner_field_problems,
    planner_field_problems_of_text,
    planner_refusal_repairable,
)
from image_correction.qwen_client import parse_single_json_object
from image_correction.requirement_ledger import (
    SELECTOR_REPAIR_SKIPPED,
    UNREADABLE_REPAIR_SCOPE,
    UNSAFE_NEGATIVE_SCOPE,
    UNSAFE_SELECTOR_SCOPE,
    WHOLE_REFUSAL_SCOPE,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerSchemaCode,
    RequirementPlannerPayload,
    repair_supplied_negative_targets,
)
from image_correction.requirement_planner import (
    PlannerProviderKind,
    PlannerServiceDecision,
    _reply_negative_scopes,
    _trusted,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.test_planner_contract_v3 import env
from tests.unit.test_planner_wire_v9 import (
    PRIVATE,
    RecordingProvider,
    planner_reply,
    refused_error,
)
from tests.unit.test_planner_wire_v9 import service as generation_service
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload

_FIXTURE = Path(__file__).resolve().parents[1].joinpath("fixtures/n7rca_neg03_extra_key_reply.json")
RECORD: dict[str, str] = json.loads(_FIXTURE.read_text(encoding="utf-8"))
MAX_BYTES = 1_000_000
SELECTOR_PROBLEM = (
    "source_selectors[0]: has a key the output schema does not define; delete every such key"
)


def captured() -> dict[str, Any]:
    return parse_single_json_object(RECORD["reply_text"], MAX_BYTES)


def repaired_text() -> str:
    """The capture with its one malformed selector key put back as ``right_context``."""

    body = captured()
    selector = body["source_selectors"][0]
    stray = next(
        key for key in selector if key.strip(' ",') == "right_context" and key != "right_context"
    )
    selector["right_context"] = selector.pop(stray)
    return json.dumps(body, ensure_ascii=False)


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


def test_the_recorded_refusal_is_one_extra_key_and_is_repairable() -> None:
    with pytest.raises(ValidationError) as caught:
        RequirementPlannerPayload.model_validate(captured())
    classified = classify_planner_validation_error(caught.value)
    assert classified.codes == ("field_extra",)
    assert planner_refusal_repairable(classified.category, classified.codes)
    # The problem line names the object by position and never the model-written key.
    assert planner_field_problems(caught.value) == (SELECTOR_PROBLEM,)
    assert planner_field_problems_of_text(RECORD["reply_text"], MAX_BYTES) == (SELECTOR_PROBLEM,)


def test_without_the_decision_the_baseline_gate_would_skip_this_capture() -> None:
    """The residual of the n7rca draft: the stray key shadowed ``right_context``.

    The selector baseline of the refused reply is unreadable, so the ordinary scope reader still
    reports the skip. The repair does not read it (see the repair tests below).
    """

    scopes = _reply_negative_scopes(
        env(RECORD["prompt"]),
        RECORD["reply_text"],
        MAX_BYTES,
        edit_instruction=True,
        wire_revision="v16",
    )
    assert scopes.repair_skip_reason == SELECTOR_REPAIR_SKIPPED


@pytest.mark.asyncio
async def test_the_real_capture_reaches_exactly_one_repair_call_on_the_claude_route() -> None:
    provider = RecordingProvider([refused_error(RECORD["reply_text"]), repaired_text()])
    result = await service(provider).plan(plan_args())
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    first, repair = result.ledger.planner_attempts
    assert first.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert first.schema_error_codes == ("field_extra",)
    # No baseline was read or invented: the repair carries no skip, and its baseline is "absent".
    assert repair.repair_skip_reason is None
    assert repair.negative_repair_baseline == "absent"
    shown = json.loads(provider.prompts[1].user_text)
    assert shown["schema_validation_codes"] == ["field_extra"]
    assert shown["schema_validation_problems"] == [SELECTOR_PROBLEM]
    assert shown["previous_output_as_untrusted_json_string"] == RECORD["reply_text"]
    # The malformed key name is never repeated by the application's own repair lines.
    assert ", right_context" not in "".join(shown["schema_validation_problems"])
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert _trusted(result.ledger)


@pytest.mark.asyncio
async def test_the_local_runtime_route_repairs_the_same_refusal_once() -> None:
    """A local reply with an extra key is a ``SCHEMA_FAILURE`` of the planner service itself.

    The local primary's one retry is its profile ``local_attempts`` (2), not ``repair_attempts``.
    """

    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [RECORD["reply_text"], repaired_text()])
    result = await service(provider, repairs=0).plan(plan_args())
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    first, repair = result.ledger.planner_attempts
    assert first.outcome is PlannerAttemptOutcome.SCHEMA_FAILURE
    assert first.schema_error_codes == ("field_extra",)
    assert repair.repair_skip_reason is None
    assert repair.negative_repair_baseline == "absent"
    assert result.decision is PlannerServiceDecision.COMPLETE, result.ledger.diagnostics
    assert _trusted(result.ledger)


@pytest.mark.asyncio
async def test_a_second_extra_key_reply_ends_the_unit_with_no_second_repair() -> None:
    provider = RecordingProvider(
        [refused_error(RECORD["reply_text"]), refused_error(RECORD["reply_text"])]
    )
    result = await service(provider, max_attempts=4).plan(plan_args())
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert not provider.outputs
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


@pytest.mark.asyncio
@pytest.mark.parametrize(("repairs", "cap"), [(0, 3), (1, 1)])
async def test_the_profile_repair_count_and_attempt_cap_still_gate_it(
    repairs: int, cap: int
) -> None:
    provider = RecordingProvider([refused_error(RECORD["reply_text"]), repaired_text()])
    await service(provider, repairs=repairs, max_attempts=cap).plan(plan_args())
    assert provider.calls == [PlannerAttemptKind.NORMAL]


@pytest.mark.asyncio
async def test_a_repair_that_is_still_refused_for_another_rule_is_not_trusted() -> None:
    """Validated like a fresh reply: a repaired reply with a broken selector is refused."""

    broken = json.loads(repaired_text())
    broken["source_selectors"][0]["excerpt"] = "không có trong câu"
    provider = RecordingProvider(
        [refused_error(RECORD["reply_text"]), json.dumps(broken, ensure_ascii=False)]
    )
    result = await service(provider).plan(plan_args())
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


def mixed_final_text() -> str:
    """The capture plus a JSON-escaped lone surrogate: codes ``field_extra`` and a final label."""

    body = json.loads(RECORD["reply_text"])
    body["requirements"][0]["excerpt"] = "chiếc xe máy"
    raw = json.dumps(body, ensure_ascii=False).replace("Không cần làm rõ thêm.", "x\\ud800y")
    assert "\\ud800" in raw
    return raw


@pytest.mark.asyncio
async def test_a_reply_that_also_holds_a_final_code_stays_final_on_the_claude_route() -> None:
    provider = RecordingProvider([refused_error(mixed_final_text()), repaired_text()])
    result = await service(provider).plan(plan_args())
    first = result.ledger.planner_attempts[0]
    assert set(first.schema_error_codes) == {"field_extra", "string_not_unicode"}
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


@pytest.mark.asyncio
async def test_a_reply_that_also_holds_a_final_code_stays_final_on_the_local_route() -> None:
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [mixed_final_text(), repaired_text()])
    result = await service(provider, repairs=0).plan(plan_args())
    first = result.ledger.planner_attempts[0]
    assert set(first.schema_error_codes) == {"field_extra", "string_not_unicode"}
    assert provider.calls == [PlannerAttemptKind.NORMAL]
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW


def test_the_whole_refusal_scope_reads_nothing_back_from_the_refused_reply() -> None:
    assert WHOLE_REFUSAL_SCOPE.whole_reply_refused
    assert WHOLE_REFUSAL_SCOPE.repair_skip_reason is None
    assert WHOLE_REFUSAL_SCOPE.repair_evidence == "absent"
    assert not WHOLE_REFUSAL_SCOPE.declared and not WHOLE_REFUSAL_SCOPE.selectors.selectors
    assert repair_supplied_negative_targets(WHOLE_REFUSAL_SCOPE, ()) == {}
    # Every other unreadable scope keeps its skip: only the selector skip of an extra-key
    # refusal is lifted (the n7fx988 residual), never the decision-795 negative skip.
    assert UNSAFE_NEGATIVE_SCOPE.repair_skip_reason is not None
    assert UNREADABLE_REPAIR_SCOPE.repair_skip_reason is not None
    assert UNSAFE_SELECTOR_SCOPE.repair_skip_reason == SELECTOR_REPAIR_SKIPPED


@pytest.mark.asyncio
async def test_a_generation_reply_with_an_extra_key_is_repaired_once_too() -> None:
    """The same gate on the readable-baseline path (no selectors, not an edit)."""

    text = planner_reply(**{PRIVATE: "x"})
    provider = RecordingProvider([refused_error(text), valid_payload()])
    result = await generation_service(provider).plan(invocation(allow_cloud=True))
    assert provider.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert is_trusted_generation_ledger(result.ledger)
    shown = json.loads(provider.prompts[1].user_text)
    assert shown["schema_validation_codes"] == ["field_extra"]
    assert shown["schema_validation_problems"] == [
        "requirements[1]: has a key the output schema does not define; delete every such key"
    ]
    assert PRIVATE not in provider.prompts[1].system_text + "".join(
        shown["schema_validation_problems"]
    )


# Class sweep: every refusal code is either repairable or final, exactly once.


def test_the_only_codes_that_change_class_are_the_extra_key() -> None:
    """Scope of decision 988: ``field_extra`` moved; no other label did."""

    assert "field_extra" in REPAIRABLE_SCHEMA_CODES
    assert "field_extra" not in FINAL_SCHEMA_CODES
    assert set(get_args(PlannerSchemaCode)) == REPAIRABLE_SCHEMA_CODES | FINAL_SCHEMA_CODES
    assert not REPAIRABLE_SCHEMA_CODES & FINAL_SCHEMA_CODES
    for code in ("item_non_object", "string_not_unicode", "binding_version", "other_validation"):
        assert code in FINAL_SCHEMA_CODES
        assert not planner_refusal_repairable("payload_validation", (code,))
    assert not planner_refusal_repairable(
        "payload_validation", ("field_extra", "string_not_unicode")
    )
    assert planner_refusal_repairable("payload_validation", ("field_extra", "field_missing"))
    assert not planner_refusal_repairable("json_structure", ())
