"""Durable composition tests without provider, model, GPU, or network work."""

from __future__ import annotations

import asyncio
import hashlib
import io
import shutil
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
from PIL import Image
from test_correction_gate import ScriptedAuditor, UnusedQwenProvider
from test_reference_pipeline import NOW, _bundle
from test_reference_pipeline import _request as reference_request

from image_correction.audit_service import UNGATED_CHANGE_KINDS, AuditInvocation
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
from image_correction.change_kinds import ChangeKind, ChangeKindGrant, ChangeScope
from image_correction.config import (
    ExecutionSettings,
    RuntimeSettings,
    _standalone_execution_placeholder,
    load_runtime_settings,
    resolve_runtime_settings,
)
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
    planning_request,
)
from image_correction.deterministic_composite import PreservationStrategyName
from image_correction.gemini_call_ledger import GeminiCallLedger
from image_correction.prompts import PromptFormat, PromptRole, build_prompt_envelope
from image_correction.qwen_client import LocalImageAttachment
from image_correction.requirement_planner import (
    PlannerImage,
    RequirementPlanningInvocation,
)
from image_correction.requirement_runtime import RequirementAuditRuntime
from image_correction.vlm_prompts import ImageManifestEntry
from tests.config_factories import make_requirement_planner_service
from tests.sqlite_support import TEST_SQLITE_POLICY
from tests.support.store_transfer import fixture_store_policy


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


def test_deep_stored_request_refuses_with_store_integrity_error(project_tmp: Path) -> None:
    from test_correction_jobs import create_job

    from image_correction.correction_jobs import CorrectionJobStoreError

    runtime = composed_runtime(project_tmp)
    job = create_job(runtime.store)
    deep = b"[" * 65 + b"0" + b"]" * 65
    runtime.store.add_artifact(job.job_id, CorrectionArtifactKind.REQUEST, "application/json", deep)
    runtime.store.add_artifact(
        job.job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", png_bytes()
    )
    before = runtime.store._max_seen_generation
    with pytest.raises(CorrectionJobStoreError, match="nesting is invalid"):
        runtime.load_request_assets(job.job_id, cloud_editor=False, evaluated_at=datetime.now(UTC))
    assert runtime.store._max_seen_generation == before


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
        edit_instruction=False,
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
        audit=AuditInvocation(
            request=correction_request,
            source_image=attachment,
            change_kind_ceiling=UNGATED_CHANGE_KINDS,
        ),
    )


def durable_store(project_tmp: Path) -> CorrectionJobStore:
    return CorrectionJobStore(
        Path(__file__).resolve().parents[2],
        project_tmp / "runtime.sqlite3",
        project_tmp / "runtime-artifacts",
        CorrectionStoreLimits(
            busy_timeout_ms=500,
            handoff_max_attempts=3,
            handoff_retry_backoff_seconds=0.05,
            max_transaction_records=3,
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
        gpu_ids=(0,),
        max_gpu_workers=1,
        placement_fallback="primary_only",
        relative_count_method="unverified",
        count_route="none",
        editor_placed_count="qualified_route",
    )


def runtime_settings() -> CorrectionRuntimeSettings:
    return CorrectionRuntimeSettings(
        max_concurrent_jobs=2,
        max_queue_jobs=2,
        job_timeout_seconds=10.0,
        planning_timeout_seconds=5.0,
        reference_timeout_seconds=4.0,
        # An upper bound, not an expectation: closing the fake runtime takes about 15 ms, but a
        # starved Windows CI runner stalled this stop past 0.5 s (R3-CI-FIX9). It must stay
        # below planning_timeout_seconds.
        shutdown_timeout_seconds=4.0,
        max_request_bytes=1_000_000,
        max_metadata_bytes=500_000,
        max_prompt_characters=65_536,
        max_source_image_pixels=1_000,
        max_planner_logical_calls=1,
        max_edit_rounds=1,
        max_extra_vlm_calls=1,
        allow_cloud=False,
        allow_pose_change=False,
        allow_layout_change=False,
        allow_global_edit=False,
        allow_partial_result=False,
        preservation_mode="semantic",
        allow_approved_placement=False,
        require_same_size=True,
        change_kind_ceiling=(),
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
    allow_partial_result: bool = False,
    max_extra_vlm_calls: int | None = 1,
    change_kind_ceiling: tuple[ChangeKindGrant, ...] = (),
    transfer_reader_policy: Any = None,
) -> DurableCorrectionRuntime:
    """``transfer_reader_policy`` is the runtime's expected store reader (``None``: every reader
    ``off``, as in the committed profiles); a harness passes its profile's resolved policy."""
    store = durable_store(project_tmp)
    planner = make_requirement_planner_service(
        include_source_image=False,
        qwen=UnusedQwenProvider(),
        primary_repair_attempts=0,
        max_attempts=4,
    )
    active_auditor = auditor or ScriptedAuditor(mode="edit")
    requirement_runtime = RequirementAuditRuntime(
        coordinator=RequirementAuditCoordinator(planner=planner, auditor=active_auditor),
        planner=planner,
        auditor=active_auditor,  # type: ignore[arg-type]
        gemini_call_ledger=GeminiCallLedger(
            Path(__file__).resolve().parents[2],
            project_tmp / "gemini.sqlite3",
            sqlite_policy=TEST_SQLITE_POLICY,
            image_edit_limit=5,
            planner_limit=6,
            busy_timeout_ms=5_000,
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
                preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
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
        settings=replace(
            runtime_settings(),
            allow_cloud=allow_cloud,
            allow_partial_result=allow_partial_result,
            max_extra_vlm_calls=max_extra_vlm_calls,
            change_kind_ceiling=change_kind_ceiling,
        ),
        transfer_reader_policy=transfer_reader_policy,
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


def _submit_with_kinds(runtime: DurableCorrectionRuntime, grants: tuple[ChangeKindGrant, ...]):
    source = png_bytes()
    policy = CorrectionPolicy(
        allow_pose_change=any(item.kind is ChangeKind.POSE for item in grants),
        max_extra_vlm_calls=0,
        change_kinds=grants,
    )
    return runtime.submit(
        request(source).model_copy(update={"policy": policy}),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="change-kind-admission",
        evaluated_at=datetime.now(UTC),
    )


@pytest.mark.asyncio
async def test_request_change_kind_above_the_deployment_ceiling_is_rejected(
    project_tmp: Path,
) -> None:
    # object_add has no legacy flag, so only the ceiling can refuse it.
    ceiling = (ChangeKindGrant(kind=ChangeKind.ATTRIBUTE, scope=ChangeScope.TARGET),)
    runtime = composed_runtime(project_tmp, change_kind_ceiling=ceiling)
    added = (ChangeKindGrant(kind=ChangeKind.OBJECT_ADD, scope=ChangeScope.TARGET),)

    with pytest.raises(
        CorrectionRuntimeError, match="change_kind_above_ceiling: object_add at target"
    ):
        _submit_with_kinds(runtime, added)
    await runtime.close()


@pytest.mark.asyncio
async def test_request_change_kind_within_the_deployment_ceiling_is_admitted(
    project_tmp: Path,
) -> None:
    added = (ChangeKindGrant(kind=ChangeKind.OBJECT_ADD, scope=ChangeScope.TARGET),)
    runtime = composed_runtime(project_tmp, change_kind_ceiling=added)

    submission = _submit_with_kinds(runtime, added)

    assert submission.created and submission.job.state is CorrectionJobState.QUEUED
    await runtime.close()


@pytest.mark.asyncio
async def test_a_flag_kind_is_still_refused_by_the_existing_flag_check_first(
    project_tmp: Path,
) -> None:
    # The deployment flag stays authoritative: a pose request is refused by name even when the
    # ceiling lists pose, because the runtime's own allow_pose_change is false.
    pose = (ChangeKindGrant(kind=ChangeKind.POSE, scope=ChangeScope.TARGET),)
    runtime = composed_runtime(project_tmp, change_kind_ceiling=pose)

    with pytest.raises(CorrectionRuntimeError, match="pose permission exceeds deployment policy"):
        _submit_with_kinds(runtime, pose)
    await runtime.close()


@pytest.mark.asyncio
async def test_an_empty_ceiling_rejects_every_explicit_request_kind(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    attribute = (ChangeKindGrant(kind=ChangeKind.ATTRIBUTE, scope=ChangeScope.TARGET),)

    with pytest.raises(CorrectionRuntimeError, match="change_kind_above_ceiling"):
        _submit_with_kinds(runtime, attribute)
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


def _record_store_threads(
    runtime: DurableCorrectionRuntime,
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[str, int]]:
    """Test-only: record which thread runs each durable store call."""

    calls: list[tuple[str, int]] = []

    def recorder(name: str) -> Callable[..., object]:
        original = getattr(runtime.store, name)

        def recording(*args: object, **kwargs: object) -> object:
            calls.append((name, threading.get_ident()))
            return original(*args, **kwargs)

        return recording

    for name in ("get_job", "transition", "add_artifact"):
        monkeypatch.setattr(runtime.store, name, recorder(name))
    return calls


@pytest.mark.asyncio
@pytest.mark.parametrize("gate", ["review", "no_op", "failure", "cancelled"])
async def test_planning_store_io_never_runs_on_the_event_loop_thread(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    gate: str,
) -> None:
    # Regression for R2 WP12-A0 P3-C. Synchronous SQLite writes inside
    # ``execute_planning`` ran on the event loop and delayed unrelated coroutines,
    # including an API request deadline, by up to 0.3 s under CPU load.
    runtime = composed_runtime(
        project_tmp,
        auditor=ScriptedAuditor(mode="no_op" if gate == "no_op" else "edit"),
    )
    source = png_bytes()
    correction_request = request(source)
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=f"loop-thread-{gate}",
        evaluated_at=datetime.now(UTC),
    )
    gate_started = asyncio.Event()
    if gate == "failure":

        async def fail(_invocation: object) -> object:
            raise RuntimeError("test-only coordinator failure")

        runtime._requirements.coordinator.run = fail  # type: ignore[method-assign]
    elif gate == "cancelled":

        async def wait_forever(_invocation: object) -> object:
            gate_started.set()
            await asyncio.Future()
            raise AssertionError("unreachable")

        runtime._requirements.coordinator.run = wait_forever  # type: ignore[method-assign]
    calls = _record_store_threads(runtime, monkeypatch)
    loop_thread = threading.get_ident()

    task = asyncio.create_task(
        runtime.execute_planning(
            submission,
            gate_invocation(project_tmp, correction_request, source),
        )
    )
    if gate == "cancelled":
        await gate_started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        await task
    planning_calls = list(calls)
    final = runtime.store.get_job(submission.job.job_id)
    assert final is not None
    expected = {
        "review": (CorrectionJobState.AWAITING_PLAN_REVIEW, "reviewed_replay_required"),
        "no_op": (CorrectionJobState.COMPLETED, "planning_no_op"),
        "failure": (CorrectionJobState.NEEDS_REVIEW, "planning_outcome_ambiguous"),
        "cancelled": (CorrectionJobState.NEEDS_REVIEW, "planning_outcome_ambiguous"),
    }
    assert (final.state, final.reason_code) == expected[gate]
    assert {"get_job", "transition"} <= {name for name, _thread in planning_calls}
    assert [name for name, thread in planning_calls if thread == loop_thread] == []
    await runtime.close()


@pytest.mark.asyncio
async def test_cancellation_while_planning_begins_settles_the_started_job(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The PLANNING transition now runs in a worker thread. A cancellation that
    # arrives meanwhile is delayed until the thread finishes; the job it moved to
    # PLANNING is then settled like a cancelled gate instead of being left running.
    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    correction_request = request(source)
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="cancel-while-beginning",
        evaluated_at=datetime.now(UTC),
    )
    entered = threading.Event()
    release = threading.Event()
    original_transition = runtime.store.transition

    def blocking_transition(*args: Any, **kwargs: Any) -> DurableCorrectionJob:
        if args[1] is CorrectionJobState.PLANNING:
            entered.set()
            assert release.wait(timeout=5)
        return original_transition(*args, **kwargs)

    monkeypatch.setattr(runtime.store, "transition", blocking_transition)

    async def unreachable_gate(_invocation: object) -> object:
        raise AssertionError("a cancelled planning run must not start its gate")

    runtime._requirements.coordinator.run = unreachable_gate  # type: ignore[method-assign]
    task = asyncio.create_task(
        runtime.execute_planning(
            submission,
            gate_invocation(project_tmp, correction_request, source),
        )
    )
    assert await asyncio.to_thread(entered.wait, 5)
    task.cancel()
    await asyncio.sleep(0.01)
    assert not task.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task

    final = runtime.store.get_job(submission.job.job_id)
    assert final is not None
    assert final.state is CorrectionJobState.NEEDS_REVIEW
    assert final.reason_code == "planning_outcome_ambiguous"
    await runtime.close()


def _submit_planning(
    runtime: DurableCorrectionRuntime,
    project_tmp: Path,
    idempotency_key: str,
) -> tuple[Any, CorrectionGateInvocation]:
    source = png_bytes()
    correction_request = request(source)
    submission = runtime.submit(
        correction_request,
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=idempotency_key,
        evaluated_at=datetime.now(UTC),
    )
    return submission, gate_invocation(project_tmp, correction_request, source)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("gate", "settle_state"),
    [
        ("failure", CorrectionJobState.NEEDS_REVIEW),
        ("no_op", CorrectionJobState.COMPLETED),
    ],
)
async def test_cancel_request_racing_the_planning_settle_ends_cancelled_exactly_once(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    gate: str,
    settle_state: CorrectionJobState,
) -> None:
    """QA P2-3: a cancel committed between the settle's read and write is absorbed.

    The request runs in the settle's worker thread, exactly between its read and its
    transition, so the transition carries a stale ETag every time.
    """

    runtime = composed_runtime(
        project_tmp,
        auditor=ScriptedAuditor(mode="no_op" if gate == "no_op" else "edit"),
    )
    submission, invocation = _submit_planning(runtime, project_tmp, f"settle-race-{gate}")
    if gate == "failure":

        async def fail(_invocation: object) -> object:
            raise RuntimeError("test-only coordinator failure")

        runtime._requirements.coordinator.run = fail  # type: ignore[method-assign]
    original_transition = runtime.store.transition
    injected: list[int] = []

    def racing_transition(*args: Any, **kwargs: Any) -> DurableCorrectionJob:
        if args[1] is settle_state and not injected:
            injected.append(threading.get_ident())
            current = runtime.store.get_job(args[0])
            assert current is not None
            runtime.request_cancel(current.job_id, expected_etag=current.etag)
        return original_transition(*args, **kwargs)

    monkeypatch.setattr(runtime.store, "transition", racing_transition)
    settled, outcome = await asyncio.wait_for(
        runtime.execute_planning(submission, invocation),
        timeout=10,
    )

    assert injected and injected[0] != threading.get_ident()
    assert settled.state is CorrectionJobState.CANCELLED
    assert settled.reason_code == "cancellation_acknowledged"
    assert (outcome is None) is (gate == "failure")
    final = runtime.store.get_job(submission.job.job_id)
    assert final is not None and final.state is CorrectionJobState.CANCELLED
    assert final.cancel_requested is True
    assert runtime._planning_tasks == {} and runtime._planning_owners == {}
    await runtime.close()


def test_thread_cancel_request_during_the_gate_is_thread_safe_on_a_debug_loop(
    project_tmp: Path,
) -> None:
    """QA P2-4: the API runs ``request_cancel`` in a worker thread.

    A dedicated debug loop reports any off-thread loop call as ``RuntimeError``. It is
    owned by the test, so a regression that strands the planning task fails here
    instead of hanging the shared loop's teardown.
    """

    runtime = composed_runtime(project_tmp)
    submission, invocation = _submit_planning(runtime, project_tmp, "thread-cancel")

    async def scenario() -> tuple[DurableCorrectionJob, object]:
        entered = asyncio.Event()

        async def wait_forever(_invocation: object) -> object:
            entered.set()
            await asyncio.Future()
            raise AssertionError("unreachable")

        runtime._requirements.coordinator.run = wait_forever  # type: ignore[method-assign]
        task = asyncio.create_task(runtime.execute_planning(submission, invocation))
        try:
            await asyncio.wait_for(entered.wait(), timeout=10)
            running = runtime.store.get_job(submission.job.job_id)
            assert running is not None and running.state is CorrectionJobState.PLANNING
            requested = await asyncio.to_thread(
                runtime.request_cancel,
                running.job_id,
                expected_etag=running.etag,
            )
            assert requested.cancel_requested is True
            return await asyncio.wait_for(asyncio.shield(task), timeout=10)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.wait({task}, timeout=5)
            await asyncio.wait_for(runtime.close(), timeout=5)

    loop = asyncio.new_event_loop()
    loop.set_debug(True)
    try:
        cancelled, outcome = loop.run_until_complete(scenario())
        loop.run_until_complete(loop.shutdown_default_executor())
    finally:
        loop.close()

    assert outcome is None
    assert cancelled.state is CorrectionJobState.CANCELLED
    assert cancelled.reason_code == "cancellation_acknowledged"


@pytest.mark.asyncio
async def test_cancel_request_as_planning_begins_is_delivered_before_the_gate(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """QA P3-5: the task is registered before the begin thread starts.

    The request commits in the begin thread right after the PLANNING transition, before
    the planning coroutine resumes; it must still interrupt planning before the gate.
    """

    runtime = composed_runtime(project_tmp)
    submission, invocation = _submit_planning(runtime, project_tmp, "cancel-at-begin")
    original_transition = runtime.store.transition

    def transition_then_cancel(*args: Any, **kwargs: Any) -> DurableCorrectionJob:
        job = original_transition(*args, **kwargs)
        if args[1] is CorrectionJobState.PLANNING:
            return runtime.request_cancel(job.job_id, expected_etag=job.etag)
        return job

    monkeypatch.setattr(runtime.store, "transition", transition_then_cancel)
    gate_calls: list[object] = []

    async def recording_gate(invocation_: object) -> object:
        gate_calls.append(invocation_)
        raise RuntimeError("test-only gate reached after cancellation")

    runtime._requirements.coordinator.run = recording_gate  # type: ignore[method-assign]
    settled, outcome = await asyncio.wait_for(
        runtime.execute_planning(submission, invocation),
        timeout=10,
    )

    assert gate_calls == []
    assert outcome is None
    assert settled.state is CorrectionJobState.CANCELLED
    assert settled.reason_code == "cancellation_acknowledged"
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
        transfer_reader_policy=fixture_store_policy(),
    )
    cloud = DurableCorrectionRuntime.bind_references(
        schema_06,
        frozen,
        cloud_editor=True,
        evaluated_at=NOW,
        transfer_reader_policy=fixture_store_policy(),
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


def test_public_seams_expose_the_planning_request_and_managed_pool(project_tmp: Path) -> None:
    # WP10 QA P3-4: evidence drivers use these instead of private names.
    schema_06 = CorrectionRequestV06.model_validate(
        reference_request(schema="0.6", bundle=_bundle(), allow_cloud=True)
    )
    planned = planning_request(schema_06)
    assert planned.schema_version == "0.5"
    assert planned.request_id == schema_06.request_id
    schema_05 = CorrectionRequest.model_validate(reference_request(schema="0.5"))
    assert planning_request(schema_05) is schema_05
    runtime = composed_runtime(project_tmp)
    # The test runtime owns no managed pool; the property reports that truthfully.
    assert runtime._requirements.managed_clients is None
    asyncio.run(runtime.close())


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
    payload["correction"]["service"]["candidate_timeout_seconds"] = 1440.0
    # ...and the drain must cover the longer stage (S2).
    payload["scaling"]["drain_deadline_seconds"] = 1440
    # ...and the job must cover planning plus one candidate stage per ordered route.
    payload["correction"]["service"]["job_timeout_seconds"] = 4600.0
    payload["correction"]["service"]["request_timeout_seconds"] = 111.0
    payload["correction"]["service"]["reference_timeout_seconds"] = 77.0
    payload["correction"]["technical_verification"]["sdxl-images-edit"][
        "pixel_change_threshold"
    ] = 7
    # Decision 282c: a non-default fallback list extends the bound route chain.
    payload["correction"]["candidate_policy"]["fallback_service_ids"] = ("sdxl-images-edit",)
    payload["execution"]["max_edit_rounds"] = 1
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
        for service_id in resolved.settings.correction.candidate_policy.route_chain
    }
    routes = candidate_routes_from_runtime(resolved, callbacks)

    assert job_store.database_path.name == "configured.sqlite3"
    assert runtime.max_queue_jobs == 3
    assert candidate.max_queue_jobs == 3
    assert candidate.support_timeout_seconds == 320.0
    assert candidate.candidate_timeout_seconds == 1440.0
    assert runtime.job_timeout_seconds == 4600.0
    assert api.request_timeout_seconds == 111.0
    assert runtime.reference_timeout_seconds == 77.0
    assert runtime.max_edit_rounds == 1
    assert candidate.gpu_ids == resolved.settings.execution.gpu_ids
    assert profiles["sdxl-images-edit"].pixel_change_threshold == 7
    assert [route.service_id for route in routes] == [
        "flux2-klein-images-edit",
        "sdxl-images-edit",
    ]
    assert (
        routes[-1].resource_domain
        == resolved.settings.editor.services["sdxl-images-edit"].resource_domain
    )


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
        (
            {"max_planner_logical_calls": 2},
            "fallback planner logical-call count 2 is not supported",
        ),
        ({"max_planner_logical_calls": 0}, "positive integer"),
        ({"max_edit_rounds": 0}, "edit-round limit"),
        ({"max_extra_vlm_calls": -1}, "extra-VLM-call limit"),
        ({"max_extra_vlm_calls": True}, "extra-VLM-call limit"),
        ({"allow_cloud": 1}, "must be a boolean"),
        ({"config_sha256": "wrong"}, "config hash"),
    ],
)
def test_runtime_settings_reject_invalid_operational_overrides(
    override: dict[str, object], message: str
) -> None:
    with pytest.raises((TypeError, ValueError), match=message):
        # Negative fixtures intentionally pass values outside the annotated types.
        replace(runtime_settings(), **cast(Any, override))


@pytest.mark.parametrize(
    ("policy_override", "message"),
    [
        ({"max_edit_rounds": 2}, r"edit rounds .*: 2 requested, deployment allows [0-9]+"),
        ({"max_extra_vlm_calls": 2}, r"VLM calls .*: 2 requested, deployment allows [0-9]+"),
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


def _submit_with_extra_calls(
    runtime: DurableCorrectionRuntime, source: bytes, requested: int | None, key: str
) -> CorrectionRequest:
    baseline = request(source)
    policy = baseline.policy.model_copy(update={"max_extra_vlm_calls": requested})
    submission = runtime.submit(
        baseline.model_copy(update={"policy": policy}),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=key,
        evaluated_at=datetime.now(UTC),
    )
    return submission.planning_request


def test_request_extra_vlm_calls_default_is_unset_and_not_a_source_number() -> None:
    assert CorrectionPolicy().max_extra_vlm_calls is None
    assert "max_extra_vlm_calls" not in CorrectionPolicy().model_fields_set


@pytest.mark.parametrize(
    ("deployment", "requested", "expected"),
    [
        (1, None, 1),
        (3, None, 3),
        (0, None, 0),
        (3, 2, 2),
        (3, 3, 3),
        (3, 0, 0),
        (None, None, None),
        (None, 7, 7),
        (None, 0, 0),
    ],
)
def test_unset_request_vlm_calls_follow_the_deployment_cap(
    project_tmp: Path, deployment: int | None, requested: int | None, expected: int | None
) -> None:
    runtime = composed_runtime(project_tmp, max_extra_vlm_calls=deployment)
    planning = _submit_with_extra_calls(runtime, png_bytes(), requested, "extra-calls")
    assert planning.policy.max_extra_vlm_calls == expected
    assert planning.policy.extra_vlm_calls_left() == expected
    # The explicit unlimited flag is set only by an explicit None cap and an unset request.
    assert planning.policy.extra_vlm_calls_unlimited is (deployment is None and requested is None)
    stored = runtime.store.get_job(planning.request_id)
    assert stored is not None


def test_request_vlm_calls_above_the_deployment_cap_are_still_refused(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp, max_extra_vlm_calls=3)
    with pytest.raises(CorrectionRuntimeError, match="4 requested, deployment allows 3"):
        _submit_with_extra_calls(runtime, png_bytes(), 4, "extra-calls-over")


@pytest.mark.parametrize("invalid", [-1, True, 1.5, "1"])
def test_request_vlm_calls_refuse_invalid_values(invalid: object) -> None:
    with pytest.raises(ValueError, match="max_extra_vlm_calls"):
        CorrectionPolicy.model_validate({"max_extra_vlm_calls": invalid})


def test_an_unlimited_deployment_cap_admits_and_still_counts(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp, max_extra_vlm_calls=None)
    planning = _submit_with_extra_calls(runtime, png_bytes(), None, "extra-calls-unlimited")
    policy = planning.policy

    # No limit is stored and none is substituted: the remainder is None however much was spent.
    assert policy.max_extra_vlm_calls is None
    assert policy.extra_vlm_calls_unlimited is True
    assert policy.extra_vlm_calls_limit() is None
    assert [policy.extra_vlm_calls_left(spent) for spent in (0, 1, 10**9)] == [None] * 3
    # A configured per-stage count is neither narrowed nor raised, and the spend is still passed.
    assert policy.cap_extra_vlm_calls(2, spent=50) == 2


def test_a_finite_request_cap_counts_down_and_narrows() -> None:
    policy = CorrectionPolicy(max_extra_vlm_calls=3)

    assert [policy.extra_vlm_calls_left(spent) for spent in (0, 2, 3, 9)] == [3, 1, 0, 0]
    assert [policy.cap_extra_vlm_calls(2, spent) for spent in (0, 2, 3)] == [2, 1, 0]


def test_a_finite_deployment_cap_refuses_a_request_that_asks_for_unlimited(
    project_tmp: Path,
) -> None:
    runtime = composed_runtime(project_tmp, max_extra_vlm_calls=3)
    source = png_bytes()
    baseline = request(source)
    policy = baseline.policy.model_copy(update={"extra_vlm_calls_unlimited": True})
    asking = baseline.model_copy(update={"policy": policy})
    # The flag belongs to admission: a client cannot set it to dodge a finite cap, at the door
    # or when the guard is reached directly.
    with pytest.raises(CorrectionRuntimeError, match="unlimited requested, deployment allows 3"):
        runtime.submit(
            asking,
            actor_id="actor-1",
            source_bytes=source,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="extra-calls-flag",
            evaluated_at=datetime.now(UTC),
        )
    with pytest.raises(CorrectionRuntimeError, match="unlimited requested, deployment allows 3"):
        runtime._validate_request_policy(asking)


@pytest.mark.parametrize("deployment", [3, None])
def test_an_unresolved_policy_is_refused_never_read_as_unlimited(
    project_tmp: Path, deployment: int | None
) -> None:
    from image_correction.contracts import EXTRA_VLM_CALLS_UNRESOLVED, ExtraVlmCallsUnresolvedError

    unresolved = CorrectionPolicy()
    assert unresolved.max_extra_vlm_calls is None and not unresolved.extra_vlm_calls_unlimited
    for call in (
        lambda: unresolved.extra_vlm_calls_limit(),
        lambda: unresolved.extra_vlm_calls_left(),
        lambda: unresolved.extra_vlm_calls_left(5),
        lambda: unresolved.cap_extra_vlm_calls(2),
    ):
        with pytest.raises(ExtraVlmCallsUnresolvedError, match=EXTRA_VLM_CALLS_UNRESOLVED):
            call()
    runtime = composed_runtime(project_tmp, max_extra_vlm_calls=deployment)
    baseline = request(png_bytes())
    with pytest.raises(CorrectionRuntimeError, match=EXTRA_VLM_CALLS_UNRESOLVED):
        runtime._validate_request_policy(baseline.model_copy(update={"policy": unresolved}))


def test_the_unlimited_flag_excludes_a_count_and_is_omitted_when_false() -> None:
    with pytest.raises(ValueError, match="excludes max_extra_vlm_calls"):
        CorrectionPolicy(max_extra_vlm_calls=2, extra_vlm_calls_unlimited=True)
    assert "extra_vlm_calls_unlimited" not in CorrectionPolicy(max_extra_vlm_calls=2).model_dump(
        mode="json"
    )
    flagged = CorrectionPolicy(extra_vlm_calls_unlimited=True)
    assert flagged.model_dump(mode="json")["extra_vlm_calls_unlimited"] is True
    assert flagged.extra_vlm_calls_limit() is None
    with pytest.raises(ValueError, match="extra_vlm_calls_unlimited"):
        CorrectionPolicy.model_validate({"extra_vlm_calls_unlimited": 1})


def test_the_deployment_cap_is_a_required_profile_value() -> None:
    values = _standalone_execution_placeholder().model_dump()
    without = {key: value for key, value in values.items() if key != "max_extra_vlm_calls"}
    with pytest.raises(ValueError, match="max_extra_vlm_calls"):
        ExecutionSettings.model_validate(without)
    for accepted in (0, 5, None):
        built = ExecutionSettings.model_validate({**values, "max_extra_vlm_calls": accepted})
        assert built.max_extra_vlm_calls == accepted
    for refused in (-1, True, 1.5):
        with pytest.raises(ValueError, match="max_extra_vlm_calls"):
            ExecutionSettings.model_validate({**values, "max_extra_vlm_calls": refused})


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
    with pytest.raises(CorrectionRuntimeError, match="ambiguous") as caught:
        runtime.load_request_assets(
            submitted.job.job_id,
            cloud_editor=False,
            evaluated_at=datetime.now(UTC),
        )
    assert caught.value.reason_code.value == "correction_recovery_artifacts_ambiguous"


@pytest.mark.parametrize("code", ["expired", "cloud", "invalid", "deadline"])
def test_recovered_asset_refusal_preserves_its_safe_reason(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    from image_correction.reference_pipeline import InputRefusalCode, ReferencePipelineError

    runtime = composed_runtime(project_tmp)
    source = png_bytes()
    submitted = runtime.submit(
        request(source),
        actor_id="actor-1",
        source_bytes=source,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="input-refusal-code",
        evaluated_at=datetime.now(UTC),
    )
    expected = {
        "expired": InputRefusalCode.BUNDLE_EXPIRED,
        "cloud": InputRefusalCode.CLOUD_DISALLOWED,
        "invalid": InputRefusalCode.RECOVERY_INVALID,
        "deadline": InputRefusalCode.BINDING_DEADLINE,
    }[code]

    def refuse(*_args, **_kwargs):
        if code == "invalid":
            raise ValueError("private invalid input")
        if code == "deadline":
            raise CorrectionRuntimeError("private deadline", reason_code=expected)
        raise ReferencePipelineError("private reference refusal", reason_code=expected)

    monkeypatch.setattr(runtime, "_bind_references_bounded", refuse)
    with pytest.raises(CorrectionRuntimeError) as caught:
        runtime.load_request_assets(
            submitted.job.job_id, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
    assert caught.value.reason_code is expected


@pytest.mark.parametrize("with_bundle", [False, True])
def test_legacy_binding_refusal_has_a_safe_reason(with_bundle: bool) -> None:
    from image_correction.reference_pipeline import InputRefusalCode

    with pytest.raises(CorrectionRuntimeError) as caught:
        DurableCorrectionRuntime.bind_references(
            request(png_bytes()),
            _bundle() if with_bundle else None,
            cloud_editor=True,
            evaluated_at=datetime.now(UTC),
        )
    assert caught.value.reason_code is (
        InputRefusalCode.LEGACY_REFERENCE_BUNDLE
        if with_bundle
        else InputRefusalCode.CLOUD_DISALLOWED
    )


def test_reference_binding_deadline_has_a_safe_reason(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    import image_correction.correction_runtime as module
    from image_correction.reference_pipeline import InputRefusalCode

    runtime = composed_runtime(project_tmp)
    clock = iter((0.0, runtime._settings.reference_timeout_seconds + 1.0))
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    with pytest.raises(CorrectionRuntimeError) as caught:
        runtime._bind_references_bounded(
            request(png_bytes()), None, cloud_editor=False, evaluated_at=datetime.now(UTC)
        )
    assert caught.value.reason_code is InputRefusalCode.BINDING_DEADLINE


def test_submit_rejects_configured_total_byte_bound_before_job_creation(project_tmp: Path) -> None:
    runtime = composed_runtime(project_tmp)
    runtime._settings = replace(runtime_settings(), max_request_bytes=100, max_metadata_bytes=50)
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
async def test_persistence_programming_error_reaches_generic_runtime_recovery(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from test_candidate_coordinator import (
        composite_result,
        composite_route,
        queue_candidate,
        settings,
    )

    runtime = composed_runtime(project_tmp)
    store = runtime.store
    result = composite_result("runtime-programming-regression")
    cleaned: list[str] = []
    selected = replace(
        composite_route(lambda _ctx: result),
        capability_id=result.replay_key.capability_id,
        cancel_and_cleanup=cleaned.append,
    )
    job = queue_candidate(store, result.job_id, capability_id=selected.capability_id)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(selected,),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    runtime._candidates = coordinator
    error = AttributeError("test-owned secret/path must not appear in logs")

    def broken_record(_record):
        raise error

    monkeypatch.setattr(store, "record_candidate", broken_record)
    try:
        with caplog.at_level("ERROR", logger="image_correction.correction_runtime"):
            settled = await runtime.run_candidates(job.job_id, expected_etag=job.etag)
        assert settled.state is CorrectionJobState.NEEDS_REVIEW
        assert settled.reason_code == "candidate_outcome_ambiguous"
        assert store.get_job(job.job_id) == settled
        assert store.candidates_for_job(job.job_id) == ()
        assert cleaned == [job.job_id]
        assert coordinator._admitted == 0
        assert coordinator._active_routes == {}
        assert coordinator._domain_gates[selected.resource_domain]._leases == 0
        records = [
            record
            for record in caplog.records
            if record.name == "image_correction.correction_runtime"
        ]
        assert len(records) == 1
        assert records[0].getMessage() == "candidate_coordination_exception"
        assert records[0].exception_class == "AttributeError"
        assert records[0].args == ()
        assert records[0].exc_info is None and records[0].stack_info is None
        assert str(error) not in caplog.text
        assert job.job_id not in caplog.text
    finally:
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
