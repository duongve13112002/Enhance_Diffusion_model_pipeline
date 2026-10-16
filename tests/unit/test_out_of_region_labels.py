"""B4a: a job with a dropped edit is never `passed`, on any terminal path (decisions 375-378, 384).

The drop is a recorded fact of the candidate (its stored reason codes); the label writer reads
that fact, so the automatic exit, a ``None`` review mode and a person's accept all deliver
`unverified`. A route that cannot narrow safely answers the source (`not_edited`).
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_candidate_coordinator import job_store, passed_result, queue_candidate, route, settings
from test_user_mask_routes import masked_source_job

from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateReviewDecision,
    CandidateReviewMode,
)
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_pipeline import PipelineStage, PipelineStatus
from image_correction.deliverable_label import (
    LABEL_NOT_EDITED,
    LABEL_NOT_MET,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    edit_label_for,
)
from image_correction.user_mask import (
    OUT_OF_REGION_DROPPED,
    OUT_OF_REGION_SCOPE_MISMATCH,
    OUT_OF_REGION_UNSUPPORTED,
    SOURCE_DELIVERY_REASONS,
    USER_MASK_EXCLUDES_PLAN,
)

TOKENS = st.sampled_from(["candidate_accepted_by_review", "candidate_accepted_automatically", "x"])


def dropped(context):  # type: ignore[no-untyped-def]
    """A labelled double: a gate-passed result that carries a dropped reviewed edit."""

    return passed_result(context.job_id).model_copy(update={"dropped_edit_ids": ("ed2",)})


@given(
    state=st.sampled_from(["completed", "completed_unverified", "awaiting_candidate_review"]),
    reason_code=st.one_of(st.none(), TOKENS),
    defects=st.lists(TOKENS, max_size=2, unique=True).map(tuple),
    violated=st.lists(st.sampled_from(["q1", "q2"]), max_size=2, unique=True).map(tuple),
    unmet_list_available=st.booleans(),
    source_unedited=st.booleans(),
    composite_certified=st.booleans(),
    report_readable=st.booleans(),
)
def test_a_label_with_the_drop_defect_is_never_passed(
    state: str,
    reason_code: str | None,
    defects: tuple[str, ...],
    violated: tuple[str, ...],
    unmet_list_available: bool,
    source_unedited: bool,
    composite_certified: bool,
    report_readable: bool,
) -> None:
    label = edit_label_for(
        state,  # type: ignore[arg-type]
        reason_code=reason_code,
        defect_reasons=(*defects, OUT_OF_REGION_DROPPED),
        violated_requirement_ids=violated,
        unmet_list_available=unmet_list_available,
        source_unedited=source_unedited,
        composite_certified=composite_certified,
        report_readable=report_readable,
    )
    assert label.label != LABEL_PASSED and not label.is_pass
    assert OUT_OF_REGION_DROPPED in label.reason_codes or label.label == "awaiting_review"


def test_the_dropped_requirement_in_the_unmet_list_makes_the_label_not_met() -> None:
    label = edit_label_for(
        "completed_unverified",
        reason_code="x",
        defect_reasons=(OUT_OF_REGION_DROPPED,),
        violated_requirement_ids=("q2",),
    )
    assert (label.label, label.unmet_requirement_ids) == (LABEL_NOT_MET, ("q2",))
    assert OUT_OF_REGION_DROPPED in label.reason_codes


def recorded_reasons(store, job_id: str) -> tuple[str, ...]:  # type: ignore[no-untyped-def]
    (record,) = store.candidates_for_job(job_id)
    return record.reason_codes


def assert_unverified_delivery(store, job_id: str) -> None:  # type: ignore[no-untyped-def]
    delivered = store.read_deliverable(job_id)
    assert delivered is not None
    record, _data = delivered
    assert record.kind == "raw_candidate"
    assert record.label.label == LABEL_UNVERIFIED and not record.label.is_pass
    assert OUT_OF_REGION_DROPPED in record.label.reason_codes


ACCEPTED_AUTOMATICALLY = "candidate_accepted_automatically"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("frozen_mode", "state", "reason"),
    [
        # A frozen automatic job settles through its exit and names the drop.
        ("automatic", CorrectionJobState.COMPLETED_UNVERIFIED, OUT_OF_REGION_DROPPED),
        # An unfrozen job has no exits: the legacy non-accepted path, a person decides.
        (None, CorrectionJobState.AWAITING_CANDIDATE_REVIEW, "candidate_review_required"),
    ],
)
async def test_each_mode_settles_a_result_with_a_drop_without_accepting_it(
    project_tmp, frozen_mode: str | None, state: CorrectionJobState, reason: str
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, f"drop-{frozen_mode}", "sdxl", candidate_review_mode=frozen_mode)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", dropped, lambda: None),),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert (outcome.state, outcome.reason_code) == (state, reason)
    assert outcome.state is not CorrectionJobState.COMPLETED
    assert outcome.reason_code != ACCEPTED_AUTOMATICALLY
    assert OUT_OF_REGION_DROPPED in recorded_reasons(store, job.job_id)
    delivered = store.read_deliverable(job.job_id)
    if frozen_mode is None:
        assert delivered is None or not delivered[0].label.is_pass
    else:
        assert_unverified_delivery(store, job.job_id)


@pytest.mark.asyncio
async def test_an_unfrozen_masked_hard_mask_result_without_a_drop_is_still_accepted(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = masked_source_job(store, "hard-none")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda ctx: passed_result(ctx.job_id), lambda: None),),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert (outcome.state, outcome.reason_code) == (
        CorrectionJobState.COMPLETED,
        ACCEPTED_AUTOMATICALLY,
    )


@pytest.mark.asyncio
async def test_the_automatic_exit_names_the_drop_instead_of_accepting_the_candidate(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "drop-exit", "sdxl", candidate_review_mode="automatic")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", dropped, lambda: None),),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert outcome.reason_code == OUT_OF_REGION_DROPPED


@pytest.mark.asyncio
async def test_a_person_accepting_a_candidate_with_a_drop_keeps_the_state_but_not_a_pass(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "drop-accepted", "sdxl")
    coordinator = CandidateCoordinator(
        store=store, routes=(route("sdxl", dropped, lambda: None),), settings=settings("sdxl")
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    awaiting = store.read_deliverable(job.job_id)
    assert awaiting is None or awaiting[0].label.label != LABEL_PASSED
    accepted = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
    )
    assert accepted.state is CorrectionJobState.COMPLETED
    assert_unverified_delivery(store, job.job_id)


@pytest.mark.asyncio
async def test_a_result_without_a_drop_records_no_drop_fact_and_still_passes(project_tmp) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "no-drop", "sdxl", candidate_review_mode="automatic")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", lambda ctx: passed_result(ctx.job_id), lambda: None),),
        settings=settings("sdxl", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.COMPLETED
    assert OUT_OF_REGION_DROPPED not in recorded_reasons(store, job.job_id)
    delivered = store.read_deliverable(job.job_id)
    assert delivered is not None and delivered[0].label.label == LABEL_PASSED


def support_refusal(reason: str):  # type: ignore[no-untyped-def]
    def execute(context):  # type: ignore[no-untyped-def]
        return passed_result(context.job_id).model_copy(
            update={
                "status": PipelineStatus.NEEDS_REVIEW,
                "terminal_stage": PipelineStage.SUPPORT,
                "reason_codes": (reason,),
                "editor_result": None,
            }
        )

    return execute


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", sorted(SOURCE_DELIVERY_REASONS))
async def test_every_source_delivery_reason_returns_the_source_not_edited(
    project_tmp, reason: str
) -> None:
    store = job_store(project_tmp)
    job = masked_source_job(store, f"source-{reason}")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", support_refusal(reason), lambda: None),),
        settings=settings("sdxl"),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert outcome.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert outcome.reason_code == reason
    assert store.candidates_for_job(job.job_id) == ()
    delivered = store.read_deliverable(job.job_id)
    assert delivered is not None
    record, _ = delivered
    assert record.kind == "source" and record.label.label == LABEL_NOT_EDITED
    assert reason in record.label.reason_codes


def test_the_source_delivery_reasons_are_exactly_the_two_named_refusals() -> None:
    assert {USER_MASK_EXCLUDES_PLAN, OUT_OF_REGION_UNSUPPORTED} == SOURCE_DELIVERY_REASONS


@pytest.mark.asyncio
async def test_a_scope_mismatch_is_not_a_source_delivery(project_tmp) -> None:
    store = job_store(project_tmp)
    job = masked_source_job(store, "source-mismatch")
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route("sdxl", support_refusal(OUT_OF_REGION_SCOPE_MISMATCH), lambda: None),),
        settings=settings("sdxl"),
    )
    await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    delivered = store.read_deliverable(job.job_id)
    assert delivered is None or delivered[0].kind != "source"
