"""R3-AUTO-MODE attempt 2: mandatory-aware ranking, store edges and the reserved identity.

Requirements: R-070, R-072 (unverified is returned, never passed), R-074 (every human gate has
an automatic outcome), R-189/D-A1 (bounded automatic grant), PM rules 1 and 4 (decision 195).
Bug classes: F1 ranking ignores frozen mandatory flags; F6 unverified delivery without a
retained candidate; F7 the automatic identity namespace is reachable from human paths.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_automatic_mode import add_candidate, automatic_running_job, disposition
from test_candidate_coordinator import job_store, queue_candidate

import image_correction.correction_jobs as jobs_module
from image_correction.automatic_review import (
    AUTOMATIC_GATES,
    AUTOMATIC_REVIEWER_ID,
    AutomaticReviewError,
    CandidateRanking,
    automatic_grant_expiry,
    is_reserved_reviewer_id,
    rank_candidates,
    settle_automatic_exit,
)
from image_correction.correction_jobs import (
    CorrectionJobConflictError,
    CorrectionJobState,
)


def _statuses_report(job_id: str, statuses: tuple[str, ...], optional: tuple[str, ...]) -> dict:
    """Per-id statuses; ``optional`` ids are frozen non-mandatory."""

    from test_automatic_mode import _report

    base = _report(job_id, satisfied=1)
    checks = [
        {"requirement_id": f"q{index}", "status": status, "evidence": "e"}
        for index, status in enumerate(statuses)
    ]
    base["visual_report"]["payload"]["checks"] = checks
    base["frozen_registries"]["requirements"] = [
        {
            "requirement_id": item["requirement_id"],
            "mandatory": item["requirement_id"] not in optional,
            "applicable": item["status"] != "not_applicable",
        }
        for item in checks
    ]
    return base


def _add_statuses(store, job_id, ordinal, statuses, optional=()):
    import json

    from image_correction.correction_jobs import CandidateAttemptRecord, CorrectionArtifactKind

    data = json.dumps(_statuses_report(job_id, statuses, optional)).encode()
    artifact, _ = store.add_artifact(
        job_id, CorrectionArtifactKind.FINAL_REPORT, "application/json", data
    )
    store.record_candidate(
        CandidateAttemptRecord(
            job_id=job_id,
            ordinal=ordinal,
            service_id="sdxl",
            pipeline_status="not_completed",
            result_sha256=artifact.sha256,
            result_artifact_id=artifact.artifact_id,
            raw_candidate_artifact_id=None,
            reason_codes=("candidate_rejected_by_gate",),
            production_eligible=True,
            evaluation_only=False,
            reviewable=True,
            created_at=datetime.now(UTC),
        )
    )


def test_ranking_counts_satisfied_mandatory_checks_not_optional_ones(project_tmp) -> None:
    """F1: two satisfied optional checks must not outrank one satisfied mandatory check."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-f1-rank")
    _add_statuses(
        store, job.job_id, 0, ("violated", "satisfied", "satisfied"), optional=("q1", "q2")
    )
    _add_statuses(
        store, job.job_id, 1, ("satisfied", "violated", "violated"), optional=("q1", "q2")
    )
    pool = rank_candidates(store, job.job_id)
    assert pool.best is not None and pool.best.ordinal == 1
    assert [item.mandatory_satisfied for item in pool.ranked] == [1, 0]
    assert [item.requirements_satisfied for item in pool.ranked] == [1, 2]


def test_a_violated_optional_check_is_not_a_mandatory_defect(project_tmp) -> None:
    """F1: the reason codes name a mandatory violation only when a mandatory check failed."""

    store = job_store(project_tmp)
    optional_only = automatic_running_job(store, "job-f1-optional")
    _add_statuses(store, optional_only.job_id, 0, ("satisfied", "violated"), optional=("q1",))
    settled = settle_automatic_exit(
        store, optional_only.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    assert settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
    record = disposition(store, optional_only.job_id)
    assert record["defect_reasons"] == []
    assert "mandatory_requirement_violated" not in record["reason_codes"]
    assert record["delivered_candidate"]["violated_requirement_ids"] == ["q1"]
    mandatory = automatic_running_job(store, "job-f1-mandatory")
    _add_statuses(store, mandatory.job_id, 0, ("violated", "satisfied"), optional=("q1",))
    settle_automatic_exit(
        store, mandatory.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    assert disposition(store, mandatory.job_id)["defect_reasons"] == [
        "mandatory_requirement_violated"
    ]


def test_an_optional_preservation_failure_is_recorded_but_not_a_defect(project_tmp) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-f1-preservation")
    add_candidate(store, job.job_id, 0, preservation_failed=1, optional_preservation=("p0",))
    settle_automatic_exit(
        store, job.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    record = disposition(store, job.job_id)
    assert record["defect_reasons"] == []
    assert record["delivered_candidate"]["failed_preservation_ids"] == ["p0"]
    assert record["delivered_candidate"]["mandatory_preservation_failed"] == 0
    mandatory = automatic_running_job(store, "job-f1-preservation-mandatory")
    add_candidate(store, mandatory.job_id, 0, preservation_failed=1)
    settle_automatic_exit(
        store, mandatory.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    assert disposition(store, mandatory.job_id)["defect_reasons"] == ["preservation_check_failed"]


def test_a_report_without_matching_frozen_registries_is_excluded_never_guessed(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-f1-registries")
    add_candidate(store, job.job_id, 0, registries=False)
    add_candidate(store, job.job_id, 1, candidate_sha="a" * 64, satisfied=2)

    # A registry that does not cover the stored checks is as unprovable as a missing one.
    def drop_one(report: dict) -> None:
        report["frozen_registries"]["requirements"].pop()

    add_candidate(store, job.job_id, 2, candidate_sha="b" * 64, satisfied=3, mutate=drop_one)

    def flip_applicability(report: dict) -> None:
        report["frozen_registries"]["requirements"][0]["applicable"] = False

    add_candidate(
        store, job.job_id, 3, candidate_sha="c" * 64, satisfied=4, mutate=flip_applicability
    )
    pool = rank_candidates(store, job.job_id)
    assert [item.ordinal for item in pool.ranked] == [1]
    assert dict(pool.excluded) == {
        0: "report_unverified",
        2: "report_unverified",
        3: "report_unverified",
    }


def _ranking(ordinal: int, satisfied: int, total: int, drift: float | None) -> CandidateRanking:
    return CandidateRanking(
        ordinal=ordinal,
        service_id="sdxl",
        pipeline_status="not_completed",
        requirements_total=total,
        requirements_satisfied=satisfied,
        requirements_violated=0,
        requirements_unverifiable=0,
        mandatory_total=total,
        mandatory_satisfied=satisfied,
        mandatory_violated=0,
        mandatory_unverifiable=0,
        preservation_failed=0,
        mandatory_preservation_failed=0,
        preservation_unverifiable=0,
        outside_support_change_ratio=drift,
        candidate_sha256=None,
        result_artifact_id="a",
        result_sha256="0" * 64,
        violated_requirement_ids=(),
        failed_preservation_ids=(),
        verifier=None,
    )


@given(
    pool=st.lists(
        st.tuples(
            st.integers(0, 5),
            st.integers(0, 5),
            st.one_of(st.none(), st.floats(0, 1, allow_nan=False)),
        ).filter(lambda item: item[0] <= item[1]),
        min_size=1,
        max_size=5,
    ),
    data=st.data(),
)
def test_property_the_winner_has_most_mandatory_satisfied_and_ignores_input_order(
    pool, data
) -> None:
    """F1 invariant: the winner maximizes mandatory satisfied, whatever the order given."""

    rankings = [
        _ranking(ordinal, satisfied, total, drift)
        for ordinal, (satisfied, total, drift) in enumerate(pool)
    ]
    shuffled = data.draw(st.permutations(rankings))
    winner = min(shuffled, key=lambda item: item.sort_key)
    assert winner.mandatory_satisfied == max(item.mandatory_satisfied for item in rankings)
    assert winner == min(rankings, key=lambda item: item.sort_key)


# A continuation (PROCEED) gate never settles a job, so only settling gates are parametrized.
SETTLING_GATES = sorted(
    key for key, gate in AUTOMATIC_GATES.items() if gate.outcome.value != "proceed"
)


@pytest.mark.parametrize("origin", sorted(jobs_module._AUTOMATIC_EXTRA_TRANSITIONS, key=str))
def test_unverified_delivery_needs_a_retained_reviewable_production_candidate(
    project_tmp, monkeypatch: pytest.MonkeyPatch, origin: CorrectionJobState
) -> None:
    """F6: every direct COMPLETED_UNVERIFIED edge is guarded in the store, not only by callers."""

    store = job_store(project_tmp)
    cases = {
        "none": None,
        "not_reviewable": {"reviewable": False},
        "not_production": {"production_eligible": False},
        "evaluation_only": {"evaluation_only": True, "production_eligible": False},
        "good": {},
    }
    for label, spec in cases.items():
        job_id = f"job-edge-{origin.value}-{label}"
        job = queue_candidate(store, job_id, "sdxl", candidate_review_mode="automatic")
        if origin is not CorrectionJobState.CANDIDATE_QUEUED:
            # Labelled legacy simulation: lift the store guard only to build the old row.
            monkeypatch.setattr(jobs_module, "_AUTOMATIC_FORBIDDEN_TARGETS", frozenset())
            if origin is not CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION:
                job = store.transition(
                    job.job_id, CorrectionJobState.CANDIDATE_RUNNING, expected_etag=job.etag
                )
            job = store.transition(job.job_id, origin, expected_etag=job.etag)
            monkeypatch.undo()
        if spec is not None:
            add_candidate(store, job_id, 0, **spec)
        if label == "good":
            done = store.transition(
                job.job_id, CorrectionJobState.COMPLETED_UNVERIFIED, expected_etag=job.etag
            )
            assert done.state is CorrectionJobState.COMPLETED_UNVERIFIED
        else:
            with pytest.raises(CorrectionJobConflictError, match="retained reviewable"):
                store.transition(
                    job.job_id, CorrectionJobState.COMPLETED_UNVERIFIED, expected_etag=job.etag
                )
            assert store.get_job(job_id).state is origin


def test_settlement_never_leaves_the_job_running_when_the_store_refuses_delivery(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F6: a placement-proof refusal on the unverified edge ends the job failed, not running."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-f6-fallback")
    add_candidate(store, job.job_id, 0)
    original = store._placement_transition

    def refuse_delivery(  # type: ignore[no-untyped-def]
        connection,
        current,
        to_state,
        candidate_index,
        now,
    ):
        if to_state is CorrectionJobState.COMPLETED_UNVERIFIED:
            raise CorrectionJobConflictError("placement child is cancelled or expired")
        return original(connection, current, to_state, candidate_index, now)

    # Labelled double of the placement-proof refusal (a real placement child needs a
    # published proposal and an accepted decision; the store hook is the same one).
    monkeypatch.setattr(store, "_placement_transition", refuse_delivery)
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G25", reason_code="candidate_routes_exhausted"
    )
    assert settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == "candidate_routes_exhausted"
    record = disposition(store, job.job_id)
    assert record["outcome"] == "terminal" and record["delivered_candidate"] is None
    assert "candidate_not_deliverable" in record["reason_codes"]


def test_a_stale_etag_is_a_conflict_never_an_overwrite(project_tmp) -> None:
    """The human path's guard: a settlement decided on a snapshot cannot overwrite a change."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-etag")
    add_candidate(store, job.job_id, 0)
    cancelling = store.request_cancel(job.job_id, expected_etag=job.etag)
    with pytest.raises(CorrectionJobConflictError, match="ETag is stale"):
        settle_automatic_exit(
            store,
            job.job_id,
            gate_id="G25",
            reason_code="candidate_routes_exhausted",
            expected_etag=job.etag,
        )
    assert store.get_job(job.job_id) == cancelling
    # With the current snapshot the cancellation wins over the gate.
    settled = settle_automatic_exit(
        store,
        job.job_id,
        gate_id="G25",
        reason_code="candidate_routes_exhausted",
        expected_etag=cancelling.etag,
    )
    assert settled.state is CorrectionJobState.CANCELLED
    assert settled.reason_code == "cancellation_acknowledged"
    assert disposition(store, job.job_id)["outcome"] == "cancelled"


@pytest.mark.parametrize("gate", SETTLING_GATES)
def test_cancellation_wins_over_every_settling_gate(project_tmp, gate: str) -> None:
    """Cancel/deadline masking class: no gate turns a cancelled job into failed/unverified."""

    store = job_store(project_tmp)
    job = automatic_running_job(store, f"job-cancel-{gate}")
    add_candidate(store, job.job_id, 0)
    cancelling = store.request_cancel(job.job_id, expected_etag=job.etag)
    settled = settle_automatic_exit(
        store, cancelling.job_id, gate_id=gate, reason_code="automatic_gate_reason"
    )
    assert settled.state is CorrectionJobState.CANCELLED
    assert settled.reason_code == "cancellation_acknowledged"


@pytest.mark.parametrize("gate", SETTLING_GATES)
def test_an_expired_deadline_ends_timed_out_except_for_a_hard_refusal(
    project_tmp, monkeypatch: pytest.MonkeyPatch, gate: str
) -> None:
    from image_correction.automatic_review import GateOutcome

    outcome = AUTOMATIC_GATES[gate].outcome
    store = job_store(project_tmp)
    job = automatic_running_job(store, f"job-deadline-{gate}")
    add_candidate(store, job.job_id, 0)
    monkeypatch.setattr(
        jobs_module.DurableCorrectionJob, "deadline_expired", property(lambda _self: True)
    )
    settled = settle_automatic_exit(
        store, job.job_id, gate_id=gate, reason_code="automatic_gate_reason"
    )
    if outcome is GateOutcome.HARD_REFUSAL:
        assert settled.state is CorrectionJobState.FAILED
    elif outcome is GateOutcome.UNVERIFIED_ELSE_TERMINAL:
        # A deliverable candidate survives the deadline: it is returned, never dropped.
        assert settled.state is CorrectionJobState.COMPLETED_UNVERIFIED
    else:
        assert settled.state is CorrectionJobState.TIMED_OUT
        assert settled.reason_code == "job_deadline_exceeded"


def test_a_deadline_without_a_deliverable_candidate_times_out(
    project_tmp, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-deadline-empty")
    monkeypatch.setattr(
        jobs_module.DurableCorrectionJob, "deadline_expired", property(lambda _self: True)
    )
    settled = settle_automatic_exit(
        store, job.job_id, gate_id="G14", reason_code="candidate_outcome_ambiguous"
    )
    assert settled.state is CorrectionJobState.TIMED_OUT
    record = disposition(store, job.job_id)
    assert record["outcome"] == "timed_out" and record["passed_automated_checks"] is False


def test_legacy_rows_without_a_frozen_mode_keep_their_human_states(project_tmp) -> None:
    """F04: ``candidate_review_mode IS NULL`` is a pre-automatic row; it is never re-moded.

    Automatic behaviour needs the frozen value ``automatic`` on the job itself. A NULL row
    (created before the column existed) keeps the human edges and recovery even when the
    deployment profile is now automatic, and the automatic settler refuses it.
    """

    store = job_store(project_tmp)
    job = automatic_running_job(store, "job-null-mode", None)
    assert job.candidate_review_mode is None
    with pytest.raises(AutomaticReviewError, match="only an automatic job"):
        settle_automatic_exit(store, job.job_id, gate_id="G05", reason_code="x_reason")
    paused = store.transition(
        job.job_id,
        CorrectionJobState.AWAITING_CANDIDATE_REVIEW,
        expected_etag=job.etag,
        reason_code="candidate_review_required",
    )
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert store.automatic_resting_jobs() == ()
    other = automatic_running_job(store, "job-null-recover", None)
    recovered = {item.job_id: item for item in store.recover_interrupted()}
    assert recovered[other.job_id].state is CorrectionJobState.NEEDS_REVIEW


@given(
    destination=st.one_of(
        st.none(),
        st.datetimes(
            min_value=datetime(2026, 1, 1), max_value=datetime(2100, 1, 1), timezones=st.just(UTC)
        ),
    ),
    deadline=st.datetimes(
        min_value=datetime(2026, 1, 1), max_value=datetime(2100, 1, 1), timezones=st.just(UTC)
    ),
)
def test_property_a_grant_never_outlives_the_job_deadline_or_destination_rights(
    destination, deadline
) -> None:
    """F3 invariant: the stored expiry is the earlier of destination rights and the deadline."""

    expiry = automatic_grant_expiry(destination, deadline)
    assert expiry <= deadline
    assert destination is None or expiry <= destination
    assert expiry in {deadline, destination}


@given(
    base=st.sampled_from([AUTOMATIC_REVIEWER_ID, "auto-abc", "auto-", "AUTO-x", "Automatic-Mode"]),
    pad=st.sampled_from(["", " ", "\t"]),
)
def test_property_every_spelling_of_the_automatic_namespace_is_reserved(base, pad) -> None:
    assert is_reserved_reviewer_id(f"{pad}{base}{pad}")


@pytest.mark.parametrize(
    "value",
    [
        "\uff21\uff35\uff34\uff2f-width",
        "automatic-mode",
        "AUTOMATIC-MODE",
        "auto-1",
        " auto-1",
        "Auto-1",
    ],
)
def test_unicode_and_case_variants_are_reserved(value: str) -> None:
    assert is_reserved_reviewer_id(value)


@pytest.mark.parametrize(
    "value", ["reviewer-1", "operator", "autonomy-team", "automatic", "mode-auto", "a-auto-1"]
)
def test_ordinary_human_identities_are_not_reserved(value: str) -> None:
    assert not is_reserved_reviewer_id(value)


def test_grant_expiry_picks_the_earlier_bound() -> None:
    now = datetime.now(UTC)
    assert automatic_grant_expiry(None, now) == now
    assert automatic_grant_expiry(now + timedelta(hours=1), now) == now
    assert automatic_grant_expiry(now - timedelta(hours=1), now) == now - timedelta(hours=1)
