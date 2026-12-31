"""R-260 failure audit (T-AUTO-GAPS D2): every failure exit delivers its best candidate.

Requirements: R-260 (a failed job still returns the best candidate it holds, labelled not
passed), R-070, R-072. The exits are enumerated from the code, not from memory:

* edit, gate exits: every non-PROCEED row of ``AUTOMATIC_GATES`` (one parametrised case per
  gate; the table test fails when a gate is added without a class here);
* edit, direct ``FAILED`` / ``TIMED_OUT`` writes: an AST scan of the three state-writing
  modules, so a new direct exit fails until it is classified below;
* generation: every ``FAILED`` decision of ``_verdict_gate`` and ``_incident_terminal``.

Bug classes: an exit that skips the allowlist and drops a retained candidate; a delivered
candidate that reads as a pass; a partial-result record that claims a pass. Doubles are labelled
(scripted editors, stand-in verdict objects); nothing here is live inference.
"""

from __future__ import annotations

import ast
import json
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_automatic_mode import add_candidate, automatic_running_job, disposition
from test_candidate_coordinator import (
    CandidateCoordinator,
    job_store,
    passed_result,
    queue_candidate,
    route,
    settings,
)

from image_correction import best_effort_edit as effort
from image_correction.automatic_review import (
    AUTOMATIC_GATES,
    PARTIAL_RESULT_DELIVERED,
    PARTIAL_RESULT_NOTHING_VERIFIED,
    GateOutcome,
    read_partial_result,
    settle_automatic_exit,
)
from image_correction.candidate_coordinator import CandidateReviewMode
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.deliverable_label import LABEL_PASSED, LABEL_UNVERIFIED
from image_correction.generation_jobs import GenerationJobState
from image_correction.generation_pipeline import (
    _choose_deliverable,
    _Decision,
    _Facts,
    _incident_terminal,
    _terminal_for_verdict,
)
from image_correction.result_gate import FinalResultStatus
from tests.unit.test_best_effort_flow import request_document
from tests.unit.test_best_effort_store import retain, running_job

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src" / "image_correction"

# --- edit: the gate table --------------------------------------------------------------------

DELIVERS_BEST = sorted(
    gate_id
    for gate_id, gate in AUTOMATIC_GATES.items()
    if gate.outcome is GateOutcome.UNVERIFIED_ELSE_TERMINAL
)
# Pre-candidate or policy exits: they end FAILED by design (decision D-A2 for TERMINAL, the
# hard-refusal rule for G34) whatever an earlier route retained. G15, G21 and G39 deliver their
# own named candidate (see the dedicated tests below and test_composite_raw_delivery).
NO_DELIVERY = sorted(
    gate_id
    for gate_id, gate in AUTOMATIC_GATES.items()
    if gate.outcome is GateOutcome.TERMINAL
    or (gate.outcome is GateOutcome.HARD_REFUSAL and not gate.raw_delivery and not gate.best_effort)
)
NAMED_DELIVERY = sorted(
    gate_id for gate_id, gate in AUTOMATIC_GATES.items() if gate.raw_delivery or gate.best_effort
)


def _partial_job(store: Any, job_id: str):
    """An automatic job whose stored request allows a partial result and that holds one
    reviewable candidate with a mixed verdict (two satisfied, one violated, one unverifiable)."""

    job = automatic_running_job(store, job_id)
    body = json.dumps({"policy": {"allow_partial_result": True}}).encode()
    store.add_artifact(job_id, CorrectionArtifactKind.REQUEST, "application/json", body)
    add_candidate(store, job_id, 0, satisfied=2, violated=1, unverifiable=1, scope="trust_all")
    return job


def test_every_gate_has_exactly_one_exit_class_here() -> None:
    proceed = {key for key, gate in AUTOMATIC_GATES.items() if gate.outcome is GateOutcome.PROCEED}
    classes = [set(DELIVERS_BEST), set(NO_DELIVERY), set(NAMED_DELIVERY)]
    assert sum(len(item) for item in classes) == len(set().union(*classes))
    assert set().union(*classes) | proceed == set(AUTOMATIC_GATES)
    assert NAMED_DELIVERY == ["G15", "G21", "G39"]
    assert "G34" in NO_DELIVERY and "G04" in NO_DELIVERY
    assert "G37" in DELIVERS_BEST


@pytest.mark.parametrize("gate_id", DELIVERS_BEST)
def test_gate_exit_delivers_the_best_candidate_labelled_not_passed(project_tmp, gate_id) -> None:
    store = job_store(project_tmp)
    job = _partial_job(store, f"job-exit-{gate_id.lower()}")
    settled = settle_automatic_exit(
        store, job.job_id, gate_id=gate_id, reason_code="automatic_gate_reason"
    )
    assert settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert settled.state is not CorrectionJobState.COMPLETED
    record = disposition(store, job.job_id)
    assert record["passed_automated_checks"] is False
    assert record["outcome"] == "completed_unverified"
    assert record["delivered_candidate"] is not None
    partial = read_partial_result(store, settled)
    assert partial is not None and partial == record["partial_result"]
    assert partial["passed"] is False and partial["label"] == "partial"
    assert partial["candidate_sha256"] == record["delivered_candidate"]["candidate_sha256"]
    assert partial["unmet_requirement_ids"] == ["q2", "q3"]
    assert PARTIAL_RESULT_DELIVERED in record["reason_codes"]
    assert PARTIAL_RESULT_NOTHING_VERIFIED not in record["reason_codes"]
    deliverable = store.current_deliverable(job.job_id)
    if deliverable is not None:
        assert deliverable.label.label == LABEL_UNVERIFIED and not deliverable.label.is_pass


@pytest.mark.parametrize("gate_id", NO_DELIVERY)
def test_gate_exit_without_a_delivery_fails_and_claims_no_partial_result(
    project_tmp, gate_id
) -> None:
    store = job_store(project_tmp)
    job = _partial_job(store, f"job-refused-{gate_id.lower()}")
    settled = settle_automatic_exit(
        store, job.job_id, gate_id=gate_id, reason_code="automatic_gate_reason"
    )
    assert settled.state is CorrectionJobState.FAILED
    record = disposition(store, job.job_id)
    assert record["passed_automated_checks"] is False
    assert record["delivered_candidate"] is None
    assert "partial_result" not in record
    assert read_partial_result(store, settled) is None
    assert store.current_deliverable(job.job_id) is None


@pytest.mark.parametrize("gate_id", NAMED_DELIVERY)
def test_a_named_delivery_gate_without_its_candidate_is_a_refusal(project_tmp, gate_id) -> None:
    """G15, G21 and G39 deliver only the attempt their caller names; unnamed, they refuse.

    The delivering side (raw composite bytes with a partial result) is
    ``test_composite_raw_delivery.py::test_g21_evidence_names_the_served_raw_bytes_and_credits_
    nothing``; the best-effort side is the G39 test below.
    """

    store = job_store(project_tmp)
    job = _partial_job(store, f"job-named-{gate_id.lower()}")
    settled = settle_automatic_exit(
        store, job.job_id, gate_id=gate_id, reason_code="automatic_gate_reason"
    )
    assert settled.state is CorrectionJobState.FAILED
    assert "partial_result" not in disposition(store, job.job_id)


def test_g39_historical_delivery_carries_the_labelled_partial_result(project_tmp: Path) -> None:
    store = job_store(project_tmp)
    job = running_job(
        store,
        "exit-g39",
        document=request_document(allow_partial_result=True),
    )
    candidate = retain(store, job.job_id)
    final = settle_automatic_exit(
        store,
        job.job_id,
        gate_id=effort.BEST_EFFORT_GATE,
        reason_code=candidate.reason_codes[0],
        best_effort_ordinal=candidate.ordinal,
        expected_etag=job.etag,
    )
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    record = disposition(store, job.job_id)
    assert record["gate_id"] == effort.BEST_EFFORT_GATE
    assert record["passed_automated_checks"] is False
    partial = read_partial_result(store, final)
    assert partial is not None and partial["passed"] is False
    assert partial["label"] == "nothing_verified" and partial["verified_requirement_ids"] == []


# --- edit: a route result bound to another job (the hole this audit closed) ------------------


@pytest.mark.asyncio
async def test_an_identity_mismatch_after_a_retained_attempt_still_returns_that_attempt(
    project_tmp,
) -> None:
    """Before the fix this exit wrote FAILED directly and dropped the earlier route's candidate."""

    store = job_store(project_tmp)
    job = queue_candidate(
        store, "exit-identity", "sdxl", "later", candidate_review_mode="automatic"
    )
    body = json.dumps({"policy": {"allow_partial_result": True}}).encode()
    store.add_artifact(job.job_id, CorrectionArtifactKind.REQUEST, "application/json", body)
    add_candidate(store, job.job_id, 0, satisfied=1, violated=1, scope="trust_all")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route("sdxl", lambda _ctx: passed_result(job.job_id), lambda: None),
            route("later", lambda _ctx: passed_result("another-job"), lambda: None),
        ),
        settings=settings("sdxl", "later", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    running = store.transition(
        job.job_id, CorrectionJobState.CANDIDATE_RUNNING, expected_etag=job.etag
    )
    store.transition(
        job.job_id,
        CorrectionJobState.CANDIDATE_QUEUED,
        expected_etag=running.etag,
        reason_code="candidate_route_unsupported",
        candidate_index=1,
    )
    queued = store.get_job(job.job_id)
    assert queued is not None
    final = await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    record = disposition(store, job.job_id)
    assert record["gate_id"] == "G14"
    assert "candidate_job_identity_mismatch" in record["reason_codes"]
    assert record["passed_automated_checks"] is False
    partial = read_partial_result(store, final)
    assert partial is not None and partial["passed"] is False


@pytest.mark.asyncio
async def test_an_identity_mismatch_with_nothing_retained_fails_with_its_reason(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "exit-identity-empty", candidate_review_mode="automatic")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda _ctx: passed_result("another-job"), lambda: None),),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == "candidate_job_identity_mismatch"
    assert store.candidates_for_job(job.job_id) == ()


# --- edit: the direct FAILED / TIMED_OUT writes ----------------------------------------------

# (module, function, state(s), reason literal or None) -> (site count, why no candidate is lost).
# The count is exact: one more direct write in the same function fails the test.
_DIRECT_EXITS: dict[tuple[str, str, str, str | None], tuple[int, str]] = {
    (
        "candidate_coordinator.py",
        "CandidateCoordinator._run_admitted",
        "FAILED",
        "auto_reference_authority_revoked",
    ): (3, "safety-bound: a revoked reference authority purges the attempt; delivering undoes it"),
    (
        "candidate_coordinator.py",
        "CandidateCoordinator._run_admitted",
        "FAILED",
        "candidate_job_identity_mismatch",
    ): (1, "the non-automatic branch; an automatic job returns through G14 first (tested above)"),
    (
        "candidate_coordinator.py",
        "CandidateCoordinator._run_admitted",
        "FAILED",
        None,
    ): (1, "the non-automatic branch of an exhausted chain; automatic jobs return through G34/G25"),
    (
        "candidate_coordinator.py",
        "CandidateCoordinator._skip_ineligible_route",
        "FAILED",
        None,
    ): (1, "the non-automatic branch; automatic jobs return through G34/G25 above it"),
    (
        "candidate_coordinator.py",
        "CandidateCoordinator._off_refused_exit",
        "FAILED",
        None,
    ): (1, "the non-automatic branch; no route sent an edit, automatic jobs return through G34"),
    (
        "candidate_coordinator.py",
        "CandidateCoordinator._refuse_unplanned",
        "FAILED",
        None,
    ): (1, "the non-automatic branch; path B (decision 1050) admits automatic jobs only, via G40"),
    (
        "candidate_coordinator.py",
        "CandidateCoordinator._run_admitted",
        "TIMED_OUT",
        "candidate_deadline_exceeded",
    ): (1, "the non-automatic branch; automatic jobs return through G37 above it"),
    (
        "candidate_coordinator.py",
        "CandidateCoordinator._run_admitted",
        "TIMED_OUT",
        "candidate_deadline_unavailable",
    ): (1, "the non-automatic branch; automatic jobs return through G37 above it"),
    (
        "candidate_coordinator.py",
        "CandidateCoordinator._run_admitted",
        "TIMED_OUT",
        "job_deadline_exceeded",
    ): (1, "the non-automatic branch; automatic jobs return through G37 above it"),
    (
        "correction_runtime.py",
        "DurableCorrectionRuntime._begin_planning",
        "TIMED_OUT",
        "job_deadline_exceeded",
    ): (1, "a QUEUED job that never planned: no candidate exists"),
    (
        "correction_runtime.py",
        "DurableCorrectionRuntime._settle_planning_outcome",
        "FAILED",
        "planning_review_bundle_missing",
    ): (1, "planning stage: no candidate exists"),
    (
        "correction_runtime.py",
        "DurableCorrectionRuntime.import_reviewed_fork",
        "FAILED",
        "reviewed_fork_binding_refused",
    ): (1, "a reviewed-fork child before planning: no candidate exists"),
    (
        "correction_runtime.py",
        "DurableCorrectionRuntime.import_reviewed_fork",
        "FAILED",
        None,
    ): (2, "a reviewed-fork child before planning: no candidate exists"),
    (
        "correction_runtime.py",
        "DurableCorrectionRuntime.submit_reviewed_fork",
        "FAILED",
        None,
    ): (1, "a reviewed-fork child before planning: no candidate exists"),
    (
        "correction_runtime.py",
        "DurableCorrectionRuntime.record_background_failure",
        "FAILED",
        None,
    ): (1, "the non-automatic branch; an automatic job settles through G05 first"),
    (
        "correction_jobs.py",
        "CorrectionJobStore._settle_ambiguous_automatic",
        "FAILED",
        "restart_after_ambiguous_work",
    ): (1, "the store default when no settler is passed; the service always passes G08's settler"),
    (
        "correction_jobs.py",
        "CorrectionJobStore._transition_locked",
        "FAILED",
        "submission_integrity_invalid",
    ): (1, "a SUBMITTED job whose inputs are unreadable: no candidate exists"),
    (
        "correction_jobs.py",
        "CorrectionJobStore._transition_locked",
        "FAILED",
        "incomplete_submission_recovered",
    ): (1, "a SUBMITTED job with missing or mismatched inputs: no candidate exists"),
    (
        "correction_jobs.py",
        "CorrectionJobStore.recover_interrupted",
        "FAILED",
        None,
    ): (1, "an interrupted placement fork before a candidate can be published"),
}


def _functions(tree: ast.AST) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
    def walk(
        node: ast.AST, prefix: str
    ) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]]:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                yield from walk(child, f"{prefix}{child.name}.")
            elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                yield f"{prefix}{child.name}", child
                yield from walk(child, f"{prefix}{child.name}.")
            else:
                yield from walk(child, prefix)

    yield from walk(tree, "")


def _terminal_failure_state(node: ast.AST) -> str | None:
    if (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "CorrectionJobState"
        and node.attr in {"FAILED", "TIMED_OUT"}
    ):
        return node.attr
    return None


def _recovery_values(branch: list[ast.stmt], name: str) -> list[ast.expr]:
    return [
        statement.value
        for statement in branch
        if isinstance(statement, ast.Assign)
        and len(statement.targets) == 1
        and isinstance(statement.targets[0], ast.Name)
        and statement.targets[0].id == name
    ]


def _locked_submission_exits(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> Iterator[tuple[str, str]]:
    """Follow the recovery-only state/reason assignments into the SQL state write."""
    (recovery,) = (
        node
        for node in ast.walk(function)
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.Name)
        and node.test.id == "recover_submission"
    )
    (check,) = recovery.body
    assert isinstance(check, ast.Try)
    assert any(
        isinstance(call, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and call.func.attr == "execute"
        and len(call.args) == 2
        and isinstance(call.args[0], ast.Constant)
        and isinstance(call.args[0].value, str)
        and "UPDATE correction_jobs" in call.args[0].value
        and isinstance(call.args[1], ast.Tuple)
        and [ast.unparse(elt) for elt in call.args[1].elts[:2]] == ["to_state.value", "reason_code"]
        for call in ast.walk(function)
    ), "locked recovery decisions must reach the state and reason columns"
    for branch in [*(handler.body for handler in check.handlers), check.orelse]:
        (state,) = _recovery_values(branch, "to_state")
        (reason,) = _recovery_values(branch, "reason_code")
        if isinstance(state, ast.IfExp):
            assert isinstance(reason, ast.IfExp) and ast.dump(state.test) == ast.dump(reason.test)
            pairs = ((state.body, reason.body), (state.orelse, reason.orelse))
        else:
            pairs = ((state, reason),)
        for state_value, reason_value in pairs:
            if failure := _terminal_failure_state(state_value):
                assert isinstance(reason_value, ast.Constant)
                assert isinstance(reason_value.value, str)
                yield failure, reason_value.value


def _direct_exit_sites(source: str) -> Counter[tuple[str, str, str | None]]:
    found: Counter[tuple[str, str, str | None]] = Counter()
    for name, function in _functions(ast.parse(source)):
        if name == "CorrectionJobStore._transition_locked":
            found.update(
                (name, state, reason) for state, reason in _locked_submission_exits(function)
            )
        for call in ast.walk(function):
            if not (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr == "transition"
                and len(call.args) >= 2
            ):
                continue
            states = {
                state
                for state in map(_terminal_failure_state, ast.walk(call.args[1]))
                if state is not None
            }
            if not states:
                continue
            reason = next(
                (
                    item.value.value
                    for item in call.keywords
                    if item.arg == "reason_code"
                    and isinstance(item.value, ast.Constant)
                    and isinstance(item.value.value, str)
                ),
                None,
            )
            found[(name, "/".join(sorted(states)), reason)] += 1
    return found


def test_every_direct_failure_write_is_classified_with_an_exact_count() -> None:
    modules = {module for module, *_rest in _DIRECT_EXITS}
    actual: dict[tuple[str, str, str, str | None], int] = {}
    for module in sorted(modules):
        source = (SOURCE_ROOT / module).read_text(encoding="utf-8")
        for (function, state, reason), count in _direct_exit_sites(source).items():
            actual[(module, function, state, reason)] = count
    unclassified = {key: count for key, count in actual.items() if key not in _DIRECT_EXITS}
    assert not unclassified, f"direct FAILED/TIMED_OUT write without an audit entry: {unclassified}"
    drifted = {
        key: (actual.get(key, 0), expected)
        for key, (expected, _why) in _DIRECT_EXITS.items()
        if actual.get(key, 0) != expected
    }
    assert not drifted, f"classified direct-write count changed (found, expected): {drifted}"
    assert all(why for _count, why in _DIRECT_EXITS.values())


def test_locked_submission_exit_audit_detects_a_replaced_reason() -> None:
    source = (SOURCE_ROOT / "correction_jobs.py").read_text(encoding="utf-8")
    reason = '"incomplete_submission_recovered"'
    assert source.count(reason) == 1
    mutated = _direct_exit_sites(source.replace(reason, '"unclassified"'))
    prefix = ("CorrectionJobStore._transition_locked", "FAILED")
    assert mutated[(*prefix, "incomplete_submission_recovered")] == 0
    assert mutated[(*prefix, "unclassified")] == 1


def test_the_direct_exit_scan_sees_failed_and_timed_out_writes() -> None:
    source = (
        "def one(store, job):\n"
        "    store.transition(job, CorrectionJobState.FAILED, reason_code='x_reason')\n"
        "def two(store, job, flag):\n"
        "    store.transition(job, CorrectionJobState.FAILED if flag else"
        " CorrectionJobState.NEEDS_REVIEW)\n"
        "    store.transition(job, CorrectionJobState.TIMED_OUT, reason_code='y_reason')\n"
        "def three(store, job):\n"
        "    store.transition(job, CorrectionJobState.NEEDS_REVIEW)\n"
        "    return job.state is CorrectionJobState.FAILED\n"
    )
    assert _direct_exit_sites(source) == Counter(
        {
            ("one", "FAILED", "x_reason"): 1,
            ("two", "FAILED", None): 1,
            ("two", "TIMED_OUT", "y_reason"): 1,
        }
    )


# --- generation: every FAILED decision of the single writer ----------------------------------

JOB = "gen-0123456789abcdef01234567"
GOOD = "a" * 64
OTHER = "b" * 64


def _verdict(**changes: Any) -> Any:
    """A labelled stand-in for ``CandidateVerdict``: the decision reads only these fields."""

    fields: dict[str, Any] = {
        "job_id": JOB,
        "ledger_sha256": GOOD,
        "original_prompt_sha256": GOOD,
        "references_sha256": GOOD,
        "candidate_sha256": GOOD,
        "cap_reasons": (),
        "status": FinalResultStatus.PASSED_AUTOMATED_CHECKS,
    }
    return SimpleNamespace(**(fields | changes))


def _facts(**changes: Any) -> _Facts:
    fields: dict[str, Any] = {
        "job_id": JOB,
        "job_caps": frozenset(),
        "stage_failure": None,
        "verdict": _verdict(),
        "selection_status": "automatic",
        "stored_sha256": GOOD,
        "ledger_sha256": GOOD,
        "original_prompt_sha256": GOOD,
        "references_sha256": GOOD,
    }
    return _Facts(**(fields | changes))


# (exit, facts, the failure reason the single writer must name)
VERDICT_EXITS = {
    "stage_failure": ({"stage_failure": "generator_failed"}, "generator_failed"),
    "selection_missing_without_verdict": ({"verdict": None}, "selection_missing"),
    "selection_missing_unknown_status": ({"selection_status": "none"}, "selection_missing"),
    "binding_mismatch_other_job": (
        {"verdict": _verdict(job_id="gen-ffffffffffffffffffffffff")},
        "verdict_binding_mismatch",
    ),
    "binding_mismatch_other_bytes": ({"stored_sha256": OTHER}, "verdict_binding_mismatch"),
    "cap_mismatch_verdict_differs": (
        {"verdict": _verdict(cap_reasons=("n_incomplete",))},
        "verdict_cap_mismatch",
    ),
    "cap_mismatch_pass_with_caps": (
        {
            "job_caps": frozenset({"n_incomplete"}),
            "verdict": _verdict(cap_reasons=("n_incomplete",)),
        },
        "verdict_cap_mismatch",
    ),
}


@pytest.mark.parametrize("name", sorted(VERDICT_EXITS))
def test_generation_verdict_exit_delivers_its_candidate_labelled_unverified(name: str) -> None:
    changes, reason = VERDICT_EXITS[name]
    facts = _facts(**changes)
    decision = _terminal_for_verdict(facts)
    assert decision.state is GenerationJobState.FAILED and decision.reason == reason
    assert decision.passed is False
    delivery = _choose_deliverable(
        decision,
        verdict=facts.verdict,
        candidate_index=0,
        candidate_sha256=GOOD,
        caps=tuple(sorted(facts.job_caps)),
    )
    assert delivery is not None, "a failed job that holds a candidate delivers it"
    assert delivery.kind == "generation" and delivery.sha256 == GOOD
    assert delivery.label.label == LABEL_UNVERIFIED
    assert delivery.label.label != LABEL_PASSED and not delivery.label.is_pass
    assert reason in delivery.label.reason_codes
    assert delivery.label.unmet_requirement_ids == ()
    document = delivery.document(GenerationJobState.FAILED)
    assert document["state"] == "failed" and document["correction_result_sha256"] is None


# (exit, _incident_terminal arguments, state, reason, delivers a candidate)
INCIDENT_EXITS = {
    "shutdown": (
        {"shutdown": True, "candidates": 2},
        GenerationJobState.FAILED,
        "interrupted",
        True,
    ),
    "stage_failure": (
        {"failure": "generator_failed", "candidates": 2},
        GenerationJobState.FAILED,
        "generator_failed",
        True,
    ),
    "unverifiable_without_candidates": (
        {"unverified": "verification_unavailable", "candidates": 0},
        GenerationJobState.FAILED,
        "verification_unavailable",
        False,
    ),
    "unknown_end": ({"candidates": 2}, GenerationJobState.FAILED, "internal_error", True),
    "deadline_without_candidates": (
        {"deadline": True, "candidates": 0},
        GenerationJobState.TIMED_OUT,
        "deadline_exceeded",
        False,
    ),
}


@pytest.mark.parametrize("name", sorted(INCIDENT_EXITS))
def test_generation_incident_exit_delivers_a_held_candidate_never_a_pass(name: str) -> None:
    arguments, state, reason, delivers = INCIDENT_EXITS[name]
    terminal = _incident_terminal(
        cancelled=False,
        deadline=bool(arguments.get("deadline", False)),
        shutdown=bool(arguments.get("shutdown", False)),
        failure=arguments.get("failure"),
        candidates=arguments["candidates"],
        unverified=arguments.get("unverified"),
    )
    assert terminal == (state, reason)
    held = arguments["candidates"] > 0
    delivery = _choose_deliverable(
        _Decision(state, reason),
        verdict=None,
        candidate_index=0 if held else None,
        candidate_sha256=GOOD if held else None,
        caps=(),
    )
    if not delivers:
        assert delivery is None, "no held candidate means an imageless end, never a made-up one"
        return
    assert delivery is not None and delivery.sha256 == GOOD
    assert delivery.label.label == LABEL_UNVERIFIED and not delivery.label.is_pass
    assert reason in delivery.label.reason_codes


def test_a_generation_correction_interrupt_still_delivers_the_generation_candidate() -> None:
    """``correction_interrupted`` writes FAILED over a measured verdict; the candidate stays."""

    verdict = _verdict(status=FinalResultStatus.NOT_COMPLETED)
    delivery = _choose_deliverable(
        _Decision(GenerationJobState.FAILED, "correction_interrupted"),
        verdict=verdict,
        candidate_index=0,
        candidate_sha256=GOOD,
        caps=(),
    )
    assert delivery is not None and delivery.sha256 == GOOD
    assert delivery.label.label == LABEL_UNVERIFIED and not delivery.label.is_pass
    assert "correction_interrupted" in delivery.label.reason_codes
    assert delivery.label.unmet_requirement_ids == ()
