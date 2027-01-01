"""R3-AUTO-MODE: the human-exit allowlist, ranking, disposition record and store guards.

Requirements: R-070 (automatic mode), R-072 (unverified results are returned, never passed),
R-074 (every human gate has an automatic outcome), R-075 (false-pass fields), R-077 (verifier
relation). Premortem rows A1-A9 are mapped in tasks/archive/closed-20261231/R3_AUTO_MODE_TASK.md.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from test_candidate_coordinator import job_store, queue_candidate

from image_correction.automatic_review import (
    AUTOMATIC_DISPOSITION_SCHEMA,
    AUTOMATIC_GATES,
    AutomaticAuthorizationResult,
    AutomaticRefusal,
    AutomaticReviewError,
    GateOutcome,
    rank_candidates,
    record_automatic_pass,
    settle_automatic_exit,
)
from image_correction.correction_jobs import (
    CandidateAttemptRecord,
    CorrectionArtifactKind,
    CorrectionJobConflictError,
    CorrectionJobState,
    CorrectionJobStore,
)

FORBIDDEN = (
    CorrectionJobState.NEEDS_REVIEW,
    CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION,
    CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
)


def _provenance(scope: str, *, same_model: bool = True) -> dict[str, str]:
    return {
        "independence_scope": scope,
        "verifier_provider_id": "qwen" if same_model else "gemini",
        "verifier_model_id": "qwen3.5-2b" if same_model else "judge-model",
        "planner_provider_id": "qwen",
        "planner_model_id": "qwen3.5-2b",
        "evidence_source": "live_service",
        "prompt_revision": "V06",
        "prompt_sha256": "1" * 64,
        "source_sha256": "2" * 64,
        "candidate_sha256": "3" * 64,
    }


def _report(
    job_id: str,
    *,
    satisfied: int = 1,
    violated: int = 0,
    unverifiable: int = 0,
    not_applicable: int = 0,
    preservation_failed: int = 0,
    drift: float | None = 0.0,
    scope: str = "model",
    same_model: bool = True,
    candidate_sha: str = "d" * 64,
    optional: tuple[str, ...] = (),
    optional_preservation: tuple[str, ...] = (),
    registries: bool = True,
) -> dict[str, Any]:
    """A stored attempt summary; ``optional`` ids are frozen as non-mandatory."""

    statuses = (
        ["satisfied"] * satisfied
        + ["violated"] * violated
        + ["unverifiable"] * unverifiable
        + ["not_applicable"] * not_applicable
    )
    checks = [
        {"requirement_id": f"q{index}", "status": status, "evidence": "e"}
        for index, status in enumerate(statuses)
    ]
    preservation = [
        {"preservation_id": f"p{index}", "status": "failed", "evidence": "e"}
        for index in range(preservation_failed)
    ]
    frozen = {
        "requirements": [
            {
                "requirement_id": item["requirement_id"],
                "mandatory": item["requirement_id"] not in optional,
                "applicable": item["status"] != "not_applicable",
            }
            for item in checks
        ],
        "preservation_goals": [
            {
                "preservation_id": item["preservation_id"],
                "mandatory": item["preservation_id"] not in optional_preservation,
            }
            for item in preservation
        ],
    }
    return {
        "job_id": job_id,
        "candidate": {"sha256": candidate_sha},
        **({"frozen_registries": frozen} if registries else {}),
        "technical_report": {"pixel_metrics": {"outside_support_change_ratio": drift}},
        "visual_report": {
            "payload": {"checks": checks, "preservation_checks": preservation},
            "provenance": _provenance(scope, same_model=same_model),
        },
    }


def add_candidate(
    store: CorrectionJobStore,
    job_id: str,
    ordinal: int,
    *,
    reviewable: bool = True,
    production_eligible: bool = True,
    evaluation_only: bool = False,
    service_id: str = "sdxl",
    tamper: bool = False,
    mutate: Callable[[dict[str, Any]], None] | None = None,
    **report: Any,
) -> CandidateAttemptRecord:
    summary = _report(job_id, **report)
    if mutate is not None:
        mutate(summary)
    data = json.dumps(summary).encode()
    artifact, _ = store.add_artifact(
        job_id, CorrectionArtifactKind.FINAL_REPORT, "application/json", data
    )
    record = CandidateAttemptRecord(
        job_id=job_id,
        ordinal=ordinal,
        service_id=service_id,
        pipeline_status="not_completed" if reviewable else "failed",
        result_sha256=artifact.sha256,
        result_artifact_id=artifact.artifact_id,
        raw_candidate_artifact_id=None,
        reason_codes=("candidate_rejected_by_gate",),
        production_eligible=production_eligible,
        evaluation_only=evaluation_only,
        reviewable=reviewable,
        created_at=datetime.now(UTC),
    )
    store.record_candidate(record)
    if tamper:
        store.artifact_path(artifact.artifact_id).write_bytes(b"tampered test-owned report")
    return record


def automatic_running_job(store: CorrectionJobStore, job_id: str, mode: str = "automatic"):
    job = queue_candidate(store, job_id, "sdxl", candidate_review_mode=mode)
    return store.transition(job_id, CorrectionJobState.CANDIDATE_RUNNING, expected_etag=job.etag)


def visited_states(store: CorrectionJobStore, job_id: str) -> list[str]:
    """Every state the job entered, from the append-only event log (test-only SQL read)."""

    with store._connection() as connection:
        rows = connection.execute(
            "SELECT to_state FROM correction_events WHERE job_id = ? ORDER BY job_version",
            (job_id,),
        ).fetchall()
    return [str(row[0]) for row in rows]


def disposition(store: CorrectionJobStore, job_id: str) -> dict[str, Any]:
    records = [
        item
        for item in store.artifacts_for_job(job_id)
        if item.kind is CorrectionArtifactKind.AUTOMATIC_DISPOSITION
    ]
    assert len(records) == 1
    loaded = json.loads(store.read_artifact(records[0].artifact_id))
    assert loaded["schema"] == AUTOMATIC_DISPOSITION_SCHEMA
    return loaded


def test_allowlist_is_total_and_only_the_three_continuations_proceed() -> None:
    assert sorted(AUTOMATIC_GATES) == [f"G{number:02d}" for number in range(1, 41)]
    # Decision 1048: G40, the planning-incomplete edit dispatch, delivers unverified, else ends.
    assert AUTOMATIC_GATES["G40"].outcome is GateOutcome.UNVERIFIED_ELSE_TERMINAL
    assert not AUTOMATIC_GATES["G40"].best_effort and not AUTOMATIC_GATES["G40"].raw_delivery
    # B3b-2: G39 is the plan-less best-effort edit; it alone delivers a candidate that no plan
    # or verifier ever read, and the raw-delivery gates stay exactly the two composite ones.
    assert AUTOMATIC_GATES["G39"].outcome is GateOutcome.HARD_REFUSAL
    assert {key for key, gate in AUTOMATIC_GATES.items() if gate.best_effort} == {"G39"}
    assert {key for key, gate in AUTOMATIC_GATES.items() if gate.raw_delivery} == {"G15", "G21"}
    # Decision 291a: an editor-placed exterior no mask can prove is delivered unverified.
    assert AUTOMATIC_GATES["G38"].outcome is GateOutcome.UNVERIFIED_ELSE_TERMINAL
    proceed = {key for key, gate in AUTOMATIC_GATES.items() if gate.outcome is GateOutcome.PROCEED}
    assert proceed == {"G03", "G27", "G33"}
    # R-205: only the deadline gate times a job out when no candidate can be delivered.
    assert {key for key, gate in AUTOMATIC_GATES.items() if gate.deadline} == {"G37"}
    assert AUTOMATIC_GATES["G37"].outcome is GateOutcome.UNVERIFIED_ELSE_TERMINAL
    for key, gate in AUTOMATIC_GATES.items():
        assert gate.gate_id == key and gate.description
        assert gate.outcome in set(GateOutcome)
    # Pre-candidate gates (D-A2) never settle as completed_unverified.
    for key in ("G01", "G02", "G04", "G28", "G29", "G30", "G31", "G32", "G35", "G36"):
        assert AUTOMATIC_GATES[key].outcome is GateOutcome.TERMINAL


@pytest.mark.parametrize("gate", ["G03", "G27", "G33", "G99", "", "g05"])
def test_refusal_and_settlement_reject_continuation_and_unknown_gates(project_tmp, gate) -> None:
    with pytest.raises(ValueError, match="gate is invalid"):
        AutomaticRefusal(gate, "automatic_x")
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-gate")
    with pytest.raises(AutomaticReviewError, match="cannot settle"):
        settle_automatic_exit(store, job.job_id, gate_id=gate, reason_code="automatic_x")
    assert store.get_job(job.job_id).state is CorrectionJobState.CANDIDATE_RUNNING


@pytest.mark.parametrize("mode", [None, "always_review", "policy_selectable"])
def test_only_an_automatic_job_settles_automatically(project_tmp, mode) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-mode", mode)
    with pytest.raises(AutomaticReviewError, match="only an automatic job"):
        settle_automatic_exit(store, job.job_id, gate_id="G05", reason_code="background_failure")
    assert store.get_job(job.job_id).state is CorrectionJobState.CANDIDATE_RUNNING


@pytest.mark.parametrize("mode", [None, "always_review", "policy_selectable"])
def test_non_automatic_jobs_keep_every_human_state(project_tmp, mode) -> None:
    """always_review, policy_selectable and legacy rows are unchanged (PM rule 1)."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-human", mode)
    paused = store.transition(
        job.job_id,
        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
        expected_etag=job.etag,
        reason_code="candidate_review_required",
    )
    reviewed = store.transition(
        job.job_id, CorrectionJobState.NEEDS_REVIEW, expected_etag=paused.etag
    )
    assert reviewed.state is CorrectionJobState.NEEDS_REVIEW


@pytest.mark.parametrize("target", FORBIDDEN)
@pytest.mark.parametrize(
    "origin",
    [
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.CANDIDATE_QUEUED,
        CorrectionJobState.CANDIDATE_RUNNING,
    ],
)
def test_store_refuses_every_human_state_for_an_automatic_job(project_tmp, origin, target) -> None:
    store = job_store(project_tmp)
    job = store.create_job(
        "job-store",
        actor_id="actor-1",
        idempotency_key="submit-store",
        request_sha256=hashlib.sha256(b"store").hexdigest(),
        candidate_review_mode="automatic",
        deadline_at=datetime.now(UTC).replace(year=2099),
    )[0]
    path = {
        CorrectionJobState.QUEUED: (CorrectionJobState.QUEUED,),
        CorrectionJobState.PLANNING: (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING),
        CorrectionJobState.CANDIDATE_QUEUED: (
            CorrectionJobState.QUEUED,
            CorrectionJobState.PLANNING,
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.CANDIDATE_QUEUED,
        ),
        CorrectionJobState.CANDIDATE_RUNNING: (
            CorrectionJobState.QUEUED,
            CorrectionJobState.PLANNING,
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.CANDIDATE_QUEUED,
            CorrectionJobState.CANDIDATE_RUNNING,
        ),
    }[origin]
    for state in path:
        job = store.transition(job.job_id, state, expected_etag=job.etag)
    with pytest.raises(CorrectionJobConflictError, match="cannot enter"):
        store.transition(job.job_id, target, expected_etag=job.etag)
    assert store.get_job(job.job_id).state is origin


def test_automatic_job_has_direct_unverified_edges_that_others_lack(project_tmp) -> None:
    store = job_store(project_tmp)
    automatic = queue_candidate(store, "job-edge", "sdxl", candidate_review_mode="automatic")
    legacy = queue_candidate(store, "job-legacy", "sdxl")
    add_candidate(store, automatic.job_id, 0)
    settled = store.transition(
        automatic.job_id,
        CorrectionJobState.COMPLETED_UNVERIFIED,
        expected_etag=automatic.etag,
        reason_code="candidate_routes_exhausted",
    )
    assert settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
    with pytest.raises(CorrectionJobConflictError, match="cannot transition"):
        store.transition(
            legacy.job_id, CorrectionJobState.COMPLETED_UNVERIFIED, expected_etag=legacy.etag
        )


@pytest.mark.parametrize(
    ("label", "pool", "winner"),
    [
        ("more_satisfied_wins", [{"satisfied": 1}, {"satisfied": 3}], 1),
        ("fraction_after_count", [{"satisfied": 2, "unverifiable": 1}, {"satisfied": 2}], 1),
        ("smaller_drift_wins", [{"drift": 0.2}, {"drift": 0.05}], 1),
        ("unmeasured_drift_ranks_last", [{"drift": None}, {"drift": 0.9}], 1),
        ("earliest_ordinal_breaks_a_tie", [{"drift": 0.1}, {"drift": 0.1}], 0),
        ("violated_does_not_count_as_satisfied", [{"satisfied": 1, "violated": 3}, {}], 1),
    ],
)
def test_ranking_order_is_count_then_fraction_then_drift_then_ordinal(
    project_tmp, label, pool, winner
) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, f"job-rank-{label}")
    for ordinal, spec in enumerate(pool):
        add_candidate(store, job.job_id, ordinal, **spec)
    ranked = rank_candidates(store, job.job_id)
    assert ranked.best is not None and ranked.best.ordinal == winner
    assert len(ranked.ranked) == len(pool)
    assert ranked.excluded == ()


def test_ranking_excludes_technical_failures_ineligible_routes_and_unproven_reports(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-exclude")
    add_candidate(store, job.job_id, 0, reviewable=False, satisfied=9)
    add_candidate(store, job.job_id, 1, production_eligible=False, satisfied=9)
    add_candidate(
        store, job.job_id, 2, evaluation_only=True, production_eligible=False, satisfied=9
    )
    # Distinct report bytes: artifacts are content-addressed, so the tamper must not be shared.
    add_candidate(store, job.job_id, 3, tamper=True, satisfied=9, candidate_sha="a" * 64)
    add_candidate(store, job.job_id, 4, satisfied=1)
    add_candidate(store, job.job_id, 5, satisfied=9)
    unproven = rank_candidates(
        store, job.job_id, integrity_check=lambda record: record.ordinal != 5
    )
    assert [item.ordinal for item in unproven.ranked] == [4]
    reasons = dict(unproven.excluded)
    assert reasons == {
        0: "technical_failure_or_not_reviewable",
        1: "route_not_production_eligible",
        2: "route_not_production_eligible",
        3: "report_unverified",
        5: "durable_integrity_unproven",
    }
    gated = rank_candidates(store, job.job_id, exclude_ordinals=frozenset({4}))
    assert dict(gated.excluded)[4] == "excluded_by_gate"
    assert gated.best is not None and gated.best.ordinal == 5


def test_an_oversized_report_is_excluded_not_ranked(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The report size cap is a safety bound: a larger stored report cannot be ranked."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-oversized")
    add_candidate(store, job.job_id, 0, satisfied=2)
    assert rank_candidates(store, job.job_id).best is not None
    monkeypatch.setattr("image_correction.automatic_review._MAX_REPORT_BYTES", 8)
    pool = rank_candidates(store, job.job_id)
    assert pool.best is None
    assert pool.excluded == ((0, "report_unverified"),)


def test_unverified_settlement_returns_best_candidate_with_defects_and_ranking_inputs(
    project_tmp,
) -> None:
    """A2/A4/R-072/R-075: a violated or drifted candidate is never a pass and says why."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-unverified")
    add_candidate(store, job.job_id, 0, satisfied=0, violated=2, drift=0.3)
    add_candidate(store, job.job_id, 1, satisfied=1, violated=1, preservation_failed=1, drift=0.5)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    assert settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert settled.candidate_index == 1
    assert settled.reason_code == "candidate_routes_exhausted"
    record = disposition(store, job.job_id)
    assert record["passed_automated_checks"] is False
    assert record["outcome"] == "completed_unverified"
    assert record["terminal_state"] == "completed_unverified"
    assert record["gate_id"] == "G25"
    assert "mandatory_requirement_violated" in record["reason_codes"]
    assert "preservation_check_failed" in record["reason_codes"]
    assert record["defect_reasons"] == [
        "mandatory_requirement_violated",
        "preservation_check_failed",
    ]
    assert [item["ordinal"] for item in record["ranking"]] == [1, 0]
    delivered = record["delivered_candidate"]
    assert delivered["ordinal"] == 1
    assert delivered["requirements_satisfied"] == 1 and delivered["requirements_total"] == 2
    assert delivered["outside_support_change_ratio"] == 0.5
    assert delivered["candidate_sha256"] == "d" * 64
    assert delivered["violated_requirement_ids"] == ["q1"]
    assert delivered["failed_preservation_ids"] == ["p0"]


@pytest.mark.parametrize(
    ("scope", "same_model", "trusted", "independent"),
    [
        ("trust_all", True, True, False),
        ("model", True, False, False),
        ("provider", True, False, False),
        ("trust_all", False, True, True),
        ("model", False, True, True),
        ("provider", False, True, True),
    ],
)
def test_verifier_relation_is_recorded_for_every_independence_scope(
    project_tmp, scope, same_model, trusted, independent
) -> None:
    """A3/SD9/R-077: the planner-verifier relation is recorded, never inferred from a flag."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, f"job-verifier-{scope}-{same_model}")
    add_candidate(store, job.job_id, 0, scope=scope, same_model=same_model)
    settle_automatic_exit(
        store, job.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    relation = disposition(store, job.job_id)["verifier_relation"]
    assert relation["independence_scope"] == scope
    assert relation["relation"] == ("same_model" if same_model else "different_provider")
    assert relation["trusted"] is trusted
    assert relation["independent_from_planner"] is independent
    assert disposition(store, job.job_id)["passed_automated_checks"] is False


@pytest.mark.parametrize(
    "gate",
    sorted(key for key, gate in AUTOMATIC_GATES.items() if gate.outcome is GateOutcome.TERMINAL),
)
def test_terminal_gates_fail_even_when_a_candidate_exists(project_tmp, gate) -> None:
    """D-A2: a terminal gate never returns completed_unverified, whatever was retained."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, f"job-terminal-{gate}")
    add_candidate(store, job.job_id, 0)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id=gate, reason_code="automatic_gate_reason"
    )
    assert settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == "automatic_gate_reason"
    record = disposition(store, job.job_id)
    assert record["outcome"] == "terminal" and record["passed_automated_checks"] is False
    assert record["delivered_candidate"] is None


@pytest.mark.parametrize(
    "gate",
    sorted(
        key for key, gate in AUTOMATIC_GATES.items() if gate.outcome is GateOutcome.HARD_REFUSAL
    ),
)
def test_hard_refusals_never_return_a_candidate(project_tmp, gate) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, f"job-refusal-{gate}")
    add_candidate(store, job.job_id, 0)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id=gate, reason_code="global_edit_not_permitted"
    )
    assert settled.state is CorrectionJobState.FAILED
    assert disposition(store, job.job_id)["outcome"] == "hard_refusal"


def test_unverified_gate_without_a_retained_candidate_fails_with_the_precise_reason(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-empty")
    add_candidate(store, job.job_id, 0, reviewable=False)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G14", reason_code="candidate_outcome_ambiguous"
    )
    assert settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == "candidate_outcome_ambiguous"
    record = disposition(store, job.job_id)
    assert record["outcome"] == "terminal"
    assert record["excluded"] == [[0, "technical_failure_or_not_reviewable"]]


def test_settlement_is_idempotent_for_a_job_that_already_ended(project_tmp) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-idem")
    add_candidate(store, job.job_id, 0)
    first = settle_automatic_exit(
        store, job.job_id, gate_id="G05", reason_code="background_failure"
    )
    again = settle_automatic_exit(
        store, job.job_id, gate_id="G07", reason_code="candidate_run_failed"
    )
    assert again == first
    assert (
        len(
            [
                item
                for item in store.artifacts_for_job(job.job_id)
                if item.kind is CorrectionArtifactKind.AUTOMATIC_DISPOSITION
            ]
        )
        == 1
    )


def test_an_unstorable_reason_code_falls_back_to_a_safe_one(project_tmp) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-reason")
    settled = settle_automatic_exit(store, job.job_id, gate_id="G05", reason_code="Not Storable!")
    assert settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == "candidate_outcome_not_retry_safe"


def test_a_disposition_write_failure_never_changes_the_settled_state(
    project_tmp, monkeypatch
) -> None:
    from image_correction.correction_jobs import CorrectionJobStoreError

    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-write-failure")
    add_candidate(store, job.job_id, 0)
    original = store.add_artifact

    def failing(job_id, kind, media_type, data):
        if kind is CorrectionArtifactKind.AUTOMATIC_DISPOSITION:
            raise CorrectionJobStoreError("injected labelled disposition failure")
        return original(job_id, kind, media_type, data)

    monkeypatch.setattr(store, "add_artifact", failing)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    assert settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert store.get_job(job.job_id).state is CorrectionJobState.COMPLETED_UNVERIFIED


def test_a_pass_record_exists_only_for_a_completed_job_with_a_ranked_candidate(project_tmp) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-pass")
    add_candidate(store, job.job_id, 0)
    running = store.get_job(job.job_id)
    assert running is not None
    record_automatic_pass(
        store, running, ordinal=0, reason_codes=("candidate_accepted_automatically",)
    )
    assert not [
        item
        for item in store.artifacts_for_job(job.job_id)
        if item.kind is CorrectionArtifactKind.AUTOMATIC_DISPOSITION
    ]
    completed = store.transition(
        job.job_id,
        CorrectionJobState.COMPLETED,
        expected_etag=running.etag,
        reason_code="candidate_accepted_automatically",
    )
    record_automatic_pass(
        store, completed, ordinal=0, reason_codes=("candidate_accepted_automatically",)
    )
    record = disposition(store, job.job_id)
    assert record["passed_automated_checks"] is True
    assert record["outcome"] == "passed_automated_checks"
    assert record["verifier_relation"]["relation"] == "same_model"
    assert record["ranking"][0]["ordinal"] == 0


def test_a_pass_cannot_be_recorded_for_an_unranked_candidate(project_tmp) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-pass-unranked")
    add_candidate(store, job.job_id, 0, tamper=True)
    running = store.get_job(job.job_id)
    assert running is not None
    completed = store.transition(
        job.job_id,
        CorrectionJobState.COMPLETED,
        expected_etag=running.etag,
        reason_code="candidate_accepted_automatically",
    )
    record_automatic_pass(store, completed, ordinal=0, reason_codes=())
    assert disposition(store, job.job_id)["passed_automated_checks"] is False


def test_recovery_settles_ambiguous_automatic_work_without_a_human_state(project_tmp) -> None:
    store = job_store(project_tmp)
    automatic = automatic_running_job(store, "job-recover-auto")
    legacy = automatic_running_job(store, "job-recover-legacy", None)
    add_candidate(store, automatic.job_id, 0)
    recovered = store.recover_interrupted()
    states = {item.job_id: item for item in recovered}
    assert states[automatic.job_id].state is CorrectionJobState.FAILED
    assert states[automatic.job_id].reason_code == "restart_after_ambiguous_work"
    assert states[legacy.job_id].state is CorrectionJobState.NEEDS_REVIEW


def test_recovery_hands_an_automatic_job_to_the_ranking_settler(project_tmp) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-recover-settle")
    add_candidate(store, job.job_id, 0)
    (recovered,) = store.recover_interrupted(
        automatic_settler=lambda current: settle_automatic_exit(
            store, current.job_id, gate_id="G08", reason_code="restart_after_ambiguous_work"
        )
    )
    assert recovered.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert recovered.reason_code == "restart_after_ambiguous_work"
    assert disposition(store, job.job_id)["gate_id"] == "G08"


def test_resting_automatic_jobs_are_found_for_restart_recovery(project_tmp) -> None:
    store = job_store(project_tmp)
    running = queue_candidate(store, "job-rest-running", "sdxl", candidate_review_mode="automatic")
    assert running.state is CorrectionJobState.CANDIDATE_QUEUED
    assert store.automatic_resting_jobs() == ()
    for name, mode in (("auto", "automatic"), ("human", "always_review"), ("legacy", None)):
        job = store.create_job(
            f"job-rest-{name}",
            actor_id="actor-1",
            idempotency_key=f"submit-rest-{name}",
            request_sha256=hashlib.sha256(name.encode()).hexdigest(),
            candidate_review_mode=mode,
            deadline_at=datetime.now(UTC).replace(year=2099),
        )[0]
        for state in (
            CorrectionJobState.QUEUED,
            CorrectionJobState.PLANNING,
            CorrectionJobState.AWAITING_PLAN_REVIEW,
        ):
            job = store.transition(job.job_id, state, expected_etag=job.etag)
    assert [item.job_id for item in store.automatic_resting_jobs()] == ["job-rest-auto"]


def test_authorization_scope_result_is_consistent_and_names_the_automatic_actor() -> None:
    result = AutomaticAuthorizationResult(
        authorization_ids=("auto-1", "auto-2"),
        service_ids=("sdxl", "flux"),
        capability_ids=("sdxl-capability", "flux-capability"),
        scope_expires_at="2026-10-09T00:00:00+00:00",
        protected_evidence="deployment_attests_no_masks",
        config_sha256="a" * 64,
    )
    scope = result.scope()
    assert scope["authorized_by"] == "automatic-mode"
    assert scope["protected_evidence"] == "deployment_attests_no_masks"
    assert scope["config_sha256"] == "a" * 64
    assert [item["service_id"] for item in scope["routes"]] == [  # type: ignore[index]
        "sdxl",
        "flux",
    ]
    with pytest.raises(ValueError, match="inconsistent"):
        AutomaticAuthorizationResult(
            authorization_ids=("auto-1",),
            service_ids=("sdxl", "flux"),
            capability_ids=("c",),
            scope_expires_at="x",
            protected_evidence="deployment_attests_no_masks",
            config_sha256="a" * 64,
        )
    with pytest.raises(ValueError, match="inconsistent"):
        AutomaticAuthorizationResult((), (), (), "x", "deployment_attests_no_masks", "a" * 64)
    with pytest.raises(ValueError, match="inconsistent"):
        AutomaticAuthorizationResult(("auto-1",), ("s",), ("c",), "x", "", "a" * 64)


def test_wp8_outcome_review_collapse_documented() -> None:
    """WP8 maps ``completed_unverified`` to REVIEW for every reason code and never to a pass.

    The collapse is conservative (an unverified result is not reported as completed) and
    unreachable for automatic runs because WP8 profile validation refuses automatic mode
    (tests/unit/test_wp8_evaluation.py, case ``automatic-review``). A WP8 consumer of
    automatic runs would need a distinct outcome under a new contract version.
    """

    from image_correction.wp8_contracts import Outcome, outcome_for_state

    for reason in (None, "candidate_routes_exhausted", "global_structure_check_unqualified"):
        assert outcome_for_state("completed_unverified", reason) is Outcome.REVIEW
    assert outcome_for_state("completed_unverified", None) is not Outcome.COMPLETED
