"""Candidate ordering, review, cancellation, overlap, and lifecycle tests."""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial

import pytest
from test_correction_pipeline import (
    editor_result,
    pipeline_input,
    technical_report,
    visual_report,
)

from image_correction.candidate_coordinator import (
    PLACEMENT_FINAL_COUNT_REQUIRED,
    CandidateCoordinator,
    CandidateCoordinatorError,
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
    CorrectionJobLimitError,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionJobStoreError,
    CorrectionStoreLimits,
)
from image_correction.correction_pipeline import (
    SOURCE_GEOMETRY_UNSUPPORTED,
    CorrectionPipeline,
    CorrectionPipelineResult,
    PipelineReplayRecord,
    PipelineStage,
    PipelineStatus,
    SourceGeometryBounds,
    SupportStatus,
    _replay_hit,
    route_capability_preflight,
)
from image_correction.deterministic_composite import (
    COMPOSITE_PRECALL_REFUSALS,
    NATIVE_ONLY_PRESERVATION,
    CompositeCode,
    CompositeProvenance,
    PreservationStrategyName,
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


def _authorization_payload(
    service_id: str,
    operation: str = "replace",
    *,
    visibility: str = "visible",
    region_kind: str = "existing",
) -> bytes:
    """Test-only stand-in for stored authorization bytes, carrying only the plan
    entities, regions and edits the coordinator's shared I1 content predicate reads to
    decide whether a final count is required."""

    plan = {
        "entities": [{"id": "e1", "visibility": visibility}],
        "regions": [
            {
                "id": "r1",
                "kind": region_kind,
                "target_entity_ids": [] if region_kind == "global" else ["e1"],
            }
        ],
        "edits": [
            {
                "operation": operation,
                "target_entity_ids": [] if region_kind == "global" else ["e1"],
                "region_ids": ["r1"],
            }
        ],
    }
    return json.dumps(
        {"service": service_id, "support_request": {"reviewed_plan": {"plan": plan}}}
    ).encode()


def _raw_plan_payload(plan: dict[str, object]) -> bytes:
    return json.dumps({"support_request": {"reviewed_plan": {"plan": plan}}}).encode()


def queue_candidate(
    store: CorrectionJobStore,
    job_id: str,
    *service_ids: str,
    capability_id: str | None = None,
    authorization_payload: bytes | Callable[[str], bytes] | None = None,
    effective_preservation_mode: str | None = None,
    preservation_mode_source: str | None = None,
    candidate_review_mode: str | None = None,
    deadline_seconds: float = 120.0,
):
    job = store.create_job(
        job_id,
        actor_id="actor-1",
        idempotency_key=f"submit-{job_id}",
        request_sha256=hashlib.sha256(job_id.encode()).hexdigest(),
        effective_preservation_mode=effective_preservation_mode,
        preservation_mode_source=preservation_mode_source,
        candidate_review_mode=candidate_review_mode,
        deadline_at=datetime.now(UTC) + timedelta(seconds=deadline_seconds),
    )[0]
    for state in (
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.CANDIDATE_QUEUED,
    ):
        job = store.transition(job_id, state, expected_etag=job.etag)
    for service_id in service_ids or ("sdxl",):
        # Payload bytes are content-addressed, so several routes need distinct payloads.
        payload = (
            authorization_payload(service_id)
            if callable(authorization_payload)
            else authorization_payload or _authorization_payload(service_id)
        )
        artifact, _ = store.add_artifact(
            job_id,
            CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
            "application/json",
            payload,
        )
        store.register_authorization(
            CorrectionAuthorizationRecord(
                authorization_id=f"auth-{job_id}-{service_id}",
                job_id=job_id,
                actor_id="actor-1",
                service_id=service_id,
                capability_id=capability_id or f"{service_id}-capability",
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
        preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
        supports=lambda _job_id: True,
        execute=execute,
        cancel_and_cleanup=lambda _job_id: cleanup(),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("projection", ["qwen", "flux", "sdxl", "v06"])
async def test_candidate_editor_prompt_evidence_binds_the_sent_request(
    project_tmp, projection: str
) -> None:
    from test_correction_pipeline import audit_context
    from test_reference_prompt_compiler import build_request

    from image_correction.audit_plan import AuditPlan
    from image_correction.edit_compiler import compile_edit_instruction
    from image_correction.editor_contracts import (
        EditRequest,
        ReferenceSupport,
        reference_input_manifest,
    )
    from image_correction.evaluation_replay import ReviewedPlanReplay, canonical_plan_sha256
    from image_correction.local_editor import compile_sdxl_clip_instruction
    from image_correction.reference_prompt_compiler import (
        compile_flux_reference_edit_instruction,
        compile_qwen_indexed_instruction,
        editor_prompt_record,
    )

    work = pipeline_input()
    assert work.edit_request is not None
    payload = work.edit_request.model_dump(mode="python")
    replay = work.reviewed_plan
    if projection in {"qwen", "flux"}:
        references = build_request(("hat", "scarf"), image_offset=2).references
        payload["references"] = [
            reference.model_copy(
                update={"requirement_ids": ("q1",), "edit_ids": ("ed1",), "region_ids": ("r1",)}
            )
            for reference in references
        ]
        payload["edits"][0]["reference_ids"] = tuple(item.reference_id for item in references)
        payload["capabilities"]["reference_support"] = ReferenceSupport.MULTIPLE
        payload["capabilities"]["max_reference_images"] = 2
        plan_payload = replay.plan.model_dump(mode="python")
        reference_ids = payload["edits"][0]["reference_ids"]
        plan_payload["edits"][0]["reference_ids"] = reference_ids
        context_payload = audit_context().model_dump(mode="python")
        context_payload.update(
            reference_ids=reference_ids,
            reference_requirement_allowlist=dict.fromkeys(reference_ids, ("q1",)),
        )
        context = type(audit_context()).model_validate(context_payload)
        plan = AuditPlan.validate_payload(plan_payload, context=context)
        replay = ReviewedPlanReplay(
            plan=plan,
            provenance=replay.provenance.model_copy(
                update={"plan_sha256": canonical_plan_sha256(plan)}
            ),
        )
        payload["plan_sha256"] = replay.provenance.plan_sha256
    request = EditRequest.model_validate(payload)
    work = pipeline_input(replay=replay, request=request)
    compiler = {
        "qwen": partial(compile_qwen_indexed_instruction, reference_tag_style="qwen_angle"),
        "flux": compile_flux_reference_edit_instruction,
        "sdxl": compile_sdxl_clip_instruction,
        "v06": compile_edit_instruction,
    }[projection]
    sent = []

    def recording_editor(sent_request, instruction):
        # Labelled editor double captures the actual dispatch, not the reviewed input.
        sent.append((sent_request, instruction))
        result = editor_result()
        assert result.provenance is not None
        return result.model_copy(
            update={
                "provenance": result.provenance.model_copy(
                    update={"reference_inputs": reference_input_manifest(sent_request)}
                )
            }
        )

    def execute(context):
        return _with_job(
            CorrectionPipeline(
                editor=recording_editor,
                compiler=compiler,
                technical_verifier=lambda _request, _result: technical_report(),
                visual_verifier=lambda _request, _result, _technical: visual_report(),
                preservation=NATIVE_ONLY_PRESERVATION,
            ).run(work),
            context.job_id,
        )

    store = job_store(project_tmp)
    selected = replace(
        route(projection, execute, lambda: None), capability_id=request.capabilities.capability_id
    )
    job = queue_candidate(
        store, "prompt-evidence", projection, capability_id=selected.capability_id
    )
    coordinator = CandidateCoordinator(
        store=store, routes=(selected,), settings=settings(projection)
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW, (
        outcome.reason_code,
        store.candidates_for_job(job.job_id),
    )
    (record,) = store.candidates_for_job(job.job_id)
    summary = json.loads(store.read_artifact(record.result_artifact_id))
    ((sent_request, sent_instruction),) = sent
    assert sent_instruction == compiler(sent_request)
    if projection == "v06":
        assert "editor_prompt" not in summary
    else:
        evidence = summary["editor_prompt"]
        assert evidence == editor_prompt_record(sent_instruction)
        assert evidence["text"] == sent_instruction.text
        assert evidence["sha256"] == hashlib.sha256(sent_instruction.text.encode()).hexdigest()
        sent_images = (sent_request.source, *(item.image for item in sent_request.references))
        assert [item["index"] for item in evidence["images"]] == list(
            range(1, len(sent_images) + 1)
        )
        assert [item["sha256"] for item in evidence["images"]] == [
            hashlib.sha256(image.data).hexdigest() for image in sent_images
        ]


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
        {"preservation_strategy": "native_only"},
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


@pytest.mark.parametrize(
    ("payload", "requires_count"),
    [
        (_authorization_payload("sdxl", "replace"), False),
        (_authorization_payload("sdxl", "global", region_kind="global"), False),
        (_authorization_payload("sdxl", "reshape_pose", region_kind="placement"), False),
        (_authorization_payload("sdxl", "relation", region_kind="host_subregion"), False),
        (_authorization_payload("sdxl", "add"), True),
        (_authorization_payload("sdxl", "ADD"), True),
        (_authorization_payload("sdxl", "replace", visibility="not_observed"), True),
        (
            _authorization_payload(
                "sdxl", "relation", visibility="not_observed", region_kind="placement"
            ),
            True,
        ),
        (_authorization_payload("sdxl", "attribute", visibility="out_of_frame"), True),
        (_authorization_payload("sdxl", "replace", visibility="Visible"), True),
        (_authorization_payload("sdxl", "replace", region_kind="placement"), True),
        (_authorization_payload("sdxl", "attribute", region_kind="host_subregion"), True),
        (_authorization_payload("sdxl", "replace", region_kind="Existing"), True),
        (b'{"service":"sdxl"}', True),
        (b"not json", True),
        (
            b'{"support_request":{"reviewed_plan":{"plan":{"edits":'
            b'[{"operation":"replace","operation":"add"}]}}}}',
            True,
        ),
        (_raw_plan_payload({"entities": [], "regions": [], "edits": []}), True),
        (_raw_plan_payload({"edits": [{"operation": "replace"}]}), True),
        (
            _raw_plan_payload(
                {
                    "entities": [],
                    "regions": [],
                    "edits": [{"operation": 1, "target_entity_ids": [], "region_ids": []}],
                }
            ),
            True,
        ),
        (
            _raw_plan_payload(
                {
                    "entities": [
                        {"id": "e1", "visibility": "visible"},
                        {"id": "e1", "visibility": "not_observed"},
                    ],
                    "regions": [],
                    "edits": [
                        {"operation": "replace", "target_entity_ids": ["e1"], "region_ids": []}
                    ],
                }
            ),
            True,
        ),
        (
            _raw_plan_payload(
                {
                    "entities": [],
                    "regions": [],
                    "edits": [
                        {"operation": "replace", "target_entity_ids": ["e9"], "region_ids": []}
                    ],
                }
            ),
            True,
        ),
        (
            _raw_plan_payload(
                {
                    "entities": [],
                    "regions": [],
                    "edits": [
                        {"operation": "replace", "target_entity_ids": [], "region_ids": ["r9"]}
                    ],
                }
            ),
            True,
        ),
    ],
    ids=[
        "replace-observed",
        "global",
        "observed-spatial-placement-footprint",
        "observed-spatial-host-subregion",
        "add",
        "unknown-operation",
        "replace-unobserved-target",
        "relation-unobserved-footprint",
        "attribute-out-of-frame",
        "unknown-visibility",
        "replace-on-placement-footprint",
        "attribute-on-host-subregion",
        "unknown-region-kind",
        "no-plan",
        "unreadable",
        "duplicate-key",
        "no-edits",
        "no-entities-or-regions",
        "non-string-operation",
        "duplicate-entity-id",
        "unknown-target-entity",
        "unknown-region-id",
    ],
)
@pytest.mark.asyncio
async def test_r3_final_count_keys_on_the_shared_content_predicate(
    project_tmp, payload: bytes, requires_count: bool
) -> None:
    """R3 invariant I1: a candidate that introduces content can never complete uncounted.

    Neither automatic completion nor a human ACCEPT is available when the stored route
    authorization introduces content (a declared ADD, or any edit touching an entity
    SOURCE does not show), uses a footprint without being an observed spatial edit, or
    cannot be read with certainty; only an ordinary plan keeps the pre-R3 behaviour.
    """

    store = job_store(project_tmp)
    job = queue_candidate(store, "addition-job", authorization_payload=payload)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda context: passed_result(context.job_id), lambda: None),),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    if not requires_count:
        if payload == _authorization_payload("sdxl", "global", region_kind="global"):
            # A minimal authorization/result double cannot establish bound structure.
            assert outcome.state is CorrectionJobState.NEEDS_REVIEW
            assert outcome.reason_code == "global_structure_evidence_unbound"
        else:
            assert outcome.state is CorrectionJobState.COMPLETED
        return
    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert outcome.reason_code == PLACEMENT_FINAL_COUNT_REQUIRED
    with pytest.raises(CandidateCoordinatorError, match=PLACEMENT_FINAL_COUNT_REQUIRED):
        coordinator.review_candidate(
            job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=outcome.etag
        )
    rejected = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.REJECT, expected_etag=outcome.etag
    )
    assert rejected.state is not CorrectionJobState.COMPLETED


@pytest.mark.parametrize("lookup", ["missing", "store_error"])
@pytest.mark.asyncio
async def test_r3_unreadable_route_authorization_at_review_requires_the_final_count(
    project_tmp, monkeypatch: pytest.MonkeyPatch, lookup: str
) -> None:
    """R3 S1: a route authorization that vanishes or cannot be read at review fails closed.

    The candidate ran under a non-ADD authorization; if the record is missing or the
    store cannot read it when the human ACCEPTs, the coordinator cannot prove the plan
    has no ADD, so it demands the final count instead of completing.
    """

    store = job_store(project_tmp)
    job = queue_candidate(store, "lost-authorization-job")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda context: passed_result(context.job_id), lambda: None),),
        settings=settings("sdxl"),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert outcome.reason_code != PLACEMENT_FINAL_COUNT_REQUIRED

    def lost(*_args: object, **_kwargs: object) -> None:
        if lookup == "store_error":
            raise CorrectionJobStoreError("authorization index is unreadable")
        return None

    monkeypatch.setattr(store, "authorization_for_job_route", lost)
    with pytest.raises(CandidateCoordinatorError, match=PLACEMENT_FINAL_COUNT_REQUIRED):
        coordinator.review_candidate(
            job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=outcome.etag
        )
    assert store.get_job(job.job_id).state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW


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
        _authorization_payload("flux"),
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
                preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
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
                preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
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


# D6: real composite/pixel/gate flow with synthetic editor and visual-verifier doubles.
def composite_result(job_id: str = "job-1", *, dilation: int = 0) -> CorrectionPipelineResult:
    from test_composite_pipeline import _compose, _strategy

    binding, _editor, _visual = _compose(replace(_strategy(), mask_dilation_px=dilation))
    return _with_job(binding.runner(binding.work), job_id)


def composite_route(execute) -> CandidateRoute:
    return replace(
        route("sdxl", execute, lambda: None),
        preservation_strategy=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
        capability_id="sdxl-inpaint-capability",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("dilation", [0, 1])
async def test_automatic_composite_completes_with_bound_stored_evidence(
    project_tmp, dilation: int
) -> None:
    from test_support_assembly import SOURCE

    result = composite_result("automatic-composite", dilation=dilation)
    store = job_store(project_tmp)
    selected = composite_route(lambda _ctx: result)
    # Fixture capability identity comes from the real support composer.
    selected = replace(selected, capability_id=result.replay_key.capability_id)
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.COMPLETED
    assert outcome.reason_code == "candidate_accepted_automatically"
    record = store.candidates_for_job(job.job_id)[0]
    summary = json.loads(store.read_artifact(record.result_artifact_id))
    assert result.composite is not None
    assert summary["composite"]["provenance"] == result.composite.provenance.model_dump(mode="json")
    assert (
        summary["technical_report"]["candidate_sha256"] == result.composite.provenance.final_sha256
    )
    from image_correction.candidate_coordinator import verify_stored_composite

    measured = verify_stored_composite(store, record, max_image_pixels=64)
    assert measured.outside_mismatch_pixels == 0


@pytest.mark.parametrize(
    "defect",
    [
        "composite_missing",
        "composite_provenance_missing",
        "raw_technical_missing",
        "strategy_mismatch",
        "route_native",
        "outcome_no_op",
        "outside_record_missing",
        "core_record_missing",
        "band_record_missing",
        "outside_nonzero",
        "core_nonzero",
        "band_nonzero",
        "editor_claim",
        "source_hash",
        "mask_hash",
        "raw_hash",
        "final_hash",
        "raw_provenance_missing",
        "raw_provenance_hash",
        "raw_bytes",
        "final_bytes",
        "mask_bytes",
        "technical_missing",
        "technical_raw",
        "technical_source",
        "technical_metrics_missing",
        "technical_outside_missing",
        "technical_outside_nonzero",
        "technical_support_mismatch",
        "visual_missing",
        "visual_raw",
        "visual_source",
        "decision_missing",
        "decision_raw",
        "decision_not_passed",
        "decision_not_independent",
        "stage_mismatch",
        "persisted_candidate_missing",
        "persisted_candidate_duplicate",
        "persisted_source_missing",
        "persisted_source_wrong",
        "persisted_report_missing",
        "persisted_report_corrupt",
        "persisted_composite_missing",
        "persisted_mask_missing",
        "persisted_raw_missing",
        "persisted_ordinal_mismatch",
        "persisted_provenance_missing",
        "persisted_provenance_wrong",
        "persisted_technical_raw",
        "persisted_visual_raw",
        "persisted_final_unlinked",
        "persisted_mask_unlinked",
        "persisted_reviewed_mask_unlinked",
        "persisted_record_not_reviewable",
        "technical_checks_missing",
        "technical_check_failed",
        "native_labels_with_composite",
    ],
)
@pytest.mark.asyncio
async def test_automatic_composite_missing_or_mismatched_evidence_pauses(
    project_tmp, monkeypatch: pytest.MonkeyPatch, defect: str
) -> None:
    from test_support_assembly import SOURCE

    from image_correction.candidate_coordinator import COMPOSITE_EVIDENCE_UNBOUND

    result = composite_result(
        "automatic-composite", dilation=1 if defect == "persisted_reviewed_mask_unlinked" else 0
    )
    assert result.composite is not None and result.editor_result is not None
    composite = result.composite
    provenance = composite.provenance
    technical = result.technical_report
    assert technical is not None and technical.pixel_metrics is not None
    visual = result.visual_report
    decision = result.final_decision
    raw = result.editor_result.candidate
    assert visual is not None and decision is not None and raw is not None
    selected = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    if defect == "composite_missing":
        result = result.model_copy(update={"composite": None})
    elif defect == "composite_provenance_missing":
        composite = composite.model_copy(update={"provenance": None})
    elif defect == "raw_technical_missing":
        composite = composite.model_copy(update={"raw_technical_report": None})
    elif defect == "strategy_mismatch":
        result = result.model_copy(
            update={"preservation_strategy": PreservationStrategyName.NATIVE_ONLY}
        )
    elif defect == "native_labels_with_composite":
        result = result.model_copy(
            update={"preservation_strategy": PreservationStrategyName.NATIVE_ONLY}
        )
        selected = replace(selected, preservation_strategy=PreservationStrategyName.NATIVE_ONLY)
    elif defect == "route_native":
        selected = replace(selected, preservation_strategy=PreservationStrategyName.NATIVE_ONLY)
    elif defect == "outcome_no_op":
        provenance = provenance.model_copy(update={"outcome": "no_op"})
    elif defect.endswith("_record_missing"):
        field = {
            "outside": "outside_mismatch_pixels",
            "core": "core_mismatch_pixels",
            "band": "band_out_of_range_pixels",
        }[defect.split("_")[0]]
        values = provenance.model_dump()
        values.pop(field)
        provenance = type(provenance).model_validate(values)
    elif defect in {"outside_nonzero", "core_nonzero", "band_nonzero"}:
        field = {
            "outside": "outside_mismatch_pixels",
            "core": "core_mismatch_pixels",
            "band": "band_out_of_range_pixels",
        }[defect.split("_")[0]]
        provenance = provenance.model_copy(update={field: 1})
    elif defect == "editor_claim":
        provenance = provenance.model_copy(update={"editor_outside_preservation_claimed": True})
    elif defect in {"source_hash", "mask_hash", "raw_hash", "final_hash"}:
        field = {
            "source": "source_sha256",
            "mask": "support_mask_sha256",
            "raw": "raw_candidate_sha256",
            "final": "final_sha256",
        }[defect.split("_")[0]]
        provenance = provenance.model_copy(update={field: "d" * 64})
    elif defect.startswith("raw_provenance"):
        editor_provenance = result.editor_result.provenance
        assert editor_provenance is not None
        result = result.model_copy(
            update={
                "editor_result": result.editor_result.model_copy(
                    update={
                        "provenance": None
                        if defect.endswith("missing")
                        else editor_provenance.model_copy(update={"raw_candidate_sha256": "d" * 64})
                    }
                )
            }
        )
    elif defect == "raw_bytes":
        result = result.model_copy(
            update={
                "editor_result": result.editor_result.model_copy(
                    update={"candidate": raw.model_copy(update={"data": raw.data + b"corrupt"})}
                )
            }
        )
    elif defect == "final_bytes":
        composite = composite.model_copy(
            update={
                "final": composite.final.model_copy(
                    update={"data": composite.final.data + b"corrupt"}
                )
            }
        )
    elif defect == "mask_bytes":
        composite = composite.model_copy(
            update={"support_mask_png": composite.support_mask_png + b"corrupt"}
        )
    elif defect.startswith("technical_"):
        if defect == "technical_missing":
            technical = None
        elif defect == "technical_raw":
            technical = technical.model_copy(update={"candidate_sha256": raw.descriptor.sha256})
        elif defect == "technical_source":
            technical = technical.model_copy(update={"source_sha256": "d" * 64})
        elif defect == "technical_checks_missing":
            technical = technical.model_copy(update={"checks": technical.checks[:-1]})
        elif defect == "technical_check_failed":
            technical = technical.model_copy(
                update={
                    "checks": (
                        technical.checks[0].model_copy(
                            update={"status": TechnicalCheckStatus.FAILED}
                        ),
                        *technical.checks[1:],
                    )
                }
            )
        elif defect == "technical_metrics_missing":
            technical = technical.model_copy(update={"pixel_metrics": None})
        else:
            metric, value = {
                "technical_outside_missing": ("outside_support_changed_pixels", None),
                "technical_outside_nonzero": ("outside_support_changed_pixels", 1),
                "technical_support_mismatch": ("support_pixels", 1),
            }[defect]
            technical = technical.model_copy(
                update={"pixel_metrics": technical.pixel_metrics.model_copy(update={metric: value})}
            )
        result = result.model_copy(update={"technical_report": technical})
    elif defect.startswith("visual_"):
        if defect == "visual_missing":
            visual = None
        else:
            field, value = (
                ("candidate_sha256", raw.descriptor.sha256)
                if defect == "visual_raw"
                else ("source_sha256", "d" * 64)
            )
            visual = visual.model_copy(
                update={"provenance": visual.provenance.model_copy(update={field: value})}
            )
        result = result.model_copy(update={"visual_report": visual})
    elif defect.startswith("decision_"):
        if defect == "decision_missing":
            decision = None
        else:
            field, value = {
                "decision_raw": ("candidate_retained_sha256", raw.descriptor.sha256),
                "decision_not_passed": ("status", FinalResultStatus.NEEDS_REVIEW),
                "decision_not_independent": ("independent_visual_evidence", False),
            }[defect]
            decision = decision.model_copy(update={field: value})
        result = result.model_copy(update={"final_decision": decision})
    elif defect == "stage_mismatch":
        result = result.model_copy(update={"terminal_stage": PipelineStage.TECHNICAL_VERIFY})
    if defect != "composite_provenance_missing":
        composite = composite.model_copy(update={"provenance": provenance})
    if defect != "composite_missing":
        result = result.model_copy(update={"composite": composite})
    store = job_store(project_tmp)
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    if defect != "persisted_source_missing":
        store.add_artifact(
            job.job_id,
            CorrectionArtifactKind.SOURCE_IMAGE,
            "image/png",
            SOURCE if defect != "persisted_source_wrong" else b"wrong-source",
        )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    if defect.startswith("persisted_") and defect in {
        "persisted_provenance_missing",
        "persisted_provenance_wrong",
        "persisted_technical_raw",
        "persisted_visual_raw",
        "persisted_final_unlinked",
        "persisted_mask_unlinked",
        "persisted_reviewed_mask_unlinked",
        "persisted_record_not_reviewable",
    }:
        original_persist = coordinator._persist_candidate
        original_records = store.candidates_for_job

        def persist(*args):
            original_persist(*args)
            record = original_records(job.job_id)[0]
            summary = json.loads(store.read_artifact(record.result_artifact_id))
            if defect == "persisted_provenance_missing":
                del summary["composite"]["provenance"]
            elif defect == "persisted_provenance_wrong":
                summary["composite"]["provenance"]["source_sha256"] = "d" * 64
            elif defect == "persisted_technical_raw":
                summary["technical_report"]["candidate_sha256"] = raw.descriptor.sha256
            elif defect == "persisted_visual_raw":
                summary["visual_report"]["provenance"]["candidate_sha256"] = raw.descriptor.sha256
            elif defect in {
                "persisted_final_unlinked",
                "persisted_mask_unlinked",
                "persisted_reviewed_mask_unlinked",
            }:
                field = {
                    "persisted_final_unlinked": "artifact_id",
                    "persisted_mask_unlinked": "support_mask_artifact_id",
                    "persisted_reviewed_mask_unlinked": "reviewed_support_mask_artifact_id",
                }[defect]
                summary["composite"][field] = None
            artifact, _ = store.add_artifact(
                job.job_id,
                CorrectionArtifactKind.FINAL_REPORT,
                "application/json",
                json.dumps(summary).encode(),
            )
            modified = replace(
                record,
                result_artifact_id=artifact.artifact_id,
                result_sha256=artifact.sha256,
                reviewable=defect != "persisted_record_not_reviewable",
            )
            monkeypatch.setattr(store, "candidates_for_job", lambda _job_id: (modified,))

        monkeypatch.setattr(coordinator, "_persist_candidate", persist)
    elif defect == "persisted_candidate_missing":
        monkeypatch.setattr(coordinator, "_persist_candidate", lambda *_a: None)
    elif defect == "persisted_candidate_duplicate":
        original_records = store.candidates_for_job
        monkeypatch.setattr(
            store, "candidates_for_job", lambda job_id: original_records(job_id) * 2
        )
    elif defect == "persisted_ordinal_mismatch":
        original_records = store.candidates_for_job
        monkeypatch.setattr(
            store,
            "candidates_for_job",
            lambda job_id: tuple(replace(item, ordinal=9) for item in original_records(job_id)),
        )
    elif defect in {
        "persisted_composite_missing",
        "persisted_mask_missing",
        "persisted_raw_missing",
    }:
        original_artifacts = store.artifacts_for_job
        missing_kind = {
            "persisted_composite_missing": CorrectionArtifactKind.COMPOSITE_CANDIDATE,
            "persisted_mask_missing": CorrectionArtifactKind.SUPPORT_MASK,
            "persisted_raw_missing": CorrectionArtifactKind.RAW_CANDIDATE,
        }[defect]
        monkeypatch.setattr(
            store,
            "artifacts_for_job",
            lambda job_id: tuple(
                item for item in original_artifacts(job_id) if item.kind is not missing_kind
            ),
        )
    elif defect in {"persisted_report_missing", "persisted_report_corrupt"}:
        original_read = store.read_artifact

        def read(artifact_id):
            data = original_read(artifact_id)
            if b'"composite"' in data:
                if defect == "persisted_report_missing":
                    from image_correction.correction_jobs import CorrectionJobConflictError

                    raise CorrectionJobConflictError("test-owned missing report")
                return data + b"corrupt"
            return data

        monkeypatch.setattr(store, "read_artifact", read)
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    unreviewable = defect in {
        "persisted_candidate_duplicate",
        "technical_missing",
        "composite_provenance_missing",
        "raw_technical_missing",
        "persisted_candidate_missing",
        "persisted_ordinal_mismatch",
        "persisted_record_not_reviewable",
        "mask_hash",
        "raw_hash",
        "final_hash",
        "raw_bytes",
        "final_bytes",
        "mask_bytes",
        "persisted_report_corrupt",
    }
    assert outcome.state is (
        CorrectionJobState.NEEDS_REVIEW
        if unreviewable
        else CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    )
    assert outcome.reason_code == COMPOSITE_EVIDENCE_UNBOUND
    records = [item for item in store.candidates_for_job(job.job_id) if item.ordinal == 0]
    if not unreviewable:
        assert len(records) == 1 and records[0].reviewable
    else:
        assert outcome.state.is_terminal


@pytest.mark.asyncio
async def test_automatic_composite_empty_mask_keeps_no_op_pause(project_tmp) -> None:
    from test_composite_pipeline import _direct, _instruction_only_work, _mask, _strategy

    work = _instruction_only_work().model_copy(
        update={
            "diagnostic_support_mask_png": _mask((0, 0, 0, 0)),
        }
    )
    no_op, editor = _direct(_strategy(), work)
    result = _with_job(no_op, "empty-composite")
    store = job_store(project_tmp)
    selected = replace(composite_route(lambda _ctx: result), capability_id="sdxl-capability")
    job = queue_candidate(store, result.job_id)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.NEEDS_REVIEW
    assert outcome.reason_code == "candidate_support_mask_empty"
    assert editor.calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["record", "composite_artifact"])
async def test_automatic_composite_store_failure_is_terminal(
    project_tmp, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    from test_support_assembly import SOURCE

    from image_correction.candidate_coordinator import COMPOSITE_EVIDENCE_UNBOUND

    result = composite_result("store-failure")
    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    if failure == "record":

        def record_failure(_record):
            raise CorrectionJobLimitError("test-owned store failure")

        monkeypatch.setattr(store, "record_candidate", record_failure)
    else:
        original_add = store.add_artifact

        def artifact_failure(job_id, kind, media_type, data, **kwargs):
            if kind is CorrectionArtifactKind.COMPOSITE_CANDIDATE:
                raise OSError("test-owned store failure")
            return original_add(job_id, kind, media_type, data, **kwargs)

        monkeypatch.setattr(store, "add_artifact", artifact_failure)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.NEEDS_REVIEW
    assert outcome.state.is_terminal
    assert outcome.reason_code == COMPOSITE_EVIDENCE_UNBOUND
    assert store.candidates_for_job(job.job_id) == ()
    assert store.get_job(job.job_id) == outcome
    for decision in CandidateReviewDecision:
        with pytest.raises(CandidateCoordinatorError, match="not awaiting review"):
            coordinator.review_candidate(job.job_id, decision=decision, expected_etag=outcome.etag)


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["missing", "mismatch"])
@pytest.mark.parametrize(
    "kind",
    [
        CorrectionArtifactKind.SOURCE_IMAGE,
        CorrectionArtifactKind.RAW_CANDIDATE,
        CorrectionArtifactKind.COMPOSITE_CANDIDATE,
        CorrectionArtifactKind.SUPPORT_MASK,
        CorrectionArtifactKind.FINAL_REPORT,
        "reviewed_mask",
        "unbound_source",
    ],
)
async def test_review_accept_requires_durable_composite_integrity(
    project_tmp, kind: CorrectionArtifactKind | str, fault: str
) -> None:
    from test_support_assembly import SOURCE

    from image_correction.candidate_coordinator import COMPOSITE_EVIDENCE_UNBOUND

    result = composite_result("review-integrity", dilation=1)
    # Quality evidence is deliberately absent: only artifact integrity is mandatory for humans.
    result = result.model_copy(update={"visual_report": None})
    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    if kind != "unbound_source":
        store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert paused.reason_code == COMPOSITE_EVIDENCE_UNBOUND
    if kind != "unbound_source":
        assert result.composite is not None
        if kind == "reviewed_mask":
            artifact = next(
                item
                for item in store.artifacts_for_job(job.job_id)
                if item.sha256 == result.composite.provenance.reviewed_support_mask_sha256
            )
        else:
            artifact = next(
                item for item in store.artifacts_for_job(job.job_id) if item.kind is kind
            )
        path = project_tmp / "candidate-artifacts" / artifact.relative_path
        assert path.is_file()
        if fault == "missing":
            path.unlink()
        else:
            path.write_bytes(b"x" * path.stat().st_size)
    with pytest.raises(CandidateCoordinatorError, match=f"^{COMPOSITE_EVIDENCE_UNBOUND}$"):
        coordinator.review_candidate(
            job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
        )
    assert store.get_job(job.job_id) == paused
    rejected = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.REJECT, expected_etag=paused.etag
    )
    assert rejected.state is CorrectionJobState.CANDIDATE_QUEUED
    assert rejected.candidate_index == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", list(CandidateReviewMode))
@pytest.mark.parametrize("legacy_measurements", [False, True])
async def test_review_can_accept_intact_composite_without_automated_visual_checks(
    project_tmp, mode: CandidateReviewMode, legacy_measurements: bool
) -> None:
    from test_support_assembly import SOURCE

    result = composite_result("human-quality")
    result = result.model_copy(update={"visual_report": None})
    if legacy_measurements:
        assert result.composite is not None
        values = result.composite.provenance.model_dump(mode="json")
        for field in (
            "verification_schema",
            "outside_mismatch_pixels",
            "core_mismatch_pixels",
            "band_out_of_range_pixels",
        ):
            values.pop(field)
        result = result.model_copy(
            update={
                "composite": result.composite.model_copy(
                    update={"provenance": CompositeProvenance.model_validate(values)}
                )
            }
        )
    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    coordinator = CandidateCoordinator(
        store=store, routes=(selected,), settings=settings("sdxl", review_mode=mode)
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    accepted = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
    )
    assert accepted.state is CorrectionJobState.COMPLETED
    assert accepted.reason_code == "candidate_accepted_by_review"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "missing",
    [
        "outside_mismatch_pixels",
        "core_mismatch_pixels",
        "band_out_of_range_pixels",
        "all_measurements",
        "verification_schema",
        "legacy_zeros",
        "none",
    ],
)
async def test_serialized_omitted_measurements_never_authorize_replay(
    project_tmp, missing: str
) -> None:
    from test_support_assembly import SOURCE

    from image_correction.candidate_coordinator import COMPOSITE_EVIDENCE_UNBOUND, _result_summary

    fields = {"outside_mismatch_pixels", "core_mismatch_pixels", "band_out_of_range_pixels"}
    result = composite_result("replay-absence")
    assert result.composite is not None
    values = result.composite.provenance.model_dump(mode="json")
    removed = (
        set()
        if missing == "none"
        else fields
        if missing == "all_measurements"
        else {"verification_schema" if missing == "legacy_zeros" else missing}
    )
    for field in removed:
        values.pop(field)
    omitted = CompositeProvenance.model_validate(values)
    result = result.model_copy(
        update={"composite": result.composite.model_copy(update={"provenance": omitted})}
    )
    summary = _result_summary(result, composite_artifact_id=None)
    # Use the actual durable JSON round trip, not field-set bookkeeping.
    restored_values = json.loads(json.dumps(summary))["composite"]["provenance"]
    for field in removed:
        assert restored_values[field] is None
    restored = CompositeProvenance.model_validate(restored_values)
    for field in removed:
        assert getattr(restored, field) is None
    result = result.model_copy(
        update={"composite": result.composite.model_copy(update={"provenance": restored})}
    )
    replay = PipelineReplayRecord(key=result.replay_key, result=result)
    hit = _replay_hit(replay, replay.key)
    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: hit), capability_id=result.replay_key.capability_id
    )
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is (
        CorrectionJobState.COMPLETED
        if missing == "none"
        else CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    )
    assert outcome.reason_code == (
        "candidate_accepted_automatically" if missing == "none" else COMPOSITE_EVIDENCE_UNBOUND
    )


@pytest.mark.asyncio
async def test_resumed_later_composite_route_rechecks_durable_evidence(project_tmp) -> None:
    from image_correction.candidate_coordinator import COMPOSITE_EVIDENCE_UNBOUND

    result = composite_result("later-composite")
    store = job_store(project_tmp)
    first = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    second = replace(first, service_id="later")
    job = queue_candidate(store, result.job_id, "sdxl", "later", capability_id=first.capability_id)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(first, second),
        settings=settings("sdxl", "later", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.reason_code == COMPOSITE_EVIDENCE_UNBOUND
    queued = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.REJECT, expected_etag=paused.etag
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert outcome.reason_code == COMPOSITE_EVIDENCE_UNBOUND
    assert outcome.candidate_index == 1
    assert len(store.candidates_for_job(job.job_id)) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["max_edit_rounds", "strategy", "service", "unchanged"])
async def test_review_accept_binds_persisted_route_after_configuration_change(
    project_tmp, change: str
) -> None:
    from test_support_assembly import SOURCE

    result = composite_result("review-route-change")
    store = job_store(project_tmp)
    first = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    second = replace(first, service_id="later")
    job = queue_candidate(store, result.job_id, "sdxl", "later", capability_id=first.capability_id)
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    original_settings = settings("sdxl", "later")
    coordinator = CandidateCoordinator(
        store=store, routes=(first, second), settings=original_settings
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    queued = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.REJECT, expected_etag=paused.etag
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert paused.reason_code == "candidate_review_required"
    assert paused.candidate_index == 1
    changed_settings = original_settings
    if change == "max_edit_rounds":
        changed_settings = replace(original_settings, max_edit_rounds=1)
    elif change == "strategy":
        second = replace(second, preservation_strategy=PreservationStrategyName.NATIVE_ONLY)
    elif change == "service":
        second = replace(second, service_id="replacement")
        changed_settings = replace(original_settings, ordered_service_ids=("sdxl", "replacement"))
    # Reconstruct the coordinator as on restart, without changing the persisted evidence.
    reloaded = CandidateCoordinator(store=store, routes=(first, second), settings=changed_settings)
    records = store.candidates_for_job(job.job_id)
    if change == "unchanged":
        accepted = reloaded.review_candidate(
            job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
        )
        assert accepted.state is CorrectionJobState.COMPLETED
    elif change == "max_edit_rounds":
        with pytest.raises(CandidateCoordinatorError, match=r"2 candidate routes .* allows 1"):
            reloaded.review_candidate(
                job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
            )
        assert store.get_job(job.job_id) == paused
        assert store.candidates_for_job(job.job_id) == records
    else:
        with pytest.raises(CandidateCoordinatorError, match=r"^candidate_review_route_mismatch$"):
            reloaded.review_candidate(
                job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
            )
        assert store.get_job(job.job_id) == paused
        assert store.candidates_for_job(job.job_id) == records
        rejected = reloaded.review_candidate(
            job.job_id, decision=CandidateReviewDecision.REJECT, expected_etag=paused.etag
        )
        assert rejected.state is CorrectionJobState.CANDIDATE_QUEUED
        assert rejected.candidate_index == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("identity", ["both", "strategy_only", "provenance_only"])
async def test_review_accept_identifies_composite_from_persisted_evidence(
    project_tmp, identity: str
) -> None:
    from test_support_assembly import SOURCE

    result = composite_result("persisted-composite-identity")
    if identity == "strategy_only":
        result = result.model_copy(update={"composite": None})
    elif identity == "provenance_only":
        result = result.model_copy(
            update={"preservation_strategy": PreservationStrategyName.NATIVE_ONLY}
        )
    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    source, _ = store.add_artifact(
        job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE
    )
    coordinator = CandidateCoordinator(store=store, routes=(selected,), settings=settings("sdxl"))
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.reason_code == "candidate_review_required"
    (project_tmp / "candidate-artifacts" / source.relative_path).unlink()
    reloaded = CandidateCoordinator(
        store=store,
        routes=(replace(selected, preservation_strategy=PreservationStrategyName.NATIVE_ONLY),),
        settings=settings("sdxl"),
    )
    with pytest.raises(CandidateCoordinatorError, match=r"^composite_evidence_unbound$"):
        reloaded.review_candidate(
            job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
        )
    assert store.get_job(job.job_id) == paused
    rejected = reloaded.review_candidate(
        job.job_id, decision=CandidateReviewDecision.REJECT, expected_etag=paused.etag
    )
    assert rejected.state is CorrectionJobState.CANDIDATE_QUEUED


@pytest.mark.asyncio
@pytest.mark.parametrize("site", ["record", "composite_artifact"])
async def test_composite_persistence_programming_error_propagates(
    project_tmp, monkeypatch: pytest.MonkeyPatch, site: str
) -> None:
    result = composite_result("persistence-programming-error")
    store = job_store(project_tmp)
    cleaned: list[str] = []
    selected = replace(
        composite_route(lambda _ctx: result),
        capability_id=result.replay_key.capability_id,
        cancel_and_cleanup=cleaned.append,
    )
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    error = AttributeError("test-owned programming defect")
    if site == "record":

        def record_failure(_record):
            raise error

        monkeypatch.setattr(store, "record_candidate", record_failure)
    else:
        original_add = store.add_artifact

        def artifact_failure(job_id, kind, media_type, data, **kwargs):
            if kind is CorrectionArtifactKind.COMPOSITE_CANDIDATE:
                raise error
            return original_add(job_id, kind, media_type, data, **kwargs)

        monkeypatch.setattr(store, "add_artifact", artifact_failure)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    with pytest.raises(AttributeError) as raised:
        await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert raised.value is error
    current = store.get_job(job.job_id)
    assert current is not None and current.state is CorrectionJobState.CANDIDATE_RUNNING
    assert store.candidates_for_job(job.job_id) == ()
    assert cleaned == [job.job_id]
    assert coordinator._admitted == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("evidence", ["native", "provenance", "composite"])
async def test_review_accept_legacy_strategy_requires_null_composite(
    project_tmp, monkeypatch: pytest.MonkeyPatch, evidence: str
) -> None:
    store = job_store(project_tmp)
    if evidence == "composite":
        result = composite_result("legacy-native-report")
        selected = replace(
            composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
        )
    else:
        selected = route("sdxl", lambda ctx: passed_result(ctx.job_id), lambda: None)
    job = queue_candidate(store, "legacy-native-report", capability_id=selected.capability_id)
    coordinator = CandidateCoordinator(store=store, routes=(selected,), settings=settings("sdxl"))
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    record = store.candidates_for_job(job.job_id)[0]
    summary = json.loads(store.read_artifact(record.result_artifact_id))
    summary.pop("preservation_strategy")
    if evidence == "provenance":
        summary["composite"] = {}
    artifact, _ = store.add_artifact(
        job.job_id,
        CorrectionArtifactKind.FINAL_REPORT,
        "application/json",
        json.dumps(summary).encode(),
    )
    record = replace(record, result_artifact_id=artifact.artifact_id, result_sha256=artifact.sha256)
    monkeypatch.setattr(store, "candidates_for_job", lambda _job_id: (record,))

    def forbid_composite_check(_record):
        raise AssertionError("legacy native acceptance must not require composite integrity")

    monkeypatch.setattr(coordinator, "_has_durable_composite_integrity", forbid_composite_check)
    if evidence == "native":
        accepted = coordinator.review_candidate(
            job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
        )
        assert accepted.state is CorrectionJobState.COMPLETED
    else:
        with pytest.raises(CandidateCoordinatorError, match=r"^composite_evidence_unbound$"):
            coordinator.review_candidate(
                job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
            )
        assert store.get_job(job.job_id) == paused
        rejected = coordinator.review_candidate(
            job.job_id, decision=CandidateReviewDecision.REJECT, expected_etag=paused.etag
        )
        assert rejected.state is CorrectionJobState.CANDIDATE_QUEUED


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault", ["hash", "job", "root", "json", "strategy", "strategy_type", "missing"]
)
async def test_review_accept_requires_bound_persisted_report(
    project_tmp, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    store = job_store(project_tmp)
    selected = route("sdxl", lambda ctx: passed_result(ctx.job_id), lambda: None)
    job = queue_candidate(store, "review-report-binding")
    coordinator = CandidateCoordinator(store=store, routes=(selected,), settings=settings("sdxl"))
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    record = store.candidates_for_job(job.job_id)[0]
    if fault == "hash":
        record = replace(record, result_sha256="d" * 64)
    elif fault == "missing":
        artifact = next(
            item
            for item in store.artifacts_for_job(job.job_id)
            if item.artifact_id == record.result_artifact_id
        )
        (project_tmp / "candidate-artifacts" / artifact.relative_path).unlink()
    else:
        summary = json.loads(store.read_artifact(record.result_artifact_id))
        if fault == "job":
            summary["job_id"] = "other-job"
        elif fault == "strategy":
            summary["preservation_strategy"] = "unknown"
        elif fault == "strategy_type":
            summary["preservation_strategy"] = None
        elif fault == "root":
            summary = []
        data = b"invalid-json" if fault == "json" else json.dumps(summary).encode()
        artifact, _ = store.add_artifact(
            job.job_id, CorrectionArtifactKind.FINAL_REPORT, "application/json", data
        )
        record = replace(
            record, result_artifact_id=artifact.artifact_id, result_sha256=artifact.sha256
        )
    monkeypatch.setattr(store, "candidates_for_job", lambda _job_id: (record,))
    with pytest.raises(CandidateCoordinatorError, match=r"^composite_evidence_unbound$"):
        coordinator.review_candidate(
            job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
        )
    assert store.get_job(job.job_id) == paused
    rejected = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.REJECT, expected_etag=paused.etag
    )
    assert rejected.state is CorrectionJobState.CANDIDATE_QUEUED


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", ["trust_all", "model", "provider"])
async def test_automatic_composite_self_verification_obeys_scope(project_tmp, scope: str) -> None:
    from test_composite_pipeline import _compose, _strategy
    from test_support_assembly import SOURCE

    from image_correction.result_gate import (
        CandidateExecutionStatus,
        ResultGateInput,
        apply_result_gate,
    )

    binding, _, _ = _compose(_strategy())
    result = _with_job(binding.runner(binding.work), "self-verification")
    assert result.visual_report is not None
    values = result.visual_report.provenance.model_dump()
    values.pop("relation")
    values.update(
        independence_scope=scope,
        verifier_provider_id=values["planner_provider_id"],
        verifier_model_id=values["planner_model_id"],
    )
    provenance = type(result.visual_report.provenance).model_validate(values)
    visual = result.visual_report.model_copy(update={"provenance": provenance})
    decision = apply_result_gate(
        ResultGateInput(
            execution_status=CandidateExecutionStatus.READY,
            requirements=binding.work.requirements,
            preservation_goals=binding.work.preservation_goals,
            preservation_mode=binding.work.requested_preservation_mode,
            exact_pixel_evidence=False,
            technical_report=result.technical_report,
            visual_report=visual,
        )
    )
    result = result.model_copy(update={"visual_report": visual, "final_decision": decision})
    assert not decision.independent_visual_evidence
    assert provenance.relation == "same_model"
    store = job_store(project_tmp)
    selected = replace(
        composite_route(lambda _ctx: result), capability_id=result.replay_key.capability_id
    )
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    store.add_artifact(job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    if scope == "trust_all":
        assert outcome.state is CorrectionJobState.COMPLETED
        assert outcome.reason_code == "candidate_accepted_automatically"
    else:
        assert outcome.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    record = store.candidates_for_job(job.job_id)[0]
    summary = json.loads(store.read_artifact(record.result_artifact_id))
    assert summary["visual_report"]["provenance"]["relation"] == "same_model"
    assert summary["visual_report"]["provenance"]["independence_scope"] == scope
    assert summary["final_decision"]["independent_visual_evidence"] is False


@pytest.mark.asyncio
async def test_dispatch_cancel_signal_reads_no_store_and_tracks_cancel(project_tmp, monkeypatch):
    store = job_store(project_tmp)
    job = queue_candidate(store, "dispatch-cancel-job")
    observed = []

    def execute(context):
        signal = context.dispatch_cancel_requested
        assert signal is not None
        with monkeypatch.context() as scope:
            scope.setattr(
                store, "get_job", lambda *a: pytest.fail("late durable cancellation read")
            )
            assert signal() is False
            coordinator._cancel_events[context.job_id].set()
            assert signal() is True
        observed.append(context.job_id)
        return cancelled_result(context.job_id)

    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", execute, lambda: None),),
        settings=settings("sdxl", support_timeout_seconds=4.0, candidate_timeout_seconds=10.0),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert observed == [job.job_id]
    assert outcome.state is CorrectionJobState.CANCELLED
