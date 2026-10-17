"""R3-AUTO-MODE attempt 2: restart recovery, cancellation and deadline precedence, fork refusal.

Requirements: R-070 (no automatic job waits for a person), R-074 (every human gate has an
automatic outcome), R-190/D-A2 (a gate before any candidate is a terminal non-success with
its own reason), PM rule 6 (never re-dispatch). Bug classes: F02 resting jobs that recovery
never settles; cancel/deadline masked as failed; F2 a person-reviewed fork under an
automatic profile.
"""

from __future__ import annotations

import asyncio
import hashlib
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_automatic_dispatch import automatic_runtime, run_to_end
from test_automatic_mode import add_candidate, disposition, visited_states
from test_candidate_coordinator import passed_result
from test_correction_jobs_api import reviewed_dispatcher
from test_correction_runtime import gate_invocation, png_bytes, request

import image_correction.correction_jobs as jobs_module
from image_correction.automatic_review import (
    AUTOMATIC_REVIEWED_FORK_UNAVAILABLE,
    AutomaticAuthorizationResult,
    AutomaticRefusal,
)
from image_correction.correction_gate import CorrectionReviewBundle
from image_correction.correction_jobs import (
    CorrectionJobLimitError,
    CorrectionJobState,
    DurableCorrectionJob,
)
from image_correction.correction_runtime import CorrectionRuntimeError

LATER_HUMAN = {"needs_review", "awaiting_route_authorization", "awaiting_candidate_review"}


def far_deadline() -> datetime:
    return datetime.now(UTC) + timedelta(hours=1)


def resting_job(
    store: Any, name: str, *, state: CorrectionJobState = CorrectionJobState.AWAITING_PLAN_REVIEW
) -> DurableCorrectionJob:
    """An automatic job left at a review pause (an older binary, or a crash after planning)."""

    job = store.create_job(
        name,
        actor_id="actor-1",
        idempotency_key=f"submit-{name}",
        request_sha256=hashlib.sha256(name.encode()).hexdigest(),
        candidate_review_mode="automatic",
        deadline_at=far_deadline(),
    )[0]
    steps = (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING)
    if state is not CorrectionJobState.PLANNING:
        steps += (state,)
    for step in steps:
        job = store.transition(job.job_id, step, expected_etag=job.etag)
    return job


def refusing_authorizer(calls: list[str]) -> Any:
    def refuse(job: DurableCorrectionJob) -> AutomaticAuthorizationResult:
        calls.append(job.job_id)
        raise AutomaticRefusal("G36", "automatic_authorization_refused")

    return refuse


async def recover_once(runtime: Any, project_tmp: Path) -> None:
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    try:
        await dispatcher.recover()
    finally:
        await dispatcher.close()


@pytest.mark.asyncio
async def test_f02_more_resting_jobs_than_dispatcher_capacity_all_settle(
    project_tmp: Path,
) -> None:
    """F02 reproduction: five resting jobs against a capacity of three used to abort startup."""

    attempts: list[str] = []
    runtime = automatic_runtime(project_tmp, [], authorizer=refusing_authorizer(attempts))
    names = [f"rest-capacity-{index}" for index in range(5)]
    for name in names:
        resting_job(runtime.store, name)
    await recover_once(runtime, project_tmp)
    for name in names:
        job = runtime.store.get_job(name)
        assert job is not None and job.state is CorrectionJobState.FAILED
        assert job.reason_code == "automatic_authorization_refused"
        assert not LATER_HUMAN & set(visited_states(runtime.store, name))
    assert sorted(attempts) == sorted(names), "each resting job is attempted exactly once"
    # A second restart finds nothing resting and settles nothing twice.
    await recover_once(runtime, project_tmp)
    assert sorted(attempts) == sorted(names)
    await runtime.close()


@pytest.mark.asyncio
async def test_f02_resting_backlog_beyond_the_recovery_bound_settles_in_batches(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F02: the store's recovery bound limits one batch, never the whole recovery."""

    attempts: list[str] = []
    runtime = automatic_runtime(project_tmp, [], authorizer=refusing_authorizer(attempts))
    names = [f"rest-bound-{index}" for index in range(7)]
    for name in names:
        resting_job(runtime.store, name)
    limits = runtime.store._limits.model_copy(update={"max_recovery_jobs": 2})
    monkeypatch.setattr(runtime.store, "_limits", limits)
    first = runtime.store.automatic_resting_jobs()
    assert len(first) == 2
    walked: list[str] = []
    cursor: str | None = None
    while batch := runtime.store.automatic_resting_jobs(after_job_id=cursor):
        walked.extend(item.job_id for item in batch)
        cursor = batch[-1].job_id
    assert walked == sorted(names, key=lambda n: (runtime.store.get_job(n).created_at, n))
    await recover_once(runtime, project_tmp)
    assert all(runtime.store.get_job(name).state is CorrectionJobState.FAILED for name in names)
    assert sorted(attempts) == sorted(names)
    await runtime.close()


@pytest.mark.asyncio
async def test_f02_a_cancel_requested_resting_job_ends_cancelled_without_a_mint(
    project_tmp: Path,
) -> None:
    attempts: list[str] = []
    runtime = automatic_runtime(project_tmp, [], authorizer=refusing_authorizer(attempts))
    job = resting_job(runtime.store, "rest-cancelled")
    other = resting_job(runtime.store, "rest-plain")
    runtime.store.request_cancel(job.job_id, expected_etag=job.etag)
    await recover_once(runtime, project_tmp)
    cancelled = runtime.store.get_job(job.job_id)
    assert cancelled is not None and cancelled.state is CorrectionJobState.CANCELLED
    assert cancelled.reason_code == "cancellation_acknowledged"
    assert attempts == [other.job_id], "a cancelled job never reaches the mint"
    assert disposition(runtime.store, job.job_id)["outcome"] == "cancelled"
    await runtime.close()


@pytest.mark.asyncio
async def test_f02_restart_runs_each_resting_job_exactly_once(project_tmp: Path) -> None:
    """No double dispatch: two planned-and-resting jobs each reach the editor once."""

    calls: list[str] = []
    runtime = automatic_runtime(project_tmp, calls)
    source = png_bytes()
    for name in ("rest-run-a", "rest-run-b"):
        correction_request = request(source).model_copy(
            update={"request_id": name, "output_dir": f"runs/{name}"}
        )
        submission = runtime.submit(
            correction_request,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key=f"submit-{name}",
            evaluated_at=datetime.now(UTC),
        )
        planned, _ = await runtime.execute_planning(
            submission, gate_invocation(project_tmp, correction_request, source)
        )
        assert planned.state is CorrectionJobState.AWAITING_PLAN_REVIEW
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    try:
        await dispatcher.recover()
        await dispatcher.recover()
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            states = [runtime.store.get_job(n) for n in ("rest-run-a", "rest-run-b")]
            if all(item is not None and item.state.is_terminal for item in states):
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("resting automatic jobs did not finish")
    finally:
        await dispatcher.close()
    assert sorted(calls) == ["route-authorization-rest-run-a", "route-authorization-rest-run-b"]
    assert all(
        runtime.store.get_job(n).state is CorrectionJobState.COMPLETED
        for n in ("rest-run-a", "rest-run-b")
    )


@pytest.mark.asyncio
async def test_f02_a_repeated_recover_never_settles_a_job_the_dispatcher_is_running(
    project_tmp: Path,
) -> None:
    """R3-CI-FIX15: the store's recovery fails every running job; a live owner is not a restart.

    Labelled double: the editor blocks until released, so the second recover() deterministically
    runs while the candidate is CANDIDATE_RUNNING (CI hit this window by scheduling alone and saw
    ``candidate_coordination_exception`` from a stale ETag after the job had been failed).
    """

    entered = threading.Event()
    release = threading.Event()
    calls: list[str] = []

    def blocking_editor(context: Any) -> Any:
        calls.append(context.authorization_id)
        entered.set()
        release.wait(30.0)
        return passed_result(context.job_id)

    runtime = automatic_runtime(project_tmp, calls, execute=blocking_editor)
    source = png_bytes()
    correction_request = request(source).model_copy(
        update={"request_id": "rest-live", "output_dir": "runs/rest-live"}
    )
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="submit-rest-live",
        evaluated_at=datetime.now(UTC),
    )
    planned, _ = await runtime.execute_planning(
        submission, gate_invocation(project_tmp, correction_request, source)
    )
    assert planned.state is CorrectionJobState.AWAITING_PLAN_REVIEW
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    try:
        await dispatcher.recover()
        assert await asyncio.get_running_loop().run_in_executor(None, entered.wait, 30.0)
        running = runtime.store.get_job("rest-live")
        assert running is not None and running.state is CorrectionJobState.CANDIDATE_RUNNING
        await dispatcher.recover()
        still = runtime.store.get_job("rest-live")
        assert still is not None and still.state is CorrectionJobState.CANDIDATE_RUNNING
        release.set()
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            job = runtime.store.get_job("rest-live")
            if job is not None and job.state.is_terminal:
                break
            await asyncio.sleep(0.01)
        else:
            raise AssertionError("the running automatic job did not finish")
    finally:
        release.set()
        await dispatcher.close()
    assert calls == ["route-authorization-rest-live"]
    final = runtime.store.get_job("rest-live")
    assert final is not None and final.state is CorrectionJobState.COMPLETED


@pytest.mark.asyncio
async def test_f02_a_failing_settlement_is_failed_closed_and_never_aborts_recovery(
    project_tmp: Path,
) -> None:
    def broken(_job: Any) -> Any:
        raise RuntimeError("labelled injected authorizer crash")

    runtime = automatic_runtime(project_tmp, [], authorizer=broken)
    names = ["rest-broken-a", "rest-broken-b"]
    for name in names:
        resting_job(runtime.store, name)
    await recover_once(runtime, project_tmp)
    for name in names:
        assert runtime.store.get_job(name).state is CorrectionJobState.FAILED
    await runtime.close()


def _ambiguous(store: Any, name: str, state: CorrectionJobState) -> DurableCorrectionJob:
    job = store.create_job(
        name,
        actor_id="actor-1",
        idempotency_key=f"submit-{name}",
        request_sha256=hashlib.sha256(name.encode()).hexdigest(),
        candidate_review_mode="automatic",
        deadline_at=far_deadline(),
    )[0]
    steps = [CorrectionJobState.QUEUED, CorrectionJobState.PLANNING]
    if state is CorrectionJobState.CANDIDATE_RUNNING:
        steps += [
            CorrectionJobState.AWAITING_PLAN_REVIEW,
            CorrectionJobState.CANDIDATE_QUEUED,
            CorrectionJobState.CANDIDATE_RUNNING,
        ]
    for step in steps:
        job = store.transition(job.job_id, step, expected_etag=job.etag)
    return job


@pytest.mark.parametrize(
    "state", [CorrectionJobState.PLANNING, CorrectionJobState.CANDIDATE_RUNNING]
)
@pytest.mark.parametrize("with_settler", [True, False])
@pytest.mark.asyncio
async def test_recovery_of_an_interrupted_cancelled_job_ends_cancelled(
    project_tmp: Path, state: CorrectionJobState, with_settler: bool
) -> None:
    runtime = automatic_runtime(project_tmp, [])
    job = _ambiguous(runtime.store, f"recover-cancel-{state.value}-{with_settler}", state)
    runtime.store.request_cancel(job.job_id, expected_etag=job.etag)
    settler = runtime.settle_recovered_automatic if with_settler else None
    (recovered,) = runtime.store.recover_interrupted(automatic_settler=settler)
    assert recovered.state is CorrectionJobState.CANCELLED
    assert recovered.reason_code == "cancellation_acknowledged"
    await runtime.close()


@pytest.mark.parametrize(
    "state", [CorrectionJobState.PLANNING, CorrectionJobState.CANDIDATE_RUNNING]
)
@pytest.mark.asyncio
async def test_recovery_of_an_interrupted_expired_job_ends_timed_out_or_unverified(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, state: CorrectionJobState
) -> None:
    runtime = automatic_runtime(project_tmp, [])
    bare = _ambiguous(runtime.store, f"recover-expired-{state.value}", state)
    kept = _ambiguous(runtime.store, f"recover-expired-kept-{state.value}", state)
    if state is CorrectionJobState.CANDIDATE_RUNNING:
        add_candidate(runtime.store, kept.job_id, 0)
    monkeypatch.setattr(
        jobs_module.DurableCorrectionJob, "deadline_expired", property(lambda _self: True)
    )
    results = {
        item.job_id: item
        for item in runtime.store.recover_interrupted(
            automatic_settler=runtime.settle_recovered_automatic
        )
    }
    assert results[bare.job_id].state is CorrectionJobState.TIMED_OUT
    assert results[bare.job_id].reason_code == "job_deadline_exceeded"
    expected = (
        CorrectionJobState.COMPLETED_UNVERIFIED
        if state is CorrectionJobState.CANDIDATE_RUNNING
        else CorrectionJobState.TIMED_OUT
    )
    assert results[kept.job_id].state is expected
    await runtime.close()


@pytest.mark.asyncio
async def test_recovery_of_more_interrupted_automatic_jobs_than_the_bound_settles_all(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runtime = automatic_runtime(project_tmp, [])
    names = [f"recover-many-{index}" for index in range(5)]
    for name in names:
        _ambiguous(runtime.store, name, CorrectionJobState.CANDIDATE_RUNNING)
    monkeypatch.setattr(
        runtime.store, "_limits", runtime.store._limits.model_copy(update={"max_recovery_jobs": 2})
    )
    recovered = runtime.store.recover_interrupted(
        automatic_settler=runtime.settle_recovered_automatic
    )
    assert sorted(item.job_id for item in recovered) == sorted(names)
    assert all(item.state is CorrectionJobState.FAILED for item in recovered)
    # The human-mode bound is unchanged: more interrupted human jobs than the bound refuse.
    for index in range(3):
        store = runtime.store
        job = store.create_job(
            f"recover-human-{index}",
            actor_id="actor-1",
            idempotency_key=f"submit-recover-human-{index}",
            request_sha256=hashlib.sha256(f"human-{index}".encode()).hexdigest(),
            deadline_at=far_deadline(),
        )[0]
        for step in (CorrectionJobState.QUEUED, CorrectionJobState.PLANNING):
            job = store.transition(job.job_id, step, expected_etag=job.etag)
    with pytest.raises(CorrectionJobLimitError):
        runtime.store.recover_interrupted()
    await runtime.close()


# --- cancel and deadline precedence at the mint ------------------------------------------


def _mint_runtime(project_tmp: Path, authorizer: Any):
    runtime = automatic_runtime(project_tmp, [], authorizer=authorizer)
    return runtime


@pytest.mark.asyncio
async def test_cancel_before_the_mint_ends_cancelled_and_never_mints(project_tmp: Path) -> None:
    attempts: list[str] = []
    runtime = _mint_runtime(project_tmp, refusing_authorizer(attempts))
    job = resting_job(runtime.store, "mint-cancel-before")
    runtime.store.request_cancel(job.job_id, expected_etag=job.etag)
    settled = runtime.authorize_automatically(job.job_id)
    assert settled.state is CorrectionJobState.CANCELLED
    assert settled.reason_code == "cancellation_acknowledged"
    assert attempts == []
    await runtime.close()


@pytest.mark.asyncio
async def test_deadline_before_the_mint_ends_timed_out_and_never_mints(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    attempts: list[str] = []
    runtime = _mint_runtime(project_tmp, refusing_authorizer(attempts))
    job = resting_job(runtime.store, "mint-deadline-before")
    monkeypatch.setattr(
        jobs_module.DurableCorrectionJob, "deadline_expired", property(lambda _self: True)
    )
    settled = runtime.authorize_automatically(job.job_id)
    assert settled.state is CorrectionJobState.TIMED_OUT
    assert settled.reason_code == "job_deadline_exceeded"
    assert attempts == []
    record = disposition(runtime.store, job.job_id)
    assert record["reason_codes"][0] == "job_deadline_exceeded"
    await runtime.close()


@pytest.mark.parametrize("outcome", ["raises", "refuses", "returns"])
@pytest.mark.asyncio
async def test_cancel_during_the_mint_wins_over_the_mint_outcome(
    project_tmp: Path, outcome: str
) -> None:
    """The mint (SAM spend) outlives the request: a cancel that lands meanwhile still wins."""

    holder: dict[str, Any] = {}
    calls: list[str] = []

    def mint(job: DurableCorrectionJob) -> AutomaticAuthorizationResult:
        runtime = holder["runtime"]
        runtime.store.request_cancel(job.job_id, expected_etag=job.etag)
        if outcome == "raises":
            raise RuntimeError("labelled injected mint crash")
        if outcome == "refuses":
            raise AutomaticRefusal("G30", "automatic_sam_selection_ambiguous")
        return AutomaticAuthorizationResult(
            authorization_ids=("auto-unused",),
            service_ids=("sdxl",),
            capability_ids=("sdxl-capability",),
            scope_expires_at=far_deadline().isoformat(),
            protected_evidence="deployment_attests_no_masks",
            config_sha256="a" * 64,
        )

    runtime = automatic_runtime(project_tmp, calls, authorizer=mint)
    holder["runtime"] = runtime
    job = resting_job(runtime.store, f"mint-cancel-during-{outcome}")
    settled = runtime.authorize_automatically(job.job_id)
    assert settled.state is CorrectionJobState.CANCELLED
    assert settled.reason_code == "cancellation_acknowledged"
    assert calls == [], "no editor is dispatched for a cancelled job"
    assert not LATER_HUMAN & set(visited_states(runtime.store, job.job_id))
    await runtime.close()


@pytest.mark.parametrize(
    ("gate", "reason", "state"),
    [
        ("G30", "automatic_sam_selection_ambiguous", CorrectionJobState.TIMED_OUT),
        ("G36", "automatic_authorization_refused", CorrectionJobState.TIMED_OUT),
        ("G34", "global_edit_not_permitted", CorrectionJobState.FAILED),
    ],
)
@pytest.mark.asyncio
async def test_deadline_during_the_mint_times_out_except_for_a_hard_refusal(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    gate: str,
    reason: str,
    state: CorrectionJobState,
) -> None:
    def mint(_job: DurableCorrectionJob) -> AutomaticAuthorizationResult:
        monkeypatch.setattr(
            jobs_module.DurableCorrectionJob, "deadline_expired", property(lambda _self: True)
        )
        raise AutomaticRefusal(gate, reason)

    runtime = automatic_runtime(project_tmp, [], authorizer=mint)
    job = resting_job(runtime.store, f"mint-deadline-during-{gate}")
    monkeypatch.setattr(
        jobs_module.DurableCorrectionJob, "deadline_expired", property(lambda _self: False)
    )
    settled = runtime.authorize_automatically(job.job_id)
    assert settled.state is state
    await runtime.close()


@pytest.mark.asyncio
async def test_cancel_during_the_editor_run_is_not_masked_by_a_later_gate(
    project_tmp: Path,
) -> None:
    """A cancel that lands during dispatch ends cancelled, not failed/unverified."""

    holder: dict[str, Any] = {}

    def execute(context: Any) -> Any:
        from test_candidate_coordinator import passed_result

        runtime = holder["runtime"]
        job = runtime.store.get_job(context.job_id)
        runtime.store.request_cancel(job.job_id, expected_etag=job.etag)
        return passed_result(context.job_id)

    runtime = automatic_runtime(project_tmp, [], execute=execute)
    holder["runtime"] = runtime
    final = await run_to_end(runtime, project_tmp, "cancel-during-editor")
    assert final.state is CorrectionJobState.CANCELLED
    assert final.reason_code == "cancellation_acknowledged"


@pytest.mark.asyncio
async def test_a_cancel_between_decision_and_settlement_is_not_overwritten(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stale-ETag guard: the coordinator settles on the snapshot it decided on.

    A cancel lands after the candidate was judged (the label points at the last
    decision input read before the exit). The coordinator raises a conflict instead of
    overwriting; the runtime wrapper then ends the job cancelled.
    """

    from test_automatic_coordinator import build
    from test_candidate_coordinator import job_store

    from image_correction.correction_jobs import CorrectionJobConflictError

    store = job_store(project_tmp)
    job, coordinator, _ = build(store, "etag-guard", ("not_completed",))

    def cancel_then_false(self: Any, job_id: str, service_id: str) -> bool:
        current = store.get_job(job_id)
        store.request_cancel(job_id, expected_etag=current.etag)
        return False

    monkeypatch.setattr(type(coordinator), "_requires_final_count", cancel_then_false)
    with pytest.raises(CorrectionJobConflictError, match="ETag is stale"):
        await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    stopped = store.get_job(job.job_id)
    assert stopped is not None and not stopped.state.is_terminal and stopped.cancel_requested


# --- F2: a person-reviewed fork under an automatic profile -----------------------------------


@pytest.mark.asyncio
async def test_runtime_refuses_a_reviewed_fork_under_an_automatic_profile(
    project_tmp: Path,
) -> None:
    runtime = automatic_runtime(project_tmp, [])
    source = png_bytes()
    child_request = request(source).model_copy(
        update={"request_id": "fork-automatic", "output_dir": "runs/fork-automatic"}
    )
    with pytest.raises(CorrectionRuntimeError, match=AUTOMATIC_REVIEWED_FORK_UNAVAILABLE):
        runtime.submit_reviewed_fork(
            child_request,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="fork-automatic",
            evaluated_at=datetime.now(UTC),
            lineage_payload=b"{}",
            review_bundle=CorrectionReviewBundle.model_construct(),
        )
    assert runtime.store.get_job("fork-automatic") is None, "refused before any durable write"
    await runtime.close()


@pytest.mark.asyncio
async def test_import_of_a_queued_automatic_child_fails_it_with_the_gate_reason(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Defence in depth: a child that froze the automatic mode never rests at plan review."""

    runtime = automatic_runtime(project_tmp, [])
    source = png_bytes()
    submission = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="fork-queued-automatic",
        evaluated_at=datetime.now(UTC),
    )
    job = submission.job
    assert job.state is CorrectionJobState.QUEUED and job.candidate_review_mode == "automatic"
    monkeypatch.setattr(
        runtime,
        "_decode_fork_lineage",
        lambda _payload: SimpleNamespace(placement_proposal_id=None, ledger_review=None),
    )
    with pytest.raises(CorrectionRuntimeError, match=AUTOMATIC_REVIEWED_FORK_UNAVAILABLE):
        runtime.import_reviewed_fork(
            job.job_id,
            expected_etag=job.etag,
            lineage_payload=b"{}",
            review_bundle=CorrectionReviewBundle.model_construct(),
            evaluated_at=datetime.now(UTC),
        )
    failed = runtime.store.get_job(job.job_id)
    assert failed is not None and failed.state is CorrectionJobState.FAILED
    assert failed.reason_code == AUTOMATIC_REVIEWED_FORK_UNAVAILABLE
    await runtime.close()


@pytest.mark.asyncio
async def test_planning_outcome_ambiguous_settles_with_gate_g04(project_tmp: Path) -> None:
    """G04: an ambiguous planning outcome of an automatic job is terminal, not a review."""

    runtime = automatic_runtime(project_tmp, [])
    job = resting_job(runtime.store, "planning-ambiguous", state=CorrectionJobState.PLANNING)
    settled = runtime._transition_planning_ambiguous(job)
    assert settled.state is CorrectionJobState.FAILED
    assert settled.reason_code == "planning_outcome_ambiguous"
    recorded = disposition(runtime.store, job.job_id)
    assert recorded["gate_id"] == "G04" and recorded["passed_automated_checks"] is False
    assert not LATER_HUMAN & set(visited_states(runtime.store, job.job_id))
    await runtime.close()
