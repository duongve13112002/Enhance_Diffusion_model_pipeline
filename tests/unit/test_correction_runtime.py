"""Durable composition tests without provider, model, GPU, or network work."""

from __future__ import annotations

import asyncio
import hashlib
import io
import shutil
import threading
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from PIL import Image
from test_correction_gate import ScriptedAuditor, UnusedQwenProvider
from test_reference_pipeline import NOW, _bundle
from test_reference_pipeline import _request as reference_request

from image_correction.audit_service import AuditInvocation
from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateCoordinatorSettings,
    CandidatePolicyMode,
    CandidateReviewMode,
    CandidateRoute,
    CandidateRouteCallbacks,
    candidate_routes_from_runtime,
    candidate_settings_from_runtime,
)
from image_correction.config import RuntimeSettings, load_runtime_settings, resolve_runtime_settings
from image_correction.contracts import (
    CorrectionPolicy,
    CorrectionRequest,
    CorrectionRequestV06,
    ImageSize,
)
from image_correction.correction_composition import technical_profiles_from_runtime
from image_correction.correction_gate import CorrectionGateInvocation, RequirementAuditCoordinator
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionAuthorizationRecord,
    CorrectionJobState,
    CorrectionJobStore,
    CorrectionStoreLimits,
    DurableCorrectionJob,
)
from image_correction.correction_jobs_api import correction_api_limits_from_runtime
from image_correction.correction_pipeline import CorrectionPipelineResult
from image_correction.correction_runtime import (
    CorrectionRuntimeError,
    CorrectionRuntimeSettings,
    DurableCorrectionRuntime,
    correction_settings_from_runtime,
    correction_store_from_runtime,
)
from image_correction.gemini_call_ledger import GeminiCallLedger
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import LocalImageAttachment
from image_correction.requirement_planner import (
    PlannerImage,
    RequirementPlannerService,
    RequirementPlanningInvocation,
)
from image_correction.requirement_runtime import RequirementAuditRuntime
from image_correction.vlm_prompts import ImageManifestEntry


def png_bytes() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (8, 8), (20, 40, 60)).save(output, format="PNG")
    return output.getvalue()


def request(source: bytes) -> CorrectionRequest:
    return CorrectionRequest(
        request_id="runtime-job",
        original_prompt="entity:cat",
        enhanced_prompt=None,
        source_image_id="source-1",
        source_sha256=hashlib.sha256(source).hexdigest(),
        source_size=ImageSize(width=8, height=8),
        user_selections={},
        explicit_reference_ids=(),
        policy=CorrectionPolicy(max_extra_vlm_calls=0),
        provider_profile_id="test-profile",
        output_dir="runs/runtime-job",
        upstream_metadata={"fixture": "runtime"},
    )


def gate_invocation(project_tmp: Path, correction_request: CorrectionRequest, source: bytes):
    source_path = project_tmp / "runtime-source.png"
    source_path.write_bytes(source)
    original = build_prompt_envelope(
        prompt_id="original-prompt",
        role=PromptRole.ORIGINAL,
        raw_content=correction_request.original_prompt,
        declared_format=PromptFormat.TAGS,
    )
    planning = RequirementPlanningInvocation(
        request_id=correction_request.request_id,
        allow_cloud=correction_request.policy.allow_cloud,
        original_prompt=original,
        source_image=PlannerImage(
            image_id=correction_request.source_image_id,
            sha256=correction_request.source_sha256,
            media_type="image/png",
            width=8,
            height=8,
            data=source,
        ),
    )
    attachment = LocalImageAttachment(
        ImageManifestEntry(
            label="SOURCE",
            image_id=correction_request.source_image_id,
            sha256=correction_request.source_sha256,
            width=8,
            height=8,
        ),
        source_path,
    )
    return CorrectionGateInvocation(
        request=correction_request,
        planning=planning,
        audit=AuditInvocation(request=correction_request, source_image=attachment),
    )


def durable_store(project_tmp: Path) -> CorrectionJobStore:
    return CorrectionJobStore(
        project_tmp.parents[2],
        project_tmp / "runtime.sqlite3",
        project_tmp / "runtime-artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=500,
            max_transaction_records=2,
            max_recovery_jobs=10,
            retention_seconds=60,
        ),
    )


def candidate_settings() -> CandidateCoordinatorSettings:
    return CandidateCoordinatorSettings(
        policy_mode=CandidatePolicyMode.SINGLE,
        ordered_service_ids=("sdxl",),
        review_mode=CandidateReviewMode.ALWAYS_REVIEW,
        max_concurrent_jobs=2,
        max_queue_jobs=2,
        support_timeout_seconds=1.0,
        candidate_timeout_seconds=5.0,
        shutdown_timeout_seconds=0.5,
        max_editor_logical_calls=1,
        max_safe_transport_attempts=3,
        retry_ambiguous_outcomes=False,
        max_edit_rounds=1,
        gpu_ids=(0,),
        max_gpu_workers=1,
    )


def runtime_settings() -> CorrectionRuntimeSettings:
    return CorrectionRuntimeSettings(
        max_concurrent_jobs=2,
        max_queue_jobs=2,
        job_timeout_seconds=10.0,
        planning_timeout_seconds=5.0,
        reference_timeout_seconds=4.0,
        shutdown_timeout_seconds=0.5,
        max_request_bytes=1_000_000,
        max_source_image_pixels=1_000,
        max_planner_logical_calls=1,
        max_edit_rounds=1,
        max_extra_vlm_calls=1,
        save_artifacts=True,
        allow_cloud=False,
        allow_pose_change=False,
        allow_layout_change=False,
        allow_global_edit=False,
        allow_approved_placement=False,
        require_same_size=True,
        config_sha256="c" * 64,
    )


class BlockingAuditor(ScriptedAuditor):
    def __init__(self) -> None:
        super().__init__(mode="edit")
        self.entered = threading.Event()
        self.released = threading.Event()

    def audit(self, invocation):  # type: ignore[no-untyped-def]
        self.entered.set()
        self.released.wait(timeout=2.0)
        return super().audit(invocation)

    def cancel(self, request_id: str) -> None:
        assert request_id == "runtime-job"
        self.released.set()


def composed_runtime(
    project_tmp: Path,
    *,
    auditor: ScriptedAuditor | None = None,
    allow_cloud: bool = False,
) -> DurableCorrectionRuntime:
    store = durable_store(project_tmp)
    planner = RequirementPlannerService(
        include_source_image=False, max_atomic_excerpt_units=4, qwen=UnusedQwenProvider()
    )
    active_auditor = auditor or ScriptedAuditor(mode="edit")
    requirement_runtime = RequirementAuditRuntime(
        coordinator=RequirementAuditCoordinator(planner=planner, auditor=active_auditor),
        planner=planner,
        auditor=active_auditor,  # type: ignore[arg-type]
        gemini_call_ledger=GeminiCallLedger(
            project_tmp.parents[2],
            project_tmp / "gemini.sqlite3",
        ),
    )

    def unreachable(_context: object) -> CorrectionPipelineResult:
        raise AssertionError("planning tests must not execute a candidate")

    candidates = CandidateCoordinator(
        store=store,
        routes=(
            CandidateRoute(
                service_id="sdxl",
                capability_id="sdxl-capability",
                production_eligible=True,
                evaluation_only=False,
                resource_domain="gpu-editors",
                supports=lambda _job_id: True,
                execute=unreachable,  # type: ignore[arg-type]
                cancel_and_cleanup=lambda _job_id: None,
            ),
        ),
        settings=candidate_settings(),
    )
    return DurableCorrectionRuntime(
        store=store,
        requirement_runtime=requirement_runtime,
        candidates=candidates,
        settings=replace(runtime_settings(), allow_cloud=allow_cloud),
    )


@pytest.mark.asyncio
async def test_qwen_first_planning_persists_review_and_exact_resume(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    correction_request = request(source)
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="runtime-submit",
        evaluated_at=datetime.now(UTC),
    )
    planned, outcome = await runtime.execute_planning(
        submission,
        gate_invocation(project_tmp, correction_request, source),
    )

    assert planned.state is CorrectionJobState.AWAITING_PLAN_REVIEW
    assert outcome is not None and outcome.review_bundle is not None
    artifacts = runtime.store.artifacts_for_job(planned.job_id)
    assert {item.kind for item in artifacts} == {
        CorrectionArtifactKind.REQUEST,
        CorrectionArtifactKind.SOURCE_IMAGE,
        CorrectionArtifactKind.PLANNING_EVIDENCE,
        CorrectionArtifactKind.PLAN_REVIEW_BUNDLE,
    }

    await runtime.close()


@pytest.mark.asyncio
async def test_profile_without_cloud_permission_rejects_cloud_request(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp, allow_cloud=False)
    source = png_bytes()
    correction_request = request(source).model_copy(
        update={"policy": CorrectionPolicy(allow_cloud=True, max_extra_vlm_calls=0)}
    )

    with pytest.raises(CorrectionRuntimeError, match="cloud permission exceeds deployment policy"):
        runtime.submit(
            correction_request,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="cloud-policy-rejected",
            evaluated_at=datetime.now(UTC),
        )
    await runtime.close()


@pytest.mark.asyncio
async def test_satisfied_planning_completes_without_candidate_or_review_bundle(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp, auditor=ScriptedAuditor(mode="no_op"))
    source = png_bytes()
    correction_request = request(source)
    submitted = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="runtime-no-op",
        evaluated_at=datetime.now(UTC),
    )
    completed, outcome = await runtime.execute_planning(
        submitted,
        gate_invocation(project_tmp, correction_request, source),
    )
    assert completed.state is CorrectionJobState.COMPLETED
    assert completed.reason_code == "planning_no_op"
    assert outcome is not None and outcome.review_bundle is None
    assert CorrectionArtifactKind.PLAN_REVIEW_BUNDLE not in {
        item.kind for item in runtime.store.artifacts_for_job(completed.job_id)
    }
    await runtime.close()


@pytest.mark.asyncio
async def test_reviewed_authorization_binds_plan_route_and_configuration(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    correction_request = request(source)
    submitted = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="reviewed-route",
        evaluated_at=datetime.now(UTC),
    )
    planned, outcome = await runtime.execute_planning(
        submitted,
        gate_invocation(project_tmp, correction_request, source),
    )
    assert outcome is not None and outcome.review_bundle is not None
    review = next(
        item
        for item in runtime.store.artifacts_for_job(planned.job_id)
        if item.kind is CorrectionArtifactKind.PLAN_REVIEW_BUNDLE
    )
    payload, _ = runtime.store.add_artifact(
        planned.job_id,
        CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
        "application/json",
        b'{"reviewed":"test-only"}',
    )
    record = CorrectionAuthorizationRecord(
        authorization_id="reviewed-route-auth",
        job_id=planned.job_id,
        actor_id=planned.actor_id,
        service_id="sdxl",
        capability_id="sdxl-capability",
        request_sha256=planned.request_sha256,
        review_bundle_sha256=review.sha256,
        config_sha256=runtime_settings().config_sha256,
        payload_artifact_id=payload.artifact_id,
        etag="d" * 64,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
        created_at=datetime.now(UTC),
    )
    runtime.store.register_authorization(record, idempotency_key="route-auth")

    with pytest.raises(CorrectionRuntimeError, match="unavailable"):
        runtime.authorize_registered_candidates(
            planned.job_id,
            expected_etag=planned.etag,
            authorization_id="missing",
        )
    with pytest.raises(CorrectionRuntimeError, match="ETag is stale"):
        runtime.authorize_registered_candidates(
            planned.job_id,
            expected_etag="e" * 64,
            authorization_id=record.authorization_id,
        )
    queued = runtime.authorize_registered_candidates(
        planned.job_id,
        expected_etag=planned.etag,
        authorization_id=record.authorization_id,
    )
    assert queued.state is CorrectionJobState.CANDIDATE_QUEUED
    assert queued.candidate_index == 0
    assert CorrectionArtifactKind.REVIEWED_PLAN in {
        item.kind for item in runtime.store.artifacts_for_job(queued.job_id)
    }
    with pytest.raises(CorrectionRuntimeError, match="not awaiting plan review"):
        runtime.authorize_registered_candidates(
            queued.job_id,
            expected_etag=queued.etag,
            authorization_id=record.authorization_id,
        )
    await runtime.close()


@pytest.mark.asyncio
async def test_planning_exception_is_persisted_as_ambiguous_review(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    correction_request = request(source)
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="runtime-exception",
        evaluated_at=datetime.now(UTC),
    )

    async def fail(_invocation: object) -> object:
        raise RuntimeError("test-only coordinator failure")

    runtime._requirements.coordinator.run = fail  # type: ignore[method-assign]
    planned, outcome = await runtime.execute_planning(
        submission,
        gate_invocation(project_tmp, correction_request, source),
    )

    assert outcome is None
    assert planned.state is CorrectionJobState.NEEDS_REVIEW
    assert planned.reason_code == "planning_outcome_ambiguous"
    await runtime.close()


@pytest.mark.asyncio
async def test_planning_cancel_waits_for_cleanup_before_durable_acknowledgement(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    correction_request = request(source)
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="runtime-cancel",
        evaluated_at=datetime.now(UTC),
    )
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def wait_until_cancelled(_invocation: object) -> object:
        started.set()
        try:
            await asyncio.Future()
        finally:
            cleaned.set()

    runtime._requirements.coordinator.run = wait_until_cancelled  # type: ignore[method-assign]
    task = asyncio.create_task(
        runtime.execute_planning(
            submission,
            gate_invocation(project_tmp, correction_request, source),
        )
    )
    await started.wait()
    running = runtime.store.get_job(submission.job.job_id)
    assert running is not None and running.state is CorrectionJobState.PLANNING

    requested = runtime.request_cancel(running.job_id, expected_etag=running.etag)
    assert requested.state is CorrectionJobState.PLANNING
    assert requested.cancel_requested is True
    still_running = runtime.store.get_job(running.job_id)
    assert still_running is not None and still_running.state is CorrectionJobState.PLANNING

    cancelled, outcome = await task
    assert cleaned.is_set()
    assert outcome is None
    assert cancelled.state is CorrectionJobState.CANCELLED
    assert cancelled.reason_code == "cancellation_acknowledged"
    await runtime.close()


@pytest.mark.asyncio
async def test_planning_cancel_interrupts_and_drains_request_scoped_audit(
    project_tmp: Path,
) -> None:
    auditor = BlockingAuditor()
    runtime = composed_runtime(project_tmp, auditor=auditor)
    source = png_bytes()
    correction_request = request(source)
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="runtime-audit-cancel",
        evaluated_at=datetime.now(UTC),
    )
    task = asyncio.create_task(
        runtime.execute_planning(
            submission,
            gate_invocation(project_tmp, correction_request, source),
        )
    )
    await asyncio.to_thread(auditor.entered.wait, 1.0)
    running = runtime.store.get_job(submission.job.job_id)
    assert running is not None and running.state is CorrectionJobState.PLANNING

    cancelled = await runtime.request_cancel_and_interrupt(
        running.job_id,
        expected_etag=running.etag,
    )
    result, outcome = await task

    assert auditor.released.is_set()
    assert cancelled.state is CorrectionJobState.CANCELLED
    assert result.state is CorrectionJobState.CANCELLED
    assert outcome is None
    await runtime.close()


@pytest.mark.asyncio
async def test_runtime_close_drains_before_repeated_caller_cancellation(
    project_tmp: Path,
    monkeypatch,
) -> None:
    runtime = composed_runtime(project_tmp)
    close_started = asyncio.Event()
    release_close = asyncio.Event()

    async def slow_close() -> None:
        close_started.set()
        await release_close.wait()

    monkeypatch.setattr(
        type(runtime._requirements),
        "aclose",
        lambda _self: slow_close(),
    )
    task = asyncio.create_task(runtime.close())
    await close_started.wait()
    task.cancel()
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.sleep(0.02)
    assert not task.done()

    release_close.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert runtime._closed is True
    await runtime.close()


def test_schema_06_binding_is_destination_specific_and_policy_is_not_defaulted() -> None:
    frozen = _bundle()
    schema_06 = CorrectionRequestV06.model_validate(
        reference_request(schema="0.6", bundle=frozen, allow_cloud=True)
    )
    local = DurableCorrectionRuntime.bind_references(
        schema_06,
        frozen,
        cloud_editor=False,
        evaluated_at=NOW,
    )
    cloud = DurableCorrectionRuntime.bind_references(
        schema_06,
        frozen,
        cloud_editor=True,
        evaluated_at=NOW,
    )
    assert len(local.editor_references) == 1
    assert cloud.editor_references == ()

    schema_05 = CorrectionRequest.model_validate(reference_request(schema="0.5"))
    with pytest.raises(CorrectionRuntimeError, match="cannot receive"):
        DurableCorrectionRuntime.bind_references(
            schema_05,
            frozen,
            cloud_editor=False,
            evaluated_at=NOW,
        )


def test_request_asset_reload_tolerates_repeated_candidate_evidence(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    correction_request = request(source)
    runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="runtime-reload",
        evaluated_at=datetime.now(UTC),
    )
    for payload in (b'{"attempt":1}', b'{"attempt":2}'):
        runtime.store.add_artifact(
            correction_request.request_id,
            CorrectionArtifactKind.FINAL_REPORT,
            "application/json",
            payload,
        )

    assets = runtime.load_request_assets(
        correction_request.request_id,
        cloud_editor=False,
        evaluated_at=datetime.now(UTC),
    )

    assert assets.request == correction_request
    assert assets.source_bytes == source


@pytest.fixture
def configured_run_dir(project_tmp: Path) -> Iterator[str]:
    """Store paths must sit under the configured ``runs`` root; remove them afterwards."""

    relative = f"runs/test-config-{project_tmp.name}"
    yield relative
    shutil.rmtree(Path(__file__).resolve().parents[2] / relative, ignore_errors=True)


def test_configuration_factories_consume_non_default_operational_values(
    configured_run_dir: str,
) -> None:
    root = Path(__file__).resolve().parents[2]
    payload = load_runtime_settings("configs/dev.yaml", root).settings.model_dump(mode="python")
    relative = configured_run_dir
    payload["correction"]["store"]["database_path"] = f"./{relative}/configured.sqlite3"
    payload["correction"]["store"]["artifact_root"] = f"./{relative}/configured-artifacts"
    payload["correction"]["store"]["busy_timeout_ms"] = 777
    payload["correction"]["service"]["max_queue_jobs"] = 3
    payload["correction"]["service"]["support_timeout_seconds"] = 320.0
    # The candidate stage must still cover support + the slowest editor route + cleanup.
    payload["correction"]["service"]["candidate_timeout_seconds"] = 1120.0
    # ...and the job must cover planning plus one candidate stage per ordered route.
    payload["correction"]["service"]["job_timeout_seconds"] = 2600.0
    payload["correction"]["service"]["request_timeout_seconds"] = 111.0
    payload["correction"]["service"]["reference_timeout_seconds"] = 77.0
    payload["correction"]["technical_verification"]["sdxl"]["pixel_change_threshold"] = 7
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(payload), root)

    job_store = correction_store_from_runtime(resolved)
    runtime = correction_settings_from_runtime(resolved)
    candidate = candidate_settings_from_runtime(resolved)
    profiles = technical_profiles_from_runtime(resolved)
    api = correction_api_limits_from_runtime(resolved)

    def unused(_context: object) -> CorrectionPipelineResult:
        raise AssertionError("configuration mapping must not execute a candidate")

    callbacks = {
        service_id: CandidateRouteCallbacks(
            capability_id=f"{service_id}-capability",
            supports=lambda _job_id: True,
            execute=unused,  # type: ignore[arg-type]
            cancel_and_cleanup=lambda _job_id: None,
        )
        for service_id in resolved.settings.correction.candidate_policy.ordered_service_ids
    }
    routes = candidate_routes_from_runtime(resolved, callbacks)

    assert job_store.database_path.name == "configured.sqlite3"
    assert runtime.max_queue_jobs == 3
    assert candidate.max_queue_jobs == 3
    assert candidate.support_timeout_seconds == 320.0
    assert api.request_timeout_seconds == 111.0
    assert runtime.reference_timeout_seconds == 77.0
    assert candidate.max_edit_rounds == resolved.settings.execution.max_edit_rounds
    assert candidate.gpu_ids == resolved.settings.execution.gpu_ids
    assert profiles["sdxl"].pixel_change_threshold == 7
    assert [route.service_id for route in routes] == ["flux2-klein", "sdxl"]
    assert routes[1].resource_domain == resolved.settings.editor.services["sdxl"].resource_domain


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"max_concurrent_jobs": 1}, "independent overlap"),
        ({"max_queue_jobs": -1}, "queue capacity"),
        ({"job_timeout_seconds": float("inf")}, "finite and positive"),
        ({"planning_timeout_seconds": 0}, "finite and positive"),
        ({"reference_timeout_seconds": -1}, "finite and positive"),
        ({"shutdown_timeout_seconds": 5.0}, "fit planning timeout"),
        ({"planning_timeout_seconds": 10.0}, "fit job timeout"),
        ({"reference_timeout_seconds": 10.0}, "fit job timeout"),
        ({"max_request_bytes": 0}, "request byte bound"),
        ({"max_source_image_pixels": 0}, "source-image pixel bound"),
        ({"max_planner_logical_calls": 2}, "one fallback planner"),
        ({"max_edit_rounds": 0}, "edit-round limit"),
        ({"max_extra_vlm_calls": -1}, "extra-VLM-call limit"),
        ({"allow_cloud": 1}, "must be a boolean"),
        ({"save_artifacts": False}, "requires artifact retention"),
        ({"config_sha256": "wrong"}, "config hash"),
    ],
)
def test_runtime_settings_reject_invalid_operational_overrides(
    override: dict[str, object], message: str
) -> None:
    with pytest.raises((TypeError, ValueError), match=message):
        replace(runtime_settings(), **override)


@pytest.mark.parametrize(
    ("policy_override", "message"),
    [
        ({"max_edit_rounds": 2}, "edit rounds"),
        ({"max_extra_vlm_calls": 2}, "VLM calls"),
        ({"allow_cloud": True}, "cloud permission"),
        ({"allow_pose_change": True}, "pose permission"),
        ({"allow_layout_change": True}, "layout permission"),
        ({"allow_global_edit": True}, "global edit permission"),
        ({"placement_approval": "approved_scope"}, "placement scope"),
        ({"require_same_size": False}, "canvas invariant"),
    ],
)
def test_submit_rejects_policy_beyond_configured_deployment(
    project_tmp: Path, policy_override: dict[str, object], message: str
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    baseline = request(source)
    expanded = baseline.model_copy(
        update={"policy": baseline.policy.model_copy(update=policy_override)}
    )
    with pytest.raises(CorrectionRuntimeError, match=message):
        runtime.submit(
            expanded,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="policy-rejected",
            evaluated_at=datetime.now(UTC),
        )
    assert runtime.store.get_job(expanded.request_id) is None


def test_queued_submission_recovery_rebinds_exact_persisted_source(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    submitted = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="recover-source",
        evaluated_at=datetime.now(UTC),
    )
    recovered = runtime.recover_submission(submitted.job.job_id, evaluated_at=datetime.now(UTC))
    assert recovered.created is False
    assert recovered.job == submitted.job
    assert recovered.planning_request == submitted.planning_request
    runtime.store.transition(
        submitted.job.job_id,
        CorrectionJobState.PLANNING,
        expected_etag=submitted.job.etag,
    )
    with pytest.raises(CorrectionRuntimeError, match="only a queued"):
        runtime.recover_submission(submitted.job.job_id, evaluated_at=datetime.now(UTC))


def test_asset_recovery_rejects_ambiguous_request_evidence(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    submitted = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="duplicate-request-artifact",
        evaluated_at=datetime.now(UTC),
    )
    runtime.store.add_artifact(
        submitted.job.job_id,
        CorrectionArtifactKind.REQUEST,
        "application/json",
        submitted.planning_request.model_dump_json().encode() + b"\n",
    )
    with pytest.raises(CorrectionRuntimeError, match="ambiguous"):
        runtime.load_request_assets(
            submitted.job.job_id,
            cloud_editor=False,
            evaluated_at=datetime.now(UTC),
        )


def test_submit_rejects_configured_total_byte_bound_before_job_creation(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    runtime._settings = replace(runtime_settings(), max_request_bytes=100)
    source = png_bytes()
    with pytest.raises(ValueError, match="configured byte bound"):
        runtime.submit(
            request(source),
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="oversized-request",
            evaluated_at=datetime.now(UTC),
        )
    assert runtime.store.get_job("runtime-job") is None


@pytest.mark.parametrize(
    ("initial_state", "expected_state", "expected_reason"),
    [
        (CorrectionJobState.QUEUED, CorrectionJobState.FAILED, "background_task_failed"),
        (
            CorrectionJobState.PLANNING,
            CorrectionJobState.NEEDS_REVIEW,
            "background_outcome_ambiguous",
        ),
    ],
)
def test_background_failure_persists_state_appropriate_outcome(
    project_tmp: Path,
    initial_state: CorrectionJobState,
    expected_state: CorrectionJobState,
    expected_reason: str,
) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    submitted = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="background-failure",
        evaluated_at=datetime.now(UTC),
    )
    if initial_state is CorrectionJobState.PLANNING:
        runtime.store.transition(
            submitted.job.job_id,
            initial_state,
            expected_etag=submitted.job.etag,
        )
    failed = runtime.record_background_failure(submitted.job.job_id)
    assert failed is not None and failed.state is expected_state
    assert failed.reason_code == expected_reason
    assert runtime.record_background_failure(submitted.job.job_id) == failed
    assert runtime.record_background_failure("unknown-job") is None


def test_interrupt_failure_requires_recoverable_active_job(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    submitted = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="interrupt-failure",
        evaluated_at=datetime.now(UTC),
    )
    runtime.store.transition(
        submitted.job.job_id,
        CorrectionJobState.PLANNING,
        expected_etag=submitted.job.etag,
    )
    failed = runtime.record_interrupt_failure(submitted.job.job_id)
    assert failed is not None and failed.state is CorrectionJobState.NEEDS_REVIEW
    assert failed.reason_code == "cancellation_cleanup_failed"
    assert runtime.record_interrupt_failure(submitted.job.job_id) == failed
    assert runtime.record_interrupt_failure("unknown-job") is None


def candidate_queued_runtime(
    project_tmp: Path,
) -> tuple[DurableCorrectionRuntime, DurableCorrectionJob]:
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    submitted = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="candidate-failure",
        evaluated_at=datetime.now(UTC),
    )
    job = submitted.job
    for state in (
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.CANDIDATE_QUEUED,
    ):
        job = runtime.store.transition(job.job_id, state, expected_etag=job.etag)
    return runtime, job


@pytest.mark.parametrize(
    ("running", "cancel_requested", "expected_state", "expected_reason"),
    [
        (False, False, CorrectionJobState.FAILED, "candidate_coordination_failed"),
        (True, False, CorrectionJobState.NEEDS_REVIEW, "candidate_outcome_ambiguous"),
        (True, True, CorrectionJobState.CANCELLED, "cancellation_acknowledged"),
    ],
)
@pytest.mark.asyncio
async def test_candidate_coordinator_exception_has_state_appropriate_durable_result(
    project_tmp: Path,
    running: bool,
    cancel_requested: bool,
    expected_state: CorrectionJobState,
    expected_reason: str,
) -> None:
    runtime, job = candidate_queued_runtime(project_tmp)
    if running:
        job = runtime.store.transition(
            job.job_id, CorrectionJobState.CANDIDATE_RUNNING, expected_etag=job.etag
        )
    if cancel_requested:
        job = runtime.store.request_cancel(job.job_id, expected_etag=job.etag)

    async def failed_route(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("test-only candidate failure")

    runtime._candidates.run_until_pause = failed_route  # type: ignore[method-assign]
    result = await runtime.run_candidates(job.job_id, expected_etag=job.etag)
    assert result.state is expected_state
    assert result.reason_code == expected_reason
    assert runtime.store.get_job(job.job_id) == result
    await runtime.close()


@pytest.mark.asyncio
async def test_cancelled_candidate_task_preserves_ambiguous_running_outcome(
    project_tmp: Path,
) -> None:
    runtime, job = candidate_queued_runtime(project_tmp)
    job = runtime.store.transition(
        job.job_id, CorrectionJobState.CANDIDATE_RUNNING, expected_etag=job.etag
    )

    async def cancelled_route(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise asyncio.CancelledError

    runtime._candidates.run_until_pause = cancelled_route  # type: ignore[method-assign]
    with pytest.raises(asyncio.CancelledError):
        await runtime.run_candidates(job.job_id, expected_etag=job.etag)
    persisted = runtime.store.get_job(job.job_id)
    assert persisted is not None
    assert persisted.state is CorrectionJobState.NEEDS_REVIEW
    assert persisted.reason_code == "candidate_outcome_ambiguous"
    await runtime.close()
