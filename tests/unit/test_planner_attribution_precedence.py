"""R3-HAIKU-ESCALATION attempt 2: one precedence rule for cause attribution (decision 296e).

Invariant: the reason of an untrusted ledger comes from the most specific evidence of what the
planner sequence did. A terminal Claude failure wins, then the diagnostics the planner reply
itself produced, then the latest recorded attempt, then the deadline wrapper, then the structured
parser's context. The deadline wrapper is the cause only when no attempt recorded an outcome.
Otherwise the latest recorded attempt outcome wins, whether that attempt was ledger-bearing or
not, and whatever attempt was in flight at the deadline. A wrapper or fallback-ledger diagnostic
(``trusted_ledger_incomplete``, ``planner_deadline_exceeded`` and the structured-parser codes)
never overrides an attempt outcome, and a code outside the table is ``unclassified``, never
``model``.

CPU only; every provider is a scripted in-process double.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

import image_correction
from image_correction.claude_requirement_provider import ClaudePlannerEscalation
from image_correction.generation_planning import planner_evidence
from image_correction.planner_attribution import (
    CONTEXT_DIAGNOSTICS,
    COVERAGE_NOT_TRUSTED_CODE,
    DEADLINE_DIAGNOSTIC,
    LEDGER_CAUSE_TABLE,
    WRAPPER_DIAGNOSTICS,
    attempt_reason_code,
    attempt_scope,
    attribute_ledger,
    classify_ledger_failure_cause,
)
from image_correction.requirement_ledger import (
    BLOCKING_PLANNER_ISSUES,
    CoverageVerdict,
    LedgerDiagnostic,
    LedgerStatus,
    PlannerAttemptKind,
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
    PlannerQwenFailureCode,
    RequirementLedger,
    build_structured_requirement_ledger,
)
from image_correction.requirement_planner import (
    PlannerProviderCompletion,
    PlannerProviderError,
    PlannerProviderKind,
    PlannerServiceDecision,
    RequirementPlannerService,
)
from tests.config_factories import make_requirement_planner_service
from tests.unit.claude_fixtures import message
from tests.unit.test_claude_escalation import plain, planner_service
from tests.unit.test_haiku_escalation import MISSING_COUNT, attempt, repair_controller
from tests.unit.test_requirement_planner import ScriptedProvider, invocation, valid_payload


def attribution_of(result: Any) -> dict[str, Any]:
    record: dict[str, Any] = planner_evidence(result.ledger)["attribution"]
    return record


# Probe A: two local schema failures, no Claude rescue (opt-out, or no escalation configured).


@pytest.mark.asyncio
async def test_two_local_schema_failures_without_escalation_are_a_model_failure() -> None:
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    result = await planner_service(None, qwen).plan(plain())
    record = attribution_of(result)
    assert record["untrusted_reason"] == "local_schema_failure", record
    assert record["untrusted_cause"] == "model"


@pytest.mark.asyncio
async def test_opt_out_of_the_cloud_keeps_the_local_cause(tmp_path: Path) -> None:
    controller, _, factory = repair_controller(tmp_path)
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    result = await planner_service(controller, qwen).plan(plain(allow_cloud=False))
    record = attribution_of(result)
    assert factory.calls == []
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (
        "local_schema_failure",
        "model",
    )


@pytest.mark.asyncio
async def test_local_truncation_without_rescue_is_a_system_failure() -> None:
    failure = PlannerProviderError(
        PlannerAttemptOutcome.RESPONSE_FAILURE,
        qwen_failure_code=PlannerQwenFailureCode.TRUNCATED_RESPONSE,
    )
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, [failure, failure])
    result = await planner_service(None, qwen).plan(plain())
    record = attribution_of(result)
    assert record["untrusted_reason"] == "local_truncated_response", record
    assert record["untrusted_cause"] == "prompt_or_system"


# Probe B and the queued sibling: the deadline wrapper explains a sequence with no attempt.


class _Hanging(ScriptedProvider):
    def __init__(self) -> None:
        super().__init__(PlannerProviderKind.LOCAL, [])
        self.entered = asyncio.Event()

    async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
        self.calls.append(kwargs["attempt"])
        self.entered.set()
        await asyncio.sleep(0.06)
        output = valid_payload()
        return PlannerProviderCompletion(
            provider_id=self.descriptor.provider_id,
            model_id=self.descriptor.model_id,
            content=output,
            sha256=hashlib.sha256(output.encode()).hexdigest(),
        )


def _queue_service(qwen: ScriptedProvider) -> RequirementPlannerService:
    return make_requirement_planner_service(
        include_source_image=False,
        qwen=qwen,
        max_concurrency=1,
        max_queue_size=1,
        timeout_seconds=0.1,
        cleanup_timeout_seconds=0.04,
        primary_repair_attempts=0,
        max_attempts=4,
    )


@pytest.mark.asyncio
async def test_a_queued_request_that_expires_is_a_system_failure() -> None:
    qwen = _Hanging()
    service = _queue_service(qwen)
    first = asyncio.create_task(service.plan(invocation("queue-owner")))
    await asyncio.wait_for(qwen.entered.wait(), timeout=1.0)
    queued = await service.plan(invocation("queue-expired"))
    await first
    assert queued.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert qwen.calls == [PlannerAttemptKind.NORMAL]
    record = attribution_of(queued)
    assert record["untrusted_reason"] == DEADLINE_DIAGNOSTIC, record
    assert record["untrusted_cause"] == "prompt_or_system"


class _Silent(ScriptedProvider):
    async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
        self.calls.append(kwargs["attempt"])
        await asyncio.sleep(30)
        raise AssertionError("the planner deadline must cancel this call")


@pytest.mark.asyncio
async def test_a_planner_timeout_is_a_system_failure() -> None:
    qwen = _Silent(PlannerProviderKind.LOCAL, [])
    service = make_requirement_planner_service(
        include_source_image=False,
        qwen=qwen,
        timeout_seconds=0.3,
        cleanup_timeout_seconds=0.1,
        primary_repair_attempts=0,
        max_attempts=4,
    )
    result = await service.plan(invocation("deadline"))
    record = attribution_of(result)
    assert record["untrusted_cause"] == "prompt_or_system", record
    assert record["untrusted_reason"] in {DEADLINE_DIAGNOSTIC, "local_deadline_exceeded"}


# Probe C: a deadline after a recorded attempt. The attempt in flight at the deadline is cancelled
# and never recorded, and the timeout path drops the planner ledger with its diagnostics, so the
# recorded attempt outcome is the only evidence left.


class _SlowSecondCall(ScriptedProvider):
    """Answers the first call from its script and outlives the planner deadline on the next."""

    async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
        if self.calls:
            self.calls.append(kwargs["attempt"])
            await asyncio.sleep(30)
            raise AssertionError("the planner deadline must cancel this call")
        return await super().complete(**kwargs)


def _short_service(
    qwen: ScriptedProvider, *, escalation: ClaudePlannerEscalation | None = None
) -> RequirementPlannerService:
    return make_requirement_planner_service(
        include_source_image=False,
        qwen=qwen,
        escalation=escalation,
        timeout_seconds=0.5,
        cleanup_timeout_seconds=0.2,
        primary_repair_attempts=0,
        max_attempts=4,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("first_reply", "outcome", "reason"),
    [
        (valid_payload(complete=False), "incomplete_coverage", "local_incomplete_coverage"),
        ("{", "schema_failure", "local_schema_failure"),
    ],
)
async def test_a_deadline_after_a_local_attempt_keeps_that_attempts_cause(
    first_reply: str, outcome: str, reason: str
) -> None:
    qwen = _SlowSecondCall(PlannerProviderKind.LOCAL, [first_reply])
    result = await _short_service(qwen).plan(plain(allow_cloud=False))
    assert result.decision is PlannerServiceDecision.NEEDS_REVIEW
    assert qwen.calls == [PlannerAttemptKind.NORMAL, PlannerAttemptKind.REPAIR]
    assert DEADLINE_DIAGNOSTIC in {item.code for item in result.ledger.diagnostics}
    record = attribution_of(result)
    assert record["attempt_sequence"] == [f"local:normal:{outcome}"], record
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (reason, "model"), record


class _SlowRepair:
    """Labelled seam double: the real Claude provider answers; its repair outlives the deadline."""

    def __init__(self, real: Any) -> None:
        self._real = real
        self.descriptor = real.descriptor

    async def complete(self, **kwargs: Any) -> PlannerProviderCompletion:
        if kwargs["attempt"] is PlannerAttemptKind.REPAIR:
            await asyncio.sleep(30)
            raise AssertionError("the planner deadline must cancel this call")
        completion: PlannerProviderCompletion = await self._real.complete(**kwargs)
        return completion


class _SlowRepairEscalation(ClaudePlannerEscalation):
    def provider(self, trigger: Any) -> Any:
        return _SlowRepair(super().provider(trigger))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reply", "outcome", "reason", "cause"),
    [
        (
            valid_payload(complete=False),
            "incomplete_coverage",
            # The escalation's own first blocking issue, from its attempt detail.
            "planner_segment_not_atomic",
            "model",
        ),
        # A non-atomic attribute stays the cause through the repair deadline. Keep the
        # negative and its target atomic so the scope is safe to carry into that repair.
        (
            json.dumps(
                {
                    **json.loads(MISSING_COUNT),
                    "requirements": [
                        {**item, "atomic": False} if item["kind"] == "attribute" else item
                        for item in json.loads(MISSING_COUNT)["requirements"]
                    ],
                }
            ),
            "incomplete_coverage",
            "planner_segment_not_atomic",
            "model",
        ),
    ],
)
async def test_a_deadline_after_an_escalation_attempt_keeps_that_attempts_cause(
    tmp_path: Path, reply: str, outcome: str, reason: str | None, cause: str
) -> None:
    controller, _, factory = repair_controller(tmp_path, message(reply))
    qwen = ScriptedProvider(PlannerProviderKind.LOCAL, ["{", "{"])
    service = _short_service(qwen, escalation=_SlowRepairEscalation(controller))
    result = await service.plan(plain())
    assert len(factory.client.calls) == 1
    assert DEADLINE_DIAGNOSTIC in {item.code for item in result.ledger.diagnostics}
    record = attribution_of(result)
    assert record["attempt_sequence"] == [
        "local:normal:schema_failure",
        "local:repair:schema_failure",
        f"escalation:fallback:{outcome}",
    ], record
    assert (record["untrusted_reason"], record["untrusted_cause"]) == (reason, cause), record


# Sweep: every attempt outcome beside the deadline and every other wrapper diagnostic.

_ALL_NOISE = (*sorted(CONTEXT_DIAGNOSTICS | WRAPPER_DIAGNOSTICS), DEADLINE_DIAGNOSTIC)
_SCOPES: dict[str, dict[str, Any]] = {
    "local": {},
    "claude": {"claude": True},
    "escalation": {"trigger": "per_request"},
}


@pytest.mark.parametrize("scope", sorted(_SCOPES))
@pytest.mark.parametrize("outcome", list(PlannerAttemptOutcome))
def test_a_recorded_attempt_outcome_wins_over_every_wrapper_beside_it(
    scope: str, outcome: PlannerAttemptOutcome
) -> None:
    last = attempt(outcome, **_SCOPES[scope])
    ledger = _with(_structured_ledger(), codes=_ALL_NOISE, attempts=(last,))
    expected = None if outcome is PlannerAttemptOutcome.SUCCEEDED else attempt_reason_code(last)
    assert _reason(ledger)[0] == expected
    assert expected != DEADLINE_DIAGNOSTIC


# Sweep: the diagnostics a fallback ledger can carry, by role.


def _structured_ledger(
    raw: str = "A red fox with exactly two tails and no hat.",
) -> RequirementLedger:
    case = invocation("sweep", raw=raw)
    return build_structured_requirement_ledger(case.original_prompt, case.enhanced_prompt)


def _with(
    ledger: RequirementLedger,
    *,
    codes: tuple[str, ...],
    attempts: tuple[Any, ...],
    status: LedgerStatus = LedgerStatus.NEEDS_REVIEW,
) -> RequirementLedger:
    return ledger.model_copy(
        update={
            "diagnostics": tuple(LedgerDiagnostic(code=code, message="m") for code in codes),
            "planner_attempts": attempts,
            "status": status,
            "coverage_verdict": CoverageVerdict.NEEDS_REVIEW,
        }
    )


def _reason(ledger: RequirementLedger) -> tuple[str | None, str | None]:
    result = attribute_ledger(ledger, trusted=False)
    return result.reason_code, result.cause


LOCAL_SCHEMA = attempt(PlannerAttemptOutcome.SCHEMA_FAILURE)
LOCAL_DEADLINE = attempt(PlannerAttemptOutcome.DEADLINE_EXCEEDED)
LOCAL_COVERAGE = attempt(PlannerAttemptOutcome.INCOMPLETE_COVERAGE)
ESC_BUDGET = attempt(
    PlannerAttemptOutcome.RATE_LIMITED,
    trigger="per_request",
    code=PlannerEscalationFailureCode.BUDGET_EXHAUSTED,
)
ESC_USD_BUDGET = attempt(
    PlannerAttemptOutcome.RATE_LIMITED,
    trigger="per_request",
    code=PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED,
)


@pytest.mark.parametrize("context", sorted(CONTEXT_DIAGNOSTICS))
def test_structured_parser_context_never_beats_a_planner_attempt(context: str) -> None:
    ledger = _with(
        _structured_ledger(),
        codes=(context, "trusted_ledger_incomplete"),
        attempts=(LOCAL_SCHEMA, LOCAL_SCHEMA),
    )
    assert _reason(ledger) == ("local_schema_failure", "model")


@pytest.mark.parametrize("context", sorted(CONTEXT_DIAGNOSTICS))
def test_structured_parser_context_is_the_reason_when_no_planner_ran(context: str) -> None:
    ledger = _with(_structured_ledger(), codes=(context,), attempts=())
    assert _reason(ledger)[0] == context


@pytest.mark.parametrize("context", sorted(CONTEXT_DIAGNOSTICS))
def test_deadline_beats_structured_parser_context_when_no_attempt_ran(context: str) -> None:
    ledger = _with(_structured_ledger(), codes=(context, DEADLINE_DIAGNOSTIC), attempts=())
    assert _reason(ledger) == (DEADLINE_DIAGNOSTIC, "prompt_or_system")


def test_the_deadline_wrapper_never_overrides_an_attempt_outcome() -> None:
    both = _with(
        _structured_ledger(),
        codes=("unstructured_prompt_requires_planner", DEADLINE_DIAGNOSTIC),
        attempts=(LOCAL_SCHEMA, LOCAL_SCHEMA),
    )
    assert _reason(both) == ("local_schema_failure", "model")
    late = _with(
        _structured_ledger(), codes=(DEADLINE_DIAGNOSTIC,), attempts=(LOCAL_SCHEMA, LOCAL_DEADLINE)
    )
    assert _reason(late) == ("local_deadline_exceeded", "prompt_or_system")


def test_a_terminal_claude_failure_beats_every_wrapper_and_ledger_diagnostic() -> None:
    ledger = _with(
        _structured_ledger(),
        codes=("planner_segment_uncovered", DEADLINE_DIAGNOSTIC, "trusted_ledger_incomplete"),
        attempts=(LOCAL_COVERAGE, ESC_BUDGET),
    )
    assert _reason(ledger) == ("escalation_budget_exhausted", "prompt_or_system")


@pytest.mark.parametrize(
    "diagnostics",
    [
        ("planner_segment_uncovered", DEADLINE_DIAGNOSTIC, "trusted_ledger_incomplete"),
        (DEADLINE_DIAGNOSTIC,),
        ("unstructured_prompt_requires_planner", "trusted_ledger_incomplete"),
        (),
    ],
)
def test_a_usd_guard_refusal_is_a_system_cause_that_beats_every_wrapper(
    diagnostics: tuple[str, ...],
) -> None:
    ledger = _with(
        _structured_ledger(), codes=diagnostics, attempts=(LOCAL_COVERAGE, ESC_USD_BUDGET)
    )
    assert _reason(ledger) == ("escalation_usd_budget_exhausted", "prompt_or_system")


def test_ledger_diagnostics_of_a_planner_reply_beat_the_wrapper() -> None:
    ledger = _with(
        _structured_ledger(),
        codes=("planner_segment_uncovered", "trusted_ledger_incomplete"),
        attempts=(LOCAL_COVERAGE,),
    )
    assert _reason(ledger) == ("planner_segment_uncovered", "model")


def test_an_unknown_diagnostic_is_unclassified_even_beside_a_known_one() -> None:
    ledger = _with(
        _structured_ledger(),
        codes=("planner_segment_uncovered", "a_code_nobody_planned_for"),
        attempts=(LOCAL_COVERAGE,),
    )
    assert _reason(ledger) == ("a_code_nobody_planned_for", "unclassified")


def test_the_wrapper_alone_never_becomes_a_reason() -> None:
    ledger = _with(_structured_ledger(), codes=("trusted_ledger_incomplete",), attempts=())
    assert _reason(ledger) == (None, "unclassified")


def test_context_is_not_a_reason_once_a_planner_attempt_returned_a_ledger() -> None:
    ledger = _with(
        _structured_ledger(),
        codes=("unstructured_prompt_requires_planner",),
        attempts=(attempt(PlannerAttemptOutcome.SUCCEEDED),),
    )
    assert _reason(ledger) == (None, "unclassified")


def test_a_complete_ledger_without_other_evidence_is_a_coverage_failure() -> None:
    ledger = _with(
        _structured_ledger(),
        codes=("trusted_ledger_incomplete",),
        attempts=(attempt(PlannerAttemptOutcome.SUCCEEDED),),
        status=LedgerStatus.COMPLETE,
    )
    assert _reason(ledger) == (
        COVERAGE_NOT_TRUSTED_CODE,
        LEDGER_CAUSE_TABLE[COVERAGE_NOT_TRUSTED_CODE],
    )


def test_roles_do_not_overlap_and_only_the_deadline_is_tabled() -> None:
    assert not CONTEXT_DIAGNOSTICS & WRAPPER_DIAGNOSTICS
    assert DEADLINE_DIAGNOSTIC not in CONTEXT_DIAGNOSTICS | WRAPPER_DIAGNOSTICS
    assert LEDGER_CAUSE_TABLE[DEADLINE_DIAGNOSTIC] == "prompt_or_system"
    for code in CONTEXT_DIAGNOSTICS | WRAPPER_DIAGNOSTICS:
        assert code not in LEDGER_CAUSE_TABLE
        assert classify_ledger_failure_cause(code) == "unclassified"


def _emitted_diagnostic_codes() -> Iterator[str]:
    """Every literal ``code=`` handed to a ledger diagnostic or review wrapper in src."""

    root = Path(image_correction.__file__).parent
    for name in ("requirement_ledger.py", "requirement_planner.py"):
        tree = ast.parse((root / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            callee = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if callee not in {"LedgerDiagnostic", "_review_ledger"}:
                continue
            for keyword in node.keywords:
                # A formatted code (``planner_{issue}``) is covered by the table test below.
                if keyword.arg == "code" and not isinstance(keyword.value, ast.JoinedStr):
                    for leaf in ast.walk(keyword.value):
                        if isinstance(leaf, ast.Constant) and isinstance(leaf.value, str):
                            yield leaf.value


def test_every_diagnostic_the_source_can_emit_has_a_role_or_a_table_entry() -> None:
    emitted = set(_emitted_diagnostic_codes())
    assert {
        "prompt_has_no_content",
        "planner_deadline_exceeded",
        "trusted_ledger_incomplete",
    } <= emitted
    known = CONTEXT_DIAGNOSTICS | WRAPPER_DIAGNOSTICS | set(LEDGER_CAUSE_TABLE)
    assert sorted(emitted - known) == []


def test_every_blocking_planner_issue_is_tabled_as_a_model_diagnostic() -> None:
    """The formatted ``planner_<issue>`` codes the planner reply can produce."""

    for issue in BLOCKING_PLANNER_ISSUES:
        assert LEDGER_CAUSE_TABLE[f"planner_{issue}"] == "model", issue


# Property over attempt sequences.

_ATTEMPTS = st.sampled_from(
    [
        LOCAL_SCHEMA,
        LOCAL_DEADLINE,
        LOCAL_COVERAGE,
        attempt(PlannerAttemptOutcome.RESPONSE_FAILURE),
        attempt(
            PlannerAttemptOutcome.RESPONSE_FAILURE, qwen=PlannerQwenFailureCode.SERVICE_UNAVAILABLE
        ),
        attempt(PlannerAttemptOutcome.SUCCEEDED),
        ESC_BUDGET,
        attempt(PlannerAttemptOutcome.SCHEMA_FAILURE, trigger="per_request"),
        attempt(PlannerAttemptOutcome.INCOMPLETE_COVERAGE, trigger="per_request"),
        attempt(PlannerAttemptOutcome.SUCCEEDED, trigger="per_request"),
        attempt(PlannerAttemptOutcome.SCHEMA_FAILURE, claude=True),
    ]
)
_NOISE = st.lists(
    st.sampled_from(sorted(CONTEXT_DIAGNOSTICS | WRAPPER_DIAGNOSTICS | {DEADLINE_DIAGNOSTIC})),
    unique=True,
    max_size=6,
)


def _failed_last(attempts: tuple[Any, ...]) -> bool:
    return bool(attempts) and attempts[-1].outcome not in {
        PlannerAttemptOutcome.SUCCEEDED,
        PlannerAttemptOutcome.INCOMPLETE_COVERAGE,
    }


@given(
    attempts=st.lists(_ATTEMPTS, min_size=1, max_size=4),
    noise=_NOISE,
    ledger_codes=st.sampled_from([(), ("planner_segment_uncovered",)]),
)
def test_property_wrappers_and_context_never_change_the_attribution(
    attempts: list[Any], noise: list[str], ledger_codes: tuple[str, ...]
) -> None:
    """With at least one attempt the structured context and wrappers are never the reason.

    The ledger codes stand for the diagnostics that survive on the ledger: the timeout path keeps
    none of the planner's own, whatever the last attempt, so both shapes are covered.
    """

    base = _structured_ledger()
    quiet = _with(base, codes=ledger_codes, attempts=tuple(attempts))
    noisy = _with(base, codes=(*ledger_codes, *noise), attempts=tuple(attempts))
    assert _reason(noisy) == _reason(quiet)
    assert _reason(noisy)[0] != DEADLINE_DIAGNOSTIC


@given(attempts=st.lists(_ATTEMPTS, min_size=1, max_size=4), noise=_NOISE)
def test_property_the_class_comes_from_the_most_specific_attempt_outcome(
    attempts: list[Any], noise: list[str]
) -> None:
    last = attempts[-1]
    ledger = _with(_structured_ledger(), codes=tuple(noise), attempts=tuple(attempts))
    reason, cause = _reason(ledger)
    if last.outcome is not PlannerAttemptOutcome.SUCCEEDED:
        # Ledger-bearing or not: the latest recorded attempt names the reason.
        assert reason == attempt_reason_code(last)
        assert reason.startswith(f"{attempt_scope(last)}_")
    assert cause == classify_ledger_failure_cause(reason or "")


@given(
    attempts=st.lists(_ATTEMPTS, max_size=4),
    unknown=st.from_regex(r"[a-j][a-j_]{0,10}", fullmatch=True).filter(
        lambda text: (
            text not in LEDGER_CAUSE_TABLE and text not in CONTEXT_DIAGNOSTICS | WRAPPER_DIAGNOSTICS
        )
    ),
)
def test_property_an_unknown_code_is_unclassified_never_model(
    attempts: list[Any], unknown: str
) -> None:
    ledger = _with(_structured_ledger(), codes=(unknown,), attempts=tuple(attempts))
    reason, cause = _reason(ledger)
    terminal_claude = _failed_last(tuple(attempts)) and (
        attempts[-1].escalation_trigger or attempts[-1].provider_id == "claude-api"
    )
    if not terminal_claude:
        assert (reason, cause) == (unknown, "unclassified")
