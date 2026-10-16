"""Route preference, soft-guide labelling and the empty-clip exit of a masked job (decision 384)."""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta

import pytest
from test_candidate_coordinator import (
    _authorization_payload,
    job_store,
    passed_result,
    queue_candidate,
    route,
    settings,
)

from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateReviewMode,
    CandidateRoute,
    CandidateRouteCallbacks,
)
from image_correction.correction_jobs import (
    CorrectionArtifactKind,
    CorrectionAuthorizationRecord,
    CorrectionJobConflictError,
    CorrectionJobState,
    correction_request_digest,
)
from image_correction.correction_pipeline import PipelineStage, PipelineStatus
from image_correction.deliverable_label import (
    LABEL_NOT_EDITED,
    LABEL_UNVERIFIED,
    edit_label_for,
)
from image_correction.user_mask import USER_MASK_EXCLUDES_PLAN, USER_MASK_SOFT_GUIDE


def with_mask(store, job_id: str) -> None:  # type: ignore[no-untyped-def]
    store.add_artifact(job_id, CorrectionArtifactKind.USER_MASK, "image/png", b"stored-mask")


def soft(service_id: str, execute) -> CandidateRoute:  # type: ignore[no-untyped-def]
    base = route(service_id, execute, lambda: None)
    return CandidateRoute(
        service_id=base.service_id,
        capability_id=base.capability_id,
        production_eligible=True,
        evaluation_only=False,
        resource_domain=base.resource_domain,
        preservation_strategy=base.preservation_strategy,
        supports=base.supports,
        execute=base.execute,
        cancel_and_cleanup=base.cancel_and_cleanup,
        soft_mask=True,
    )


@pytest.mark.asyncio
async def test_masked_job_runs_hard_mask_routes_before_soft_and_never_mask_free(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "masked-order", "gemini", "free", "sdxl")
    with_mask(store, job.job_id)
    calls: list[str] = []

    def failing(context):  # type: ignore[no-untyped-def]
        calls.append(context.service_id)
        raise RuntimeError("labelled route failure")

    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            soft("gemini", failing),
            route("free", failing, lambda: None, mask_free=True),
            route("sdxl", failing, lambda: None),
        ),
        settings=settings("gemini", "free", "sdxl"),
    )
    with contextlib.suppress(Exception):
        await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls[:1] == ["sdxl"]
    assert "free" not in calls


@pytest.mark.asyncio
async def test_job_without_a_mask_keeps_the_configured_route_order(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "unmasked-order", "gemini", "sdxl")
    calls: list[str] = []

    def failing(context):  # type: ignore[no-untyped-def]
        calls.append(context.service_id)
        raise RuntimeError("labelled route failure")

    coordinator = CandidateCoordinator(
        store=store,
        routes=(soft("gemini", failing), route("sdxl", failing, lambda: None)),
        settings=settings("gemini", "sdxl"),
    )
    with contextlib.suppress(Exception):
        await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls[:1] == ["gemini"]


@pytest.mark.asyncio
async def test_masked_job_with_only_a_mask_free_route_ends_by_name_without_an_edit(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "masked-free-only", "free")
    with_mask(store, job.job_id)
    calls: list[str] = []
    coordinator = CandidateCoordinator(
        store=store,
        routes=(
            route(
                "free",
                lambda ctx: calls.append(ctx.service_id) or passed_result(ctx.job_id),
                lambda: None,
                mask_free=True,
            ),
        ),
        settings=settings("free"),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert calls == []
    assert outcome.state is CorrectionJobState.NEEDS_REVIEW
    assert outcome.reason_code == "candidate_routes_exhausted"
    assert store.candidates_for_job(job.job_id) == ()


@pytest.mark.asyncio
async def test_soft_guide_result_of_an_automatic_masked_job_is_never_passed(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "masked-soft", "gemini", candidate_review_mode="automatic")
    with_mask(store, job.job_id)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(soft("gemini", lambda ctx: passed_result(ctx.job_id)),),
        settings=settings("gemini", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is not CorrectionJobState.COMPLETED
    assert outcome.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert outcome.reason_code == USER_MASK_SOFT_GUIDE


@pytest.mark.asyncio
async def test_hard_mask_result_of_an_automatic_masked_job_still_follows_the_gates(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "masked-hard", "sdxl", candidate_review_mode="automatic")
    with_mask(store, job.job_id)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda ctx: passed_result(ctx.job_id), lambda: None),),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.COMPLETED
    assert outcome.reason_code == "candidate_accepted_automatically"


REQUEST_BYTES = b'{"request_id":"masked-excluded"}'
SOURCE_BYTES = bytes([0x89]) + b"PNG" + bytes([13, 10, 26, 10]) + b"test-only-source"
MASK_BYTES = b"stored-mask"


def masked_source_job(  # type: ignore[no-untyped-def]
    store, job_id: str, *, digest_mask: bytes = MASK_BYTES
):
    """A candidate-queued job whose digest names its stored request, source and mask."""

    job = store.create_job(
        job_id,
        actor_id="actor-1",
        idempotency_key=f"submit-{job_id}",
        request_sha256=correction_request_digest(REQUEST_BYTES, SOURCE_BYTES, b"", digest_mask),
        deadline_at=datetime.now(UTC) + timedelta(minutes=5),
    )[0]
    store.add_artifact(job_id, CorrectionArtifactKind.REQUEST, "application/json", REQUEST_BYTES)
    store.add_artifact(job_id, CorrectionArtifactKind.SOURCE_IMAGE, "image/png", SOURCE_BYTES)
    store.add_artifact(job_id, CorrectionArtifactKind.USER_MASK, "image/png", MASK_BYTES)
    for state in (
        CorrectionJobState.QUEUED,
        CorrectionJobState.PLANNING,
        CorrectionJobState.AWAITING_PLAN_REVIEW,
        CorrectionJobState.CANDIDATE_QUEUED,
    ):
        job = store.transition(job_id, state, expected_etag=job.etag)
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


def excluded_result(context):  # type: ignore[no-untyped-def]
    return passed_result(context.job_id).model_copy(
        update={
            "status": PipelineStatus.NEEDS_REVIEW,
            "terminal_stage": PipelineStage.SUPPORT,
            "reason_codes": (USER_MASK_EXCLUDES_PLAN,),
            "editor_result": None,
        }
    )


@pytest.mark.asyncio
async def test_plan_outside_the_mask_returns_the_source_not_edited(project_tmp) -> None:
    store = job_store(project_tmp)
    job = masked_source_job(store, "masked-excluded")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", excluded_result, lambda: None),),
        settings=settings("sdxl"),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert outcome.reason_code == USER_MASK_EXCLUDES_PLAN
    assert store.candidates_for_job(job.job_id) == ()
    record, data = store.read_deliverable(job.job_id)  # type: ignore[misc]
    assert data == SOURCE_BYTES and record.kind == "source"
    assert record.label.label == LABEL_NOT_EDITED
    assert USER_MASK_EXCLUDES_PLAN in record.label.reason_codes


@pytest.mark.asyncio
async def test_source_proof_recomputes_with_the_mask_and_refuses_a_stale_digest(
    project_tmp,
) -> None:
    """A digest that was minted without the stored mask cannot prove the source answer."""

    store = job_store(project_tmp)
    job = masked_source_job(store, "masked-stale", digest_mask=b"")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", excluded_result, lambda: None),),
        settings=settings("sdxl"),
    )
    with pytest.raises(CorrectionJobConflictError):
        await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert not any(
        item.kind == "source" for item in [store.current_deliverable(job.job_id)] if item
    )


def test_labels_for_the_two_mask_exits_are_never_passed() -> None:
    excluded = edit_label_for(
        "completed_unverified", reason_code=USER_MASK_EXCLUDES_PLAN, source_unedited=True
    )
    assert (excluded.label, excluded.reason_codes) == (LABEL_NOT_EDITED, (USER_MASK_EXCLUDES_PLAN,))
    soft_guide = edit_label_for("completed_unverified", reason_code=USER_MASK_SOFT_GUIDE)
    assert (soft_guide.label, soft_guide.reason_codes) == (
        LABEL_UNVERIFIED,
        (USER_MASK_SOFT_GUIDE,),
    )


def test_soft_mask_flag_is_a_validated_boolean_and_excludes_mask_free() -> None:
    base = route("sdxl", lambda _c: None, lambda: None)
    fields = {name: getattr(base, name) for name in base.__dataclass_fields__}
    with pytest.raises((TypeError, ValueError)):
        CandidateRoute(**{**fields, "soft_mask": 1})
    with pytest.raises((TypeError, ValueError)):
        CandidateRoute(**{**fields, "soft_mask": True, "mask_free": True})
    assert CandidateRouteCallbacks.__dataclass_fields__["soft_mask"].default is False
