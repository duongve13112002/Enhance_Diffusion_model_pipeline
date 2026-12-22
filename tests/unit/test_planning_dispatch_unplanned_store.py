"""Decision 1050 path B (T3): what the job store and a restart do with a plan-less dispatch."""

from __future__ import annotations

from dataclasses import replace

import pytest
from test_automatic_coordinator import behaviour
from test_automatic_recovery_and_stops import _ambiguous, automatic_runtime
from test_candidate_coordinator import job_store, queue_candidate, route, settings

from image_correction.candidate_coordinator import CandidateCoordinator
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.planning_dispatch import REFUSED_RECORD_INVALID


def test_the_record_kind_is_stored_and_read_back_by_a_reopened_store(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "pd-kind", "route0", candidate_review_mode="automatic")
    record, created = store.add_artifact(
        job.job_id, CorrectionArtifactKind.UNPLANNED_DISPATCH, "application/json", b"{}"
    )
    assert created
    reopened = job_store(project_tmp)
    kinds = [item.kind for item in reopened.artifacts_for_job(job.job_id)]
    assert kinds.count(CorrectionArtifactKind.UNPLANNED_DISPATCH) == 1
    assert reopened.read_artifact(record.artifact_id) == b"{}"


@pytest.mark.asyncio
async def test_a_record_on_a_job_that_is_not_automatic_sends_nothing(project_tmp) -> None:
    """Admission never writes one; if it exists all the same, the job fails with no call."""

    store = job_store(project_tmp)
    job = queue_candidate(store, "pd-manual", "route0")
    store.add_artifact(
        job.job_id, CorrectionArtifactKind.UNPLANNED_DISPATCH, "application/json", b"{}"
    )
    calls: list[str] = []
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            replace(
                route("route0", behaviour("passed", calls), lambda: None), single_dispatch=True
            ),
        ),
        settings=settings("route0"),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == REFUSED_RECORD_INVALID
    assert calls == []


@pytest.mark.asyncio
async def test_a_restart_while_the_dispatch_runs_never_sends_again(project_tmp) -> None:
    calls: list[str] = []
    runtime = automatic_runtime(project_tmp, calls)
    job = _ambiguous(runtime.store, "pd-restart", CorrectionJobState.CANDIDATE_RUNNING)
    runtime.store.add_artifact(
        job.job_id, CorrectionArtifactKind.UNPLANNED_DISPATCH, "application/json", b"{}"
    )
    (recovered,) = runtime.store.recover_interrupted(
        automatic_settler=runtime.settle_recovered_automatic
    )
    assert recovered.state is CorrectionJobState.FAILED
    assert recovered.reason_code == "restart_after_ambiguous_work"
    # A second recovery finds a terminal job: nothing is queued and nothing is sent.
    assert (
        runtime.store.recover_interrupted(automatic_settler=runtime.settle_recovered_automatic)
        == ()
    )
    assert calls == []
    await runtime.close()
