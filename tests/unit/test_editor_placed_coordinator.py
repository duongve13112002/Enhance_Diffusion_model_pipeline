"""R3-ADD-EDITOR-PLACED (decisions 289a, 291a, 295): automatic exits of an editor-placed ADD.

Requirements: R-193, R-050 (no false pass), R-205. Pre-mortem rows 1.5 and 1.6. The route
returns a result of the real pipeline run in test_editor_placed_pipeline (labelled editor,
visual and judge doubles); the stored authorization is the coordinator suite's test-only
stand-in. None of this is live editor or VLM evidence.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from test_automatic_coordinator import automatic_settings
from test_automatic_mode import disposition
from test_candidate_coordinator import (
    _authorization_payload,
    _with_job,
    job_store,
    passed_result,
    queue_candidate,
    route,
    settings,
)

from image_correction.candidate_coordinator import CandidateCoordinator
from image_correction.correction_jobs import CorrectionJobState
from image_correction.correction_pipeline import CorrectionPipelineResult, PipelineStatus
from image_correction.result_gate import EDITOR_PLACED_UNVERIFIED_REASON
from tests.unit.test_editor_placed_gate import ScriptedJudge, _answer
from tests.unit.test_editor_placed_pipeline import Doubles, editor_placed_work, verification

SERVICE = "route0"


def editor_placed_result(policy: str) -> CorrectionPipelineResult:
    work = editor_placed_work()
    judge = ScriptedJudge(_answer("no_change"))
    result = Doubles(work).pipeline(verification(policy, judge)).run(work)
    expected = (
        PipelineStatus.NEEDS_REVIEW
        if policy == "unverified"
        else PipelineStatus.PASSED_AUTOMATED_CHECKS
    )
    assert result.status is expected, result.reason_codes
    return result


def add_authorization(service_id: str) -> bytes:
    # An ADD of an entity the source does not show: the I1 predicate requires a count.
    return _authorization_payload(
        service_id, "add", visibility="not_observed", region_kind="editor_placed"
    )


async def run(
    project_tmp: Path, job_id: str, result: CorrectionPipelineResult, *, automatic: bool = True
) -> tuple[Any, Any]:
    store = job_store(project_tmp)
    job = queue_candidate(
        store,
        job_id,
        SERVICE,
        authorization_payload=add_authorization,
        candidate_review_mode="automatic" if automatic else None,
    )
    coordinator = CandidateCoordinator(
        store=store,
        routes=(route(SERVICE, lambda ctx: _with_job(result, ctx.job_id), lambda: None),),
        settings=automatic_settings(SERVICE) if automatic else settings(SERVICE),
    )
    final = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)
    return store, final


@pytest.mark.asyncio
async def test_unverified_policy_is_delivered_unverified_through_g38(project_tmp: Path) -> None:
    store, final = await run(project_tmp, "ep-unverified", editor_placed_result("unverified"))
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == EDITOR_PLACED_UNVERIFIED_REASON
    record = disposition(store, final.job_id)
    assert record["gate_id"] == "G38"
    assert record["passed_automated_checks"] is False
    assert record["delivered_candidate"] is not None


@pytest.mark.asyncio
async def test_a_visual_pass_completes_without_the_box_count_gate(project_tmp: Path) -> None:
    # Decision 295: the count is a mandatory visual requirement inside the gate, so G17
    # (a hand count of boxes) does not apply to an editor-placed result.
    store, final = await run(project_tmp, "ep-visual", editor_placed_result("visual"))
    assert final.state is CorrectionJobState.COMPLETED
    assert final.reason_code == "candidate_accepted_automatically"
    assert disposition(store, final.job_id)["passed_automated_checks"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", ["unverified", "visual"])
async def test_a_manual_reviewer_still_counts_by_hand(project_tmp: Path, policy: str) -> None:
    # The bypass is automatic-only (PM decision pending user review): manual review keeps
    # the decision-148 count pause for every ADD.
    _, final = await run(
        project_tmp, f"ep-manual-{policy}", editor_placed_result(policy), automatic=False
    )
    assert final.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert final.reason_code == "placement_final_count_required"


@pytest.mark.asyncio
async def test_a_result_without_the_editor_placed_stamp_keeps_g17(project_tmp: Path) -> None:
    # Contrast: the same ADD authorization with an ordinary passed result still needs the
    # final count, so the bypass keys on the result's stamp, not on the authorization.
    store, final = await run(project_tmp, "ep-box", passed_result())
    assert final.state is CorrectionJobState.COMPLETED_UNVERIFIED
    assert final.reason_code == "placement_final_count_required"
    assert disposition(store, final.job_id)["gate_id"] == "G17"


@pytest.mark.asyncio
async def test_a_policy_stamp_without_the_technical_flag_never_passes(
    project_tmp: Path,
) -> None:
    # The pipeline refuses this pairing (technical_provenance_mismatch), so a passed result
    # with a policy stamp but an unflagged technical report is forged: the coordinator
    # excludes it before any count exit, and nothing is delivered.
    result = editor_placed_result("visual")
    assert result.technical_report is not None
    technical = result.technical_report.model_copy(update={"editor_placed": False})
    forged = result.model_copy(update={"technical_report": technical})
    store, final = await run(project_tmp, "ep-forged", forged)
    assert final.state is CorrectionJobState.FAILED
    record = disposition(store, final.job_id)
    assert record["excluded"] == [[0, "technical_failure_or_not_reviewable"]]
    assert record["delivered_candidate"] is None
