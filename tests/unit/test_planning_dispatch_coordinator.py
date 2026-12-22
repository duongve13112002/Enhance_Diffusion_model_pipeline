"""Decision 1048 path A (T2): a planning dispatch job reaches the editor exactly once.

A job whose stored plan review bundle carries a ``planning_dispatch`` record runs on the first
eligible route only if that route caps its attempt at one editor call, is never passed, and ends
at gate G40 ``UNVERIFIED_ELSE_TERMINAL`` after its one candidate. Routes are labelled doubles.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from test_automatic_coordinator import automatic_settings, behaviour, build
from test_automatic_mode import disposition
from test_candidate_coordinator import job_store, queue_candidate, route

from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateCoordinatorError,
    CandidateReviewMode,
)
from image_correction.correction_jobs import CorrectionArtifactKind, CorrectionJobState
from image_correction.deliverable_label import REASON_PLANNING_DISPATCH_OPEN_QUESTIONS
from image_correction.planning_dispatch import (
    OPEN_QUESTION_TRIGGER,
    REFUSED_SINGLE_DISPATCH_UNSUPPORTED,
)


def _store_dispatch_bundle(store, job_id: str, payload: bytes | None = None) -> None:
    """The stored bundle bytes the coordinator reads; only the record's presence matters."""

    body = payload or json.dumps({"planning_dispatch": {"path": "open_questions"}}).encode()
    store.add_artifact(job_id, CorrectionArtifactKind.PLAN_REVIEW_BUNDLE, "application/json", body)


def _single(coordinator: CandidateCoordinator) -> CandidateCoordinator:
    """Mark every route of a built coordinator as one that caps an attempt at one call."""

    routes = tuple(replace(item, single_dispatch=True) for item in coordinator._routes)
    return CandidateCoordinator(
        store=coordinator._store, routes=routes, settings=coordinator._settings
    )


@pytest.mark.asyncio
async def test_a_dispatch_job_calls_the_editor_once_and_ends_g40_unverified(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "pd-pass", ("passed", "passed"))
    _store_dispatch_bundle(store, job.job_id)
    final = await _single(coordinator).run_until_pause(job.job_id, expected_etag=job.etag)
    # A candidate every check passed is still never a pass for a dispatch job.
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == REASON_PLANNING_DISPATCH_OPEN_QUESTIONS
    assert calls == ["route0"]
    record = disposition(store, job.job_id)
    assert record["gate_id"] == "G40"
    assert record["passed_automated_checks"] is False
    assert set(OPEN_QUESTION_TRIGGER) <= set(record["reason_codes"])


@pytest.mark.asyncio
async def test_a_failed_dispatch_never_tries_a_second_route(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "pd-tech", ("technical_failure", "passed"))
    _store_dispatch_bundle(store, job.job_id)
    final = await _single(coordinator).run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == ["route0"]
    assert final.state in {CorrectionJobState.FAILED, CorrectionJobState.COMPLETED_UNVERIFIED}
    assert final.state is not CorrectionJobState.COMPLETED


@pytest.mark.asyncio
async def test_a_violated_dispatch_is_delivered_unverified_from_its_one_call(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "pd-violated", ("violated", "passed"))
    _store_dispatch_bundle(store, job.job_id)
    final = await _single(coordinator).run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert calls == ["route0"]


@pytest.mark.asyncio
async def test_a_route_without_the_single_call_cap_receives_nothing(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "pd-uncapped", ("passed",))
    _store_dispatch_bundle(store, job.job_id)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == []
    assert final.state is CorrectionJobState.FAILED
    assert final.reason_code == REFUSED_SINGLE_DISPATCH_UNSUPPORTED


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [b"not json", b"[]", b'{"planning_dispatch": 1}'])
async def test_an_unreadable_bundle_counts_as_a_dispatch(project_tmp, payload) -> None:
    """Fail closed: a bundle the coordinator cannot read never unlocks rounds or a pass."""

    store = job_store(project_tmp)
    job, coordinator, calls = build(store, f"pd-bad-{len(payload)}", ("passed", "passed"))
    _store_dispatch_bundle(store, job.job_id, payload)
    final = await _single(coordinator).run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert calls == ["route0"]


@pytest.mark.asyncio
async def test_a_bundle_without_the_record_keeps_the_ordinary_pass(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "pd-none", ("passed",))
    _store_dispatch_bundle(store, job.job_id, json.dumps({"bundle_id": "x"}).encode())
    final = await _single(coordinator).run_until_pause(job.job_id, expected_etag=job.etag)
    assert final.state is CorrectionJobState.COMPLETED
    assert calls == ["route0"]


@pytest.mark.asyncio
async def test_the_executor_is_told_to_cap_the_attempt(project_tmp) -> None:
    store = job_store(project_tmp)
    seen: list[bool] = []
    calls: list[str] = []
    inner = behaviour("passed", calls)

    def execute(context):
        seen.append(context.single_editor_dispatch)
        return inner(context)

    job = queue_candidate(store, "pd-context", "route0", candidate_review_mode="automatic")
    _store_dispatch_bundle(store, job.job_id)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(replace(route("route0", execute, lambda: None), single_dispatch=True),),
        settings=automatic_settings("route0"),
    )
    await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert seen == [True]


@pytest.mark.asyncio
async def test_cancel_before_dispatch_sends_nothing(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "pd-cancel", ("passed",))
    _store_dispatch_bundle(store, job.job_id)
    store.request_cancel(job.job_id, expected_etag=job.etag)
    current = store.get_job(job.job_id)
    assert current is not None
    final = await _single(coordinator).run_until_pause(job.job_id, expected_etag=current.etag)
    assert calls == []
    assert final.state is not CorrectionJobState.COMPLETED


@pytest.mark.asyncio
async def test_a_settled_dispatch_job_is_never_run_again(project_tmp) -> None:
    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "pd-restart", ("passed",))
    _store_dispatch_bundle(store, job.job_id)
    coordinator = _single(coordinator)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    with pytest.raises(CandidateCoordinatorError):
        await coordinator.run_until_pause(job.job_id, expected_etag=final.etag)
    assert calls == ["route0"]


@pytest.mark.asyncio
async def test_an_ambiguous_dispatch_is_never_sent_again(project_tmp) -> None:
    """A crashed editor call (unknown whether it was sent) is not retried on the next route."""

    store = job_store(project_tmp)
    job, coordinator, calls = build(store, "pd-ambiguous", ("raises", "passed"))
    _store_dispatch_bundle(store, job.job_id)
    final = await _single(coordinator).run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == ["route0"]
    assert final.state is CorrectionJobState.FAILED


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [None, b"not json", b"[]"], ids=["named", "bad-json", "list"])
async def test_a_stricter_existing_exit_keeps_its_outcome_on_a_dispatch(
    project_tmp, payload
) -> None:
    """Review F1 sweep: the attempt's own refusal (G34, a hard refusal) is not relabelled G40.

    Only a bundle that names a dispatch adds the dispatch reason: with both keys off an unreadable
    bundle keeps the stored disposition it had before.
    """

    from test_candidate_coordinator import technical_failure

    from image_correction.correction_pipeline import PipelineStatus

    store = job_store(project_tmp)
    calls: list[str] = []

    def refused(context):
        calls.append(context.service_id)
        return technical_failure(context.job_id, context.capability_id).model_copy(
            update={
                "status": PipelineStatus.UNSUPPORTED,
                "reason_codes": ("edit_batch_size_exceeded",),
            }
        )

    job = queue_candidate(store, "pd-strict", "route0", "route1", candidate_review_mode="automatic")
    _store_dispatch_bundle(store, job.job_id, payload)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            replace(route("route0", refused, lambda: None), single_dispatch=True),
            replace(
                route("route1", behaviour("passed", calls), lambda: None), single_dispatch=True
            ),
        ),
        settings=automatic_settings("route0", "route1"),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == ["route0"]
    assert final.state is CorrectionJobState.FAILED
    record = disposition(store, job.job_id)
    assert record["gate_id"] == "G34"
    assert "edit_batch_size_exceeded" in record["reason_codes"]
    # Decision 1050 (review residual R6): the stricter exit still says it was a dispatch.
    assert ("planning_dispatch_open_questions" in record["reason_codes"]) is (payload is None)
    assert payload is not None or record["reason_codes"][-1] == "planning_dispatch_open_questions"


def test_the_review_mode_setting_is_untouched() -> None:
    assert automatic_settings("route0").review_mode is CandidateReviewMode.AUTOMATIC
