"""Record a real edit reference roster refusal at the coordinator boundary."""

from dataclasses import replace
from pathlib import Path

import pytest

from image_correction import reference_dispatch
from image_correction.candidate_coordinator import (
    CandidateCoordinator,
    CandidateExecutionContext,
    CandidateReviewMode,
)
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipelineResult
from tests.unit.auto_reference_doubles import png as sample_png
from tests.unit.test_auto_reference_execution import Stored, _prepare, _resolved, _support
from tests.unit.test_candidate_coordinator import queue_candidate, route, settings
from tests.unit.test_correction_jobs import store
from tests.unit.test_edit_reference_roster import _planned_row
from tests.unit.test_generation_batch_e1_pipeline import sha


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (CandidateReviewMode.AUTOMATIC, CorrectionJobState.FAILED),
        (CandidateReviewMode.ALWAYS_REVIEW, CorrectionJobState.NEEDS_REVIEW),
    ],
)
async def test_record_of_the_roster_refusal(
    tmp_path: Path, mode: CandidateReviewMode, expected: CorrectionJobState
) -> None:
    support = _support()
    stored = Stored(tmp_path / "refs", support)
    binding = reference_dispatch.EditReferencePlan(
        source_sha256=sha(support.source_bytes),
        ledger_sha256=stored.built.bundle.ledger_sha256,
        bundle_sha256=stored.built.bundle.bundle_sha256,
        canvas_sha256=None,
        route_id="primary",
        references=(_planned_row("asset-hat-1", sample_png(98), automatic=True),),
    )
    support = replace(support, edit_reference_plan=binding)
    cleaned: list[str] = []

    def execute(_context: CandidateExecutionContext) -> CorrectionPipelineResult:
        _prepare(stored, support, _resolved())
        pytest.fail("the roster admitted an asset bound to the wrong original")

    job_store = store(tmp_path)
    job = queue_candidate(job_store, "job-1", candidate_review_mode=mode.value)
    coordinator = CandidateCoordinator(
        store=job_store,
        routes=(route("sdxl", execute, lambda: cleaned.append(job.job_id)),),
        settings=settings("sdxl", review_mode=mode, candidate_timeout_seconds=60.0),
    )
    outcome = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    record = job_store.get_job(job.job_id)
    assert outcome == record
    assert outcome.state is expected
    assert outcome.reason_code == reference_dispatch.EDIT_REFERENCE_PLAN_MISMATCH
    assert not job_store.candidates_for_job(job.job_id)
    assert cleaned == [job.job_id]
