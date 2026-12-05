"""R3-HAIKU-ESCALATION (decisions 293, 294, 296): repair, budgets, attribution and profiles.

Fail-closed invariant: an escalated planner ledger is trusted only if it is COMPLETE with
trusted coverage and, when it came from a repair, it keeps every obligation of the reply it
repaired. Every Claude call is admitted through the controller (request ``allow_cloud``,
profile switches, per-job cap, per-key day budget); every other path ends untrusted with a
closed reason code and never raises out of the stage. An unknown reason code is
``unclassified``, never ``model``.

CPU only. Every Claude client is a labelled in-process double (``ScriptedClaude``) and every
local planner is a scripted double; no network, credential or provider call happens.
"""

from __future__ import annotations

import copy
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.claude_call_ledger import ClaudeBudgetExhaustedError, ClaudeCallLedger
from image_correction.claude_escalation import ClaudeEscalationController
from image_correction.claude_settings import ClaudeSettings
from image_correction.config import RuntimeSettings, load_runtime_settings
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    GenerationPipelineError,
    GenerationSubmission,
    PlanOutcome,
)
from image_correction.generation_planning import is_trusted_generation_ledger, planner_evidence
from image_correction.planner_attribution import (
    COVERAGE_NOT_TRUSTED_CODE,
    LEDGER_CAUSE_TABLE,
    LEDGER_CAUSES,
    PLANNER_PROVIDER_LABELS,
    attempt_reason_code,
    attribute_ledger,
    classify_ledger_failure_cause,
    summarize_attributions,
)
from image_correction.requirement_ledger import (
    CoverageVerdict,
    PlannerAttemptEvidence,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
    PlannerQwenFailureCode,
    escalation_failure_code_matches_outcome,
)
from image_correction.requirement_planner import (
    REPAIR_CHANGED_NEGATIVE_SCOPE_CODE,
    REPAIR_DROPPED_REQUIREMENT_CODE,
    PlannerProviderKind,
    PlannerServiceDecision,
)
from tests.unit.claude_fixtures import ROOT, USD_CALL, escalation_budget, message
from tests.unit.generation_acceptance_doubles import tags_ledger
from tests.unit.generation_pipeline_doubles import make_service, pipeline_settings
from tests.unit.test_claude_escalation import (
    PLAN_JOB,
    REQUEST,
    controller_for,
    dropped_negation_payload,
    escalation_raw,
    ledger_at,
    outcomes,
    plain,
    planner_service,
    reserve,
)
from tests.unit.test_generation_pipeline_failures import PAIR, dated, finished, retrieval_setup
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload

GEN_8GB = ("evaluation/r3-gen-8gb.example", "evaluation/r3-gen-8gb-correction.example")
LOCAL_PROVIDER = "qwen-requirement-planner"


@pytest.mark.asyncio
async def test_per_request_repair_preserves_text_lineage_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.unit.edit_model_check_support import ledger_for
    from tests.unit.test_text_binding import (
        DOOR,
        HEAD,
        NO_ENTITY,
        SIGN,
        TEXT,
        entry,
        reply_json,
        stray,
    )

    first = reply_json(
        [*HEAD, stray("ĐANG MỞ", "identity", TEXT, depends_on=NO_ENTITY)], complete=False
    )
    repair = reply_json([*HEAD, entry("OPEN NOW", "identity", TEXT, depends_on=NO_ENTITY), DOOR])
    controller, _, factory = repair_controller(
        tmp_path, message(json.dumps(first)), message(json.dumps(repair))
    )
    provider = ScriptedProvider(PlannerProviderKind.LOCAL, [])
    service = planner_service(controller, provider)
    original_attempt = service._attempt
    local = ledger_for("fox", [("fox", "entity")]).model_copy(
        update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW}
    )

    async def attempt(**kwargs: Any) -> Any:
        # Only the standing local result is doubled. Claude repair uses the real hold path.
        if kwargs["provider"] is provider:
            return PlannerAttemptOutcome.SUCCEEDED, local, None, ()
        return await original_attempt(**kwargs)

    monkeypatch.setattr(service, "_attempt", attempt)
    work = invocation(raw=SIGN, allow_cloud=True).model_copy(
        update={"enhanced_prompt": None, "escalation_job_id": PLAN_JOB}
    )
    result = await service.plan(work)
    assert len(factory.client.calls) == 2
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert result.fallback_used
    assert result.ledger.unbound_text_items == 1
    assert "planner_repair_changed_text" in {item.code for item in result.ledger.diagnostics}


def repair_settings(*, repair_attempts: int = 1, **budget: int) -> ClaudeSettings:
    """The test Claude profile with the planner escalation and the strict repair on."""

    raw = escalation_raw(roles=("planner",), window=False, **budget)
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = repair_attempts
    return ClaudeSettings.model_validate(raw)


def repair_controller(root: Path, *steps: Any, repair_attempts: int = 1, **budget: int):
    return controller_for(
        root, *steps, configured=repair_settings(repair_attempts=repair_attempts, **budget)
    )


def payload_with(*items: tuple[str, str], coverage_complete: bool) -> str:
    """A planner reply for the default prompt with exactly these (kind, excerpt) items."""

    return json.dumps(
        {
            "contract_version": "5",
            "source_selectors": [],
            "coverage_complete": coverage_complete,
            "stage": "requirement_planning",
            "requirements": [
                {
                    "segment": 0,
                    "kind": kind,
                    "excerpt": excerpt,
                    "atomic": True,
                    **(
                        {"negative_target": len(items), "depends_on": [len(items)]}
                        if kind == "negative"
                        else {"negative_target": "none", "depends_on": []}
                        if kind not in {"entity", "global"}
                        else {}
                    ),
                }
                for kind, excerpt in items
            ]
            + (
                [{"segment": 0, "kind": "entity", "excerpt": "hat", "atomic": True}]
                if any(kind == "negative" for kind, _ in items)
                else []
            ),
            "non_visual": [{"segment": 0, "excerpt": "A"}, {"segment": 0, "excerpt": "with"}],
        }
    )


FOX = ("entity", "fox")
RED_FOX = ("attribute", "red fox")
TWO_TAILS = ("count", "exactly two tails")
NO_HAT = ("negative", "no hat")
# Untrusted first reply: the count is left uncovered, the negative is kept (an obligation).
MISSING_COUNT = payload_with(FOX, RED_FOX, NO_HAT, coverage_complete=False)
# A repair that re-types the kept negative as an attribute: covers every word, trusted by
# coverage, but it dropped the first reply's negative obligation.
RETYPED_NEGATIVE = payload_with(
    FOX, RED_FOX, TWO_TAILS, ("attribute", "no hat"), coverage_complete=True
)
# A repair that re-types the count of the first reply (dropped_negation_payload keeps it).
RETYPED_COUNT = payload_with(
    FOX, RED_FOX, ("attribute", "exactly two tails"), NO_HAT, coverage_complete=True
)


def reservations(store: ClaudeCallLedger) -> list[tuple[str, str]]:
    with closing(sqlite3.connect(store._path)) as connection:
        return connection.execute(
            "SELECT call_id, state FROM claude_call_reservations ORDER BY rowid"
        ).fetchall()


async def plan(controller: ClaudeEscalationController, local: list[Any] | None = None):
    untrusted = dropped_negation_payload()
    qwen = ScriptedProvider(
        PlannerProviderKind.LOCAL, [untrusted, untrusted] if local is None else local
    )
    return await planner_service(controller, qwen).plan(plain()), qwen


# Strict repair (decision 296b, R-246).


@pytest.mark.asyncio
async def test_untrusted_claude_reply_gets_one_strict_repair_with_a_distinct_call(
    tmp_path: Path,
) -> None:
    controller, store, factory = repair_controller(
        tmp_path, message(MISSING_COUNT), message(valid_payload())
    )
    result, _ = await plan(controller)
    assert result.decision is PlannerServiceDecision.COMPLETE and result.fallback_used
    assert is_trusted_generation_ledger(result.ledger)
    attempts = result.ledger.planner_attempts
    assert [(item.attempt, item.provider_id == LOCAL_PROVIDER) for item in attempts] == [
        (PlannerAttemptKind.NORMAL, True),
        (PlannerAttemptKind.REPAIR, True),
        (PlannerAttemptKind.FALLBACK, False),
        (PlannerAttemptKind.REPAIR, False),
    ]
    assert [item.escalation_trigger for item in attempts] == [None, None] + ["per_request"] * 2
    # Two distinct ledger calls, both spent under the one job, both counted (R-094).
    ids = [call_id for call_id, _ in reservations(store)]
    assert len(ids) == len(set(ids)) == 2 and len(factory.client.calls) == 2
    assert store.escalation_counts(PLAN_JOB)["job_consumed_or_held"] == 2
    assert {item.source.extraction_method.value for item in result.ledger.requirements} == {
        "claude"
    }


@pytest.mark.asyncio
async def test_fallback_call_id_is_unchanged_by_the_repair(tmp_path: Path) -> None:
    only_fallback, store_a, _ = repair_controller(
        tmp_path / "a", message(valid_payload()), repair_attempts=0
    )
    await plan(only_fallback)
    with_repair, store_b, _ = repair_controller(
        tmp_path / "b", message(dropped_negation_payload()), message(valid_payload())
    )
    await plan(with_repair)
    (fallback_id,) = (call_id for call_id, _ in reservations(store_a))
    assert reservations(store_b)[0][0] == fallback_id


@pytest.mark.asyncio
async def test_repair_disabled_spends_one_call_and_stays_untrusted(tmp_path: Path) -> None:
    controller, store, factory = repair_controller(
        tmp_path, message(dropped_negation_payload()), repair_attempts=0
    )
    result, _ = await plan(controller)
    assert not is_trusted_generation_ledger(result.ledger)
    assert len(factory.client.calls) == 1 and len(reservations(store)) == 1
    assert result.ledger.planner_attempts[-1].attempt is PlannerAttemptKind.FALLBACK


@pytest.mark.asyncio
async def test_trusted_claude_reply_is_not_repaired(tmp_path: Path) -> None:
    controller, _, factory = repair_controller(tmp_path, message(valid_payload()))
    result, _ = await plan(controller)
    assert is_trusted_generation_ledger(result.ledger) and len(factory.client.calls) == 1


@pytest.mark.asyncio
async def test_repair_that_retypes_the_negative_is_never_trusted(tmp_path: Path) -> None:
    controller, _, _ = repair_controller(
        tmp_path, message(MISSING_COUNT), message(RETYPED_NEGATIVE)
    )
    result, _ = await plan(controller)
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not is_trusted_generation_ledger(result.ledger)
    assert REPAIR_CHANGED_NEGATIVE_SCOPE_CODE in {item.code for item in result.ledger.diagnostics}
    record = planner_evidence(result.ledger)["attribution"]
    assert record["untrusted_reason"] == REPAIR_CHANGED_NEGATIVE_SCOPE_CODE
    assert record["untrusted_cause"] == "model"


@pytest.mark.asyncio
async def test_repair_that_retypes_the_count_is_never_trusted(tmp_path: Path) -> None:
    untrusted = payload_with(FOX, RED_FOX, TWO_TAILS, NO_HAT, coverage_complete=False)
    controller, _, _ = repair_controller(tmp_path, message(untrusted), message(RETYPED_COUNT))
    result, _ = await plan(controller)
    assert not is_trusted_generation_ledger(result.ledger)
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert REPAIR_DROPPED_REQUIREMENT_CODE in {item.code for item in result.ledger.diagnostics}


@pytest.mark.asyncio
async def test_repair_that_is_unreadable_leaves_the_first_reply_untrusted(tmp_path: Path) -> None:
    controller, store, _ = repair_controller(
        tmp_path, message(dropped_negation_payload()), message("{")
    )
    result, _ = await plan(controller)
    assert not is_trusted_generation_ledger(result.ledger)
    assert result.ledger.planner_attempts[-1].attempt is PlannerAttemptKind.REPAIR
    assert len(reservations(store)) == 2  # The failed repair is still a counted call.


@pytest.mark.asyncio
async def test_repair_counts_toward_the_job_cap(tmp_path: Path) -> None:
    # Two calls already spent under the job leave one: the fallback runs, the repair is refused.
    controller, store, factory = repair_controller(
        tmp_path, message(dropped_negation_payload()), message(valid_payload())
    )
    reserve(store, "other-1", job=PLAN_JOB)
    reserve(store, "other-2", job=PLAN_JOB)
    result, _ = await plan(controller)
    assert not is_trusted_generation_ledger(result.ledger)
    assert len(factory.client.calls) == 1
    last = result.ledger.planner_attempts[-1]
    assert last.attempt is PlannerAttemptKind.REPAIR
    assert last.escalation_failure_code is PlannerEscalationFailureCode.BUDGET_EXHAUSTED
    assert store.escalation_counts(PLAN_JOB)["job_consumed_or_held"] == 3


@pytest.mark.asyncio
async def test_no_cloud_permission_suppresses_the_whole_sequence(tmp_path: Path) -> None:
    controller, store, factory = repair_controller(tmp_path, message(valid_payload()))
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [dropped_negation_payload()] * 2)
    result = await planner_service(controller, qwen).plan(plain(allow_cloud=False))
    assert not is_trusted_generation_ledger(result.ledger)
    assert factory.calls == [] and reservations(store) == []
    assert all(item.escalation_trigger is None for item in result.ledger.planner_attempts)


# Failure modes: every one ends untrusted with a closed reason, none raises (pre-mortem 4.x).


def _rate_limit() -> anthropic.RateLimitError:
    response = httpx2.Response(429, request=REQUEST)
    return anthropic.RateLimitError("redacted", response=response, body={})


FAILURE_MODES = [
    pytest.param(
        message(valid_payload(), stop="max_tokens"), "escalation_output_truncated", id="truncated"
    ),
    pytest.param(
        message(valid_payload(), stop="refusal"), "escalation_safety_blocked", id="refusal"
    ),
    pytest.param(message("{"), "escalation_response_failure", id="malformed"),
    pytest.param(
        anthropic.APITimeoutError(request=REQUEST), "escalation_deadline_exceeded", id="timeout"
    ),
    pytest.param(
        anthropic.APIConnectionError(request=REQUEST),
        "escalation_provider_failure",
        id="connection",
    ),
    pytest.param(_rate_limit(), "escalation_rate_limited", id="rate-limit"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("step,reason", FAILURE_MODES)
async def test_every_escalation_failure_mode_ends_untrusted_with_a_closed_reason(
    tmp_path: Path, step: Any, reason: str
) -> None:
    controller, store, factory = repair_controller(tmp_path, step)
    result, _ = await plan(controller)
    assert not is_trusted_generation_ledger(result.ledger)
    assert len(factory.client.calls) == 1  # No repair follows a reply without a ledger.
    record = planner_evidence(result.ledger)["attribution"]
    assert record["untrusted_reason"] == reason, record
    assert record["untrusted_cause"] == classify_ledger_failure_cause(reason)
    assert record["untrusted_cause"] != "unclassified"
    assert len(reservations(store)) <= 1


@pytest.mark.asyncio
async def test_truncated_reply_is_labelled_and_never_repaired(tmp_path: Path) -> None:
    controller, _, factory = repair_controller(
        tmp_path, message(valid_payload(), stop="max_tokens")
    )
    result, _ = await plan(controller)
    claude = result.ledger.planner_attempts[-1]
    assert claude.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert claude.escalation_failure_code is PlannerEscalationFailureCode.OUTPUT_TRUNCATED
    assert len(factory.client.calls) == 1
    assert planner_evidence(result.ledger)["attempts"][-1]["escalation_failure_code"] == (
        "output_truncated"
    )


@pytest.mark.asyncio
async def test_exhausted_budget_after_an_untrusted_local_ledger_fails_closed(
    tmp_path: Path,
) -> None:
    controller, store, factory = repair_controller(tmp_path, message(valid_payload()))
    for index in range(3):
        reserve(store, f"spent-{index}", job=PLAN_JOB)
    # The local model declares incomplete coverage; an exhausted budget cannot make it complete.
    result, _ = await plan(controller, [dropped_negation_payload(), dropped_negation_payload()])
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert not is_trusted_generation_ledger(result.ledger)
    assert factory.calls == [] or factory.client.calls == []
    record = planner_evidence(result.ledger)["attribution"]
    assert record["planner_provider"] == "local"
    assert record["untrusted_reason"] == "escalation_budget_exhausted"
    assert record["untrusted_cause"] == "prompt_or_system"


@pytest.mark.asyncio
async def test_day_budget_exhausted_by_other_jobs_fails_closed(tmp_path: Path) -> None:
    controller, store, factory = repair_controller(
        tmp_path, message(valid_payload()), max_calls_per_day=2, max_calls_per_job=2
    )
    reserve(store, "j1", job="other-1")
    reserve(store, "j2", job="other-2")
    result, _ = await plan(controller)
    assert not is_trusted_generation_ledger(result.ledger) and factory.client.calls == []
    last = result.ledger.planner_attempts[-1]
    assert last.escalation_failure_code is PlannerEscalationFailureCode.BUDGET_EXHAUSTED


@pytest.mark.asyncio
async def test_four_attempt_sequence_is_evidenced_in_order(tmp_path: Path) -> None:
    controller, _, _ = repair_controller(tmp_path, message(MISSING_COUNT), message(valid_payload()))
    result, _ = await plan(controller)
    record = planner_evidence(result.ledger)
    assert [item["attempt"] for item in record["attempts"]] == [
        "normal",
        "repair",
        "fallback",
        "repair",
    ]
    attribution = record["attribution"]
    assert attribution["planner_provider"] == "claude_haiku"
    assert attribution["untrusted_reason"] is None and attribution["untrusted_cause"] is None
    assert len(attribution["attempt_sequence"]) == 4
    assert attribution["attempt_sequence"][2].startswith("escalation:fallback")
    assert attribution["attempt_sequence"][3].startswith("escalation:repair")


@pytest.mark.asyncio
async def test_local_success_is_attributed_to_the_local_planner(tmp_path: Path) -> None:
    controller, store, factory = repair_controller(tmp_path)
    result, _ = await plan(controller, [valid_payload()])
    record = planner_evidence(result.ledger)["attribution"]
    assert record["planner_provider"] == "local" and record["untrusted_cause"] is None
    assert factory.calls == [] and outcomes(store) == [(PLAN_JOB, "planner", 0)]


# Attribution table.


def attempt(
    outcome: PlannerAttemptOutcome,
    *,
    trigger: str | None = None,
    claude: bool = False,
    qwen: PlannerQwenFailureCode | None = None,
    code: PlannerEscalationFailureCode | None = None,
) -> PlannerAttemptEvidence:
    return PlannerAttemptEvidence(
        attempt=PlannerAttemptKind.FALLBACK if trigger else PlannerAttemptKind.NORMAL,
        provider_id="claude-api" if claude or trigger else LOCAL_PROVIDER,
        model_id="claude-haiku-5-5" if claude or trigger else "qwen35-2b",
        outcome=outcome,
        qwen_failure_code=qwen,
        escalation_trigger=trigger,  # type: ignore[arg-type]
        escalation_failure_code=code,
    )


def test_unknown_reason_code_is_unclassified_never_model() -> None:
    assert classify_ledger_failure_cause("a_code_nobody_planned_for") == "unclassified"
    assert classify_ledger_failure_cause("") == "unclassified"
    # The only tabled unclassified codes are the explicit catch-all response labels: the local
    # Qwen one and the outcome-only response failure of each non-Claude planner provider (every
    # non-Claude provider has the same rows, so Gemini names both too).
    assert sorted(k for k, v in LEDGER_CAUSE_TABLE.items() if v == "unclassified") == [
        "gemini_other_qwen_failure",
        "gemini_response_failure",
        "local_other_qwen_failure",
        "local_response_failure",
    ]


def test_every_possible_attempt_reason_is_in_the_table_or_explicitly_unclassified() -> None:
    """Exhaustive scope x outcome x detail: no reason code silently falls off the table."""

    failing = [
        outcome
        for outcome in PlannerAttemptOutcome
        if outcome is not PlannerAttemptOutcome.SUCCEEDED
    ]
    keys: set[str] = set()
    for outcome in failing:
        for trigger in (None, "per_request"):
            for claude in (False, True):
                keys.add(attempt_reason_code(attempt(outcome, trigger=trigger, claude=claude)))
    for qwen in PlannerQwenFailureCode:
        keys.add(attempt_reason_code(attempt(PlannerAttemptOutcome.RESPONSE_FAILURE, qwen=qwen)))
    for code in PlannerEscalationFailureCode:
        # The outcome comes from the ledger's own pairing rule, so a new closed code cannot be
        # paired with the wrong outcome here and escape the sweep (decision 412, F3).
        keys.add(
            attempt_reason_code(
                attempt(
                    PlannerAttemptOutcome.RATE_LIMITED
                    if escalation_failure_code_matches_outcome(
                        code, PlannerAttemptOutcome.RATE_LIMITED
                    )
                    else PlannerAttemptOutcome.RESPONSE_FAILURE,
                    trigger="per_request",
                    code=code,
                )
            )
        )
    # Everything the code can produce is either tabled or reported as unclassified; the
    # tabled keys all produce a non-model-by-default class for system failures.
    for key in keys:
        assert classify_ledger_failure_cause(key) in LEDGER_CAUSES
    untabled = sorted(key for key in keys if key not in LEDGER_CAUSE_TABLE)
    assert untabled == [], f"reason codes missing from LEDGER_CAUSE_TABLE: {untabled}"


def test_table_values_are_closed_and_system_failures_are_not_blamed_on_the_model() -> None:
    assert set(LEDGER_CAUSE_TABLE.values()) <= set(LEDGER_CAUSES)
    for key in (
        "escalation_budget_exhausted",
        "escalation_usd_budget_exhausted",
        "claude_usd_budget_exhausted",
        "escalation_output_truncated",
        "escalation_deadline_exceeded",
        "escalation_provider_failure",
        "escalation_safety_blocked",
        "local_service_unavailable",
        "local_truncated_response",
    ):
        assert LEDGER_CAUSE_TABLE[key] == "prompt_or_system", key
    for key in (
        REPAIR_DROPPED_REQUIREMENT_CODE,
        COVERAGE_NOT_TRUSTED_CODE,
        "planner_segment_uncovered",
        "local_schema_failure",
    ):
        assert LEDGER_CAUSE_TABLE[key] == "model", key


def test_attribution_summary_reconciles_with_the_records() -> None:
    records = [
        None,
        {"planner_provider": "local", "untrusted_cause": None, "untrusted_reason": None},
        {
            "planner_provider": "claude_haiku",
            "untrusted_cause": "model",
            "untrusted_reason": REPAIR_DROPPED_REQUIREMENT_CODE,
        },
        {
            "planner_provider": "local",
            "untrusted_cause": "prompt_or_system",
            "untrusted_reason": "escalation_budget_exhausted",
        },
        {
            "planner_provider": "none",
            "untrusted_cause": "unclassified",
            "untrusted_reason": None,
        },
    ]
    summary = summarize_attributions(records)
    assert summary["jobs_total"] == 5 and summary["unattributed"] == 1
    assert sum(summary["by_provider"].values()) + summary["unattributed"] == summary["jobs_total"]
    assert set(summary["by_provider"]) == set(PLANNER_PROVIDER_LABELS)
    assert summary["untrusted_total"] == sum(summary["untrusted_by_cause"].values()) == 3
    assert summary["untrusted_by_cause"] == {
        "model": 1,
        "prompt_or_system": 1,
        "unclassified": 1,
    }


@given(
    st.lists(
        st.one_of(
            st.none(),
            st.fixed_dictionaries(
                {
                    "planner_provider": st.sampled_from(PLANNER_PROVIDER_LABELS),
                    "untrusted_cause": st.one_of(st.none(), st.sampled_from(LEDGER_CAUSES)),
                    "untrusted_reason": st.one_of(st.none(), st.text(max_size=8)),
                }
            ),
        ),
        max_size=40,
    )
)
def test_property_summary_totals_always_reconcile(records: list[dict[str, Any] | None]) -> None:
    summary = summarize_attributions(records)
    assert summary["jobs_total"] == len(records)
    assert sum(summary["by_provider"].values()) + summary["unattributed"] == len(records)
    assert summary["untrusted_total"] == sum(summary["untrusted_by_cause"].values())
    assert summary["untrusted_total"] == sum(summary["untrusted_by_reason"].values())


@pytest.mark.asyncio
async def test_trusted_ledger_has_no_untrusted_cause(tmp_path: Path) -> None:
    controller, _, _ = repair_controller(tmp_path)
    result, _ = await plan(controller, [valid_payload()])
    attribution = attribute_ledger(result.ledger, trusted=True)
    assert attribution.cause is None and attribution.reason_code is None


# Budget accounting properties (R-094, decision 296a).


@given(
    jobs=st.lists(st.integers(min_value=0, max_value=3), min_size=1, max_size=12),
    per_job=st.integers(min_value=1, max_value=3),
    per_day=st.integers(min_value=3, max_value=25),
)
def test_property_reservations_never_exceed_the_job_or_day_cap(
    jobs: list[int], per_job: int, per_day: int
) -> None:
    import tempfile

    with tempfile.TemporaryDirectory(dir=_scratch()) as root:
        store = ledger_at(Path(root))
        budget = escalation_budget(
            max_calls_per_job=per_job, max_calls_per_day=per_day, max_api_errors=1
        )
        granted: dict[str, int] = {}
        for index, (job_index, repeats) in enumerate(enumerate(jobs)):
            job = f"job-{job_index}"
            for repeat in range(repeats + 1):
                try:
                    store.reserve_escalation(
                        f"c-{index}-{repeat}",
                        _sha(f"c-{index}-{repeat}"),
                        "planner",
                        job,
                        budget,
                        USD_CALL,
                    )
                except ClaudeBudgetExhaustedError:
                    continue
                granted[job] = granted.get(job, 0) + 1
        assert all(count <= per_job for count in granted.values())
        assert sum(granted.values()) <= per_day
        assert store.escalation_counts()["consumed_or_held_24h"] == sum(granted.values())


def _sha(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode()).hexdigest()


def _scratch() -> str:
    path = ROOT / ".tmp" / "haiku" / "props"
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


@pytest.mark.asyncio
@given(spent=st.integers(min_value=0, max_value=3), repair=st.sampled_from([0, 1]))
async def test_property_planner_sequence_never_spends_more_than_the_job_cap(
    spent: int, repair: int
) -> None:
    import tempfile

    with tempfile.TemporaryDirectory(dir=_scratch()) as root:
        controller, store, factory = repair_controller(
            Path(root),
            message(dropped_negation_payload()),
            message(valid_payload()),
            repair_attempts=repair,
        )
        for index in range(spent):
            reserve(store, f"pre-{index}", job=PLAN_JOB)
        result, _ = await plan(controller)
        used = store.escalation_counts(PLAN_JOB)["job_consumed_or_held"]
        assert used <= 3
        assert len(factory.client.calls) <= min(1 + repair, 3 - spent)
        trusted = is_trusted_generation_ledger(result.ledger)
        # A trusted escalated ledger needs the repair (the first reply is untrusted).
        assert not trusted or (repair == 1 and len(factory.client.calls) == 2)


# Configuration: profiles, refusals, overrides.


def load(name: str) -> RuntimeSettings:
    return load_runtime_settings(f"configs/{name}.yaml", ROOT).settings


def raw_profile(name: str) -> dict[str, Any]:
    return yaml.safe_load((ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", GEN_8GB)
def test_8gb_generation_profiles_default_to_automatic_escalation(name: str) -> None:
    settings = load(name)
    claude = settings.claude
    assert settings.policy.allow_cloud is True
    assert settings.generation_pipeline.admission.default_allow_cloud is True
    assert claude.enabled and claude.escalation.enabled
    assert claude.escalation.roles.planner.enabled
    assert claude.escalation.triggers.per_request.enabled
    assert claude.escalation.triggers.per_request.repair_attempts == 1
    assert claude.escalation.budget.max_calls_per_day == 15
    assert claude.escalation.budget.max_calls_per_job == 3
    assert claude.max_output_tokens == 16384  # decision 540 (8192 before)


def test_per_key_day_shares_fit_the_user_limit_and_h200_is_unchanged() -> None:
    shares = {
        name: load(name).claude.escalation.budget.max_calls_per_day
        for name in ("evaluation/r3-gen-8gb.example", "linux-h200")
    }
    assert shares == {"evaluation/r3-gen-8gb.example": 15, "linux-h200": 10}
    ceilings = {
        name: load(name).claude.escalation.budget.max_calls_per_key_per_day
        for name in ("evaluation/r3-gen-8gb.example", "linux-h200")
    }
    assert ceilings == dict.fromkeys(shares, 25)
    assert sum(shares.values()) <= 25
    h200 = load("linux-h200")
    assert not h200.claude.enabled and not h200.claude.escalation.enabled
    assert h200.claude.escalation.triggers.per_request.repair_attempts == 0
    assert h200.generation_pipeline.admission.default_allow_cloud is False


@pytest.mark.parametrize("name", ["dev", "linux-h200", "qwen-image-2-1.example"])
def test_non_8gb_profiles_keep_the_cloud_default_off(name: str) -> None:
    settings = load(name)
    assert settings.generation_pipeline.admission.default_allow_cloud is False
    assert settings.claude is None or not settings.claude.escalation.enabled


def test_fail_closed_model_defaults_are_refused_not_assumed() -> None:
    raw = raw_profile("evaluation/r3-gen-8gb.example")
    for path in (
        ("generation_pipeline", "admission", "default_allow_cloud"),
        ("claude", "escalation", "triggers", "per_request", "repair_attempts"),
    ):
        broken = copy.deepcopy(raw)
        node = broken
        for part in path[:-1]:
            node = node[part]
        del node[path[-1]]
        with pytest.raises(ValidationError):
            RuntimeSettings.model_validate(broken)


@pytest.mark.parametrize("value", [2, -1, True, "1", 1.0])
def test_repair_attempts_refusals(value: Any) -> None:
    raw = escalation_raw(roles=("planner",), window=False)
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = value
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_repair_needs_an_enabled_per_request_trigger() -> None:
    raw = escalation_raw(roles=("planner",), window=False, per_request=False)
    raw["escalation"]["triggers"]["per_request"]["repair_attempts"] = 1
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("value", [26, 0, True, "25", 25.0])
def test_day_budget_refusals(value: Any) -> None:
    raw = escalation_raw(roles=("planner",), window=False)
    raw["escalation"]["budget"]["max_calls_per_day"] = value
    with pytest.raises(ValidationError):
        ClaudeSettings.model_validate(raw)


def test_day_budget_accepts_the_ceiling_and_the_job_cap_is_configured() -> None:
    assert (
        ClaudeSettings.model_validate(
            escalation_raw(roles=("planner",), window=False, max_calls_per_day=25)
        ).escalation.budget.max_calls_per_day
        == 25
    )
    # Decision 314(1): the per-job cap has no source ceiling; only the per-day share bounds it.
    raw = escalation_raw(roles=("planner",), window=False)
    raw["escalation"]["budget"]["max_calls_per_job"] = 4
    assert ClaudeSettings.model_validate(raw).escalation.budget.max_calls_per_job == 4
    raw["escalation"]["budget"]["max_calls_per_job"] = 16
    with pytest.raises(ValidationError, match="per-job cap cannot exceed the per-day cap"):
        ClaudeSettings.model_validate(raw)


@pytest.mark.parametrize("value", [None, "true", 1, 0])
def test_default_allow_cloud_refuses_non_booleans(value: Any) -> None:
    raw = raw_profile("evaluation/r3-gen-8gb.example")
    raw["generation_pipeline"]["admission"]["default_allow_cloud"] = value
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


def test_default_allow_cloud_override_loads() -> None:
    raw = raw_profile("evaluation/r3-gen-8gb.example")
    raw["generation_pipeline"]["admission"]["default_allow_cloud"] = False
    assert (
        RuntimeSettings.model_validate(raw).generation_pipeline.admission.default_allow_cloud
        is False
    )


def test_8gb_output_budget_is_a_validated_override() -> None:
    raw = raw_profile("evaluation/r3-gen-8gb.example")
    raw["claude"]["max_output_tokens"] = 6144
    assert RuntimeSettings.model_validate(raw).claude.max_output_tokens == 6144
    raw["claude"]["max_output_tokens"] = 0
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(raw)


# Request-level cloud permission (decision 296d) and the job record (decision 296e).


@pytest.mark.parametrize(
    "default,requested,expected",
    [
        (True, None, True),
        (False, None, False),
        (True, False, False),
        (False, True, True),
        (True, True, True),
    ],
)
def test_request_cloud_permission_defaults_to_the_profile_and_can_be_overridden(
    tmp_path: Path, default: bool, requested: bool | None, expected: bool
) -> None:
    base = pipeline_settings()
    admission = base.admission.model_copy(update={"default_allow_cloud": default})
    service, _, _ = make_service(
        tmp_path, settings=base.model_copy(update={"admission": admission})
    )
    resolved = service._resolve(GenerationSubmission(prompt="a red fox", allow_cloud=requested))
    assert resolved.allow_cloud is expected


@pytest.mark.parametrize("value", ["true", 1, 0, "", []])
def test_request_cloud_permission_must_be_a_boolean_or_absent(tmp_path: Path, value: Any) -> None:
    service, _, _ = make_service(tmp_path)
    with pytest.raises(GenerationPipelineError) as refused:
        service._resolve(GenerationSubmission(prompt="a red fox", allow_cloud=value))
    assert refused.value.code == "allow_cloud_invalid"


ATTRIBUTION = {
    "planner_provider": "local",
    "attempt_sequence": ["local:normal:incomplete_coverage"],
    "untrusted_reason": "escalation_budget_exhausted",
    "untrusted_cause": "prompt_or_system",
}


@pytest.mark.asyncio
async def test_the_job_record_carries_the_planner_attribution(tmp_path: Path) -> None:
    settings, stages, _ = retrieval_setup()
    _, ledger = tags_ledger(PAIR)
    stages.plan_override = PlanOutcome(
        ledger.model_copy(update={"coverage_verdict": CoverageVerdict.NEEDS_REVIEW}),
        None,
        "qwen",
        "qwen-planner",
        {"trusted": False, "attribution": ATTRIBUTION},
    )
    service, _, _ = dated(tmp_path, settings, stages)
    job = await finished(service)
    assert job.state is GenerationJobState.COMPLETED_UNVERIFIED
    assert job.record["planner_attribution"] == ATTRIBUTION
    await service.aclose()
