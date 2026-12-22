"""Source-only fallback through the coordinator and automatic job dispatcher."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from test_automatic_mode import disposition, visited_states
from test_candidate_coordinator import (
    _authorization_payload,
    job_store,
    passed_result,
    settings,
)
from test_correction_gate import ScriptedAuditor
from test_correction_jobs_api import metadata, reviewed_dispatcher
from test_correction_runtime import candidate_settings, composed_runtime, png_bytes, request

from image_correction import best_effort_edit as effort
from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateReviewMode,
    CandidateRoute,
)
from image_correction.change_kinds import ChangeKind, ChangeKindGrant, ChangeScope
from image_correction.correction_gate import _blocked
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionAuthorizationRecord,
    CorrectionJobState,
    CorrectionJobStore,
    DurableCorrectionJob,
    correction_request_digest,
)
from image_correction.correction_jobs_api import CorrectionJobSubmissionEnvelope
from image_correction.correction_pipeline import PipelineStage, PipelineStatus
from image_correction.deliverable_label import LABEL_NOT_EDITED, REASON_EDITOR_MASK_REQUIRED
from image_correction.deterministic_composite import PreservationStrategyName

State = CorrectionJobState
SOURCE = png_bytes()
SOURCE_SHA = hashlib.sha256(SOURCE).hexdigest()
CANDIDATE_COLOR = (200, 30, 30)


def mask_bytes() -> bytes:
    image = Image.new("L", (8, 8), 0)
    image.paste(255, (0, 0, 4, 8))
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


MASK = mask_bytes()


def candidate_png(size: tuple[int, int] = (8, 8)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, CANDIDATE_COLOR).save(out, format="PNG")
    return out.getvalue()


class Planned:
    """The normal reviewed executor, which a fallback must not enter."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, context: Any) -> Any:
        self.calls += 1
        raise AssertionError("a fallback entered a reviewed route")


def make_route(*, mask_free: bool = True, planned: Any = None) -> CandidateRoute:
    return CandidateRoute(
        service_id="sdxl",
        capability_id="sdxl-capability",
        production_eligible=True,
        evaluation_only=False,
        resource_domain="test-editor-domain",
        preservation_strategy=PreservationStrategyName.NATIVE_ONLY,
        supports=lambda _job_id: True,
        execute=planned or Planned(),
        cancel_and_cleanup=lambda _job_id: None,
        mask_free=mask_free,
    )


def make_coordinator(
    store: CorrectionJobStore, route: CandidateRoute, *, enabled: bool = True
) -> CandidateCoordinator:
    base = settings(route.service_id, review_mode=CandidateReviewMode.AUTOMATIC)
    return CandidateCoordinator(
        store=store, routes=(route,), settings=replace(base, best_effort_edit=enabled)
    )


def request_document(**policy: Any) -> dict[str, Any]:
    return {
        "policy": {"allow_cloud": False, "preservation_mode": "semantic", **policy},
        "explicit_reference_ids": [],
    }


def planning_evidence(*codes: str) -> bytes:
    return json.dumps(
        {"status": "needs_review", "reason_codes": list(codes), "placement_proposal": None}
    ).encode()


def make_job(
    store: CorrectionJobStore,
    job_id: str,
    *,
    mask: bytes | None = None,
    document: dict[str, Any] | None = None,
    stage: str = "planning",
    evidence_codes: tuple[str, ...] = ("planner_incomplete",),
) -> DurableCorrectionJob:
    """An automatic job at ``planning`` (E5) or ``queued_authorized`` (a planned job, E7)."""

    request_bytes = json.dumps(document or request_document()).encode()
    job = store.create_job(
        job_id,
        actor_id="actor-1",
        idempotency_key=f"submit-{job_id}",
        request_sha256=correction_request_digest(request_bytes, SOURCE, b"", mask or b""),
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
        candidate_review_mode="automatic",
    )[0]
    store.add_artifact(job_id, CorrectionArtifactKind.REQUEST, "application/json", request_bytes)
    store.add_artifact(job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE)
    if mask is not None:
        store.add_artifact(job_id, CorrectionArtifactKind.USER_MASK, "image/png", mask)
    if stage == "planning":
        store.add_artifact(
            job_id,
            CorrectionArtifactKind.PLANNING_EVIDENCE,
            "application/json",
            planning_evidence(*evidence_codes),
        )
    path = [State.QUEUED, State.PLANNING]
    if stage == "queued_authorized":
        path += [State.AWAITING_PLAN_REVIEW, State.CANDIDATE_QUEUED]
    for state in path:
        job = store.transition(job_id, state, expected_etag=job.etag)
    if stage == "queued_authorized":
        artifact, _ = store.add_artifact(
            job_id,
            CorrectionArtifactKind.REVIEWED_AUTHORIZATION,
            "application/json",
            _authorization_payload("sdxl"),
        )
        store.register_authorization(
            CorrectionAuthorizationRecord(
                authorization_id=f"auth-{job_id}",
                job_id=job_id,
                actor_id="actor-1",
                service_id="sdxl",
                capability_id="sdxl-capability",
                request_sha256=job.request_sha256,
                review_bundle_sha256="a" * 64,
                config_sha256="b" * 64,
                payload_artifact_id=artifact.artifact_id,
                etag="c" * 64,
                expires_at=None,
                created_at=datetime.now(UTC),
            ),
            idempotency_key=f"auth-{job_id}",
        )
    return job


def sam_down(codes: tuple[str, ...] = ("sam_executor_unavailable",)) -> Any:
    def execute(context: Any) -> Any:
        return passed_result(context.job_id).model_copy(
            update={
                "status": PipelineStatus.NEEDS_REVIEW,
                "terminal_stage": PipelineStage.SUPPORT,
                "reason_codes": codes,
                "editor_result": None,
            }
        )

    return execute


def delivered(store: CorrectionJobStore, job_id: str) -> tuple[Any, bytes]:
    found = store.read_deliverable(job_id)
    assert found is not None, "the job serves no image"
    return found


def assert_no_image(store: CorrectionJobStore, job_id: str) -> None:
    assert store.current_deliverable(job_id) is None
    assert store.read_deliverable(job_id) is None


def historical_queue(store: CorrectionJobStore, job: DurableCorrectionJob) -> DurableCorrectionJob:
    return store.transition(
        job.job_id,
        State.CANDIDATE_QUEUED,
        expected_etag=job.etag,
        reason_code=effort.BEST_EFFORT_QUEUED,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_historical_fallback_records_scope_refusal_without_dispatch(
    project_tmp: Path, enabled: bool
) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "obsolete-fallback")
    queued = historical_queue(store, job)
    planned = Planned()
    coordinator = make_coordinator(store, make_route(planned=planned), enabled=enabled)
    final = await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    assert final.state is State.FAILED and final.reason_code == effort.REFUSED_CHANGE_SCOPE
    record = disposition(store, job.job_id)
    assert record["gate_id"] == effort.BEST_EFFORT_GATE
    assert record["reason_codes"] == [effort.REFUSED_CHANGE_SCOPE, "planner_incomplete"]
    assert planned.calls == 0
    assert_no_image(store, job.job_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["cancelled", "unknown_trigger"])
async def test_historical_fallback_prefers_cancellation_and_requires_a_known_trigger(
    project_tmp: Path, case: str
) -> None:
    store = job_store(project_tmp)
    codes = ("planner_incomplete",) if case == "cancelled" else ("unknown",)
    job = make_job(store, "historical", evidence_codes=codes)
    queued = historical_queue(store, job)
    if case == "cancelled":
        queued = store.request_cancel(job.job_id, expected_etag=queued.etag)
    planned = Planned()
    coordinator = make_coordinator(store, make_route(planned=planned))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=queued.etag)
    if case == "cancelled":
        assert final.state is State.CANCELLED
    else:
        assert final.state is State.FAILED and final.reason_code == effort.REFUSED_TRIGGER
    assert planned.calls == 0
    assert_no_image(store, job.job_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("code", sorted(effort.SUPPORT_TRIGGERS))
async def test_support_failure_keeps_its_disposition_and_does_not_retry_an_editor(
    project_tmp: Path, code: str
) -> None:
    store = job_store(project_tmp)
    job = make_job(store, "support-failed", stage="queued_authorized")
    attempts: list[str] = []
    fail_support = sam_down((code,))

    def execute(context: Any) -> Any:
        attempts.append(context.job_id)
        return fail_support(context)

    coordinator = make_coordinator(store, make_route(planned=execute))
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    record = disposition(store, job.job_id)
    assert final.state is State.FAILED and attempts == [job.job_id]
    assert code in record["reason_codes"]
    assert effort.REFUSED_CHANGE_SCOPE in record["reason_codes"]
    assert_no_image(store, job.job_id)


def effort_runtime(
    project_tmp: Path,
    *,
    enabled: bool = True,
    auditor: ScriptedAuditor | None = None,
    mask_free: bool = True,
    change_kind_ceiling: tuple[ChangeKindGrant, ...] = (),
) -> tuple[Any, Planned]:
    runtime = composed_runtime(
        project_tmp, auditor=auditor, change_kind_ceiling=change_kind_ceiling
    )
    planned = Planned()
    runtime._candidates = CandidateCoordinator(
        store=runtime.store,
        routes=(make_route(mask_free=mask_free, planned=planned),),
        settings=replace(
            candidate_settings(),
            review_mode=CandidateReviewMode.AUTOMATIC,
            best_effort_edit=enabled,
        ),
    )
    runtime._automatic_authorizer = None
    return runtime, planned


async def run_dispatched(
    runtime: Any, project_tmp: Path, job_id: str, user_mask: bytes | None = None
) -> DurableCorrectionJob:
    dispatcher = reviewed_dispatcher(runtime, project_tmp)
    document = json.loads(metadata(SOURCE, job_id))
    if user_mask is not None:
        document["user_mask"] = {
            "role": "mask",
            "media_type": "image/png",
            "byte_count": len(user_mask),
            "sha256": hashlib.sha256(user_mask).hexdigest(),
        }
    envelope = CorrectionJobSubmissionEnvelope.model_validate_json(json.dumps(document))
    try:
        await dispatcher.submit(envelope, SOURCE, "actor-1", user_mask)
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            job = runtime.store.get_job(job_id)
            if isinstance(job, DurableCorrectionJob) and job.state.is_terminal:
                return job
            await asyncio.sleep(0.01)
        raise AssertionError("the automatic job did not reach a terminal state")
    finally:
        await dispatcher.close()


@pytest.mark.asyncio
async def test_e7_vlm_down_without_reviewed_instruction_keeps_g01(project_tmp: Path) -> None:
    runtime, planned = effort_runtime(project_tmp, auditor=ScriptedAuditor(mode="fail"))
    final = await run_dispatched(runtime, project_tmp, "vlm-down")
    assert final.state is State.FAILED
    assert_no_image(runtime.store, "vlm-down")
    record = disposition(runtime.store, "vlm-down")
    assert record["reason_codes"] == ["planning_requires_review", effort.REFUSED_CHANGE_SCOPE]
    assert planned.calls == 0
    assert not {"needs_review", "awaiting_route_authorization", "awaiting_candidate_review"} & set(
        visited_states(runtime.store, "vlm-down")
    )
    await runtime.close()


@pytest.mark.asyncio
async def test_e7_user_mask_alone_does_not_authorize_an_edit(project_tmp: Path) -> None:
    runtime, planned = effort_runtime(
        project_tmp, auditor=ScriptedAuditor(mode="fail"), mask_free=False
    )
    final = await run_dispatched(runtime, project_tmp, "vlm-down-masked", user_mask=MASK)
    assert final.state is State.FAILED
    assert_no_image(runtime.store, "vlm-down-masked")
    assert planned.calls == 0
    await runtime.close()


@pytest.mark.asyncio
async def test_e8_through_the_dispatcher_returns_the_source_without_a_mask(
    project_tmp: Path,
) -> None:
    runtime, planned = effort_runtime(
        project_tmp, auditor=ScriptedAuditor(mode="fail"), mask_free=False
    )
    final = await run_dispatched(runtime, project_tmp, "sdxl-no-mask")
    assert final.state is State.COMPLETED_UNVERIFIED
    record, data = delivered(runtime.store, "sdxl-no-mask")
    assert (record.label.label, record.label.reason_codes) == (
        LABEL_NOT_EDITED,
        (REASON_EDITOR_MASK_REQUIRED,),
    )
    assert data == SOURCE and planned.calls == 0
    await runtime.close()


@pytest.mark.asyncio
async def test_best_effort_off_keeps_g01(project_tmp: Path) -> None:
    runtime, planned = effort_runtime(
        project_tmp, enabled=False, auditor=ScriptedAuditor(mode="fail")
    )
    final = await run_dispatched(runtime, project_tmp, "setting-off")
    assert final.state is State.FAILED and final.reason_code == "planning_requires_review"
    record = disposition(runtime.store, "setting-off")
    assert record["gate_id"] == "G01"
    assert record["reason_codes"] == ["planning_requires_review"]
    assert planned.calls == 0
    assert_no_image(runtime.store, "setting-off")
    await runtime.close()


@pytest.mark.asyncio
async def test_a_refused_best_effort_names_its_reason_in_the_unchanged_g01_record(
    project_tmp: Path,
) -> None:
    """Q2/Q5: the refusal reason joins the disposition; the job outcome is the old G01."""

    runtime, planned = effort_runtime(
        project_tmp, auditor=ScriptedAuditor(mode="fail"), mask_free=True
    )
    final = await run_dispatched(runtime, project_tmp, "masked-free-only", user_mask=MASK)
    assert final.state is State.FAILED and final.reason_code == "planning_requires_review"
    record = disposition(runtime.store, "masked-free-only")
    assert record["gate_id"] == "G01"
    assert record["reason_codes"] == ["planning_requires_review", effort.REFUSED_NO_ROUTE]
    assert planned.calls == 0
    await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [True, False], ids=["attribute-only", "legacy-empty-ceiling"])
async def test_planner_failure_cannot_dispatch_without_typed_change_authority(
    project_tmp: Path, explicit: bool
) -> None:
    grants = (
        (ChangeKindGrant(kind=ChangeKind.ATTRIBUTE, scope=ChangeScope.TARGET),) if explicit else ()
    )
    runtime, planned = effort_runtime(project_tmp, change_kind_ceiling=grants)
    try:
        base = request(SOURCE)
        submitted = runtime.submit(
            base.model_copy(
                update={
                    "original_prompt": "Remove the cat.",
                    "policy": base.policy.model_copy(update={"change_kinds": grants}),
                }
            ),
            actor_id="actor-1",
            source_bytes=SOURCE,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="typed-authority",
            evaluated_at=datetime.now(UTC),
        )
        job = runtime.store.transition(
            submitted.job.job_id, State.PLANNING, expected_etag=submitted.job.etag
        )
        settled = runtime._persist_planning_outcome(
            job.job_id,
            _blocked("runtime-job", "planner_execution_failed"),
            generation_leg=False,
        )
        if settled.state is State.CANDIDATE_QUEUED:
            settled = await runtime.run_candidates(job.job_id, expected_etag=settled.etag)
        assert planned.calls == 0
        assert settled.state is State.FAILED
        assert settled.reason_code == "planning_requires_review"
        assert not runtime.store.candidates_for_job(job.job_id)
    finally:
        await runtime.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("trigger", sorted(effort.PLANNING_TRIGGERS))
async def test_the_real_runtime_refuses_each_planning_trigger_without_reviewed_instruction(
    project_tmp: Path, trigger: str
) -> None:
    runtime, planned = effort_runtime(project_tmp)
    submission = runtime.submit(
        request(SOURCE),
        actor_id="actor-1",
        source_bytes=SOURCE,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key=f"e5-{trigger}",
        evaluated_at=datetime.now(UTC),
    )
    job = runtime.store.transition(
        submission.job.job_id, State.PLANNING, expected_etag=submission.job.etag
    )
    settled = runtime._persist_planning_outcome(
        job.job_id, _blocked("runtime-job", trigger), generation_leg=False
    )
    assert settled.state is State.FAILED
    assert settled.reason_code == "planning_requires_review"
    assert disposition(runtime.store, job.job_id)["reason_codes"] == [
        "planning_requires_review",
        effort.REFUSED_CHANGE_SCOPE,
    ]
    assert planned.calls == 0
    await runtime.close()


@pytest.mark.asyncio
async def test_the_real_runtime_keeps_g01_for_a_stop_outside_the_allowlist(
    project_tmp: Path,
) -> None:
    runtime, planned = effort_runtime(project_tmp)
    submission = runtime.submit(
        request(SOURCE),
        actor_id="actor-1",
        source_bytes=SOURCE,
        source_media_type="image/png",
        reference_bundle=None,
        idempotency_key="outside-allowlist",
        evaluated_at=datetime.now(UTC),
    )
    job = runtime.store.transition(
        submission.job.job_id, State.PLANNING, expected_etag=submission.job.etag
    )
    settled = runtime._persist_planning_outcome(
        job.job_id,
        _blocked("runtime-job", "planner_incomplete", "global_edit_not_permitted"),
        generation_leg=False,
    )
    assert settled.state is State.FAILED and settled.reason_code == "planning_requires_review"
    assert disposition(runtime.store, job.job_id)["gate_id"] == "G01"
    assert planned.calls == 0
    await runtime.close()


@pytest.mark.asyncio
async def test_operation_refusal_stays_at_g01_with_typed_disposition(project_tmp: Path) -> None:
    runtime, planned = effort_runtime(project_tmp)
    try:
        submission = runtime.submit(
            request(SOURCE),
            actor_id="actor-1",
            source_bytes=SOURCE,
            source_media_type="image/png",
            reference_bundle=None,
            idempotency_key="operation-incomplete",
            evaluated_at=datetime.now(UTC),
        )
        job = runtime.store.transition(
            submission.job.job_id, State.PLANNING, expected_etag=submission.job.etag
        )
        settled = runtime._persist_planning_outcome(
            job.job_id,
            _blocked("runtime-job", "operation_missing_destination"),
            generation_leg=False,
        )
        assert settled.state is State.FAILED
        assert settled.reason_code == "planning_requires_review"
        record = disposition(runtime.store, job.job_id)
        assert record["gate_id"] == "G01"
        assert record["reason_codes"] == [
            "planning_requires_review",
            "operation_missing_destination",
        ]
        assert planned.calls == 0
        assert_no_image(runtime.store, job.job_id)
    finally:
        await runtime.close()
