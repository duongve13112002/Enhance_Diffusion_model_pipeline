"""T-PLANNER-OBS fix 1: the standing ledger is the producing local attempt's, on every route.

Invariant: ``standing_ledger`` reports the provider and the reason of the local attempt that
produced the standing ledger, read from that attempt's own detail when the returned ledger holds
none of its findings. Two returned shapes exist: the planner service returns the local ledger
(its diagnostics are the 2B's), the merged route returns a review ledger (structured base plus the
wrapper marker). The provider is bound to the attempt, never to the returned ledger's authors, so
a ledger without requirements (or a Haiku-authored one) cannot relabel it.

Sibling routes covered here or beside it: planner service 2B then Haiku (``..._deciding``),
Haiku primary (no standing ledger, ``..._deciding``), budget refusal (``..._deciding``), merged
route 2B then Haiku, merged route 2B then a Haiku refusal, merged route 2B schema failure,
zero-requirement standing ledger, and an escalated ledger authored by the deciding attempt.

CPU only; every provider is a scripted in-process double.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.planner_attribution import LEDGER_CAUSE_TABLE, attribute_ledger
from image_correction.prompts import PromptEnvelope
from image_correction.requirement_ledger import (
    LedgerDiagnostic,
    LedgerStatus,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerDetailTruncation,
    PlannerEscalationFailureCode,
    PlannerQwenFailureCode,
    RequirementLedger,
    RequirementPlannerPayload,
    analyse_planner_reply,
)
from image_correction.requirement_planner import merged_review_ledger
from tests.unit.claude_fixtures import message
from tests.unit.test_claude_escalation import PLAN_JOB, dropped_negation_payload
from tests.unit.test_haiku_escalation import plan, repair_controller, reserve
from tests.unit.test_planner_attribution_deciding import (
    CATCH_ALL,
    UNCOVERED,
    envelope_of,
)
from tests.unit.test_requirement_planner import valid_payload

RAW = "A red fox with exactly two tails and no hat."
LOCAL_ID = "qwen-local"
CLAUDE_ID = "claude-api"
UNITS = 4


@pytest.mark.parametrize("missing", ["omitted_items", "omitted_issues", "omitted_uncovered"])
def test_a_truncation_record_refuses_a_missing_count(missing: str) -> None:
    """F1: the three counts are required (a missing field is refused, never defaulted to 0)."""

    counts = {"omitted_items": 1, "omitted_issues": 1, "omitted_uncovered": 1}
    PlannerDetailTruncation.model_validate(counts)
    del counts[missing]
    with pytest.raises(ValidationError):
        PlannerDetailTruncation.model_validate(counts)


def payload(*excerpts: str) -> RequirementPlannerPayload:
    return RequirementPlannerPayload.model_validate(
        {
            "contract_version": "3",
            "stage": "requirement_planning",
            "requirements": [
                {"segment": 0, "kind": "entity", "excerpt": item} for item in excerpts
            ],
        }
    )


def analysed(
    original: PromptEnvelope,
    provider: str,
    kind: PlannerAttemptKind,
    reply: RequirementPlannerPayload,
    *,
    trigger: str | None = None,
) -> PlannerAttemptEvidence:
    analysis = analyse_planner_reply(original, reply, max_atomic_excerpt_units=UNITS)
    return PlannerAttemptEvidence(
        provider_id=provider,
        model_id="m",
        attempt=kind,
        outcome=analysis.outcome,
        escalation_trigger=trigger,  # type: ignore[arg-type]
        **analysis.evidence_fields(),
    )


def merged_ledger(original: PromptEnvelope, *attempts: PlannerAttemptEvidence) -> RequirementLedger:
    """The ledger the merged service returns, exactly as ``_outcome`` builds it (no standing)."""

    return merged_review_ledger(
        original,
        None,
        attempts=attempts,
        code="merged_vlm_unavailable",
        max_atomic_excerpt_units=UNITS,
    )


def local_catch_all(original: PromptEnvelope) -> PlannerAttemptEvidence:
    return analysed(original, LOCAL_ID, PlannerAttemptKind.NORMAL, payload(RAW))


def haiku_uncovered(original: PromptEnvelope) -> PlannerAttemptEvidence:
    return analysed(
        original,
        CLAUDE_ID,
        PlannerAttemptKind.FALLBACK,
        payload("zzz not there"),
        trigger="per_request",
    )


def test_merged_route_2b_then_haiku_reports_the_2bs_own_reason_as_standing() -> None:
    original = envelope_of(RAW)
    local, cloud = local_catch_all(original), haiku_uncovered(original)
    # Preconditions: two different blocking codes, one per attempt.
    assert local.detail is not None and cloud.detail is not None
    assert [i.code for i in local.detail.issues if i.blocking] == ["segment_not_atomic"]
    assert [i.code for i in cloud.detail.issues if i.blocking] == ["segment_uncovered"]
    record = attribute_ledger(merged_ledger(original, local, cloud), trusted=False).as_record()
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (
        "planner_segment_uncovered",
        "model",
    )
    assert (record["deciding_attempt"], record["deciding_scope"]) == (1, "escalation")
    assert record["standing_ledger"] == {
        "provider": "local",
        "reason": "planner_segment_not_atomic",
        "cause": "model",
    }


def test_the_standing_reason_is_the_last_local_attempts_not_the_first() -> None:
    """Re-review P3-a (mutant L0): 2B normal and 2B repair name different blocking codes."""

    original = envelope_of(RAW)
    first = local_catch_all(original)
    repair = analysed(original, LOCAL_ID, PlannerAttemptKind.REPAIR, payload("zzz not there"))
    assert first.detail is not None and repair.detail is not None
    assert [i.code for i in first.detail.issues if i.blocking] == ["segment_not_atomic"]
    assert [i.code for i in repair.detail.issues if i.blocking] == ["segment_uncovered"]
    refusal = PlannerAttemptEvidence(
        provider_id=CLAUDE_ID,
        model_id="m",
        attempt=PlannerAttemptKind.FALLBACK,
        outcome=PlannerAttemptOutcome.RATE_LIMITED,
        escalation_trigger="per_request",
        escalation_failure_code=PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
    )
    ledger = merged_ledger(original, first, repair, refusal)
    record = attribute_ledger(ledger, trusted=False).as_record()
    assert record["untrusted_reason"] == "escalation_budget_exhausted"
    assert record["standing_ledger"] == {
        "provider": "local",
        "reason": "planner_segment_uncovered",
        "cause": "model",
    }


def test_merged_route_local_attempt_with_a_blocking_detail_decides_with_its_code() -> None:
    """Re-review P3-b: a 2B-only merged failure is the model's, not ``unclassified``."""

    original = envelope_of(RAW)
    local = local_catch_all(original)
    record = attribute_ledger(merged_ledger(original, local), trusted=False).as_record()
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (
        "planner_segment_not_atomic",
        "model",
    )
    assert (record["deciding_attempt"], record["deciding_scope"]) == (0, "local")
    assert record["standing_ledger"] is None
    assert record["planner_provider"] == "local"


def test_the_last_local_attempt_decides_on_the_merged_route() -> None:
    original = envelope_of(RAW)
    first = local_catch_all(original)
    repair = analysed(original, LOCAL_ID, PlannerAttemptKind.REPAIR, payload("zzz not there"))
    record = attribute_ledger(merged_ledger(original, first, repair), trusted=False).as_record()
    assert record["untrusted_reason"] == "planner_segment_uncovered"
    assert record["deciding_attempt"] == 1


LOCAL_FAILURES: list[tuple[str, dict[str, Any]]] = [
    ("local_schema_failure", {"outcome": PlannerAttemptOutcome.SCHEMA_FAILURE}),
    (
        "local_domain_failure",
        {
            "outcome": PlannerAttemptOutcome.DOMAIN_FAILURE,
            "no_detail_reason": "identity_mismatch",
        },
    ),
    ("local_response_failure", {"outcome": PlannerAttemptOutcome.RESPONSE_FAILURE}),
    (
        "local_service_unavailable",
        {
            "outcome": PlannerAttemptOutcome.RESPONSE_FAILURE,
            "qwen_failure_code": PlannerQwenFailureCode.SERVICE_UNAVAILABLE,
        },
    ),
    (
        "local_truncated_response",
        {
            "outcome": PlannerAttemptOutcome.RESPONSE_FAILURE,
            "qwen_failure_code": PlannerQwenFailureCode.TRUNCATED_RESPONSE,
        },
    ),
    ("local_provider_failure", {"outcome": PlannerAttemptOutcome.PROVIDER_FAILURE}),
    ("local_deadline_exceeded", {"outcome": PlannerAttemptOutcome.DEADLINE_EXCEEDED}),
    ("local_rate_limited", {"outcome": PlannerAttemptOutcome.RATE_LIMITED}),
    ("local_safety_blocked", {"outcome": PlannerAttemptOutcome.SAFETY_BLOCKED}),
    # A stored attempt of the pre-detail shape: incomplete, with no detail to read.
    ("local_incomplete_coverage", {"outcome": PlannerAttemptOutcome.INCOMPLETE_COVERAGE}),
]


@pytest.mark.parametrize(
    ("expected", "fields"), LOCAL_FAILURES, ids=[row[0] for row in LOCAL_FAILURES]
)
def test_merged_route_local_failure_reads_like_the_standalone_route(
    expected: str, fields: dict[str, Any]
) -> None:
    """PM round 3 (pre-mortem 1.5): the same local failure, the same code and cause.

    The standalone reference is the same attempts behind the planner service's wrapper marker
    (``trusted_ledger_incomplete``), which never shows as a reason.
    """

    original = envelope_of(RAW)
    failed = PlannerAttemptEvidence(
        provider_id=LOCAL_ID, model_id="m", attempt=PlannerAttemptKind.NORMAL, **fields
    )
    merged = attribute_ledger(merged_ledger(original, failed), trusted=False).as_record()
    standalone_ledger = merged_review_ledger(
        original,
        None,
        attempts=(failed,),
        code="trusted_ledger_incomplete",
        max_atomic_excerpt_units=UNITS,
    )
    standalone = attribute_ledger(standalone_ledger, trusted=False).as_record()
    assert standalone["untrusted_reason"] == expected
    for key in ("untrusted_reason", "untrusted_cause", "deciding_scope", "standing_ledger"):
        assert merged[key] == standalone[key], key
    assert merged["untrusted_cause"] == LEDGER_CAUSE_TABLE[expected]
    if expected in {"local_schema_failure", "local_domain_failure"}:
        assert merged["untrusted_cause"] == "model"


def test_the_merged_marker_stays_the_reason_with_no_local_attempt() -> None:
    original = envelope_of(RAW)
    record = attribute_ledger(merged_ledger(original), trusted=False).as_record()
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (
        "merged_vlm_unavailable",
        "prompt_or_system",
    )
    assert record["deciding_attempt"] is None


def test_the_merged_marker_stays_the_reason_when_an_escalation_left_no_blocking_code() -> None:
    """Only a local attempt is read through the marker: an escalation keeps the marker."""

    original = envelope_of(RAW)
    escalation = PlannerAttemptEvidence(
        provider_id=CLAUDE_ID,
        model_id="m",
        attempt=PlannerAttemptKind.FALLBACK,
        outcome=PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
        escalation_trigger="per_request",
        no_detail_reason="provider_reported",
    )
    record = attribute_ledger(
        merged_ledger(original, local_catch_all(original), escalation), trusted=False
    ).as_record()
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (
        "merged_vlm_unavailable",
        "prompt_or_system",
    )


def test_the_merged_marker_stays_the_reason_when_the_local_attempt_succeeded() -> None:
    original = envelope_of(RAW)
    succeeded = PlannerAttemptEvidence(
        provider_id=LOCAL_ID,
        model_id="m",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SUCCEEDED,
        no_detail_reason="no_plan_requested",
    )
    record = attribute_ledger(merged_ledger(original, succeeded), trusted=False).as_record()
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (
        "merged_vlm_unavailable",
        "prompt_or_system",
    )
    assert record["standing_ledger"] is None


def test_the_merged_review_marker_is_the_services_wire_name_and_is_in_the_table() -> None:
    from image_correction.merged_vlm_service import MERGED_VLM_UNAVAILABLE
    from image_correction.planner_attribution import (
        LEDGER_CAUSE_TABLE,
        MERGED_REVIEW_DIAGNOSTIC,
    )

    assert MERGED_REVIEW_DIAGNOSTIC == MERGED_VLM_UNAVAILABLE
    assert LEDGER_CAUSE_TABLE[MERGED_VLM_UNAVAILABLE] == "prompt_or_system"


def test_the_attribution_never_changes_the_trust_of_a_merged_ledger() -> None:
    original = envelope_of(RAW)
    ledger = merged_ledger(original, local_catch_all(original))
    assert ledger.status is LedgerStatus.NEEDS_REVIEW
    assert attribute_ledger(ledger, trusted=True).as_record()["untrusted_reason"] is None


def test_merged_route_haiku_refusal_keeps_the_2bs_own_reason_as_standing() -> None:
    original = envelope_of(RAW)
    refusal = PlannerAttemptEvidence(
        provider_id=CLAUDE_ID,
        model_id="m",
        attempt=PlannerAttemptKind.FALLBACK,
        outcome=PlannerAttemptOutcome.RATE_LIMITED,
        escalation_trigger="per_request",
        escalation_failure_code=PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
    )
    ledger = merged_ledger(original, local_catch_all(original), refusal)
    record = attribute_ledger(ledger, trusted=False).as_record()
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (
        "escalation_budget_exhausted",
        "prompt_or_system",
    )
    assert record["standing_ledger"] == {
        "provider": "local",
        "reason": "planner_segment_not_atomic",
        "cause": "model",
    }


def test_merged_route_2b_failure_without_detail_keeps_its_attempt_code_as_standing() -> None:
    original = envelope_of(RAW)
    failed = PlannerAttemptEvidence(
        provider_id=LOCAL_ID,
        model_id="m",
        attempt=PlannerAttemptKind.NORMAL,
        outcome=PlannerAttemptOutcome.SCHEMA_FAILURE,
    )
    record = attribute_ledger(
        merged_ledger(original, failed, haiku_uncovered(original)), trusted=False
    ).as_record()
    assert record["untrusted_reason"] == "planner_segment_uncovered"
    assert record["standing_ledger"] == {
        "provider": "local",
        "reason": "local_schema_failure",
        "cause": "model",
    }


def test_a_review_ledger_without_requirements_keeps_the_local_standing_provider() -> None:
    """Gemini finding 2: no fallback to the terminal Claude attempt without requirements."""

    original = envelope_of(RAW)
    ledger = merged_ledger(original, local_catch_all(original), haiku_uncovered(original))
    assert ledger.requirements == ()
    record = attribute_ledger(ledger, trusted=False).as_record()
    # The ledger-level label falls back to the last ledger-bearing attempt (Haiku) ...
    assert record["planner_provider"] == "claude_haiku"
    # ... which must not leak into the standing record.
    assert record["standing_ledger"]["provider"] == "local"


@pytest.mark.asyncio
async def test_a_service_ledger_without_requirements_keeps_the_local_standing_provider(
    tmp_path: Path,
) -> None:
    controller, _, _ = repair_controller(tmp_path, message(UNCOVERED), repair_attempts=0)
    result, _ = await plan(controller, [CATCH_ALL, CATCH_ALL])
    assert result.ledger.requirements
    emptied = result.ledger.model_copy(update={"requirements": ()})
    record = attribute_ledger(emptied, trusted=False).as_record()
    assert record["planner_provider"] == "claude_haiku"
    assert record["untrusted_reason"] == "planner_segment_uncovered"
    assert record["standing_ledger"] == {
        "provider": "local",
        "reason": "planner_segment_not_atomic",
        "cause": "model",
    }
    # The same attempts with the requirements back: the service route is unchanged.
    assert (
        attribute_ledger(result.ledger, trusted=False).as_record()["standing_ledger"]
        == (record["standing_ledger"])
    )


@pytest.mark.asyncio
async def test_a_complete_standing_ledger_keeps_its_coverage_reason_without_requirements(
    tmp_path: Path,
) -> None:
    """The budget-refusal shape (a complete, untrusted local ledger) with no authors to compare."""

    controller, store, _ = repair_controller(tmp_path, message(valid_payload()))
    for index in range(3):
        reserve(store, f"spent-{index}", job=PLAN_JOB)
    result, _ = await plan(controller, [dropped_negation_payload(), dropped_negation_payload()])
    assert result.ledger.status is LedgerStatus.COMPLETE
    emptied = result.ledger.model_copy(update={"requirements": ()})
    record = attribute_ledger(emptied, trusted=False).as_record()
    assert record["untrusted_reason"] == "escalation_budget_exhausted"
    assert record["standing_ledger"] == {
        "provider": "local",
        "reason": "coverage_not_trusted",
        "cause": "model",
    }


@pytest.mark.asyncio
async def test_diagnostics_decide_when_the_escalation_authored_the_returned_ledger(
    tmp_path: Path,
) -> None:
    """F5: the blocking-code reading applies only to a ledger the deciding attempt did not author.

    The 2B returns no parseable reply, so Haiku's own incomplete ledger is the one returned; a
    diagnostic that ledger carries (here the repair-dropped marker, which no blocking issue names)
    decides, not the attempt's first blocking code.
    """

    controller, _, _ = repair_controller(tmp_path, message(CATCH_ALL), repair_attempts=0)
    result, _ = await plan(controller)
    last = result.ledger.planner_attempts[-1]
    assert last.outcome is PlannerAttemptOutcome.INCOMPLETE_COVERAGE
    assert last.detail is not None and last.detail.blocking_issue_count > 0
    assert {item.source.provider_id for item in result.ledger.requirements} == {last.provider_id}
    plain_record = attribute_ledger(result.ledger, trusted=False).as_record()
    assert plain_record["untrusted_reason"] == "planner_segment_not_atomic"
    assert plain_record["standing_ledger"] is None
    marked = result.ledger.model_copy(
        update={
            "diagnostics": (
                LedgerDiagnostic(code="planner_repair_dropped_requirement", message="m"),
                *result.ledger.diagnostics,
            )
        }
    )
    record: dict[str, Any] = attribute_ledger(marked, trusted=False).as_record()
    assert record["untrusted_reason"] == "planner_repair_dropped_requirement"
    assert record["standing_ledger"] is None
