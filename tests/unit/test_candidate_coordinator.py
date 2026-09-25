"""Candidate ordering, review, cancellation, overlap, and lifecycle tests."""

from __future__ import annotations

import asyncio
import hashlib
import json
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
    SOURCE_GEOMETRY_UNSUPPORTED,
    CorrectionPipeline,
    CorrectionPipelineResult,
    PipelineStage,
    PipelineStatus,
    SourceGeometryBounds,
    SupportStatus,
    route_capability_preflight,
)
from image_correction.deterministic_composite import (
    COMPOSITE_PRECALL_REFUSALS,
    NATIVE_ONLY_PRESERVATION,
    CompositeCode,
)
from image_correction.editor_contracts import EditorResultStatus
from image_correction.result_gate import FinalResultStatus
from image_correction.technical_verifier import (
    TechnicalCheckId,
    TechnicalCheckStatus,
    TechnicalOutcome,
)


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
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())
    return _with_job(result, job_id)


def technical_failure(
    job_id: str = "job-1", capability_id: str = "capability-1"
) -> CorrectionPipelineResult:
    reported = technical_report(TechnicalOutcome.FAILED)
    reported = reported.model_copy(
        update={
            "checks": tuple(
                check.model_copy(
                    update={
                        "status": (
                            TechnicalCheckStatus.FAILED
                            if check.check_id is TechnicalCheckId.SOURCE_REUSE
                            else TechnicalCheckStatus.PASSED
                        )
                    }
                )
                for check in reported.checks
            )
        }
    )
    result = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: reported,
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        preservation=NATIVE_ONLY_PRESERVATION,
    ).run(pipeline_input())
    result = _with_job(result, job_id)
    editor = result.editor_result
    assert editor is not None and editor.provenance is not None
    return result.model_copy(
        update={
            "replay_key": result.replay_key.model_copy(update={"capability_id": capability_id}),
            "editor_result": editor.model_copy(
                update={
                    "capability_id": capability_id,
                    "provenance": editor.provenance.model_copy(
                        update={
                            "capability_id": capability_id,
                            "provider_response_id": "provider-response-1",
                        }
                    ),
                }
            ),
        }
    )


def cancelled_result(job_id: str = "job-1") -> CorrectionPipelineResult:
    result = CorrectionPipeline(
        editor=lambda _request, _instruction: editor_result(),
        technical_verifier=lambda _request, _result: technical_report(),
        visual_verifier=lambda _request, _result, _technical: visual_report(),
        cancel_requested=lambda: True,
        preservation=NATIVE_ONLY_PRESERVATION,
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


@pytest.mark.parametrize(
    ("support_result", "expected_reason", "expected_records"),
    [
        (False, "candidate_routes_exhausted", 1),
        (RuntimeError("probe failed"), "candidate_support_probe_failed", 0),
    ],
)
@pytest.mark.asyncio
async def test_capability_aware_policy_rejects_unavailable_route_before_execution(
    project_tmp, support_result: object, expected_reason: str, expected_records: int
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
    assert blocked.reason_code == expected_reason
    assert calls == []
    assert len(store.candidates_for_job(job.job_id)) == expected_records


@pytest.mark.parametrize(
    "policy_mode", [CandidatePolicyMode.ORDERED, CandidatePolicyMode.CAPABILITY_AWARE]
)
@pytest.mark.asyncio
async def test_confirmed_unsupported_skip_is_zero_call_and_does_not_replay(
    project_tmp, policy_mode: CandidatePolicyMode
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "skip-job", "sdxl", "flux")
    calls: list[str] = []
    skipped = replace(
        route("sdxl", lambda _ctx: pytest.fail("unsupported route executed"), lambda: None),
        supports=lambda _job_id: False,
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            skipped,
            route(
                "flux",
                lambda ctx: calls.append(ctx.service_id) or passed_result(ctx.job_id),
                lambda: None,
            ),
        ),
        settings=replace(settings("sdxl", "flux"), policy_mode=policy_mode),
    )

    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert calls == ["flux"]
    attempts = store.candidates_for_job(job.job_id)
    assert len(attempts) == 2
    assert attempts[0].raw_candidate_artifact_id is None
    skip = json.loads(store.read_artifact(attempts[0].result_artifact_id))
    assert skip["editor_logical_calls"] == skip["editor_transport_attempts"] == 0
    assert skip["status"] == "unsupported"
    resumed = coordinator.review_candidate(
        job.job_id,
        decision=CandidateReviewDecision.REJECT,
        expected_etag=paused.etag,
    )
    exhausted = await coordinator.run_until_pause(job.job_id, expected_etag=resumed.etag)
    assert exhausted.reason_code == "candidate_routes_exhausted"
    assert calls == ["flux"]


@pytest.mark.asyncio
async def test_missing_authorization_prevents_support_probe_and_skip(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "unauthorized-skip-job", "sdxl")
    probes: list[str] = []
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            replace(
                route("flux", lambda _ctx: pytest.fail("route executed"), lambda: None),
                supports=lambda job_id: probes.append(job_id) or False,
            ),
        ),
        settings=settings("flux"),
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.AWAITING_ROUTE_AUTHORIZATION
    assert probes == []
    assert store.candidates_for_job(job.job_id) == ()


@pytest.mark.asyncio
async def test_concurrent_skip_resume_has_one_owner(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "concurrent-skip-job", "sdxl", "flux")
    calls: list[str] = []
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            replace(
                route("sdxl", lambda _ctx: pytest.fail("skip executed"), lambda: None),
                supports=lambda _job_id: False,
            ),
            route(
                "flux",
                lambda ctx: calls.append(ctx.service_id) or passed_result(ctx.job_id),
                lambda: None,
            ),
        ),
        settings=settings("sdxl", "flux"),
    )
    outcomes = await asyncio.gather(
        coordinator.run_until_pause(job.job_id, expected_etag=job.etag),
        coordinator.run_until_pause(job.job_id, expected_etag=job.etag),
        return_exceptions=True,
    )
    assert (
        sum(
            getattr(item, "state", None) is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
            for item in outcomes
        )
        == 1
    )
    assert calls == ["flux"]
    assert len(store.candidates_for_job(job.job_id)) == 2
    assert sum(isinstance(item, Exception) for item in outcomes) == 1


@pytest.mark.asyncio
async def test_crash_after_immutable_skip_never_replays_route(project_tmp, monkeypatch) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "crash-skip-job", "sdxl", "flux")
    probes: list[str] = []
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            replace(
                route("sdxl", lambda _ctx: pytest.fail("skip executed"), lambda: None),
                supports=lambda job_id: probes.append(job_id) or False,
            ),
            route("flux", lambda _ctx: pytest.fail("next route executed"), lambda: None),
        ),
        settings=settings("sdxl", "flux"),
    )
    original_transition = store.transition

    def crash_at_advance(job_id, state, **kwargs):
        if state is CorrectionJobState.CANDIDATE_QUEUED and kwargs.get("candidate_index") == 1:
            raise RuntimeError("injected worker crash after skip write")
        return original_transition(job_id, state, **kwargs)

    monkeypatch.setattr(store, "transition", crash_at_advance)
    with pytest.raises(RuntimeError, match="injected worker crash"):
        await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    monkeypatch.setattr(store, "transition", original_transition)
    recovered = store.recover_interrupted()
    assert len(recovered) == 1
    assert recovered[0].state is CorrectionJobState.NEEDS_REVIEW
    assert recovered[0].reason_code == "restart_after_ambiguous_work"
    assert probes == [job.job_id]
    assert len(store.candidates_for_job(job.job_id)) == 1


@pytest.mark.asyncio
async def test_crash_between_skip_artifact_and_record_leaves_orphan_report(
    project_tmp, monkeypatch
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "orphan-skip-job", "sdxl")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            replace(
                route("sdxl", lambda _ctx: pytest.fail("skip executed"), lambda: None),
                supports=lambda _job_id: False,
            ),
        ),
        settings=settings("sdxl"),
    )
    original_record = store.record_candidate

    def fail_record(_record):
        raise RuntimeError("injected crash before candidate record")

    monkeypatch.setattr(store, "record_candidate", fail_record)
    with pytest.raises(RuntimeError, match="injected crash"):
        await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    monkeypatch.setattr(store, "record_candidate", original_record)
    reports = [
        item
        for item in store.artifacts_for_job(job.job_id)
        if item.kind is CorrectionArtifactKind.FINAL_REPORT
    ]
    assert len(reports) == 1
    assert store.candidates_for_job(job.job_id) == ()
    recovered = store.recover_interrupted()
    assert len(recovered) == 1
    assert recovered[0].state is CorrectionJobState.NEEDS_REVIEW
    assert recovered[0].reason_code == "restart_after_ambiguous_work"


@pytest.mark.asyncio
async def test_visual_failure_requires_human_rejection_before_paid_next_route(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "visual-review-job", "sdxl", "gemini")
    calls: list[str] = []

    def visual_failure(context: CandidateExecutionContext) -> CorrectionPipelineResult:
        calls.append(context.service_id)
        base = passed_result(context.job_id)
        decision = base.final_decision
        assert decision is not None
        reasons = ("mandatory_visual_failure", "mandatory_requirement_failed")
        return base.model_copy(
            update={
                "status": PipelineStatus.NOT_COMPLETED,
                "reason_codes": reasons,
                "final_decision": decision.model_copy(
                    update={"status": FinalResultStatus.NOT_COMPLETED, "reason_codes": reasons}
                ),
            }
        )

    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route("sdxl", visual_failure, lambda: None),
            route(
                "gemini",
                lambda ctx: calls.append(ctx.service_id) or passed_result(ctx.job_id),
                lambda: None,
                production_eligible=False,
                evaluation_only=True,
                resource_domain="hosted-editors",
            ),
        ),
        settings=settings("sdxl", "gemini"),
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert calls == ["sdxl"]
    queued = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.REJECT, expected_etag=paused.etag
    )
    resumed = await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    assert resumed.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert calls == ["sdxl", "gemini"]


@pytest.mark.parametrize(
    "failure_kind",
    [
        "provider_blocked",
        "budget_exhausted",
        "canvas",
        "outside_support",
        "provenance",
        "rights",
        "unknown",
    ],
)
@pytest.mark.asyncio
async def test_unsafe_candidate_failure_never_advances(project_tmp, failure_kind: str) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, f"unsafe-{failure_kind}", "sdxl", "flux")
    calls: list[str] = []

    def failed(context: CandidateExecutionContext) -> CorrectionPipelineResult:
        calls.append(context.service_id)
        base = technical_failure(context.job_id, context.capability_id)
        editor = base.editor_result
        technical = base.technical_report
        assert editor is not None and editor.provenance is not None
        assert technical is not None
        if failure_kind in {"provider_blocked", "budget_exhausted"}:
            reason = (
                "editor_provider_blocked"
                if failure_kind == "provider_blocked"
                else "cloud_budget_exhausted"
            )
            return base.model_copy(
                update={
                    "status": PipelineStatus.FAILED,
                    "terminal_stage": PipelineStage.EDIT,
                    "reason_codes": (reason,),
                    "editor_result": editor.model_copy(
                        update={
                            "status": EditorResultStatus.PROVIDER_BLOCKED,
                            "candidate": None,
                            "provenance": None,
                            "reason_codes": (reason,),
                        }
                    ),
                    "technical_report": None,
                    "final_decision": None,
                }
            )
        if failure_kind in {"canvas", "outside_support", "unknown"}:
            changed_id = (
                TechnicalCheckId.CANDIDATE_CANVAS
                if failure_kind == "canvas"
                else (
                    TechnicalCheckId.OUTSIDE_SUPPORT_CHANGES
                    if failure_kind == "outside_support"
                    else TechnicalCheckId.SOURCE_REUSE
                )
            )
            changed_status = (
                TechnicalCheckStatus.FAILED
                if failure_kind in {"canvas", "outside_support"}
                else TechnicalCheckStatus.UNVERIFIABLE
            )
            checks = tuple(
                check.model_copy(
                    update={
                        "status": changed_status if check.check_id is changed_id else check.status
                    }
                )
                for check in technical.checks
            )
            return base.model_copy(
                update={"technical_report": technical.model_copy(update={"checks": checks})}
            )
        if failure_kind == "provenance":
            changed_editor = editor.model_copy(
                update={
                    "provenance": editor.provenance.model_copy(
                        update={"raw_candidate_sha256": "0" * 64}
                    )
                }
            )
            return base.model_copy(update={"editor_result": changed_editor})
        return base.model_copy(
            update={
                "status": PipelineStatus.FAILED,
                "terminal_stage": PipelineStage.PREFLIGHT,
                "reason_codes": ("destination_rights_mismatch",),
            }
        )

    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route("sdxl", failed, lambda: None),
            route(
                "flux",
                lambda ctx: calls.append(ctx.service_id) or passed_result(ctx.job_id),
                lambda: None,
            ),
        ),
        settings=settings("sdxl", "flux"),
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.NEEDS_REVIEW
    assert paused.reason_code == "candidate_outcome_not_retry_safe"
    assert calls == ["sdxl"]
    assert len(store.candidates_for_job(job.job_id)) == 1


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
                lambda ctx: (
                    calls.append(ctx.service_id) or technical_failure(ctx.job_id, ctx.capability_id)
                ),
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
    first_attempt = store.candidates_for_job(job.job_id)[0]
    assert first_attempt.raw_candidate_artifact_id is not None
    retained = json.loads(store.read_artifact(first_attempt.result_artifact_id))
    assert retained["raw_candidate_provenance"]["capability_id"] == "sdxl-capability"
    assert (
        retained["raw_candidate_provenance"]["raw_candidate_sha256"]
        == retained["candidate"]["sha256"]
    )
    assert retained["raw_candidate_provenance"]["provider_response_id"] == ("provider-response-1")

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
                lambda ctx: (
                    calls.append(ctx.authorization_id)
                    or technical_failure(ctx.job_id, ctx.capability_id)
                ),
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
        preservation=NATIVE_ONLY_PRESERVATION,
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


@pytest.mark.parametrize(
    ("extra_code", "advances"),
    [(None, True), ("destination_rights_mismatch", False)],
)
@pytest.mark.asyncio
async def test_route_geometry_rejection_advances_to_the_next_route_without_an_editor_call(
    project_tmp, extra_code: str | None, advances: bool
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, f"geometry-job-{advances}", "flux", "sdxl")
    calls: list[str] = []
    narrow = SourceGeometryBounds(min_side=1, max_side=2, max_pixels=4, size_multiple=1)

    def refuse(_request: object, _instruction: object) -> object:
        raise AssertionError("editor was called")

    def flux(context: CandidateExecutionContext) -> CorrectionPipelineResult:
        calls.append(context.service_id)
        result = CorrectionPipeline(
            editor=refuse,  # type: ignore[arg-type]
            technical_verifier=lambda _request, _result: technical_report(),
            visual_verifier=lambda _request, _result, _technical: visual_report(),
            capability_preflight=route_capability_preflight(narrow),
            preservation=NATIVE_ONLY_PRESERVATION,
        ).run(pipeline_input())
        assert result.reason_codes == (SOURCE_GEOMETRY_UNSUPPORTED,)
        if extra_code is not None:
            result = result.model_copy(update={"reason_codes": (*result.reason_codes, extra_code)})
        return _with_job(result, context.job_id)

    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route("flux", flux, lambda: None),
            route(
                "sdxl",
                lambda ctx: calls.append(ctx.service_id) or passed_result(ctx.job_id),
                lambda: None,
            ),
        ),
        settings=settings("flux", "sdxl"),
    )

    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    if advances:
        assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
        assert calls == ["flux", "sdxl"]
    else:
        assert paused.state is CorrectionJobState.NEEDS_REVIEW
        assert paused.reason_code == "candidate_outcome_not_retry_safe"
        assert calls == ["flux"]


@pytest.mark.parametrize(
    ("code", "advances"),
    [
        (CompositeCode.SUPPORT_MASK_FULL.value, True),
        (CompositeCode.CANVAS_UNSUPPORTED.value, True),
        # A mask/source binding defect is not a proven capability refusal.
        (CompositeCode.SUPPORT_MASK_MISMATCH.value, False),
    ],
)
@pytest.mark.asyncio
async def test_composite_precall_refusal_advances_only_for_proven_capability_limits(
    project_tmp, code: str, advances: bool
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, f"composite-job-{code}", "flux", "sdxl")
    calls: list[str] = []
    narrow = SourceGeometryBounds(min_side=1, max_side=2, max_pixels=4, size_multiple=1)

    def refuse(_request: object, _instruction: object) -> object:
        raise AssertionError("editor was called")

    def flux(context: CandidateExecutionContext) -> CorrectionPipelineResult:
        calls.append(context.service_id)
        refused = CorrectionPipeline(
            editor=refuse,  # type: ignore[arg-type]
            technical_verifier=lambda _request, _result: technical_report(),
            visual_verifier=lambda _request, _result, _technical: visual_report(),
            capability_preflight=route_capability_preflight(narrow),
            preservation=NATIVE_ONLY_PRESERVATION,
        ).run(pipeline_input())
        # Same zero-call PREFLIGHT shape the composite pre-call check produces.
        result = refused.model_copy(update={"reason_codes": (code,)})
        return _with_job(result, context.job_id)

    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route("flux", flux, lambda: None),
            route(
                "sdxl",
                lambda ctx: calls.append(ctx.service_id) or passed_result(ctx.job_id),
                lambda: None,
            ),
        ),
        settings=settings("flux", "sdxl"),
    )

    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert (code in COMPOSITE_PRECALL_REFUSALS) is advances
    if advances:
        assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
        assert calls == ["flux", "sdxl"]
    else:
        assert paused.state is CorrectionJobState.NEEDS_REVIEW
        assert paused.reason_code == "candidate_outcome_not_retry_safe"
        assert calls == ["flux"]


@pytest.mark.parametrize(
    ("codes", "reason"),
    [
        ((CompositeCode.SUPPORT_MASK_EMPTY.value,), "candidate_support_mask_empty"),
        # Any extra code means it is no longer the proven empty-mask no-op.
        (
            (CompositeCode.SUPPORT_MASK_EMPTY.value, CompositeCode.SUPPORT_MASK_MISMATCH.value),
            "candidate_outcome_not_retry_safe",
        ),
    ],
)
@pytest.mark.asyncio
async def test_empty_support_mask_no_op_pauses_with_its_own_reason(
    project_tmp, codes: tuple[str, ...], reason: str
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, f"empty-mask-job-{len(codes)}", "flux", "sdxl")
    calls: list[str] = []
    narrow = SourceGeometryBounds(min_side=1, max_side=2, max_pixels=4, size_multiple=1)

    def refuse(_request: object, _instruction: object) -> object:
        raise AssertionError("editor was called")

    def flux(context: CandidateExecutionContext) -> CorrectionPipelineResult:
        calls.append(context.service_id)
        refused = CorrectionPipeline(
            editor=refuse,  # type: ignore[arg-type]
            technical_verifier=lambda _request, _result: technical_report(),
            visual_verifier=lambda _request, _result, _technical: visual_report(),
            capability_preflight=route_capability_preflight(narrow),
            preservation=NATIVE_ONLY_PRESERVATION,
        ).run(pipeline_input())
        # Same zero-call PREFLIGHT NO_OP shape the composite empty-mask check produces.
        result = refused.model_copy(update={"status": PipelineStatus.NO_OP, "reason_codes": codes})
        return _with_job(result, context.job_id)

    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route("flux", flux, lambda: None),
            route(
                "sdxl",
                lambda ctx: calls.append(ctx.service_id) or passed_result(ctx.job_id),
                lambda: None,
            ),
        ),
        settings=settings("flux", "sdxl"),
    )

    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.NEEDS_REVIEW
    assert paused.reason_code == reason
    assert calls == ["flux"]
