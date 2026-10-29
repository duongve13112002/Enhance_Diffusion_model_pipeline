"""T-PLANNER-OBS: the job's cause names the attempt that decided it (smoke 517 Diagnosis 2).

Invariant: ``untrusted_reason`` and ``untrusted_cause`` come from the last recorded attempt when
that attempt is an escalation (or a primary Claude attempt) and the ledger standing behind it is
another author's. The standing ledger's own reason is reported apart under ``standing_ledger``,
so one attempt's code is never shown as another's (PM-1.1 to 1.8, Gap 1).

Gap 1 resolution: the planner service returns the local ledger, rebound to every attempt, when an
escalation fails (``requirement_planner.py`` final review ledger). Claude's diagnostics are not
copied onto it; the attribution reads the deciding attempt's own detail instead.

CPU only; every provider is a scripted in-process double.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from image_correction.generation_planning import is_trusted_generation_ledger, planner_evidence
from image_correction.planner_attribution import (
    LEDGER_CAUSE_TABLE,
    attempt_label,
    attribute_ledger,
    summarize_attributions,
)
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.requirement_ledger import (
    BLOCKING_PLANNER_ISSUES,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    RequirementPlannerPayload,
    analyse_planner_reply,
)
from image_correction.requirement_planner import PlannerProviderKind, merged_review_ledger
from tests.unit.claude_fixtures import message
from tests.unit.test_claude_escalation import PLAN_JOB, dropped_negation_payload, plain
from tests.unit.test_haiku_escalation import (
    MISSING_COUNT,
    RETYPED_NEGATIVE,
    plan,
    repair_controller,
    reserve,
)
from tests.unit.test_planner_attribution_precedence import _short_service, _SlowRepairEscalation
from tests.unit.test_requirement_planner import ScriptedProvider, valid_payload

CATCH_ALL = valid_payload(complete=False)
# An excerpt the prompt does not contain: the segment is left uncovered (a different blocking code).
UNCOVERED = valid_payload(bad_source=True)

RECORD_KEYS = {
    "planner_provider",
    "attempt_sequence",
    "untrusted_reason",
    "untrusted_cause",
    "deciding_attempt",
    "deciding_scope",
    "deciding_provider",
    "standing_ledger",
}


def record_of(result: Any) -> dict[str, Any]:
    record: dict[str, Any] = planner_evidence(result.ledger)["attribution"]
    return record


@pytest.mark.asyncio
async def test_a_failed_escalation_is_reported_as_the_escalations_cause(tmp_path: Path) -> None:
    """The smoke 517 shape: the 2B fails on a catch-all, Haiku fails on another blocking code."""

    controller, _, _ = repair_controller(tmp_path, message(UNCOVERED), repair_attempts=0)
    result, _ = await plan(controller, [CATCH_ALL, CATCH_ALL])
    evidence = planner_evidence(result.ledger)
    record = evidence["attribution"]
    assert set(record) == RECORD_KEYS
    assert record["attempt_sequence"] == [
        "local:normal:incomplete_coverage",
        "local:repair:incomplete_coverage",
        "escalation:fallback:incomplete_coverage",
    ]
    # The job's cause is the escalation's, from its own detail ...
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (
        "planner_segment_uncovered",
        "model",
    )
    assert (record["deciding_attempt"], record["deciding_scope"]) == (2, "escalation")
    assert (
        record["deciding_provider"]
        == result.ledger.planner_attempts[2].provider_id
        != (result.ledger.planner_attempts[0].provider_id)
    )
    # ... and the 2B's code is kept, apart, with its own provenance.
    assert record["standing_ledger"] == {
        "provider": "local",
        "reason": "planner_segment_not_atomic",
        "cause": "model",
    }
    assert [item["label"] for item in evidence["attempts"]] == ["first", "repair", "escalation"]
    claude = evidence["attempts"][2]["detail"]
    assert "segment_uncovered" in [item["code"] for item in claude["issues"]]
    assert not is_trusted_generation_ledger(result.ledger)


@pytest.mark.asyncio
async def test_the_escalation_repair_replaces_the_fallback_reason(tmp_path: Path) -> None:
    controller, _, _ = repair_controller(tmp_path, message(UNCOVERED), message(CATCH_ALL))
    result, _ = await plan(controller, [CATCH_ALL, CATCH_ALL])
    record = record_of(result)
    attempts = result.ledger.planner_attempts
    assert [item.attempt for item in attempts][-2:] == [
        PlannerAttemptKind.FALLBACK,
        PlannerAttemptKind.REPAIR,
    ]
    assert (record["untrusted_reason"], record["deciding_attempt"]) == (
        "planner_segment_not_atomic",
        3,
    )
    assert [item["label"] for item in planner_evidence(result.ledger)["attempts"]][-2:] == [
        "escalation",
        "escalation_repair",
    ]


@pytest.mark.asyncio
async def test_an_escalation_with_untrusted_coverage_is_attributed_to_claude(
    tmp_path: Path,
) -> None:
    controller, _, _ = repair_controller(tmp_path, message(MISSING_COUNT), repair_attempts=0)
    result, _ = await plan(controller, [CATCH_ALL, CATCH_ALL])
    record = record_of(result)
    assert record["planner_provider"] == "claude_haiku"
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (
        "coverage_not_trusted",
        "model",
    )
    assert (record["deciding_attempt"], record["deciding_scope"]) == (2, "escalation")
    assert record["standing_ledger"] is None


@pytest.mark.asyncio
async def test_a_budget_refusal_keeps_the_standing_local_reason(tmp_path: Path) -> None:
    controller, store, _ = repair_controller(tmp_path, message(valid_payload()))
    for index in range(3):
        reserve(store, f"spent-{index}", job=PLAN_JOB)
    result, _ = await plan(controller, [dropped_negation_payload(), dropped_negation_payload()])
    record = record_of(result)
    assert record["untrusted_reason"] == "escalation_budget_exhausted"
    assert record["untrusted_cause"] == "prompt_or_system"
    assert record["standing_ledger"] == {
        "provider": "local",
        "reason": "coverage_not_trusted",
        "cause": "model",
    }
    last = planner_evidence(result.ledger)["attempts"][-1]
    assert last["outcome"] == "rate_limited" and "detail" not in last
    assert last["escalation_failure_code"] == "budget_exhausted"


@pytest.mark.asyncio
async def test_a_repair_that_drops_a_requirement_decides_with_its_own_code(tmp_path: Path) -> None:
    controller, _, _ = repair_controller(
        tmp_path, message(MISSING_COUNT), message(RETYPED_NEGATIVE)
    )
    result, _ = await plan(controller)
    record = record_of(result)
    assert record["untrusted_reason"] == "planner_repair_dropped_requirement"
    assert record["untrusted_cause"] == "model"
    assert (record["deciding_attempt"], record["deciding_scope"]) == (3, "escalation")


@pytest.mark.asyncio
async def test_local_only_failure_has_no_standing_ledger() -> None:
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [CATCH_ALL, CATCH_ALL])
    from tests.unit.test_claude_escalation import planner_service

    result = await planner_service(None, qwen).plan(plain())
    record = record_of(result)
    assert (record["deciding_scope"], record["deciding_attempt"]) == ("local", 1)
    assert record["standing_ledger"] is None
    assert record["untrusted_reason"] == "planner_segment_not_atomic"


def envelope_of(raw: str) -> Any:
    return build_prompt_envelope(
        prompt_id="original_prompt",
        role=PromptRole.ORIGINAL,
        raw_content=raw,
        declared_format=PromptFormat.NATURAL_LANGUAGE,
    )


def test_a_primary_arm_attempt_is_the_first_one_and_has_no_standing_ledger() -> None:
    """PM-1.4: the Haiku primary route has no local attempt before its call."""

    original = envelope_of("A red fox with exactly two tails and no hat.")
    payload = RequirementPlannerPayload.model_validate(json.loads(CATCH_ALL))
    analysis = analyse_planner_reply(original, payload, max_atomic_excerpt_units=4)
    attempt = PlannerAttemptEvidence(
        provider_id="claude-api",
        model_id="claude-haiku-5-5",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=analysis.outcome,
        escalation_trigger="primary_vlm_route",
        **analysis.evidence_fields(),
    )
    assert attempt_label(attempt) == "first"
    ledger = merged_review_ledger(
        original,
        None,
        attempts=(attempt,),
        code="trusted_ledger_incomplete",
        max_atomic_excerpt_units=4,
    )
    record = attribute_ledger(ledger, trusted=False).as_record()
    assert record["untrusted_reason"] == "planner_segment_not_atomic"
    assert record["standing_ledger"] is None
    assert (record["deciding_attempt"], record["deciding_scope"]) == (0, "escalation")


@pytest.mark.parametrize("code", sorted(BLOCKING_PLANNER_ISSUES))
def test_every_blocking_issue_code_has_a_model_cause_in_the_table(code: str) -> None:
    assert LEDGER_CAUSE_TABLE[f"planner_{code}"] == "model"


def test_the_new_keys_do_not_disturb_the_summary() -> None:
    rows = [
        {
            "planner_provider": "local",
            "untrusted_reason": "planner_segment_uncovered",
            "untrusted_cause": "model",
            "deciding_attempt": 2,
            "standing_ledger": {"provider": "local", "reason": "x", "cause": "model"},
        },
        None,
    ]
    summary = summarize_attributions(rows)
    assert summary["jobs_total"] == 2 and summary["untrusted_by_cause"]["model"] == 1


@pytest.mark.asyncio
async def test_a_deadline_keeps_every_completed_attempt_with_its_detail(tmp_path: Path) -> None:
    controller, _, _ = repair_controller(tmp_path, message(CATCH_ALL))
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [CATCH_ALL, CATCH_ALL])
    service = _short_service(qwen, escalation=_SlowRepairEscalation(controller))
    result = await service.plan(plain())
    parsed = [a for a in result.ledger.planner_attempts if a.outcome.value == "incomplete_coverage"]
    assert len(parsed) >= 2 and all(a.detail is not None for a in parsed)
    assert planner_evidence(result.ledger)["attribution"]["deciding_attempt"] == (
        len(result.ledger.planner_attempts) - 1
    )


@pytest.mark.asyncio
async def test_concurrent_plans_keep_separate_attempts(tmp_path: Path) -> None:
    from tests.unit.test_claude_escalation import planner_service

    async def one(outputs: list[str]) -> Any:
        return await planner_service(
            None, ScriptedProvider(PlannerProviderKind.LOCAL, outputs)
        ).plan(plain())

    first, second = await asyncio.gather(one([CATCH_ALL, CATCH_ALL]), one([valid_payload()]))
    assert len(first.ledger.planner_attempts) == 2 and len(second.ledger.planner_attempts) == 1
    assert record_of(first)["untrusted_reason"] == "planner_segment_not_atomic"
    assert second.ledger.planner_attempts[0].detail is not None
    assert is_trusted_generation_ledger(second.ledger)
