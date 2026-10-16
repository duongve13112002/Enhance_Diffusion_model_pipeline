"""A soft-guide result on a masked job is never `passed`, on any terminal path (384, 397).

The soft-guide provenance is a recorded fact of the candidate (its stored reason codes);
the label writer reads that fact, so the automatic exit, a ``None`` review mode and a
person's accept all deliver ``unverified``.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_candidate_coordinator import job_store, passed_result, queue_candidate, route, settings
from test_user_mask_routes import soft, with_mask

from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateReviewDecision,
    CandidateReviewMode,
)
from image_correction.correction_jobs import CorrectionJobState
from image_correction.deliverable_label import (
    LABEL_AWAITING_REVIEW,
    LABEL_PASSED,
    LABEL_UNVERIFIED,
    edit_label_for,
)
from image_correction.user_mask import USER_MASK_SOFT_GUIDE

TOKENS = st.sampled_from(["candidate_accepted_by_review", "candidate_accepted_automatically", "x"])


@given(
    state=st.sampled_from(["completed", "completed_unverified", "awaiting_candidate_review"]),
    reason_code=st.one_of(st.none(), TOKENS, st.just(USER_MASK_SOFT_GUIDE)),
    defects=st.lists(TOKENS, max_size=2, unique=True).map(tuple),
    violated=st.lists(st.sampled_from(["r-1", "r-2"]), max_size=2, unique=True).map(tuple),
    unmet_list_available=st.booleans(),
    source_unedited=st.booleans(),
    composite_certified=st.booleans(),
    report_readable=st.booleans(),
)
def test_a_soft_guide_candidate_never_yields_passed(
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
        defect_reasons=defects,
        violated_requirement_ids=violated,
        unmet_list_available=unmet_list_available,
        source_unedited=source_unedited,
        composite_certified=composite_certified,
        report_readable=report_readable,
        soft_guide_mask=True,
    )
    assert label.label != LABEL_PASSED and not label.is_pass
    assert USER_MASK_SOFT_GUIDE in label.reason_codes or label.label == LABEL_AWAITING_REVIEW


def test_the_label_writer_reads_the_flag_not_a_caller_defect_list() -> None:
    plain = edit_label_for("completed", reason_code="candidate_accepted_by_review")
    assert plain.label == LABEL_PASSED
    guided = edit_label_for(
        "completed", reason_code="candidate_accepted_by_review", soft_guide_mask=True
    )
    assert guided.label == LABEL_UNVERIFIED and USER_MASK_SOFT_GUIDE in guided.reason_codes


def recorded_reasons(store, job_id: str) -> tuple[str, ...]:  # type: ignore[no-untyped-def]
    (record,) = store.candidates_for_job(job_id)
    return record.reason_codes


def assert_unverified_delivery(store, job_id: str) -> None:  # type: ignore[no-untyped-def]
    delivered = store.read_deliverable(job_id)
    assert delivered is not None
    record, _data = delivered
    assert record.kind == "raw_candidate"
    assert record.label.label == LABEL_UNVERIFIED and not record.label.is_pass
    assert USER_MASK_SOFT_GUIDE in record.label.reason_codes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("frozen_mode", "state", "reason"),
    [
        ("automatic", CorrectionJobState.COMPLETED_UNVERIFIED, USER_MASK_SOFT_GUIDE),
        # B4a fix round: an unfrozen job has no exits, and must not accept what a frozen
        # one delivers as unverified, so a person decides (it was COMPLETED before).
        (None, CorrectionJobState.AWAITING_CANDIDATE_REVIEW, "candidate_review_required"),
    ],
)
async def test_automatic_and_none_mode_soft_guide_results_are_never_accepted(
    project_tmp, frozen_mode: str | None, state: CorrectionJobState, reason: str
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, f"soft-{frozen_mode}", "gemini", candidate_review_mode=frozen_mode)
    with_mask(store, job.job_id)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(soft("gemini", lambda ctx: passed_result(ctx.job_id)),),
        settings=settings("gemini", review_mode=CandidateReviewMode.AUTOMATIC),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert (outcome.state, outcome.reason_code) == (state, reason)
    assert USER_MASK_SOFT_GUIDE in recorded_reasons(store, job.job_id)
    if frozen_mode is None:
        delivered = store.read_deliverable(job.job_id)
        assert delivered is None or not delivered[0].label.is_pass
    else:
        assert_unverified_delivery(store, job.job_id)


@pytest.mark.asyncio
async def test_a_person_accepting_a_soft_guide_candidate_keeps_the_state_but_not_a_pass(
    project_tmp,
) -> None:
    store = job_store(project_tmp)
    job = queue_candidate(store, "soft-accepted", "gemini")
    with_mask(store, job.job_id)
    coordinator = CandidateCoordinator(
        store=store,
        routes=(soft("gemini", lambda ctx: passed_result(ctx.job_id)),),
        settings=settings("gemini"),
    )
    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    awaiting = store.read_deliverable(job.job_id)
    assert awaiting is None or awaiting[0].label.label != LABEL_PASSED
    accepted = coordinator.review_candidate(
        job.job_id, decision=CandidateReviewDecision.ACCEPT, expected_etag=paused.etag
    )
    # Decision 397: the state is the person's decision; the label stays unverified.
    assert accepted.state is CorrectionJobState.COMPLETED
    assert_unverified_delivery(store, job.job_id)


@pytest.mark.asyncio
async def test_a_hard_mask_route_or_an_unmasked_soft_route_records_no_soft_guide_fact(
    project_tmp,
) -> None:
    hard_store = job_store(project_tmp)
    hard = queue_candidate(hard_store, "hard-masked", "sdxl")
    with_mask(hard_store, hard.job_id)
    hard_coordinator = CandidateCoordinator(
        store=hard_store,
        routes=(route("sdxl", lambda ctx: passed_result(ctx.job_id), lambda: None),),
        settings=settings("sdxl"),
    )
    await hard_coordinator.run_until_pause(hard.job_id, expected_etag=hard.etag)
    assert USER_MASK_SOFT_GUIDE not in recorded_reasons(hard_store, hard.job_id)

    free_store = job_store(project_tmp)
    unmasked = queue_candidate(free_store, "soft-unmasked", "gemini")
    free_coordinator = CandidateCoordinator(
        store=free_store,
        routes=(soft("gemini", lambda ctx: passed_result(ctx.job_id)),),
        settings=settings("gemini"),
    )
    await free_coordinator.run_until_pause(unmasked.job_id, expected_etag=unmasked.etag)
    assert USER_MASK_SOFT_GUIDE not in recorded_reasons(free_store, unmasked.job_id)
