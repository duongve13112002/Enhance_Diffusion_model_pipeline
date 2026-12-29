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
from tests.unit.test_claude_escalation import plain, planner_service
from tests.unit.test_planner_attribution_precedence import _short_service, _SlowSecondCall
from tests.unit.test_requirement_planner import ScriptedProvider, valid_payload
from tests.unit.test_typed_negative_scope import bind, dependent, entity, reply

# Explicit synthetic model declarations isolate two different refusal causes.
_non_atomic = json.loads(valid_payload(complete=False))
_non_atomic["coverage_complete"] = True
_non_atomic["non_visual"] = [{"segment": 0, "excerpt": "A"}]
CATCH_ALL = json.dumps(_non_atomic)
_uncovered = json.loads(valid_payload())
_uncovered["coverage_complete"] = False
UNCOVERED = json.dumps(_uncovered)
_retyped = json.loads(valid_payload())
_retyped["coverage_complete"] = True
# Retype the count and preserve the first reply's typed exclusion. The requirement hold decides.
_retyped["requirements"][2]["kind"] = "attribute"
REPAIRED_RETYPE = json.dumps(_retyped)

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
async def test_the_last_local_attempt_decides_and_no_second_provider_is_named() -> None:
    """Two catch-all replies from the one bound backend: its own detail decides the cause."""

    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [CATCH_ALL, UNCOVERED])
    result = await planner_service(None, qwen).plan(plain())
    evidence = planner_evidence(result.ledger)
    record = evidence["attribution"]
    assert set(record) == RECORD_KEYS
    assert record["attempt_sequence"] == [
        "local:normal:incomplete_coverage",
        "local:repair:incomplete_coverage",
    ]
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (
        "planner_segment_uncovered",
        "model",
    )
    assert (record["deciding_attempt"], record["deciding_scope"]) == (1, "local")
    assert record["standing_ledger"] is None
    assert {item.provider_id for item in result.ledger.planner_attempts} == {
        result.ledger.planner_attempts[0].provider_id
    }
    assert [item["label"] for item in evidence["attempts"]] == ["first", "repair"]
    assert not is_trusted_generation_ledger(result.ledger)


@pytest.mark.asyncio
async def test_a_repair_that_drops_a_requirement_decides_with_its_own_code() -> None:
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [UNCOVERED, REPAIRED_RETYPE])
    result = await planner_service(None, qwen).plan(plain())
    record = record_of(result)
    assert record["untrusted_reason"] == "planner_repair_dropped_requirement"
    assert record["untrusted_cause"] == "model"
    assert (record["deciding_attempt"], record["deciding_scope"]) == (1, "local")


@pytest.mark.asyncio
async def test_local_only_failure_has_no_standing_ledger() -> None:
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [CATCH_ALL, CATCH_ALL])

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
    analysis = analyse_planner_reply(original, payload)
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
    )
    record = attribute_ledger(ledger, trusted=False).as_record()
    assert record["untrusted_reason"] == "planner_segment_not_atomic"
    assert record["standing_ledger"] is None
    assert (record["deciding_attempt"], record["deciding_scope"]) == (0, "escalation")


@pytest.mark.parametrize("code", sorted(BLOCKING_PLANNER_ISSUES))
def test_every_blocking_issue_code_has_a_cause_in_the_table(code: str) -> None:
    # Not every planner prompt states each scope form's rule, so that code blames nobody.
    expected = "unclassified" if code == "binding_negative_scope" else "model"
    assert LEDGER_CAUSE_TABLE[f"planner_{code}"] == expected


@pytest.mark.parametrize(
    ("prompt", "rows", "code", "cause"),
    [
        (
            "no cats or dogs",
            [entity("cats"), entity("dogs"), dependent("no cats or dogs", "negative", 0, 0)],
            "planner_binding_negative_scope",
            "unclassified",
        ),
        (
            "cat no hat",
            [entity("cat"), dependent("no hat", "negative", 0, 0)],
            "planner_binding_negative_target_span",
            "model",
        ),
    ],
)
def test_a_typed_negative_binding_failure_is_attributed(prompt, rows, code, cause):
    ledger = bind(prompt, reply(*rows))
    assert code in {item.code for item in ledger.diagnostics}
    attribution = attribute_ledger(ledger, trusted=False)
    assert attribution.reason_code == code
    assert attribution.cause == cause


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
async def test_a_deadline_keeps_every_completed_attempt_with_its_detail() -> None:
    qwen = _SlowSecondCall(PlannerProviderKind.LOCAL, [CATCH_ALL])
    result = await _short_service(qwen).plan(plain())
    parsed = [a for a in result.ledger.planner_attempts if a.outcome.value == "incomplete_coverage"]
    assert len(parsed) == 1 and all(a.detail is not None for a in parsed)
    assert planner_evidence(result.ledger)["attribution"]["deciding_attempt"] == (
        len(result.ledger.planner_attempts) - 1
    )


@pytest.mark.asyncio
async def test_concurrent_plans_keep_separate_attempts() -> None:

    async def one(outputs: list[str]) -> Any:
        return await planner_service(
            None, ScriptedProvider(PlannerProviderKind.LOCAL, outputs)
        ).plan(plain())

    first, second = await asyncio.gather(one([CATCH_ALL, CATCH_ALL]), one([valid_payload()]))
    assert len(first.ledger.planner_attempts) == 2 and len(second.ledger.planner_attempts) == 1
    assert record_of(first)["untrusted_reason"] == "planner_segment_not_atomic"
    assert second.ledger.planner_attempts[0].detail is not None
    assert is_trusted_generation_ledger(second.ledger)
