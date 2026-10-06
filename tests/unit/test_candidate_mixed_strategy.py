"""User decision 156: one ordered chain may mix preservation strategies, visibly.

Evidence class: mock_contract. The first route is a native-only double that returns a
proven source-reuse rejection; the second is the real composite flow on tiny synthetic
rasters (``test_composite_pipeline``). Each attempt's stored summary must name its own
strategy and preservation evidence class.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from test_candidate_coordinator import (
    composite_result,
    job_store,
    queue_candidate,
    route,
    settings,
    technical_failure,
)

from image_correction.candidate_coordinator import CandidateCoordinator
from image_correction.correction_jobs import CorrectionJobState
from image_correction.deterministic_composite import PreservationStrategyName


@pytest.mark.asyncio
async def test_composite_fallback_after_a_native_failure_is_reported_per_attempt(
    project_tmp,
) -> None:
    composite = composite_result("mixed-chain")
    capability = composite.replay_key.capability_id
    store = job_store(project_tmp)
    job = queue_candidate(store, composite.job_id, "flux", "sdxl", capability_id=capability)
    calls: list[str] = []
    native = replace(
        route(
            "flux",
            lambda ctx: (
                calls.append(ctx.service_id) or technical_failure(ctx.job_id, ctx.capability_id)
            ),
            lambda: None,
        ),
        capability_id=capability,
    )
    composite_route = replace(
        route("sdxl", lambda ctx: calls.append(ctx.service_id) or composite, lambda: None),
        capability_id=capability,
        preservation_strategy=PreservationStrategyName.DETERMINISTIC_COMPOSITE,
    )
    coordinator = CandidateCoordinator(
        store=store, routes=(native, composite_route), settings=settings("flux", "sdxl")
    )

    paused = await coordinator.run_until_pause(job.job_id, expected_etag=job.etag)

    assert paused.state is CorrectionJobState.AWAITING_CANDIDATE_REVIEW
    assert calls == ["flux", "sdxl"]
    attempts = store.candidates_for_job(job.job_id)
    summaries = [json.loads(store.read_artifact(item.result_artifact_id)) for item in attempts]
    assert [
        (item["preservation_strategy"], item["preservation_evidence_class"]) for item in summaries
    ] == [
        ("native_only", "unverified"),
        ("deterministic_composite", "pixel_exact_certified"),
    ]
    assert summaries[0]["status"] == "failed"
    assert summaries[1]["status"] == "passed_automated_checks"
    assert summaries[1]["composite"] is not None
