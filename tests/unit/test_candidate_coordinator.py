"""Candidate ordering, review, cancellation, overlap, and lifecycle tests."""

from __future__ import annotations

import asyncio
import hashlib
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from test_correction_pipeline import (
    editor_result,
    pipeline_input,
    technical_report,
    visual_report,
)

from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateCoordinatorSettings,
    CandidateExecutionContext,
    CandidatePolicyMode,
    CandidateReviewDecision,
    CandidateReviewMode,
    CandidateRoute,
    CandidateRouteCallbacks,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionAuthorizationRecord,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionStoreLimits,
)
from image_correction.correction_pipeline import (
    CorrectionPipeline,
    CorrectionPipelineResult,
    SupportStatus,
)
from image_correction.technical_verifier import TechnicalOutcome


def job_store(project_tmp) -> CorrectionJobStore:
    return CorrectionJobStore(
        project_tmp.parents[2],
        project_tmp / "candidate-jobs.sqlite3",
        project_tmp / "candidate-artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=500,
            max_transaction_records=2,
            max_recovery_jobs=20,
            retention_seconds=60,
        ),
    )


def queue_candidate(store: CorrectionJobStore, job_id: str, *service_ids: str):
    job = store.create_job(
        job_id,
        actor_id="actor-1",
        idempotency_key=f"submit-{job_id}",
        request_sha256=hashlib.sha256(job_id.encode()).hexdigest(),
        deadline_at=datetime.now(UTC) + timedelta(minutes=2),
    )[0]
    for state in (
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.CANDIDATE_QUEUED,
    ):
        job = store.transition(job_id, state, expected_etag=job.etag)
    for service_id in service_ids or ("sdxl",):
        artifact, _ = store.add_artifact(
            job_id,
            CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
            "application/json",
            f'{{"service":"{service_id}"}}'.encode(),
        )
        store.register_authorization(
            CorrectionAuthorizationRecord(
                authorization_id=f"auth-{job_id}-{service_id}",
                job_id=job_id,
                actor_id="actor-1",
                service_id=service_id,
                capability_id=f"{service_id}-capability",
                request_sha256=job.request_sha256,
                review_bundle_sha256="a" * 64,
                config_sha256="b" * 64,
                payload_artifact_id=artifact.artifact_id,
                etag="c" * 64,
                expires_at=None,
                created_at=datetime.now(UTC),
            ),
            idempotency_key=f"auth-{job_id}-{service_id}",
        )
    return job


def settings(
    *service_ids: str,
    review_mode: CandidateReviewMode = CandidateReviewMode.ALWAYS_REVIEW,
    support_timeout_seconds: float = 1.0,
    candidate_timeout_seconds: float = 5.0,
    shutdown_timeout_seconds: float = 0.5,
) -> CandidateCoordinatorSettings:
    return CandidateCoordinatorSettings(
        policy_mode=(
            CandidatePolicyMode.SINGLE if len(service_ids) == 1 else CandidatePolicyMode.ORDERED
        ),
        ordered_service_ids=service_ids,
        review_mode=review_mode,
        max_concurrent_jobs=2,
        max_queue_jobs=2,
        support_timeout_seconds=support_timeout_seconds,
        candidate_timeout_seconds=candidate_timeout_seconds,
        shutdown_timeout_seconds=shutdown_timeout_seconds,
        max_editor_logical_calls=1,
        max_safe_transport_attempts=3,
        retry_ambiguous_outcomes=False,
        max_edit_rounds=len(service_ids),
        gpu_ids=(0,),
        max_gpu_workers=1,
    )


def passed_result(job_id: str = "job-1") -> CorrectionPipelineResult:
    result = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
    ).run(pipeline_input())
    return _with_job(result, job_id)


def technical_failure(job_id: str = "job-1") -> CorrectionPipelineResult:
    result = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(TechnicalOutcome.FAILED),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
    ).run(pipeline_input())
    return _with_job(result, job_id)


def cancelled_result(job_id: str = "job-1") -> CorrectionPipelineResult:
    result = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        cancel_requested=lambda: True,
    ).run(pipeline_input())
    return _with_job(result, job_id)


def _with_job(result: CorrectionPipelineResult, job_id: str) -> CorrectionPipelineResult:
    return result.model_copy(
        update={
            "job_id": job_id,
            "replay_key": result.replay_key.model_copy(update={"job_id": job_id}),
        }
    )


def route(
    service_id: str,
    execute,
    cleanup,
    *,
    production_eligible: bool = True,
    evaluation_only: bool = False,
    resource_domain: str = "gpu-editors",
) -> CandidateRoute:
    return CandidateRoute(
        service_id=service_id,
        capability_id=f"{service_id}-capability",
        production_eligible=production_eligible,
        evaluation_only=evaluation_only,
        resource_domain=resource_domain,
        supports=lambda _job_id: True,
        execute=execute,
        cancel_and_cleanup=lambda _job_id: cleanup(),
    )


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"policy_mode": "ordered"}, "policy mode"),
        ({"review_mode": "automatic"}, "review mode"),
        ({"ordered_service_ids": ()}, "non-empty and unique"),
        ({"ordered_service_ids": ("sdxl", "sdxl")}, "non-empty and unique"),
        ({"ordered_service_ids": ("",)}, "route identity"),
        ({"max_concurrent_jobs": 1}, "independent overlap"),
        ({"max_queue_jobs": -1}, "queue capacity"),
        ({"support_timeout_seconds": float("nan")}, "finite and positive"),
        ({"candidate_timeout_seconds": 0}, "finite and positive"),
        ({"shutdown_timeout_seconds": 5.0}, "fit inside"),
        ({"support_timeout_seconds": 5.0}, "fit inside"),
        ({"max_editor_logical_calls": 2}, "one logical call"),
        ({"max_safe_transport_attempts": 4}, "transport-attempt ceiling"),
        ({"retry_ambiguous_outcomes": True}, "cannot be retried"),
        ({"max_edit_rounds": 0}, "edit-round limit"),
        ({"gpu_ids": (0, 0)}, "GPU identities"),
        ({"gpu_ids": (-1,)}, "GPU identities"),
        ({"max_gpu_workers": 2}, "must match selected devices"),
    ],
)
def test_candidate_configuration_rejects_invalid_operational_overrides(
    override: dict[str, object], message: str
) -> None:
    with pytest.raises((TypeError, ValueError), match=message):
        replace(settings("sdxl"), **override)


def test_candidate_route_callbacks_require_exact_callable_capabilities() -> None:
    valid = route("sdxl", lambda _context: passed_result(), lambda: None)
    for changed in (
        {"service_id": ""},
        {"capability_id": ""},
        {"resource_domain": ""},
        {"production_eligible": True, "evaluation_only": True},
    ):
        with pytest.raises(ValueError):
            replace(valid, **changed)
    for changed in (
        {"supports": None},
        {"execute": None},
        {"cancel_and_cleanup": None},
    ):
        with pytest.raises(TypeError):
            replace(valid, **changed)
    callbacks = CandidateRouteCallbacks(
        capability_id="sdxl-capability",
        supports=lambda _job_id: True,
        execute=lambda _context: passed_result(),
        cancel_and_cleanup=lambda _job_id: None,
    )
    with pytest.raises(ValueError, match="capability identity"):
        replace(callbacks, capability_id="")
    with pytest.raises(TypeError, match="callbacks are invalid"):
        replace(callbacks, supports=None)
    with pytest.raises(TypeError, match="cleanup callback"):
        replace(callbacks, cancel_and_cleanup=None)


@pytest.mark.parametrize("support_result", [False, RuntimeError("probe failed")])
@pytest.mark.asyncio
async def test_capability_aware_policy_rejects_unavailable_route_before_execution(
    project_tmp, support_result: object
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "capability-job")
    calls: list[str] = []

    def supports(_job_id: str) -> bool:
        if isinstance(support_result, Exception):
            raise support_result
        return bool(support_result)

    candidate_route = replace(
        route(
            "sdxl",
            lambda context: calls.append(context.job_id) or passed_result(context.job_id),
            lambda: None,
        ),
        supports=supports,
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(candidate_route,),
        settings=replace(settings("sdxl"), policy_mode=CandidatePolicyMode.CAPABILITY_AWARE),
    )
    blocked = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert blocked.state is CorrectionJobState.NEEDS_REVIEW
    assert blocked.reason_code == "candidate_route_unsupported"
    assert calls == []


@pytest.mark.parametrize(
    ("production_eligible", "evaluation_only", "expected_state"),
    [
        (True, False, CorrectionJobState.COMPLETED),
        (False, True, CorrectionJobState.AWAITING_CANDIDATE_REVIEW),
    ],
)
@pytest.mark.asyncio
async def test_automatic_review_completes_only_eligible_passed_candidate(
    project_tmp,
    production_eligible: bool,
    evaluation_only: bool,
    expected_state: CorrectionJobState,
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "automatic-job")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route(
                "sdxl",
                lambda context: passed_result(context.job_id),
                lambda: None,
                production_eligible=production_eligible,
                evaluation_only=evaluation_only,
            ),
        ),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is expected_state
    if production_eligible:
        assert outcome.reason_code == "candidate_accepted_automatically"
    else:
        assert outcome.reason_code == "candidate_review_required"
    assert len(store.candidates_for_job(job.job_id)) == 1


@pytest.mark.asyncio
async def test_candidate_rejects_result_bound_to_another_job(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "identity-mismatch-job")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda _context: passed_result("other-job"), lambda: None),),
        settings=settings("sdxl"),
    )
    failed = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert failed.state is CorrectionJobState.FAILED
    assert failed.reason_code == "candidate_job_identity_mismatch"
    assert store.candidates_for_job(job.job_id) == ()


@pytest.mark.asyncio
async def test_candidate_cleanup_failure_prevents_human_review(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "cleanup-failure-job")

    def fail_cleanup() -> None:
        raise RuntimeError("test-only cleanup failure")

    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda context: passed_result(context.job_id), fail_cleanup),),
        settings=settings("sdxl"),
    )
    blocked = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert blocked.state is CorrectionJobState.NEEDS_REVIEW
    assert blocked.reason_code == "candidate_cleanup_failed"
    assert store.candidates_for_job(job.job_id) == ()


@pytest.mark.asyncio
async def test_verified_failure_advances_review_reject_resumes_without_rerun(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "job-1", "sdxl", "flux")
    calls: list[str] = []
    cleanups: list[str] = []
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route(
                "sdxl",
                lambda ctx: calls.append(ctx.service_id) or technical_failure(ctx.job_id),
                lambda: cleanups.append("sdxl"),
            ),
            route(
                "flux",
                lambda ctx: calls.append(ctx.service_id) or passed_result(ctx.job_id),
                lambda: cleanups.append("flux"),
            ),
        ),
        settings=settings("sdxl", "flux"),
    )

    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert paused.candidate_index == 1
    assert calls == ["sdxl", "flux"]
    assert cleanups == ["sdxl", "flux"]
    assert [item.service_id for item in store.candidates_for_job(job.job_id)] == [
        "sdxl",
        "flux",
    ]

    resumed = coordinator.review_candidate(
        job.job_id,
        decision=CandidateReviewDecision.REJECT,
        expected_etag=paused.etag,
    )
    exhausted = await coordinator.run_until_pause(
        job.job_id,
        expected_etag=resumed.etag,
    )
    assert exhausted.state is CorrectionJobState.NEEDS_REVIEW
    assert exhausted.reason_code == "candidate_routes_exhausted"
    assert calls == ["sdxl", "flux"]


@pytest.mark.asyncio
async def test_review_accepts_production_but_not_evaluation_only(project_tmp) -> None:
    store = job_store(project_tmp)
    production = queue_candidate(store, "production-job", "sdxl")
    evaluation = queue_candidate(store, "evaluation-job", "gemini")
    production_coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda ctx: passed_result(ctx.job_id), lambda: None),),
        settings=settings("sdxl"),
    )
    evaluation_coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route(
                "gemini",
                lambda ctx: passed_result(ctx.job_id),
                lambda: None,
                production_eligible=False,
                evaluation_only=True,
            ),
        ),
        settings=settings("gemini"),
    )

    production_pause = await production_coordinator.run_until_pause(
        production.job_id,
        expected_etag=production.etag,
    )
    accepted = production_coordinator.review_candidate(
        production.job_id,
        decision=CandidateReviewDecision.ACCEPT,
        expected_etag=production_pause.etag,
    )
    assert accepted.state is CorrectionJobState.COMPLETED

    evaluation_pause = await evaluation_coordinator.run_until_pause(
        evaluation.job_id,
        expected_etag=evaluation.etag,
    )
    evaluation_accept = evaluation_coordinator.review_candidate(
        evaluation.job_id,
        decision=CandidateReviewDecision.ACCEPT,
        expected_etag=evaluation_pause.etag,
    )
    assert evaluation_accept.state is CorrectionJobState.NEEDS_REVIEW
    assert evaluation_accept.reason_code == "evaluation_candidate_not_production_eligible"


@pytest.mark.asyncio
async def test_route_progression_requires_a_separate_exact_authorization(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "route-auth-job", "sdxl")
    calls: list[str] = []
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route(
                "sdxl",
                lambda ctx: calls.append(ctx.authorization_id) or technical_failure(ctx.job_id),
                lambda: None,
            ),
            route(
                "flux",
                lambda ctx: calls.append(ctx.authorization_id) or passed_result(ctx.job_id),
                lambda: None,
            ),
        ),
        settings=settings("sdxl", "flux"),
    )

    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)

    assert outcome.state is CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION
    assert outcome.reason_code == "candidate_route_authorization_required"
    assert outcome.candidate_index == 1
    assert calls == ["auth-route-auth-job-sdxl"]

    artifact, _ = store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
        "application/json",
        b'{"service":"flux"}',
    )
    store.register_authorization(
        CorrectionAuthorizationRecord(
            authorization_id="auth-route-auth-job-flux",
            job_id=job.job_id,
            actor_id="actor-1",
            service_id="flux",
            capability_id="flux-capability",
            request_sha256=outcome.request_sha256,
            review_bundle_sha256="a" * 64,
            config_sha256="b" * 64,
            payload_artifact_id=artifact.artifact_id,
            etag="d" * 64,
            expires_at=None,
            created_at=datetime.now(UTC),
        ),
        idempotency_key="auth-route-auth-job-flux",
    )
    resumed = store.transition(
        job.job_id,
        CorrectionJobState.CANDIDATE_QUEUED,
        expected_etag=outcome.etag,
        candidate_index=1,
    )
    second = await coordinator.run_until_pause(job.job_id, expected_etag=resumed.etag)
    assert second.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert calls == ["auth-route-auth-job-sdxl", "auth-route-auth-job-flux"]


@pytest.mark.asyncio
async def test_independent_jobs_overlap_within_compatible_service_and_cleanup(project_tmp) -> None:
    store = job_store(project_tmp)
    first = queue_candidate(store, "overlap-1")
    second = queue_candidate(store, "overlap-2")
    barrier = threading.Barrier(2, timeout=2.0)
    lock = threading.Lock()
    active = 0
    max_active = 0
    cleanups = 0

    def execute(context: CandidateExecutionContext) -> CorrectionPipelineResult:
        nonlocal active, max_active
        assert context.gpu_ids == (0,)
        assert context.max_gpu_workers == 1
        with lock:
            active += 1
            max_active = max(max_active, active)
        barrier.wait()
        time.sleep(0.02)
        with lock:
            active -= 1
        return passed_result(context.job_id)

    def cleanup() -> None:
        nonlocal cleanups
        with lock:
            cleanups += 1

    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", execute, cleanup),),
        settings=settings("sdxl"),
    )
    outcomes = await asyncio.gather(
        coordinator.run_until_pause(first.job_id, expected_etag=first.etag),
        coordinator.run_until_pause(second.job_id, expected_etag=second.etag),
    )

    assert {item.state for item in outcomes} == {CorrectionJobState.AWAITING_CANDIDATE_REVIEW}
    assert max_active == 2
    assert cleanups == 2


@pytest.mark.asyncio
async def test_running_cancel_waits_for_route_and_cleanup(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "cancel-job")
    started = threading.Event()
    cleaned = threading.Event()

    def execute(context: CandidateExecutionContext) -> CorrectionPipelineResult:
        started.set()
        assert context.max_logical_calls == 1
        assert context.max_safe_transport_attempts == 3
        assert context.retry_ambiguous_outcomes is False
        while not context.cancel_requested():
            time.sleep(0.005)
        return cancelled_result(context.job_id)

    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", execute, cleaned.set),),
        settings=settings("sdxl"),
    )
    running = asyncio.create_task(coordinator.run_until_pause(job.job_id, expected_etag=job.etag))
    assert await asyncio.to_thread(started.wait, 1.0)
    current = store.get_job(job.job_id)
    assert current is not None
    coordinator.request_cancel(job.job_id, expected_etag=current.etag)
    outcome = await running

    assert outcome.state is CorrectionJobState.CANCELLED
    assert cleaned.is_set()


@pytest.mark.asyncio
async def test_pre_editor_needs_review_cannot_be_accepted_as_candidate(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "pre-editor-review")
    no_candidate = CorrectionPipeline(
        editor=lambda *_args: pytest.fail("editor must not run"),
        technical_verifier=lambda *_args: pytest.fail("technical verifier must not run"),
        visual_verifier=lambda *_args: pytest.fail("visual verifier must not run"),
    ).run(
        pipeline_input().model_copy(
            update={
                "support_status": SupportStatus.NEEDS_REVIEW,
                "support_reason_code": "edit_support_missing",
                "edit_request": None,
            }
        )
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda ctx: _with_job(no_candidate, ctx.job_id), lambda: None),),
        settings=settings("sdxl"),
    )

    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)

    assert outcome.state is CorrectionJobState.NEEDS_REVIEW
    assert outcome.reason_code == "candidate_outcome_not_retry_safe"
    assert store.candidates_for_job(job.job_id)[0].reviewable is False


@pytest.mark.asyncio
async def test_deadline_requests_stop_drains_and_then_reports_timed_out(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "timeout-job")
    cleanup_jobs: list[str] = []

    def execute(context: CandidateExecutionContext) -> CorrectionPipelineResult:
        while not context.cancel_requested():
            time.sleep(0.002)
        return cancelled_result(context.job_id)

    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            CandidateRoute(
                service_id="sdxl",
                capability_id="sdxl-capability",
                production_eligible=True,
                evaluation_only=False,
                resource_domain="gpu-editors",
                supports=lambda _job_id: True,
                execute=execute,
                cancel_and_cleanup=cleanup_jobs.append,
            ),
        ),
        settings=settings(
            "sdxl",
            support_timeout_seconds=0.02,
            candidate_timeout_seconds=0.15,
            shutdown_timeout_seconds=0.03,
        ),
    )

    outcome = await asyncio.wait_for(
        coordinator.run_until_pause(job.job_id, expected_etag=job.etag),
        timeout=1.0,
    )

    assert outcome.state is CorrectionJobState.TIMED_OUT
    assert outcome.reason_code == "candidate_deadline_exceeded"
    assert cleanup_jobs and set(cleanup_jobs) == {job.job_id}


@pytest.mark.asyncio
async def test_request_scoped_cancel_does_not_stop_same_service_sibling(project_tmp) -> None:
    store = job_store(project_tmp)
    first = queue_candidate(store, "scoped-cancel-1")
    second = queue_candidate(store, "scoped-cancel-2")
    started = {first.job_id: threading.Event(), second.job_id: threading.Event()}
    released = {first.job_id: threading.Event(), second.job_id: threading.Event()}

    def execute(context: CandidateExecutionContext) -> CorrectionPipelineResult:
        started[context.job_id].set()
        while not context.cancel_requested() and not released[context.job_id].is_set():
            time.sleep(0.002)
        if context.cancel_requested():
            return cancelled_result(context.job_id)
        return passed_result(context.job_id)

    def cleanup(job_id: str) -> None:
        released[job_id].set()

    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            CandidateRoute(
                service_id="sdxl",
                capability_id="sdxl-capability",
                production_eligible=True,
                evaluation_only=False,
                resource_domain="gpu-editors",
                supports=lambda _job_id: True,
                execute=execute,
                cancel_and_cleanup=cleanup,
            ),
        ),
        settings=settings("sdxl"),
    )
    first_task = asyncio.create_task(
        coordinator.run_until_pause(first.job_id, expected_etag=first.etag)
    )
    second_task = asyncio.create_task(
        coordinator.run_until_pause(second.job_id, expected_etag=second.etag)
    )
    assert await asyncio.to_thread(started[first.job_id].wait, 1.0)
    assert await asyncio.to_thread(started[second.job_id].wait, 1.0)
    current = store.get_job(first.job_id)
    assert current is not None
    coordinator.request_cancel(first.job_id, expected_etag=current.etag)

    first_outcome = await first_task
    assert first_outcome.state is CorrectionJobState.CANCELLED
    assert not second_task.done()
    released[second.job_id].set()
    second_outcome = await second_task
    assert second_outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
